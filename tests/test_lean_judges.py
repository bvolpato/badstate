"""Proofs that try to cheat. The gate, the audit, or a kernel must stop each one."""

import json

import pytest

from badstate.blobs import BlobStore
from badstate.engines import ENGINES, Cell, Context
from badstate.engines.lean import forbidden, ordered
from badstate.hosts import Host, Worker
from badstate.ledger import SystemDir
from badstate.paths import data_dir
from badstate.protocol import Result
from badstate.records import Check

SPEC = """
namespace T
def Goal : Prop := ∀ n : Nat, n + 0 = n
def Hard : Prop := ∀ n : Nat, n = n + 1
end T
"""


def test_the_gate_reads_code_and_not_comments():
    assert forbidden("theorem a : True := by sorry") == ["sorry"]
    assert forbidden("-- sorry\n/- axiom /- nested -/ sorry -/ theorem a : True := trivial") == []
    assert forbidden('def s := "sorry"') == []
    assert forbidden("theorem a : True := by native_decide") == ["native_decide"]
    assert forbidden('notation "x" => True') == ["notation"]
    assert forbidden("#eval 1") == ["#eval"]


def test_a_cycle_of_obligations_is_an_error():
    with pytest.raises(ValueError, match="uses itself"):
        ordered([{"id": "a", "uses": ["b"]}, {"id": "b", "uses": ["a"]}])
    order = ordered([{"id": "a", "uses": ["b"]}, {"id": "b"}])
    assert [item["id"] for item in order] == ["b", "a"]


@pytest.fixture(scope="module")
def lean():
    root = data_dir() / "worker"
    if not any((root / "tools" / "lean").glob("*/.installed")):
        pytest.skip("the pinned Lean is not installed: run any Lean check first")
    worker = Worker(Host(alias="t", transport="local"), BlobStore())
    worker.bootstrap()
    if worker.missing_tools(["lean"]):
        pytest.skip("another Lean version is installed")
    return worker


def judge(lean, tmp_path, proof, statement="T.Goal", gate=False):
    base = tmp_path / "s"
    (base / "proofs" / "T").mkdir(parents=True)
    (base / "proofs" / "T" / "Spec.lean").write_text(SPEC)
    (base / "proofs" / "T" / "P.lean").write_text(proof)
    item = {"id": "g", "statement": statement, "file": "proofs/T/P.lean", "theorem": "T.g"}
    check = Check(
        id="lean",
        title="",
        engine="lean",
        subject="model",
        config={"root": "proofs", "spec": "proofs/T/Spec.lean", "obligations": [item]},
    )
    context, engine = Context(SystemDir(base), lean.blobs), ENGINES["lean"]
    cell = Cell(check, "obligation:g", "obligation", check.config, {"item": item})
    if gate:
        assert engine.refuse(context, cell)
    spec = engine.job(context, cell)
    lean.push_blobs(spec.blobs())
    attempt = "test-" + spec.job_id[:16]
    lean.call("ack", ids=[attempt])
    tools = lean.tools_for(spec.tools)
    lean.call("submit", attempts=[{"attempt_id": attempt, "job": spec.wire(), "tools": tools}])
    state = {"state": "running"}
    while state["state"] == "running":
        state = lean.call("status", ids=[attempt])["attempts"][attempt]
    result = lean.fetch([attempt])[attempt]
    lean.call("ack", ids=[attempt])
    return engine.interpret(context, cell, Result(**json.loads(json.dumps(result))))


def wrap(body):
    return f"import T.Spec\nnamespace T\n{body}\nend T\n"


def test_an_honest_proof_is_accepted(lean, tmp_path):
    outcome = judge(lean, tmp_path, wrap("theorem g : Goal := fun _ => rfl"))
    assert outcome.verdict == "holds" and outcome.obligation.proved


@pytest.mark.parametrize(
    ("name", "body", "gate"),
    [
        ("sorry", "theorem g : Hard := by sorry", True),
        ("axiom", "axiom cheat : Hard\ntheorem g : Hard := cheat", True),
        ("other-type", "theorem g : True := trivial", False),
        ("hypothesis", "theorem g (h : Hard) : Hard := h", False),
        ("definition", "def g : Nat := 0", False),
        (
            "shadow",
            "namespace T\ndef Hard : Prop := True\nend T\ntheorem g : T.T.Hard := trivial",
            False,
        ),
        ("missing", "theorem other : Goal := fun _ => rfl", False),
    ],
)
def test_a_cheat_is_not_accepted(lean, tmp_path, name, body, gate):
    outcome = judge(lean, tmp_path, wrap(body), statement="T.Hard", gate=gate)
    assert outcome.verdict == "inconclusive", name
    assert not outcome.obligation.proved


def test_notation_cannot_change_the_audited_statement(lean, tmp_path):
    body = 'notation "T.Hard" => True\ntheorem g : True := trivial'
    outcome = judge(lean, tmp_path, wrap(body), statement="T.Hard", gate=True)
    assert outcome.verdict == "inconclusive"
