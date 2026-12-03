<p>
  <picture>
    <source srcset="brand/logo-dark.svg" media="(prefers-color-scheme: dark)" />
    <img src="brand/logo.svg" alt="badstate" height="72" />
  </picture>
</p>

badstate helps you turn a question about code into a reproducible check. It pins the source, suggests places to investigate, and runs tests, model checkers and proofs. A private ledger keeps the claims, controls and results.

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
uv tool install --editable .              # Make badstate available in other directories.
badstate drive owner/project "can a job run twice?" --claims 6 --show
```

The preview pins the source, creates a private ledger and prints the next task without calling a provider. You can also give a Git address or a folder. In the ledger directory, use `badstate step --claims 6` with your own agent. To authorize paid calls and send source to a provider, name an agent and set a call limit.

```sh
badstate drive project --claims 6 --agent claude --calls 12
badstate status --strict --json           # Identify claims with gaps in their evidence.
badstate serve                            # Browse this ledger on the local machine.
badstate report --out page.html           # Write a private report that works offline.
```

On the evidence board, filter by project, contract assessment or draft status. Select a main run or control to see its inputs, outcome and available trace. The page distinguishes a code sample, an exhaustive search within bounds and a proof about a formal statement. Charts can combine states to make a trace easier to follow.

Use **Copy as Markdown** on a claim page to copy the claim, all check summaries and the evidence for the selected run. The browser includes available source excerpts and replay commands. Review the text before sharing it with an LLM. A private ledger can contain unpublished findings.

Discovery uses source patterns and the questions that an agent proposes. It can miss bugs. A counterexample disproves one claim. A reader checks whether the behavior violates a real contract and whether callers can reach it. [The discovery guide](docs/DRIVE.md) explains how to extend a search and what leaves your machine.

## How it works

| Part | Does |
| --- | --- |
| Ledger | Files in Git: systems, claims, models, proofs, readings, and one record per run |
| Engines | Turn a claim into jobs, and the output of a checker into a verdict: TLA+, Lean, Z3, Python, Rust with Loom, and logs |
| Controller | Leases jobs to machines over SSH, and survives a stop of any part |
| Worker | One Python file. It installs pinned tools and runs each job in a sandbox |
| Pages | Claims, traces that play, proof trees, and the run of each machine |
| Publisher | Copies results that a person approved into the results repository |

The board marks incomplete evidence as a draft. To clear it, every check needs a conclusive expected result, a control with the opposite answer, confirmation of every case on two host aliases, a current independent reading and a declared scope. Two hosts can repeat the same mistake in a harness.

## Use

```sh
badstate check BS-001 --confirm 2      # run a claim, and confirm it on a second machine
badstate recheck BS-001                # compare records with saved local checker output
badstate assess --help                 # record a private interpretation of the contract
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
3. Add a model, a proof or a harness and at least one control with the opposite expected answer.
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
