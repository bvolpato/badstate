# Engine `tlc`: a TLA+ model, every state within the bounds

Use it for races, retries, crashes, and protocols: the question is whether an order of steps breaks a rule.

Config: `module` (a path), `constants`, `invariants`, `properties`, `spec` (default `Spec`) or `init` and `next`, `deadlock` (default false), `view`, `symmetry`, `constraints` (a list), `workers`, `heap_mb` (default 1024), `wall_s` (default 600), and `extra` (more modules). A constant is a number, a boolean, a string, a list (a set), or `=name` for a model value. `=name` inside a list is also a model value. badstate writes the `.cfg` file.

- One action for each step that another actor can interleave with. A read and a later write are two actions, unless the code holds a lock or a transaction over both.
- Name actions and variables as in the code. Put the file and the lines into a comment above each action.
- Give the model a constant for each rule of the code that the claim depends on. A control turns one off.
- Keep it finite. Start with two actors. Aim for less than one million states.
- Leave `workers` at 1 for a run that finds a counterexample. With more, the trace can differ between hosts.
- The variable `act` tells the last step. Keep it out of the state with `view`.

`models/Queue.tla`, in a system with two workers that take one job:

```tla
---- MODULE Queue ----
EXTENDS Naturals
CONSTANTS Workers, Lock
VARIABLES owner, seen, runs, act
vars == <<owner, seen, runs, act>>
View == <<owner, seen, runs>>

Init ==
  /\ owner = "none"
  /\ seen = [w \in Workers |-> "nothing"]
  /\ runs = 0
  /\ act = [name |-> "Init", actor |-> ""]

\* src/worker.go:31-36. With the lock, the read and the mark are one step.
Take(w) ==
  /\ Lock /\ seen[w] = "nothing" /\ owner = "none"
  /\ owner' = w /\ seen' = [seen EXCEPT ![w] = "mine"]
  /\ act' = [name |-> "Take", actor |-> w] /\ UNCHANGED runs

\* src/worker.go:31-33
Read(w) ==
  /\ ~Lock /\ seen[w] = "nothing" /\ owner = "none"
  /\ seen' = [seen EXCEPT ![w] = "free"]
  /\ act' = [name |-> "Read", actor |-> w] /\ UNCHANGED <<owner, runs>>

\* src/worker.go:34-36
Mark(w) ==
  /\ seen[w] = "free"
  /\ owner' = w /\ seen' = [seen EXCEPT ![w] = "mine"]
  /\ act' = [name |-> "Mark", actor |-> w] /\ UNCHANGED runs

Run(w) ==
  /\ seen[w] = "mine" /\ seen' = [seen EXCEPT ![w] = "done"]
  /\ runs' = runs + 1
  /\ act' = [name |-> "Run", actor |-> w] /\ UNCHANGED owner

Next == \E w \in Workers : Take(w) \/ Read(w) \/ Mark(w) \/ Run(w)
Spec == Init /\ [][Next]_vars

AtMostOnce == runs <= 1
====
```

```yaml
    engine: tlc
    subject: model
    config:
      module: models/Queue.tla
      constants: {Workers: [a, b], Lock: true}
      invariants: [AtMostOnce]
      view: View
    narrate: {Take: "{act.actor} takes the job.", Read: "{act.actor} sees a free job.", Mark: "{act.actor} takes the job.", Run: "{act.actor} runs the job. It ran {runs} times."}
    controls:
      - {id: no-lock, title: "Without the lock, the job runs twice", set: {constants: {Lock: false}}}
```

`chart: {title: "Who has the job", by: [owner, runs]}` next to `config` draws the states of the model: all states with the same values of these variables become one node. Choose one or two variables with at most 12 combined values, so that the path to the bad state can be seen.

`narrate` belongs to the check, next to `config`. Write one plain sentence for each action, without names from the code. For a liveness property, write fairness into `Spec`, and do not use `view` or `symmetry`.
