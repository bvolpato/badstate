"""The durable job queue. Each transition is one transaction and one event.

States of an attempt: leased -> running -> recorded, or lost, or failed. A lost attempt can still
become recorded, because its result can arrive late. A failed attempt cannot: the worker reported
that its runner ended without a result. systems/badstate-protocol models these rules.
"""

import json
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .canon import new_id
from .paths import state_dir
from .protocol import JobSpec

MAX_ATTEMPTS = 3
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY, spec TEXT NOT NULL, label TEXT NOT NULL, run_id TEXT NOT NULL,
  confirm INTEGER NOT NULL, created REAL NOT NULL, skip TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS attempts (
  attempt_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, run_id TEXT NOT NULL, host TEXT NOT NULL,
  state TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, result TEXT, error TEXT,
  acked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, run_id TEXT NOT NULL, type TEXT NOT NULL,
  job_id TEXT, attempt_id TEXT, host TEXT
);
CREATE TABLE IF NOT EXISTS run_code (run_id TEXT NOT NULL, code TEXT NOT NULL,
  PRIMARY KEY (run_id, code));
CREATE INDEX IF NOT EXISTS attempts_job ON attempts (job_id, run_id);
"""


class Queue:
    def __init__(self, path: Path | None = None):
        self.path = path or state_dir() / "queue.db"
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(SCHEMA)
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(jobs)")}
        if "skip" not in columns:
            self.db.execute("ALTER TABLE jobs ADD COLUMN skip TEXT NOT NULL DEFAULT '[]'")

    def _transaction(self, work: Callable[[], Any]) -> Any:
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                value = work()
                self.db.execute("COMMIT")
                return value
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    def _event(self, run_id: str, kind: str, job_id="", attempt_id="", host="") -> None:
        self.db.execute(
            "INSERT INTO events (at, run_id, type, job_id, attempt_id, host) VALUES (?,?,?,?,?,?)",
            (time.time(), run_id, kind, job_id, attempt_id, host),
        )

    def enqueue(
        self,
        run_id: str,
        spec: JobSpec,
        label: str,
        confirm: int = 1,
        skip: list[str] | None = None,
    ) -> str:
        """Add a job. `skip` names hosts whose results the ledger already has."""
        job_id = spec.job_id
        row = (job_id, json.dumps(spec.body()), label, run_id, confirm, time.time())

        def work():
            self.db.execute(
                "INSERT INTO jobs VALUES (?,?,?,?,?,?,?) ON CONFLICT(job_id) DO UPDATE SET "
                "run_id = excluded.run_id, label = excluded.label, confirm = excluded.confirm, "
                "created = excluded.created, skip = excluded.skip",
                (*row, json.dumps(sorted(skip or []))),
            )
            self._event(run_id, "Enqueue", job_id)

        self._transaction(work)
        return job_id

    def _counts(self, job_id: str, run_id: str) -> tuple[set[str], set[str], int]:
        """Hosts that recorded a result, hosts with an attempt in flight, and failures."""
        recorded, active, failures = set(), set(), 0
        query = "SELECT host, state FROM attempts WHERE job_id = ? AND run_id = ?"
        for row in self.db.execute(query, (job_id, run_id)):
            if row["state"] == "recorded":
                recorded.add(row["host"])
            elif row["state"] in ("leased", "running"):
                active.add(row["host"])
            else:
                failures += 1
        return recorded, active, failures

    def lease(
        self, run_id: str, host: str, cpus: int, accepts: Callable[[JobSpec], bool]
    ) -> list[tuple[str, JobSpec]]:
        """Give a host jobs that fit. One host receives a job once, so confirmations differ."""

        def work():
            leased, free = [], cpus
            rows = self.db.execute(
                "SELECT job_id, spec, confirm, skip FROM jobs WHERE run_id = ? ORDER BY created",
                (run_id,),
            ).fetchall()
            for row in rows:
                if free <= 0:
                    break
                if host in json.loads(row["skip"]):
                    continue
                spec = JobSpec(**json.loads(row["spec"]))
                if spec.limits.cpus > free or not accepts(spec):
                    continue
                recorded, active, failures = self._counts(row["job_id"], run_id)
                taken = recorded | active
                if host in taken or len(taken) >= row["confirm"] or failures >= MAX_ATTEMPTS:
                    continue
                attempt_id, now = new_id(), time.time()
                self.db.execute(
                    "INSERT INTO attempts (attempt_id, job_id, run_id, host, state, created, "
                    "updated) VALUES (?,?,?,?,?,?,?)",
                    (attempt_id, row["job_id"], run_id, host, "leased", now, now),
                )
                self._event(run_id, "Lease", row["job_id"], attempt_id, host)
                leased.append((attempt_id, spec))
                free -= spec.limits.cpus
            return leased

        return self._transaction(work)

    def _move(self, attempt_id: str, to: str, allowed: tuple[str, ...], event: str, **values: Any):
        def work():
            row = self.db.execute(
                "SELECT * FROM attempts WHERE attempt_id = ?", (attempt_id,)
            ).fetchone()
            if row is None or row["state"] not in allowed:
                return False
            self.db.execute(
                "UPDATE attempts SET state = ?, updated = ?, result = COALESCE(?, result), "
                "error = COALESCE(?, error) WHERE attempt_id = ?",
                (to, time.time(), values.get("result"), values.get("error"), attempt_id),
            )
            self._event(row["run_id"], event, row["job_id"], attempt_id, row["host"])
            return True

        return self._transaction(work)

    def started(self, attempt_id: str) -> bool:
        return self._move(attempt_id, "running", ("leased",), "Start")

    def record(self, attempt_id: str, result: dict[str, Any]) -> bool:
        """Store a result once. A second call for the same attempt changes nothing."""
        job = self.db.execute(
            "SELECT job_id FROM attempts WHERE attempt_id = ?", (attempt_id,)
        ).fetchone()
        if job is None or job["job_id"] != result["job_id"]:
            return False
        allowed = ("leased", "running", "lost")
        payload = json.dumps(result, sort_keys=True)
        return self._move(attempt_id, "recorded", allowed, "Record", result=payload)

    def lose(self, attempt_id: str, error: str) -> bool:
        return self._move(attempt_id, "lost", ("leased", "running"), "Lose", error=error)

    def fail(self, attempt_id: str, error: str) -> bool:
        """The worker reported that no result can come. Only then may its files be deleted."""
        return self._move(attempt_id, "failed", ("leased", "running", "lost"), "Fail", error=error)

    def ack(self, attempt_id: str) -> None:
        def work():
            row = self.db.execute(
                "SELECT * FROM attempts WHERE attempt_id = ?", (attempt_id,)
            ).fetchone()
            if row["state"] not in ("recorded", "failed"):
                raise ValueError(f"attempt {attempt_id} is {row['state']}, and has no record")
            if not row["acked"]:
                self.db.execute("UPDATE attempts SET acked = 1 WHERE attempt_id = ?", (attempt_id,))
                self._event(row["run_id"], "Ack", row["job_id"], attempt_id, row["host"])

        self._transaction(work)

    def state(self, attempt_id: str) -> str | None:
        with self.lock:
            row = self.db.execute(
                "SELECT state FROM attempts WHERE attempt_id = ?", (attempt_id,)
            ).fetchone()
        return row["state"] if row else None

    def unacked(self, host: str) -> list[sqlite3.Row]:
        """Attempts whose files can still be on a host."""
        with self.lock:
            return self.db.execute(
                "SELECT * FROM attempts WHERE host = ? AND acked = 0", (host,)
            ).fetchall()

    def recorded_for(self, job_id: str) -> list[sqlite3.Row]:
        """Results of a job from any run. A run that stopped early can leave some."""
        with self.lock:
            return self.db.execute(
                "SELECT * FROM attempts WHERE job_id = ? AND state = 'recorded'", (job_id,)
            ).fetchall()

    def progress(self, run_id: str) -> dict[str, int]:
        """Count jobs of a run: `open` jobs can still gain results."""
        counts = {"jobs": 0, "done": 0, "active": 0, "open": 0, "exhausted": 0}
        with self.lock:
            rows = self.db.execute(
                "SELECT job_id, confirm FROM jobs WHERE run_id = ?", (run_id,)
            ).fetchall()
            for row in rows:
                recorded, active, failures = self._counts(row["job_id"], run_id)
                counts["jobs"] += 1
                counts["active"] += len(active)
                if len(recorded) >= row["confirm"]:
                    counts["done"] += 1
                elif failures >= MAX_ATTEMPTS and not active:
                    counts["exhausted"] += 1
                else:
                    counts["open"] += 1
        return counts

    def note_code(self, run_id: str, code: dict[str, str]) -> None:
        """Remember which code ran. A resumed run can have more than one version."""
        self.db.execute(
            "INSERT OR IGNORE INTO run_code VALUES (?, ?)",
            (run_id, json.dumps(code, sort_keys=True)),
        )

    def code(self, run_id: str) -> list[dict[str, str]]:
        rows = self.db.execute("SELECT code FROM run_code WHERE run_id = ?", (run_id,))
        return [json.loads(row["code"]) for row in rows]

    def unfinished(self, run_id: str) -> bool:
        """A controller stopped in this run: an attempt is open, or its files are not deleted."""
        with self.lock:
            row = self.db.execute(
                "SELECT COUNT(*) AS n FROM attempts WHERE run_id = ? AND acked = 0 AND state != 'lost'",
                (run_id,),
            ).fetchone()
        return row["n"] > 0

    def results(self, run_id: str) -> list[dict[str, Any]]:
        with self.lock:
            return [
                dict(row)
                for row in self.db.execute(
                    "SELECT * FROM attempts WHERE run_id = ? ORDER BY created", (run_id,)
                )
            ]

    def events(self, run_id: str) -> list[dict[str, Any]]:
        with self.lock:
            query = "SELECT * FROM events WHERE run_id = ? ORDER BY seq"
            return [dict(row) for row in self.db.execute(query, (run_id,))]

    def runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.lock:
            query = (
                "SELECT run_id, MIN(at) AS started, MAX(at) AS ended, COUNT(*) AS events "
                "FROM events GROUP BY run_id ORDER BY started DESC LIMIT ?"
            )
            return [dict(row) for row in self.db.execute(query, (limit,))]
