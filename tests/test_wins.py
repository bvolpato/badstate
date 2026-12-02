"""What may leave this machine, and what may not."""

import json
import subprocess

import pytest

from badstate import snapshot
from badstate import wins as win_ledger
from badstate.blobs import BlobStore
from badstate.engines import ENGINES, Context
from badstate.ledger import Ledger
from badstate.publish import Refused, publish
from badstate.records import Attempt, Outcome

CLAIM = """id: {id}
title: Test {id}
statement: The query has no model.
kind: invariant
origin: stated
checks:
  - id: z3
    title: Z3
    engine: smt
    bounds: One Boolean.
    subject: {subject}
    expect: {expect}
    config: {{file: {id}.smt2, commit: "{note}", defines: {{SAFE: [Bool, "true"]}}}}
    controls:
      - {{id: other, title: "other", expect: {other}, set: {{defines: {{SAFE: [Bool, "false"]}}}}}}
"""
WIN = """id: {id}
title: A win about {claim}
headline: A headline.
kind: proof
rank: notable
date: 2026-01-01
claims: [{claim}]
impact: Impact.
lesson: Lesson.
limits: Limits.
disclosure: {{status: {disclosure}}}
novelty: {{status: known, note: "Textbook."}}
"""


def add_claim(
    ledger,
    slug,
    claim_id,
    verdict="holds",
    subject="model",
    hosts=("a", "b"),
    note="none",
    *,
    source=None,
    template=CLAIM,
):
    base = ledger.root / "systems" / slug
    for folder in ("claims", "explain", "reviews"):
        (base / folder).mkdir(parents=True, exist_ok=True)
    system = {"slug": slug, "title": "T", "kind": "toy", "summary": "S"}
    if source:
        system["source"] = source
    (base / "system.yaml").write_text(json.dumps(system))
    other = {"holds": "refuted", "refuted": "holds"}[verdict]
    text = template.format(id=claim_id, expect=verdict, other=other, subject=subject, note=note)
    if template == CLAIM and subject == "code":
        text = (
            text.replace("engine: smt", "engine: python")
            .replace(f"file: {claim_id}.smt2", f"script: {claim_id}.py")
            .replace("defines:", "constants:")
        )
        (base / f"{claim_id}.py").write_text("pass\n")
    (base / "claims" / f"{claim_id}.yaml").write_text(text)
    (base / f"{claim_id}.smt2").write_text("(assert (not SAFE))")
    (base / "unlisted-secret.txt").write_text("no claim names this file")
    system = Ledger(ledger.root).systems[slug]
    claim = system.claims[claim_id]
    check = claim.checks[0]
    sentence = {"text": "It holds.", "refs": [f"check:{check.id}"]}
    explanation = {"claim": claim_id, "author": "a", "summary": [sentence]}
    (base / "explain" / f"{claim_id}.yaml").write_text(json.dumps(explanation))
    context = Context(system, BlobStore(ledger.root / "blobs"))
    engine = ENGINES[check.engine]
    for cell in engine.cells(check):
        answer = verdict if cell.role == "main" else other
        for host in hosts:
            system.write_attempt(
                Attempt(
                    attempt_id=f"{claim_id.lower()}-{cell.role}-{host}",
                    job_id=engine.job(context, cell).job_id,
                    run_id="r",
                    claim=claim_id,
                    check=check.id,
                    variant=cell.variant,
                    role=cell.role,
                    engine=engine.name,
                    host=host,
                    os="linux",
                    arch="x",
                    sandbox="none",
                    tools={},
                    inputs={},
                    started=0,
                    wall_ms=1,
                    max_rss_mb=1,
                    outcome=Outcome(
                        verdict=answer,
                        strength="sampled" if engine.name == "python" else "proved",
                        stats={"cases": 1} if engine.name == "python" else {},
                        counterexample={"x": 0} if answer == "refuted" else None,
                        summary="",
                    ),
                )
            )
    review = {
        "claim": claim_id,
        "check": check.id,
        "digest": system.statement_digest(claim, check),
        "author": "a",
        "reader": "b",
        "verdict": "faithful",
        "notes": "n",
    }
    (base / "reviews" / f"{claim_id}-{check.id}.yaml").write_text(json.dumps(review))


def add_win(ledger, win_id, claim, disclosure="none-needed"):
    (ledger.root / "wins").mkdir(exist_ok=True)
    text = WIN.format(id=win_id, claim=claim, disclosure=disclosure)
    (ledger.root / "wins" / f"{win_id}.yaml").write_text(text)


def load(ledger):
    fresh = Ledger(ledger.root)
    found = snapshot.statuses(fresh)
    return fresh, found, win_ledger.all_wins(fresh, found)


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    made = Ledger(tmp_path / "ledger")
    add_claim(made, "one", "A-001")
    add_win(made, "W-001", "one/A-001")
    return made


@pytest.fixture
def results(tmp_path):
    target = tmp_path / "results"
    subprocess.run(["git", "init", "-q", str(target)], check=True)
    return target


def pin(ledger, win_id="W-001"):
    fresh, _, statuses = load(ledger)
    win_ledger.pin(fresh, statuses[win_id])


def approve(ledger, win_id="W-001"):
    fresh, _, statuses = load(ledger)
    win_ledger.approve(fresh, statuses[win_id])


def test_a_win_needs_a_pin_and_an_approval(ledger, results):
    assert load(ledger)[2]["W-001"].state == "open"
    pin(ledger)
    assert load(ledger)[2]["W-001"].state == "ready"
    fresh, found, statuses = load(ledger)
    with pytest.raises(Refused, match="no win is approved"):
        publish(fresh, statuses, found, results, preview=False)
    approve(ledger)
    assert load(ledger)[2]["W-001"].state == "approved"


def test_one_host_is_not_enough(ledger):
    add_claim(ledger, "two", "B-001", hosts=("a",))
    add_win(ledger, "W-002", "two/B-001")
    pin(ledger, "W-002")
    assert load(ledger)[2]["W-002"].state == "open"
    with pytest.raises(RuntimeError, match="hosts"):
        approve(ledger, "W-002")


def test_a_change_of_the_evidence_removes_the_approval(ledger):
    pin(ledger)
    approve(ledger)
    path = ledger.root / "systems" / "one" / "A-001.smt2"
    path.write_text(path.read_text() + " ; edited")
    item = load(ledger)[2]["W-001"]
    assert item.state == "open"
    failed = {gate.name for gate in item.gates if not gate.passed}
    assert {"verdict", "reader", "pinned", "approved"} <= failed


def test_a_change_of_the_text_removes_the_approval(ledger):
    pin(ledger)
    approve(ledger)
    path = ledger.root / "wins" / "W-001.yaml"
    path.write_text(path.read_text().replace("Impact.", "A larger impact."))
    assert load(ledger)[2]["W-001"].state == "open"


def test_the_results_repository_is_a_ledger_with_the_same_verdicts(ledger, results):
    pin(ledger)
    approve(ledger)
    fresh, found, statuses = load(ledger)
    chosen, problems = publish(fresh, statuses, found, results, preview=False)
    assert [item.win.id for item in chosen] == ["W-001"]
    assert problems == []
    copied = snapshot.statuses(Ledger(results))["one"]["A-001"]
    assert copied.verdict == "holds"
    assert copied.checks[0].confirmations == 2
    assert copied.checks[0].review.verdict == "faithful" and not copied.checks[0].review_stale


def test_only_named_files_are_copied(ledger, results):
    add_claim(ledger, "one", "A-002")
    pin(ledger)
    approve(ledger)
    fresh, found, statuses = load(ledger)
    publish(fresh, statuses, found, results, preview=False)
    names = {path.name for path in results.rglob("*") if path.is_file()}
    assert "A-001.smt2" in names
    assert "A-002.smt2" not in names and "unlisted-secret.txt" not in names


def test_a_private_finding_holds_back_its_whole_system(ledger):
    add_claim(ledger, "one", "A-009", verdict="refuted", subject="code")
    add_win(ledger, "W-009", "one/A-009", disclosure="private")
    pin(ledger)
    pin(ledger, "W-009")
    statuses = load(ledger)[2]
    assert statuses["W-001"].state == "held" and statuses["W-009"].state == "held"
    with pytest.raises(RuntimeError, match="disclosure"):
        approve(ledger)
    add_win(ledger, "W-009", "one/A-009", disclosure="fixed")
    assert load(ledger)[2]["W-001"].state == "ready"


def test_a_finding_without_a_decision_holds_back_its_system(ledger):
    add_claim(ledger, "one", "A-009", verdict="refuted", subject="code")
    pin(ledger)
    assert load(ledger)[2]["W-001"].state == "held"


def test_a_preview_does_not_enter_a_repository_with_a_remote(ledger, results):
    remote = ["git", "-C", str(results), "remote", "add", "origin", "https://example.com/r.git"]
    subprocess.run(remote, check=True)
    fresh, found, statuses = load(ledger)
    with pytest.raises(Refused, match="remote"):
        publish(fresh, statuses, found, results, preview=True)


def test_a_public_website_must_not_name_an_embargoed_system(ledger, tmp_path):
    from badstate.site import leaks, secrets

    add_claim(ledger, "hidden", "H-001", verdict="refuted", subject="code")
    fresh, found, _ = load(ledger)
    held = win_ledger.embargoes(win_ledger.load_wins(fresh), found)
    words = secrets(fresh, held)
    assert "hidden" in words and "H-001" in words and "A-001" not in words
    page = tmp_path / "page"
    page.mkdir()
    (page / "index.html").write_text("<p>one/A-001 holds</p>")
    assert leaks(page, words) == []
    (page / "app.js").write_text("const note = 'see H-001';")
    assert leaks(page, words) == ["app.js: H-001"]


def test_a_public_index_has_no_trace_of_another_system(ledger):
    from badstate.public import public_index

    add_claim(ledger, "hidden", "H-001", verdict="refuted", subject="code")
    late = ledger.root / "systems" / "hidden" / "attempts" / "H-001"
    for path in late.glob("*.json"):
        data = json.loads(path.read_text())
        path.write_text(json.dumps({**data, "started": 999_999, "wall_ms": 5_000_000}))
    fresh, found, _ = load(ledger)
    index = public_index(snapshot.index(fresh, found, live=False), {"one"})
    text = json.dumps(index)
    assert "hidden" not in text and "H-001" not in text
    # A withheld run of the same name must not stretch the times that stay.
    assert index["runs"][0]["ended"] < 10
    assert index["runs"][0]["run_id"] == "run 1"
    assert "a-001-main-a" not in text


def test_a_public_index_shows_only_approved_wins_without_numbers(ledger):
    from badstate.public import public_index

    pin(ledger)
    fresh, found, _ = load(ledger)
    assert public_index(snapshot.index(fresh, found, live=False), {"one"})["wins"] == []
    approve(ledger)
    fresh, found, _ = load(ledger)
    [win] = public_index(snapshot.index(fresh, found, live=False), {"one"})["wins"]
    assert win["id"] == "a-win-about-one-a-001" and win["gates"] == []


def told(ledger, results, *win_ids):
    """Pin, approve, and publish these wins."""
    for win_id in win_ids:
        pin(ledger, win_id)
        approve(ledger, win_id)
    fresh, found, statuses = load(ledger)
    return publish(fresh, statuses, found, results, preview=False)


def check_results(results):
    from badstate.published import verdict_problems

    copy = Ledger(results)
    found = snapshot.statuses(copy)
    return copy.published.file_problems() + verdict_problems(copy.published, found, None)


def test_a_new_result_changes_no_file_of_another(ledger, results):
    told(ledger, results, "W-001")
    first = {path: path.read_bytes() for path in results.rglob("*") if path.is_file()}
    owned = json.loads(next(results.glob("results/*/*/result.json")).read_text())["files"]
    add_claim(ledger, "one", "A-002")
    add_win(ledger, "W-002", "one/A-002")
    chosen, _ = told(ledger, results, "W-002")
    # A published win is not written again.
    assert [item.win.id for item in chosen] == ["W-002"]
    assert all(first[results / name] == (results / name).read_bytes() for name in owned)
    assert len((results / "index.jsonl").read_text().splitlines()) == 2
    assert check_results(results) == []


def test_a_result_that_changes_a_published_file_is_refused(ledger, results):
    told(ledger, results, "W-001")
    path = ledger.root / "systems" / "one" / "claims" / "A-001.yaml"
    path.write_text(path.read_text().replace("title: Test", "title: Another test"))
    add_claim(ledger, "one", "A-002")
    path.write_text(path.read_text())
    add_win(ledger, "W-002", "one/A-002")
    wins = ledger.root / "wins" / "W-002.yaml"
    wins.write_text(wins.read_text().replace("[one/A-002]", "[one/A-002, one/A-001]"))
    with pytest.raises(Refused, match="another result rests on"):
        told(ledger, results, "W-002")
    assert check_results(results) == []


@pytest.mark.parametrize("fault", ["edit", "remove", "stray", "record", "index"])
def test_verify_sees_a_change_of_the_results_repository(ledger, results, fault):
    told(ledger, results, "W-001")
    assert check_results(results) == []
    base = results / "systems" / "one"
    attempts = sorted((base / "attempts" / "A-001").glob("*.json"))
    if fault == "edit":
        (base / "A-001.smt2").write_text("(assert true)")
    elif fault == "remove":
        attempts[0].unlink()
    elif fault == "stray":
        (base / "more.txt").write_text("nobody named this")
    elif fault == "record":
        data = json.loads(attempts[0].read_text())
        data["outcome"]["verdict"] = "inconclusive"
        attempts[0].write_text(json.dumps(data))
    else:
        (results / "index.jsonl").write_text("")
    assert check_results(results)


def test_a_published_verdict_does_not_depend_on_the_version_of_the_engine(
    ledger, results, monkeypatch
):
    from badstate.engines import smt

    told(ledger, results, "W-001")
    before = smt.SmtEngine.job

    def later(self, context, cell):
        spec = before(self, context, cell)
        step = spec.steps[0].model_copy(update={"argv": [*spec.steps[0].argv, "-new"]})
        return spec.model_copy(update={"steps": [step]})

    monkeypatch.setattr(smt.SmtEngine, "job", later)
    assert load(ledger)[1]["one"]["A-001"].verdict != "holds"
    assert snapshot.statuses(Ledger(results))["one"]["A-001"].verdict == "holds"
    assert check_results(results) == []


def test_the_times_of_a_published_run_start_at_zero(ledger, results):
    for path in (ledger.root / "systems" / "one" / "attempts" / "A-001").glob("*.json"):
        data = json.loads(path.read_text())
        path.write_text(json.dumps({**data, "started": 86_400 * 9 + 50_000 + len(data["host"])}))
    told(ledger, results, "W-001")
    copies = (results / "systems" / "one" / "attempts" / "A-001").glob("*.json")
    assert {json.loads(path.read_text())["started"] for path in copies} == {86_400 * 9}


def link_to(ledger, reference):
    path = ledger.root / "systems/one/explain/A-001.yaml"
    data = json.loads(path.read_text())
    data["limits"] = [{"text": "See the other check.", "refs": [f"claim:{reference}"]}]
    path.write_text(json.dumps(data))


@pytest.mark.parametrize("part", ["explain", "claims", "reviews", "atlas", "outcome"])
def test_approval_covers_the_contents_of_referenced_claims(ledger, results, part):
    add_claim(ledger, "two", "B-001")
    link_to(ledger, "two/B-001")
    pin(ledger)
    approve(ledger)
    fresh, found, statuses = load(ledger)
    base = ledger.root / "systems/two"
    if part == "outcome":
        path = next((base / "attempts/B-001").glob("*.json"))
        data = json.loads(path.read_text())
        data["outcome"]["summary"] = "Changed result text."
        path.write_text(json.dumps(data))
    else:
        path = base / "system.yaml" if part == "atlas" else next((base / part).glob("*.yaml"))
        path.write_text(path.read_text() + "\n# Later edit.\n")
    after = load(ledger)[2]["W-001"]
    assert after.digest == statuses["W-001"].digest
    assert after.state == "ready"
    # Passing the old in-memory approval must not bypass the check.
    with pytest.raises(Refused, match="approved"):
        publish(fresh, statuses, found, results, preview=False)
    assert not (results / "systems").exists()


def test_a_published_win_cannot_copy_a_newly_embargoed_dependency(ledger, results):
    add_claim(ledger, "two", "B-001")
    link_to(ledger, "two/B-001")
    pin(ledger)
    approve(ledger)
    win_ledger.note_published(ledger, load(ledger)[2]["W-001"])
    add_claim(ledger, "two", "B-002", verdict="refuted", subject="code")
    # The main result remains sensitive even after the control records disappear.
    for path in (ledger.root / "systems/two/attempts/B-002").glob("*-control-*"):
        path.unlink()
    fresh, found, statuses = load(ledger)
    assert not found["two"]["B-002"].finding
    assert statuses["W-001"].state == "published"
    with pytest.raises(Refused, match="disclosure"):
        publish(fresh, statuses, found, results, preview=False)
    assert not (results / "systems").exists()


def test_dependency_must_pass_its_own_checks(ledger):
    add_claim(ledger, "two", "B-001", hosts=("a",))
    link_to(ledger, "two/B-001")
    pin(ledger)
    with pytest.raises(RuntimeError, match="hosts"):
        approve(ledger)


def test_missing_canonical_review_blocks_approval(ledger):
    reviews = ledger.root / "systems/one/reviews"
    (reviews / "A-001-z3.yaml").rename(reviews / "other.yaml")
    pin(ledger)
    with pytest.raises(RuntimeError, match="reader"):
        approve(ledger)


def test_legacy_publication_needs_approval_for_a_new_target(ledger, results):
    pin(ledger)
    approve(ledger)
    status = load(ledger)[2]["W-001"]
    win_ledger.note_published(ledger, status)
    approval = ledger.root / "wins/approvals/W-001.json"
    approval.write_text(json.dumps({"digest": status.digest, "at": 0}))
    fresh, found, statuses = load(ledger)
    assert statuses["W-001"].state == "published"
    with pytest.raises(Refused, match="approved"):
        publish(fresh, statuses, found, results, preview=False)
    assert not (results / "systems").exists()
    approve(ledger)
    fresh, found, statuses = load(ledger)
    publish(fresh, statuses, found, results, preview=False)
    assert check_results(results) == []


def test_stale_code_refutation_does_not_lift_an_embargo(ledger):
    add_claim(ledger, "one", "A-009", verdict="refuted", subject="code")
    base = ledger.root / "systems/one"
    claim = base / "claims/A-009.yaml"
    claim.write_text(claim.read_text().replace("expect: refuted", "expect: holds"))
    (base / "A-009.py").write_text("# New check.\npass\n")
    pin(ledger)
    _, found, statuses = load(ledger)
    assert not found["one"]["A-009"].finding
    assert statuses["W-001"].state == "held"
    with pytest.raises(RuntimeError, match="disclosure"):
        approve(ledger)
