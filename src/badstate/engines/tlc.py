"""TLA+ models, checked with TLC. everystate, a checker in Rust, can check the same models.

Config: `module`, `constants`, `invariants`, `properties`, `spec` or `init`/`next`, `deadlock`,
`view`, `symmetry`, `constraint`, `workers`, `heap_mb`, `wall_s`, and `extra` modules.

A model can have a variable `act`, a record that names the last step: `name`, `actor`, and
optionally `from`, the step number whose effect this step observes. The trace viewer uses it.
"""

import re
from typing import Any

from .. import toolchains
from ..protocol import JobInput, JobSpec, Limits, Result, Step
from ..records import Outcome, Trace, TraceStep
from ..tlavalue import parse_state
from .base import Cell, Context, Engine, stem, unfinished

MESSAGE = re.compile(r"@!@!@STARTMSG (\d+):(\d+) @!@!@\n(.*?)\n?@!@!@ENDMSG \1 @!@!@", re.DOTALL)
# TLC message codes. See tlc2/output/EC.java.
SUCCESS, STATS, DEPTH = "2193", "2199", "2194"
INVARIANT, INITIAL_INVARIANT, DEADLOCK, TEMPORAL = "2110", "2107", "2114", "2116"
ACTION_PROPERTY = "2112"
STATE, STUTTERING, BACK_TO_STATE = "2217", "2218", "2122"
VIOLATIONS = {DEADLOCK: 11, INVARIANT: 12, INITIAL_INVARIANT: 12, ACTION_PROPERTY: 13, TEMPORAL: 13}
HEAP_MB = 1024


def constant(value: Any) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "{" + ", ".join(constant(item) for item in value) + "}"
    text = str(value)
    # `=Name` is a model value or an operator name. Other text is a string.
    return text[1:] if text.startswith("=") else f'"{text}"'


def config_text(config: dict[str, Any]) -> str:
    lines = []
    if "init" in config:
        lines += [f"INIT {config['init']}", f"NEXT {config['next']}"]
    else:
        lines.append(f"SPECIFICATION {config.get('spec', 'Spec')}")
    for name, value in config.get("constants", {}).items():
        lines.append(f"CONSTANT {name} = {constant(value)}")
    for key, word in (
        ("invariants", "INVARIANT"),
        ("properties", "PROPERTY"),
        ("constraints", "CONSTRAINT"),
        ("action_constraints", "ACTION_CONSTRAINT"),
    ):
        lines += [f"{word} {name}" for name in config.get(key, [])]
    for key in ("view", "symmetry"):
        if key in config:
            lines.append(f"{key.upper()} {config[key]}")
    lines.append(f"CHECK_DEADLOCK {constant(bool(config.get('deadlock', False)))}")
    return "\n".join(lines) + "\n"


def narration(templates: dict[str, str], name: str, scope: dict[str, Any]) -> str:
    """Fill `{act.value}` and `{queue.0}` in a template from the state after a step."""
    template = templates.get(name, "")

    def lookup(match: re.Match) -> str:
        value: Any = scope
        for part in match.group(1).split("."):
            if isinstance(value, dict):
                value = value.get(part, "?")
            elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
                value = value[int(part)]
            else:
                return "?"
        return str(value)

    return re.sub(r"\{([A-Za-z0-9_.]+)\}", lookup, template)


def build_trace(messages: list[tuple[str, str]], templates: dict[str, str]) -> Trace | None:
    steps, actors, loop_to = [], [], None
    previous: dict[str, Any] = {}
    for code, body in messages:
        if code == BACK_TO_STATE:
            found = re.search(r"(\d+):", body)
            loop_to = int(found.group(1)) if found else None
        if code == STUTTERING:
            loop_to = len(steps)
        if code != STATE:
            continue
        head, _, rest = body.partition("\n")
        match = re.match(r"(\d+): <(.*?)(?: line .*)?>", head)
        if not match:
            return None
        index, label = int(match.group(1)), match.group(2).strip()
        state = parse_state(rest)
        if not state or index != len(steps) + 1:
            return None
        act = state.pop("act") if isinstance(state.get("act"), dict) else {}
        if act:
            state.pop("step", None)
        initial = label.startswith("Initial")
        name = "Init" if initial else str(act.get("name", label))
        actor = "" if initial else str(act.get("actor", ""))
        if actor and actor not in actors:
            actors.append(actor)
        source = act.get("from")
        steps.append(
            TraceStep(
                index=index,
                action=name,
                actor=actor,
                text=narration(templates, name, {**state, "act": act, "before": previous}),
                state=state,
                changed=[] if initial else [k for k, v in state.items() if previous.get(k) != v],
                source=source if isinstance(source, int) and 0 < source < index else None,
            )
        )
        previous = state
    return Trace(steps=steps, actors=sorted(actors), loop_to=loop_to) if steps else None


class TlcEngine(Engine):
    name = "tlc"

    def prepared(self, context: Context, cell: Cell) -> list[JobInput]:
        """The files of a question. Every checker receives the same files."""
        config = cell.config
        module = config["module"]
        name = stem(module)
        inputs = [context.input(module, f"{name}.tla")]
        inputs += [context.input(item, item.rsplit("/", 1)[-1]) for item in config.get("extra", [])]
        inputs.append(context.text_input(f"{name}.cfg", config_text(config)))
        return inputs

    def job(self, context: Context, cell: Cell) -> JobSpec:
        config, name = cell.config, stem(cell.config["module"])
        workers = int(config.get("workers", 1))
        heap = int(config.get("heap_mb", HEAP_MB))
        java = ["{tool:jre}/bin/java", "-XX:+UseParallelGC", f"-Xmx{heap}m"]
        # TLC unpacks its standard modules into the temporary directory.
        java += ["-Djava.io.tmpdir={job}/.tmp", "-cp"]
        # A fixed fingerprint and one worker by default give the same run on every host.
        tlc = ["{tool:tla2tools}/tla2tools.jar", "tlc2.TLC", "-tool", "-fp", "0", "-metadir"]
        flags = [".states", "-workers", str(workers), "-config", f"{name}.cfg"]
        if "simulate" in config:
            flags += ["-simulate", f"num={config['simulate']}", "-seed", str(config["seed"])]
        return JobSpec(
            engine=self.name,
            inputs=self.prepared(context, cell),
            tools=["jre", "tla2tools"],
            tool_versions={key: toolchains.version(key) for key in ("jre", "tla2tools")},
            steps=[Step(argv=[*java, *tlc, *flags, f"{name}.tla"])],
            limits=Limits(
                wall_s=int(config.get("wall_s", 600)), cpus=workers, memory_mb=heap + 512
            ),
        )

    def others(self, context: Context, cell: Cell) -> dict[str, JobSpec]:
        config, name = cell.config, stem(cell.config["module"])
        # A random run visits other states than TLC, so there is nothing to compare.
        if "simulate" in config:
            return {}
        workers = int(config.get("workers", 1))
        heap = int(config.get("heap_mb", HEAP_MB))
        # everystate keeps all states in memory and has no limit of its own. The limit of the shell
        # ends it before the host has no memory left. macOS does not have that limit.
        memory = 2 * heap + 2048
        limit = f'ulimit -v {memory * 1024} 2>/dev/null; exec "$0" "$@"'
        command = ["sh", "-c", limit, "{tool:everystate}/everystate", "-tool"]
        flags = ["-workers", str(workers), "-config", f"{name}.cfg", f"{name}.tla"]
        spec = JobSpec(
            engine=self.name,
            inputs=self.prepared(context, cell),
            tools=["everystate"],
            tool_versions={"everystate": toolchains.version("everystate")},
            needs=["linux"] if heap > 2 * HEAP_MB else [],
            steps=[Step(argv=[*command, *flags])],
            limits=Limits(wall_s=int(config.get("wall_s", 600)), cpus=workers, memory_mb=memory),
        )
        return {"everystate": spec}

    def interpret(self, context: Context, cell: Cell, result: Result) -> Outcome:
        early = unfinished(result)
        if early:
            return early
        # Both checkers write the same messages.
        checker = "everystate" if "everystate" in result.tools else "TLC"
        text = context.read(result, "step0.stdout")
        invariants = cell.config.get("invariants", [])
        properties = cell.config.get("properties", [])
        deadlock = self.name == "trace" or cell.config.get("deadlock")
        if not (invariants or properties or deadlock):
            return Outcome(verdict="inconclusive", summary="The model has no property to check.")
        if "... truncated by badstate ..." in text:
            return Outcome(
                verdict="inconclusive", summary=f"The output of {checker} was cut short."
            )
        parsed = MESSAGE.findall(text)
        messages = [(code, body) for code, _, body in parsed]
        bodies = dict(messages)
        stats: dict[str, Any] = {}
        # Only the final report has the totals. Progress reports are not evidence of completion.
        totals = re.fullmatch(
            r"(\d+) states generated, (\d+) distinct states found, (\d+) states left on queue\.",
            bodies.get(STATS, "").strip(),
        )
        if totals:
            stats = {"states": int(totals[1]), "distinct": int(totals[2])}
        depth = re.search(
            r"depth of the complete state graph search is (\d+)", bodies.get(DEPTH, "")
        )
        if depth:
            stats["depth"] = int(depth.group(1))
        failures = [code for code, _ in messages if code in VIOLATIONS]
        exit_code = result.steps[0].exit
        if len(failures) == 1 and SUCCESS not in bodies:
            code = failures[0]
            violated = ""
            if code == DEADLOCK and deadlock:
                violated = "Deadlock"
            elif code == TEMPORAL and properties:
                violated = "Liveness"
            elif code in (INVARIANT, INITIAL_INVARIANT, ACTION_PROPERTY):
                found = re.search(r"(?:Invariant|property) (\S+) is violated", bodies[code])
                if found and found[1] in [*invariants, *properties]:
                    violated = found[1]
            if code == INITIAL_INVARIANT:
                state = bodies[code].partition("\n")[2]
                messages = [(STATE, "1: <Initial predicate>\n" + state)]
            trace = build_trace(messages, cell.check.narrate)
            if (
                violated
                and trace
                and exit_code == VIOLATIONS[code]
                and (code != TEMPORAL or 1 <= (trace.loop_to or 0) <= len(trace.steps))
            ):
                trace.violated = violated
                return Outcome(
                    verdict="refuted",
                    strength="sampled" if "simulate" in cell.config else "bounded",
                    summary=f"{checker} found a violation of {violated} after {len(trace.steps) - 1} steps.",
                    stats=stats,
                    trace=trace,
                )
        if SUCCESS in bodies and stats.get("distinct") == 0:
            return Outcome(
                verdict="inconclusive",
                summary="No state satisfies the start of the model, so the model says nothing.",
                stats=stats,
                detail="Look at Init, at the constants, and at the constraints.",
            )
        if (
            sum(code == SUCCESS for code, _ in messages) == 1
            and sum(code == STATS for code, _ in messages) == 1
            and all(level not in ("1", "2") for _, level, _ in parsed)
            and exit_code == 0
            and not failures
            and "simulate" not in cell.config
            and totals
            and int(totals[3]) == 0
            and 0 < stats["distinct"] <= stats["states"]
        ):
            return Outcome(
                verdict="holds",
                strength="bounded",
                summary=f"{checker} explored all {stats['distinct']} states in the bounds.",
                stats=stats,
            )
        # SANY writes parse errors between the messages, so remove the markers and keep all text.
        plain = re.sub(r"@!@!@.*?@!@!@\n?", "", text)
        tail = plain[-2500:] + context.read(result, "step0.stderr")[-500:]
        return Outcome(
            verdict="inconclusive",
            summary=f"{checker} did not finish the search.",
            stats=stats,
            detail=tail[-3000:],
        )
