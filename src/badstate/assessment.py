"""Separate a judgment about a contract from the checker verdict and statement review."""

import yaml

from .canon import digest
from .ledger import LedgerError
from .records import Assessment, AssessmentKind
from .status import ClaimStatus


def basis(status: ClaimStatus) -> str:
    """Pin the words and current evidence that a reader could see, including the witnesses."""
    system, claim = status.system, status.claim
    explanation = system.explanations.get(claim.id)
    checks = [
        {
            "subject": check.subject,
            "review": check.review.model_dump() if check.review else None,
            "stale": check.review_stale,
            "cells": [
                {
                    "job": cell.job_id,
                    "verdict": cell.verdict,
                    "hosts": cell.hosts,
                    "refusal": cell.refusal,
                    "outcomes": [
                        digest(item.outcome.model_dump(mode="json", exclude_none=True))
                        for item in cell.conclusive
                    ],
                }
                for cell in check.cells
            ],
        }
        for check in status.checks
    ]
    return digest(
        {
            "source": system.system.source.model_dump(),
            "claim": claim.model_dump(mode="json"),
            "explanation": explanation.model_dump() if explanation else None,
            "checks": checks,
            "gaps": status.gaps,
        }
    )


def objection(status: ClaimStatus, kind: AssessmentKind) -> str:
    if kind == "unresolved":
        return ""
    if kind == "supported":
        if status.verdict != "holds" or status.gaps:
            return "A supported claim needs complete evidence for every check."
    elif status.verdict != "refuted":
        return "This assessment needs a refuted claim."
    if kind == "bug":
        if status.gaps:
            return "Resolve the evidence gaps before calling this a bug."
        from .fixes import case_digest, recorded_release

        source = status.system.system.source
        for check in status.checks:
            if check.subject != "code" or check.check.engine not in ("cargo", "python"):
                continue
            for cell in check.of_role("main"):
                config = cell.cell.config
                if cell.verdict != "refuted":
                    continue
                if config.get("pinned") or config.get("slice"):
                    if not case_digest(config, source, source.commit):
                        continue
                elif source.type != "inline" and not recorded_release(status.system, cell):
                    continue
                witness = cell.best.outcome
                if witness.counterexample or (witness.trace and witness.trace.steps):
                    return ""
        return "A bug assessment needs a code counterexample on the declared source or a pinned release."
    return ""


def read(status: ClaimStatus) -> dict | None:
    record = status.system.assessments.get(status.claim.id)
    if record is None:
        return None
    return {
        "kind": record.kind,
        "reason": record.reason,
        "stale": bool(objection(status, record.kind)) or record.digest != basis(status),
    }


def save(status: ClaimStatus, kind: AssessmentKind, reason: str, *, replace: bool = True) -> None:
    if not reason.strip():
        raise LedgerError("Explain the contract and the limits of the evidence.")
    error = objection(status, kind)
    if error:
        raise LedgerError(f"{status.claim.id}: {error}")
    record = Assessment(kind=kind, reason=reason.strip(), digest=basis(status))
    path = status.system.file(f"assessments/{status.claim.id}.yaml")
    path.parent.mkdir(exist_ok=True)
    text = yaml.safe_dump(record.model_dump(), sort_keys=False, width=100)
    with path.open("w" if replace else "x") as stream:
        stream.write(text)
    status.system.assessments[status.claim.id] = record
