"""Draw the states of a TLA+ model. A chart is a picture. It is not evidence, and it changes no verdict.

TLC writes the graph of all states, and states with the same values of the variables in `chart.by`
become one node. The chart of a run is in `charts/<claim>/`, with the ID of the job that it shows, so a
change to the model makes it stale.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import toolchains
from .blobs import BlobStore
from .controller import Controller
from .engines import ENGINES, Context
from .hosts import Host
from .ledger import Ledger, SystemDir
from .protocol import JobSpec, Limits, Result, Step
from .queue import Queue
from .records import Claim, Trace
from .runner import when_free
from .status import CellStatus, CheckStatus, claim_status

# A larger graph takes long to write and is not a picture.
MAX_STATES = 200_000
MAX_NODES = 40
PROJECT = Path(__file__).with_name("worker") / "project.py"


@dataclass
class Wanted:
    system: SystemDir
    claim: Claim
    check: CheckStatus
    cell: CellStatus
    spec: JobSpec


def chart_path(system: SystemDir, claim_id: str, check_id: str, variant: str) -> Path:
    name = "".join(letter if letter.isalnum() or letter in "-." else "_" for letter in variant)
    return system.path / "charts" / claim_id / f"{check_id}.{name}.json"


def read_chart(system: SystemDir, claim_id: str, check_id: str, cell: CellStatus) -> dict | None:
    """The chart of a run, if it shows the current files."""
    path = chart_path(system, claim_id, check_id, cell.cell.variant)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
    except ValueError:
        return None
    return data if data.get("job") == cell.job_id and data.get("nodes") else None


def settled(
    system: SystemDir, claim_id: str, check_id: str, cell: CellStatus, by: list[str]
) -> bool:
    """A chart of these files exists, or an earlier try found that it has too many nodes."""
    path = chart_path(system, claim_id, check_id, cell.cell.variant)
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    return data.get("job") == cell.job_id and data.get("by") == by


def graph_job(context: Context, cell: CellStatus, by: list[str]) -> JobSpec:
    """The same question, and TLC also writes the graph. It goes on after a bad state."""
    spec = ENGINES["tlc"].job(context, cell.cell)
    argv = list(spec.steps[0].argv)
    argv[-1:] = ["-continue", "-dump", "dot,actionlabels", "graph.dot", argv[-1]]
    tools = [*spec.tools, "python"]
    return spec.model_copy(
        update={
            "inputs": [*spec.inputs, context.text_input("project.py", PROJECT.read_text())],
            "tools": tools,
            "tool_versions": {name: toolchains.version(name) for name in tools},
            "steps": [
                Step(argv=argv, allow_failure=True),
                Step(argv=["{tool:python}/bin/python3", "project.py", "graph.dot", *by]),
            ],
            "limits": Limits(
                wall_s=900, cpus=spec.limits.cpus, memory_mb=spec.limits.memory_mb + 1024
            ),
        }
    )


def wanted(
    ledger: Ledger, targets: list[tuple[SystemDir, Claim]], blobs: BlobStore, force: bool
) -> list[Wanted]:
    found = []
    for system, claim in targets:
        context = Context(system, blobs, ledger.published)
        for check in claim_status(context, claim).checks:
            chart = check.check.chart
            if check.check.engine != "tlc" or not chart or "simulate" in check.check.config:
                continue
            for cell in check.cells:
                if not cell.conclusive:
                    continue
                states = cell.conclusive[-1].outcome.stats.get("distinct", 0)
                fresh = settled(system, claim.id, check.check.id, cell, chart.by)
                if states <= MAX_STATES and (force or not fresh):
                    spec = graph_job(context, cell, chart.by)
                    found.append(Wanted(system, claim, check, cell, spec))
    return found


def walk(graph: dict[str, Any], by: list[str], trace: Trace | None) -> None:
    """Mark the nodes and the edges that the counterexample uses."""
    if trace is None:
        return
    places = {tuple(show(node["values"][name]) for name in by): node for node in graph["nodes"]}
    edges = {(edge["from"], edge["to"]): edge for edge in graph["edges"]}
    before = None
    for step in trace.steps:
        node = places.get(tuple(show(plain(step.state.get(name))) for name in by))
        if node is None:
            before = None
            continue
        node.setdefault("steps", []).append(step.index)
        edge = edges.get((before["id"], node["id"])) if before else None
        if edge and step.index > 1:
            edge.setdefault("steps", []).append(step.index)
        before = node
    if before is not None and trace.violated:
        before["bad"] = True


def plain(value: Any) -> str:
    """A value of a trace in the form that TLC prints."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, dict):
        rows = ", ".join(f"{key} |-> {plain(item)}" for key, item in value.items())
        return f"[{rows}]"
    if isinstance(value, list):
        return f"<<{', '.join(plain(item) for item in value)}>>"
    return str(value)


def show(text: str) -> str:
    """Compare values without spaces and quotes. Sets and sequences look alike in a trace."""
    for old, new in ((" ", ""), ('"', ""), ("{", "<<"), ("}", ">>")):
        text = text.replace(old, new)
    # TLC prints a function over numbers or names in more than one form.
    return text.replace(":>", "|->").replace("(", "[").replace(")", "]").replace("@@", ",")


def build(
    ledger: Ledger,
    targets: list[tuple[SystemDir, Claim]],
    hosts: dict[str, Host],
    force: bool = False,
    log: Callable[[str], None] = print,
) -> list[Path]:
    """Draw what has no chart yet. Return the files."""
    blobs, queue = BlobStore(), Queue()
    todo = wanted(ledger, targets, blobs, force)
    run_id = time.strftime("chart-%Y%m%d-%H%M%S")
    for item in todo:
        queue.enqueue(run_id, item.spec, f"chart {item.system.slug}/{item.claim.id}")
    if todo:
        controller = Controller(hosts, queue, blobs, log)
        when_free(lambda: controller.run(run_id), log)
    results = {
        row["job_id"]: Result(**json.loads(row["result"]))
        for row in queue.results(run_id)
        if row["state"] == "recorded"
    }
    written = []
    for item in todo:
        where = f"{item.system.slug}/{item.claim.id} {item.check.check.id} {item.cell.cell.variant}"
        graph = graph_of(Context(item.system, blobs), results.get(item.spec.job_id))
        if graph is None:
            log(f"{where}: no chart")
            continue
        chart = item.check.check.chart
        if len(graph["nodes"]) > MAX_NODES:
            log(f"{where}: {len(graph['nodes'])} nodes are too many, choose other variables")
            # Remember it, so that the next call does not try again.
            graph = {**graph, "nodes": [], "edges": []}
        best = item.cell.conclusive[-1].outcome
        walk(graph, chart.by, best.trace if best.verdict == "refuted" else None)
        path = chart_path(item.system, item.claim.id, item.check.check.id, item.cell.cell.variant)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"job": item.cell.job_id, "by": chart.by, "title": chart.title, **graph}
        path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
        if graph["nodes"]:
            written.append(path)
    return written


def graph_of(context: Context, result: Result | None) -> dict[str, Any] | None:
    if result is None or len(result.steps) < 2 or result.steps[1].exit != 0:
        return None
    for line in context.read(result, "step1.stdout").splitlines():
        if line.startswith("CHART "):
            try:
                return json.loads(line.removeprefix("CHART "))
            except ValueError:
                return None
    return None
