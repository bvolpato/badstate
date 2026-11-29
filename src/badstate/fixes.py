"""Fixes of findings, and the text of their pull requests.

A fix is a file `fixes/F-NNN.yaml`. It names the finding, the claims that show that the fix works, and
the claims that say why it is enough. `badstate pr` writes the text from the ledger, and refuses until
every gate passes. docs/FIXES.md has the protocol.
"""

import re
import subprocess
from dataclasses import dataclass
from typing import Literal

from pydantic import Field

from .ledger import Ledger, read_yaml
from .privacy import search
from .records import Record
from .status import CheckStatus, ClaimStatus
from .wins import MIN_HOSTS, Gate


class Authorization(Record):
    """Who allowed a message to another project. Without it, no text is written."""

    by: str = ""
    date: str = ""
    scope: str = ""


class Fix(Record):
    id: str
    title: str
    finding: str
    verified_by: list[str]
    reasons: list[str] = Field(default_factory=list)
    repository: str
    base: str
    commit: str
    branch: str
    subject: str
    why: str
    likelihood: str
    cause: str
    change: list[str]
    regression_test: str
    fails_on_base: str
    validation: list[str]
    not_validated: list[str]
    risk: str
    channel: Literal["public-pull-request", "private-report"]
    channel_reason: str
    authorization: Authorization = Field(default_factory=Authorization)
    checklist: list[str] = Field(default_factory=list)
    pull_request: str = ""
    released_in: str = ""


@dataclass
class FixStatus:
    fix: Fix
    finding: ClaimStatus
    verified: dict[str, ClaimStatus]
    reasons: dict[str, ClaimStatus]
    gates: list[Gate]

    @property
    def state(self) -> str:
        if self.fix.released_in:
            return "released"
        if self.fix.pull_request:
            return "open"
        return "ready" if all(gate.passed for gate in self.gates) else "draft"


def load_fixes(ledger: Ledger) -> dict[str, Fix]:
    paths = sorted((ledger.root / "fixes").glob("F-*.yaml"))
    found = [Fix(**read_yaml(path)) for path in paths]
    return {fix.id: fix for fix in found}


def solid(check: CheckStatus) -> bool:
    """Enough for a message to another person: conclusive, on two hosts, with working controls."""
    return (
        check.verdict in ("holds", "refuted")
        and check.confirmations >= MIN_HOSTS
        and check.controls == "passed"
    )


def fix_status(fix: Fix, found: dict[str, dict[str, ClaimStatus]]) -> FixStatus:
    def get(reference: str) -> ClaimStatus:
        slug, _, claim_id = reference.partition("/")
        return found[slug][claim_id]

    finding = get(fix.finding)
    verified = {reference: get(reference) for reference in fix.verified_by}
    reasons = {reference: get(reference) for reference in fix.reasons}
    weak = [
        f"{status.claim.id}/{check.check.id}"
        for status in [finding, *verified.values(), *reasons.values()]
        for check in status.checks
        if not solid(check)
    ]
    unread = [
        f"{status.claim.id}/{check.check.id}"
        for status in [finding, *verified.values(), *reasons.values()]
        for check in status.checks
        if check.review is None or check.review_stale or check.review.verdict != "faithful"
    ]
    other = [
        f"{status.claim.id}/{check.check.id}"
        for status in verified.values()
        for check in status.checks
        if fix.commit not in str(check.check.config)
    ]
    untold = [item.claim.id for item in verified.values() if item.verdict != "holds"]
    text = body(fix, finding, verified, reasons)
    private = search(text)
    gates = [
        Gate("finding", finding.finding, finding.verdict),
        Gate("verified", not untold and bool(verified), ", ".join(untold) or "the fix holds"),
        Gate("same-commit", not other, ", ".join(other) or fix.commit[:10]),
        Gate("solid", not weak, ", ".join(weak) or "two hosts and controls"),
        Gate("reader", not unread, ", ".join(unread) or "faithful"),
        Gate("test", bool(fix.regression_test and fix.fails_on_base), fix.regression_test),
        Gate("gaps", bool(fix.not_validated), "says what was not validated"),
        Gate("authorized", bool(fix.authorization.by), fix.authorization.scope or "not yet"),
        Gate("privacy", not private, "; ".join(private) or "no private facts"),
    ]
    return FixStatus(fix, finding, verified, reasons, gates)


def all_fixes(ledger: Ledger, found: dict[str, dict[str, ClaimStatus]]) -> dict[str, FixStatus]:
    return {key: fix_status(fix, found) for key, fix in load_fixes(ledger).items()}


def evidence(
    fix: Fix,
    finding: ClaimStatus,
    verified: dict[str, ClaimStatus],
    reasons: dict[str, ClaimStatus],
) -> list[str]:
    lines = [
        "The fault was found with badstate, which checks one claim at a time. Each row ran on at least "
        "two machines, with controls that gave their known answers. Models, proofs, and recorded runs "
        "can be published after a release has the fix.",
        "",
        "| Claim | On | Result | Strength |",
        "| --- | --- | --- | --- |",
    ]

    def rows(status: ClaimStatus, where: str) -> None:
        for check in status.checks:
            lines.append(
                f"| {status.claim.title} | {where}, {check.check.title[0].lower()}"
                f"{check.check.title[1:]} | {check.verdict} | {check.strength}, about "
                f"{'the code' if check.subject == 'code' else 'a model'} |"
            )

    rows(finding, f"`{fix.base[:10]}`")
    for status in verified.values():
        rows(status, f"`{fix.commit[:10]}`")
    for status in reasons.values():
        rows(status, "why it is enough, in a model")
    for status in [*verified.values(), *reasons.values()]:
        for check in status.checks:
            lines += ["", f"{status.claim.title}:", ""]
            if check.check.bounds:
                lines.append(f"- Bounds: {check.check.bounds}")
            lines += [f"- Assumes: {text}" for text in check.check.assumptions]
    titles = {key: claim.title for key, claim in finding.system.claims.items()}
    return [named(line, titles) for line in lines]


def named(text: str, titles: dict[str, str]) -> str:
    """Replace the ID of a claim with its title. A reader of a pull request has no ledger."""
    return re.sub(
        r"\b[A-Z]{2}-\d{3}\b",
        lambda found: f'"{titles[found.group()]}"' if found.group() in titles else found.group(),
        text,
    )


def body(
    fix: Fix,
    finding: ClaimStatus,
    verified: dict[str, ClaimStatus],
    reasons: dict[str, ClaimStatus],
) -> str:
    lines = ["## Why", "", fix.why, "", fix.likelihood, "", f"Cause: {fix.cause}"]
    lines += ["", "## What changed", "", *[f"- {item}" for item in fix.change]]
    lines += ["", "## Validation", ""]
    lines += [f"- `{fix.regression_test}` {fix.fails_on_base}"]
    lines += [f"- {item}" for item in fix.validation]
    lines += ["", "Not validated:", "", *[f"- {item}" for item in fix.not_validated]]
    lines += ["", "## Evidence", "", *evidence(fix, finding, verified, reasons)]
    lines += ["", "## Risk", "", fix.risk]
    if fix.checklist:
        lines += ["", "## Checklist", "", *[f"- {item}" for item in fix.checklist]]
    return "\n".join(lines) + "\n"


def render(status: FixStatus) -> str:
    missing = [gate for gate in status.gates if not gate.passed]
    if missing:
        text = "; ".join(f"{gate.name}: {gate.detail}" for gate in missing)
        raise RuntimeError(f"{status.fix.id} is not ready: {text}")
    return body(status.fix, status.finding, status.verified, status.reasons)


def on_remote(fix: Fix) -> bool:
    """Whether the branch of a fix already has exactly the commit that was checked."""
    url = f"https://github.com/{fix.repository}"
    done = subprocess.run(
        ["git", "ls-remote", url, f"refs/heads/{fix.branch}"], capture_output=True, text=True
    )
    return done.stdout.startswith(fix.commit)
