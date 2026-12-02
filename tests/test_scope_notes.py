import json
from types import SimpleNamespace

import pytest

from badstate.publish import front_page
from badstate.published import Published, win_rows


@pytest.fixture
def release(tmp_path):
    row = {
        "id": "one",
        "digest": "a" * 64,
        "date": "2026-01-01",
        "claims": ["demo/D-001"],
        "title": "One result",
        "headline": "One run.",
        "kind": "proof",
        "limits": "One model.",
        "files": {},
    }
    folder = Published(tmp_path).folder(row)
    folder.mkdir(parents=True)
    (folder / "result.json").write_text(json.dumps(row))
    (tmp_path / "index.jsonl").write_text(Published(tmp_path).index_text())
    return tmp_path


def test_later_scope_note_changes_display_only(release):
    before = Published(release)
    assert not before.scope_notes
    note = {"digest": before.results["one"]["digest"], "text": "The model assumes atomic writes."}
    (release / "scope.json").write_text(json.dumps({"one": note}))
    current = Published(release)
    assert current.file_problems() == []
    assert note["text"] in front_page(current, preview=False)
    (row,) = win_rows(current, {"demo": {"D-001": SimpleNamespace(verdict="holds")}})
    assert row["scope_note"] == note["text"]
    assert row["limits"] == "One model. Later scope note. The model assumes atomic writes."
    assert row["verdicts"] == {"demo/D-001": "holds"}
    assert current.results == before.results
    assert current.index_text() == before.index_text()


@pytest.mark.parametrize(
    "body",
    [
        '{"one":',
        '["one"]',
        '{"other": {}}',
        '{"one": {}, "one": {}}',
        '{"one": {"text": "No digest."}}',
        '{"one": {"text": "Wrong digest.", "digest": "old"}}',
        json.dumps({"one": {"digest": "a" * 64, "text": " "}}),
    ],
)
def test_verification_rejects_invalid_scope_notes(release, body):
    (release / "scope.json").write_text(body)
    published = Published(release)
    (problem,) = published.file_problems()
    assert problem.startswith("scope.json:")
    with pytest.raises(ValueError):
        front_page(published, preview=False)
