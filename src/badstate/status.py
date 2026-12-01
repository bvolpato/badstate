"""Derive verdicts. This module reads records and writes nothing.

An attempt counts only if its job is the job that the current files produce. An edit to a model,
a proof, or a setting therefore makes old attempts stale.
"""

from dataclasses import dataclass, field

from .engines import ENGINES, Cell, Context
from .ledger import Ledger, LedgerError, SystemDir
from .records import Attempt, Check, Claim, Outcome, Review

ORDER = {"sampled": 0, "bounded": 1, "proved": 2}


@dataclass
class CellStatus:
    cell: Cell
    job_id: str
    attempts: list[Attempt]
    stale: int
    refusal: str = ""
    # What other checkers found for the same question.
    opinions: dict[str, list[Attempt]] = field(default_factory=dict)

    @property
    def conclusive(self) -> list[Attempt]:
        return [item for item in self.attempts if item.outcome.verdict != "inconclusive"]

    @property
    def verdict(self) -> str:
        """`conflict` means that two runs disagree. That is a fault in our tools."""
        verdicts = {item.outcome.verdict for item in self.conclusive}
        if len(verdicts) > 1 or self.disputes:
            return "conflict"
        if verdicts:
            return verdicts.pop()
        return "inconclusive" if self.attempts else "not-run"

    @property
    def disputes(self) -> dict[str, str]:
        """Other checkers that contradict this run. Without a run of its own, a cell has none."""
        if not self.conclusive:
            return {}
        mine, found = self.conclusive[-1].outcome, {}
        for name in self.opinions:
            for item in self.conclusive_opinions(name):
                reason = dispute(mine, item.outcome)
                if reason:
                    found[name] = reason
        return found

    def conclusive_opinions(self, name: str) -> list[Attempt]:
        found = self.opinions.get(name, [])
        return [item for item in found if item.outcome.verdict != "inconclusive"]

    @property
    def hosts(self) -> list[str]:
        """The hosts that confirm the run. Another checker does not add one."""
        return sorted({item.host for item in self.conclusive})

    @property
    def best(self) -> Attempt | None:
        pool = self.conclusive or self.attempts
        return pool[-1] if pool else None


def dispute(mine: Outcome, other: Outcome) -> str:
    """How two conclusive runs of one question contradict each other, or nothing."""
    if mine.verdict != other.verdict:
        return f"found {other.verdict}, not {mine.verdict}"
    # A complete search has one number of states. Another number needs an explanation.
    counts = [item.stats.get("distinct") for item in (mine, other)]
    if mine.verdict == "holds" and None not in counts and counts[0] != counts[1]:
        return f"explored {counts[1]} states, not {counts[0]}"
    return ""


@dataclass
class CheckStatus:
    check: Check
    cells: list[CellStatus]
    subject: str
    review: Review | None = None
    review_stale: bool = False

    def of_role(self, role: str) -> list[CellStatus]:
        return [item for item in self.cells if item.cell.role == role]

    @property
    def controls(self) -> str:
        """`passed` if each control gives its known answer, `vacuous` if one does not."""
        controls = self.of_role("control")
        if not controls:
            return "none"
        done = [item for item in controls if item.verdict not in ("not-run", "inconclusive")]
        if any(item.verdict != item.cell.expect for item in done):
            return "vacuous"
        return "passed" if len(done) == len(controls) else "missing"

    @property
    def verdict(self) -> str:
        verdicts = [item.verdict for item in self.of_role("main")]
        if any(item.verdict == "conflict" for item in self.cells):
            return "conflict"
        found = None
        if "refuted" in verdicts:
            found = "refuted"
        elif all(item == "holds" for item in verdicts):
            found = "holds"
        if found:
            gaps = {"vacuous": "vacuous", "missing": "unproven-control"}
            return gaps.get(self.controls, found)
        return "inconclusive" if "inconclusive" in verdicts else "not-run"

    @property
    def conflict(self) -> str:
        """Who disagrees."""
        for item in self.cells:
            for name, reason in item.disputes.items():
                return f"{name} {reason} ({item.cell.variant})."
        return "Two hosts disagree."

    @property
    def strength(self) -> str | None:
        found = [
            item.best.outcome.strength
            for item in self.of_role("main")
            if item.best and item.best.outcome.strength
        ]
        return min(found, key=lambda value: ORDER[value]) if found else None

    @property
    def confirmations(self) -> int:
        """The number of hosts that agree on every run of this check."""
        return min((len(item.hosts) for item in self.cells if item.verdict != "not-run"), default=0)

    @property
    def expected(self) -> bool:
        return self.verdict == self.check.expect


@dataclass
class ClaimStatus:
    system: SystemDir
    claim: Claim
    checks: list[CheckStatus]
    notes: list[str] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        if self.claim.dead:
            return "dead"
        verdicts = [item.verdict for item in self.checks]
        for value in ("conflict", "refuted", "vacuous"):
            if value in verdicts:
                return value
        if verdicts and all(value == "holds" for value in verdicts):
            return "holds"
        return "partial" if "holds" in verdicts else "open"

    @property
    def finding(self) -> bool:
        """A counterexample on the code, not only on a model."""
        return any(item.verdict == "refuted" and item.subject == "code" for item in self.checks)

    @property
    def surprise(self) -> bool:
        done = [item for item in self.checks if item.verdict in ("holds", "refuted")]
        return any(not item.expected for item in done)


def cell_status(context: Context, claim: Claim, cell: Cell, attempts: list[Attempt]) -> CellStatus:
    engine, refusal, job_id = ENGINES[cell.check.engine], "", None
    others: dict[str, str] = {}
    if context.published:
        where = f"{context.system.slug}/{claim.id}/{cell.check.id}"
        job_id = context.published.jobs.get((where, cell.variant))
    if job_id is None:
        job_id = ""
        try:
            refusal = engine.refuse(context, cell) or ""
            if not refusal:
                job_id = engine.job(context, cell).job_id
                others = {name: spec.job_id for name, spec in engine.others(context, cell).items()}
        except LedgerError as error:
            # One wrong file or patch must not hide all other claims.
            refusal = str(error)
    mine = [
        item for item in attempts if item.check == cell.check.id and item.variant == cell.variant
    ]
    current = [item for item in mine if item.job_id == job_id and not refusal]
    opinions = {
        name: [item for item in mine if item.job_id == other] for name, other in others.items()
    }
    stale = len(mine) - len(current) - sum(len(items) for items in opinions.values())
    return CellStatus(cell, job_id, current, stale, refusal, opinions)


def claim_status(context: Context, claim: Claim) -> ClaimStatus:
    system = context.system
    attempts = system.attempts(claim.id)
    checks = []
    for check in claim.checks:
        cells = [
            cell_status(context, claim, cell, attempts)
            for cell in ENGINES[check.engine].cells(check)
        ]
        where = f"{system.slug}/{claim.id}/{check.id}"
        recorded = context.published.statements.get(where) if context.published else None
        current = recorded or system.statement_digest(claim, check)
        reviews = [
            item for item in system.reviews if item.claim == claim.id and item.check == check.id
        ]
        fresh = [item for item in reviews if item.digest == current]
        review = (fresh or reviews or [None])[-1]
        stale = bool(reviews) and not fresh
        checks.append(CheckStatus(check, cells, check.subject, review, stale))
    return ClaimStatus(system, claim, checks)


def system_status(context: Context) -> dict[str, ClaimStatus]:
    found = {key: claim_status(context, claim) for key, claim in context.system.claims.items()}
    # A model counts as validated only while its trace check holds.
    for status in found.values():
        for check in status.checks:
            if check.check.subject == "validated-model":
                claim_id, _, check_id = check.check.validated_by.partition("/")
                support = [
                    item
                    for item in (found[claim_id].checks if claim_id in found else [])
                    if item.check.id == check_id
                ]
                if not support or support[0].verdict != "holds":
                    check.subject = "model"
    return found


def next_actions(ledger: Ledger, statuses: dict[str, dict[str, ClaimStatus]]) -> list[dict]:
    """What needs attention, most urgent first."""
    rows = []
    for slug, claims in statuses.items():
        for claim_id, status in claims.items():
            where = f"{slug}/{claim_id}"
            if status.verdict == "dead":
                continue
            for check in status.checks:
                ref = f"{where} {check.check.id}"
                if check.verdict == "conflict":
                    rows.append((0, ref, f"{check.conflict} Find the fault in the tools."))
                elif check.verdict == "vacuous":
                    rows.append((1, ref, "A control passed. The check cannot see that fault."))
                elif check.verdict in ("holds", "refuted") and not check.expected:
                    rows.append((1, ref, f"Expected {check.check.expect}, found {check.verdict}."))
                elif check.verdict in ("not-run", "unproven-control"):
                    rows.append((3, ref, "Run this check."))
                elif check.verdict == "inconclusive":
                    rows.append((2, ref, "The check did not finish. Read its detail."))
                elif check.confirmations < 2:
                    rows.append((4, ref, "Confirm on a second host."))
                if check.review is None:
                    rows.append((5, ref, "No reader compared the formal statement."))
                elif check.review_stale:
                    rows.append((4, ref, "The statement changed after its review."))
                elif check.review.verdict != "faithful":
                    rows.append((2, ref, f"The reader found: {check.review.verdict}."))
            if claim_id not in status.system.explanations:
                rows.append((6, where, "No explanation yet."))
    rows.sort(key=lambda row: (row[0], row[1]))
    return [{"urgency": urgency, "ref": ref, "text": text} for urgency, ref, text in rows]
