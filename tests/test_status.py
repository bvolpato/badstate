"""How attempts become verdicts. A small ledger on disk, with an engine that runs nothing."""

import json

import pytest
from test_wins import add_claim

from badstate.blobs import BlobStore
from badstate.engines import ENGINES, Context
from badstate.ledger import Ledger
from badstate.protocol import Result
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


@pytest.mark.parametrize(
    ("verdict", "changes"),
    [
        ("holds", {"strength": "proved"}),
        ("holds", {"stats": {"cases": 0}}),
        ("refuted", {"counterexample": None}),
    ],
)
def test_invalid_legacy_harness_records_do_not_count(ledger, tmp_path, verdict, changes):
    add_claim(ledger, "other", "A-001", subject="code", verdict=verdict)
    system = Ledger(ledger.root).systems["other"]
    ctx = Context(system, BlobStore(tmp_path / "blobs"))
    for item in system.attempts("A-001"):
        if item.role == "main":
            item.outcome = item.outcome.model_copy(update=changes)
            path = system.write_attempt(item)
    original = path.read_bytes()
    check = system_status(ctx)["A-001"].checks[0]
    assert check.verdict == "inconclusive" and check.controls == "passed"
    assert check.confirmations == 0 and check.strength is None
    assert path.read_bytes() == original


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


TLA = """
id: T-002
title: Counter
statement: The counter is small.
kind: invariant
origin: stated
checks:
  - id: tlc
    title: TLC
    engine: tlc
    subject: model
    config: {module: M.tla, invariants: [Small]}
    controls:
      - {id: wrong, title: "wrong", set: {invariants: [Wrong]}}
"""


@pytest.fixture
def model(ledger):
    base = ledger.root / "systems" / "t"
    (base / "claims" / "T-002.yaml").write_text(TLA)
    (base / "M.tla").write_text("---- MODULE M ----\n====\n")
    return Ledger(ledger.root)


def ran(model, tmp_path, checker, variant, verdict, host="a", distinct=3):
    """Record what one checker found for one run of the model."""
    system, ctx, engine = model.systems["t"], context(model, tmp_path), ENGINES["tlc"]
    check = system.claims["T-002"].checks[0]
    cell = next(item for item in engine.cells(check) if item.variant == variant)
    spec = engine.job(ctx, cell) if checker == "tlc" else engine.others(ctx, cell)[checker]
    number = len(system.attempts("T-002"))
    system.write_attempt(
        Attempt(
            attempt_id=f"attempt-{number}",
            job_id=spec.job_id,
            run_id="r",
            claim="T-002",
            check="tlc",
            variant=variant,
            role=cell.role,
            engine="tlc",
            host=host,
            os="linux",
            arch="x",
            sandbox="none",
            tools=spec.tool_versions,
            inputs={},
            started=0,
            wall_ms=1,
            max_rss_mb=1,
            outcome=Outcome(
                verdict=verdict, strength="bounded", summary="", stats={"distinct": distinct}
            ),
        )
    )


def found(model, tmp_path):
    return system_status(context(model, tmp_path))["T-002"].checks[0]


def test_another_checker_cannot_make_or_confirm_a_verdict(model, tmp_path):
    ran(model, tmp_path, "everystate", "main", "holds")
    ran(model, tmp_path, "everystate", "control:wrong", "refuted")
    assert found(model, tmp_path).verdict == "not-run"
    ran(model, tmp_path, "tlc", "main", "holds", host="b")
    ran(model, tmp_path, "tlc", "control:wrong", "refuted", host="b")
    check = found(model, tmp_path)
    assert check.verdict == "holds" and check.confirmations == 1
    assert all(cell.stale == 0 for cell in check.cells)


@pytest.mark.parametrize(
    ("verdict", "distinct", "conflict"),
    [("holds", 3, ""), ("holds", 2, "explored 2"), ("refuted", 2, "found refuted")],
)
def test_another_checker_can_contradict_a_verdict(model, tmp_path, verdict, distinct, conflict):
    ran(model, tmp_path, "tlc", "main", "holds")
    ran(model, tmp_path, "tlc", "control:wrong", "refuted")
    ran(model, tmp_path, "everystate", "main", verdict, distinct=distinct)
    check = found(model, tmp_path)
    assert check.verdict == ("conflict" if conflict else "holds")
    assert conflict in check.conflict


def test_a_control_on_which_checkers_disagree_is_not_a_passed_control(model, tmp_path):
    ran(model, tmp_path, "tlc", "main", "holds")
    ran(model, tmp_path, "tlc", "control:wrong", "refuted")
    ran(model, tmp_path, "everystate", "control:wrong", "holds")
    check = found(model, tmp_path)
    assert check.verdict == "conflict"
    assert "control:wrong" in check.conflict


def test_a_checker_that_does_not_finish_contradicts_nothing(model, tmp_path):
    ran(model, tmp_path, "tlc", "main", "holds")
    ran(model, tmp_path, "tlc", "control:wrong", "refuted")
    ran(model, tmp_path, "everystate", "main", "inconclusive", distinct=1)
    assert found(model, tmp_path).verdict == "holds"


def test_a_random_run_has_no_second_checker(model, tmp_path):
    check = model.systems["t"].claims["T-002"].checks[0]
    check.config["simulate"], check.config["seed"] = 10, 1
    cell = ENGINES["tlc"].cells(check)[0]
    assert ENGINES["tlc"].others(context(model, tmp_path), cell) == {}


def test_a_model_without_a_state_says_nothing(model, tmp_path):
    system, ctx, engine = model.systems["t"], context(model, tmp_path), ENGINES["tlc"]
    cell = engine.cells(system.claims["T-002"].checks[0])[0]

    def said(states):
        text = (
            "@!@!@STARTMSG 2193:0 @!@!@\nModel checking completed. No error has been found.\n"
            "@!@!@ENDMSG 2193 @!@!@\n@!@!@STARTMSG 2199:0 @!@!@\n"
            f"{states} states generated, {states} distinct states found, 0 states left on queue.\n"
            "@!@!@ENDMSG 2199 @!@!@\n"
        )
        sha = ctx.blobs.put(text.encode())
        result = Result(
            protocol=1,
            job_id="j",
            attempt_id="a",
            outcome="exited",
            steps=[{"state": "exited", "exit": 0, "wall_ms": 1}],
            outputs=[{"path": "step0.stdout", "sha256": sha, "size": len(text)}],
            sandbox="none",
            os="linux",
            arch="x",
            tools={"tla2tools": "1"},
            started=0,
            ended=1,
            cpu_ms=1,
            max_rss_mb=1,
        )
        return engine.interpret(ctx, cell, result).verdict

    assert said(4) == "holds"
    assert said(0) == "inconclusive"
