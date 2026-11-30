# Engine `python`: run the real code, in any language

Use it to reproduce a counterexample on the pinned source, and to search for one: random runs, every order of a few steps, or a comparison with a simple reference. Then `subject` is `code`.

Config: `script`, `extra` (more files), `constants` (become `--name=value`), `args`, `tools` (`go`, `node`, `rust`, `z3`, `jre`), `needs` (`cc` for a C compiler, `linux`), `wall_s` (default 600), and the source:

- `pinned: true` unpacks the whole source. `pinned: [src/cache, go.mod]` unpacks these paths.
- `slice: {files: {TARGET: PATH}}` copies single files. `slice.patch` edits them, so that a control can remove a guard from the real code. `slice.commit` takes them from an older commit.
- Both can be used. The slice goes on top. Paths of `TARGET` are under the directory of the source.

The script has Python 3.13 and only its standard library. It runs in an empty directory, without a network. It receives `--source=DIR` if it uses the source, and `--go=DIR` for the tool `go`. It prints exactly one line that starts with `BADSTATE `, and exits with 0:

```
BADSTATE {"verdict": "holds", "strength": "sampled", "summary": "No fault in 2000 runs.", "cases": 2000}
```

`verdict` is `holds`, `refuted`, or `inconclusive`. `strength` is `sampled` for random runs, and `bounded` only if every case within the bounds ran. A refuted run adds `counterexample` (a mapping), and can add `steps`: each has `action`, `actor`, `text`, and `state`.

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
        [str(work.resolve() / "main"), options.rounds], capture_output=True, text=True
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
- A package with other dependencies does not build without a network. Slice the files that the claim is about, and replace what they import by a small stand-in. Say so in `assumptions`.
