# Rules for agents

This repository is the engine of badstate. It is public. It has no findings: results belong in [badstate-results](https://github.com/bvolpato/badstate-results), and work in progress belongs in a private ledger. If you work in a ledger, read [docs/LEDGER.md](docs/LEDGER.md).

## Where things are

| Path | Holds |
| --- | --- |
| `src/badstate/engines/` | One file per checker. Only an engine writes a verdict |
| `src/badstate/worker/bsworker.py` | The worker. Standard library only, Python 3.9 |
| `src/badstate/{controller,queue,runner,protocol}.py` | Jobs and machines |
| `src/badstate/{ledger,records,status}.py` | Files, and how they become verdicts |
| `src/badstate/{wins,publish,published,public}.py` | What may leave a private ledger, and the results repository |
| `src/badstate/{intake,leads}.py` | A repository or a folder becomes a pinned system |
| `src/badstate/{steps,drive}.py` | What comes next, and an agent that does it |
| `src/badstate/{charts,shelf,onefile}.py` | Charts of states, several ledgers on one page, and the page as one file |
| `src/badstate/roles/`, `src/badstate/guide/` | Prompts for agents, and the formats that they need |
| `web/src/` | The pages. `web/site/` is the website |
| `examples/` | A small ledger without records |

## Rules

- Do not add a finding, a claim about another project, or an attempt. The example ledger stays small.
- Never write a host address, an account name, an employer name, or a local path into a file.
- An engine returns `inconclusive` unless the output of the checker proves another verdict. A parser that does not understand an output must not guess.
- Keep the protocol compatible. A change of what a job contains gives it a new ID, so old records in private ledgers become stale. Published results keep their IDs.
- Add a test if a contract changes. Do not add a test that only repeats the source.
- Write plain sentences in documents, comments, and pages. Put one idea in each sentence.
- Every number on the website comes from the ledger or from a script in `web/site/`. Do not write a number by hand.

## Checks

```sh
uv run ruff check . && uv run ruff format --check .
uv run pytest -q
uv run badstate lint
uv run badstate privacy --history
pnpm -C web build
```

If your own uv configuration changes `uv.lock`, run `uv lock --no-config` before you commit. That file must not contain your settings.

The website needs the results: `BADSTATE_LEDGER=../badstate-results uv run badstate site /tmp/site`.
