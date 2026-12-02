"""Read and write the ledger. It is a tree of files in Git, and Git is its history.

systems/<slug>/system.yaml           one system and its atlas
systems/<slug>/claims/<id>.yaml      one claim and its checks
systems/<slug>/explain/<id>.yaml     an explanation with references
systems/<slug>/reviews/*.yaml        readers of formal statements
systems/<slug>/attempts/<claim>/*    machine records, one file per attempt
systems/<slug>/...                   models, proofs, and harnesses
"""

import fcntl
import json
from contextlib import contextmanager
from functools import cached_property
from pathlib import Path

import yaml
from pydantic import ValidationError
from pydantic_core import ErrorDetails

from . import toolchains
from .canon import digest, sha256
from .paths import state_dir
from .published import Published
from .records import Assessment, Attempt, Check, Claim, Explanation, Record, Review, System


class LedgerError(Exception):
    """A file of the ledger cannot be read."""


@contextmanager
def exclusive_edit(root: Path):
    """Keep interactive edits out of the driver's file snapshot and restore cycle."""
    with (state_dir(root) / "edit.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise LedgerError(
                "Another writer is using this ledger. Try again after it stops."
            ) from error
        yield


def shown(path: Path) -> str:
    return f"{path.parent.parent.name}/{path.parent.name}/{path.name}"


def read_yaml(path: Path):
    try:
        return yaml.safe_load(path.read_text())
    except yaml.YAMLError as error:
        raise LedgerError(f"{shown(path)}: {error}")


def hint(row: ErrorDetails) -> str:
    """YAML reads some words and numbers as another type."""
    if row["type"] == "string_type" and isinstance(row["input"], (bool, int, float)):
        return f" (YAML reads this as {row['input']!r}, so put it in quotes)"
    return ""


def read_record[T: Record](kind: type[T], path: Path) -> T:
    """One file as a record. An error names the file and each field."""
    data = read_yaml(path)
    if not isinstance(data, dict):
        raise LedgerError(f"{shown(path)}: not a mapping")
    try:
        return kind(**data)
    except ValidationError as error:
        rows = [
            f"{'.'.join(str(part) for part in row['loc'])}: {row['msg']}{hint(row)}"
            for row in error.errors()
        ]
        raise LedgerError(f"{shown(path)}: " + "; ".join(rows[:8]))


class SystemDir:
    def __init__(self, path: Path):
        self.path = path

    @cached_property
    def system(self) -> System:
        return read_record(System, self.path / "system.yaml")

    @property
    def slug(self) -> str:
        return self.path.name

    @cached_property
    def claims(self) -> dict[str, Claim]:
        claims = {}
        for path in sorted((self.path / "claims").glob("*.yaml")):
            claim = read_record(Claim, path)
            if claim.id != path.stem:
                raise LedgerError(f"{shown(path)}: expected claim ID {path.stem}")
            if len({check.id for check in claim.checks}) != len(claim.checks):
                raise LedgerError(f"{shown(path)}: duplicate check ID")
            claims[claim.id] = claim
        return claims

    @cached_property
    def explanations(self) -> dict[str, Explanation]:
        paths = sorted((self.path / "explain").glob("*.yaml"))
        found = [read_record(Explanation, path) for path in paths]
        return {item.claim: item for item in found}

    @cached_property
    def reviews(self) -> list[Review]:
        paths = sorted((self.path / "reviews").glob("*.yaml"))
        return [read_record(Review, path) for path in paths]

    @cached_property
    def assessments(self) -> dict[str, Assessment]:
        return {
            path.stem: read_record(Assessment, path)
            for path in (self.path / "assessments").glob("*.yaml")
        }

    def attempts(self, claim_id: str) -> list[Attempt]:
        paths = sorted((self.path / "attempts" / claim_id).glob("*.json"))
        return [Attempt(**json.loads(path.read_text())) for path in paths]

    def write_attempt(self, attempt: Attempt) -> Path:
        directory = self.path / "attempts" / attempt.claim
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{attempt.attempt_id}.json"
        data = attempt.model_dump(mode="json", exclude_none=True, by_alias=True)
        path.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        return path

    def file(self, name: str) -> Path:
        path = (self.path / name).resolve()
        if self.path.resolve() not in path.parents:
            raise LedgerError(f"{self.slug}: path escapes the system: {name!r}")
        return path

    def read(self, name: str) -> bytes:
        path = self.file(name)
        if not path.is_file():
            raise LedgerError(f"{self.slug}: no file {name!r}")
        return path.read_bytes()

    def statement_files(self, check: Check) -> list[str]:
        """The files that say what a check means. A review covers exactly these."""
        config = check.config
        if check.engine == "lean":
            return [config["spec"]]
        names = []
        for key in ("module", "script", "file", "harness"):
            if key in config:
                names.append(config[key])
        return names + list(config.get("extra", []))

    def covered_files(self, check: Check) -> list[str]:
        """Every file that can change what a check means, except the proofs of obligations."""
        from .engines.base import merge

        names = self._variant_files(check)
        for control in check.controls:
            variant = check.model_copy(update={"config": merge(check.config, control.set)})
            names += self._variant_files(variant)
        return list(dict.fromkeys(names))

    def _variant_files(self, check: Check) -> list[str]:
        config, names = check.config, self.statement_files(check)
        names += config.get("lib", []) + list(config.get("overlay", {}).values())
        if "events" in config:
            names.append(config["events"])
        if "driver" in config:
            names.append(config["driver"]["script"])
        if "crate" in config:
            base = self.file(config["crate"])
            names += [
                path.relative_to(self.path.resolve()).as_posix()
                for path in sorted(base.rglob("*"))
                if path.is_file() and "target" not in path.relative_to(base).parts
            ]
        return names

    def statement_digest(self, claim: Claim, check: Check) -> str:
        """A review becomes stale when anything that gives a check its meaning changes."""
        config = {key: value for key, value in check.config.items() if key != "obligations"}
        if check.engine == "lean":
            config["obligations"] = [
                {key: item.get(key) for key in ("id", "statement", "uses", "control")}
                for item in check.config["obligations"]
            ]
        keep = {"bounds", "assumptions", "controls", "matrix", "safe_when", "expect", "subject"}
        extra = {}
        if check.validated_by:
            extra["validated_by"] = check.validated_by
        tools = check.config.get("tools") or any(item.set.get("tools") for item in check.controls)
        if tools and self.file("tools.toml").exists():
            extra["tools"] = sha256(self.read("tools.toml"))
        settings = check.model_dump(mode="json", include=keep)
        for control in settings["controls"]:
            if not control["violated"]:
                # Preserve reviews made before controls could name a required violation.
                del control["violated"]
        return digest(
            {
                "statement": claim.statement,
                "config": config,
                "check": settings,
                "commit": self.system.source.commit,
                **extra,
                "files": {name: sha256(self.read(name)) for name in self.covered_files(check)},
            }
        )


class Ledger:
    def __init__(self, root: Path):
        self.root = root

    @cached_property
    def published(self) -> Published | None:
        """The results, if this ledger is a results repository. They fix the jobs of each run."""
        found = Published(self.root)
        return found if found.exists else None

    @cached_property
    def systems(self) -> dict[str, SystemDir]:
        paths = sorted((self.root / "systems").glob("*/system.yaml"))
        found = [SystemDir(path.parent) for path in paths]
        for item in found:
            toolchains.register(item.path / "tools.toml")
        found.sort(key=lambda item: (item.system.order, item.slug))
        return {item.slug: item for item in found}

    def find(self, reference: str) -> tuple[SystemDir, Claim]:
        """Find `slug/claim-id`, or a claim ID that only one system has."""
        slug, _, claim_id = reference.rpartition("/")
        matches = [
            (system, system.claims[claim_id])
            for name, system in self.systems.items()
            if claim_id in system.claims and slug in ("", name)
        ]
        if len(matches) != 1:
            raise KeyError(f"{len(matches)} claims match {reference!r}")
        return matches[0]
