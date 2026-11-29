"""Build the website: a landing page, and a static copy of the pages next to it.

Every number, figure, and file on the website comes from a ledger. The public website comes from the
results repository, which has nothing to hide. From a private ledger, `public` leaves out systems under
an embargo.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path
from typing import Any

from . import server, snapshot
from .ledger import Ledger
from .public import public_attempts, public_runs, public_wins
from .status import ClaimStatus
from .wins import embargoes, load_wins

LINKS = {
    "repository": "https://github.com/bvolpato/badstate",
    "results": "https://github.com/bvolpato/badstate-results",
}


# The story of the landing page, the proof, the files, and the code next to the lab.
TRACE = ("badstate-protocol", "BP-004", "tlc", "main")
PROOF = ("spsc-queue", "SQ-003", "lean")
WALK = ("binary-search", "BS-001", "lean")
CODE = ("spsc-queue", "loom/src/queue.rs", "pub fn push", "Some(item)")


def visible(
    ledger: Ledger, found: dict[str, dict[str, ClaimStatus]], public: bool
) -> dict[str, dict[str, ClaimStatus]]:
    if not public:
        return found
    held = embargoes(load_wins(ledger), found)
    return {slug: claims for slug, claims in found.items() if slug not in held}


def find_check(shown: dict[str, dict[str, ClaimStatus]], slug: str, claim_id: str, check_id: str):
    status = shown[slug][claim_id]
    check = next(item for item in status.checks if item.check.id == check_id)
    return status, check


def trace_example(shown: dict[str, dict[str, ClaimStatus]]) -> dict[str, Any]:
    slug, claim_id, check_id, variant = TRACE
    _, check = find_check(shown, slug, claim_id, check_id)
    cell = next(item for item in check.cells if item.cell.variant == variant)
    trace = cell.best.outcome.trace.model_dump(mode="json", exclude_none=True)
    return {"ref": f"{slug}/{claim_id}", "trace": trace}


def lab_code(ledger: Ledger) -> str:
    """The lines of the program that the choices of the lab change."""
    system = ledger.systems[CODE[0]]
    lines = system.file(CODE[1]).read_text().splitlines()
    first = next(i for i, line in enumerate(lines) if CODE[2] in line)
    last = next(i for i, line in enumerate(lines) if CODE[3] in line) + 2
    kept = [line for line in lines[first:last] if not line.strip().startswith("///")]
    return textwrap.dedent("\n".join(kept))


def proof_example(shown: dict[str, dict[str, ClaimStatus]]) -> dict[str, Any]:
    slug, claim_id, check_id = PROOF
    status, check = find_check(shown, slug, claim_id, check_id)
    hosts = {cell.cell.variant.partition(":")[2]: cell.hosts for cell in check.cells}
    return {
        "ref": f"{slug}/{claim_id}",
        "statement": status.claim.statement,
        "obligations": [
            {
                "id": item["id"],
                "uses": item.get("uses", []),
                "hosts": hosts[item["id"]],
                "file": status.system.file(item["file"]).read_text(),
            }
            for item in check.check.config["obligations"]
            if not item.get("control")
        ],
    }


def walk_example(shown: dict[str, dict[str, ClaimStatus]], public: bool) -> list[dict[str, str]]:
    """The files of one claim, in the order in which they come to life."""
    slug, claim_id, check_id = WALK
    status, check = find_check(shown, slug, claim_id, check_id)
    system, config = status.system, check.check.config
    attempts = sorted(
        (cell.best for cell in check.cells if cell.best),
        # A published run has no time of day. The assembly needs the parts, so it comes last.
        key=lambda item: (item.variant == "assembly", item.started),
    )
    run = [f"$ badstate check {claim_id} --confirm 2"]
    for item in attempts:
        run.append(
            f"{item.outcome.verdict:8} {item.variant} on {item.host} "
            f"in {item.wall_ms / 1000:.1f} s: {item.outcome.summary}"
        )
    main = next(item for item in attempts if item.variant == "assembly")
    record = main.model_dump(mode="json", exclude_none=True, exclude={"inputs"})
    if public:
        [record] = public_attempts([record], "", record["started"])
    explanation = system.explanations[claim_id]
    story = "\n\n".join(sentence.text for sentence in explanation.summary)
    spec = system.file(config["spec"]).read_text()
    proof = next(item for item in config["obligations"] if item["id"] == "missMeansAbsent")
    return [
        {
            "name": "The claim",
            "path": f"claims/{claim_id}.yaml",
            "note": "One sentence that can be false, its bounds, and its controls.",
            "text": (system.path / "claims" / f"{claim_id}.yaml").read_text(),
        },
        {
            "name": "The statement",
            "path": config["spec"],
            "note": "A reader compares this file with the sentence. A proof cannot change it.",
            "text": spec,
        },
        {
            "name": "A proof",
            "path": proof["file"],
            "note": "One of four. Any machine can check it, before the others exist.",
            "text": system.file(proof["file"]).read_text(),
        },
        {
            "name": "The run",
            "path": "run.sh",
            "note": "Rebuilt from the records of the runs. A refuted control is a success: the check saw the fault.",
            "text": "\n".join(run),
        },
        {
            "name": "The record",
            "path": "attempt.json",
            "note": "Each run leaves one file, shown here with a coarse time and without names. Only an engine writes its verdict.",
            "text": json.dumps(record, indent=1, ensure_ascii=False),
        },
        {
            "name": "The story",
            "path": f"explain/{claim_id}.md",
            "note": "The sentences of the explanation. On the claim page, each one links to evidence.",
            "text": story,
        },
    ]


def collect(ledger: Ledger, public: bool) -> dict[str, Any]:
    found = snapshot.statuses(ledger)
    shown = visible(ledger, found, public)
    only = set(shown)
    claims = [status for group in shown.values() for status in group.values()]
    runs = public_runs(snapshot.runs(ledger), only)
    wins = snapshot.win_data(ledger, found)
    if public:
        wins = public_wins(wins, only)
    labs = [
        snapshot.lab_data(slug, group, lab)
        for slug, group in shown.items()
        for lab in ledger.systems[slug].system.labs
    ]
    controls = [
        cell for item in claims for check in item.checks for cell in check.of_role("control")
    ]
    totals = {
        "systems": len(shown),
        "claims": len(claims),
        "holds": sum(item.verdict == "holds" for item in claims),
        "refuted": sum(item.verdict == "refuted" for item in claims),
        "findings": sum(item.finding for item in claims),
        "attempts": len({item["id"] for run in runs for item in run["attempts"]}),
        "hosts": len({item["host"] for run in runs for item in run["attempts"]}),
        "controls": sum(not cell.cell.extra.get("point") for cell in controls),
    }
    return {
        "links": LINKS,
        "totals": totals,
        "foot": "The figure at the top shows the same model with smaller bounds than the claim. Every other "
        "number on this page comes from the ledger."
        + (
            ""
            if public or ledger.published
            else " This is a private build. It shows findings that are not public."
        ),
        "trace": trace_example(shown),
        "proof": proof_example(shown),
        "walk": walk_example(shown, public),
        "lab": next(lab for lab in labs if lab["system"] == CODE[0]),
        "code": lab_code(ledger),
        "run": max(runs, key=lambda run: (len(run["hosts"]), len(run["attempts"]))),
        "wins": wins,
    }


def secrets(ledger: Ledger, held: dict[str, str]) -> list[str]:
    """Words that give away a system under an embargo."""
    words: set[str] = set()
    for slug in held:
        system = ledger.systems[slug]
        words |= {slug, system.system.title}
        words |= {text for claim in system.claims.values() for text in (claim.id, claim.title)}
        if system.system.source.repo:
            words.add(system.system.source.repo.rstrip("/").rsplit("/", 1)[-1])
    for win in load_wins(ledger).values():
        if any(reference.partition("/")[0] in held for reference in win.claims):
            words |= {win.id, win.title}
    return sorted(words)


def leaks(target: Path, words: list[str]) -> list[str]:
    found = []
    for path in sorted(target.rglob("*")):
        if path.is_file() and path.suffix in (".html", ".js", ".json", ".css", ".svg", ".txt"):
            text = path.read_text()
            hits = [word for word in words if word in text]
            if hits:
                found.append(f"{path.relative_to(target)}: {', '.join(hits[:3])}")
    return found


FONT_STYLES = """MIT License

Copyright (c) Steven Petryk

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and
associated documentation files (the "Software"), to deal in the Software without restriction,
including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense,
and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so,
subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial
portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT
LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN
NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE
SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
"""


def write_licenses(web: Path, target: Path) -> None:
    """The fonts and the bundled programs need their notices next to them."""
    fonts = (web / "node_modules" / "computer-modern" / "OFL.txt").read_text()
    for folder in (target / "assets", target / "results" / "assets"):
        (folder / "OFL.txt").write_text(fonts)
    notices = ["The pages contain the programs and fonts below, under the licenses that follow.\n"]
    names = ["react", "react-dom", "scheduler", "@dagrejs/dagre", "@dagrejs/graphlib"]
    # The package of the fonts names its license and has no file for it.
    notices.append(f"== computer-modern (style sheets) ==\n\n{FONT_STYLES}")
    for name in names:
        for base in (web / "node_modules", web / "node_modules" / ".pnpm" / "node_modules"):
            paths = sorted((base / name).glob("LICENSE*")) if (base / name).exists() else []
            if paths:
                notices.append(f"== {name} ==\n\n{paths[0].read_text()}")
                break
        else:
            raise RuntimeError(f"no license file for {name}")
    notices.append(f"== Computer Modern Unicode fonts ==\n\n{fonts}")
    (target / "THIRD-PARTY.txt").write_text("\n\n".join(notices))


def build(root: Path, target: Path, public: bool) -> dict[str, int]:
    web = Path(__file__).resolve().parents[2] / "web"
    ledger = Ledger(root)
    data = collect(ledger, public)
    (web / "site" / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    subprocess.run(["pnpm", "-C", str(web), "build:site"], check=True, capture_output=True)
    found = snapshot.statuses(ledger)
    shown = visible(ledger, found, public)
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(web / "dist-site", target)
    server.export(root, target / "results", only=set(shown) if public else None)
    write_licenses(web, target)
    if public:
        held = embargoes(load_wins(ledger), found)
        problems = leaks(target, secrets(ledger, held))
        if problems:
            shutil.rmtree(target)
            raise RuntimeError("the public website leaks: " + "; ".join(problems[:5]))
    return data["totals"]
