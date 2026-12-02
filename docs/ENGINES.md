# Engines

An engine turns a check into jobs and turns results into verdicts. The contract is `Engine` in [base.py](../src/badstate/engines/base.py): `cells`, `refuse`, `job`, `others`, and `interpret`.

A check makes one cell per point of its `matrix`, and one cell per control. Each cell is one job. `safe_when` marks the points of a matrix that must hold. Every other point must be refuted.

## Check a saved result

In a private ledger, run `badstate recheck CLAIM-ID` to compare the current records with the original worker output. Omit the ID to check the whole ledger. This command rebuilds the jobs from local inputs and checks the saved tool digests, host, and output checksums. It applies the current parser to each conclusive result from the primary checker. It reports changes to the verdict, strength, or evidence, even if the job ID stayed the same.

This command starts no jobs. It needs the original local queue and saved output. It skips stale records and reports any case without a current conclusive result. An unchanged result still depends on the correctness of the harness or model. For a new execution, use `badstate check CLAIM-ID --force --confirm 2`. For a published results repository, use `badstate verify .`.

## TLA+ (`tlc`)

For a `bounded` result that holds, TLC must check a property, visit at least one state, and finish with no states left to explore. A counterexample includes the sequence of states. A liveness counterexample also shows where the sequence repeats. Simulation can find a counterexample, but it cannot establish that the property holds.

To make a counterexample readable, give the model a variable `act`, a record with `name`, `actor`, and other values. A `from` value names an earlier step whose effect this step observes. Use `view` to keep `act` out of the state. In the claim, `narrate` has one sentence per action, with values such as `{act.val}`.

Distribution: each matrix point and each control is one job. Split a large model with a matrix over its constants.

`chart` names one or two variables. `badstate chart` then runs the same question again, lets TLC write the graph of all states, and joins the states with the same values of these variables. The result is in `charts/` with the ID of the job that it shows. A chart is a picture. It is not part of a job, of a review, or of a verdict.

### A second checker (experimental)

[everystate](https://github.com/mattzcarey/everystate) is an experimental second checker for TLA+. It runs only if you ask for it. It accepts the same input files as TLC, but the two checkers do not support every feature in the same way.

```sh
badstate check --backend everystate CLAIM-ID   # only everystate
badstate check --backend all CLAIM-ID          # TLC and everystate
badstate compare                               # where they disagree
badstate compare --binary ./everystate         # a local build against the recorded verdicts
```

TLC determines the verdict. A run with everystate does not count as a second host. If the two verdicts differ, badstate reports a `conflict`. If both searches complete but visit different numbers of states, badstate also reports a `conflict`. Keep both results and investigate the difference before relying on either one.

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

The file states the negation of the claim. If Z3 returns `unsat`, the claim holds under the assumptions in the query. List scalar names in `show` so a `sat` answer includes a readable witness. Without that witness, badstate returns `inconclusive`. After `unsat`, Z3 can report that no model is available. Only this specific error is expected.

## Python (`python`)

A Python or Cargo harness must exit successfully and print exactly one `BADSTATE` report. For `holds`, it must report a positive number of cases or executions. For `refuted`, it must supply a counterexample or a trace. Its strength can be `sampled` or `bounded`. A reader must check that the stated bounds match the search and that the harness checks the intended property.

When a harness starts another test program, it must check that the child exits successfully before forwarding its report. Badstate sees only the exit status of the harness. `tools` adds pinned programs, such as a released binary, Go, or Node.

`pinned` gives the script the pinned source, and `slice` gives it single files. A `patch` in a control edits them. So a script can build and test a program in any of these languages, and a control can remove a guard from the real code. `badstate guide python` has an example.

`modules` downloads the Go modules that some packages need. The step is `go list`, which runs no code of a package, and Go checks each module against `go.sum`. Then the harness builds and runs without a network. `overlay` adds files of the system to the source, such as a test inside a package.

`jdk` is a pinned tool for Java. A system pins released jars in its `tools.toml`.

`exhibits` are tables, code, and charts of states for the page of the claim. They illustrate a run. A harness whose exhibits badstate cannot read gives no verdict.

## Rust (`cargo`)

The crate is in the system, or the engine takes files from the pinned source with `slice`. A `patch` in a control edits the sliced source. `slice.commit` in a control selects an older version. The build runs without a network after a locked fetch. Loom harnesses use this engine.

## Traces (`trace`)

A log of the real program becomes a TLA+ module. The trace module applies one event per step, using the rules of the protocol model. The search depth must account for the initial state and all events. A reader checks that the model actually consumes each event. A successful check supports only the recorded behavior. If a rule blocks the next event, badstate shows its position in the log. everystate can check the same trace.

## Not here yet

Apalache, Kani, GenMC, Porcupine, Elle, and Specular have no engine yet.
