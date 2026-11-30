"""SMT queries, checked with Z3. The file states the negation of the claim.

Config: `file`, `show` (names to print from a model), and `defines` (names and literal values).
`unsat` means that no counterexample exists, so the claim holds.
"""

import re

from .. import toolchains
from ..protocol import JobSpec, Limits, Result, Step
from ..records import Outcome
from .base import Cell, Context, Engine, unfinished


class SmtEngine(Engine):
    name = "smt"

    def refuse(self, context: Context, cell: Cell) -> str | None:
        # Every point would ask the same question, and look like more evidence than it is.
        if cell.extra.get("point"):
            return "`matrix` has no effect on an SMT query: use one check for each case"
        return None

    def job(self, context: Context, cell: Cell) -> JobSpec:
        config = cell.config
        defines = [
            f"(define-const {name} {sort} {value})"
            for name, (sort, value) in config.get("defines", {}).items()
        ]
        body = context.system.read(config["file"]).decode()
        show = " ".join(config.get("show", []))
        tail = "(check-sat)\n" + (f"(get-value ({show}))\n" if show else "")
        text = "(set-option :produce-models true)\n" + "\n".join([*defines, body, tail])
        return JobSpec(
            engine="smt",
            inputs=[context.text_input("query.smt2", text)],
            tools=["z3"],
            tool_versions={"z3": toolchains.version("z3")},
            # `get-value` after `unsat` is an error, and the query still has its answer.
            steps=[Step(argv=["{tool:z3}/bin/z3", "query.smt2"], allow_failure=True)],
            limits=Limits(wall_s=int(config.get("wall_s", 120))),
        )

    def interpret(self, context: Context, cell: Cell, result: Result) -> Outcome:
        early = unfinished(result)
        if early:
            return early
        text = context.read(result, "step0.stdout").strip()
        first, _, rest = text.partition("\n")
        if first == "unsat":
            return Outcome(
                verdict="holds",
                strength="proved",
                summary="Z3 proved that no counterexample exists.",
            )
        if first == "sat":
            values = {
                name: readable(value)
                for name, value in re.findall(r"\(([\w.]+)\s+(#x[0-9a-f]+|#b[01]+|[^()]+)\)", rest)
            }
            return Outcome(
                verdict="refuted",
                strength="proved",
                summary="Z3 found a counterexample.",
                counterexample=values,
            )
        return Outcome(verdict="inconclusive", summary="Z3 gave no answer.", detail=text[-2000:])


def readable(value: str) -> str:
    """Show a bit vector as a signed number, because the claims are about signed integers."""
    if value.startswith("#x"):
        bits = 4 * (len(value) - 2)
        number = int(value[2:], 16)
        return str(number - (1 << bits) if number >> (bits - 1) else number)
    return value.strip()
