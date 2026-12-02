"""SMT queries, checked with Z3. The file states the negation of the claim.

Config: `file`, `show` (names to print from a model), and `defines` (names and literal values).
`unsat` means that no counterexample exists, so the claim holds.
"""

import re

from .. import toolchains
from ..protocol import JobSpec, Limits, Result, Step
from ..records import Outcome
from .base import Cell, Context, Engine, unfinished

NO_MODEL = re.compile(r'\(error "line \d+ column \d+: model is not available"\)')
# get-value returns a list of pairs. Only accept scalar values we can display faithfully.
VALUE = re.compile(
    r"\s*\(([\w.-]+)\s+(#x[0-9a-f]+|#b[01]+|true|false|\d+(?:\.\d+)?|\(- \d+(?:\.\d+)?\))\)"
)


def model_values(text: str, names: list[str]) -> dict[str, str]:
    if not text.startswith("(") or not text.endswith(")"):
        return {}
    pairs, offset, values = text[1:-1].strip(), 0, {}
    for name in names:
        match = VALUE.match(pairs, offset)
        if not match or match[1] != name or name in values:
            return {}
        values[name] = readable(match[2])
        offset = match.end()
    return values if offset == len(pairs) else {}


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
        errors = context.read(result, "step0.stderr").strip()
        first, _, rest = text.partition("\n")
        code, names = result.steps[0].exit, cell.config.get("show", [])
        clean = code == 0 and not errors
        no_model = names and code == 1 and not errors and NO_MODEL.fullmatch(rest)
        if first == "unsat" and ((clean and not rest) or no_model):
            return Outcome(
                verdict="holds",
                strength="proved",
                summary="Z3 proved that no counterexample exists.",
            )
        if first == "sat" and clean:
            values = model_values(rest, names)
            if not values:
                return Outcome(
                    verdict="inconclusive",
                    summary="Z3 reported sat without a readable witness. List scalar names in show.",
                    detail=rest[-2000:],
                )
            return Outcome(
                verdict="refuted",
                strength="proved",
                summary="Z3 found a counterexample.",
                counterexample=values,
            )
        return Outcome(
            verdict="inconclusive",
            summary="Z3 gave no clear answer.",
            detail=(text + errors)[-2000:],
        )


def readable(value: str) -> str:
    """Show a bit vector as a signed number, because the claims are about signed integers."""
    if value.startswith("#x"):
        bits = 4 * (len(value) - 2)
        number = int(value[2:], 16)
        return str(number - (1 << bits) if number >> (bits - 1) else number)
    return value.strip()
