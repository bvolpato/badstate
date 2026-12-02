"""Drive a source from nothing to verdicts with a coding agent that runs without a person.

Each step is one call of the agent with one role. The agent reads and writes files. It runs nothing:
badstate runs the checks in the sandbox of the worker. After each call, badstate restores every file
that the step did not allow, so an agent cannot write an attempt, a review, or a pin of a tool.

A call costs money. The person names the agent and the number of calls.
"""

import json
import os
import subprocess
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import get_args

import yaml

from . import assessment, snapshot
from .hosts import Host
from .intake import SOURCES, write_copy
from .ledger import Ledger, LedgerError, SystemDir
from .paths import state_dir
from .records import AssessmentKind, Review
from .runner import run as run_checks
from .steps import Planner, Step, prompt, untold

# The agent reads the ledger and its copy of the source, edits files, and has no shell and no web.
CLAUDE = ["claude", "-p", "--restricted", "--strict-mcp-config", "--no-session-persistence"]
CODEX = ["codex", "exec", "--skip-git-repo-check", "--ignore-user-config", "--ephemeral"]
PRESETS: dict[str, dict[str, list[str]]] = {
    "claude": {
        "write": [
            *CLAUDE,
            "--permission-mode",
            "acceptEdits",
            "--tools",
            "Read,Grep,Glob,Edit,Write",
        ],
        "read": [*CLAUDE, "--permission-mode", "dontAsk", "--tools", "Read,Grep,Glob"],
    },
    "codex": {
        "write": [*CODEX, "-s", "workspace-write"],
        "read": [*CODEX, "-s", "read-only"],
    },
}
TRIES = 3
# Directories that are too large to remember. A change there ends the run.
LARGE = {".git", SOURCES, ".venv", "node_modules"}
# Files of Git that can run commands.
GIT = (".git/config", ".git/hooks", ".git/info")


@dataclass
class Report:
    calls: int = 0
    stopped: str = ""
    # Files that an agent changed and must not change. They are restored.
    violations: list[str] = field(default_factory=list)
    # Changes that a person should look at.
    notes: list[str] = field(default_factory=list)
    logs: Path | None = None


def command(agent: str, mode: str, model: str = "") -> list[str]:
    argv = list(PRESETS[agent][mode])
    if model:
        argv += ["--model", model]
    return [*argv, "-"] if agent == "codex" else argv


def walk(root: Path, large: bool):
    """Files and links with their names. Either the large directories, or everything else."""
    for base, folders, files in os.walk(root):
        parts = Path(base).relative_to(root).parts
        inside = any(part in LARGE for part in parts)
        if not large:
            folders[:] = [item for item in folders if item not in LARGE]
        if parts[:1] == (".git",) or (large and not parts):
            folders[:] = [item for item in folders if item != ".git"]
        for item in files + [item for item in folders if (Path(base) / item).is_symlink()]:
            if inside == large:
                path = Path(base) / item
                yield path.relative_to(root).as_posix(), path


def git_files(root: Path):
    for name in GIT:
        path = root / name
        for item in [path] if path.is_file() else sorted(path.rglob("*")):
            if item.is_file():
                yield item.relative_to(root).as_posix(), item


def files_of(root: Path) -> dict[str, bytes]:
    """The content of each file, and the files of Git that can run commands."""
    found = {}
    for name, path in (*walk(root, large=False), *git_files(root)):
        if path.is_file() and not path.is_symlink():
            found[name] = path.read_bytes()
    return found


def links_of(root: Path) -> set[str]:
    return {name for name, path in walk(root, large=False) if path.is_symlink()}


def stamps_of(root: Path) -> dict[str, tuple[int, int]]:
    """What tells that a file in a large directory changed."""
    found = {}
    for name, path in walk(root, large=True):
        status = path.lstat()
        found[name] = (status.st_mtime_ns, status.st_size)
    return found


def allowed(name: str, writes: list[str]) -> bool:
    return any(name == item or (item.endswith("/") and name.startswith(item)) for item in writes)


class Guard:
    """Remember a ledger before a call, and undo what the step did not allow."""

    def __init__(self, root: Path, step: Step):
        self.root, self.step = root, step
        self.before, self.links = files_of(root), links_of(root)
        self.stamps = stamps_of(root)
        self.source = self.source_of(self.before)

    def source_of(self, files: dict[str, bytes]):
        data = files.get(f"systems/{self.step.slug}/system.yaml", b"")
        try:
            record = yaml.safe_load(data)
            return record["slug"], record["source"]
        except (yaml.YAMLError, KeyError, TypeError):
            return None

    def close(self) -> tuple[list[str], list[str]]:
        """Restore, and return what was restored and which allowed files changed."""
        violations, changed = [], []
        for name in sorted(links_of(self.root) - self.links):
            (self.root / name).unlink()
            violations.append(f"{name} (a link)")
        after = files_of(self.root)
        # A system keeps its source, also if the agent may complete its atlas.
        atlas = f"systems/{self.step.slug}/system.yaml"
        moved = self.source_of(after) not in (None, self.source)
        for name in sorted({*self.before, *after}):
            if self.before.get(name) == after.get(name):
                continue
            if allowed(name, self.step.writes) and not (name == atlas and moved):
                changed.append(name)
                continue
            violations.append(name)
            path = self.root / name
            if name in self.before:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(self.before[name])
            else:
                path.unlink()
        stamps = stamps_of(self.root)
        moved_names = {
            name.split("/")[0]
            for name in {*self.stamps, *stamps}
            if self.stamps.get(name) != stamps.get(name)
        }
        if SOURCES in moved_names:
            # The next reader must see the pinned source.
            write_copy(self.root, SystemDir(self.root / "systems" / self.step.slug))
            violations.append(f"{SOURCES}/")
        if moved_names - {SOURCES}:
            names = ", ".join(sorted(moved_names - {SOURCES}))
            raise RuntimeError(f"files in {names} changed during a call: look at them")
        return violations, changed


def claim_facts(root: Path, slug: str) -> dict[str, tuple[str, set[str], str]]:
    """The sentence, the controls, and the state of each claim."""
    try:
        claims = SystemDir(root / "systems" / slug).claims
    except Exception:
        return {}
    return {
        key: (
            " ".join(claim.statement.split()),
            {f"{check.id}/{control.id}" for check in claim.checks for control in check.controls},
            claim.dead,
        )
        for key, claim in claims.items()
    }


def changes_to_see(before: dict, after: dict) -> list[str]:
    """Changes that can make a result weaker, so a person should see them."""
    rows = []
    for key, (statement, controls, dead) in before.items():
        if key not in after:
            rows.append(f"{key}: the claim was deleted")
            continue
        now = after[key]
        if now[0] != statement:
            rows.append(f"{key}: the sentence changed.\n    before: {statement}\n    now: {now[0]}")
        for control in sorted(controls - now[1]):
            rows.append(f"{key}: the control {control} was removed")
        if now[2] and not dead:
            rows.append(f"{key}: the claim is dead: {now[2]}")
    return rows


def reply_of(text: str) -> dict | None:
    """Read only the final answer. An earlier example is not a review."""
    try:
        data = json.loads(text.strip().rsplit("\n", 1)[-1])
    except ValueError:
        return None
    if (
        not isinstance(data, dict)
        or data.get("verdict") not in ("faithful", "partial", "unfaithful")
        or not isinstance(data.get("notes"), str)
        or not data["notes"].strip()
    ):
        return None
    return data


def ask(argv: list[str], text: str, cwd: Path, log: Path, timeout: int) -> str:
    """Call the agent. Its output goes to a file, so that a person can follow it."""
    log.with_suffix(".prompt.md").write_text(text)
    out, err = log.with_suffix(".out.txt"), log.with_suffix(".err.txt")
    with open(out, "wb") as stdout, open(err, "wb") as stderr:
        try:
            done = subprocess.run(
                argv, input=text.encode(), stdout=stdout, stderr=stderr, cwd=cwd, timeout=timeout
            )
        except FileNotFoundError:
            raise RuntimeError(f"{argv[0]} is not installed")
        except subprocess.TimeoutExpired:
            return ""
    if done.returncode != 0:
        detail = (
            out.read_text(errors="replace")[-400:] + err.read_text(errors="replace")[-400:]
        ).strip()
        raise RuntimeError(f"{argv[0]} failed with exit {done.returncode}: {detail}")
    return out.read_text(errors="replace")


def record_review(ledger: Ledger, step: Step, reply: str, agent: str) -> str:
    """Write the reading of a separate call. Return its verdict, or nothing."""
    data = reply_of(reply)
    if data is None:
        return ""
    system, claim = ledger.find(step.ref)
    check = next(item for item in claim.checks if item.id == step.check)
    record = Review(
        claim=claim.id,
        check=check.id,
        digest=system.statement_digest(claim, check),
        author=f"modeler ({agent})",
        reader=f"reader ({agent}, separate call)",
        verdict=data["verdict"],
        notes=str(data["notes"])[:4000],
    )
    path = system.path / "reviews" / f"{claim.id}-{check.id}.yaml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(yaml.safe_dump(record.model_dump(), sort_keys=False, width=100))
    return record.verdict


def record_assessment(ledger: Ledger, step: Step, reply: str) -> str:
    """Accept an optional private judgment only after the explanation is complete."""
    if ledger.published or not reply.strip():
        return ""
    try:
        data = json.loads(reply.strip().rsplit("\n", 1)[-1])
    except ValueError:
        return ""
    if (
        not isinstance(data, dict)
        or set(data) != {"kind", "reason"}
        or data["kind"] not in get_args(AssessmentKind)
        or not isinstance(data["reason"], str)
    ):
        return "The explainer gave no valid assessment."
    try:
        system, claim = ledger.find(step.ref)
        if claim.id in system.assessments:
            return ""
        found = snapshot.statuses(ledger)
        status = found[step.slug][claim.id]
        told = system.explanations.get(claim.id)
        if not told or untold(told, status) or snapshot.reference_errors(told, status, found):
            return "Complete the explanation before recording an assessment."
        assessment.save(status, data["kind"], data["reason"], replace=False)
    except FileExistsError:
        return ""
    except LedgerError as error:
        return str(error)
    return ""


def drive(
    root: Path,
    slug: str,
    hosts: dict[str, Host],
    agent: str,
    calls: int,
    limit: int | None = None,
    model: str = "",
    timeout: int = 1800,
    say: Callable[[str], None] = print,
    call: Callable[..., str] = ask,
    focus: str = "",
) -> Report:
    """Take steps until nothing is left, a person must decide, or the calls are used."""
    logs = state_dir() / "drive" / time.strftime(f"{slug}-%Y%m%d-%H%M%S")
    logs.mkdir(parents=True, exist_ok=True)
    report, skip, tries = Report(logs=logs), set[str](), Counter[str]()
    while True:
        ledger = Ledger(root)
        step = Planner(ledger, slug, len(hosts), limit, skip).next()
        if step.kind in ("done", "person"):
            report.stopped = step.why + (f" ({step.ref})" if step.claim else "")
            if step.detail:
                report.stopped += f": {step.detail}"
            return report
        if step.kind == "check":
            say(f"check        {step.ref}: {step.why}")
            found = run_checks(
                ledger,
                [ledger.find(step.ref)],
                hosts=hosts,
                confirm=step.confirm,
                log=say,
                on_attempt=lambda system, item: say(
                    f"  {item.outcome.verdict:12} {item.check} {item.variant} on {item.host}: {item.outcome.summary}"
                ),
            )
            # Inconclusive attempts on a second host leave the first result in place.
            # Do not repeat the same unfinished step indefinitely.
            tries[step.key] += 1
            if (not found.written or tries[step.key] >= TRIES) and (
                Planner(Ledger(root), slug, len(hosts), limit, skip).next().key == step.key
            ):
                skip.add(step.key)
                say("  the requested runs are incomplete")
            continue
        if report.calls >= calls:
            report.stopped = (
                f"all {calls} calls are used. Next: {step.role} for {step.ref}, {step.why}"
            )
            return report
        tries[step.key] += 1
        if tries[step.key] > TRIES:
            skip.add(step.key)
            continue
        report.calls += 1
        say(f"[{report.calls}/{calls}] {step.role:12} {step.ref}: {step.why}")
        guard, facts = Guard(root, step), claim_facts(root, slug)
        mode = "write" if step.writes else "read"
        log = logs / f"{report.calls:02}-{step.role}"
        started = time.time()
        reply = ""
        try:
            reply = call(
                command(agent, mode, model), prompt(ledger, step, True, focus), root, log, timeout
            )
        finally:
            violations, changed = guard.close()
            report.violations += violations
            for name in violations:
                say(f"  restored {name}: this step may not change it")
        took = f"{time.time() - started:.0f} s"
        if step.role == "reader" and violations:
            say("  the reader changed files, so its answer was discarded")
        elif step.role == "reader":
            verdict = record_review(Ledger(root), step, reply, agent)
            say(f"  {verdict or 'no verdict in the reply'} ({took})")
        else:
            shown = ", ".join(name.removeprefix(f"systems/{slug}/") for name in changed)
            say(f"  {shown or 'nothing changed'} ({took})")
            notes = changes_to_see(facts, claim_facts(root, slug))
            if (
                step.role == "explainer"
                and changed
                and not violations
                and (issue := record_assessment(Ledger(root), step, reply))
            ):
                notes.append(f"{step.ref}: {issue}")
            report.notes += notes
            for note in notes:
                say(f"  note: {note}")
            if step.role == "miner" and not changed and reply.strip().endswith("NO_MORE_CLAIMS"):
                report.stopped = (
                    "The miner found no further testable promises. Coverage is incomplete."
                )
                return report
