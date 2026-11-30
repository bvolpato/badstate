<p>
  <picture>
    <source srcset="brand/logo-dark.svg" media="(prefers-color-scheme: dark)" />
    <img src="brand/logo.svg" alt="badstate" height="72" />
  </picture>
</p>

badstate finds implicit invariants in code, and the runs that break them. A claim is one sentence that can be false. Checkers try to refute it on many machines. A ledger keeps every result in Git.

It is for computer science questions: algorithms, concurrent code, file formats, and distributed systems.

[Website](https://bvolpato.github.io/badstate/) | [Results](https://github.com/bvolpato/badstate-results)

[![A state space with 1,819 states in the shape of a moth. 18 red states at the ends of two tails break a rule.](docs/images/hero.webp)](https://bvolpato.github.io/badstate/)

Each point is a state of the job queue that badstate runs on. The 18 red states break a rule that we believed. No run without a fault can reach them.

This repository has the engine. The findings, proofs, and records are in [badstate-results](https://github.com/bvolpato/badstate-results), which is a ledger that the engine reads.

## Start

You need Python 3.12, [uv](https://docs.astral.sh/uv/), and Git. Toolchains such as Lean and TLC are pinned, and badstate downloads them on first use.

```sh
git clone https://github.com/bvolpato/badstate && cd badstate
uv sync
uv run badstate check BS-003          # Z3: the safe midpoint of a binary search
uv run badstate check BS-001          # Lean: binary search is correct, with two kernels
uv run badstate status
```

The pages need Node.js and pnpm:

```sh
pnpm -C web install && pnpm -C web build
uv run badstate serve                 # http://127.0.0.1:8642
```

Without a ledger, badstate uses [examples](examples). Run it inside a directory with `systems/`, or set `BADSTATE_LEDGER`, to use another ledger:

```sh
git clone https://github.com/bvolpato/badstate-results
BADSTATE_LEDGER=badstate-results uv run badstate status
```

## Point it at a repository or a folder

```sh
uv tool install --editable .              # once, so that `badstate` works in every directory
badstate drive owner/project "can a job run twice?" --agent claude    # each call costs money
```

This one command pins the source, makes a private ledger in `~/badstate/project`, and lets a headless agent take each step. It ends with one page, `report.html`. Instead of a repository on GitHub, you can name an address or a folder.

```sh
badstate start ~/code/my-service          # only the pin and the leads
badstate step                             # print the next step, for your own agent
badstate serve ~/badstate                 # the pages of all your ledgers
badstate report --out page.html           # the same pages as one file
```

The page of a problem tells the scenario in plain words, step by step. It shows a chart of all states with the way to the bad one, what should happen next to what happens, the lines of the code, and the counterproof: the same check with a repair, which passes. The page of a promise that holds shows which changes would break it.

`start` pins the source, and makes a private ledger outside of it. The agent writes the atlas, the claims, and the models. badstate runs the checks and returns the result, until each claim has a verdict that counts. [docs/DRIVE.md](docs/DRIVE.md) says what the agent can do, and what leaves your machine.

## How it works

| Part | Does |
| --- | --- |
| Ledger | Files in Git: systems, claims, models, proofs, readings, and one record per run |
| Engines | Turn a claim into jobs, and the output of a checker into a verdict: TLA+, Lean, Z3, Python, Rust with Loom, and logs |
| Controller | Leases jobs to machines over SSH, and survives a stop of any part |
| Worker | One Python file. It installs pinned tools and runs each job in a sandbox |
| Pages | Claims, traces that play, proof trees, and the run of each machine |
| Publisher | Copies results that a person approved into the results repository |

A verdict counts only if four conditions hold: controls with known answers give those answers, two machines agree, a reader who did not write the formal statement finds it faithful, and the files did not change since the run.

## Use

```sh
badstate check BS-001 --confirm 2      # run a claim, and confirm it on a second machine
badstate prove BS-001 midInside        # try many proofs on all machines
badstate next                          # what needs attention, with your notes first
badstate brief breaker BS-001          # the prompt for an agent that tries to refute a claim
badstate review --help                 # record a reading of a formal statement
badstate lint                          # check references and explanations
badstate wins                          # the results that matter, and what they still need
badstate publish --to ../results       # add approved results to a results repository
badstate verify ../results             # verify each file, each record, and each verdict there
badstate pr F-001                      # the text of a pull request that fixes a finding
badstate privacy --history             # look for private facts before a push
```

## Add your machines

Without configuration, jobs run on this machine. To add machines, write `~/.config/badstate/hosts.toml`. [hosts.example.toml](hosts.example.toml) shows the format. A host needs SSH, Python 3.9, and `tar`. badstate installs the rest under one directory.

Host addresses stay in that file. The ledger, the pages, and the logs show only aliases.

## Add a system by hand

`badstate guide` prints the format of each file, with an example for each engine.

1. Create a directory for your ledger, and `systems/<slug>/system.yaml` in it, with an atlas of the parts. [The example](examples/systems/binary-search/system.yaml) shows the format.
2. Write one claim per file in `systems/<slug>/claims/`.
3. Add a model, a proof, or a harness, and at least one control that must fail.
4. Run `badstate check <claim> --confirm 2`.
5. Ask a reader who did not write the statement to run `badstate review`.

A coding agent can do each step. [docs/LEDGER.md](docs/LEDGER.md) has the rules for it.

## Documents

- [Drive](docs/DRIVE.md): from an address or a folder to verdicts.
- [Evidence](docs/EVIDENCE.md): how results become verdicts.
- [Engines](docs/ENGINES.md): TLA+, Lean, Z3, Python, Rust, and traces.
- [Protocol](docs/PROTOCOL.md): how jobs reach machines and how results come back.
- [Ledger](docs/LEDGER.md): rules for agents that work in a ledger.
- [Fixes](docs/FIXES.md): from a finding to a pull request, and when its details may be told.
- [Publishing](docs/PUBLISHING.md): wins, disclosure, the results repository, and the website.
- [Agents](AGENTS.md): rules for agents that change this repository.

## Limits

badstate does not prove that a program is correct. It checks the claims that you and your agents write. Bounded means bounded, and a model can leave something out. All machines so far are arm64.
