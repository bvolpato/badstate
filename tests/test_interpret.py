"""A conclusive result needs complete, consistent evidence from the checker."""

import json

import pytest

from badstate.blobs import BlobStore
from badstate.engines import ENGINES, Cell, Context
from badstate.ledger import SystemDir
from badstate.protocol import Result
from badstate.records import Check


@pytest.fixture
def read(tmp_path):
    context = Context(SystemDir(tmp_path), BlobStore(tmp_path / "blobs"))

    def interpret(engine, text, config=None, exits=(0,), at=0, truncated=False):
        config = config or {}
        check = Check(id="test", title="", engine=engine, subject="model", config=config)
        cell = Cell(check, "assembly" if engine == "lean" else "main", "main", config)
        output = {"path": f"step{at}.stdout", "size": len(text), "truncated": truncated}
        result = Result(
            protocol=1,
            job_id="j",
            attempt_id="a",
            outcome="exited",
            steps=[{"state": "exited", "exit": code, "wall_ms": 0} for code in exits],
            outputs=[dict(output, sha256=context.blobs.put(text.encode()))],
            sandbox="none",
            os="linux",
            arch="arm",
            tools={},
            started=0,
            ended=1,
            cpu_ms=0,
            max_rss_mb=0,
        )
        return ENGINES[engine].interpret(context, cell, result)

    return interpret


def test_harness_needs_a_sample_or_a_witness(read):
    def check(**extra):
        row = {"verdict": "holds", "summary": "Compared.", "strength": "sampled", **extra}
        return read("python", "BADSTATE " + json.dumps(row)).verdict

    assert check(cases=1) == "holds"
    assert check(executions=2, strength="bounded") == "holds"
    assert check() == check(cases=0) == check(cases=True) == "inconclusive"
    assert check(cases=1, strength="proved") == "inconclusive"
    assert check(verdict="refuted", cases=1) == "inconclusive"
    assert check(verdict="refuted", steps=[{"action": ""}]) == "inconclusive"
    assert check(verdict="refuted", counterexample={"x": 0}) == "refuted"
    assert check(verdict="refuted", counterexample={"x": float("nan")}) == "inconclusive"


def test_success_text_cannot_hide_an_unfinished_job(read):
    text = 'BADSTATE {"verdict":"holds","summary":"Checked","strength":"sampled","cases":1}'
    assert read("python", text, exits=()).verdict == "inconclusive"
    assert read("python", text, truncated=True).verdict == "inconclusive"
    duplicate = text.replace('"cases":1', '"cases":0,"cases":1')
    assert read("python", duplicate).verdict == "inconclusive"
    assert read("cargo", text).verdict == "inconclusive"
    assert read("cargo", text, exits=(0, 1, 0, 0), at=3).verdict == "inconclusive"


def test_z3_must_answer_once_and_return_the_requested_values(read):
    def check(text, code=0):
        return read("smt", text, {"show": ["n"]}, (code,))

    assert check('unsat\n(error "line 5 column 8: model is not available")', 1).verdict == "holds"
    assert check("unsat\nsat").verdict == "inconclusive"
    assert check("unsat", -9).verdict == "inconclusive"
    assert check("sat").verdict == "inconclusive"
    assert check("sat\n((other 4))").verdict == "inconclusive"
    assert check("sat\n((n (- 1)))").counterexample == {"n": "(- 1)"}


def message(code, text):
    return f"@!@!@STARTMSG {code}:0 @!@!@\n{text}\n@!@!@ENDMSG {code} @!@!@\n"


def test_model_search_must_check_a_property_and_empty_the_queue(read):
    done = message(2193, "Model checking completed.")
    stats = "4 states generated, 4 distinct states found, {} states left on queue."
    config = {"invariants": ["OK"]}
    assert read("tlc", done, config).verdict == "inconclusive"
    assert read("tlc", done + message(2199, stats.format(0))).verdict == "inconclusive"
    assert read("tlc", done + message(2199, stats.format(1)), config).verdict == "inconclusive"


def test_tlc_requires_a_witness_and_handles_initial_violations(read):
    config = {"invariants": ["OK"]}
    initial = message(2107, "Invariant OK is violated by the initial state:\nx = 3")
    assert read("tlc", initial, config, (12,)).trace.steps[0].state == {"x": 3}
    assert read("tlc", initial, config, (-9,)).verdict == "inconclusive"
    missing = message(2110, "Invariant OK is violated.")
    assert read("tlc", missing, config, (12,)).verdict == "inconclusive"


def test_trace_validation_checks_that_the_search_could_cover_the_log(read, tmp_path):
    (tmp_path / "events.json").write_text('{"events":[{"type":"step"},{"type":"step"}]}')
    config = {"events": "events.json"}
    done = message(2193, "Model checking completed.")
    stats = message(2199, "2 states generated, 2 distinct states found, 0 states left on queue.")
    depth = message(2194, "The depth of the complete state graph search is 2.")
    assert read("trace", done + stats + depth, config).verdict == "inconclusive"
    config["mutate"] = [{"kind": "drop", "type": "step"}]
    assert read("trace", done + stats + depth, config).verdict == "holds"


def test_lean_needs_one_audit_per_theorem_from_the_audit_step(read):
    config = {"obligations": [{"id": "a", "file": "A.lean"}]}
    audit = {
        "id": "a",
        "theorem": "BadstateFinal.a",
        "type": "Goal",
        "isTheorem": True,
        "axioms": [],
    }
    text = "BADSTATE " + json.dumps(audit)
    exits = (0,) * 7
    assert read("lean", text, config, exits, at=3).verdict == "holds"
    for bad in (text + "\n" + text, text.replace("Final.a", "Final.b"), "BADSTATE {}"):
        assert read("lean", bad, config, exits, at=3).verdict == "inconclusive"
    assert read("lean", text, config, exits, at=0).verdict == "inconclusive"
    config["obligations"][0]["control"] = True
    assert read("lean", text, config, exits, at=3).verdict == "inconclusive"
