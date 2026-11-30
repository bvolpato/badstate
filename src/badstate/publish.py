"""Copy approved wins into another ledger, which is the public results repository.

The results repository is a ledger too, so anyone can run `badstate status` and `badstate check` in
it. The publisher copies only files that an approved claim names. It never copies a directory, so a
private file cannot come along. It adds results one by one, and changes no file of another result.
"""

import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from . import __version__, rerun
from .canon import sha256
from .ledger import Ledger, SystemDir
from .privacy import scan
from .public import public_attempts
from .public import slug as title_slug
from .published import FORMAT, SHARED, Published, month_of
from .status import ClaimStatus
from .wins import Win, WinStatus, ordered

LOGO = """<p>
  <picture>
    <source srcset="brand/logo-dark.svg" media="(prefers-color-scheme: dark)" />
    <img src="brand/logo.svg" alt="badstate" height="72" />
  </picture>
</p>"""
WEBSITE = "https://bvolpato.github.io/badstate/"
PROGRAM = "https://github.com/bvolpato/badstate"
LATEST = 20


class Refused(RuntimeError):
    """The publisher will not write these files."""


def closure(
    statuses: list[WinStatus], found: dict[str, dict[str, ClaimStatus]]
) -> dict[str, set[str]]:
    """The claims to copy: those of the wins, and those that they rest on."""
    wanted: dict[str, set[str]] = {}
    todo = [reference for item in statuses for reference in item.win.claims]
    while todo:
        slug, _, claim_id = todo.pop().partition("/")
        if claim_id in wanted.setdefault(slug, set()):
            continue
        wanted[slug].add(claim_id)
        claim = found[slug][claim_id].claim
        todo += [f"{slug}/{other}" for other in claim.depends_on]
        todo += [
            f"{slug}/{check.validated_by.partition('/')[0]}"
            for check in claim.checks
            if check.validated_by
        ]
        todo += explained_claims(found[slug][claim_id])
    return wanted


def explained_claims(status: ClaimStatus) -> list[str]:
    """Claims that an explanation names must exist next to it."""
    explanation = status.system.explanations.get(status.claim.id)
    names = []
    for sentence in (
        [*explanation.sentences, *explanation.next, *explanation.limits] if explanation else []
    ):
        for reference in sentence.refs:
            kind, _, rest = reference.partition(":")
            if kind == "claim":
                names.append(rest if "/" in rest else f"{status.system.slug}/{rest}")
    return names


def claim_files(system: SystemDir, status: ClaimStatus) -> list[str]:
    """The formal files that the checks of a claim use."""
    names: list[str] = []
    for check in status.checks:
        names += system.covered_files(check.check)
        names += [item["file"] for item in check.check.config.get("obligations", [])]
        if check.check.config.get("tools") and system.file("tools.toml").exists():
            names.append("tools.toml")
    return sorted(set(names))


def copy(source: Path, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    return target


def write(target: Path, text: str) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    return target


def as_json(data: Any, sort: bool = False) -> str:
    return json.dumps(data, indent=1, sort_keys=sort, ensure_ascii=False) + "\n"


def copy_atlas(system: SystemDir, wanted: set[str], base: Path) -> None:
    """The atlas of a system. It grows with the claims that are published."""
    record = yaml.safe_load((system.path / "system.yaml").read_text())
    known = wanted | {path.stem for path in (base / "claims").glob("*.yaml")}
    # A lab needs each of its claims. A part of a lab would show wrong counts.
    record["labs"] = [
        lab
        for lab in record.get("labs", [])
        if all(ref.partition("/")[0] in known for ref in lab["checks"])
    ]
    # The order belongs to the private ledger.
    record.pop("order", None)
    text = yaml.safe_dump(record, sort_keys=False, allow_unicode=True, width=100)
    write(base / "system.yaml", text)


def copy_claim(status: ClaimStatus, base: Path) -> list[Path]:
    """One claim with the files that its checks name."""
    system, claim_id, paths = status.system, status.claim.id, []
    for name in claim_files(system, status):
        paths.append(copy(system.file(name), base / name))
    named = [(system.path / "claims", f"{claim_id}.yaml")]
    named += [(system.path / "explain", f"{claim_id}.yaml")]
    named += [(system.path / "reviews", f"{claim_id}-*.yaml")]
    for folder, pattern in named:
        for path in sorted(folder.glob(pattern)):
            paths.append(copy(path, base / folder.name / path.name))
    return paths


def copy_attempts(claims: list[ClaimStatus], win: Win, target: Path) -> list[Path]:
    """The runs that count. A run that another result published stays as it is."""
    records, places = [], []
    for status in claims:
        for check in status.checks:
            for cell in check.cells:
                for attempt in cell.conclusive:
                    records.append(
                        attempt.model_dump(mode="json", exclude_none=True, by_alias=True)
                    )
                    places.append(target / "systems" / status.system.slug / "attempts")
    day = datetime(win.date.year, win.date.month, win.date.day, tzinfo=UTC).timestamp()
    public = public_attempts(records, slug_of(win), day)
    paths = []
    for data, place in zip(public, places, strict=True):
        path = place / data["claim"] / f"{data['attempt_id']}.json"
        paths.append(path if path.exists() else write(path, as_json(data, sort=True)))
    return paths


def slug_of(win: Win) -> str:
    """A readable name. The numbers belong to the private ledger."""
    return title_slug(win.title)


def story(item: WinStatus) -> str:
    """One page per win, for a reader who never saw badstate."""
    win = item.win
    lines = [f"# {win.title}", "", win.headline, "", "## What it means", "", win.impact, ""]
    lines += ["## What we learned", "", win.lesson, "", "## Evidence", ""]
    lines += [
        "| Claim | Verdict | Check | Strength | About | Hosts |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for reference, status in item.claims.items():
        for check in status.checks:
            lines.append(
                f"| {reference} | {check.verdict} | {check.check.title} | {check.strength} "
                f"| {check.subject} | {check.confirmations} |"
            )
    for reference, status in item.claims.items():
        lines += ["", f"### {status.claim.title}", "", f"> {status.claim.statement}", ""]
        false = " This sentence is false." if status.verdict == "refuted" else ""
        lines += [f"Verdict: **{status.verdict}**.{false}", ""]
        explanation = status.system.explanations.get(status.claim.id)
        for sentence in explanation.summary if explanation else []:
            lines.append(f"- {sentence.text}")
        for check in status.checks:
            lines += ["", f"**{check.check.title}** ({check.check.engine}).", ""]
            if check.check.bounds:
                lines.append(f"- Bounds: {check.check.bounds}")
            lines += [f"- Assumes: {text}" for text in check.check.assumptions]
            lines += trace_lines(check)
        lines += [
            "",
            f"Files: [systems/{reference.partition('/')[0]}](../../../systems/{reference.partition('/')[0]})",
        ]
    lines += ["", "## Limits", "", win.limits, "", "## Earlier work", ""]
    lines.append(f"{win.novelty.status.capitalize()}. {win.novelty.note}".strip())
    lines += [f"- {source}" for source in win.novelty.sources]
    lines += ["", "## Check it yourself", ""]
    lines.append(
        "Each script has the exact inputs and commands of one recorded run. It needs only the tools "
        "in [TOOLS.md](../../../rerun/TOOLS.md)."
    )
    lines.append("")
    for reference, status in item.claims.items():
        slug = reference.partition("/")[0]
        for check in status.checks:
            place = f"rerun/{slug}/{status.claim.id}-{check.check.id}"
            lines.append(f"- [{status.claim.id}, {check.check.title}](../../../{place})")
    lines += ["", f"Evidence digest: `{item.digest}`", ""]
    return "\n".join(lines)


def trace_lines(check) -> list[str]:
    for cell in check.cells:
        trace = cell.best.outcome.trace if cell.best else None
        if cell.cell.role == "main" and trace:
            rows = [
                f"{step.index}. {step.text or ('The start.' if step.index == 1 else step.action)}"
                for step in trace.steps
            ]
            return ["", "The run that breaks it:", "", *rows]
        example = cell.best.outcome.counterexample if cell.best else None
        if cell.cell.role == "main" and example and cell.verdict == "refuted":
            return ["", "```json", json.dumps(example, indent=1, ensure_ascii=False), "```"]
    return []


def table(rows: list[dict[str, Any]], prefix: str) -> list[str]:
    lines = ["| Result | Kind | What it says |", "| --- | --- | --- |"]
    for row in rows:
        link = f"[{row['title']}]({prefix}{row['id']}/README.md)"
        lines.append(f"| {link} | {row['kind']} | {row['headline']} |")
    return lines


def front_page(published: Published, preview: bool) -> str:
    rows = list(published.results.values())
    months = sorted({month_of(row) for row in rows}, reverse=True)
    lines = ["# badstate results", "", LOGO, ""]
    if preview:
        lines += ["**This is a preview. Nothing here is approved for publication.**", ""]
    lines += [
        f"What [badstate]({PROGRAM}) found: proofs, exact results, and counterexamples in algorithms, "
        f"concurrent code, and distributed systems. The [website]({WEBSITE}results/) shows each claim with "
        "its traces and proofs.",
        "",
        f"## Latest of {len(rows)}",
        "",
        "| Date | Result | Kind | What it says |",
        "| --- | --- | --- | --- |",
    ]
    for row in rows[:LATEST]:
        link = f"[{row['title']}](results/{month_of(row)}/{row['id']}/README.md)"
        lines.append(f"| {row['date']} | {link} | {row['kind']} | {row['headline']} |")
    lines += [
        "",
        "By month: " + ", ".join(f"[{month}](results/{month}/README.md)" for month in months),
    ]
    lines += [
        "",
        "## Check them yourself",
        "",
        "`rerun/` has a shell script for each main run, and for one run per check that must fail. A "
        "script holds the exact inputs and commands, and needs only public tools with pinned digests. "
        "Each script names the recorded verdict in its first lines. Its exit code follows the tool: TLC "
        "exits with 11 to 13 for a counterexample, and Z3 exits with 1 after `unsat`.",
        "",
        "```sh",
        "export LEAN=/path/to/lean-4.36.0",
        "rerun/binary-search/BS-001-lean/assembly/run.sh",
        "```",
        "",
        "With badstate, the repository is a ledger:",
        "",
        "```sh",
        "badstate verify .                  # each file, each record, and each verdict",
        "badstate check BS-001 --force      # run it again on your machine",
        "```",
        "",
        "## What is here",
        "",
        "| Path | Holds |",
        "| --- | --- |",
        "| `results/<month>/<name>/` | One result: its story, its limits, its evidence, and the digest of each file that it rests on |",
        "| `systems/<name>/` | The ledger: claims, models, proofs, readings, and one record per run |",
        "| `rerun/<system>/<check>/` | Scripts that run without badstate |",
        "| `index.jsonl` | One line per result, for programs |",
        "",
        "A result is one commit. It is final: it keeps the identity of each job and the digest of each "
        "file. A new result adds files, and changes no file of another result.",
        "",
        "The records are those of the real runs, with other names for runs, attempts, and sandboxes. A "
        "record has the date of its run, and no date after the date of its result. It has no time of day. "
        "Each result has run on at least two machines, has controls with known "
        "answers, and has a reader who did not write its formal statement. The reader was an agent. A "
        "verdict about a model is not a verdict about code.",
        "",
        "The text is under [CC BY 4.0](LICENSE-TEXT.md), and the code is under the [MIT license](LICENSE).",
    ]
    return "\n".join(lines) + "\n"


def write_pages(target: Path, preview: bool) -> None:
    """The pages that list results."""
    published = Published(target)
    write(target / "index.jsonl", published.index_text())
    write(target / "README.md", front_page(published, preview))
    months: dict[str, list[dict[str, Any]]] = {}
    for row in published.results.values():
        months.setdefault(month_of(row), []).append(row)
    for month, rows in months.items():
        text = "\n".join([f"# Results of {month}", "", *table(rows, "")]) + "\n"
        write(target / "results" / month / "README.md", text)


TEXT_LICENSE = """# License of the text

The text of the results, such as explanations, stories, and claims, is under the Creative Commons
Attribution 4.0 International license (CC BY 4.0): https://creativecommons.org/licenses/by/4.0/

The code, models, proofs, and scripts are under the MIT license in [LICENSE](LICENSE).
"""


def write_frame(target: Path) -> None:
    """The licenses and the logo."""
    program = Path(__file__).resolve().parents[2]
    (target / "brand").mkdir(exist_ok=True)
    for name in ("LICENSE", "brand/logo.svg", "brand/logo-dark.svg"):
        copy(program / name, target / name)
    (target / "LICENSE-TEXT.md").write_text(TEXT_LICENSE)


def git(target: Path, *arguments: str) -> str:
    done = subprocess.run(["git", "-C", str(target), *arguments], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def write_result(
    ledger: Ledger,
    item: WinStatus,
    found: dict[str, dict[str, ClaimStatus]],
    target: Path,
) -> None:
    """Write one result, and refuse a change of a file that another result rests on."""
    name = slug_of(item.win)
    before = {
        path: Path(target / path).read_bytes()
        for path, owners in Published(target).owners().items()
        if owners != [name] and (target / path).is_file()
    }
    paths, claims, tools = [], [], set()
    for slug, wanted in closure([item], found).items():
        base = target / "systems" / slug
        for claim_id in sorted(wanted):
            status = found[slug][claim_id]
            claims.append(status)
            paths += copy_claim(status, base)
            paths += rerun.write(ledger.systems[slug], status, target / "rerun" / slug)
            tools |= {
                tool
                for check in status.checks
                for cell in check.cells
                for attempt in cell.conclusive
                for tool in attempt.tools
            }
        copy_atlas(ledger.systems[slug], wanted, base)
    paths += copy_attempts(claims, item.win, target)
    changed = [path for path, data in before.items() if (target / path).read_bytes() != data]
    if changed:
        raise Refused(
            f"{item.win.id} changes {changed[0]}, which another result rests on. Undo it with Git, and "
            "publish a new claim instead."
        )
    known = (
        (target / "rerun" / "TOOLS.md").read_text() if (target / "rerun/TOOLS.md").exists() else ""
    )
    write(target / "rerun" / "TOOLS.md", rerun.tools_page(sorted(tools | rerun.named_tools(known))))
    text = item.win.model_dump(mode="json", exclude={"id", "disclosure"})
    folder = target / "results" / str(item.win.date)[:7] / name
    paths.append(write(folder / "README.md", story(item)))
    checks = [(status, check) for status in claims for check in status.checks]
    where = [f"{status.system.slug}/{status.claim.id}/{check.check.id}" for status, check in checks]
    record = {
        "format": FORMAT,
        "id": name,
        **text,
        "digest": item.digest,
        "engine": __version__,
        "evidence": item.evidence,
        "jobs": {
            place: {cell.cell.variant: cell.job_id for cell in check.cells}
            for place, (_, check) in zip(where, checks, strict=True)
        },
        "statements": {
            place: status.system.statement_digest(status.claim, check.check)
            for place, (status, check) in zip(where, checks, strict=True)
        },
        "files": {
            place: sha256((target / place).read_bytes())
            for place in sorted({path.relative_to(target).as_posix() for path in paths})
            if place not in SHARED
        },
    }
    write(folder / "result.json", as_json(record))


def publish(
    ledger: Ledger,
    statuses: dict[str, WinStatus],
    found: dict[str, dict[str, ClaimStatus]],
    target: Path,
    preview: bool,
    ready: bool = False,
    commit: bool = False,
) -> tuple[list[WinStatus], list[str]]:
    """Add each approved win that the target does not have. Return them, and privacy problems."""
    if preview:
        chosen = ordered(statuses)
        if ready:
            chosen = [item for item in chosen if item.state not in ("held", "open")]
        if target.exists() and git(target, "remote"):
            raise Refused(f"{target} has a Git remote. A preview goes to a plain directory.")
    else:
        chosen = [item for item in ordered(statuses) if item.state in ("approved", "published")]
        if not chosen:
            raise Refused("no win is approved: run `badstate wins`")
        if not (target / ".git").exists():
            raise Refused(f"{target} is not a Git checkout of the results repository")
        if commit and git(target, "status", "--porcelain"):
            raise Refused(f"{target} has changes that are not committed")
    target.mkdir(parents=True, exist_ok=True)
    present = {name: row["digest"] for name, row in Published(target).results.items()}
    chosen = [item for item in chosen if present.get(slug_of(item.win)) != item.digest]
    for item in sorted(chosen, key=lambda item: (item.win.date, item.win.id)):
        write_result(ledger, item, found, target)
        write_frame(target)
        write_pages(target, preview)
        problems = scan(target, listed=False)
        if problems:
            return [item], problems
        if commit:
            git(target, "add", "--all")
            subject = f"Publish: {item.win.title}"
            subprocess.run(
                ["git", "-C", str(target), "commit", "-q", "-S", "-m", subject], check=True
            )
    if not chosen:
        write_frame(target)
        write_pages(target, preview)
    return chosen, scan(target, listed=False)
