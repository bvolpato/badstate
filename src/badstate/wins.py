"""The ledger of wins: which results matter, and whether they may leave this machine.

wins/<id>.yaml            what a person or an agent says about a win
wins/pins/<id>.json       what the ledger said when the win was pinned. Machine-written
wins/approvals/<id>.json  a person approved exactly this pin and this text
wins/log.jsonl            what was published, and when
wins/README.md            a table of all wins. Machine-written

A win adds no evidence. It points at claims, and it becomes stale when their evidence changes.
"""

import json
import time
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import Field

from .canon import digest, sha256
from .ledger import Ledger, SystemDir, read_record, read_yaml
from .records import Record
from .status import ClaimStatus

MIN_HOSTS = 2


class Disclosure(Record):
    """Whether someone must hear about a result before everyone does."""

    status: Literal["none-needed", "private", "reported", "fixed", "public"]
    affects: str = ""
    note: str = ""


class Novelty(Record):
    """What a search for earlier work found. `unknown` means that nobody searched."""

    status: Literal["known", "unknown", "candidate"]
    note: str = ""
    sources: list[str] = Field(default_factory=list)


class Win(Record):
    id: str
    title: str
    headline: str
    kind: Literal["finding", "proof", "exact-result", "algorithm", "self-check", "calibration"]
    rank: Literal["major", "notable", "teaching"]
    date: date
    claims: list[str]
    impact: str
    lesson: str
    limits: str
    disclosure: Disclosure
    novelty: Novelty


@dataclass
class Gate:
    name: str
    passed: bool
    detail: str


@dataclass
class WinStatus:
    win: Win
    claims: dict[str, ClaimStatus]
    gates: list[Gate]
    evidence: dict[str, Any]
    digest: str
    content_digest: str
    published: list[dict[str, Any]]

    @property
    def state(self) -> str:
        """`open`: the evidence is not complete. `held`: it may not be told yet. `ready`: only the
        approval is missing. `approved`, `published`: as they say."""
        failed = {gate.name for gate in self.gates if not gate.passed}
        if any(item["digest"] == self.digest for item in self.published):
            return "published"
        if not failed:
            return "approved"
        if failed == {"approved"}:
            return "ready"
        return "held" if failed <= {"approved", "disclosure", "novelty"} else "open"


def wins_dir(ledger: Ledger):
    return ledger.root / "wins"


def load_wins(ledger: Ledger) -> dict[str, Win]:
    paths = sorted(wins_dir(ledger).glob("W-*.yaml"))
    found = [Win(**read_yaml(path)) for path in paths]
    return {win.id: win for win in found}


def evidence_of(claims: dict[str, ClaimStatus]) -> dict[str, Any]:
    """The facts that a win rests on. Times and host names are not among them."""
    return {
        reference: {
            "verdict": status.verdict,
            "finding": status.finding,
            "statement": status.claim.statement,
            "checks": {
                check.check.id: {
                    "verdict": check.verdict,
                    "strength": check.strength,
                    "subject": check.subject,
                    "statement_digest": status.system.statement_digest(status.claim, check.check),
                    "jobs": {cell.cell.variant: cell.job_id for cell in check.cells},
                }
                for check in status.checks
            },
        }
        for reference, status in claims.items()
    }


def read_json(path) -> Any:
    return json.loads(path.read_text()) if path.exists() else None


def read_log(ledger: Ledger) -> list[dict[str, Any]]:
    path = wins_dir(ledger) / "log.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def closure(win: Win, found: dict[str, dict[str, ClaimStatus]]) -> dict[str, set[str]]:
    """The claims to copy: those of the wins, and those that they rest on."""
    wanted: dict[str, set[str]] = {}
    todo = list(win.claims)
    while todo:
        slug, _, claim_id = todo.pop().partition("/")
        if claim_id in wanted.setdefault(slug, set()):
            continue
        wanted[slug].add(claim_id)
        if claim_id not in found.get(slug, {}):
            continue
        claim = found[slug][claim_id].claim
        todo += [f"{slug}/{other}" for other in claim.depends_on]
        todo += [
            f"{slug}/{check.validated_by.partition('/')[0]}"
            for check in claim.checks
            if check.validated_by
        ]
        todo += explained_claims(found[slug][claim_id])
    return wanted


def explained_claims(status: ClaimStatus) -> list[str]:
    """Claims that an explanation names must exist next to it."""
    explanation = status.system.explanations.get(status.claim.id)
    names = []
    for sentence in (
        [*explanation.sentences, *explanation.next, *explanation.limits] if explanation else []
    ):
        for reference in sentence.refs:
            kind, _, rest = reference.partition(":")
            if kind == "claim":
                names.append(rest if "/" in rest else f"{status.system.slug}/{rest}")
    return names


def claim_files(system: SystemDir, status: ClaimStatus) -> list[str]:
    """The exact source files that approval covers and publication copies."""
    claim_id = status.claim.id
    names = [f"claims/{claim_id}.yaml"]
    if system.file(f"explain/{claim_id}.yaml").is_file():
        names.append(f"explain/{claim_id}.yaml")
    for check in status.checks:
        review = f"reviews/{claim_id}-{check.check.id}.yaml"
        if system.file(review).is_file():
            names.append(review)
        names += system.covered_files(check.check)
        names += [item["file"] for item in check.check.config.get("obligations", [])]
        if (
            any(cell.cell.config.get("tools") for cell in check.cells)
            and system.file("tools.toml").exists()
        ):
            names.append("tools.toml")
    return sorted(set(names))


def content_digest(claims: dict[str, ClaimStatus]) -> str:
    """Bind approval to the files and records we copy without changing published result IDs."""
    files, records = {}, {}
    for reference, status in claims.items():
        system = status.system
        for name in ["system.yaml", *claim_files(system, status)]:
            key = f"{system.slug}/{name}"
            if key not in files and system.file(name).is_file():
                files[key] = sha256(system.read(name))
        records[reference] = [
            digest(item.model_dump(mode="json", exclude_none=True, by_alias=True))
            for check in status.checks
            for cell in check.cells
            for item in cell.conclusive
        ]
    return digest({"files": files, "records": records})


TOLD = ("none-needed", "fixed", "public")


def embargoes(wins: dict[str, Win], found: dict[str, dict[str, ClaimStatus]]) -> dict[str, str]:
    """Systems that must stay private, with the reason.

    Files of one system describe each other: an atlas, a shared harness, or a model can give away a
    finding. So one finding that nobody may know yet holds back its whole system. A finding that no
    win decides about counts too.
    """
    held: dict[str, str] = {}
    told: set[str] = set()
    for win in wins.values():
        for reference in win.claims:
            if win.disclosure.status in TOLD:
                told.add(reference)
            else:
                held[reference.partition("/")[0]] = f"{win.id} is {win.disclosure.status}"
    for slug, claims in found.items():
        for claim_id, status in claims.items():
            if slug in held or f"{slug}/{claim_id}" in told:
                continue
            # Stale runs, disputes and missing controls cannot authorize disclosure.
            code = {check.id: check for check in status.claim.checks if check.subject == "code"}
            possible = any(check.expect == "refuted" for check in code.values()) or any(
                item.role == "main"
                and item.outcome.verdict == "refuted"
                and (item.check in code or item.engine in ("cargo", "python", "trace"))
                for item in status.system.attempts(claim_id)
            )
            if possible:
                held.setdefault(slug, f"{claim_id} is a finding without a disclosure decision")
    return held


def win_status(
    ledger: Ledger,
    win: Win,
    found: dict[str, dict[str, ClaimStatus]],
    held: dict[str, str],
) -> WinStatus:
    wanted = closure(win, found)
    copied, missing = {}, []
    for slug, names in wanted.items():
        for name in sorted(names):
            reference = f"{slug}/{name}"
            if name not in found.get(slug, {}):
                missing.append(reference)
            else:
                copied[reference] = found[slug][name]
    claims = {ref: copied[ref] for ref in win.claims if ref in copied}
    checks = [check for status in copied.values() for check in status.checks]
    evidence = evidence_of(claims)
    text = win.model_dump(mode="json", exclude={"disclosure"})
    current = digest({"win": text, "evidence": evidence})
    base = wins_dir(ledger)
    pin = read_json(base / "pins" / f"{win.id}.json")
    approval = read_json(base / "approvals" / f"{win.id}.json")
    content = content_digest(copied)
    approved = (
        approval is not None
        and approval.get("digest") == current
        and approval.get("content_digest") == content
    )

    def each(test) -> list[str]:
        return [
            f"{ref}/{check.check.id}"
            for ref, status in copied.items()
            for check in status.checks
            if not test(check)
        ]

    def gate(name: str, bad: list[str], good: str) -> Gate:
        return Gate(name, not bad, ", ".join(bad) if bad else good)

    def matches(system: SystemDir, name: str, record: Record | None) -> bool:
        path = system.file(name)
        return record is not None and path.is_file() and read_record(type(record), path) == record

    hosts = min((check.confirmations for check in checks), default=0)
    sources = win.novelty.status != "unknown" and (
        win.novelty.status == "known" or bool(win.novelty.sources)
    )
    gates = [
        Gate(
            "claims",
            bool(claims)
            and not missing
            and all(status.checks and not status.claim.dead for status in copied.values()),
            "Missing " + ", ".join(missing) if missing else "Includes " + ", ".join(sorted(copied)),
        ),
        gate("verdict", each(lambda check: check.expected), "expected"),
        gate("hosts", each(lambda check: check.confirmations >= MIN_HOSTS), f"{hosts} agree"),
        gate(
            "controls",
            each(lambda check: check.opposing_control and check.controls == "passed"),
            "all pass",
        ),
        gate(
            "reader",
            [
                f"{ref}/{check.check.id}"
                for ref, status in copied.items()
                for check in status.checks
                if check.review is None
                or check.review_stale
                or not check.review.independent
                or check.review.verdict != "faithful"
                or not matches(
                    status.system, f"reviews/{status.claim.id}-{check.check.id}.yaml", check.review
                )
            ],
            "faithful",
        ),
        gate(
            "scope",
            each(
                lambda check: (
                    check.subject == check.check.subject
                    and (check.check.bounds.strip() or check.check.engine == "lean")
                )
            ),
            "declared",
        ),
        gate(
            "explained",
            [
                status.claim.id
                for status in copied.values()
                if not matches(
                    status.system,
                    f"explain/{status.claim.id}.yaml",
                    status.system.explanations.get(status.claim.id),
                )
            ],
            "each claim",
        ),
        Gate(
            "pinned",
            pin is not None and pin["digest"] == current,
            "current" if pin and pin["digest"] == current else "run `badstate pin`",
        ),
        Gate("novelty", sources, f"{win.novelty.status}: {win.novelty.note}"),
        disclosure_gate(win, held, set(wanted)),
        Gate(
            "approved",
            approved,
            "by a person" if approved else "The current files and records need approval.",
        ),
    ]
    log = [item for item in read_log(ledger) if item["win"] == win.id]
    return WinStatus(win, claims, gates, evidence, current, content, log)


def disclosure_gate(win: Win, held: dict[str, str], slugs: set[str]) -> Gate:
    if win.disclosure.status not in TOLD:
        text = f"{win.disclosure.status}: {win.disclosure.note}".rstrip(": ")
        return Gate("disclosure", False, text)
    reasons = [f"{slug}: {held[slug]}" for slug in sorted(slugs & set(held))]
    return Gate("disclosure", not reasons, "; ".join(reasons) or win.disclosure.status)


def all_wins(ledger: Ledger, found: dict[str, dict[str, ClaimStatus]]) -> dict[str, WinStatus]:
    wins = load_wins(ledger)
    held = embargoes(wins, found)
    return {key: win_status(ledger, win, found, held) for key, win in wins.items()}


def pin(ledger: Ledger, status: WinStatus) -> None:
    """Remember the evidence of a win. A later change makes the pin stale."""
    path = wins_dir(ledger) / "pins" / f"{status.win.id}.json"
    path.parent.mkdir(exist_ok=True)
    data = {"digest": status.digest, "evidence": status.evidence}
    path.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n")


def approve(ledger: Ledger, status: WinStatus) -> None:
    missing = [gate.name for gate in status.gates if not gate.passed and gate.name != "approved"]
    if missing:
        raise RuntimeError(f"{status.win.id} is not ready: {', '.join(missing)}")
    path = wins_dir(ledger) / "approvals" / f"{status.win.id}.json"
    path.parent.mkdir(exist_ok=True)
    data = {
        "digest": status.digest,
        "content_digest": status.content_digest,
        "at": int(time.time()),
    }
    path.write_text(json.dumps(data) + "\n")


def note_published(ledger: Ledger, status: WinStatus) -> None:
    row = {"at": int(time.time()), "win": status.win.id, "digest": status.digest}
    with open(wins_dir(ledger) / "log.jsonl", "a") as out:
        out.write(json.dumps(row) + "\n")


RANK = {"major": 0, "notable": 1, "teaching": 2}


def ordered(statuses: dict[str, WinStatus]) -> list[WinStatus]:
    return sorted(statuses.values(), key=lambda item: (RANK[item.win.rank], item.win.id))


def write_table(ledger: Ledger, statuses: dict[str, WinStatus]) -> None:
    lines = [
        "# Wins",
        "",
        "`badstate pin` writes this table. Each win points at claims, and adds no evidence.",
        "",
        "| Win | Rank | Result | State | What is missing |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in ordered(statuses):
        missing = ", ".join(gate.name for gate in item.gates if not gate.passed) or "nothing"
        lines.append(
            f"| [{item.win.id}]({item.win.id}.yaml) | {item.win.rank} | {item.win.headline} "
            f"| {item.state} | {missing} |"
        )
    (wins_dir(ledger) / "README.md").write_text("\n".join(lines) + "\n")
