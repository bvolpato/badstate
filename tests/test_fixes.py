"""When the text of a pull request may be written."""

import pytest
from test_wins import add_claim

from badstate import snapshot
from badstate.fixes import all_fixes, render
from badstate.ledger import Ledger

COMMIT = "c" * 40
FIX = """id: F-001
title: Fix it
finding: one/A-001
verified_by: [one/A-002]
repository: someone/project
base: {base}
commit: {commit}
branch: fix
subject: "[fix] Fix it"
why: A user sees a wrong result.
likelihood: This happens rarely.
cause: Nobody stated the rule.
change: [One line changes.]
regression_test: tests::it_is_right
fails_on_base: fails on the old code, and passes with the fix.
validation: [The tests pass.]
not_validated: [Windows.]
risk: Low.
channel: public-pull-request
channel_reason: It harms nobody else.
authorization: {{by: "{by}", date: "2026-01-01", scope: "yes"}}
"""


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    made = Ledger(tmp_path / "ledger")
    add_claim(made, "one", "A-001", verdict="refuted", subject="code")
    add_claim(made, "one", "A-002", subject="code", note=COMMIT)
    (made.root / "fixes").mkdir()
    return made


def load(ledger, by="the maintainer", commit=COMMIT, extra=""):
    text = FIX.format(base="b" * 40, commit=commit, by=by) + extra
    (ledger.root / "fixes" / "F-001.yaml").write_text(text)
    fresh = Ledger(ledger.root)
    return all_fixes(fresh, snapshot.statuses(fresh))["F-001"]


def missing(item):
    return {gate.name for gate in item.gates if not gate.passed}


def test_a_complete_fix_gives_a_text(ledger):
    text = render(load(ledger))
    assert "A user sees a wrong result." in text and "Not validated:" in text
    assert "| Test A-001 | `bbbbbbbbbb`" in text and "| Test A-002 | `cccccccccc`" in text


def test_no_text_without_a_person(ledger):
    item = load(ledger, by="")
    assert missing(item) == {"authorized"}
    with pytest.raises(RuntimeError, match="authorized"):
        render(item)


def test_the_evidence_must_be_about_the_same_commit(ledger):
    assert missing(load(ledger, commit="d" * 40)) == {"same-commit"}


def test_a_fix_that_was_not_seen_to_work_is_not_ready(ledger):
    path = ledger.root / "systems" / "one" / "A-002.smt2"
    path.write_text(path.read_text() + " ; edited")
    assert {"verified", "solid", "reader"} <= missing(load(ledger))


def test_a_private_fact_stops_the_text(ledger, tmp_path):
    config = tmp_path / "config" / "badstate"
    config.mkdir(parents=True)
    (config / "private-patterns.txt").write_text("acme\n")
    item = load(ledger, extra="checklist: [Checked at ACME.]\n")
    assert missing(item) == {"privacy"}
