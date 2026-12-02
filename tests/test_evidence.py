"""A recorded verdict, confirmation and a contract judgment answer different questions."""

import json

import pytest
from test_status import found, ran
from test_status import ledger as ledger
from test_status import model as model
from test_wins import add_claim
from typer.testing import CliRunner

from badstate import assessment, snapshot, wins
from badstate.cli import app, select
from badstate.engines import ENGINES
from badstate.ledger import Ledger, LedgerError, exclusive_edit
from badstate.public import public_claim, public_index
from badstate.records import Trace
from badstate.status import CellStatus
from badstate.steering import add_note


def test_an_empty_matrix_never_holds_and_missing_cases_have_zero_confirmations(model, tmp_path):
    ran(model, tmp_path, "tlc", "main", "refuted")
    ran(model, tmp_path, "tlc", "control:wrong", "refuted")
    check = found(model, tmp_path)
    check.cells.append(CellStatus(check.cells[0].cell, "other", [], 0))
    assert check.verdict == "refuted" and check.confirmations == 0
    check.cells = check.of_role("control")
    assert check.verdict == "not-run"


def test_an_external_bug_needs_source_or_a_recorded_project_tool(tmp_path):
    add_claim(Ledger(tmp_path), "one", "A-001", verdict="refuted", subject="code")
    item = pick(tmp_path)
    item.system.system.source.type = "git"
    item.system.system.source.commit = "d" * 40
    main = item.checks[0].of_role("main")[0]
    main.cell.config["tools"] = ["python"]
    assert assessment.objection(item, "bug")
    digest = "b" * 64
    item.system.file("tools.toml").write_text(
        f'[product]\nversion = "1.0"\n[product.any]\nsha256 = "{digest}"\n'
    )
    main.cell.config["tools"] = ["product"]
    for attempt in main.conclusive:
        attempt.tools["product"] = "1.0"
    assert not assessment.objection(item, "bug")
    main.conclusive[0].tools["product"] = "0.9"
    assert assessment.objection(item, "bug")


def test_two_complete_searches_must_agree_on_state_count(model, tmp_path):
    ran(model, tmp_path, "tlc", "main", "holds", host="a", distinct=3)
    ran(model, tmp_path, "tlc", "main", "holds", host="b", distinct=2)
    assert found(model, tmp_path).verdict == "conflict"


def test_a_later_pass_on_the_same_host_does_not_hide_or_prune_a_failure(
    model, tmp_path, monkeypatch
):
    monkeypatch.setenv("BADSTATE_LEDGER", str(tmp_path))
    ran(model, tmp_path, "tlc", "main", "refuted")
    ran(model, tmp_path, "tlc", "main", "holds")
    ran(model, tmp_path, "tlc", "control:wrong", "refuted")
    assert CliRunner().invoke(app, ["prune", "--apply"]).exit_code == 0
    check = found(Ledger(tmp_path), tmp_path)
    [cell] = check.of_role("main")
    assert cell.verdict == "conflict" and check.confirmations == 0
    assert cell.best.outcome.verdict == "refuted" and len(cell.conclusive) == 2


def test_parking_skips_bulk_work_without_changing_recorded_evidence(ledger):
    add_note(ledger, "T-001", "park")
    assert not select(ledger, []) and not select(ledger, ["t"])
    assert len(select(ledger, ["T-001"])) == 1
    states = snapshot.statuses(ledger)
    view = snapshot.index(ledger, states, live=True)
    assert view["systems"][0]["parked"] == 1
    assert not view["systems"][0]["claims"] and not view["next"]
    assert snapshot.index(ledger, states, live=False)["systems"][0]["claims"]
    add_note(ledger, "t/T-001", "clear")
    assert len(select(ledger, [])) == 1


def test_interactive_edits_wait_for_the_driver(ledger, monkeypatch):
    monkeypatch.setenv("BADSTATE_LEDGER", str(ledger.root))
    args = ["assess", "T-001", "--kind", "unresolved", "--reason", "No runs yet."]
    with exclusive_edit(ledger.root):
        with pytest.raises(LedgerError, match="Another writer"):
            add_note(ledger, "T-001", "park")
        assert CliRunner().invoke(app, args).exit_code != 0
    assert not Ledger(ledger.root).systems["t"].assessments
    assert CliRunner().invoke(app, args).exit_code == 0


def test_negative_control_must_fail_for_the_named_reason_on_every_host(model, tmp_path):
    system = model.systems["t"]
    claim = system.claims["T-002"]
    rule = claim.checks[0]
    before = system.statement_digest(claim, rule)
    for host in ("a", "b"):
        ran(model, tmp_path, "tlc", "main", "holds", host=host)
        ran(model, tmp_path, "tlc", "control:wrong", "refuted", host=host)
    rule.controls[0].violated = "Wrong"
    check = found(model, tmp_path)
    assert system.statement_digest(claim, rule) != before
    [control] = check.of_role("control")
    assert len(control.conclusive) == 2 and check.verdict == "vacuous"
    for attempt in control.conclusive:
        attempt.outcome.trace = Trace(
            steps=[{"index": 1, "action": "Init", "state": {}}], violated="Wrong"
        )
    assert check.verdict == "holds"
    control.conclusive[0].outcome.trace.violated = "Unrelated"
    assert check.verdict == "vacuous" and "Unrelated" in control.control_error


def test_a_different_control_file_is_part_of_the_review(model):
    system = model.systems["t"]
    claim = system.claims["T-002"]
    check = claim.checks[0]
    check.controls[0].set["module"] = "other.tla"
    system.file("other.tla").write_text("original")
    before = system.statement_digest(claim, check)
    system.file("other.tla").write_text("changed")
    assert before != system.statement_digest(claim, check)
    check.matrix = {"x": [1, 1]}
    with pytest.raises(LedgerError, match="duplicate"):
        ENGINES["tlc"].cells(check)


def pick(root):
    return snapshot.statuses(Ledger(root))["one"]["A-001"]


def test_assessment_never_promotes_models_and_tracks_edits(tmp_path, monkeypatch):
    monkeypatch.setenv("BADSTATE_LEDGER", str(tmp_path))
    add_claim(Ledger(tmp_path), "one", "A-001", verdict="refuted")
    with pytest.raises(LedgerError, match="code counterexample"):
        assessment.save(pick(tmp_path), "bug", "The model failed.")
    runner = CliRunner()
    args = ["assess", "A-001", "--kind", "expected", "--reason", "A private hypothesis."]
    assert runner.invoke(app, args).exit_code == 0
    verdict = runner.invoke(app, ["status", "--strict", "--json"])
    assert verdict.exit_code == 0
    assert json.loads(verdict.output)[0]["assessment"]["kind"] == "expected"
    info = pick(tmp_path)
    path = info.system.path / "explain" / "A-001.yaml"
    path.write_text(path.read_text().replace("It holds.", "A new interpretation."))
    verdict = runner.invoke(app, ["status", "--strict", "--json"])
    assert verdict.exit_code == 1
    item = json.loads(verdict.output)[0]
    assert item["assessment"]["stale"] and item["verdict"] == "refuted" and not item["gaps"]
    view = snapshot.index(Ledger(tmp_path), {"one": {"A-001": info}}, live=False)
    assert "private hypothesis" not in json.dumps(public_index(view, {"one"}))
    assert "private hypothesis" not in json.dumps(public_claim(snapshot.claim_detail("one", info)))


def test_a_witness_and_opposite_control_are_required_for_bug_label(tmp_path):
    add_claim(Ledger(tmp_path), "one", "A-001", verdict="refuted", subject="code")
    item = pick(tmp_path)
    check = item.checks[0]
    main, control = check.cells
    main.best.outcome.counterexample = {"n": 2**63 - 1}
    assert not assessment.objection(item, "bug")
    view = snapshot.cell_data(item, check, main)
    assert view["outcome"]["counterexample"]["n"] == "9223372036854775807"
    main.cell.config["slice"] = {"patch": [{"find": "x"}]}
    assert assessment.objection(item, "bug")
    main.cell.config.update(slice={"files": {"a.py": "a.py"}}, overlay={"a.py": "other.py"})
    assert assessment.objection(item, "bug")
    del main.cell.config["overlay"]
    del main.cell.config["slice"]
    control.cell.extra["expect"] = "refuted"
    assert not check.opposing_control and assessment.objection(item, "bug")
    control.attempts.clear()
    assert not item.finding
    assert "one" in wins.embargoes({}, {"one": {"A-001": item}})


def test_cli_does_not_succeed_on_refused_or_empty_selection(model, monkeypatch):
    monkeypatch.setenv("BADSTATE_LEDGER", str(model.root))
    path = model.systems["t"].path / "claims" / "T-001.yaml"
    path.write_text(
        path.read_text().replace("    controls:", "    matrix: {a: [0]}\n    controls:")
    )
    runner = CliRunner()
    for options in ([], ["--only", "typo"]):
        # Refuse all cells without contacting any host.
        monkeypatch.setattr(ENGINES["smt"], "refuse", lambda *_: "cannot run")
        result = runner.invoke(app, ["check", "T-001", *options])
        assert result.exit_code == 1
        assert "refused" in result.output or "No matching jobs" in result.output
