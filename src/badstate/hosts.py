"""Hosts and the transports that reach their workers.

Host addresses are private. They live in `~/.config/badstate/hosts.toml`. The ledger and the
reports use only the alias of a host.
"""

import io
import json
import os
import re
import subprocess
import sys
import tarfile
import threading
import time
import tomllib
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from . import toolchains
from .blobs import BlobStore
from .canon import sha256
from .paths import config_dir, data_dir

WORKER = Path(__file__).with_name("worker") / "bsworker.py"


class TransportError(Exception):
    """The host did not answer. The state of its attempts is unknown."""


class WorkerError(Exception):
    """The worker answered with an error."""


@dataclass
class Host:
    alias: str
    transport: str = "ssh"
    target: str = ""
    root: str = ""
    python: str = "python3"
    max_slots: int = 4
    # Slots that stay available when the host is busy. Use this only on your own machine.
    min_slots: int = 0
    # Do not use a host when its load per CPU is above this value.
    max_load: float = 0.6
    labels: list[str] = field(default_factory=list)
    enabled: bool = True

    def command(self, argv: list[str]) -> list[str]:
        if self.transport == "local":
            return argv
        sockets = Path("/tmp") / f"badstate-{os.getuid()}"
        sockets.mkdir(mode=0o700, exist_ok=True)
        options = {
            "BatchMode": "yes",
            "ConnectTimeout": "45",
            "ServerAliveInterval": "15",
            "ServerAliveCountMax": "4",
            "ControlMaster": "auto",
            "ControlPath": str(sockets / "%C"),
            "ControlPersist": "300",
        }
        flags = [part for key, value in options.items() for part in ("-o", f"{key}={value}")]
        return ["ssh", *flags, self.target, " ".join(argv)]


def load_hosts(path: Path | None = None) -> dict[str, Host]:
    path = path or config_dir() / "hosts.toml"
    hosts = {}
    if path.exists():
        for alias, values in tomllib.loads(path.read_text()).get("hosts", {}).items():
            hosts[alias] = Host(alias=alias, **values)
    if not hosts:
        hosts["local"] = Host(alias="local", transport="local", max_slots=2, min_slots=1)
    return {alias: host for alias, host in hosts.items() if host.enabled}


def run_hosts(hosts: dict[str, Host] | None, *, local_only: bool) -> dict[str, Host]:
    """Apply the source policy to implicit selections. Never widen an explicit selection."""
    if hosts is None:
        hosts = load_hosts()
        if local_only:
            hosts = {alias: host for alias, host in hosts.items() if host.transport == "local"}
    if not hosts:
        raise RuntimeError("No eligible worker. Enable a local worker or select hosts explicitly.")
    return hosts


# A host that did not answer is left out for this time, so that it does not delay each run.
DOWN_S = 1200


def down_file() -> Path:
    return data_dir() / "down.json"


def down_hosts() -> dict[str, float]:
    """Hosts that did not answer a short time ago."""
    try:
        found = json.loads(down_file().read_text())
    except (OSError, ValueError):
        return {}
    return {alias: at for alias, at in found.items() if time.time() - at < DOWN_S}


def note_answer(alias: str, answered: bool) -> None:
    found = down_hosts()
    if answered == (alias not in found):
        return
    if answered:
        found.pop(alias)
    else:
        found[alias] = time.time()
    part = down_file().with_suffix(f".{os.getpid()}-{threading.get_ident()}")
    part.write_text(json.dumps(found))
    part.replace(down_file())


def without_address(host: Host, text: str) -> str:
    """Errors of SSH name a machine by its address. A log has only the alias."""
    name = host.target.rpartition("@")[2]
    text = text.replace(name, host.alias) if name else text
    text = re.sub(r"\bhostname \S+:", f"hostname {host.alias}:", text)
    return re.sub(r"\b(host|by|to|from|with) \S+ port \d+", rf"\1 {host.alias}", text)


class Worker:
    """A client for the worker on one host."""

    def __init__(self, host: Host, blobs: BlobStore):
        self.host, self.blobs = host, blobs
        self.facts: dict[str, Any] = {}

    @cached_property
    def script(self) -> str:
        return f"{self.root}/bin/bsworker-{sha256(WORKER.read_bytes())[:16]}.py"

    @property
    def root(self) -> str:
        if self.host.root:
            return self.host.root
        return str(data_dir() / "worker") if self.host.transport == "local" else ".badstate"

    def _run(self, argv: list[str], data: bytes, timeout: int) -> bytes:
        try:
            done = subprocess.run(
                self.host.command(argv), input=data, capture_output=True, timeout=timeout
            )
        except subprocess.TimeoutExpired:
            raise TransportError(f"{self.host.alias}: no answer in {timeout} s")
        if done.returncode != 0:
            detail = without_address(self.host, done.stderr.decode(errors="replace").strip())
            raise TransportError(f"{self.host.alias}: exit {done.returncode}: {detail[-400:]}")
        return done.stdout

    def call_raw(self, command: str, data: bytes, timeout: int = 120) -> bytes:
        python = sys.executable if self.host.transport == "local" else self.host.python
        return self._run([python, "-I", self.script, self.root, command], data, timeout)

    def call(self, command: str, timeout: int = 120, **request: Any) -> dict[str, Any]:
        return self._json(self.call_raw(command, json.dumps(request).encode(), timeout))

    def _json(self, data: bytes) -> dict[str, Any]:
        try:
            # A login shell can print text before the response.
            response = json.loads(data[data.index(b'{"') :])
        except ValueError:
            raise TransportError(f"{self.host.alias}: not a response: {data[:200]!r}")
        if "error" in response:
            raise WorkerError(f"{self.host.alias}: {response['error']}")
        return response

    def bootstrap(self) -> dict[str, Any]:
        """Install this version of the worker. Other versions stay, for attempts in progress."""
        try:
            facts = self._bootstrap()
        except TransportError:
            note_answer(self.host.alias, False)
            raise
        note_answer(self.host.alias, True)
        return facts

    def _bootstrap(self) -> dict[str, Any]:
        content = WORKER.read_bytes()
        if self.host.transport == "local":
            target = Path(self.script)
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
        else:
            script = self.script
            install = (
                f"test -s {script} || "
                f"(mkdir -p {self.root}/bin && cat > {script}.tmp && mv {script}.tmp {script})"
            )
            self._run(["sh", "-c", f"'{install}'"], content, 60)
        return self.hello()

    def hello(self) -> dict[str, Any]:
        self.facts = self.call("hello")
        return self.facts

    def supports(self, spec) -> bool:
        if not toolchains.supported(spec.tools, self.facts["os"], self.facts["arch"]):
            return False
        capabilities = {*self.host.labels, self.facts["os"], self.facts["arch"]}
        if self.facts["has_cc"]:
            capabilities.add("cc")
        return set(spec.needs) <= capabilities

    def tools_for(self, names: list[str]) -> dict[str, Any]:
        found = {}
        for name in names:
            archive = toolchains.resolve(name, self.facts["os"], self.facts["arch"])
            found[name] = {"sha256": archive["sha256"], "home": archive.get("home", "")}
        return found

    def missing_tools(self, names: list[str]) -> list[str]:
        missing = []
        for name in names:
            archive = toolchains.resolve(name, self.facts["os"], self.facts["arch"])
            if f"{name}@{archive['sha256'][:16]}" not in self.facts["tools"]:
                missing.append(name)
        return missing

    def install_tools(self, names: list[str]) -> None:
        for name in self.missing_tools(names):
            archive = toolchains.resolve(name, self.facts["os"], self.facts["arch"])
            self.call("tool-install", timeout=1800, **archive)
            self.facts["tools"].append(f"{name}@{archive['sha256'][:16]}")

    def push_blobs(self, shas: list[str]) -> int:
        missing = self.call("have", blobs=shas)["missing"] if shas else []
        if missing:
            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode="w") as tar:
                for sha in missing:
                    data = self.blobs.get(sha)
                    info = tarfile.TarInfo(sha)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            self._json(self.call_raw("put", buffer.getvalue(), timeout=600))
        return len(missing)

    def fetch(self, ids: list[str]) -> dict[str, dict[str, Any]]:
        """Copy results and their outputs into the local store. Return the results by attempt."""
        data = self.call_raw("fetch", json.dumps({"ids": ids}).encode(), timeout=600)
        results = {}
        with tarfile.open(fileobj=io.BytesIO(data), mode="r|") as tar:
            for member in tar:
                content = tar.extractfile(member).read()
                if member.name.endswith("/result.json"):
                    results[member.name.split("/")[0]] = json.loads(content)
                elif self.blobs.put(content) != member.name:
                    raise WorkerError(f"{self.host.alias}: output digest mismatch")
        return results
