"""A verification needs a pair of code runs that differ only by revision."""

import pytest
from test_fixes import BASE, COMMIT, load, missing
from test_fixes import ledger as ledger

from badstate.fixes import fix_status


@pytest.mark.parametrize(
    "change",
    [
        {"commit": COMMIT[:10]},
        {"base": "a" * 40},
        {"repository": "other/project"},
    ],
)
def test_fix_rejects_wrong_revision_or_repository(ledger, change):
    item = load(ledger)
    found = {"one": {"A-001": item.finding, "A-002": item.verified["one/A-002"]}}
    assert "same-commit" in missing(fix_status(item.fix.model_copy(update=change), found))


@pytest.mark.parametrize(
    "change",
    [
        {"pinned": False},
        {"commit": "a" * 40, "note": COMMIT},
        {"slice": {"files": {"a.py": "a.py"}, "commit": BASE}},
        {"slice": {"files": {"a.py": "a.py"}, "commit": COMMIT, "patch": ["edit"]}},
    ],
)
def test_only_the_effective_source_counts(ledger, change):
    item = load(ledger)
    verified = item.verified["one/A-002"]
    verified.checks[0].of_role("main")[0].cell.config.update(change)
    found = {"one": {"A-001": item.finding, "A-002": verified}}
    assert "same-commit" in missing(fix_status(item.fix, found))


def test_control_must_replay_the_same_case(ledger):
    item = load(ledger)
    verified = item.verified["one/A-002"]
    check = verified.checks[0]
    found = {"one": {"A-001": item.finding, "A-002": verified}}
    check.of_role("control")[0].cell.config["constants"] = {"mutate": True}
    assert "same-commit" in missing(fix_status(item.fix, found))


def test_model_cannot_verify_a_code_fix(ledger):
    item = load(ledger)
    verified = item.verified["one/A-002"]
    verified.checks[0].subject = "model"
    found = {"one": {"A-001": item.finding, "A-002": verified}}
    assert "same-commit" in missing(fix_status(item.fix, found))
