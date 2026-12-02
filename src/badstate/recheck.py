"""Reinterpret saved worker results. Never run a job or update an attempt."""

import hashlib
import re
import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, closing
from typing import Any

from . import toolchains
from .blobs import BlobStore
from .canon import digest, sha256
from .engines import ENGINES, Context
from .ledger import Ledger, LedgerError, SystemDir
from .paths import state_dir
from .protocol import JobSpec, Result
from .records import Attempt, Claim
from .runner import TRIAL, Work, build_attempt

# Malformed input and parser errors may contain private paths or checker output.
INVALID = (LedgerError, OSError, LookupError, ValueError, TypeError, AttributeError, OverflowError)


def _compare(work: Work, record: Attempt, row: sqlite3.Row) -> str:
    spec = work.spec
    result = Result.model_validate_json(row["result"])
    if (
        row["state"] != "recorded"
        or row["run_id"].startswith(TRIAL)
        or row["job_id"] != record.job_id
        or JobSpec.model_validate_json(row["spec"]).job_id != record.job_id
        or result.protocol != spec.protocol
        or result.job_id != record.job_id
    ):
        return "Saved job does not match the current job."
    tools = {
        name: (toolchains.resolve(name, result.os, result.arch) or {}).get("sha256")
        for name in spec.tools
    }
    if result.tools != tools:
        return "Worker tool digests do not match the pinned tools."
    files = {item.path for item in result.outputs}
    logs = {f"step{i}.{stream}" for i in range(len(spec.steps)) for stream in ("stdout", "stderr")}
    if not logs <= files or len(files) != len(result.outputs):
        return "Missing or duplicate worker logs."
    for item in result.outputs:
        if not re.fullmatch("[0-9a-f]{64}", item.sha256):
            return "Invalid worker output digest."
        data = work.context.blobs.get(item.sha256)
        if len(data) != item.size or sha256(data) != item.sha256:
            return "Worker output checksum or size mismatch."
    rebuilt = build_attempt(work, dict(row), result, row["run_id"])
    if record.model_dump(exclude={"outcome"}) != rebuilt.model_dump(exclude={"outcome"}):
        return "Record metadata does not match the saved job and worker result."
    skip: dict[str, Any] = {"summary": True, "detail": True}
    if spec.engine in ("tlc", "trace"):
        # These labels come from current narration templates, not from the worker.
        skip["trace"] = {"steps": {"__all__": {"text"}}}
    saved = record.outcome.model_dump(exclude=skip)
    current = rebuilt.outcome.model_dump(exclude=skip)
    changed = [name for name in saved if digest(saved[name]) != digest(current[name])]
    return "Changed checker result: " + ", ".join(changed) if changed else ""


def _check(work: Work, record: Attempt, queues: list[sqlite3.Connection]) -> str:
    for db in queues:
        try:
            row = db.execute(
                "SELECT a.*, j.spec FROM attempts a LEFT JOIN jobs j USING(job_id) "
                "WHERE a.attempt_id = ?",
                (record.attempt_id,),
            ).fetchone()
            if row is not None:
                return _compare(work, record, row)
        except FileNotFoundError:
            return "Missing saved worker output."
        except (sqlite3.Error, *INVALID):
            return "Cannot read or interpret the saved worker result."
    return "No saved worker result in the local queue."


def _current(
    context: Context, claim: Claim, errors: list[str], archives: set[str]
) -> Iterator[tuple[str, Work, Attempt]]:
    ref = f"{context.system.slug}/{claim.id}"
    records = context.system.attempts(claim.id)
    if not claim.checks:
        errors.append(f"{ref}: No checks.")
    for check in claim.checks:
        engine = ENGINES[check.engine]
        cells = engine.cells(check)
        if not cells:
            errors.append(f"{ref}/{check.id}: No cases.")
        for cell in cells:
            where = f"{ref}/{check.id} {cell.variant}"
            try:
                if engine.refuse(context, cell):
                    errors.append(f"{where}: The engine refused this case.")
                    continue
                spec = engine.job(context, cell)
                job_id = spec.job_id
                # The job hashes local files but looks up source archives by name.
                for item in spec.inputs:
                    if item.unpack and item.sha256 not in archives:
                        if not re.fullmatch("[0-9a-f]{64}", item.sha256):
                            raise ValueError("Invalid archive digest.")
                        with context.blobs.path(item.sha256).open("rb") as archive:
                            if hashlib.file_digest(archive, "sha256").hexdigest() != item.sha256:
                                errors.append(f"{where}: Source archive checksum mismatch.")
                        archives.add(item.sha256)
            except INVALID:
                errors.append(f"{where}: Cannot rebuild this job from local inputs.")
                continue
            current = [
                item
                for item in records
                if item.check == check.id
                and item.variant == cell.variant
                and item.job_id == job_id
                and item.outcome.verdict != "inconclusive"
            ]
            if not current:
                errors.append(f"{where}: No current conclusive record.")
            work = Work(context, claim, cell, spec, [])
            for item in current:
                yield where, work, item


def verify(ledger: Ledger, targets: list[tuple[SystemDir, Claim]]) -> tuple[int, list[str]]:
    """Compare each current conclusive primary record with its original local evidence."""
    directory = state_dir(ledger.root)
    blobs = BlobStore()
    archives: set[str] = set()
    count, errors = 0, []
    with ExitStack() as stack:
        queues = []
        # Early versions used one queue for every ledger.
        for path in (directory / "queue.db", directory.parent.parent / "queue.db"):
            if path.is_file():
                try:
                    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
                except sqlite3.Error:
                    return 0, ["Cannot open the local queue for reading."]
                db.row_factory = sqlite3.Row
                queues.append(stack.enter_context(closing(db)))
        for system, claim in targets:
            context = Context(system, blobs, offline=True)
            try:
                for where, work, record in _current(context, claim, errors, archives):
                    count += 1
                    error = _check(work, record, queues)
                    if error:
                        errors.append(f"{where} {record.attempt_id}: {error}")
            except INVALID:
                errors.append(f"{system.slug}/{claim.id}: Cannot read the checks or records.")
    return count, errors
