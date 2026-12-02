"""The engine contract. An engine turns a check into jobs, and results into outcomes.

An engine is the only code that writes a verdict. It must return `inconclusive` unless the output
of the checker proves another verdict.
"""

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from ..blobs import BlobStore
from ..canon import sha256
from ..ledger import LedgerError, SystemDir
from ..protocol import JobInput, JobSpec, Result
from ..published import Published
from ..records import Check, Outcome


@dataclass
class Cell:
    """One point of a check: a main run, a control, or a Lean obligation."""

    check: Check
    variant: str
    role: str
    config: dict[str, Any]
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def expect(self) -> str:
        """The known answer of a control."""
        return self.extra.get("expect", "refuted")


@dataclass
class Context:
    system: SystemDir
    blobs: BlobStore
    # A results repository keeps the jobs of its runs.
    published: Published | None = None
    # Reconstruct a job from local data without fetching sources or storing new inputs.
    offline: bool = False

    def input(self, name: str, path: str | None = None) -> JobInput:
        data = self.system.read(name)
        return JobInput(
            path=path or name, sha256=sha256(data) if self.offline else self.blobs.put(data)
        )

    def text_input(self, path: str, text: str) -> JobInput:
        data = text.encode()
        return JobInput(path=path, sha256=sha256(data) if self.offline else self.blobs.put(data))

    def read(self, result: Result, path: str) -> str:
        output = result.output(path)
        return self.blobs.get(output.sha256).decode(errors="replace") if output else ""


class Engine:
    name = ""

    def cells(self, check: Check) -> list[Cell]:
        """Expand a check: the matrix makes main cells, and each control makes one more."""
        cells = []
        for point in matrix_points(check.matrix):
            variant = ",".join(f"{key}={value}" for key, value in point.items()) or "main"
            config = merge(check.config, {"constants": point} if point else {})
            safe = all(point.get(key) == value for key, value in check.safe_when.items())
            cells.append(
                Cell(check, variant, "main" if safe else "control", config, {"point": point})
            )
        for control in check.controls:
            config = merge(check.config, control.set)
            if control.violated and control.expect != "refuted":
                raise LedgerError(
                    f"{check.id}/{control.id}: only a negative control can name a violation"
                )
            extra = {"expect": control.expect, "title": control.title}
            if control.violated:
                extra["violated"] = control.violated
            cells.append(Cell(check, f"control:{control.id}", "control", config, extra))
        if len({item.variant for item in cells}) != len(cells):
            raise LedgerError(f"{check.id}: duplicate case names")
        return cells

    def refuse(self, context: Context, cell: Cell) -> str | None:
        """A reason not to run a cell, or None."""
        return None

    def job(self, context: Context, cell: Cell) -> JobSpec:
        raise NotImplementedError

    def others(self, context: Context, cell: Cell) -> dict[str, JobSpec]:
        """Jobs that ask other checkers the same question, by the name of the checker.

        Another checker can contradict a verdict, and cannot make one.
        """
        return {}

    def interpret(self, context: Context, cell: Cell, result: Result) -> Outcome:
        raise NotImplementedError


def matrix_points(matrix: dict[str, list[Any]]) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = [{}]
    for key, values in matrix.items():
        points = [{**point, key: value} for point in points for value in values]
    return points


def merge(base: dict[str, Any], change: dict[str, Any]) -> dict[str, Any]:
    """Merge settings. Nested mappings merge, and other values replace."""
    merged = dict(base)
    for key, value in change.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def stem(path: str) -> str:
    return PurePosixPath(path).stem


def unfinished(result: Result, steps: int | None = 1) -> Outcome | None:
    if result.outcome == "timeout":
        return Outcome(verdict="inconclusive", summary="The time limit ended the run.")
    if not result.steps or any(
        step.state != "exited" or step.exit is None for step in result.steps
    ):
        return Outcome(verdict="inconclusive", summary="The checker did not exit normally.")
    if steps is not None and steps != len(result.steps):
        return Outcome(verdict="inconclusive", summary="The checker did not finish every step.")
    if any(item.truncated for item in result.outputs):
        return Outcome(verdict="inconclusive", summary="The checker output is incomplete.")
    return None
