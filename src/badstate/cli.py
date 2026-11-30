"""The command line. Run `badstate --help`."""

import json
import sys
from pathlib import Path
from typing import Annotated

import typer
import yaml
from rich.console import Console
from rich.table import Table

from . import agents, server, snapshot
from . import compare as comparison
from . import fixes as fix_ledger
from . import prove as prover
from . import publish as publisher
from . import site as website
from . import wins as win_ledger
from .blobs import BlobStore
from .engines import Context
from .engines.trace import read_log
from .hosts import Worker, load_hosts
from .ledger import Ledger, LedgerError
from .paths import checkout, repo_root
from .privacy import audit, scan
from .published import verdict_problems
from .queue import Queue
from .records import Review
from .runner import ALL, MAIN, code_digests
from .runner import resume as resume_work
from .runner import run as run_work
from .status import next_actions, system_status
from .steering import add_note, read_notes, standing

# Checkers that can contradict a verdict. See `Engine.others`.
OTHERS = ("everystate",)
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
    """Resolve claim IDs, `slug/claim`, or a system slug. No reference means every claim."""
    if not references:
        references = list(ledger.systems)
    targets = []
    for reference in references:
        if reference in ledger.systems:
            system = ledger.systems[reference]
            targets += [(system, claim) for claim in system.claims.values()]
        else:
            targets.append(ledger.find(reference))
    return [(system, claim) for system, claim in targets if not claim.dead]


@app.command()
def status(references: Annotated[list[str] | None, typer.Argument()] = None):
    """Show claims, verdicts, and the evidence behind them."""
    ledger = open_ledger()
    chosen = {(system.slug, claim.id) for system, claim in select(ledger, references or [])}
    table = Table(box=None, pad_edge=False)
    for column in ("claim", "verdict", "evidence", "hosts", "controls", "title"):
        table.add_column(column)
    blobs = BlobStore()
    for slug, system in ledger.systems.items():
        for claim_id, item in system_status(Context(system, blobs, ledger.published)).items():
            if (slug, claim_id) not in chosen:
                continue
            evidence = ", ".join(
                f"{check.check.id}: {check.strength or check.verdict} ({check.subject})"
                for check in item.checks
            )
            hosts = str(min((check.confirmations for check in item.checks), default=0))
            controls = ", ".join(dict.fromkeys(check.controls for check in item.checks))
            color = COLORS.get(item.verdict, "white")
            flag = " !" if item.surprise else ""
            table.add_row(
                f"{slug}/{claim_id}",
                f"[{color}]{item.verdict}{flag}[/]",
                evidence,
                hosts,
                controls,
                item.claim.title,
            )
    console.print(table)


def show_attempt(system, attempt) -> None:
    color = {"holds": "green", "refuted": "red"}.get(attempt.outcome.verdict, "yellow")
    console.print(
        f"[{color}]{attempt.outcome.verdict:12}[/] {system.slug}/{attempt.claim} "
        f"{attempt.check} {attempt.variant} on {attempt.host} "
        f"in {attempt.wall_ms / 1000:.1f} s: {attempt.outcome.summary}",
        highlight=False,
    )
    if attempt.outcome.verdict == "inconclusive":
        console.print(attempt.outcome.detail[-600:], highlight=False, markup=False)


@app.command()
def check(
    references: Annotated[list[str] | None, typer.Argument()] = None,
    hosts: Annotated[str, typer.Option(help="Host aliases, separated by commas.")] = "",
    confirm: Annotated[int, typer.Option(help="Run each job on this many hosts.")] = 1,
    force: Annotated[bool, typer.Option(help="Run again even if the ledger has a result.")] = False,
    backend: Annotated[
        str, typer.Option(help="main, all, or another checker: everystate (experimental).")
    ] = MAIN,
):
    """Run the checks of claims on all hosts, and record what happened."""
    if backend not in (MAIN, ALL, *OTHERS):
        raise typer.BadParameter(f"no checker has the name {backend!r}")
    ledger = open_ledger()
    chosen = load_hosts()
    if hosts:
        chosen = {alias: chosen[alias] for alias in hosts.split(",")}
    shown = {"text": ""}

    def progress(counts):
        text = f"{counts['done']}/{counts['jobs']} done, {counts['active']} running"
        if text != shown["text"] and console.is_terminal:
            console.print(text, end="\r", highlight=False)
        shown["text"] = text

    report = run_work(
        ledger,
        select(ledger, references or []),
        hosts=chosen,
        confirm=confirm,
        force=force,
        log=lambda line: console.print(f"[dim]{line}[/]", highlight=False),
        on_progress=progress,
        on_attempt=show_attempt,
        backend=backend,
    )
    for line in report.refused:
        console.print(f"[magenta]refused[/] {line}")
    console.print(
        f"{report.run_id}: {len(report.written)} attempts written, {report.reused} reused, "
        f"{report.counts['open'] + report.counts['exhausted']} unfinished"
    )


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


@app.command("resume")
def resume_command(run_id: Annotated[str, typer.Argument()] = "", hosts: str = ""):
    """Finish a run whose controller stopped. Without an argument, the last unfinished run."""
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
    chosen = load_hosts()
    if hosts:
        chosen = {alias: chosen[alias] for alias in hosts.split(",")}
    counts, written = resume_work(open_ledger(), run_id, chosen, log=console.print)
    console.print(f"{run_id}: {counts['done']}/{counts['jobs']} done, {written} attempts written")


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
    for system in ledger.systems.values():
        for status_item in system_status(Context(system, blobs, ledger.published)).values():
            keep = set()
            for check_item in status_item.checks:
                for cell in check_item.cells:
                    for attempts in (cell.attempts, *cell.opinions.values()):
                        good = [item for item in attempts if item.outcome.verdict != "inconclusive"]
                        newest = {item.host: item for item in good or attempts[-1:]}
                        keep |= {item.attempt_id for item in newest.values()}
            folder = system.path / "attempts" / status_item.claim.id
            for path in sorted(folder.glob("*.json")):
                if path.stem not in keep:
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
    if reader == author:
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
                events = check_item.check.config.get("events")
                if events:
                    _, code = read_log(item.system.file(events).read_text())
                    if code != code_digests():
                        console.print(
                            f"[yellow]{where} {check_item.check.id}: the log is from other code[/]"
                        )
                if check_item.verdict == "conflict":
                    errors.append(f"{where} {check_item.check.id}: {check_item.conflict}")
        for claim_id in ledger.systems[slug].explanations:
            if claim_id not in claims:
                errors.append(f"{slug}: explanation of {claim_id}, which does not exist")
    for error in errors:
        console.print(f"[red]{error}[/]", highlight=False)
    console.print(f"{len(errors)} problems")
    raise typer.Exit(1 if errors else 0)


@app.command("serve")
def serve_command(port: int = 8642):
    """Open the pages at http://127.0.0.1:8642. Only this machine can reach them."""
    console.print(f"http://127.0.0.1:{port}")
    server.serve(repo_root(), port)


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
