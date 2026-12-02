"""Run checks on hosts and write attempts. This is the only writer of attempts."""

import json
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from .blobs import BlobStore
from .canon import sha256
from .controller import BUSY_S, Busy, Controller
from .engines import ENGINES, Cell, Context
from .hosts import Host, TransportError, Worker, WorkerError, run_hosts
from .ledger import Ledger, SystemDir
from .paths import state_dir
from .protocol import JobSpec, Result
from .queue import MAX_ATTEMPTS, Queue
from .records import Attempt, Claim
from .status import cell_status

# The checker that makes verdicts, or every checker of a check.
MAIN, ALL = "main", "all"

# A run that the person only wanted to see. The ledger never takes its results.
TRIAL = "try"


@dataclass
class Work:
    context: Context
    claim: Claim
    cell: Cell
    spec: JobSpec
    # Hosts whose results the ledger already has.
    done: list[str]


@dataclass
class RunReport:
    run_id: str
    written: list[tuple[SystemDir, Attempt]]
    reused: int
    refused: list[str]
    counts: dict[str, int]


def plan(
    ledger: Ledger,
    blobs: BlobStore,
    targets: list[tuple[SystemDir, Claim]],
    confirm: int,
    force: bool,
    only: Callable[[Cell], bool] = lambda cell: True,
    backend: str = MAIN,
) -> tuple[list[Work], int, list[str]]:
    """Find the runs that the ledger does not have yet. `backend` is MAIN, ALL, or a checker."""
    work, reused, refused = [], 0, []
    for system, claim in targets:
        context = Context(system, blobs)
        attempts = system.attempts(claim.id)
        for check in claim.checks:
            engine = ENGINES[check.engine]
            for cell in engine.cells(check):
                if not only(cell):
                    continue
                status = cell_status(context, claim, cell, attempts)
                if status.refusal:
                    refused.append(f"{system.slug}/{claim.id} {cell.variant}: {status.refusal}")
                    continue
                jobs = []
                if backend in (MAIN, ALL):
                    jobs.append((engine.job(context, cell), status.hosts))
                for name, spec in engine.others(context, cell).items():
                    if backend in (name, ALL):
                        found = {item.host for item in status.conclusive_opinions(name)}
                        jobs.append((spec, sorted(found)))
                for spec, done in jobs:
                    if not force and len(done) >= confirm:
                        reused += 1
                    else:
                        work.append(Work(context, claim, cell, spec, [] if force else done))
    return work, reused, refused


def run(
    ledger: Ledger,
    targets: list[tuple[SystemDir, Claim]],
    hosts: dict[str, Host] | None = None,
    confirm: int = 1,
    force: bool = False,
    only: Callable[[Cell], bool] = lambda cell: True,
    log: Callable[[str], None] = print,
    on_progress: Callable[[dict[str, int]], None] | None = None,
    on_attempt: Callable[[SystemDir, Attempt], None] | None = None,
    queue_path: Path | None = None,
    backend: str = MAIN,
    record: bool = True,
) -> RunReport:
    """Run what has no result yet. Without `record`, the ledger stays as it is."""
    blobs = BlobStore()
    work, reused, refused = plan(ledger, blobs, targets, confirm, force, only, backend)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_id = f"{'run' if record else TRIAL}-{stamp}-{secrets.token_hex(5)}"
    queue = Queue(queue_path)
    queue.note_code(run_id, code_digests())
    if record and not force and adopt(queue, work):
        # Results from a run that stopped early can make some of this work unnecessary.
        work, reused, refused = plan(ledger, blobs, targets, confirm, force, only, backend)
    by_job: dict[str, list[Work]] = {}
    for item in work:
        by_job.setdefault(item.spec.job_id, []).append(item)
    if by_job:
        local_only = any(system.system.source.type == "folder" for system, _ in targets)
        chosen = run_hosts(hosts, local_only=local_only)
    for job_id, items in by_job.items():
        first = items[0]
        label = f"{first.context.system.slug}/{first.claim.id} {first.cell.check.id} "
        done = set.intersection(*(set(item.done) for item in items))
        need = confirm - len(done)
        queue.enqueue(run_id, first.spec, label + first.cell.variant, need, sorted(done))
        assert job_id == first.spec.job_id
    counts = {"jobs": 0, "done": 0, "active": 0, "open": 0, "exhausted": 0}
    written: list[tuple[SystemDir, Attempt]] = []
    seen: set[str] = set()

    def collect(_counts: dict[str, int] | None = None) -> None:
        """Write attempts as results arrive, so that an interrupted run keeps its evidence."""
        for row in queue.results(run_id):
            if row["state"] != "recorded" or row["attempt_id"] in seen:
                continue
            seen.add(row["attempt_id"])
            result = Result(**json.loads(row["result"]))
            for item in by_job.get(row["job_id"], []):
                attempt = build_attempt(item, row, result, run_id)
                if record:
                    item.context.system.write_attempt(attempt)
                written.append((item.context.system, attempt))
                if on_attempt:
                    on_attempt(item.context.system, attempt)
        if _counts is not None and on_progress:
            on_progress(_counts)

    if by_job:
        specs = [items[0].spec for items in by_job.values()]
        missing = prepare(chosen, specs, blobs, log)
        try:
            counts = run_queue(run_id, chosen, queue, blobs, log, collect)
        finally:
            collect()
            save_events(queue, run_id)
        # The queue has one row per job. Another run can claim it while this one waits.
        moved = len(by_job) - counts["jobs"]
        if moved > 0:
            log("Another run took over queued work. Run the check again.")
            counts["jobs"] += moved
            counts["open"] += moved
    if by_job and counts["open"]:
        for line in unfinished(queue, run_id, by_job, missing):
            log(line)
    return RunReport(run_id, written, reused, refused, counts)


def prepare(
    hosts: dict[str, Host], specs: list[JobSpec], blobs: BlobStore, log: Callable[[str], None]
) -> dict[str, str]:
    """Install the tools that the jobs need. Return why a host is not ready."""
    reasons: dict[str, str] = {}

    def ready(host: Host) -> None:
        worker = Worker(host, blobs)
        try:
            worker.bootstrap()
            wanted = {tool for spec in specs if worker.supports(spec) for tool in spec.tools}
            todo = worker.missing_tools(sorted(wanted))
            if todo:
                log(f"{host.alias}: installing {', '.join(todo)}")
                worker.install_tools(todo)
        except (TransportError, WorkerError) as error:
            # The controller talks to the host again, and gives up by its own rules.
            reasons[host.alias] = str(error)[:200]
            return
        for spec in specs:
            if not worker.supports(spec):
                reasons.setdefault(host.alias, "does not have what some jobs need")

    threads = [threading.Thread(target=ready, args=(host,), daemon=True) for host in hosts.values()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return reasons


def unfinished(
    queue: Queue, run_id: str, by_job: dict[str, list[Work]], reasons: dict[str, str]
) -> list[str]:
    """Which jobs no host ran, what they need, and why a host was not ready."""
    recorded = {row["job_id"] for row in queue.results(run_id) if row["state"] == "recorded"}
    lines = []
    for job_id, items in by_job.items():
        if job_id not in recorded:
            item = items[0]
            needs = ", ".join([f"{item.spec.limits.cpus} free CPUs", *item.spec.needs])
            where = f"{item.context.system.slug}/{item.claim.id} {item.cell.check.id}"
            lines.append(f"not run: {where} {item.cell.variant} (needs {needs})")
    if not lines:
        lines.append("A second host is missing for some jobs.")
    lines += [f"{alias}: {reason}" for alias, reason in sorted(reasons.items())]
    return lines[:12]


def when_free(work: Callable[[], Any], log: Callable[[str], None]) -> Any:
    """Run the controller. One ledger has one controller, so a second run waits for the first."""
    told = False
    while True:
        try:
            return work()
        except Busy:
            if not told:
                log("another run of this ledger is in progress, waiting")
            told = True
            time.sleep(2)


def waiting_for_cpus(controller: Controller, run_id: str) -> bool:
    """Can lower load on ready hosts complete any of the remaining jobs?"""
    workers = {}
    for alias, facts in controller.facts.items():
        host = controller.hosts[alias]
        worker = Worker(host, controller.blobs)
        worker.facts = facts
        free = controller._slots(host, facts, 0)
        peak = controller._slots(host, {**facts, "load1": 0}, 0)
        workers[alias] = worker, free, peak
    queue = controller.queue
    rows = queue.db.execute(
        "SELECT job_id, spec, confirm, skip FROM jobs WHERE run_id = ?", (run_id,)
    )
    for row in rows:
        recorded, active, failures = queue._counts(row["job_id"], run_id)
        need = row["confirm"] - len(recorded)
        if need <= 0 or active or failures >= MAX_ATTEMPTS:
            continue
        spec = JobSpec(**json.loads(row["spec"]))
        slots = spec.limits.cpus
        ready = []
        for alias in workers.keys() - recorded - set(json.loads(row["skip"])):
            worker, free, peak = workers[alias]
            if peak >= slots and worker.supports(spec) and not worker.missing_tools(spec.tools):
                ready.append(free)
        # The controller waits for zero slots, but treats any positive number as idle.
        if len(ready) >= need and any(0 < free < slots for free in ready):
            return True
    return False


def run_queue(
    run_id: str,
    hosts: dict[str, Host],
    queue: Queue,
    blobs: BlobStore,
    log: Callable[[str], None],
    collect: Callable[[dict[str, int]], None] | None = None,
) -> dict[str, int]:
    """Retry temporary CPU shortages without enqueueing the work again."""
    deadline = None
    while True:
        controller = Controller(hosts, queue, blobs, log)
        with controller.lock_file:
            counts = when_free(partial(controller.run, run_id, collect), log)
        if not counts["open"] or not waiting_for_cpus(controller, run_id):
            return counts
        if deadline is None:
            deadline = time.monotonic() + BUSY_S
            log(f"Waiting up to {BUSY_S} seconds for more free CPUs.")
        left = deadline - time.monotonic()
        if left <= 0:
            return counts
        time.sleep(min(10, left))


def code_digests() -> dict[str, str]:
    """The code that writes event logs. A log says nothing about another version."""
    base = Path(__file__).parent
    names = ("queue.py", "controller.py", "worker/bsworker.py")
    return {name: sha256((base / name).read_bytes()) for name in names}


def resume(
    ledger: Ledger,
    run_id: str,
    hosts: dict[str, Host] | None = None,
    log: Callable[[str], None] = print,
    queue_path: Path | None = None,
) -> tuple[dict[str, int], int]:
    """Finish a run whose controller stopped, and write its results."""
    blobs, queue = BlobStore(), Queue(queue_path)
    queue.note_code(run_id, code_digests())
    # The ledger can have changed since these inputs were queued.
    chosen = run_hosts(hosts, local_only=True)
    counts = run_queue(run_id, chosen, queue, blobs, log)
    save_events(queue, run_id)
    targets = [
        (system, claim) for system in ledger.systems.values() for claim in system.claims.values()
    ]
    work, _, _ = plan(ledger, blobs, targets, confirm=1, force=True, backend=ALL)
    return counts, adopt(queue, work, run_id)


def adopt(queue: Queue, work: list[Work], run_id: str = "") -> int:
    """Write results that the queue has and the ledger does not have."""
    count = 0
    for item in work:
        mine = item.context.system.attempts(item.claim.id)
        known = {attempt.attempt_id for attempt in mine}
        hosts = {
            attempt.host
            for attempt in mine
            if attempt.job_id == item.spec.job_id
            and (attempt.check, attempt.variant) == (item.cell.check.id, item.cell.variant)
        }
        for row in queue.recorded_for(item.spec.job_id):
            # One result per host is enough, unless the person asks for one run.
            wanted = row["run_id"] == run_id if run_id else row["host"] not in hosts
            trial = row["run_id"].startswith(TRIAL)
            if row["attempt_id"] in known or not wanted or trial:
                continue
            result = Result(**json.loads(row["result"]))
            attempt = build_attempt(item, dict(row), result, row["run_id"])
            item.context.system.write_attempt(attempt)
            hosts.add(row["host"])
            count += 1
    return count


def build_attempt(item: Work, row: dict, result: Result, run_id: str) -> Attempt:
    engine = ENGINES[item.cell.check.engine]
    outcome = engine.interpret(item.context, item.cell, result)
    return Attempt(
        attempt_id=result.attempt_id,
        job_id=result.job_id,
        run_id=run_id,
        claim=item.claim.id,
        check=item.cell.check.id,
        variant=item.cell.variant,
        role=item.cell.role,
        engine=item.cell.check.engine,
        host=row["host"],
        os=result.os,
        arch=result.arch,
        sandbox=result.sandbox,
        tools=item.spec.tool_versions,
        inputs={part.path: part.sha256 for part in item.spec.inputs},
        started=result.started,
        wall_ms=int((result.ended - result.started) * 1000),
        max_rss_mb=result.max_rss_mb,
        outcome=outcome,
    )


def save_events(queue: Queue, run_id: str) -> Path:
    """Keep the event log of a run. The protocol model is checked against these logs."""
    path = state_dir() / "events" / f"{run_id}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(queue.events(run_id), indent=1))
    return path
