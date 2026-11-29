#!/usr/bin/env python3
"""The badstate worker. One file, standard library only, Python 3.9 or later.

The controller copies this file to a host and calls it once per request. Each call reads one JSON
request from stdin and writes one JSON response to stdout (`put` reads a tar stream and `fetch`
writes one). All state is on disk, so a worker survives a lost connection and a new controller.

A worker runs jobs and returns what happened. It never decides a verdict.
See docs/PROTOCOL.md for the messages and the state machine.
"""

import hashlib
import io
import json
import os
import platform
import re
import resource
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

PROTOCOL = 1
LOG_LIMIT = 4 * 1024 * 1024
OUTPUT_LIMIT = 64 * 1024 * 1024
ID_RE = re.compile(r"^[0-9a-z-]{6,80}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_atomic(path, data):
    """Write data so that a reader sees the old file or the new file, and never a part of one."""
    path = Path(path)
    handle, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_json(path, value):
    write_atomic(path, json.dumps(value, sort_keys=True).encode())


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, ValueError):
        return None


def os_name():
    return {"Darwin": "macos", "Linux": "linux"}.get(platform.system(), platform.system().lower())


def arch_name():
    return {"arm64": "aarch64", "amd64": "x86_64"}.get(platform.machine(), platform.machine())


def process_start(pid):
    """Identify one process lifetime, so that a reused PID does not look like our runner."""
    try:
        if os_name() == "linux":
            return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
        out = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, check=False
        )
        return out.stdout.strip() or None
    except (OSError, IndexError):
        return None


class Root:
    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        for name in ("blobs", "tools", "attempts", "cache"):
            (self.path / name).mkdir(parents=True, exist_ok=True)

    def blob(self, sha):
        if not SHA_RE.match(sha):
            raise ValueError(f"not a sha256: {sha!r}")
        return self.path / "blobs" / sha[:2] / sha

    def attempt(self, attempt_id):
        if not ID_RE.match(attempt_id):
            raise ValueError(f"not an attempt id: {attempt_id!r}")
        return self.path / "attempts" / attempt_id

    def tool(self, name, sha):
        if not re.match(r"^[a-z0-9._-]+$", name) or not SHA_RE.match(sha):
            raise ValueError(f"not a tool: {name!r} {sha!r}")
        return self.path / "tools" / name / sha[:16]


# Host facts


def memory_mb():
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // (1024 * 1024)
    except (ValueError, OSError):
        return 0


def sandbox_kinds():
    """List the sandboxes that work here, strongest first."""
    kinds = []
    if os_name() == "linux" and shutil.which("bwrap"):
        probe = ["bwrap", "--ro-bind", "/", "/", "--unshare-all", "true"]
        if subprocess.run(probe, capture_output=True, check=False).returncode == 0:
            kinds.append("bwrap")
    if os_name() == "macos" and shutil.which("sandbox-exec"):
        kinds.append("seatbelt")
    kinds.append("none")
    return kinds


def cmd_hello(root, _request):
    load = os.getloadavg()
    usage = shutil.disk_usage(root.path)
    tools = [
        f"{tool.name}@{version.name}"
        for tool in sorted((root.path / "tools").iterdir())
        for version in sorted(tool.iterdir())
        if (version / ".installed").exists()
    ]
    return {
        "protocol": PROTOCOL,
        "worker_sha256": sha256_file(__file__),
        "os": os_name(),
        "arch": arch_name(),
        "cpus": os.cpu_count(),
        "memory_mb": memory_mb(),
        "load1": load[0],
        "load5": load[1],
        "disk_free_mb": usage.free // (1024 * 1024),
        "sandboxes": sandbox_kinds(),
        "has_cc": shutil.which("cc") is not None,
        "tools": tools,
        "attempts": cmd_status(root, {})["attempts"],
    }


# Blobs and tools


def cmd_have(root, request):
    return {"missing": [sha for sha in request["blobs"] if not root.blob(sha).exists()]}


def cmd_put(root, stream):
    """Store each tar member under its own digest. The name in the tar must match the content."""
    stored = []
    with tarfile.open(fileobj=stream, mode="r|") as tar:
        for member in tar:
            data = tar.extractfile(member)
            if data is None:
                continue
            content = data.read()
            sha = hashlib.sha256(content).hexdigest()
            if sha != member.name:
                raise ValueError(f"blob {member.name} has digest {sha}")
            target = root.blob(sha)
            target.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(target, content)
            stored.append(sha)
    return {"stored": stored}


def cmd_tool_install(root, request):
    """Download a pinned tool, check its digest, and unpack it. A repeated call does nothing."""
    name, sha, kind = request["name"], request["sha256"], request["kind"]
    target = root.tool(name, sha)
    if (target / ".installed").exists():
        return {"path": str(target), "cached": True}
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=str(target.parent), prefix=".install-"))
    try:
        archive = staging / "archive"
        blob = root.blob(sha)
        if blob.exists():
            shutil.copyfile(blob, archive)
        else:
            agent = {"User-Agent": "badstate-worker"}
            opened = urllib.request.urlopen(urllib.request.Request(request["url"], headers=agent))
            with opened as source, open(archive, "wb") as out:
                shutil.copyfileobj(source, out, 1 << 20)
        actual = sha256_file(archive)
        if actual != sha:
            raise ValueError(f"tool {name}: expected sha256 {sha}, received {actual}")
        content = staging / "content"
        content.mkdir()
        if kind == "file":
            shutil.move(str(archive), str(content / request["filename"]))
        elif kind == "zip":
            # zipfile checks member paths, and sets no permission bits.
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(content)
                for item in bundle.infolist():
                    if item.external_attr >> 16 & 0o111:
                        (content / item.filename).chmod(0o755)
            inner = list(content.iterdir())
            if len(inner) == 1 and inner[0].is_dir():
                content = inner[0]
        else:
            strip = str(request.get("strip", 0))
            subprocess.run(
                ["tar", "-xf", str(archive), "-C", str(content), "--strip-components", strip],
                check=True,
                capture_output=True,
            )
        for command in request.get("post", []):
            subprocess.run(
                [part.replace("{tool}", str(content)) for part in command],
                check=True,
                capture_output=True,
                cwd=str(content),
            )
        (content / ".installed").write_text(sha)
        try:
            os.rename(content, target)
        except OSError:
            # Another call installed the same pinned content first.
            if not (target / ".installed").exists():
                raise
        return {"path": str(target), "cached": False}
    finally:
        shutil.rmtree(staging, ignore_errors=True)


# Attempts


def runner_is_alive(pid, start):
    """False only if the process is certainly gone. A probe that fails is not a death."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False  # Another user's process has this PID now.
    seen = process_start(pid)
    return seen is None or start is None or seen == start


def load_state(directory):
    """Read the state of an attempt. A runner that died without a result is `lost`."""
    state = read_json(directory / "state.json")
    if state is None:
        return {"state": "unknown"}
    if read_json(directory / "result.json") is not None:
        # A result is final. A signal during the cleanup must not turn it into a failure.
        return {**state, "state": "done"}
    if state["state"] == "running" and not runner_is_alive(state["pid"], state["start"]):
        # The runner can finish between two reads.
        if read_json(directory / "result.json") is not None:
            return {**state, "state": "done"}
        state = read_json(directory / "state.json")
        if state["state"] == "running":
            state["state"] = "lost"
    return state


def cmd_submit(root, request):
    """Start each attempt once. A repeated submit of an attempt ID returns its state."""
    states = {}
    for item in request["attempts"]:
        attempt_id, job = item["attempt_id"], item["job"]
        directory = root.attempt(attempt_id)
        try:
            directory.mkdir()
        except FileExistsError:
            states[attempt_id] = load_state(directory)
            continue
        write_json(directory / "job.json", job)
        write_json(directory / "tools.json", item.get("tools", {}))
        runner = subprocess.Popen(
            [sys.executable, "-I", os.path.abspath(__file__), str(root.path), "run", attempt_id],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=open(directory / "runner.log", "wb"),
            start_new_session=True,
        )
        # The runner writes its own state. Wait for it, so that a poll never sees `unknown`.
        deadline = time.time() + 10
        while read_json(directory / "state.json") is None and time.time() < deadline:
            if runner.poll() is not None:
                break
            time.sleep(0.01)
        states[attempt_id] = load_state(directory)
    return {"attempts": states}


def cmd_status(root, request):
    ids = request.get("ids")
    if ids is None:
        ids = sorted(entry.name for entry in (root.path / "attempts").iterdir())
    return {"attempts": {item: load_state(root.attempt(item)) for item in ids}}


def cmd_fetch(root, request, out):
    """Write a tar stream with `<attempt>/result.json` and each output blob by digest."""
    sent = set()
    with tarfile.open(fileobj=out, mode="w|") as tar:
        for attempt_id in request["ids"]:
            directory = root.attempt(attempt_id)
            result = read_json(directory / "result.json")
            if result is None:
                continue
            payload = json.dumps(result, sort_keys=True).encode()
            info = tarfile.TarInfo(f"{attempt_id}/result.json")
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
            for output in result["outputs"]:
                if output["sha256"] not in sent:
                    sent.add(output["sha256"])
                    tar.add(str(directory / "out" / output["sha256"]), arcname=output["sha256"])


def make_writable(path):
    """A job can leave directories that nobody can write. They must not block the deletion."""
    for folder, _, _ in os.walk(path):
        try:
            os.chmod(folder, 0o700)
        except OSError:
            pass


def cmd_ack(root, request):
    """Delete attempts that the controller has finished with. Report only those that are gone."""
    gone = []
    for attempt_id in request["ids"]:
        directory = root.attempt(attempt_id)
        for _ in range(3):
            if not directory.exists():
                break
            make_writable(directory)
            shutil.rmtree(directory, ignore_errors=True)
        if not directory.exists():
            gone.append(attempt_id)
    return {"acked": gone}


def cmd_cancel(root, request):
    for attempt_id in request["ids"]:
        state = load_state(root.attempt(attempt_id))
        if state["state"] == "running":
            try:
                os.killpg(state["pid"], signal.SIGTERM)
            except ProcessLookupError:
                pass
    return cmd_status(root, request)


def cmd_gc(root, request):
    """Delete blobs and build caches that no one used for some days."""
    cutoff = time.time() - request.get("days", 14) * 86400
    removed = 0
    for blob in (root.path / "blobs").glob("*/*"):
        if blob.stat().st_atime < cutoff:
            blob.unlink()
            removed += 1
    for cache in (root.path / "cache").iterdir():
        if cache.stat().st_mtime < cutoff:
            shutil.rmtree(cache, ignore_errors=True)
            removed += 1
    return {"removed": removed}


# Runner


SEATBELT = """(version 1)
(allow default)
{network}
(deny file-read* (subpath "/Users") (subpath "/Volumes") (subpath "/private/var/root"))
(deny file-write*)
(allow file-read* (subpath "{tools}"))
(allow file-read* file-write* (subpath "{work}") {cache})
(allow file-read-metadata (subpath "/Users"))
(allow file-write* (literal "/dev/null") (literal "/dev/zero") (literal "/dev/tty")
  (literal "/dev/dtracehelper"))
"""


class Sandbox:
    """Map a job to paths and wrap its commands. Linux uses fixed paths. macOS uses real paths."""

    def __init__(self, root, kind, work, cache, tools):
        self.root, self.kind, self.work, self.cache, self.tools = root, kind, work, cache, tools
        fixed = kind == "bwrap"
        self.job_path = "/job" if fixed else str(work)
        self.cache_path = "/cache" if fixed else str(cache or "")
        self.tool_paths = {
            name: f"/tools/{name}" if fixed else str(root.tool(name, info["sha256"]))
            for name, info in tools.items()
        }

    def expand(self, text):
        text = text.replace("{job}", self.job_path).replace("{cache}", self.cache_path)
        for name, info in self.tools.items():
            home = self.tool_paths[name]
            if info.get("home"):
                home = f"{home}/{info['home']}"
            text = text.replace("{tool:%s}" % name, home)
        return text

    def environment(self, extra):
        base = {
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": f"{self.job_path}/.home",
            "TMPDIR": f"{self.job_path}/.tmp",
            "LANG": "C.UTF-8" if os_name() == "linux" else "en_US.UTF-8",
        }
        base.update({key: self.expand(value) for key, value in extra.items()})
        return base

    def wrap(self, argv, env, net):
        argv = [self.expand(part) for part in argv]
        if self.kind == "bwrap":
            command = ["bwrap", "--ro-bind", "/usr", "/usr"]
            for link in ("lib", "lib64", "bin", "sbin"):
                source = Path("/") / link
                if source.is_symlink():
                    command += ["--symlink", os.readlink(source), f"/{link}"]
                elif source.exists():
                    command += ["--ro-bind", f"/{link}", f"/{link}"]
            for path in ("/etc/ld.so.cache", "/etc/alternatives"):
                command += ["--ro-bind-try", path, path]
            if net == "host":
                for path in ("/etc/resolv.conf", "/etc/ssl", "/etc/hosts", "/etc/nsswitch.conf"):
                    command += ["--ro-bind-try", path, path]
            command += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
            command += ["--bind", str(self.work), "/job", "--chdir", "/job"]
            if self.cache:
                command += ["--bind", str(self.cache), "/cache"]
            for name, info in self.tools.items():
                path = str(self.root.tool(name, info["sha256"]))
                command += ["--ro-bind", path, f"/tools/{name}"]
            command += ["--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
            if net == "host":
                command += ["--share-net"]
            for key, value in env.items():
                command += ["--setenv", key, value]
            return [*command, *argv]
        if self.kind == "seatbelt":
            profile = self.work.parent / "sandbox.sb"
            profile.write_text(
                SEATBELT.format(
                    # TLC opens a listening port and nobody connects to it. Outbound stays closed, so
                    # that a job cannot reach a service on this machine.
                    network=""
                    if net == "host"
                    else "(deny network*) (allow network-bind network-inbound (local ip))",
                    tools=self.root.path / "tools",
                    work=self.work,
                    cache=f'(subpath "{self.cache}")' if self.cache else "",
                )
            )
            return ["sandbox-exec", "-f", str(profile), *argv]
        return argv

    def scrub(self, data):
        """Replace host paths with the fixed names, so that results do not depend on a host."""
        for name in self.tools:
            path = str(self.root.tool(name, self.tools[name]["sha256"]))
            data = data.replace(path.encode(), f"/tools/{name}".encode())
        if self.cache:
            data = data.replace(str(self.cache).encode(), b"/cache")
        return data.replace(str(self.work).encode(), b"/job")


def run_step(sandbox, step, directory, index, limits):
    env = sandbox.environment(step.get("env", {}))
    argv = sandbox.wrap(step["argv"], env, step.get("net", "none"))
    timeout = step.get("timeout_s", limits["wall_s"])
    logs = [directory / f"step{index}.out", directory / f"step{index}.err"]
    started = time.time()

    def prepare():
        os.nice(limits.get("nice", 10))
        limit = OUTPUT_LIMIT * 16
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))

    with open(logs[0], "wb") as out, open(logs[1], "wb") as err:
        process = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            cwd=str(sandbox.work),
            env=env if sandbox.kind != "bwrap" else {"PATH": os.environ.get("PATH", "/usr/bin")},
            start_new_session=True,
            preexec_fn=prepare,
        )
        state = "exited"
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            state = "timeout"
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
        except BaseException:
            # A cancel stops the runner. Its step has its own process group and must stop too.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
    # Stop background processes that the step left behind.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    return {
        "state": state,
        "exit": process.returncode,
        "wall_ms": int((time.time() - started) * 1000),
        "logs": logs,
    }


def store_output(directory, sandbox, name, data, text):
    truncated = len(data) > OUTPUT_LIMIT
    data = data[:OUTPUT_LIMIT]
    if text:
        data = sandbox.scrub(data)
    sha = hashlib.sha256(data).hexdigest()
    target = directory / "out" / sha
    if not target.exists():
        target.write_bytes(data)
    return {"path": name, "sha256": sha, "size": len(data), "truncated": truncated}


def tail(data):
    """Keep the start and the end of a long log. The verdict is usually at the end."""
    if len(data) <= LOG_LIMIT:
        return data
    half = LOG_LIMIT // 2
    return data[:half] + b"\n... truncated by badstate ...\n" + data[-half:]


def cmd_run(root, attempt_id):
    directory = root.attempt(attempt_id)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("cancelled"))
    pid = os.getpid()
    started = time.time()
    running = {"state": "running", "pid": pid, "start": process_start(pid), "started": started}
    write_json(directory / "state.json", running)
    job, tools = read_json(directory / "job.json"), read_json(directory / "tools.json")
    work = directory / "work"
    (directory / "out").mkdir(exist_ok=True)
    for name in (".home", ".tmp"):
        (work / name).mkdir(parents=True, exist_ok=True)
    for item in job["inputs"]:
        target = (work / item["path"]).resolve()
        if work.resolve() not in target.parents:
            raise ValueError(f"input path escapes the job: {item['path']!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        blob = root.blob(item["sha256"])
        if item.get("unpack"):
            target.mkdir(exist_ok=True)
            subprocess.run(["tar", "-xf", str(blob), "-C", str(target)], check=True)
        else:
            shutil.copyfile(blob, target)
            if item.get("exec"):
                target.chmod(0o755)
    cache = None
    if job.get("cache"):
        cache = root.path / "cache" / hashlib.sha256(job["cache"].encode()).hexdigest()[:24]
        cache.mkdir(exist_ok=True)
        os.utime(cache)
    kind = sandbox_kinds()[0]
    sandbox = Sandbox(root, kind, work.resolve(), cache, tools)
    outcome, steps, outputs = "exited", [], []
    for index, step in enumerate(job["steps"]):
        done = run_step(sandbox, step, directory, index, job["limits"])
        logs = []
        for stream, path in zip(("stdout", "stderr"), done.pop("logs")):
            name = f"step{index}.{stream}"
            logs.append(store_output(directory, sandbox, name, tail(path.read_bytes()), True))
        outputs += logs
        steps.append(done)
        if done["state"] != "exited":
            outcome = done["state"]
            break
        if done["exit"] != 0 and not step.get("allow_failure"):
            break
    for pattern in job.get("collect", []):
        for path in sorted(work.glob(pattern)):
            if path.is_file() and not path.is_symlink():
                name = str(path.relative_to(work))
                outputs.append(store_output(directory, sandbox, name, path.read_bytes(), True))
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    scale = 1024 if os_name() == "linux" else 1
    result = {
        "protocol": PROTOCOL,
        "job_id": job["job_id"],
        "attempt_id": attempt_id,
        "outcome": outcome,
        "steps": steps,
        "outputs": outputs,
        "sandbox": kind,
        "os": os_name(),
        "arch": arch_name(),
        "tools": {name: info["sha256"] for name, info in tools.items()},
        "started": started,
        "ended": time.time(),
        "cpu_ms": int((usage.ru_utime + usage.ru_stime) * 1000),
        "max_rss_mb": usage.ru_maxrss * scale // (1024 * 1024),
    }
    write_json(directory / "result.json", result)
    write_json(directory / "state.json", {**running, "state": "done", "ended": result["ended"]})
    shutil.rmtree(work, ignore_errors=True)


def main():
    root, command = Root(sys.argv[1]), sys.argv[2]
    if command == "run":
        directory = root.attempt(sys.argv[3])
        try:
            cmd_run(root, sys.argv[3])
        except BaseException as error:
            failed = {"state": "failed", "error": f"{type(error).__name__}: {error}"}
            write_json(directory / "state.json", failed)
            raise
        return
    try:
        if command == "put":
            response = cmd_put(root, sys.stdin.buffer)
        else:
            request = json.loads(sys.stdin.buffer.read() or b"{}")
            if command == "fetch":
                cmd_fetch(root, request, sys.stdout.buffer)
                return
            response = globals()["cmd_" + command.replace("-", "_")](root, request)
    except Exception as error:
        response = {"error": f"{type(error).__name__}: {error}"}
    sys.stdout.write(json.dumps(response))


if __name__ == "__main__":
    main()
