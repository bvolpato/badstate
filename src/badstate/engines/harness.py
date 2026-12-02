"""Checks that run real code: Python scripts and Rust programs.

A harness prints one line: `BADSTATE {"verdict": ..., "strength": ..., "cases": ...}`. A refuted
verdict also has `counterexample`, and can have `steps` for the trace viewer. Each step has
`action`, `actor`, `text`, and `state`. Each verdict can have `exhibits`: tables, code, and charts.
"""

import json
import subprocess
from pathlib import Path
from typing import Any

from .. import toolchains
from ..canon import digest, sha256
from ..ledger import LedgerError
from ..paths import data_dir
from ..protocol import JobInput, JobSpec, Limits, Result, Step
from ..records import Attempt, Outcome, Trace, TraceStep
from .base import Cell, Context, Engine, unfinished


def unique_fields(items: list[tuple[str, Any]]) -> dict[str, Any]:
    fields = dict(items)
    if len(fields) != len(items):
        raise ValueError("The report contains a repeated field.")
    return fields


def report(context: Context, result: Result, steps: int = 1) -> Outcome:
    early = unfinished(result, steps)
    if early:
        if result.steps:
            early.detail = context.read(result, f"step{len(result.steps) - 1}.stderr")[-3000:]
        return early
    last = len(result.steps) - 1
    text = context.read(result, f"step{last}.stdout")
    errors = context.read(result, f"step{last}.stderr")
    rows = [line for line in text.splitlines() if line.startswith("BADSTATE ")]
    if (
        len(rows) != 1
        or any(step.exit for step in result.steps)
        or "... truncated by badstate ..." in text
    ):
        return Outcome(
            verdict="inconclusive",
            summary="The harness gave no verdict.",
            detail=(text[-1500:] + errors[-1500:]),
        )
    try:
        data = json.loads(rows[0].removeprefix("BADSTATE "), object_pairs_hook=unique_fields)
        # Reject NaN and infinities, which cannot be recorded as JSON numbers.
        json.dumps(data, allow_nan=False)
        return reported(data)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        return Outcome(
            verdict="inconclusive",
            summary="The harness printed a verdict that badstate cannot read.",
            detail=f"{type(error).__name__}: {error}\n{rows[0][:1500]}",
        )


def evidence_error(outcome: Outcome) -> str:
    """Apply the same evidence rules to new reports and saved harness outcomes."""
    if outcome.verdict == "inconclusive":
        return ""
    if outcome.strength not in ("sampled", "bounded"):
        return "A harness can only report sampled or bounded evidence."
    counts = [outcome.stats[key] for key in ("cases", "executions") if key in outcome.stats]
    if any(type(count) is not int or count < 0 for count in counts):
        return "Case counts must be nonnegative integers."
    if outcome.verdict == "holds" and (not counts or min(counts) == 0):
        return "Report how many cases or executions the harness checked."
    steps = outcome.trace.steps if outcome.trace else []
    if any(not step.action.strip() for step in steps):
        return "Each step needs an action."
    if outcome.verdict == "refuted" and not (outcome.counterexample or steps):
        return "A refutation needs a counterexample or a trace."
    return ""


def checked_attempt(item: Attempt) -> Attempt:
    """Show insufficient evidence as inconclusive without changing the saved record."""
    if error := evidence_error(item.outcome):
        outcome = Outcome(verdict="inconclusive", summary=error)
        return item.model_copy(update={"outcome": outcome})
    return item


def reported(data: dict[str, Any]) -> Outcome:
    """The line of a harness as an outcome."""
    verdict = data["verdict"]
    trace = None
    if data.get("steps"):
        previous: dict[str, Any] = {}
        steps = []
        for index, item in enumerate(data["steps"], start=1):
            state = item.get("state", {})
            changed = [key for key, value in state.items() if previous.get(key) != value]
            steps.append(
                TraceStep(
                    index=index,
                    action=item["action"],
                    actor=item.get("actor", ""),
                    text=item.get("text", ""),
                    state=state,
                    changed=changed if index > 1 else [],
                )
            )
            previous = state
        actors = list(dict.fromkeys(step.actor for step in steps if step.actor))
        trace = Trace(steps=steps, actors=actors, violated=data.get("violated", ""))
    outcome = Outcome(
        verdict=verdict,
        strength=None if verdict == "inconclusive" else data["strength"],
        summary=data["summary"],
        stats={key: data[key] for key in ("cases", "seed", "executions") if key in data},
        counterexample=data.get("counterexample"),
        exhibits=data.get("exhibits"),
        trace=trace,
    )
    if error := evidence_error(outcome):
        raise ValueError(error)
    return outcome


def arguments(config: dict[str, Any]) -> list[str]:
    # A control can remove a constant with `null`.
    constants = config.get("constants", {})
    extra = [f"--{key}={value}" for key, value in constants.items() if value is not None]
    return [str(item) for item in config.get("args", [])] + extra


class PythonEngine(Engine):
    """Config: `script`, `extra` files, `args`, `constants` (become `--key=value`), and `tools`.

    A harness receives the home of each tool as `--NAME=PATH`.

    `pinned` (true, or a list of paths) unpacks the pinned source, and `slice` copies and patches
    named files of it. The harness receives their directory as `--source=PATH`. A harness can build
    and drive a program in any language whose compiler is a tool. `overlay` adds files of the system
    to the source, such as a test of a package.

    `modules` fetches the Go modules that `packages` need, and checks each against `go.sum`. The
    harness then receives `--cache=PATH`, and it builds without a network.
    """

    name = "python"

    def job(self, context: Context, cell: Cell) -> JobSpec:
        config = cell.config
        names = [config["script"], *config.get("extra", [])]
        script = config["script"].rsplit("/", 1)[-1]
        tools = ["python", *config.get("tools", [])]
        homes = [f"--{name}={{tool:{name}}}" for name in config.get("tools", [])]
        inputs = [context.input(name, name.rsplit("/", 1)[-1]) for name in names]
        source = source_inputs(context, config)
        source += [
            context.input(name, f"src/{target}")
            for target, name in config.get("overlay", {}).items()
        ]
        if source:
            inputs += source
            homes.append("--source={job}/src")
        steps, cache = [], None
        modules = config.get("modules")
        if modules:
            steps.append(fetch_modules(modules))
            pinned = context.system.system.source
            cache = "go-" + digest([pinned.repo, pinned.commit, toolchains.version("go")])
            homes.append("--cache={cache}")
        # A job from before these settings keeps its ID.
        limits = {key: int(config[key]) for key in ("cpus", "memory_mb") if key in config}
        return JobSpec(
            engine="python",
            inputs=inputs,
            tools=tools,
            tool_versions={name: toolchains.version(name) for name in tools},
            needs=config.get("needs", []),
            steps=[
                *steps,
                Step(
                    argv=["{tool:python}/bin/python3", script, *arguments(config), *homes],
                    env={"PYTHONHASHSEED": "0"},
                ),
            ],
            limits=Limits(wall_s=int(config.get("wall_s", 600)), **limits),
            cache=cache,
        )

    def interpret(self, context: Context, cell: Cell, result: Result) -> Outcome:
        return report(context, result, 2 if cell.config.get("modules") else 1)


def fetch_modules(modules: dict[str, Any]) -> Step:
    """Download what some Go packages need. `go list` reads packages, and runs none of their code."""
    return Step(
        argv=[
            *("{tool:go}/bin/go", "-C", f"src/{modules.get('dir', '.')}", "list", "-deps", "-test"),
            *(["-tags", modules["tags"]] if modules.get("tags") else []),
            *modules["packages"],
        ],
        env={
            "GOMODCACHE": "{cache}/mod",
            "GOCACHE": "{cache}/build",
            "GOPATH": "{cache}/path",
            "GOENV": "off",
            "GOFLAGS": "-mod=readonly -modcacherw",
            "GOPROXY": "https://proxy.golang.org",
            "GOTOOLCHAIN": "local",
            "GOWORK": "off",
            "CGO_ENABLED": "0",
            **modules.get("env", {}),
        },
        net="host",
        timeout_s=1800,
    )


COPY = 'for try in 1 2 3 4 5 6 7 8 9; do cp "$1" program && exit 0; sleep 0.3; done; exit 1'


class CargoEngine(Engine):
    """Build a Rust program once per source digest, and run it without a network.

    Config: `crate` (a directory of the system) or `pinned: true` (the pinned source of the
    system), `overlay` (files to add to the source), `target` (`bin:NAME` or `example:NAME`),
    `features`, `args`, `constants`, `rustflags`, and `wall_s`.

    `commit` selects another commit of the pinned source, such as a fix. `env` adds settings to the
    build. `driver` has a Python `script` that drives the program, and the `option` that receives the
    directory of the program.
    """

    name = "cargo"

    def job(self, context: Context, cell: Cell) -> JobSpec:
        config = cell.config
        inputs = []
        if config.get("pinned"):
            inputs.append(pinned_input(context, config))
        else:
            base = context.system.file(config["crate"])
            for path in sorted(base.rglob("*")):
                name = path.relative_to(base).as_posix()
                if path.is_file() and not name.startswith("target/"):
                    inputs.append(context.input(f"{config['crate']}/{name}", f"src/{name}"))
        for target, name in config.get("overlay", {}).items():
            inputs.append(context.input(name, f"src/{target}"))
        for target, text in sliced_files(context, config).items():
            inputs.append(context.text_input(f"src/{target}", text))
        kind, _, name = config["target"].partition(":")
        cargo = ["{tool:rust}/bin/cargo"]
        env = {
            "PATH": "{tool:rust}/bin:/usr/bin:/bin",
            "CARGO_HOME": "{cache}/cargo",
            "CARGO_TARGET_DIR": "{cache}/target",
            "RUSTFLAGS": config.get("rustflags", ""),
            "CARGO_TERM_COLOR": "never",
            "CARGO_NET_RETRY": "5",
            **config.get("env", {}),
        }
        features = []
        if not config.get("default_features", True):
            features.append("--no-default-features")
        if config.get("features"):
            features += ["--features", ",".join(config["features"])]
        manifest = ["--manifest-path", "src/Cargo.toml"]
        build = [*cargo, "build", "--release", "--offline", "--locked", *manifest, *features]
        folder = "release/examples" if kind == "example" else "release"
        # The cache key has every build input, so that a cached binary always matches its source.
        build_inputs = {
            "inputs": [item.model_dump() for item in inputs],
            "features": features,
            "rustflags": env["RUSTFLAGS"],
            "target": config["target"],
            "rust": toolchains.version("rust"),
        }
        if config.get("env"):
            build_inputs["env"] = config["env"]
        cache = digest(build_inputs)
        tools = ["rust"]
        last = [Step(argv=["{job}/program", *arguments(config)])]
        driver = config.get("driver")
        if driver:
            script = driver["script"].rsplit("/", 1)[-1]
            inputs.append(context.input(driver["script"], script))
            tools.append("python")
            move = f"mkdir bin && mv program bin/{name}"
            last = [
                Step(argv=["sh", "-c", move]),
                Step(
                    argv=[
                        "{tool:python}/bin/python3",
                        script,
                        *arguments(config),
                        f"--{driver['option']}={{job}}/bin",
                    ],
                    env={"PYTHONHASHSEED": "0"},
                ),
            ]
        return JobSpec(
            engine="cargo",
            inputs=inputs,
            tools=tools,
            tool_versions={tool: toolchains.version(tool) for tool in tools},
            needs=["cc"],
            steps=[
                # Fetching checks each crate against Cargo.lock. It does not run crate code.
                Step(
                    argv=[*cargo, "fetch", "--locked", *manifest],
                    env=env,
                    net="host",
                    timeout_s=900,
                ),
                Step(argv=[*build, f"--{kind}", name], env=env, timeout_s=2400),
                # Cargo replaces the binary in each build, also when nothing changed. A job that shares
                # the cache can miss it for a moment, so each job runs its own copy.
                Step(argv=["sh", "-c", COPY, "copy", f"{{cache}}/target/{folder}/{name}"]),
                *last,
            ],
            limits=Limits(
                wall_s=int(config.get("wall_s", 900)),
                cpus=int(config.get("cpus", 1)),
                memory_mb=8192,
            ),
            cache=f"cargo-{cache}",
        )

    def interpret(self, context: Context, cell: Cell, result: Result) -> Outcome:
        return report(context, result, 5 if cell.config.get("driver") else 4)


def pinned_input(context: Context, config: dict[str, Any]) -> JobInput:
    paths = config["pinned"] if isinstance(config["pinned"], list) else []
    commit = config.get("commit", "")
    source = context.system.system.source
    key = digest([source.repo, commit or source.commit, paths or source.include])
    sha = context.blobs.named(key)
    if not sha:
        if context.offline:
            raise LedgerError("The pinned source archive is missing.")
        sha = context.blobs.put(pinned_archive(context, commit, paths))
        context.blobs.name(key, sha)
    return JobInput(path="src", sha256=sha, unpack=True)


def source_inputs(context: Context, config: dict[str, Any]) -> list[JobInput]:
    """The pinned source, and the files of a slice on top of it."""
    found = [pinned_input(context, config)] if config.get("pinned") else []
    for target, text in sliced_files(context, config).items():
        found.append(context.text_input(f"src/{target}", text))
    return found


def sliced_files(context: Context, config: dict[str, Any]) -> dict[str, str]:
    """Copy named files from the pinned source, without the rest of the project.

    `slice` has `files` (target to source path), an optional `commit`, and optional `patch` edits
    for a control. A patch that matches nothing is an error, so that a control cannot do nothing.
    """
    settings = config.get("slice")
    if not settings:
        return {}
    source = context.system.system.source
    commit = settings.get("commit", source.commit)
    git = (
        ["git", "--no-lazy-fetch", "-C", str(mirror_path(source.repo))]
        if context.offline
        else mirror(source.repo, commit)
    )
    found = {}
    for target, path in settings["files"].items():
        shown = subprocess.run([*git, "show", f"{commit}:{path}"], capture_output=True)
        if shown.returncode != 0:
            raise LedgerError(f"{path}: not in the source at {commit[:12]}")
        found[target] = shown.stdout.decode()
    for edit in settings.get("patch", []):
        text = found.get(edit["file"], "")
        if (count := text.count(edit["find"])) != 1:
            raise LedgerError(
                f"{edit['file']}: the patch must match exactly one place, and matches {count}: "
                f"{edit['find'].strip()[:60]!r}"
            )
        found[edit["file"]] = text.replace(edit["find"], edit["replace"])
    return found


def pinned_archive(context: Context, commit: str = "", paths: list[str] | None = None) -> bytes:
    """The pinned source as a tar file."""
    source = context.system.system.source
    commit = commit or source.commit
    git = mirror(source.repo, commit)
    archive = [*git, "archive", "--format=tar", commit, "--", *(paths or source.include)]
    done = subprocess.run(archive, capture_output=True)
    if done.returncode != 0:
        raise LedgerError(f"the source: {done.stderr.decode(errors='replace').strip()[-300:]}")
    return done.stdout


# A folder of this machine has no address. Its name stands for it, and the mirror has its content.
FOLDER = "folder:"


def mirror_path(repo: str) -> Path:
    return data_dir() / "mirrors" / sha256(repo.encode())[:16]


def mirror(repo: str, commit: str) -> list[str]:
    """A git command in a local bare mirror that has the commit."""
    path = mirror_path(repo)
    git = ["git", "-C", str(path)]
    if not path.exists():
        if repo.startswith(FOLDER) or not repo:
            raise LedgerError(f"{repo or 'the source'}: not on this machine. Run `badstate start`.")
        subprocess.run(["git", "clone", "-q", "--bare", "--", repo, str(path)], check=True)
    if subprocess.run([*git, "cat-file", "-e", commit], capture_output=True).returncode != 0:
        if repo.startswith(FOLDER):
            raise LedgerError(f"{repo}: version {commit[:12]} is not on this machine")
        subprocess.run([*git, "fetch", "-q", "origin", commit], check=True)
    return git
