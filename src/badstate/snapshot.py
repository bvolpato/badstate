"""Build the data that the web pages read. The same files serve the local server and the export.

index.json                     systems, claim summaries, next actions, runs, notes
claims/<slug>/<claim>.json     one claim with its checks, files, attempts, and traces
"""

import subprocess
import time
from typing import Any

from . import __version__, assessment
from .blobs import BlobStore
from .charts import read_chart
from .days import day_of
from .engines import Context
from .engines.harness import mirror_path
from .intake import read_leads
from .ledger import Ledger, SystemDir
from .published import win_rows
from .records import Explanation
from .status import CellStatus, CheckStatus, ClaimStatus, next_actions, system_status
from .steering import parked, read_notes
from .wins import all_wins, ordered

MAX_FILE = 200_000
# Lines of source that one place in the code shows.
MAX_EXCERPT = 46


def statuses(ledger: Ledger, only: set[str] | None = None) -> dict[str, dict[str, ClaimStatus]]:
    blobs = BlobStore()
    return {
        slug: system_status(Context(item, blobs, ledger.published))
        for slug, item in ledger.systems.items()
        if only is None or slug in only
    }


def claim_summary(slug: str, status: ClaimStatus) -> dict[str, Any]:
    claim = status.claim
    told = status.system.explanations.get(claim.id)
    return {
        "ref": f"{slug}/{claim.id}",
        "id": claim.id,
        "title": claim.title,
        "statement": claim.statement,
        "kind": claim.kind,
        "origin": claim.origin,
        "depends_on": claim.depends_on,
        "verdict": status.verdict,
        "finding": status.finding,
        "gaps": status.gaps,
        "assessment": assessment.read(status),
        "surprise": status.surprise,
        "dead": claim.dead,
        "headline": told.headline if told else "",
        "severity": told.severity if told and status.verdict == "refuted" else "",
        "impact": told.impact if told else "",
        "shape": shape(status),
        "evidence": [
            {
                "check": check.check.id,
                "engine": check.check.engine,
                "subject": check.subject,
                "verdict": check.verdict,
                "strength": check.strength,
                "confirmations": check.confirmations,
                "controls": check.controls,
                "review": check.review.verdict
                if check.review and not check.review_stale
                else ("stale" if check.review else "none"),
                "cases": cases(check),
            }
            for check in status.checks
        ],
    }


def shape(status: ClaimStatus) -> dict[str, Any] | None:
    """The lanes of a counterexample, for a small picture. A run of the code comes first."""
    checks = sorted(status.checks, key=lambda check: check.subject != "code")
    for check in checks:
        for cell in check.of_role("main"):
            trace = cell.best.outcome.trace if cell.best else None
            if cell.verdict == "refuted" and trace and trace.steps:
                lanes = trace.actors or [""]
                return {
                    "lanes": len(lanes),
                    "steps": [
                        lanes.index(step.actor) if step.actor in lanes else 0
                        for step in trace.steps
                    ],
                    "bad": bool(trace.violated),
                }
    return None


def cases(check: CheckStatus) -> int:
    """How many states or cases the main runs of a check looked at."""
    total = 0
    for cell in check.of_role("main"):
        stats = cell.best.outcome.stats if cell.best else {}
        found = stats.get("distinct", stats.get("cases", stats.get("executions", 0)))
        total += found if isinstance(found, int) else 0
    return total


def changes(check: CheckStatus, cell: CellStatus, pinned: str = "") -> dict[str, Any]:
    """Compare controls with the main settings. Show edits to the main source too."""
    mine = cell.cell.config
    main = check.check.config if cell.cell.role == "control" else {}
    before, after = main.get("constants", {}), mine.get("constants", {})
    patch = mine.get("slice", {}).get("patch", [])
    old = main.get("slice", {}).get("patch", [])
    commit = mine.get("slice", {}).get("commit") or mine.get("commit") or pinned
    original = main.get("slice", {}).get("commit") or main.get("commit") or pinned
    settings = set(mine) - {"slice", "constants", "commit"}
    if mine.get("slice", {}).get("files") != main.get("slice", {}).get("files"):
        settings.add("slice")
    return {
        "constants": [
            {"name": key, "before": before.get(key), "after": value}
            for key, value in after.items()
            if before.get(key) != value
        ],
        "patch": [item for item in patch if item not in old],
        "undone": [item for item in old if item not in patch],
        "commit": commit if commit != original else "",
        "settings": sorted(key for key in settings if mine.get(key) != main.get(key)),
    }


def anchor_errors(system: SystemDir) -> list[str]:
    """Places in the code that do not exist. Without a copy of the source on this machine, none."""
    source, errors = system.system.source, []
    path = mirror_path(source.repo)
    if not (source.commit and path.exists()):
        return []
    atlas = system.system.atlas
    places = [("atlas", item.source) for item in [*atlas.components, *atlas.actions] if item.source]
    places += [(claim.id, item) for claim in system.claims.values() for item in claim.anchors]
    sizes: dict[str, int | None] = {}
    for where, place in places:
        if place.file not in sizes:
            shown = subprocess.run(
                ["git", "-C", str(path), "show", f"{source.commit}:{place.file}"],
                capture_output=True,
            )
            sizes[place.file] = shown.stdout.count(b"\n") + 1 if shown.returncode == 0 else None
        size = sizes[place.file]
        numbers = [int(item) for item in place.lines.split("-") if item.isdigit()]
        if size is None:
            errors.append(f"{system.slug} {where}: no file {place.file} in the source")
        elif numbers and max(numbers) > size:
            errors.append(f"{system.slug} {where}: {place.file} has only {size} lines")
    return errors


def excerpt(status: ClaimStatus, file: str, lines: str) -> dict[str, Any] | None:
    """The lines of the pinned source that a claim names, with a few lines around them."""
    source = status.system.system.source
    first, _, last = lines.partition("-")
    path = mirror_path(source.repo)
    if not (source.commit and path.exists() and first.isdigit()):
        return None
    shown = subprocess.run(
        ["git", "-C", str(path), "show", f"{source.commit}:{file}"], capture_output=True
    )
    if shown.returncode != 0:
        return None
    rows = shown.stdout.decode(errors="replace").splitlines()
    start, end = int(first), int(last) if last.isdigit() else int(first)
    begin, stop = max(1, start - 3), min(len(rows), end + 3, start + MAX_EXCERPT)
    return {
        "file": file,
        "lines": lines,
        "first": begin,
        "marks": [start, min(end, stop)],
        "text": "\n".join(rows[begin - 1 : stop]),
    }


def display_numbers(value: Any) -> Any:
    """Keep large integer witnesses exact when the browser reads JSON."""
    if type(value) is int and abs(value) >= 2**53:
        return str(value)
    if isinstance(value, list):
        return [display_numbers(item) for item in value]
    if isinstance(value, dict):
        return {key: display_numbers(item) for key, item in value.items()}
    return value


def cell_data(status: ClaimStatus, check: CheckStatus, cell: CellStatus) -> dict[str, Any]:
    best = cell.best
    return {
        "variant": cell.cell.variant,
        "role": cell.cell.role,
        "title": cell.cell.extra.get("title", ""),
        "expect": cell.cell.expect if cell.cell.role == "control" else check.check.expect,
        "required_violation": cell.cell.extra.get("violated", ""),
        "control_error": cell.control_error if cell.cell.role == "control" else "",
        "disagreements": [
            {
                "host": item.host,
                "checker": name,
                "verdict": item.outcome.verdict,
                "summary": item.outcome.summary,
            }
            for name, items in [(check.check.engine, cell.conclusive), *cell.opinions.items()]
            for item in items
            if item.outcome.verdict != "inconclusive"
        ]
        if cell.verdict == "conflict"
        else [],
        "point": display_numbers(cell.cell.extra.get("point", {})),
        "verdict": cell.verdict,
        "hosts": cell.hosts,
        "stale": cell.stale,
        "refusal": cell.refusal,
        "job_id": cell.job_id,
        "changes": display_numbers(changes(check, cell, status.system.system.source.commit)),
        "chart": read_chart(status.system, status.claim.id, check.check.id, cell)
        if check.check.chart
        else None,
        "attempts": [
            {
                "attempt_id": item.attempt_id,
                "run_id": item.run_id,
                "host": item.host,
                "platform": f"{item.os}-{item.arch}",
                "sandbox": item.sandbox,
                "wall_ms": item.wall_ms,
                "started": item.started,
                "verdict": item.outcome.verdict,
                "tools": item.tools,
            }
            for item in cell.attempts
        ],
        "outcome": display_numbers(
            best.outcome.model_dump(mode="json", exclude_none=True, by_alias=True)
        )
        if best
        else None,
    }


def check_files(status: ClaimStatus, check: CheckStatus) -> list[dict[str, str]]:
    """Every file that a reader needs: statements first, then proofs and harnesses."""
    names = list(status.system.statement_files(check.check))
    config = check.check.config
    for item in config.get("obligations", []):
        if item["file"] not in names:
            names.append(item["file"])
    if config.get("crate"):
        base = status.system.file(config["crate"])
        for path in sorted((base / "src").rglob("*.rs")):
            names.append(path.relative_to(status.system.path.resolve()).as_posix())
    files = []
    for name in dict.fromkeys(names):
        path = status.system.file(name)
        if path.is_file() and path.stat().st_size < MAX_FILE:
            role = "statement" if name in status.system.statement_files(check.check) else "proof"
            files.append({"path": name, "role": role, "text": path.read_text()})
    return files


def claim_detail(slug: str, status: ClaimStatus, code: bool = False) -> dict[str, Any]:
    """Everything about one claim. `code` adds lines of the pinned source."""
    explanation = status.system.explanations.get(status.claim.id)
    return {
        **claim_summary(slug, status),
        "system": {
            "slug": slug,
            "title": status.system.system.title,
            "source": status.system.system.source.model_dump(),
        },
        "why": status.claim.why,
        "anchors": [item.model_dump() for item in status.claim.anchors],
        "excerpts": [
            found
            for item in (status.claim.anchors if code else [])
            if (found := excerpt(status, item.file, item.lines))
        ],
        "checks": [
            {
                "id": check.check.id,
                "title": check.check.title,
                "engine": check.check.engine,
                "subject": check.subject,
                "expect": check.check.expect,
                "verdict": check.verdict,
                "expected": check.expected,
                "strength": check.strength,
                "confirmations": check.confirmations,
                "controls": check.controls,
                "bounds": check.check.bounds,
                "assumptions": check.check.assumptions,
                "validated_by": check.check.validated_by,
                "review": check.review.model_dump() if check.review else None,
                "review_stale": check.review_stale,
                "statement_digest": status.system.statement_digest(status.claim, check.check),
                "files": check_files(status, check),
                "chart": check.check.chart.model_dump() if check.check.chart else None,
                "cells": [cell_data(status, check, cell) for cell in check.cells],
                "obligations": check.check.config.get("obligations", []),
            }
            for check in status.checks
        ],
        "explanation": explanation.model_dump() if explanation else None,
    }


def runs(ledger: Ledger, omit: set[str] | None = None) -> list[dict[str, Any]]:
    """Every run with its attempts, newest first. Attempts come from the ledger."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for slug, system in ledger.systems.items():
        for claim_id in system.claims:
            if omit and f"{slug}/{claim_id}" in omit:
                continue
            for item in system.attempts(claim_id):
                grouped.setdefault(item.run_id, []).append(
                    {
                        "id": item.attempt_id,
                        "job": item.job_id[:16],
                        "ref": f"{slug}/{claim_id}",
                        "check": item.check,
                        "variant": item.variant,
                        "engine": item.engine,
                        "host": item.host,
                        "platform": f"{item.os}-{item.arch}",
                        "started": item.started,
                        "wall_ms": item.wall_ms,
                        "verdict": item.outcome.verdict,
                        "role": item.role,
                    }
                )
    rows = [run_row(run_id, attempts) for run_id, attempts in grouped.items()]
    rows.sort(key=lambda row: row["started"], reverse=True)
    return rows


def run_row(run_id: str, attempts: list[dict[str, Any]]) -> dict[str, Any]:
    """One run. Its times and hosts come from exactly these attempts."""
    # Two claims can share a job. Its attempt then belongs to both, and ran once.
    unique = list({row["id"]: row for row in attempts}.values())
    unique.sort(key=lambda row: row["started"])
    return {
        "run_id": run_id,
        "started": unique[0]["started"],
        "ended": max(row["started"] + row["wall_ms"] / 1000 for row in unique),
        "hosts": sorted({row["host"] for row in unique}),
        "attempts": unique,
    }


def lab_data(slug: str, claims: dict[str, ClaimStatus], lab) -> dict[str, Any]:
    points: dict[str, dict[str, Any]] = {}
    for reference in lab.checks:
        claim_id, _, check_id = reference.partition("/")
        for check in claims[claim_id].checks:
            if check.check.id != check_id:
                continue
            for cell in check.cells:
                point = cell.cell.extra.get("point")
                if not point:
                    continue
                row = points.setdefault(cell.cell.variant, {"point": point, "verdicts": {}})
                row["verdicts"][reference] = cell.verdict
                row["predicted"] = "holds" if cell.cell.role == "main" else "refuted"
    return {
        "system": slug,
        "title": lab.title,
        "summary": lab.summary,
        "axes": lab.axes,
        "checks": lab.checks,
        "points": list(points.values()),
    }


def win_data(ledger: Ledger, found: dict[str, dict[str, ClaimStatus]]) -> list[dict[str, Any]]:
    if ledger.published:
        return win_rows(ledger.published, found)
    return [
        {
            **item.win.model_dump(mode="json"),
            "state": item.state,
            "digest": item.digest,
            "gates": [
                {"name": gate.name, "passed": gate.passed, "detail": gate.detail}
                for gate in item.gates
            ],
            "verdicts": {ref: status.verdict for ref, status in item.claims.items()},
        }
        for item in ordered(all_wins(ledger, found))
    ]


def index(ledger: Ledger, found: dict[str, dict[str, ClaimStatus]], live: bool) -> dict[str, Any]:
    omitted = parked(ledger) if live else set()
    return {
        "version": __version__,
        # A copy tells the day, and not when somebody works.
        "generated": time.time() if live else day_of(time.time()),
        "live": live,
        "systems": [
            {
                "slug": slug,
                "title": item.system.title,
                "kind": item.system.kind,
                "summary": item.system.summary,
                "question": read_leads(item).get("focus", "") if live else "",
                "source": item.system.source.model_dump(),
                "atlas": item.system.atlas.model_dump(by_alias=True),
                "parked": sum(f"{slug}/{name}" in omitted for name in found[slug]),
                "claims": [
                    claim_summary(slug, status)
                    for name, status in found[slug].items()
                    if f"{slug}/{name}" not in omitted
                ],
                "labs": [
                    lab_data(slug, found[slug], lab)
                    for lab in item.system.labs
                    if not any(f"{slug}/{ref.partition('/')[0]}" in omitted for ref in lab.checks)
                ],
            }
            for slug, item in ledger.systems.items()
        ],
        "next": [
            row for row in next_actions(ledger, found) if row["ref"].split()[0] not in omitted
        ],
        "runs": runs(ledger, omitted),
        "notes": read_notes(ledger),
        "wins": [win for win in win_data(ledger, found) if omitted.isdisjoint(win["claims"])],
    }


def reference_errors(
    explanation: Explanation, status: ClaimStatus, found: dict[str, dict[str, ClaimStatus]]
) -> list[str]:
    """Each reference of an explanation must point at something that exists."""
    errors = []
    checks = {check.check.id: check for check in status.checks}
    for sentence in [*explanation.sentences, *explanation.next, *explanation.limits]:
        if not sentence.refs and sentence in explanation.sentences:
            errors.append(f"no reference: {sentence.text[:60]!r}")
        for reference in sentence.refs:
            kind, _, rest = reference.partition(":")
            good = False
            if kind == "check":
                good = rest in checks
            elif kind == "claim":
                slug, _, claim_id = rest.rpartition("/")
                good = claim_id in found.get(slug or status.system.slug, {})
            elif kind == "source":
                good = bool(rest)
            elif kind == "obligation":
                check_id, _, item = rest.partition("/")
                good = check_id in checks and any(
                    row["id"] == item
                    for row in checks[check_id].check.config.get("obligations", [])
                )
            elif kind == "step":
                where, _, number = rest.partition("#")
                check_id, _, variant = where.partition("/")
                for cell in checks[check_id].cells if check_id in checks else []:
                    trace = cell.best.outcome.trace if cell.best else None
                    if cell.cell.variant == variant and trace:
                        good = number.isdigit() and 1 <= int(number) <= len(trace.steps)
            elif kind == "cell":
                check_id, _, variant = rest.partition("/")
                good = check_id in checks and any(
                    cell.cell.variant == variant for cell in checks[check_id].cells
                )
            if not good:
                errors.append(f"bad reference {reference!r}")
    return errors
