# Files

Every file is YAML with exactly these fields. An unknown field is an error. Put text with `: ` or `#` in quotes or after `>-`.

## system.yaml

```yaml
slug: job-queue            # do not change slug and source
title: Job queue
kind: system               # toy, algorithm, system, or protocol
summary: >-
  Two or three sentences: what it does, and what must never happen.
source: {type: git, repo: https://example.com/a/b, commit: 0123456789012345678901234567890123456789}
atlas:
  components:
    - {id: worker, title: Worker, kind: process, summary: "Takes a job and runs it.", source: {file: src/worker.go, lines: "10-88"}}
    - {id: store, title: Store, kind: storage, summary: "Rows of jobs."}
  edges:
    - {from: worker, to: store, label: "take, finish"}
  state:
    - {id: lease, owner: store, title: "Who has the job", durable: true}
  actions:
    - {id: take, component: worker, title: "Read a free job, and mark it", atomic: false, source: {file: src/worker.go, lines: "31-47"}}
  faults:
    - "The worker stops after it marked the job."
```

`atomic: false` means that another actor can run between two parts of the action. Set it whenever no lock, transaction, or atomic instruction covers the whole action. Each `from`, `to`, `owner`, and `component` is the ID of a component.

## claims/ID.yaml

```yaml
id: JQ-001
title: A job runs at most once
statement: >-
  One sentence that can be false, with every condition that it needs.
kind: invariant            # invariant, liveness, equivalence, contract, assumption, or bound
origin: implied            # stated, implied, trace, contract, mutation, or hypothesis
why: >-
  What a user sees if it is false, and which code relies on it.
anchors:
  - {file: src/worker.go, lines: "31-47"}
depends_on: []
checks: []                 # the miner leaves this empty, and the modeler fills it
```

A check:

```yaml
checks:
  - id: model              # short, unique in the claim
    title: Every order of two workers
    engine: tlc            # tlc, lean, smt, python, or cargo
    subject: model         # model, or code if it runs the pinned source
    expect: holds          # refuted, if the claim is false and this check shows it
    bounds: "Two workers, one job, one stop."
    assumptions:
      - "The store runs one statement at a time."
    config: {}             # see the guide of the engine
    matrix: {}             # for example {N: [2, 3]}: one run per value, as a constant
    safe_when: {}          # the points of the matrix that must hold. Other points must be refuted
    controls:
      - id: no-lock
        title: "Without the lock, two workers take one job"
        expect: refuted    # what this run must find
        set: {constants: {Lock: false}}    # merged into config
```

A check needs at least one control. A control breaks exactly one rule, and must fail because of that rule. If the check expects `refuted`, add a control that must hold (`expect: holds`).

`set` merges mappings and replaces other values. Files of a check are in `models/`, `proofs/`, `harness/`, or `smt/` of the system, and their paths in a claim start there.

A claim that turns out to be about a wrong model, or that repeats another, gets `dead: "the reason"`.

## explain/ID.yaml

```yaml
claim: JQ-001
author: explainer
headline: "Two workers can run the same job"   # one line, without names from the code
severity: high             # critical, high, medium, or low. Only if the claim is refuted
impact: >-
  Who sees what, and when. Two sentences at most.
story:                     # the scenario, 3 to 7 beats in the order of time
  - {text: "Ana and Bo both ask for work at the same moment.", refs: ["step:model/control:no-lock#2"]}
  - {text: "Both see that job 7 is free.", refs: ["step:model/control:no-lock#3"]}
fix:                       # what repairs it, and the run that shows that
  - {text: "With the lock, no order of steps breaks the rule.", refs: ["check:model"]}
limits:                    # what the result does not show
  - {text: "Only two workers were checked.", refs: []}
summary:
  - {text: "Two workers never hold one job.", refs: ["check:model"]}
  - {text: "Without the lock, both take it in step 4.", refs: ["step:model/control:no-lock#4"]}
next:
  - {text: "Nobody checked what happens if the store loses a write.", refs: []}
```

Each sentence of `summary`, `story`, and `fix` needs a reference that exists: `check:CHECK`, `cell:CHECK/VARIANT`, `step:CHECK/VARIANT#N`, `obligation:CHECK/ID`, `claim:ID`, or `source:FILE#LINES`. The main run has the variant `main`, or `N=2` with a matrix. A control has the variant `control:ID`. Use `step:` only for a run that has a trace.
