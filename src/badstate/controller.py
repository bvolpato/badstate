"""The one brain. It leases jobs to hosts, collects results, and survives restarts.

Each host has one thread. A thread talks to one worker, so a slow host delays only itself.
"""

import fcntl
import threading
import time
from collections.abc import Callable
from typing import Any

from .blobs import BlobStore
from .hosts import Host, TransportError, Worker, WorkerError
from .paths import state_dir
from .queue import Queue

UNREACHABLE_S = 180
# States in which the queue expects nothing more from an attempt.
FINISHED = ("recorded", "failed")
# A run does not wait longer than this for a host that other work keeps busy.
BUSY_S = 60


class Busy(RuntimeError):
    """Another controller is running."""


class Controller:
    def __init__(self, hosts: dict[str, Host], queue: Queue, blobs: BlobStore, log=print):
        self.hosts, self.queue, self.blobs, self.log = hosts, queue, blobs, log
        self.stop = threading.Event()
        self.facts: dict[str, dict[str, Any]] = {}
        self.lock_file = open(state_dir() / "controller.lock", "w")  # noqa: SIM115

    def run(self, run_id: str, on_progress: Callable[[dict[str, int]], None] | None = None):
        """Run every job of `run_id`. Return when no host can do more work."""
        try:
            fcntl.flock(self.lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Busy("another badstate controller is running on this machine")
        idle: dict[str, bool] = {}
        threads = [
            threading.Thread(target=self._host_loop, args=(run_id, host, idle), daemon=True)
            for host in self.hosts.values()
        ]
        try:
            for thread in threads:
                thread.start()
            while any(thread.is_alive() for thread in threads):
                counts = self.queue.progress(run_id)
                if on_progress:
                    on_progress(counts)
                # A job can stay open if no second host can confirm it.
                stuck = len(idle) == len(threads) and all(idle.values()) and not counts["active"]
                if counts["open"] == 0 or stuck:
                    self.stop.set()
                time.sleep(0.5)
        except KeyboardInterrupt:
            self.stop.set()
            raise
        finally:
            self.stop.set()
            for thread in threads:
                thread.join(timeout=30)
            fcntl.flock(self.lock_file, fcntl.LOCK_UN)
        return self.queue.progress(run_id)

    def _slots(self, host: Host, facts: dict[str, Any], running_cpus: int) -> int:
        """CPUs that this host can give now. Load from other people's work comes first."""
        others = max(0.0, facts["load1"] - running_cpus)
        free = int(facts["cpus"] * host.max_load - others)
        return max(host.min_slots, min(host.max_slots, free)) - running_cpus

    def _host_loop(self, run_id: str, host: Host, idle: dict[str, bool]) -> None:
        worker = Worker(host, self.blobs)
        unreachable_since: float | None = None
        sampled, pause, busy_since, errors = 0.0, 0.2, 0.0, 0
        active: dict[str, int] = {}
        while not self.stop.is_set():
            try:
                if not worker.facts:
                    worker.bootstrap()
                    self.facts[host.alias] = worker.facts
                    self._reconcile(worker, active)
                    sampled = time.time()
                elif time.time() - sampled > 10:
                    self.facts[host.alias] = worker.hello()
                    sampled = time.time()
                if not self.stop.is_set():
                    slots = self._slots(host, worker.facts, sum(active.values()))
                    if slots <= 0 and not active and not busy_since:
                        load = f"load {worker.facts['load1']:.0f} on {worker.facts['cpus']} CPUs"
                        self.log(f"{host.alias}: busy ({load}), waiting")
                        busy_since = time.time()
                    leases = []
                    if slots > 0:
                        busy_since = 0.0
                        leases = self._lease(run_id, worker, slots, idle)
                    if leases:
                        idle[host.alias] = False
                        self._submit(worker, leases, active)
                        pause = 0.1
                    # Idle means that this host asked for work and received none.
                    waited = busy_since and time.time() - busy_since > BUSY_S
                    idle[host.alias] = not active and (slots > 0 or bool(waited))
                finished = self._collect(worker, active)
                unreachable_since, errors = None, 0
                pause = 0.1 if finished else min(pause * 1.5, 2.0)
            except TransportError as error:
                unreachable_since = unreachable_since or time.time()
                self.log(str(error))
                errors += 1
                idle[host.alias] = errors >= 3
                pause = min(pause * 2, 15)
                # Ask the worker again what it has: a deletion can be incomplete.
                worker.facts = {}
                if time.time() - unreachable_since > UNREACHABLE_S:
                    for attempt_id in list(active):
                        self.queue.lose(attempt_id, "host is unreachable")
                        active.pop(attempt_id)
            except WorkerError as error:
                # A running attempt can still finish, and a submit can have started some attempts.
                # Give up only those that the queue does not know as running. A late result counts.
                self.log(str(error))
                errors += 1
                for attempt_id in list(active):
                    if self.queue.state(attempt_id) == "leased":
                        self.queue.lose(attempt_id, str(error))
                        active.pop(attempt_id)
                idle[host.alias] = errors >= 3 and not active
                pause = min(pause * 2, 15)
                worker.facts = {}
            self.stop.wait(pause)

    def _reconcile(self, worker: Worker, active: dict[str, int]) -> None:
        """Adopt attempts that an earlier controller left on this host.

        Recorded attempts count too: a controller can stop after the record and before the worker
        deletes the files. Claim BP-002 found that the first version forgot them.
        """
        saved = []
        for row in self.queue.unacked(worker.host.alias):
            attempt_id, state = row["attempt_id"], row["state"]
            remote = worker.facts["attempts"].get(attempt_id, {"state": "absent"})["state"]
            if state in FINISHED:
                saved.append(attempt_id)
            elif remote in ("running", "done"):
                active[attempt_id] = 1
            elif remote in ("lost", "failed"):
                # The runner ended without a result while no controller watched it.
                self.queue.fail(attempt_id, f"the worker reports {remote}")
                saved.append(attempt_id)
            elif state != "lost":
                self.queue.lose(attempt_id, f"the worker reports {remote}")
        for attempt_id in set(saved) - set(self._delete(worker, saved)):
            active[attempt_id] = 0

    def _delete(self, worker: Worker, ids: list[str]) -> list[str]:
        """Let a worker delete attempts that the queue has finished with. Return those that are gone."""
        if not ids:
            return []
        gone = worker.call("ack", ids=ids)["acked"]
        for attempt_id in gone:
            self.queue.ack(attempt_id)
        return gone

    def _lease(self, run_id: str, worker: Worker, slots: int, idle: dict[str, bool]) -> list:
        """Lease only jobs whose tools are ready. A slow download then holds no job back."""
        wanted: set[str] = set()

        def accepts(spec) -> bool:
            if not worker.supports(spec):
                return False
            missing = worker.missing_tools(spec.tools)
            wanted.update(missing)
            return not missing

        leases = self.queue.lease(run_id, worker.host.alias, slots, accepts)
        if wanted and not leases:
            idle[worker.host.alias] = False
            worker.install_tools(sorted(wanted)[:1])
            leases = self.queue.lease(run_id, worker.host.alias, slots, accepts)
        return leases

    def _submit(self, worker: Worker, leases: list, active: dict[str, int]) -> None:
        for attempt_id, spec in leases:
            active[attempt_id] = spec.limits.cpus
        worker.push_blobs(sorted({sha for _, spec in leases for sha in spec.blobs()}))
        items = [
            {
                "attempt_id": attempt_id,
                "job": spec.wire(),
                "tools": worker.tools_for(spec.tools),
            }
            for attempt_id, spec in leases
        ]
        worker.call("submit", attempts=items)
        for attempt_id, _ in leases:
            self.queue.started(attempt_id)

    def _collect(self, worker: Worker, active: dict[str, int]) -> int:
        """Record finished attempts, and only then let the worker delete them."""
        if not active:
            return 0
        states = worker.call("status", ids=list(active))["attempts"]
        done = [attempt_id for attempt_id, state in states.items() if state["state"] == "done"]
        ended = []
        if done:
            for attempt_id, result in worker.fetch(done).items():
                self.queue.record(attempt_id, result)
                if self.queue.state(attempt_id) == "recorded":
                    ended.append(attempt_id)
        for attempt_id, state in states.items():
            if state["state"] in ("failed", "lost"):
                self.queue.fail(attempt_id, state.get("error", f"the runner is {state['state']}"))
                ended.append(attempt_id)
            elif state["state"] == "unknown" and self.queue.state(attempt_id) in FINISHED:
                ended.append(attempt_id)
            elif state["state"] == "unknown":
                self.queue.lose(attempt_id, "the worker does not know this attempt")
                active.pop(attempt_id, None)
        # An attempt that is not gone stays active, so the next round tries again.
        for attempt_id in self._delete(worker, ended):
            active.pop(attempt_id, None)
        return len(done)
