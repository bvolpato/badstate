# Evidence

## A verdict has three parts

| Part | Values |
| --- | --- |
| Verdict | `holds`, `refuted`, `open`, `partial`, `vacuous`, `conflict`, `dead` |
| Strength | `sampled`: some inputs. `bounded`: every case in the bounds. `proved`: every case |
| Subject | `model`, `validated-model`, or `code` |

The parts stay separate. A proof about a model is not a proof about code. A counterexample on a model becomes a **finding** only after it fails on the pinned code.

A model is `validated-model` while a trace check supports it. The trace check compares a log of the real program with the rules of the model.

## Who decides

Only an engine writes a verdict. A worker reports exit codes and files. An agent writes sentences, models, and proofs, and cannot write an attempt.

An engine returns `inconclusive` unless the output of the checker proves another verdict.

## Controls

A control is a run with a known answer. Most controls remove one rule and must fail. If a control passes, the check is `vacuous`: it cannot see the fault that the control contains. A claim does not hold until each control has its known answer.

Good controls are historical: the code before a fix that users needed.

## Stale results

A job has a digest over its inputs, tools, and settings. An attempt counts only if its job is the job that the current files produce. An edit to a model, a proof, a harness, or a setting makes old attempts stale. `badstate prune --apply` deletes them.

## Confirmation

`--confirm 2` runs each job on two hosts. Two hosts that disagree are a `conflict`, which is a fault in the tools. Two results from one host count as one.

Two hosts run the same checker, so a fault of the checker can be in both results. Another checker of the same model can show such a fault. It can make a `conflict`, and it does not count as a host. See [a second checker](ENGINES.md#a-second-checker-experimental).

## Readers

A checker cannot tell whether a formal statement means what the sentence says. A reader who did not write the statement compares them. A review pins the sentence, the settings, and the formal files. It becomes stale when one of them changes.

## Refuted claims

A false claim with a clear counterexample is a result. It stays in the ledger with `expect: refuted`, so that a later change that makes it true is a surprise and shows in `badstate next`.
