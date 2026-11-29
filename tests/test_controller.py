"""The real controller and the real worker on this machine, with faults between them."""

import os
import signal
import time

import pytest

from badstate.blobs import BlobStore
from badstate.controller import Controller
from badstate.hosts import Host, TransportError, Worker, WorkerError
from badstate.protocol import JobSpec, Step
from badstate.queue import Queue


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    host = Host(
        alias="t", transport="local", root=str(tmp_path / "worker"), max_slots=4, min_slots=4
    )
    queue, blobs = Queue(tmp_path / "queue.db"), BlobStore(tmp_path / "blobs")
    return host, queue, blobs


def shell(text):
    return JobSpec(engine="t", inputs=[], steps=[Step(argv=["/bin/sh", "-c", text])])


def controller(setup):
    host, queue, blobs = setup
    return Controller({"t": host}, queue, blobs, log=lambda line: None)


def start(setup, spec):
    """Do what a controller does, and then stop as if it was killed."""
    host, queue, blobs = setup
    worker = Worker(host, blobs)
    worker.bootstrap()
    queue.enqueue("r", spec, "")
    [(attempt_id, _)] = queue.lease("r", "t", 1, lambda spec: True)
    items = [{"attempt_id": attempt_id, "job": spec.wire(), "tools": {}}]
    state = worker.call("submit", attempts=items)["attempts"][attempt_id]
    queue.started(attempt_id)
    return worker, attempt_id, state


def test_a_new_controller_adopts_a_running_attempt(setup):
    _, attempt_id, _ = start(setup, shell("sleep 1; echo hi"))
    counts = controller(setup).run("r")
    assert counts["done"] == 1
    assert [row["attempt_id"] for row in setup[1].results("r")] == [attempt_id]


def test_a_new_controller_ends_an_attempt_whose_runner_died(setup):
    """BP-002: the first controller left such an attempt open, and its job never ended."""
    worker, attempt_id, state = start(setup, shell("sleep 2"))
    os.kill(state["pid"], signal.SIGKILL)
    time.sleep(0.2)
    counts = controller(setup).run("r")
    assert counts["done"] == 1
    assert setup[1].state(attempt_id) == "failed"
    assert worker.call("hello")["attempts"] == {}


def test_a_worker_error_does_not_discard_a_running_attempt(setup, monkeypatch):
    """BP-001: the first controller failed every attempt of the host, and then deleted its files."""
    start(setup, shell("sleep 1; echo hi"))
    real, failed = Worker.call, {"count": 0}

    def flaky(self, command, timeout=120, **request):
        if command == "status" and failed["count"] < 2:
            failed["count"] += 1
            raise WorkerError("t: disk is full")
        return real(self, command, timeout, **request)

    monkeypatch.setattr(Worker, "call", flaky)
    counts = controller(setup).run("r")
    assert failed["count"] == 2
    assert counts["done"] == 1
    assert [row["state"] for row in setup[1].results("r")] == ["recorded"]


def test_a_failed_deletion_is_tried_again_by_the_same_controller(setup, monkeypatch):
    """BP-002: files of a recorded attempt must not stay until another controller starts."""
    host, queue, blobs = setup
    queue.enqueue("r", shell("echo hi"), "")
    queue.enqueue("r", shell("sleep 2"), "")
    real, failed = Worker.call, {"count": 0}

    def flaky(self, command, timeout=120, **request):
        if command == "ack" and failed["count"] < 1:
            failed["count"] += 1
            raise TransportError("t: no answer")
        return real(self, command, timeout, **request)

    monkeypatch.setattr(Worker, "call", flaky)
    controller(setup).run("r")
    assert failed["count"] == 1
    assert all(row["acked"] for row in queue.results("r"))
    worker = Worker(host, blobs)
    assert worker.bootstrap()["attempts"] == {}
