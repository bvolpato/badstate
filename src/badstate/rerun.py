"""Write jobs as plain shell scripts, so that a result can be checked without badstate.

Each script has the exact inputs and commands of a job. A reader supplies only the pinned tools, whose
addresses and digests are in `rerun/TOOLS.md`.
"""

import re
from pathlib import Path

from . import toolchains
from .blobs import BlobStore
from .canon import sha256
from .engines import ENGINES, Context
from .ledger import SystemDir
from .protocol import JobSpec
from .status import CellStatus, ClaimStatus

MAIN, CONTROLS = 8, 1


def quoted(text: str) -> str:
    """Quote one argument for a shell, and keep the tool and job variables."""
    text = re.sub(r'(["\\$`])', r"\\\1", text)
    text = text.replace("{job}", "$JOB").replace("{cache}", "$JOB/.cache")
    text = re.sub(r"\{tool:(\w+)\}", lambda match: "$" + match.group(1).upper(), text)
    return f'"{text}"'


def script(spec: JobSpec, cell: CellStatus, label: str) -> str:
    tools = ", ".join(f"{name} {version}" for name, version in spec.tool_versions.items())
    lines = [
        "#!/bin/sh",
        f"# {label}: {cell.cell.variant}",
        f"# The recorded verdict is: {cell.verdict}.",
        f"# Job {spec.job_id}. Tools: {tools}. See TOOLS.md.",
        'cd "$(dirname "$0")/job" || exit 1',
        'JOB="$PWD"; mkdir -p .tmp .cache',
    ]
    lines += [
        f': "${{{name.upper()}:?the directory of {name} {spec.tool_versions[name]}}}"'
        for name in spec.tools
    ]
    for step in spec.steps:
        variables = [f"{key}={quoted(value)}" for key, value in step.env.items()]
        command = " ".join(["env", *variables, *(quoted(part) for part in step.argv)])
        lines.append(command + ("" if step.allow_failure else " || exit $?"))
    return "\n".join(lines) + "\n"


def chosen(cells: list[CellStatus]) -> list[CellStatus]:
    """Every main run, and a run that must fail."""
    main = [cell for cell in cells if cell.cell.role == "main"][:MAIN]
    controls = [cell for cell in cells if cell.cell.role == "control"][:CONTROLS]
    return main + controls


def folder(variant: str) -> str:
    """A readable name. A long one gets a digest, so that two variants never share a directory."""
    name = re.sub(r"[^A-Za-z0-9.=-]+", "_", variant)
    return name if len(name) <= 60 else f"{name[:48]}-{sha256(variant.encode())[:8]}"


def write(system: SystemDir, status: ClaimStatus, target: Path) -> list[Path]:
    """Write scripts for one claim. Jobs that need a whole repository stay in the ledger only."""
    blobs, paths = BlobStore(), []
    context = Context(system, blobs)
    for check in status.checks:
        engine = ENGINES[check.check.engine]
        for cell in chosen(check.cells):
            spec = engine.job(context, cell.cell)
            if any(item.unpack for item in spec.inputs):
                continue
            base = target / f"{status.claim.id}-{check.check.id}" / folder(cell.cell.variant)
            for item in spec.inputs:
                path = base / "job" / item.path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(blobs.get(item.sha256))
                paths.append(path)
            run = base / "run.sh"
            run.write_text(script(spec, cell, f"{status.claim.id} {check.check.id}"))
            run.chmod(0o755)
            paths.append(run)
    return paths


def named_tools(page: str) -> set[str]:
    """The tools that a page already lists."""
    return {name for name in toolchains.pins() if f"| `{name.upper()}` |" in page}


def tools_page(names: list[str]) -> str:
    lines = [
        "# Tools",
        "",
        "Set one variable per tool to its unpacked directory, such as `LEAN=/opt/lean-4.36.0`. Each "
        "archive has the digest that the runs used.",
        "",
        "| Variable | Version | Platform | Archive | SHA-256 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name in sorted(names):
        entry = toolchains.pins()[name]
        for platform, archive in entry.items():
            if isinstance(archive, dict):
                home = f", directory `{archive['home']}`" if archive.get("home") else ""
                lines.append(
                    f"| `{name.upper()}` | {entry['version']} | {platform}{home} "
                    f"| {archive['url']} | `{archive['sha256']}` |"
                )
    return "\n".join(lines) + "\n"
