# Evidence

## A verdict has three parts

| Part | Values |
| --- | --- |
| Verdict | `holds`, `refuted`, `open`, `partial`, `vacuous`, `conflict`, `dead` |
| Strength | `sampled`: some inputs. `bounded`: every case in the bounds. `proved`: every case |
| Subject | `model`, `validated-model`, or `code` |

The parts stay separate. A theorem applies to the definitions in its proof. A **finding** is a counterexample in a check classified as code. Inspect the source revision, instrumentation and stand-ins before attributing it to a released program. A project can allow the behavior that refutes a hypothesis.

A model is `validated-model` while a current trace check supports it. The trace check needs complete evidence and compares the recorded events of the real program with the rules of the model. Behavior that the log omits remains untested.

## Who decides

Only an engine writes a verdict. A worker reports exit codes and files. An agent writes sentences, models, and proofs, and cannot write an attempt.

An engine returns `inconclusive` unless the output of the checker proves another verdict.

## Controls

A control is a run with a known answer. A passing main run needs a control that fails. A known failing main run needs a control that passes. A control that gives the wrong answer makes the check `vacuous`. Missing evidence keeps the result a draft.

If several rules can fail, add `violated` to a negative control. Every conclusive control trace must name that exact violation. A different failure or a missing trace cannot satisfy the control.

```yaml
controls:
  - id: forget
    title: The worker forgets the last item
    expect: refuted
    violated: NoLostItems
    set: {constants: {Forget: true}}
```

Good controls are historical: the code before a fix that users needed.

## Stale results

A job has a digest over its inputs, tools, and settings. An attempt counts only if its job is the job that the current files produce. An edit to a model, a proof, a harness, or a setting makes old attempts stale. `badstate prune --apply` deletes them.

## Confirmation

`--confirm 2` runs each job on two hosts. If runs disagree, even on the same host, the case has a `conflict` and no confirmations. Timing, run conditions or the checker itself can explain the difference. The report shows the competing outcomes and selects a counterexample when one exists. `prune` keeps the conflicting records.

To defer a claim, run `badstate steer ID park`. Bulk checks, status, rechecks, the driver and the evidence board skip it. The offline report omits its detail page. The records remain in the ledger and still count for publication decisions. An explicit claim ID can still select it. Use `badstate steer ID clear` to include it again.

Two hosts run the same checker, so a fault of the checker can be in both results. Another checker of the same model can show such a fault. It can make a `conflict`, and it does not count as a host. See [a second checker](ENGINES.md#a-second-checker-experimental).

## Readers

A checker cannot tell whether a formal statement means what the sentence says. A reader who did not write the statement compares them. A review pins the sentence, the settings, and the formal files. It becomes stale when one of them changes.

## Refuted claims

A false claim with a clear counterexample is a result. It stays in the ledger with `expect: refuted`, so that a later change that makes it true is a surprise and shows in `badstate next`.

## Inspect the evidence

| Command | What it checks |
| --- | --- |
| `badstate status --strict --json` | Current verdicts, controls, confirmations, readings and scope. It exits with an error for gaps, a stale assessment or no active claims. An expected refutation can pass this check. |
| `badstate recheck ID` | The current interpreter reads the original local worker outputs and compares their checksums, job metadata and results with the ledger. It starts no jobs. |
| `badstate check ID --try --confirm 2` | Run the checks again on two trusted hosts without adding attempts to the ledger. Review the outcomes. |
| `badstate verify .` | Check a published results repository against its archived records and file digests. |

These checks cannot tell whether an oracle expresses a real contract. Host aliases and reader names come from the operator. Configure distinct machines and use a reader who did not write the check.

## Interpret the contract

Use `badstate assess ID --kind conditional --reason "The caller must enable the optional rule."` to record a private judgment. Name the expected behavior, the observation and any condition that changes its interpretation.

| Kind | Meaning |
| --- | --- |
| `bug` | A likely contract violation with a witnessed code failure and complete evidence. External code needs the declared source or recorded tool versions that match the system's release pins. Use `recheck` to compare the archive checksums with worker records. The reader must verify the product, version, reachability and any stand-ins. |
| `conditional` | A refutation depends on a specific setup or an uncertain contract. |
| `expected` | The project permits the observed behavior or the failing example is intentional. |
| `unresolved` | The available evidence cannot settle the interpretation. |
| `supported` | All checks hold within their individual scopes. |

An assessment cannot change a verdict, grant approval or lift an embargo. It becomes stale when the claim, explanation, review or current evidence changes. Published results omit private assessments. A later public scope note identifies the original release by its digest and leaves the archived evidence intact.
