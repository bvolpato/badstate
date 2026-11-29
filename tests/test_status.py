"""How attempts become verdicts. A small ledger on disk, with an engine that runs nothing."""

import json

import pytest

from badstate.blobs import BlobStore
from badstate.engines import ENGINES, Context
from badstate.ledger import Ledger
from badstate.records import Attempt, Outcome
from badstate.status import next_actions, system_status

CLAIM = """
id: T-001
title: Test
statement: The query has no model.
kind: invariant
origin: stated
checks:
  - id: z3
    title: Z3
    engine: smt
    subject: model
    config: {file: q.smt2, defines: {SAFE: [Bool, "true"]}}
    controls:
      - {id: unsafe, title: "wrong", set: {defines: {SAFE: [Bool, "false"]}}}
"""


@pytest.fixture
def ledger(tmp_path):
    base = tmp_path / "systems" / "t"
    (base / "claims").mkdir(parents=True)
    (base / "system.yaml").write_text("{slug: t, title: T, kind: toy, summary: S}")
    (base / "claims" / "T-001.yaml").write_text(CLAIM)
    (base / "q.smt2").write_text("(assert (not SAFE))")
    return Ledger(tmp_path)


def context(ledger, tmp_path):
    return Context(ledger.systems["t"], BlobStore(tmp_path / "blobs"))


def add(ledger, tmp_path, variant, verdict, host="a"):
    system = ledger.systems["t"]
    ctx = context(ledger, tmp_path)
    check = system.claims["T-001"].checks[0]
    cell = next(item for item in ENGINES["smt"].cells(check) if item.variant == variant)
    number = len(system.attempts("T-001"))
    system.write_attempt(
        Attempt(
            attempt_id=f"attempt-{number}",
            job_id=ENGINES["smt"].job(ctx, cell).job_id,
            run_id="r",
            claim="T-001",
            check="z3",
            variant=variant,
            role=cell.role,
            engine="smt",
            host=host,
            os="linux",
            arch="x",
            sandbox="none",
            tools={},
            inputs={},
            started=0,
            wall_ms=1,
            max_rss_mb=1,
            outcome=Outcome(verdict=verdict, strength="proved", summary=""),
        )
    )


def status(ledger, tmp_path):
    return system_status(context(ledger, tmp_path))["T-001"]


def test_no_attempt_is_open(ledger, tmp_path):
    assert status(ledger, tmp_path).verdict == "open"


def test_a_result_without_its_control_is_not_enough(ledger, tmp_path):
    add(ledger, tmp_path, "main", "holds")
    found = status(ledger, tmp_path)
    assert found.checks[0].verdict == "unproven-control"
    assert found.verdict == "open"


def test_a_control_that_passes_makes_the_check_vacuous(ledger, tmp_path):
    add(ledger, tmp_path, "main", "holds")
    add(ledger, tmp_path, "control:unsafe", "holds")
    assert status(ledger, tmp_path).verdict == "vacuous"


def test_holds_needs_both(ledger, tmp_path):
    add(ledger, tmp_path, "main", "holds")
    add(ledger, tmp_path, "control:unsafe", "refuted")
    assert status(ledger, tmp_path).verdict == "holds"
    assert status(ledger, tmp_path).checks[0].confirmations == 1


def test_two_hosts_that_disagree_are_a_conflict(ledger, tmp_path):
    add(ledger, tmp_path, "main", "holds", host="a")
    add(ledger, tmp_path, "main", "refuted", host="b")
    add(ledger, tmp_path, "control:unsafe", "refuted")
    assert status(ledger, tmp_path).verdict == "conflict"
    rows = next_actions(ledger, {"t": {"T-001": status(ledger, tmp_path)}})
    assert rows[0]["urgency"] == 0


def test_an_edit_makes_attempts_stale(ledger, tmp_path):
    add(ledger, tmp_path, "main", "holds")
    add(ledger, tmp_path, "control:unsafe", "refuted")
    (ledger.systems["t"].path / "q.smt2").write_text("(assert (not SAFE)) ; edited")
    found = status(ledger, tmp_path)
    assert found.verdict == "open"
    assert all(cell.stale == 1 for cell in found.checks[0].cells)


def test_a_review_becomes_stale_when_the_sentence_changes(ledger, tmp_path):
    system = ledger.systems["t"]
    claim = system.claims["T-001"]
    digest = system.statement_digest(claim, claim.checks[0])
    (system.path / "reviews").mkdir()
    review = {
        "claim": "T-001",
        "check": "z3",
        "digest": digest,
        "author": "a",
        "reader": "b",
        "verdict": "faithful",
        "notes": "n",
    }
    (system.path / "reviews" / "r.yaml").write_text(json.dumps(review))
    assert not status(ledger, tmp_path).checks[0].review_stale
    path = system.path / "claims" / "T-001.yaml"
    path.write_text(path.read_text().replace("has no model", "has a model"))
    assert status(Ledger(ledger.root), tmp_path).checks[0].review_stale
