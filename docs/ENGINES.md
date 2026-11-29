# Engines

An engine turns a check into jobs and turns results into verdicts. The contract is `Engine` in [base.py](../src/badstate/engines/base.py): `cells`, `refuse`, `job`, and `interpret`.

A check makes one cell per point of its `matrix`, and one cell per control. Each cell is one job. `safe_when` marks the points of a matrix that must hold. Every other point must be refuted.

## TLA+ (`tlc`)

TLC explores every state within the bounds. The result is `bounded`.

To make a counterexample readable, give the model a variable `act`, a record with `name`, `actor`, and other values. A `from` value names an earlier step whose effect this step observes. Use `view` to keep `act` out of the state. In the claim, `narrate` has one sentence per action, with values such as `{act.val}`.

Distribution: each matrix point and each control is one job. Split a large model with a matrix over its constants.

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

A script checks real code and prints one line: `BADSTATE {"verdict": ..., "strength": ..., "summary": ...}`. A script can also print `steps` for the trace viewer. `tools` adds pinned programs, such as a released binary.

## Rust (`cargo`)

The crate is in the system, or the engine takes files from the pinned source with `slice`. A `patch` in a control edits the sliced source. `slice.commit` in a control selects an older version. The build runs without a network after a locked fetch. Loom harnesses use this engine.

## Traces (`trace`)

A log of the real program becomes a TLA+ module. The trace module applies one event per step, with the same rules as the protocol model. TLC reports the first event that the rules forbid.

## Not here yet

Apalache, Kani, GenMC, Porcupine, Elle, and Specular have no engine yet.
