"""A private ledger can verify its records offline without rerunning a job."""

import pytest

from badstate import recheck, toolchains
from badstate.blobs import BlobStore
from badstate.canon import digest
from badstate.engines import ENGINES, Context
from badstate.ledger import Ledger
from badstate.paths import state_dir
from badstate.protocol import Result
from badstate.queue import Queue
from badstate.runner import Work, build_attempt


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    base = tmp_path / "systems" / "example"
    (base / "claims").mkdir(parents=True)
    (base / "system.yaml").write_text("{slug: example, title: T, kind: toy, summary: S}")
    (base / "claims/X.yaml").write_text(
        "id: X\ntitle: Test\nstatement: True for one input.\nkind: invariant\norigin: stated\n"
        "checks:\n  - {id: run, title: Test, engine: python, subject: code, config: {script: t.py}}\n"
    )
    (base / "t.py").write_text('raise RuntimeError("Do not execute")')
    ledger = Ledger(tmp_path)
    system, claim = ledger.find("X")
    blobs = BlobStore()
    context = Context(system, blobs)
    cell = ENGINES["python"].cells(claim.checks[0])[0]
    spec = ENGINES["python"].job(context, cell)
    queue = Queue(state_dir(ledger.root) / "queue.db")
    queue.enqueue("r", spec, "test", 1)
    aid, _ = queue.lease("r", "test", 1, lambda _: True)[0]
    stdout = b'BADSTATE {"verdict":"holds","strength":"sampled","summary":"Checked","cases":1}'
    result = Result(
        protocol=1,
        job_id=spec.job_id,
        attempt_id=aid,
        outcome="exited",
        steps=[{"state": "exited", "exit": 0, "wall_ms": 0}],
        outputs=[
            {"path": f"step0.{name}", "sha256": blobs.put(data), "size": len(data)}
            for name, data in (("stdout", stdout), ("stderr", b""))
        ],
        sandbox="none",
        os="linux",
        arch="aarch64",
        started=0,
        ended=1,
        cpu_ms=0,
        max_rss_mb=0,
        tools={"python": toolchains.resolve("python", "linux", "aarch64")["sha256"]},
    )
    queue.record(aid, result.model_dump())
    queue.db.close()
    work = Work(context, claim, cell, spec, [])
    attempt = build_attempt(work, {"host": "test"}, result, "r")
    system.write_attempt(attempt)
    return ledger, [(system, claim)], attempt, blobs.path(result.outputs[0].sha256)


def test_recheck_reads_current_job_and_original_queue(recorded):
    ledger, targets, attempt, _ = recorded
    system, _ = targets[0]
    attempt.outcome.summary = "Older wording"
    system.write_attempt(attempt)
    assert recheck.verify(ledger, targets) == (1, [])
    db = state_dir(ledger.root) / "queue.db"
    old = db.parents[2] / "queue.db"
    db.rename(old)
    assert recheck.verify(ledger, targets) == (1, [])
    old.unlink()
    assert "local queue" in recheck.verify(ledger, targets)[1][0]
    assert not old.exists() and not db.exists()
    system.file("t.py").write_text("# changed")
    count, errors = recheck.verify(ledger, targets)
    assert count == 0 and "No current" in errors[0]


def test_recheck_rejects_changed_metadata_and_outcomes(recorded):
    ledger, targets, attempt, _ = recorded
    system, _ = targets[0]
    attempt.outcome.stats["cases"] = 2
    system.write_attempt(attempt)
    assert "stats" in recheck.verify(ledger, targets)[1][0]
    attempt.outcome.stats["cases"] = 1
    attempt.host = "other"
    system.write_attempt(attempt)
    assert "metadata" in recheck.verify(ledger, targets)[1][0]


def test_recheck_refuses_corrupt_or_missing_output_without_printing_it(recorded):
    ledger, targets, _, path = recorded
    path.write_text("private data")
    count, errors = recheck.verify(ledger, targets)
    assert count == 1 and "checksum" in errors[0] and "private data" not in errors[0]
    path.unlink()
    assert "Missing" in recheck.verify(ledger, targets)[1][0]


def test_recheck_does_not_fetch_or_trust_a_changed_source_archive(recorded, monkeypatch):
    ledger, targets, _, _ = recorded
    system, claim = targets[0]
    claim.checks[0].config["pinned"] = True
    monkeypatch.setattr("badstate.engines.harness.pinned_archive", lambda *_: pytest.fail())
    assert "local inputs" in recheck.verify(ledger, targets)[1][0]
    source = system.system.source
    blobs = BlobStore()
    sha = blobs.put(b"archive")
    blobs.name(digest([source.repo, source.commit, source.include]), sha)
    blobs.path(sha).write_bytes(b"wrong")
    assert "archive checksum" in recheck.verify(ledger, targets)[1][0]
