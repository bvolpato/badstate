"""Lean proofs, split into obligations that any host can check in any order.

Config: `spec` (one file with definitions and statements), `root` (the module root), `obligations`,
and optionally `lib` (shared files that proofs import).

Each obligation has `id`, `statement` (a `Prop` in the spec), `uses` (other obligation IDs),
`file`, and `theorem`. The theorem must have the type `Use1 -> Use2 -> Statement`. A proof can
therefore be checked before the proofs that it uses exist. The assembly run joins all of them and
proves each statement without hypotheses.

Three judges check each proof: the Lean elaborator with an axiom audit, `leanchecker`, which
replays the module through the Lean kernel, and nanoda, an independent kernel in Rust.
"""

import json
import re
from typing import Any

from pydantic import BaseModel

from .. import toolchains
from ..ledger import LedgerError
from ..protocol import JobSpec, Limits, Result, Step
from ..records import Obligation, Outcome
from .base import Cell, Context, Engine, unfinished

STANDARD_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
# A proof file proves. It does not define new syntax, run code, or add axioms.
FORBIDDEN = re.compile(
    r"\b(sorry|admit|axiom|native_decide|implemented_by|extern|unsafe|partial|opaque|macro|"
    r"macro_rules|syntax|notation|infix|infixl|infixr|prefix|postfix|elab|elab_rules|run_cmd|"
    r"run_meta|run_elab|initialize|builtin_initialize|csimp|reduceBool|ofReduceBool|"
    r"set_option\s+debug)\b|#eval|#exit"
)
AUDIT = """import Lean
{imports}
open Lean Meta

def badstateAudit (id : String) (thm stmt : Name) (uses : List Name) : MetaM Unit := do
  let info <- getConstInfo thm
  let mut expected := mkConst stmt
  for use in uses.reverse do expected <- mkArrow (mkConst use) expected
  unless info.levelParams.isEmpty && (<- isDefEq info.type expected) do
    throwError "{{thm}} does not have the type of its obligation"
  let axioms <- collectAxioms thm
  let type := (<- ppExpr info.type).pretty
  let row := Json.mkObj [("id", toJson id), ("theorem", toJson thm.toString),
    ("type", toJson type), ("axioms", toJson (axioms.map (fun name => name.toString))),
    ("isTheorem", toJson (info matches .thmInfo _))]
  IO.println ("BADSTATE " ++ row.compress)

{calls}
"""


def strip_comments(text: str) -> str:
    """Remove Lean comments and strings, so that the gate sees only code."""
    text = re.sub(r'"(?:[^"\\]|\\.)*"', '""', text)
    depth, out, position = 0, [], 0
    while position < len(text):
        two = text[position : position + 2]
        if two == "/-":
            depth, position = depth + 1, position + 2
        elif two == "-/" and depth:
            depth, position = depth - 1, position + 2
        elif depth:
            position += 1
        elif two == "--":
            end = text.find("\n", position)
            position = len(text) if end < 0 else end
        else:
            out.append(text[position])
            position += 1
    return "".join(out)


def forbidden(text: str) -> list[str]:
    return sorted({match.group(0) for match in FORBIDDEN.finditer(strip_comments(text))})


def module_name(path: str) -> str:
    return path.removesuffix(".lean").replace("/", ".")


def name_literal(name: str) -> str:
    # A name from a string cannot be captured by notation that a proof file defines.
    return f"{json.dumps(name)}.toName"


class AuditRow(BaseModel, strict=True):
    id: str
    theorem: str
    type: str
    isTheorem: bool
    axioms: list[str]


class LeanEngine(Engine):
    name = "lean"

    def cells(self, check) -> list[Cell]:
        cells = [Cell(check, "assembly", "main", check.config)]
        for item in check.config["obligations"]:
            role = "control" if item.get("control") else "obligation"
            cells.append(
                Cell(check, f"obligation:{item['id']}", role, check.config, {"item": item})
            )
        if len({cell.variant for cell in cells}) != len(cells):
            raise LedgerError(f"{check.id}: duplicate obligation IDs")
        return cells

    def refuse(self, context: Context, cell: Cell) -> str | None:
        for item in self._items(cell):
            words = forbidden(context.system.read(item["file"]).decode())
            if words:
                return f"{item['file']} uses {', '.join(words)}"
        return None

    def _items(self, cell: Cell) -> list[dict[str, Any]]:
        if "item" in cell.extra:
            return [cell.extra["item"]]
        return cell.config["obligations"]

    def job(self, context: Context, cell: Cell) -> JobSpec:
        config = cell.config
        root = config.get("root", "proofs").rstrip("/") + "/"
        statement = {item["id"]: item["statement"] for item in config["obligations"]}
        shared = [config["spec"], *config.get("lib", [])]
        items = self._items(cell)
        files = [*shared, *dict.fromkeys(item["file"] for item in items)]
        local = {path: path.removeprefix(root) for path in files}
        inputs = [context.input(path, local[path]) for path in files]
        modules = [module_name(local[path]) for path in files]

        if cell.variant == "assembly":
            final = [f"import {module}" for module in modules] + [""]
            for item in ordered(items):
                uses = " ".join(f"BadstateFinal.{use}" for use in item.get("uses", []))
                head = f"theorem BadstateFinal.{item['id']} : {item['statement']} :="
                final.append(f"{head} {item['theorem']} {uses}".rstrip())
            inputs.append(context.text_input("BadstateFinal.lean", "\n".join(final) + "\n"))
            modules.append("BadstateFinal")
            calls = [
                f"run_meta badstateAudit {json.dumps(item['id'])} "
                f"{name_literal('BadstateFinal.' + item['id'])} "
                f"{name_literal(item['statement'])} []"
                for item in items
            ]
            target = "BadstateFinal"
            names = [f"BadstateFinal.{item['id']}" for item in items]
        else:
            item = items[0]
            uses = ", ".join(name_literal(statement[use]) for use in item.get("uses", []))
            calls = [
                f"run_meta badstateAudit {json.dumps(item['id'])} "
                f"{name_literal(item['theorem'])} {name_literal(item['statement'])} [{uses}]"
            ]
            target = module_name(local[item["file"]])
            names = [item["theorem"]]
        audit = AUDIT.format(
            imports="\n".join(f"import {module}" for module in modules), calls="\n".join(calls)
        )
        inputs.append(context.text_input("BadstateAudit.lean", audit))
        nanoda = {
            "export_file_path": "export.txt",
            "permitted_axioms": sorted(STANDARD_AXIOMS),
            "unpermitted_axiom_hard_error": True,
            "num_threads": 1,
            "nat_extension": True,
            "string_extension": True,
        }
        inputs.append(context.text_input("nanoda.json", json.dumps(nanoda)))

        env = {"LEAN_PATH": "{job}", "PATH": "{tool:lean}/bin:/usr/bin:/bin"}
        memory = int(config.get("memory_mb", 4096))
        lean = ["{tool:lean}/bin/lean", "-M", str(memory), "-j", "1"]
        steps = []
        for module in modules:
            path = module.replace(".", "/")
            steps.append(Step(argv=[*lean, "-o", f"{path}.olean", f"{path}.lean"], env=env))
        export = "{tool:lean}/bin/leanexport " + f"{target} -- {' '.join(names)} > export.txt"
        steps += [
            Step(argv=[*lean, "BadstateAudit.lean"], env=env),
            Step(argv=["{tool:lean}/bin/leanchecker", target], env=env),
            Step(argv=["sh", "-c", export], env=env),
            Step(argv=["{tool:lean}/bin/nanoda_bin", "nanoda.json"], env=env),
        ]
        return JobSpec(
            engine="lean",
            inputs=inputs,
            tools=["lean"],
            tool_versions={"lean": toolchains.version("lean")},
            steps=steps,
            limits=Limits(wall_s=int(config.get("wall_s", 600)), memory_mb=memory),
        )

    def interpret(self, context: Context, cell: Cell, result: Result) -> Outcome:
        early = unfinished(result, steps=None)
        if early:
            return early
        outputs = [context.read(result, f"step{i}.stdout") for i in range(len(result.steps))]
        errors = [context.read(result, f"step{i}.stderr") for i in range(len(result.steps))]
        items = self._items(cell)
        expected_steps = (
            4
            + len({item["file"] for item in items})
            + 1
            + len(cell.config.get("lib", []))
            + (cell.variant == "assembly")
        )
        finished = len(result.steps) == expected_steps
        finished = finished and all(step.exit == 0 for step in result.steps)
        rows, problems = {}, []
        # The three steps after the audit replay, export, and independently check the proof.
        audit = outputs[expected_steps - 4] if len(outputs) >= expected_steps - 3 else ""
        if "... truncated by badstate ..." in audit:
            problems.append("The audit output is incomplete.")
        for line in audit.splitlines():
            if line.startswith("BADSTATE "):
                try:
                    row = AuditRow.model_validate_json(line.removeprefix("BADSTATE "))
                except ValueError:
                    problems.append("The audit printed an invalid row.")
                    continue
                if row.id in rows:
                    problems.append(f"{row.id}: duplicate audit")
                rows[row.id] = row
        if len(items) != len(rows) or set(rows) != {item["id"] for item in items}:
            problems.append("The audit does not match the obligations.")
        if cell.variant == "assembly" and all(item.get("control") for item in items):
            problems.append("The assembly has no main theorem.")
        for item in items:
            row = rows.get(item["id"])
            name = f"BadstateFinal.{item['id']}" if cell.variant == "assembly" else item["theorem"]
            if row is None:
                problems.append(f"{item['id']}: no audit")
            elif not row.isTheorem or row.theorem != name or not row.type.strip():
                problems.append(f"{item['id']}: unexpected theorem")
            elif not set(row.axioms) <= STANDARD_AXIOMS:
                problems.append(f"{item['id']}: axioms {', '.join(row.axioms)}")
        proved = finished and not problems
        detail = "\n".join(part for part in [*outputs, *errors, *problems] if part.strip())
        axioms = sorted({name for row in rows.values() for name in row.axioms})
        stats: dict[str, Any] = {"axioms": axioms, "theorems": len(rows)}
        if cell.variant == "assembly":
            main = [item for item in items if not item.get("control")]
            return Outcome(
                verdict="holds" if proved else "inconclusive",
                strength="proved" if proved else None,
                summary=f"Lean proved {len(main)} statements, and two kernels agree."
                if proved
                else "The proofs do not form a complete proof.",
                stats=stats,
                detail="" if proved else detail[-3000:],
            )
        item, row = items[0], rows.get(items[0]["id"])
        obligation = Obligation(
            id=item["id"],
            statement=item["statement"],
            proved=proved,
            uses=item.get("uses", []),
            type=row.type if row else "",
            axioms=row.axioms if row else [],
            kernel=proved,
            control=bool(item.get("control")),
            file=item["file"],
            error="" if proved else detail[-3000:],
        )
        if not proved:
            return Outcome(
                verdict="inconclusive",
                summary="This proof does not check.",
                stats=stats,
                obligation=obligation,
                detail=detail[-3000:],
            )
        # A control states that a wrong program breaks the specification.
        verdict = "refuted" if obligation.control else "holds"
        return Outcome(
            verdict=verdict,
            strength="proved",
            summary="Lean proved that the wrong variant fails."
            if obligation.control
            else "Lean proved this statement.",
            stats=stats,
            obligation=obligation,
        )


def ordered(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort obligations so that each one follows those it uses. A cycle proves nothing."""
    by_id = {item["id"]: item for item in items}
    done: list[dict[str, Any]] = []
    state: dict[str, int] = {}

    def visit(key: str) -> None:
        if state.get(key) == 2:
            return
        if state.get(key) == 1:
            raise ValueError(f"obligation {key} uses itself")
        state[key] = 1
        for use in by_id[key].get("uses", []):
            visit(use)
        state[key] = 2
        done.append(by_id[key])

    for item in items:
        visit(item["id"])
    return done
