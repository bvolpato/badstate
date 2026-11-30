# Engines

An engine turns a check into jobs and turns results into verdicts. The contract is `Engine` in [base.py](../src/badstate/engines/base.py): `cells`, `refuse`, `job`, `others`, and `interpret`.

A check makes one cell per point of its `matrix`, and one cell per control. Each cell is one job. `safe_when` marks the points of a matrix that must hold. Every other point must be refuted.

## TLA+ (`tlc`)

TLC explores every state within the bounds. The result is `bounded`.

To make a counterexample readable, give the model a variable `act`, a record with `name`, `actor`, and other values. A `from` value names an earlier step whose effect this step observes. Use `view` to keep `act` out of the state. In the claim, `narrate` has one sentence per action, with values such as `{act.val}`.

Distribution: each matrix point and each control is one job. Split a large model with a matrix over its constants.

`chart` names one or two variables. `badstate chart` then runs the same question again, lets TLC write the graph of all states, and joins the states with the same values of these variables. The result is in `charts/` with the ID of the job that it shows. A chart is a picture. It is not part of a job, of a review, or of a verdict.

### A second checker (experimental)

[everystate](https://github.com/mattzcarey/everystate) is a checker for TLA+ in Rust. It reads the same files as TLC and writes the same messages, so it can check every TLA+ model and every trace. It is young and its support here is experimental. It runs only if you ask for it.

```sh
badstate check --backend everystate CLAIM-ID   # only everystate
badstate check --backend all CLAIM-ID          # TLC and everystate
badstate compare                               # where they disagree
badstate compare --binary ./everystate         # a local build against the recorded verdicts
```

TLC makes the verdict. everystate can contradict it, and cannot make one or confirm one. A different verdict is a `conflict`. A different number of states in a complete search is also a `conflict`: one search has a fault, or the two read the model differently. If the difference is in everystate, delete its attempt from the ledger.

`--binary` runs on this machine in the sandbox of the worker, and writes nothing to the ledger. Use it to find faults in a new version of everystate.

everystate keeps all states in memory. On Linux, the job has a memory limit. A model with a large heap runs only there.

everystate follows TLC 1.8.0, and the pinned TLC is 1.7.4. `UNION A \cup B` without parentheses is an error in everystate, so the result is `inconclusive`. `TLCGet("level")` in a constraint stops everystate one level earlier, so the result is a `conflict`. Compare with TLC 1.8.0 before you report a fault.

A run with `simulate` has no second checker, because the two checkers choose other random paths.

## Lean (`lean`)

The specification is one file with definitions and statements. Each statement is a `Prop` with a name. Each proof is its own file. A theorem takes the statements that it uses as hypotheses:

```lean
theorem correct (found : FoundIsRight) (miss : MissMeansAbsent) : Correct := ...
```

Distribution: each obligation is one job. A host can check a proof before the proofs that it uses exist. The assembly job joins all proofs and proves each statement without hypotheses.

A proof cannot change a statement, because the specification is another file. Readers read only the specification.

Judges for each proof:

1. A gate rejects `sorry`, new axioms, `native_decide`, new syntax, and commands.
2. The Lean elaborator checks the file. An audit compares the type of the theorem with the statement by name, and lists axioms.
3. `leanchecker` replays the module through the Lean kernel.
4. nanoda, an independent kernel in Rust, checks the exported proof.

Only `propext`, `Classical.choice`, and `Quot.sound` are allowed.

`badstate prove` sends many candidate proofs of one obligation to all hosts. Candidates come from a list of tactics, from files, or from a configured agent.

An obligation with `control: true` proves that a wrong program or a missing condition breaks the statement.

## Z3 (`smt`)

The file states the negation of the claim. `unsat` means that the claim holds.

## Python (`python`)

A script checks real code and prints one line: `BADSTATE {"verdict": ..., "strength": ..., "summary": ...}`. A script can also print `steps` for the trace viewer. `tools` adds pinned programs, such as a released binary, Go, or Node.

`pinned` gives the script the pinned source, and `slice` gives it single files. A `patch` in a control edits them. So a script can build and test a program in any of these languages, and a control can remove a guard from the real code. `badstate guide python` has an example.

`modules` downloads the Go modules that some packages need. The step is `go list`, which runs no code of a package, and Go checks each module against `go.sum`. Then the harness builds and runs without a network. `overlay` adds files of the system to the source, such as a test inside a package.

`jdk` is a pinned tool for Java. A system pins released jars in its `tools.toml`.

`exhibits` are tables, code, and charts of states for the page of the claim. They illustrate a run. A harness whose exhibits badstate cannot read gives no verdict.

## Rust (`cargo`)

The crate is in the system, or the engine takes files from the pinned source with `slice`. A `patch` in a control edits the sliced source. `slice.commit` in a control selects an older version. The build runs without a network after a locked fetch. Loom harnesses use this engine.

## Traces (`trace`)

A log of the real program becomes a TLA+ module. The trace module applies one event per step, with the same rules as the protocol model. TLC reports the first event that the rules forbid. everystate can check the same trace.

## Not here yet

Apalache, Kani, GenMC, Porcupine, Elle, and Specular have no engine yet.
