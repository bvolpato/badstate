"""The queue keeps completed work when the last job needs more free CPUs."""

from types import SimpleNamespace

import pytest

from badstate import runner
from badstate.hosts import Host
from badstate.ledger import Ledger
from badstate.protocol import JobSpec, Limits, Step
from badstate.queue import Queue


@pytest.fixture
def queue(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    return Queue(tmp_path / "queue.db")


def job(cpus=4, **settings):
    return JobSpec(
        engine="test", inputs=[], steps=[Step(argv=["test"])], limits=Limits(cpus=cpus), **settings
    )


def simulate(queue, monkeypatch, loads):
    host = Host(alias="t", max_slots=4, max_load=1)
    elapsed = []
    clock = SimpleNamespace(sleep=elapsed.append, monotonic=lambda: sum(elapsed))
    monkeypatch.setattr(runner, "time", clock)
    calls = []

    def run(controller, run_id, collect=None):
        assert not controller.stop.is_set()
        controller.stop.set()
        load = loads[min(len(calls), len(loads) - 1)]
        calls.append(run_id)
        facts = {
            "load1": load,
            "cpus": 16,
            "os": "linux",
            "arch": "aarch64",
            "has_cc": False,
            "tools": [],
        }
        controller.facts[host.alias] = facts
        slots = controller._slots(host, facts, 0)
        for attempt, spec in queue.lease(run_id, host.alias, slots, lambda spec: True):
            queue.record(attempt, {"job_id": spec.job_id})
        return queue.progress(run_id)

    monkeypatch.setattr(runner.Controller, "run", run)
    counts, _ = runner.resume(Ledger(queue.path.parent), "r", {"t": host}, queue_path=queue.path)
    return counts, calls, sum(elapsed)


def test_retry_finishes_remaining_work_without_enqueuing_again(queue, monkeypatch):
    queue.enqueue("r", job(1), "")
    queue.enqueue("r", job(), "")
    counts, calls, _ = simulate(queue, monkeypatch, [14, 0])
    assert counts["done"] == 2 and calls == ["r", "r"]
    assert len(queue.results("r")) == 2
    assert sum(row["type"] == "Enqueue" for row in queue.events("r")) == 2


@pytest.mark.parametrize(
    ("spec", "options"),
    [
        (job(), {"confirm": 2}),
        (job(), {"skip": ["t"]}),
        (job(5), {}),
        (job(needs=["cc"]), {}),
        (job(tools=["python"]), {}),
    ],
)
def test_lower_load_cannot_finish_the_job(queue, monkeypatch, spec, options):
    queue.enqueue("r", spec, "", **options)
    counts, calls, waited = simulate(queue, monkeypatch, [14])
    assert counts["open"] == 1 and calls == ["r"] and waited == 0


def test_persistent_load_has_a_deadline(queue, monkeypatch):
    queue.enqueue("r", job(), "")
    counts, calls, waited = simulate(queue, monkeypatch, [14])
    assert counts["open"] == 1 and len(calls) > 1 and waited == runner.BUSY_S


def test_fast_runs_have_distinct_ids(queue, tmp_path, monkeypatch):
    monkeypatch.setattr(runner.time, "strftime", lambda *args: "20000101-000000")
    ids = [runner.run(Ledger(tmp_path), [], queue_path=queue.path).run_id for _ in range(2)]
    assert ids[0] != ids[1]


def test_work_claimed_by_another_run_does_not_count_as_complete(queue, tmp_path, monkeypatch):
    from test_wins import add_claim

    ledger = Ledger(tmp_path / "ledger")
    add_claim(ledger, "one", "A-001")

    def prepare(hosts, specs, blobs, log):
        for spec in specs:
            queue.enqueue("other", spec, "")
        return {}

    monkeypatch.setattr(runner, "prepare", prepare)
    monkeypatch.setattr(runner.Controller, "run", lambda _, run_id, collect: queue.progress(run_id))
    report = runner.run(
        ledger, [ledger.find("A-001")], hosts={"t": Host("t")}, force=True, queue_path=queue.path
    )
    assert report.counts["open"] == 2
