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

from .canon import digest
from .ledger import Ledger, read_yaml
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
            if status.finding and f"{slug}/{claim_id}" not in told:
                held.setdefault(slug, f"{claim_id} is a finding without a disclosure decision")
    return held


def win_status(
    ledger: Ledger,
    win: Win,
    found: dict[str, dict[str, ClaimStatus]],
    held: dict[str, str],
) -> WinStatus:
    claims = {}
    for reference in win.claims:
        slug, _, claim_id = reference.partition("/")
        claims[reference] = found[slug][claim_id]
    checks = [check for status in claims.values() for check in status.checks]
    evidence = evidence_of(claims)
    text = win.model_dump(mode="json", exclude={"disclosure"})
    current = digest({"win": text, "evidence": evidence})
    base = wins_dir(ledger)
    pin = read_json(base / "pins" / f"{win.id}.json")
    approval = read_json(base / "approvals" / f"{win.id}.json")

    def each(test) -> list[str]:
        return [
            f"{status.claim.id}/{check.check.id}"
            for status in claims.values()
            for check in status.checks
            if not test(check)
        ]

    def gate(name: str, bad: list[str], good: str) -> Gate:
        return Gate(name, not bad, ", ".join(bad) if bad else good)

    hosts = min((check.confirmations for check in checks), default=0)
    sources = win.novelty.status != "unknown" and (
        win.novelty.status == "known" or bool(win.novelty.sources)
    )
    gates = [
        gate("verdict", each(lambda check: check.verdict in ("holds", "refuted")), "conclusive"),
        gate("hosts", each(lambda check: check.confirmations >= MIN_HOSTS), f"{hosts} agree"),
        gate("controls", each(lambda check: check.controls == "passed"), "all pass"),
        gate(
            "reader",
            each(
                lambda check: (
                    check.review is not None
                    and not check.review_stale
                    and check.review.verdict == "faithful"
                )
            ),
            "faithful",
        ),
        gate(
            "explained",
            [
                status.claim.id
                for status in claims.values()
                if status.claim.id not in status.system.explanations
            ],
            "each claim",
        ),
        Gate(
            "pinned",
            pin is not None and pin["digest"] == current,
            "current" if pin and pin["digest"] == current else "run `badstate pin`",
        ),
        Gate("novelty", sources, f"{win.novelty.status}: {win.novelty.note}"),
        disclosure_gate(win, held),
        Gate(
            "approved",
            approval is not None and approval["digest"] == current,
            "by a person" if approval and approval["digest"] == current else "not yet",
        ),
    ]
    log = [item for item in read_log(ledger) if item["win"] == win.id]
    return WinStatus(win, claims, gates, evidence, current, log)


def disclosure_gate(win: Win, held: dict[str, str]) -> Gate:
    if win.disclosure.status not in TOLD:
        text = f"{win.disclosure.status}: {win.disclosure.note}".rstrip(": ")
        return Gate("disclosure", False, text)
    slugs = {reference.partition("/")[0] for reference in win.claims}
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
    path.write_text(json.dumps({"digest": status.digest, "at": int(time.time())}) + "\n")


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
