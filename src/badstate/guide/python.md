# Engine `python`: run the real code, in any language

Use it to reproduce a counterexample on the pinned source, and to search for one: random runs, every order of a few steps, or a comparison with a simple reference. Then `subject` is `code`.

Config: `script`, `extra` (more files), `constants` (become `--name=value`), `args`, `tools` (`go`, `node`, `rust`, `z3`, `jre`, `jdk`), `needs` (`cc` for a C compiler, `linux`), `wall_s` (default 600), and the source:

- `pinned: true` unpacks the whole source. `pinned: [src/cache, go.mod]` unpacks these paths.
- `slice: {files: {TARGET: PATH}}` copies single files. `slice.patch` edits them, so that a control can remove a guard from the real code. `slice.commit` takes them from an older commit.
- Both can be used. The slice goes on top. Paths of `TARGET` are under the directory of the source.

The script has Python 3.13 and only its standard library. It runs in an empty directory, without a network. It receives `--source=DIR` if it uses the source, and `--go=DIR` for the tool `go`. It prints exactly one line that starts with `BADSTATE `, and exits with 0:

```
BADSTATE {"verdict": "holds", "strength": "sampled", "summary": "No fault in 2000 runs.", "cases": 2000}
```

Use `sampled` for random runs. Use `bounded` only for a search that covers every case within the stated bounds or stops at a counterexample. A harness cannot report `proved`.

- For `holds`, report the positive number of cases you actually checked in `cases` or `executions`. Do not count skipped inputs.
- For `refuted`, include a nonempty `counterexample` mapping or a trace in `steps`. Record the failing input and the expected and observed results. A step has an `action` and can include `actor`, `text`, and `state`.
- For `inconclusive`, explain what prevented the check in `summary`.

If your script runs a test program, wait for it to exit. Forward its report only if it exits successfully and prints exactly one result. A crash after printing the result invalidates the run. If the property concerns a crash, your harness must check the expected failure itself and report what happened.

Add `exhibits` to show a person what happened. They are the pictures on the page of the problem:

```
{"kind": "table", "title": "What the query returns", "side": "actual", "columns": ["id", "total"], "rows": [[1, null]], "wrong": [[0, 1]]}
{"kind": "code", "title": "The query", "language": "sql", "text": "SELECT ...", "marks": [2]}
{"kind": "states", "title": "Every change of state that the code accepts", "nodes": [{"id": "run", "title": "Running", "tone": "start"}], "edges": [{"from": "run", "to": "done", "label": "finish", "tone": "bad"}]}
```

`side` is `expected` or `actual`, and puts two exhibits next to each other. A node has the tone `plain`, `start`, `good`, `bad`, or `muted`. Build a chart from what the real code did in the run, not from what you believe. Keep a chart below 40 nodes and a table below 20 rows.

- Print `inconclusive` if the program did not build, or if a case did not run. Never print `holds` in that case.
- Make it deterministic: a fixed seed in `constants`.
- Show in a control that the harness sees the fault: patch the guard away, or use the version before a fix.

A harness for Go. It tests the real package through its public functions, without a network:

```python
import argparse, json, os, pathlib, subprocess

options = argparse.ArgumentParser()
for name in ("source", "go", "rounds"):
    options.add_argument(f"--{name}", required=True)
options = options.parse_args()

work = pathlib.Path("run")
work.mkdir()
(work / "main.go").write_text(pathlib.Path("counter_main.go").read_text())
(work / "go.mod").write_text(
    f"module run\n\ngo 1.21\n\nrequire example.com/counter v0.0.0\n\nreplace example.com/counter => {options.source}\n"
)
env = {
    **os.environ,
    "GOPROXY": "off",
    "GOFLAGS": "-mod=mod",
    "GOTOOLCHAIN": "local",
    "GONOSUMDB": "*",
    "GOCACHE": str(pathlib.Path("cache").resolve()),
    "GOPATH": str(pathlib.Path("path").resolve()),
}
build = subprocess.run(
    [f"{options.go}/bin/go", "build", "-o", "main", "."],
    cwd=work,
    env=env,
    capture_output=True,
    text=True,
)
if build.returncode != 0:
    report = {
        "verdict": "inconclusive",
        "strength": "sampled",
        "summary": "The program did not build: " + build.stderr[-600:],
    }
else:
    done = subprocess.run(
        [str(work.resolve() / "main"), options.rounds], capture_output=True, text=True, check=True
    )
    lost = json.loads(done.stdout)["lost"]
    report = {
        "verdict": "refuted" if lost else "holds",
        "strength": "sampled",
        "cases": int(options.rounds),
        "summary": f"{lost} of {options.rounds} rounds lost an update.",
    }
    if lost:
        report["counterexample"] = {"rounds that lost an update": lost}
print("BADSTATE " + json.dumps(report))
```

```yaml
    engine: python
    subject: code
    config:
      script: harness/counter.py
      extra: [harness/counter_main.go]
      tools: [go]
      pinned: true
      constants: {rounds: 200}
    controls:
      - id: no-lock
        title: "Without the lock, updates are lost"
        set:
          slice:
            files: {counter.go: counter.go}
            patch:
              - {file: counter.go, find: "\tc.mu.Lock()\n\tdefer c.mu.Unlock()\n\tc.n++", replace: "\tn := c.n\n\truntime.Gosched()\n\tc.n = n + 1"}
              - {file: counter.go, find: "import \"sync\"", replace: "import (\n\t\"runtime\"\n\t\"sync\"\n)"}
```

Each `find` must match exactly one place of the file.

- Python: `sys.path.insert(0, options.source)`, and import the module.
- JavaScript and TypeScript: run `{node}/bin/node file.mjs` with an import from the source. Node removes the types of TypeScript by itself.
- C and C++: `needs: [cc]`, and build with `cc`. `-fsanitize=address,undefined` helps.
- Rust with dependencies: use the engine `cargo`.
- Go with dependencies: see below.
- Java: the tool `jdk` has `bin/javac` and `bin/java`. Released jars are tools of the system: add each to `tools.toml` with `version`, and under `[NAME.any]` its `url`, `sha256`, `kind = "file"`, and `filename`. Then `tools: [jdk, NAME]` gives `--NAME=DIR`, and the jar is in that directory. Pin the source to the commit of that release.
- A package with other dependencies does not build without a network. Slice the files that the claim is about, and replace what they import by a small stand-in. Say so in `assumptions`.

## The real Go package, with its dependencies

`modules` downloads what some packages need, and checks it against `go.sum`. It runs no code. `overlay` adds a test of yours to the package, so it can call functions that are not exported. Prefer this over a copy of the code.

```yaml
    config:
      script: harness/gotest.py
      tools: [go]
      pinned: [go.mod, go.sum, service/queue, common]   # every directory of this module that the packages import
      modules: {packages: [./service/queue]}            # also: dir, tags, env
      overlay: {service/queue/zz_badstate_test.go: harness/queue_test.go}
      constants: {package: ./service/queue, run: TestBadstate}
      cpus: 4                # slots that the job takes. Building needs some
      memory_mb: 8192
      wall_s: 1800
```

The harness builds and runs the test without a network. The test prints the verdict itself:

```python
import argparse, json, os, subprocess

options = argparse.ArgumentParser()
for name in ("source", "go", "cache", "package", "run"):
    options.add_argument(f"--{name}", required=True)
options = options.parse_args()
env = {
    **os.environ,
    "GOMODCACHE": f"{options.cache}/mod",
    "GOCACHE": f"{options.cache}/build",
    "GOPATH": f"{options.cache}/path",
    "GOENV": "off",
    "GOFLAGS": "-mod=readonly -modcacherw",
    "GOPROXY": "off",
    "GOTOOLCHAIN": "local",
    "GOWORK": "off",
    "CGO_ENABLED": "0",
}
done = subprocess.run(
    [
        f"{options.go}/bin/go",
        "-C",
        options.source,
        "test",
        "-count=1",
        "-v",
        "-run",
        f"^{options.run}$",
        options.package,
    ],
    env=env,
    capture_output=True,
    text=True,
)
rows = [line for line in done.stdout.splitlines() if line.startswith("BADSTATE ")]
if done.returncode == 0 and len(rows) == 1:
    print(rows[0])
else:
    text = (done.stdout + done.stderr)[-1500:]
    print(
        "BADSTATE "
        + json.dumps(
            {"verdict": "inconclusive", "strength": "sampled", "summary": "No verdict: " + text}
        )
    )
```

The first run downloads and builds, which can take minutes. Later runs on the same host use the cache. `-race` needs a C compiler and `CGO_ENABLED=1`.

## Java with released jars

Each jar is a tool of the system, so it has a digest. The POM of a release names the jars and the versions that it needs. To repair the real code in a control, take the file with `slice`, patch it, compile it, and put it before the jars.

```python
import argparse, glob, json, subprocess

options, rest = argparse.ArgumentParser(), None
options.add_argument("--jdk", required=True)
options.add_argument("--source", default="")
options, rest = options.parse_known_args()
jars = [jar for item in rest for jar in glob.glob(item.partition("=")[2] + "/*.jar")]
classes = ":".join(["out", *jars])
patched = glob.glob(f"{options.source}/**/*.java", recursive=True) if options.source else []
build = subprocess.run(
    [
        f"{options.jdk}/bin/javac",
        "-proc:none",
        "-nowarn",
        "-cp",
        classes,
        "-d",
        "out",
        *patched,
        "Main.java",
    ],
    capture_output=True,
    text=True,
)
if build.returncode == 0:
    done = subprocess.run(
        [f"{options.jdk}/bin/java", "-Xmx1g", "-cp", classes, "Main"],
        capture_output=True,
        text=True,
    )
rows = (
    [line for line in done.stdout.splitlines() if line.startswith("BADSTATE ")]
    if build.returncode == 0 and done.returncode == 0
    else []
)
if len(rows) == 1:
    print(rows[0])
else:
    text = (build.stderr + (done.stdout + done.stderr if build.returncode == 0 else ""))[-1500:]
    print(
        "BADSTATE "
        + json.dumps(
            {"verdict": "inconclusive", "strength": "sampled", "summary": "No verdict: " + text}
        )
    )
```

To call a difference a fault, you need a judge that does not share code with the program: a small evaluator of your own, or another program such as SQLite, which Python has. If two judges disagree, give no verdict.
