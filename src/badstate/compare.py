"""Compare the checkers of one question.

The ledger has what each checker found. A local build of a checker can also run every question that the
ledger answers. Those runs are not written to the ledger: a local build has no pin.
"""

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import toolchains
from .blobs import BlobStore
from .controller import Controller
from .engines import ENGINES, Context
from .hosts import Host, Worker, load_hosts
from .ledger import Ledger, SystemDir
from .protocol import Result
from .queue import Queue
from .records import Claim, Outcome
from .status import CellStatus, claim_status, dispute


@dataclass
class Comparison:
    agree: int = 0
    disputes: list[str] = field(default_factory=list)
    # Differences that both checkers allow, such as another trace to the same fault.
    notes: list[str] = field(default_factory=list)
    # No conclusive answer from the other checker.
    open: list[str] = field(default_factory=list)

    def add(self, where: str, mine: Outcome, other: Outcome) -> None:
        if other.verdict == "inconclusive":
            self.open.append(f"{where}: {other.summary} {other.detail[-300:]}".strip())
            return
        reason = dispute(mine, other)
        if reason:
            self.disputes.append(f"{where}: {reason}")
            return
        self.agree += 1
        if mine.trace and other.trace:
            if mine.trace.violated != other.trace.violated:
                self.notes.append(
                    f"{where}: broke {other.trace.violated}, not {mine.trace.violated}"
                )
            elif len(mine.trace.steps) != len(other.trace.steps):
                count = f"{len(other.trace.steps)} states, not {len(mine.trace.steps)}"
                self.notes.append(f"{where}: the trace has {count}")


def questions(ledger: Ledger, targets: list[tuple[SystemDir, Claim]], blobs: BlobStore):
    """Each run that has a verdict, with its place in the ledger."""
    for system, claim in targets:
        context = Context(system, blobs, ledger.published)
        for check in claim_status(context, claim).checks:
            for cell in check.cells:
                if cell.conclusive:
                    where = f"{system.slug}/{claim.id} {check.check.id} {cell.cell.variant}"
                    yield where, context, cell


def recorded(ledger: Ledger, targets: list[tuple[SystemDir, Claim]], backend: str) -> Comparison:
    """Compare what the ledger has."""
    found = Comparison()
    for where, _, cell in questions(ledger, targets, BlobStore()):
        if backend not in cell.opinions:
            continue
        attempts = cell.opinions[backend]
        if not attempts:
            found.open.append(f"{where}: not run")
            continue
        chosen = cell.conclusive_opinions(backend) or attempts[-1:]
        mine = cell.conclusive[-1].outcome
        # One dispute is enough, also if a later run on another host agrees.
        worst = next((item for item in chosen if dispute(mine, item.outcome)), chosen[-1])
        found.add(where, mine, worst.outcome)
    return found


def local_host() -> Host:
    local = [host for host in load_hosts().values() if host.transport == "local"]
    return local[0] if local else Host(alias="local", transport="local", min_slots=1)


def with_build(
    ledger: Ledger, targets: list[tuple[SystemDir, Claim]], backend: str, binary: Path, log=print
) -> Comparison:
    """Run a local build on this machine, in the sandbox of the worker, and compare."""
    blobs, queue, host = BlobStore(), Queue(), local_host()
    facts = Worker(host, blobs).bootstrap()
    toolchains.use_build(backend, binary, facts["os"], facts["arch"])
    run_id = time.strftime("compare-%Y%m%d-%H%M%S")
    by_job: dict[str, list[tuple[str, Context, CellStatus]]] = {}
    for where, context, cell in questions(ledger, targets, blobs):
        # A new tool gives a new job.
        spec = ENGINES[cell.cell.check.engine].others(context, cell.cell).get(backend)
        if spec is None:
            continue
        if spec.job_id not in by_job:
            queue.enqueue(run_id, spec, f"compare {where}")
        by_job.setdefault(spec.job_id, []).append((where, context, cell))
    found, results = Comparison(), {}
    if by_job:
        Controller({host.alias: host}, queue, blobs, log).run(run_id)
        for row in queue.results(run_id):
            if row["state"] == "recorded":
                results[row["job_id"]] = Result(**json.loads(row["result"]))
    for job_id, items in by_job.items():
        for where, context, cell in items:
            if job_id not in results:
                found.open.append(f"{where}: this machine cannot run it")
                continue
            engine = ENGINES[cell.cell.check.engine]
            outcome = engine.interpret(context, cell.cell, results[job_id])
            found.add(where, cell.conclusive[-1].outcome, outcome)
    return found
