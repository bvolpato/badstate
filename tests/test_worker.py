"""The real worker, started as a real process on this machine."""

import importlib.util
import io
import json
import os
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest

from badstate.blobs import BlobStore
from badstate.hosts import WORKER, Host, Worker, WorkerError
from badstate.protocol import JobInput, JobSpec, Limits, Step


@pytest.fixture
def worker(tmp_path):
    host = Host(alias="t", transport="local", root=str(tmp_path / "worker"))
    client = Worker(host, BlobStore(tmp_path / "blobs"))
    client.bootstrap()
    return client


def shell(text, **extra):
    return JobSpec(engine="t", inputs=[], steps=[Step(argv=["/bin/sh", "-c", text])], **extra)


def submit(worker, spec, attempt_id="attempt-1"):
    items = [{"attempt_id": attempt_id, "job": spec.wire(), "tools": {}}]
    return worker.call("submit", attempts=items)["attempts"][attempt_id]


def wait(worker, attempt_id="attempt-1", seconds=30):
    deadline = time.time() + seconds
    while time.time() < deadline:
        state = worker.call("status", ids=[attempt_id])["attempts"][attempt_id]
        if state["state"] != "running":
            return state
        time.sleep(0.05)
    raise AssertionError("the attempt did not end")


def output(worker, result, name="step0.stdout"):
    sha = next(item["sha256"] for item in result["outputs"] if item["path"] == name)
    return worker.blobs.get(sha).decode()


def test_a_job_runs_once_and_its_files_stay_until_the_ack(worker):
    spec = shell("date +%s%N; cat note.txt")
    sha = worker.blobs.put(b"hello")
    spec.inputs.append(JobInput(path="note.txt", sha256=sha))
    assert worker.push_blobs([sha]) == 1
    assert worker.push_blobs([sha]) == 0
    submit(worker, spec)
    assert wait(worker)["state"] == "done"
    first = worker.fetch(["attempt-1"])["attempt-1"]
    submit(worker, spec)
    assert worker.fetch(["attempt-1"])["attempt-1"] == first
    assert output(worker, first).endswith("hello")
    worker.call("ack", ids=["attempt-1"])
    assert worker.fetch(["attempt-1"]) == {}


def test_a_step_that_fails_ends_the_job(worker):
    spec = shell("exit 3")
    spec.steps.append(Step(argv=["/bin/sh", "-c", "echo second"]))
    submit(worker, spec)
    wait(worker)
    result = worker.fetch(["attempt-1"])["attempt-1"]
    assert [step["exit"] for step in result["steps"]] == [3]


def test_a_time_limit_ends_the_job(worker):
    submit(worker, shell("sleep 60", limits=Limits(wall_s=1)))
    wait(worker)
    assert worker.fetch(["attempt-1"])["attempt-1"]["outcome"] == "timeout"


def test_a_runner_that_dies_is_lost(worker):
    state = submit(worker, shell("sleep 60"))
    os.kill(state["pid"], signal.SIGKILL)
    assert wait(worker)["state"] == "lost"


def test_a_runner_that_dies_after_its_result_is_done(worker):
    """BP-001: a dead runner with a result must not look lost, or its result is deleted."""
    state = submit(worker, shell("echo hi"))
    wait(worker)
    directory = data_path(worker) / "attempt-1"
    stopped = {**state, "state": "running", "pid": 2**22 - 3}
    (directory / "state.json").write_text(json.dumps(stopped))
    assert worker.call("status", ids=["attempt-1"])["attempts"]["attempt-1"]["state"] == "done"
    assert "hi" in output(worker, worker.fetch(["attempt-1"])["attempt-1"])


def test_a_signal_after_the_result_does_not_discard_it(worker):
    """BP-001: SIGTERM during the cleanup writes `failed` next to a finished result."""
    submit(worker, shell("echo hi"))
    wait(worker)
    failed = {"state": "failed", "error": "SystemExit: cancelled"}
    (data_path(worker) / "attempt-1" / "state.json").write_text(json.dumps(failed))
    assert worker.call("status", ids=["attempt-1"])["attempts"]["attempt-1"]["state"] == "done"


def test_an_ack_names_only_attempts_that_are_gone(worker):
    """BP-002: a deletion that failed must not look complete."""
    submit(worker, shell("mkdir -p keep/inner && chmod 500 keep"))
    wait(worker)
    assert worker.call("ack", ids=["attempt-1"])["acked"] == ["attempt-1"]
    assert not (data_path(worker) / "attempt-1").exists()
    blocked = data_path(worker) / "attempt-2"
    blocked.mkdir()
    data_path(worker).chmod(0o500)
    try:
        assert worker.call("ack", ids=["attempt-2", "attempt-9"])["acked"] == ["attempt-9"]
    finally:
        data_path(worker).chmod(0o700)


def test_a_process_that_cannot_be_probed_is_alive(monkeypatch):
    """BP-001: a probe that fails is not a death."""
    spec = importlib.util.spec_from_file_location("bsworker", WORKER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    me = os.getpid()
    start = module.process_start(me)
    assert module.runner_is_alive(me, start)
    assert not module.runner_is_alive(me, "another start")
    assert module.runner_is_alive(me, None)
    monkeypatch.setattr(module, "process_start", lambda pid: None)
    assert module.runner_is_alive(me, start)


def data_path(worker):
    return Path(worker.root) / "attempts"


def test_results_do_not_contain_paths_of_this_machine(worker):
    submit(worker, shell("pwd; echo $HOME"))
    wait(worker)
    text = output(worker, worker.fetch(["attempt-1"])["attempt-1"])
    assert text.splitlines() == ["/job", "/job/.home"]


def test_a_job_cannot_use_the_network_or_read_the_home_directory(worker):
    if worker.facts["sandboxes"][0] == "none":
        pytest.skip("this machine has no sandbox")
    home = os.path.expanduser("~")
    probe = (
        f"ls {home} 2>&1 | head -1; (echo > /dev/tcp/1.1.1.1/53) 2>&1 && echo open || echo closed"
    )
    spec = JobSpec(engine="t", inputs=[], steps=[Step(argv=["/bin/bash", "-c", probe])])
    submit(worker, spec)
    wait(worker)
    text = output(worker, worker.fetch(["attempt-1"])["attempt-1"])
    assert text.strip().endswith("closed")
    assert "Operation not permitted" in text or "No such file" in text


def test_an_input_cannot_leave_the_job_directory(worker):
    sha = worker.blobs.put(b"x")
    worker.push_blobs([sha])
    spec = shell("true")
    spec.inputs.append(JobInput(path="../../escape", sha256=sha))
    submit(worker, spec)
    state = wait(worker)
    assert state["state"] == "failed" and "escapes" in state["error"]


def test_a_blob_must_match_its_digest(worker):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        info = tarfile.TarInfo("0" * 64)
        info.size = 3
        tar.addfile(info, io.BytesIO(b"bad"))
    with pytest.raises(WorkerError, match="digest"):
        worker._json(worker.call_raw("put", buffer.getvalue()))


def test_the_worker_needs_only_the_standard_library(tmp_path):
    run = [sys.executable, "-I", "-S", str(WORKER), str(tmp_path / "w"), "hello"]
    done = subprocess.run(run, input=b"{}", capture_output=True, check=True)
    assert json.loads(done.stdout)["protocol"] == 1
