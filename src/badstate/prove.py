"""Search for a Lean proof of one obligation on many hosts.

The statement is fixed in the specification. Each candidate is one file, and one job. Candidates come
from a list of tactics, from files that a person or an agent wrote, or from the configured agent. The
first round can use all hosts. A later round shows the agent the errors of the round before.
"""

import json
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import agents
from .blobs import BlobStore
from .controller import Controller
from .engines import ENGINES, Cell, Context
from .hosts import run_hosts
from .ledger import SystemDir
from .protocol import Result
from .queue import Queue
from .records import Check, Claim, Outcome

# Each entry is a proof after `intro`s of the hypotheses. `{S}` is the statement to unfold.
TACTICS = [
    "unfold {S}; intros; omega",
    "unfold {S}; intros; simp_all",
    "unfold {S}; intros; grind",
    "unfold {S}; intros; simp_all; omega",
    "unfold {S}; grind",
    "unfold {S}; decide",
    "unfold {S}; intros; constructor <;> grind",
    "unfold {S}; intros; simp only [{D}] at *; omega",
    "unfold {S}; intros; simp [{D}]; omega",
    "unfold {S}; intros; simp_all [{D}]",
    "unfold {S}; intros; grind [{D}]",
    "unfold {S}; intro x; induction x <;> grind [{D}]",
    "unfold {S}; intro x; induction x <;> simp_all [{D}]",
    "unfold {S}; intro x y; fun_induction {F} x y <;> grind [{D}]",
    "unfold {S}; intro x; fun_induction {F} x <;> grind [{D}]",
]


@dataclass
class Candidate:
    name: str
    text: str
    outcome: Outcome | None = None
    host: str = ""


@dataclass
class Search:
    tried: list[Candidate] = field(default_factory=list)

    @property
    def proofs(self) -> list[Candidate]:
        found = [
            item for item in self.tried if item.outcome and item.outcome.verdict != "inconclusive"
        ]
        return sorted(found, key=lambda item: len(item.text))


def find_obligation(claim: Claim, check_id: str, obligation: str) -> tuple[Check, dict]:
    for check in claim.checks:
        if check.engine == "lean" and check_id in ("", check.id):
            for item in check.config["obligations"]:
                if item["id"] == obligation:
                    return check, item
    raise KeyError(f"{claim.id} has no Lean obligation {obligation!r}")


def proof_file(check: Check, item: dict, body: str) -> str:
    """A complete proof file around one tactic block."""
    statements = {row["id"]: row["statement"] for row in check.config["obligations"]}
    root = check.config.get("root", "proofs").rstrip("/") + "/"
    module = check.config["spec"].removeprefix(root).removesuffix(".lean").replace("/", ".")
    namespace, _, short = item["theorem"].rpartition(".")
    given = " ".join(f"({use} : {statements[use]})" for use in item.get("uses", []))
    lines = [f"import {module}", f"namespace {namespace}", ""]
    lines += [f"theorem {short} {given} : {item['statement']} := by".replace("  ", " ")]
    lines += [f"  {line}" for line in body.splitlines()]
    return "\n".join([*lines, "", f"end {namespace}", ""])


def tactic_candidates(system: SystemDir, check: Check, item: dict) -> list[Candidate]:
    spec = system.file(check.config["spec"]).read_text()
    body = spec.split(item["statement"].rsplit(".", 1)[-1] + " : Prop", 1)[-1].split("\n\n", 1)[0]
    defined = re.findall(r"^(?:def|abbrev) (\w+)", spec, re.MULTILINE)
    used = [name for name in defined if re.search(rf"\b{name}\b", body)] or defined[:1]
    found = []
    for number, tactic in enumerate(TACTICS):
        text = tactic.replace("{S}", item["statement"]).replace("{D}", ", ".join(used))
        text = text.replace("{F}", used[0] if used else "id")
        found.append(Candidate(f"tactic-{number}", proof_file(check, item, text)))
    return found


def check_candidates(
    system: SystemDir, check: Check, item: dict, candidates: list[Candidate], log=print
) -> None:
    """Run every candidate as a job. Each candidate sees the specification and nothing else."""
    hosts = run_hosts(None, local_only=system.system.source.type == "folder")
    blobs, queue, engine = BlobStore(), Queue(), ENGINES["lean"]
    run_id = time.strftime("prove-%Y%m%d-%H%M%S")
    cell = Cell(check, f"obligation:{item['id']}", "obligation", check.config, {"item": item})
    by_job: dict[str, tuple[Candidate, Context]] = {}
    with tempfile.TemporaryDirectory() as folder:
        for number, candidate in enumerate(candidates):
            base = Path(folder) / str(number)
            for name in [check.config["spec"], *check.config.get("lib", [])]:
                target = base / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(system.file(name), target)
            target = base / item["file"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(candidate.text)
            context = Context(SystemDir(base), blobs)
            reason = engine.refuse(context, cell)
            if reason:
                candidate.outcome = Outcome(verdict="inconclusive", summary=f"Refused: {reason}")
                continue
            spec = engine.job(context, cell)
            by_job[spec.job_id] = (candidate, context)
            queue.enqueue(run_id, spec, f"prove {item['id']} {candidate.name}")
        if by_job:
            Controller(hosts, queue, blobs, log).run(run_id)
        for row in queue.results(run_id):
            if row["state"] == "recorded":
                candidate, context = by_job[row["job_id"]]
                result = Result(**json.loads(row["result"]))
                candidate.outcome = engine.interpret(context, cell, result)
                candidate.host = row["host"]


def agent_candidates(
    system: SystemDir, claim: Claim, check: Check, item: dict, count: int, failed: list[Candidate]
) -> list[Candidate]:
    prompt = agents.brief("prover", system, claim)
    prompt += "\n\n## Your theorem\n" + proof_file(check, item, "sorry -- replace this")
    for candidate in failed[-3:]:
        detail = candidate.outcome.detail if candidate.outcome else ""
        prompt += f"\n\n## A proof that failed\n{candidate.text}\n\nErrors:\n{detail[-1500:]}"
    found = []
    for number in range(count):
        reply = agents.ask(prompt)
        block = re.search(r"```(?:lean4?|)\n(.*?)```", reply, re.DOTALL)
        if block:
            found.append(Candidate(f"agent-{number}", block.group(1)))
    return found


def search(
    system: SystemDir,
    claim: Claim,
    check_id: str,
    obligation: str,
    files: list[Path],
    agent_tries: int = 0,
    rounds: int = 1,
    log=print,
) -> Search:
    check, item = find_obligation(claim, check_id, obligation)
    found = Search()
    batch = [Candidate(path.name, path.read_text()) for path in files]
    batch += tactic_candidates(system, check, item)
    for number in range(rounds):
        if number or agent_tries:
            batch += agent_candidates(system, claim, check, item, agent_tries, found.tried)
        check_candidates(system, check, item, batch, log)
        found.tried += batch
        if found.proofs or not agent_tries:
            break
        batch = []
    return found
