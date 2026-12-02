"""The command line. Run `badstate --help`."""

import json
import shutil
import sys
from functools import partial
from pathlib import Path
from typing import Annotated

import typer
import yaml
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from . import agents, assessment, charts, intake, server, snapshot, steps
from . import compare as comparison
from . import drive as driver
from . import fixes as fix_ledger
from . import prove as prover
from . import publish as publisher
from . import site as website
from . import wins as win_ledger
from .blobs import BlobStore
from .engines import Context
from .engines.trace import read_log
from .hosts import Host, Worker, down_hosts, load_hosts
from .ledger import Ledger, LedgerError, exclusive_edit
from .paths import bundled_examples, checkout, repo_root, use_ledger
from .privacy import audit, scan
from .published import verdict_problems
from .queue import Queue
from .records import AssessmentKind, Review
from .runner import ALL, MAIN, code_digests
from .runner import resume as resume_work
from .runner import run as run_work
from .shelf import find_roots
from .status import CheckStatus, next_actions, system_status
from .steering import add_note, parked, read_notes, standing

# Checkers that can contradict a verdict. See `Engine.others`.
OTHERS = ("everystate",)
# The page that `drive` leaves in a ledger. Git does not follow it.
REPORT = "report.html"
app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)
console = Console(width=None if sys.stdout.isatty() else 180)
COLORS = {
    "holds": "green",
    "refuted": "red",
    "vacuous": "magenta",
    "conflict": "magenta",
    "partial": "yellow",
    "open": "blue",
    "dead": "dim",
}


def open_ledger() -> Ledger:
    return Ledger(repo_root())


def select(ledger: Ledger, references: list[str]):
    """Bulk selections omit parked claims. An explicit claim ID still selects that claim."""
    omitted = parked(ledger)
    if not references:
        references = list(ledger.systems)
    targets = []
    for reference in references:
        if reference in ledger.systems:
            system = ledger.systems[reference]
            targets += [
                (system, claim)
                for claim in system.claims.values()
                if f"{reference}/{claim.id}" not in omitted
            ]
        else:
            targets.append(ledger.find(reference))
    return [(system, claim) for system, claim in targets if not claim.dead]


@app.command()
def status(
    references: Annotated[list[str] | None, typer.Argument()] = None,
    strict: Annotated[
        bool, typer.Option("--strict", help="Exit 1 for incomplete evidence or a stale assessment.")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print claim summaries as JSON.")] = False,
):
    """Show claims, verdicts, and the evidence behind them."""
    ledger = open_ledger()
    chosen = {(system.slug, claim.id) for system, claim in select(ledger, references or [])}
    table = Table(box=None, pad_edge=False)
    for column in (
        "claim",
        "verdict",
        "evidence",
        "hosts",
        "controls",
        "readers",
        "assessment",
        "title",
    ):
        table.add_column(column)
    rows, problems = [], []
    blobs = BlobStore()
    for slug, system in ledger.systems.items():
        if not any(name == slug for name, _ in chosen):
            continue
        for claim_id, item in system_status(Context(system, blobs, ledger.published)).items():
            if (slug, claim_id) not in chosen:
                continue
            row = snapshot.claim_summary(slug, item)
            rows.append(row)
            opinion = row["assessment"]
            stale = opinion and opinion["stale"]
            problems += [f"{slug}/{claim_id} {gap}" for gap in row["gaps"]]
            if stale:
                problems.append(f"{slug}/{claim_id} assessment is stale.")
            if as_json:
                continue
            evidence = ", ".join(
                f"{check.check.id}: {check.strength or check.verdict} ({check.subject})"
                for check in item.checks
            )
            hosts = str(min((check.confirmations for check in item.checks), default=0))
            controls = ", ".join(dict.fromkeys(check.controls for check in item.checks))
            readers = ", ".join(dict.fromkeys(reading(check) for check in item.checks))
            color = COLORS.get(item.verdict, "white")
            flag = " !" if item.surprise else ""
            table.add_row(
                f"{slug}/{claim_id}",
                f"[{color}]{item.verdict}{flag}[/]",
                evidence,
                hosts,
                controls,
                readers,
                "stale" if stale else (opinion["kind"] if opinion else ""),
                item.claim.title,
            )
    if as_json:
        typer.echo(json.dumps(rows, ensure_ascii=False))
    else:
        console.print(table)
        if not references and (excluded := parked(ledger)):
            console.print(f"Parked claims excluded: {len(excluded)}.")
        if strict:
            for problem in problems or ([] if rows else ["No active claims."]):
                console.print(problem, markup=False)
    if strict and (not rows or problems):
        raise typer.Exit(1)


@app.command()
def assess(
    reference: str,
    kind: Annotated[
        AssessmentKind, typer.Option(help="What does the evidence mean for the contract?")
    ],
    reason: Annotated[str, typer.Option(help="Name the promise, observed behavior and limits.")],
):
    """Record a private judgment. The checker verdict and publication approvals stay unchanged."""
    ledger = open_ledger()
    if ledger.published:
        raise typer.BadParameter("Record assessments in a private ledger.")
    with exclusive_edit(ledger.root):
        system, claim = ledger.find(reference)
        item = system_status(Context(system, BlobStore()))[claim.id]
        assessment.save(item, kind, reason)
    console.print(f"{system.slug}/{claim.id}: {kind}", markup=False)


def pick_hosts(names: str, systems: list) -> dict[str, Host]:
    """The named hosts, or all. A folder of this machine stays on it, unless hosts are named."""
    chosen = load_hosts()
    if names:
        unknown = [alias for alias in names.split(",") if alias not in chosen]
        if unknown:
            raise typer.BadParameter(f"no host has the name {unknown[0]!r}")
        return {alias: chosen[alias] for alias in names.split(",")}
    if any(system.system.source.type == "folder" for system in systems):
        local = {alias: host for alias, host in chosen.items() if host.transport == "local"}
        if len(local) < len(chosen):
            console.print("[dim]A folder is a source, so only this machine runs. See --hosts.[/]")
        return local
    down = [alias for alias in chosen if alias in down_hosts()]
    if down and len(down) < len(chosen):
        console.print(f"[dim]No answer a short time ago, so not used: {', '.join(down)}[/]")
        return {alias: host for alias, host in chosen.items() if alias not in down}
    return chosen


def show_attempt(system, attempt, full: bool = False) -> None:
    color = {"holds": "green", "refuted": "red"}.get(attempt.outcome.verdict, "yellow")
    console.print(
        f"[{color}]{attempt.outcome.verdict:12}[/] {system.slug}/{attempt.claim} "
        f"{attempt.check} {attempt.variant} on {attempt.host} "
        f"in {attempt.wall_ms / 1000:.1f} s: {escape(attempt.outcome.summary)}",
        highlight=False,
    )
    if attempt.outcome.verdict == "inconclusive":
        console.print(attempt.outcome.detail[-600:], highlight=False, markup=False)
    if full:
        shown = attempt.outcome.model_dump(
            mode="json", include={"counterexample", "trace", "exhibits"}, exclude_none=True
        )
        console.print_json(data=shown)


@app.command()
def check(
    references: Annotated[list[str] | None, typer.Argument()] = None,
    hosts: Annotated[str, typer.Option(help="Host aliases, separated by commas.")] = "",
    confirm: Annotated[int, typer.Option(min=1, help="Run each job on this many hosts.")] = 1,
    force: Annotated[bool, typer.Option(help="Run again even if the ledger has a result.")] = False,
    backend: Annotated[
        str, typer.Option(help="main, all, or another checker: everystate (experimental).")
    ] = MAIN,
    only: Annotated[str, typer.Option(help="One check of the claim.")] = "",
    trial: Annotated[
        bool, typer.Option("--try", help="Show the result, and record nothing.")
    ] = False,
    show: Annotated[bool, typer.Option(help="Also print the steps and the exhibits.")] = False,
):
    """Run the checks of claims on all hosts, and record what happened."""
    if backend not in (MAIN, ALL, *OTHERS):
        raise typer.BadParameter(f"no checker has the name {backend!r}")
    ledger = open_ledger()
    if ledger.published and not trial:
        raise typer.BadParameter("Use --try to rerun checks without editing this published ledger.")
    targets = select(ledger, references or [])
    chosen = pick_hosts(hosts, [system for system, _ in targets])
    shown = {"text": ""}

    def progress(counts):
        text = f"{counts['done']}/{counts['jobs']} done, {counts['active']} running"
        if text != shown["text"] and console.is_terminal:
            console.print(text, end="\r", highlight=False)
        shown["text"] = text

    report = run_work(
        ledger,
        targets,
        hosts=chosen,
        confirm=confirm,
        force=force or trial,
        log=lambda line: console.print(f"[dim]{line}[/]", highlight=False),
        on_progress=progress,
        on_attempt=partial(show_attempt, full=show),
        backend=backend,
        only=lambda cell: only in ("", cell.check.id),
        record=not trial,
    )
    for line in report.refused:
        console.print(f"[magenta]refused[/] {line}")
    console.print(
        f"{report.run_id}: {len(report.written)} attempts {'tried' if trial else 'written'}, {report.reused} reused, "
        f"{report.counts['open'] + report.counts['exhausted']} unfinished"
    )
    if not report.written and not report.reused and not report.refused:
        console.print("No matching jobs.")
        raise typer.Exit(1)
    if (
        report.refused
        or report.counts["open"]
        or report.counts["exhausted"]
        or any(item.outcome.verdict == "inconclusive" for _, item in report.written)
    ):
        raise typer.Exit(1)


@app.command()
def recheck(references: Annotated[list[str] | None, typer.Argument()] = None):
    """Compare ledger records with saved local worker output. This starts no jobs."""
    from .recheck import verify

    ledger = open_ledger()
    if ledger.published:
        raise typer.BadParameter("Published results omit worker identities. Use badstate verify .")
    count, problems = verify(ledger, select(ledger, references or []))
    for problem in problems:
        console.print(problem, markup=False)
    console.print(f"{count} records examined, {len(problems)} problems.")
    if not count or problems:
        raise typer.Exit(1)


@app.command()
def compare(
    references: Annotated[list[str] | None, typer.Argument()] = None,
    binary: Annotated[
        Path | None, typer.Option(help="A local build to run. Its results are not recorded.")
    ] = None,
    backend: Annotated[str, typer.Option(help="The other checker.")] = OTHERS[0],
):
    """Show where another checker disagrees with the recorded verdicts."""
    if backend not in OTHERS:
        raise typer.BadParameter(f"no checker has the name {backend!r}")
    ledger = open_ledger()
    targets = select(ledger, references or [])
    if binary:
        found = comparison.with_build(
            ledger, targets, backend, binary.expanduser(), log=console.print
        )
    else:
        found = comparison.recorded(ledger, targets, backend)
    for color, word, lines in (
        ("red", "disagree", found.disputes),
        ("yellow", "note", found.notes),
        ("dim", "open", found.open),
    ):
        for line in lines:
            console.print(f"[{color}]{word:8}[/] {line}", highlight=False)
    console.print(
        f"{found.agree} agree, {len(found.disputes)} disagree, {len(found.open)} without an answer"
    )
    raise typer.Exit(1 if found.disputes else 0)


@app.command()
def chart(
    references: Annotated[list[str] | None, typer.Argument()] = None,
    hosts: Annotated[str, typer.Option(help="Host aliases, separated by commas.")] = "",
    force: Annotated[bool, typer.Option(help="Draw again even if a chart is fresh.")] = False,
):
    """Draw the states of each TLA+ model that has `chart`. A chart is a picture, not evidence."""
    ledger = open_ledger()
    targets = select(ledger, references or [])
    chosen = pick_hosts(hosts, [system for system, _ in targets])
    written = charts.build(
        ledger, targets, chosen, force, lambda line: console.print(f"[dim]{line}[/]")
    )
    for path in written:
        console.print(path.relative_to(ledger.root).as_posix(), highlight=False)
    console.print(f"{len(written)} charts")


@app.command("resume")
def resume_command(run_id: Annotated[str, typer.Argument()] = "", hosts: str = ""):
    """Resume the last unfinished run or a named run. Use --hosts to allow remote workers."""
    queue = Queue()
    if not run_id:
        unfinished = [
            row["run_id"]
            for row in queue.runs(50)
            if row["run_id"].startswith("run-") and queue.unfinished(row["run_id"])
        ]
        if not unfinished:
            console.print("no unfinished run")
            return
        run_id = unfinished[0]
    chosen = pick_hosts(hosts, []) if hosts else None
    counts, written = resume_work(open_ledger(), run_id, chosen, log=console.print)
    console.print(f"{run_id}: {counts['done']}/{counts['jobs']} done, {written} attempts written")
    if not counts["jobs"] or counts["open"] or counts["exhausted"]:
        raise typer.Exit(1)


@app.command()
def hosts():
    """Show each host, its load, and what it can run."""
    table = Table(box=None, pad_edge=False)
    for column in ("host", "platform", "cpus", "load", "sandbox", "tools"):
        table.add_column(column)
    for alias, host in load_hosts().items():
        worker = Worker(host, BlobStore())
        try:
            facts = worker.bootstrap()
        except Exception as error:
            table.add_row(alias, f"[red]{type(error).__name__}[/]", "", "", "", "")
            continue
        tools = ", ".join(sorted({item.split("@")[0] for item in facts["tools"]}))
        table.add_row(
            alias,
            f"{facts['os']}-{facts['arch']}",
            str(facts["cpus"]),
            f"{facts['load1']:.1f}",
            facts["sandboxes"][0],
            tools,
        )
    console.print(table)


@app.command()
def prune(apply: Annotated[bool, typer.Option(help="Delete. Without it, only list.")] = False):
    """Delete attempts that no longer match the current files, and repeated failures."""
    ledger, blobs, count = open_ledger(), BlobStore(), 0
    if ledger.published and apply:
        raise typer.BadParameter("Published records are immutable.")
    omitted = parked(ledger)
    for system in ledger.systems.values():
        for status_item in system_status(Context(system, blobs, ledger.published)).values():
            if f"{system.slug}/{status_item.claim.id}" in omitted:
                continue
            keep = set()
            for check_item in status_item.checks:
                for cell in check_item.cells:
                    for attempts in (cell.attempts, *cell.opinions.values()):
                        if cell.verdict == "conflict" or (
                            cell.cell.role == "control" and cell.control_error
                        ):
                            keep.update(item.attempt_id for item in attempts)
                            continue
                        good = [item for item in attempts if item.outcome.verdict != "inconclusive"]
                        newest = {item.host: item for item in good or attempts[-1:]}
                        keep |= {item.attempt_id for item in newest.values()}
            folder = system.path / "attempts" / status_item.claim.id
            for path in sorted(folder.glob("*.json")):
                if path.stem not in keep:
                    count += 1
                    if apply:
                        path.unlink()
        # A claim that was deleted leaves its attempts behind.
        for folder in sorted((system.path / "attempts").glob("*")):
            if folder.name not in system.claims:
                for path in sorted(folder.glob("*.json")):
                    count += 1
                    if apply:
                        path.unlink()
    console.print(f"{count} attempts {'deleted' if apply else 'can be deleted'}")


@app.command("export-events")
def export_events(run_id: str, target: str):
    """Write the event log of a run for a trace check. Short names replace the digests."""
    queue, names = Queue(), {}

    def short(prefix: str, value: str) -> str:
        return names.setdefault(value, f"{prefix}{len(names) + 1}") if value else ""

    rows = [
        {
            "type": row["type"],
            "job_id": short("j", row["job_id"]),
            "attempt_id": short("a", row["attempt_id"]),
            "host": row["host"],
        }
        for row in queue.events(run_id)
    ]
    versions = queue.code(run_id)
    if len(versions) != 1:
        raise typer.BadParameter(f"the run has {len(versions)} versions of the code")
    log = {"code": versions[0], "events": rows}
    Path(target).write_text(json.dumps(log, indent=0) + "\n")
    console.print(f"{len(rows)} events written to {target}")


@app.command("next")
def next_command(limit: int = 30):
    """Show what needs attention, most urgent first. Questions from the person come first."""
    ledger = open_ledger()
    notes = read_notes(ledger)
    for note in notes:
        if note["action"] in ("question", "note"):
            console.print(
                f"[bold]{note['action']}[/] {note['ref']}: {note['text']}", highlight=False
            )
    order = standing(notes)
    rows = [
        row
        for row in next_actions(ledger, snapshot.statuses(ledger))
        if order.get(row["ref"].split(" ")[0]) != "park"
    ]
    rows.sort(key=lambda row: order.get(row["ref"].split(" ")[0]) != "prioritize")
    for row in rows[:limit]:
        console.print(f"[bold]{row['urgency']}[/] {row['ref']}: {row['text']}", highlight=False)


@app.command()
def steer(reference: str, action: str, text: str = ""):
    """Leave a note for the agents: prioritize, park, question, note, or clear."""
    note = add_note(open_ledger(), reference, action, text)
    console.print(f"{note['action']} {note['ref']}")


def reading(check: CheckStatus) -> str:
    if check.review is None:
        return "none"
    return "stale" if check.review_stale else check.review.verdict


def own_command() -> str:
    """How to call this program from another directory."""
    found = shutil.which("badstate")
    # `uv run` adds its own environment to the path, and the shell of the person does not have it.
    if found and not Path(found).is_relative_to(sys.prefix):
        return "badstate"
    return str(Path(sys.prefix) / "bin" / "badstate")


def show_started(found: intake.Started) -> None:
    source, leads = found.system.system.source, found.leads
    console.print(f"[bold]{found.system.slug}[/] in {found.root}", highlight=False)
    where = source.repo if found.target.kind == "git" else "a snapshot of the folder"
    console.print(f"source     {where} at {source.commit[:10]}", highlight=False)
    if found.skipped:
        console.print(
            f"           {found.skipped} files left out: large, or they look like secrets"
        )
    lines = ", ".join(f"{name} {count}" for name, count in list(leads.languages.items())[:5])
    console.print(f"code       {lines or 'none in a known language'}", highlight=False)
    for number, item in enumerate(leads.files[:8]):
        why = ", ".join(f"{kind} {count}" for kind, count in list(item.why.items())[:4])
        console.print(
            f"{'' if number else 'look at':10} {item.score:5} {escape(item.file)}  [dim]{why}[/]"
        )
    for number, row in enumerate(leads.fixes[:4]):
        line = f"{row['date']} {row['subject']}"
        console.print(f"{'' if number else 'old fixes':10} {line}", highlight=False, markup=False)


@app.command()
def start(
    target: Annotated[str, typer.Argument(help="An address, owner/repository, or a folder.")],
    ledger: Annotated[Path | None, typer.Option(help="Where the ledger is, or becomes.")] = None,
    slug: Annotated[str, typer.Option(help="The name of the source in the ledger.")] = "",
    revision: Annotated[str, typer.Option(help="A branch, a tag, or a full commit.")] = "",
    path: Annotated[str, typer.Option(help="Only this part of a repository.")] = "",
    focus: Annotated[str, typer.Option(help="What you want to know, in your words.")] = "",
    update: Annotated[
        bool, typer.Option(help="Pin the version of now. Results get stale.")
    ] = False,
):
    """Point badstate at a repository or a folder: pin it, and show where to look first."""
    found = intake.start(target, ledger, slug, revision, path, focus, update)
    show_started(found)
    name, run = found.system.slug, own_command()
    console.print(f"\n[bold]Next[/], in {found.root}:", highlight=False)
    for line, what in (
        (
            f"{run} drive {name} --agent claude",
            "a headless agent does each step. Each call costs money",
        ),
        (f"{run} step {name}", "or your own agent: print the next step, and do it"),
        (f"{run} serve", "the pages, with each claim and its trace"),
    ):
        console.print(f"  {line}  [dim]# {what}[/]", highlight=False, soft_wrap=True)


def one_system(ledger: Ledger, slug: str) -> str:
    if slug in ledger.systems:
        return slug
    if slug or len(ledger.systems) != 1:
        names = ", ".join(ledger.systems) or "none"
        raise RuntimeError(f"name one system of this ledger: {names}")
    return next(iter(ledger.systems))


def show_summary(root: Path, slug: str) -> None:
    ledger = Ledger(root)
    active = {claim.id for _, claim in select(ledger, [slug])}
    statuses = system_status(Context(ledger.systems[slug], BlobStore(), ledger.published))
    found = {key: item for key, item in statuses.items() if key in active}
    for claim_id, item in found.items():
        color = COLORS.get(item.verdict, "white")
        evidence = ", ".join(
            f"{check.check.id}: {check.strength or check.verdict} ({check.subject})"
            for check in item.checks
        )
        mark = " [red]code counterexample[/]" if item.finding else ""
        if item.gaps:
            mark += " [yellow]draft[/]"
        if opinion := assessment.read(item):
            label = "stale assessment" if opinion["stale"] else opinion["kind"]
            mark += f" ({'likely bug' if label == 'bug' else label})"
        console.print(
            f"[{color}]{item.verdict:9}[/] {claim_id} {escape(item.claim.title)}  [dim]{evidence}[/]{mark}"
        )
    if any(item.finding for item in found.values()):
        console.print("A finding stays in this ledger. Nothing was filed or published.")


@app.command()
def step(
    slug: Annotated[str, typer.Argument(help="A system. Without it, the only one.")] = "",
    claims: Annotated[
        int | None,
        typer.Option(min=1, help="Total claims to aim for. By default, start with up to three."),
    ] = None,
):
    """Print the next step for a source, and everything that an agent needs to do it."""
    ledger = open_ledger()
    slug = one_system(ledger, slug)
    hosts = pick_hosts("", [ledger.systems[slug]])
    found = steps.Planner(ledger, slug, len(hosts), claims, set()).next()
    if found.kind == "done":
        console.print("Nothing is left.")
        show_summary(ledger.root, slug)
    elif found.kind == "person":
        console.print(f"A person must decide: {found.ref}, {found.why}. {found.detail}")
    elif found.kind == "check":
        more = f" --confirm {found.confirm}" if found.confirm > 1 else ""
        print(f"# Next: run the checks of {found.ref}. Reason: {found.why}.\n")
        print(f"Run: {own_command()} check {found.ref}{more}")
    else:
        print(f"# Next: {found.role} for {found.ref}. Reason: {found.why}.\n")
        print(steps.prompt(ledger, found, headless=False))


@app.command()
def drive(
    target: Annotated[
        str, typer.Argument(help="A system of this ledger, an address, or a folder.")
    ],
    question: Annotated[str, typer.Argument(help="What you want to know, in your words.")] = "",
    focus: Annotated[str, typer.Option(help="An alternative to the question argument.")] = "",
    agent: Annotated[
        str, typer.Option(help="claude or codex. Each call costs money, so nothing is the default.")
    ] = "",
    calls: Annotated[
        int, typer.Option(min=0, help="Stop after this many calls of the agent.")
    ] = 20,
    claims: Annotated[
        int | None,
        typer.Option(min=1, help="Total claims to aim for. By default, start with up to three."),
    ] = None,
    model: Annotated[str, typer.Option(help="A model of the agent.")] = "",
    hosts: Annotated[str, typer.Option(help="Host aliases, separated by commas.")] = "",
    ledger: Annotated[Path | None, typer.Option(help="Where the ledger is, or becomes.")] = None,
    show: Annotated[bool, typer.Option(help="Print the next prompt, and call nothing.")] = False,
):
    """Let a coding agent take each step, from an empty atlas to verdicts."""
    if focus and question:
        raise typer.BadParameter("Use either a question or --focus.")
    question = question or focus
    root = ledger.expanduser().resolve() if ledger else repo_root()
    if root != bundled_examples() and (root / "systems" / target / "system.yaml").exists():
        slug = target
    else:
        found = intake.start(target, ledger, focus=question)
        show_started(found)
        root, slug = found.root, found.system.slug
    use_ledger(root)
    chosen = pick_hosts(hosts, [Ledger(root).systems[slug]])
    if show:
        opened = Ledger(root)
        following = steps.Planner(opened, slug, len(chosen), claims, set()).next()
        console.print(f"{following.kind} {following.role} {following.ref}: {following.why}")
        if following.kind == "agent":
            print(steps.prompt(opened, following, headless=True, focus=question))
        return
    if agent not in driver.PRESETS:
        names = ", ".join(driver.PRESETS)
        raise RuntimeError(f"a call costs money, so name the agent with --agent: {names}")
    if not chosen:
        raise RuntimeError(
            "No eligible worker. Enable a local worker or select --hosts explicitly."
        )
    with exclusive_edit(root):
        report = driver.drive(
            root,
            slug,
            chosen,
            agent,
            calls,
            claims,
            model,
            focus=question,
            say=lambda line: console.print(line, highlight=False, markup=False),
        )
    console.print(f"\n{report.calls} calls. {report.stopped}", highlight=False, markup=False)
    draw(Ledger(root), slug, chosen)
    page = root / REPORT
    page.write_text(server.report([root]))
    show_summary(root, slug)
    for line in report.notes:
        console.print(f"[yellow]look at[/] {escape(line)}", highlight=False)
    console.print(f"[dim]Prompts and replies: {report.logs}[/]", highlight=False)
    console.print(f"The page: {page}", highlight=False, soft_wrap=True)
    console.print(
        f"[dim]Or: cd {root} && {own_command()} serve[/]", highlight=False, soft_wrap=True
    )


def draw(ledger: Ledger, slug: str, hosts: dict[str, Host]) -> None:
    """Draw the charts that are missing. A chart that fails changes no result."""
    try:
        targets = select(ledger, [slug])
        charts.build(ledger, targets, hosts, log=lambda line: console.print(f"[dim]{line}[/]"))
    except Exception as error:
        console.print(f"[yellow]no charts:[/] {escape(str(error))}", highlight=False)


@app.command()
def guide(name: Annotated[str, typer.Argument(help="Without it, all.")] = ""):
    """Print the formats of the files, with an example for each engine."""
    if name and name not in steps.guides():
        raise typer.BadParameter(f"no guide has the name {name!r}: {', '.join(steps.guides())}")
    print(steps.guide(*([name] if name else steps.guides())))


@app.command()
def brief(role: str, reference: str):
    """Print the role text and the files that an agent needs."""
    ledger = open_ledger()
    if reference in ledger.systems:
        print(agents.brief(role, ledger.systems[reference], None))
    else:
        system, claim = ledger.find(reference)
        print(agents.brief(role, system, claim))


@app.command()
def prove(
    reference: str,
    obligation: str,
    check_id: Annotated[str, typer.Option("--check")] = "",
    candidate: Annotated[list[Path] | None, typer.Option(help="A proof file to try.")] = None,
    agent: Annotated[int, typer.Option(help="Proofs to ask from the agent in each round.")] = 0,
    rounds: int = 1,
    write: Annotated[bool, typer.Option(help="Save the shortest proof.")] = False,
):
    """Try many proofs of one obligation on all hosts."""
    system, claim = open_ledger().find(reference)
    found = prover.search(
        system, claim, check_id, obligation, candidate or [], agent, rounds, log=console.print
    )
    for item in found.tried:
        good = item in found.proofs
        color = "green" if good else "dim"
        summary = item.outcome.summary if item.outcome else "not run"
        console.print(f"[{color}]{item.name:12}[/] {item.host:6} {summary}", highlight=False)
    if not found.proofs:
        console.print("no proof")
        raise typer.Exit(1)
    best = found.proofs[0]
    console.print(best.text, highlight=False, markup=False)
    if write:
        _, item = prover.find_obligation(claim, check_id, obligation)
        system.file(item["file"]).write_text(best.text)
        console.print(f"written to {item['file']}")


@app.command()
def review(
    reference: str,
    check_id: str,
    reader: Annotated[str, typer.Option(help="Who compared the statement.")],
    verdict: Annotated[str, typer.Option(help="faithful, partial, or unfaithful")],
    notes: Annotated[str, typer.Option()],
    author: Annotated[str, typer.Option(help="Who wrote the statement.")] = "the builder",
):
    """Record that a reader compared a formal statement with its plain sentence."""
    if (
        not reader.strip()
        or not author.strip()
        or reader.strip().casefold() == author.strip().casefold()
    ):
        raise typer.BadParameter("the reader must not be the author")
    system, claim = open_ledger().find(reference)
    check_item = next(item for item in claim.checks if item.id == check_id)
    record = Review(
        claim=claim.id,
        check=check_id,
        digest=system.statement_digest(claim, check_item),
        author=author,
        reader=reader,
        verdict=verdict,
        notes=notes,
    )
    path = system.path / "reviews" / f"{claim.id}-{check_id}.yaml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(yaml.safe_dump(record.model_dump(), sort_keys=False, width=100))
    console.print(f"{reference} {check_id}: {verdict}")


def open_wins():
    ledger = open_ledger()
    found = snapshot.statuses(ledger)
    return ledger, found, win_ledger.all_wins(ledger, found)


@app.command()
def wins():
    """Show the wins, and what each one still needs before it can be published."""
    _, _, statuses = open_wins()
    table = Table(box=None, pad_edge=False)
    for column in ("win", "rank", "state", "missing", "title"):
        table.add_column(column)
    colors = {"ready": "green", "approved": "green", "published": "green", "held": "yellow"}
    for item in win_ledger.ordered(statuses):
        missing = ", ".join(gate.name for gate in item.gates if not gate.passed)
        color = colors.get(item.state, "blue")
        table.add_row(
            item.win.id, item.win.rank, f"[{color}]{item.state}[/]", missing, item.win.title
        )
    console.print(table)


@app.command("pin")
def pin_command(win_id: Annotated[str, typer.Argument()] = ""):
    """Remember the current evidence of one win, or of all wins."""
    ledger, found, statuses = open_wins()
    for item in statuses.values():
        if win_id in ("", item.win.id):
            win_ledger.pin(ledger, item)
            console.print(f"{item.win.id} {item.digest[:12]}")
    win_ledger.write_table(ledger, win_ledger.all_wins(ledger, found))


@app.command()
def approve(win_id: str):
    """Approve a win for publication. Only a person at a terminal can do this."""
    if not sys.stdin.isatty():
        raise RuntimeError("an approval needs a person at a terminal")
    ledger, found, statuses = open_wins()
    item = statuses[win_id]
    console.print(f"[bold]{item.win.title}[/]\n{item.win.headline}\n\nLimits: {item.win.limits}")
    for gate in item.gates:
        console.print(f"{'ok ' if gate.passed else 'no '} {gate.name}: {gate.detail}")
    if typer.prompt(f"Type {win_id} to approve") != win_id:
        raise RuntimeError("not approved")
    win_ledger.approve(ledger, item)
    win_ledger.write_table(ledger, win_ledger.all_wins(ledger, found))
    console.print(f"{win_id} is approved. `badstate publish` writes it.")


@app.command("publish")
def publish_command(
    to: Annotated[Path, typer.Option(help="The results repository, or a directory for a preview.")],
    preview: Annotated[bool, typer.Option(help="Write every win, marked as a preview.")] = False,
    ready: Annotated[
        bool, typer.Option(help="In a preview, leave out wins that are held.")
    ] = False,
    commit: Annotated[bool, typer.Option(help="Make one signed commit per result.")] = False,
):
    """Add approved wins to the results repository. It does not push."""
    ledger, found, statuses = open_wins()
    target = to.expanduser().resolve()
    chosen, problems = publisher.publish(ledger, statuses, found, target, preview, ready, commit)
    for line in problems[:20]:
        console.print(f"[red]{line}[/]", highlight=False)
    if problems:
        raise RuntimeError(f"{len(problems)} private facts in {target}: do not commit")
    for item in chosen:
        console.print(f"{item.win.id} {item.state:9} {item.win.title}", highlight=False)
        if not preview and item.state != "published":
            win_ledger.note_published(ledger, item)
    kind = "preview" if preview else "results"
    console.print(f"{len(chosen)} wins added to the {kind} directory. Nothing is pushed.")


@app.command()
def verify(
    target: Path,
    only: Annotated[str, typer.Option(help="Names of results, with commas between them.")] = "",
):
    """Verify a results repository: each file, each record, and each verdict."""
    ledger = Ledger(target.expanduser().resolve())
    if ledger.published is None:
        raise RuntimeError(f"{target} is not a results repository")
    names = set(filter(None, only.split(","))) or None
    problems = ledger.published.file_problems(names)
    wanted = {
        place.partition("/")[0]
        for name, row in ledger.published.results.items()
        if names is None or name in names
        for place in row["jobs"]
    }
    found = snapshot.statuses(ledger, wanted)
    problems += verdict_problems(ledger.published, found, names)
    problems += audit(ledger.root, []) if names is None else []
    for line in problems[:60]:
        console.print(line, highlight=False)
    count = len(ledger.published.results if names is None else names)
    console.print(f"{count} results, {len(problems)} problems")
    raise typer.Exit(1 if problems else 0)


@app.command()
def fixes():
    """Show fixes of findings, and what each one still needs before its pull request."""
    ledger = open_ledger()
    table = Table(box=None, pad_edge=False)
    for column in ("fix", "state", "missing", "pull request", "title"):
        table.add_column(column)
    for item in fix_ledger.all_fixes(ledger, snapshot.statuses(ledger)).values():
        missing = ", ".join(gate.name for gate in item.gates if not gate.passed)
        table.add_row(item.fix.id, item.state, missing, item.fix.pull_request, item.fix.title)
    console.print(table)


@app.command("pr")
def pr_command(
    fix_id: str,
    draft: Annotated[bool, typer.Option(help="Write the text even if a gate fails.")] = False,
):
    """Print the text of a pull request. It does not open one."""
    ledger = open_ledger()
    item = fix_ledger.all_fixes(ledger, snapshot.statuses(ledger))[fix_id]
    if draft:
        print(fix_ledger.body(item.fix, item.finding, item.verified, item.reasons))
        for gate in item.gates:
            mark = "ok" if gate.passed else "no"
            console.print(f"[dim]{mark} {gate.name}: {gate.detail}[/]", highlight=False)
    else:
        print(fix_ledger.render(item))


@app.command()
def privacy(history: Annotated[bool, typer.Option(help="Also search every commit.")] = False):
    """Look for private facts before they reach a public repository."""
    problems = scan(checkout(), history)
    for line in problems[:50]:
        console.print(line, highlight=False)
    console.print(f"{len(problems)} problems")
    raise typer.Exit(1 if problems else 0)


@app.command()
def lint():
    """Check the files of the ledger: references, statements, and explanations."""
    ledger = open_ledger()
    found = snapshot.statuses(ledger)
    errors = []
    for slug, claims in found.items():
        for claim_id, item in claims.items():
            where = f"{slug}/{claim_id}"
            for other in item.claim.depends_on:
                if other not in claims:
                    errors.append(f"{where}: depends on {other}, which does not exist")
            explanation = item.system.explanations.get(claim_id)
            if explanation:
                errors += [
                    f"{where} explanation: {error}"
                    for error in snapshot.reference_errors(explanation, item, found)
                ]
            for check_item in item.checks:
                if not check_item.of_role("main"):
                    errors.append(f"{where} {check_item.check.id}: no main case")
                if check_item.check.subject == "code" and check_item.subject != "code":
                    errors.append(
                        f"{where} {check_item.check.id}: this checker needs a model subject"
                    )
                events = check_item.check.config.get("events")
                if events:
                    _, code = read_log(item.system.file(events).read_text())
                    if code != code_digests():
                        console.print(
                            f"[yellow]{where} {check_item.check.id}: the log is from other code[/]"
                        )
                if check_item.verdict == "conflict":
                    errors.append(f"{where} {check_item.check.id}: {check_item.conflict}")
                errors += [
                    f"{where} {check_item.check.id} {cell.cell.variant}: {cell.refusal}"
                    for cell in check_item.cells
                    if cell.refusal
                ]
        errors += snapshot.anchor_errors(ledger.systems[slug])
        for claim_id in ledger.systems[slug].explanations:
            if claim_id not in claims:
                errors.append(f"{slug}: explanation of {claim_id}, which does not exist")
        for claim_id in ledger.systems[slug].assessments:
            if claim_id not in claims:
                errors.append(f"{slug}: assessment of {claim_id}, which does not exist")
    for error in errors:
        console.print(f"[red]{error}[/]", highlight=False)
    console.print(f"{len(errors)} problems")
    raise typer.Exit(1 if errors else 0)


@app.command("serve")
def serve_command(
    folders: Annotated[
        list[Path] | None, typer.Argument(help="Ledgers, or a folder that has ledgers.")
    ] = None,
    port: int = 8642,
):
    """Open the pages at http://127.0.0.1:8642. Only this machine can reach them."""
    folders = folders or [repo_root()]
    for root in find_roots(folders):
        console.print(f"[dim]{root}[/]", highlight=False)
    console.print(f"http://127.0.0.1:{port}")
    server.serve(folders, port)


@app.command("report")
def report_command(
    folders: Annotated[
        list[Path] | None, typer.Argument(help="Ledgers, or a folder that has ledgers.")
    ] = None,
    out: Annotated[Path, typer.Option(help="The HTML file to write.")] = Path("badstate.html"),
):
    """Write one HTML file with every problem and every proof. It can hold private findings."""
    roots = find_roots(folders or [])
    out.expanduser().write_text(server.report(roots))
    console.print(f"{out} has {len(roots)} ledgers. It can hold findings that nobody may know yet.")


@app.command("export")
def export_command(target: Path):
    """Write a static copy of the pages."""
    console.print(f"{server.export(repo_root(), target.resolve())} data files written to {target}")


@app.command("audit")
def audit_command(target: Path):
    """Search a directory for anything that must not become public."""
    ledger, held = open_ledger(), {}
    if ledger.published is None:
        held = win_ledger.embargoes(win_ledger.load_wins(ledger), snapshot.statuses(ledger))
    problems = audit(target.expanduser().resolve(), website.secrets(ledger, held))
    for line in problems[:60]:
        console.print(line, highlight=False)
    console.print(
        f"{len(problems)} problems. Systems under an embargo: {', '.join(held) or 'none'}"
    )
    raise typer.Exit(1 if problems else 0)


@app.command("site")
def site_command(
    target: Path,
    public: Annotated[bool, typer.Option(help="Leave out systems under an embargo.")] = False,
):
    """Build the website and its demo into a directory. It does not publish anything."""
    totals = website.build(repo_root(), target.expanduser().resolve(), public)
    kind = "public" if public or open_ledger().published else "private"
    console.print(f"{kind} website: {totals['claims']} claims about {totals['systems']} systems")


def main() -> None:
    try:
        app()
    except (LedgerError, KeyError, RuntimeError) as error:
        sys.exit(f"badstate: {error}")
