# Point badstate at a source

`badstate start` takes the address of a repository or a folder on this machine. It pins the source, makes a private ledger, and shows where to look first. Then a coding agent takes one step at a time, and badstate runs the checks.

```sh
badstate start owner/project        # owner/repository on GitHub
badstate start https://example.com/a/b   # any address that Git can clone
badstate start ~/code/my-service         # a folder, with or without Git
```

| Option | Does |
| --- | --- |
| `--focus "can an import lose a session?"` | Tells the agent what you want to know |
| `--path services/queue` | Reads only a part of a repository. For a folder, name the folder |
| `--revision v1.2.0` | Pins a branch, a tag, or a full commit |
| `--ledger DIR` | Chooses the ledger. The default is the ledger of the current directory, or `~/badstate/<name>` |
| `--update` | Pins the version of now. Results of the old version get stale |

## Drive it

Run these commands in the directory of the ledger.

**With a headless agent.** Each call costs money, so you name the agent and the limit:

```sh
badstate drive owner/project "can a job run twice?" --agent claude   # from nothing to a page
badstate drive project --agent claude --calls 20                     # go on
badstate drive project --show           # print the next prompt, and call nothing
```

`drive` also takes an address or a folder, and then it starts with `start`. The agents are `claude` and `codex`. `--model` chooses a model. `--claims 5` asks for more claims. If it stops, the same command goes on from the files of the ledger.

**With your own agent.** Open it in the directory of the ledger, and ask it to drive. `AGENTS.md` tells it to run `badstate step`, to do that step, and to run it again.

```sh
badstate step
```

Read the result with `badstate status`, or open the pages with `badstate serve`. `badstate serve ~/badstate` shows all ledgers of that folder.

## The page

`drive` ends with `report.html` in the ledger: one file with every problem and every promise. `badstate report` writes it at any time. It can hold findings that nobody may know yet, so send it to nobody before you decide that.

| Part | Comes from |
| --- | --- |
| Headline, severity, scenario, repair, limits | `explain/ID.yaml`, with a reference for each sentence |
| Steps with lanes | The trace of a checker, or `steps` of a harness |
| Chart of states | `badstate chart`, for a TLA+ check with `chart`. It is a picture, and not evidence |
| Tables, code, and charts of the real code | `exhibits` of a harness |
| Lines of the code | The pinned source |
| Counterproof | The controls, with the settings and the lines that they change |

No text on the page can change a verdict.

## The steps

| Step | Who | Ends when |
| --- | --- | --- |
| Atlas | Cartographer | `system.yaml` names the parts, the state, and the steps that are not atomic |
| Claims | Miner | Each claim is one sentence that can be false |
| Checks | Modeler | Each check has a control |
| Runs | badstate | Each run has a verdict, and each control has its known answer |
| Surprise | Breaker | The model is corrected, or the fault is reproduced on the pinned source |
| Reading | Reader, a separate call | The formal statement means what the sentence says |
| Second host | badstate | Two hosts agree, if there are two |
| Explanation | Explainer | It has a headline, a scenario, and limits, and each sentence has a reference |
| Charts | badstate | Each model with `chart` has its picture |

A step that gives no progress three times goes to you.

## What the agent can do

The source can be hostile, and so can text in it.

- The agent reads a copy without files that give instructions to an agent, such as `CLAUDE.md` and `.claude`.
- `claude` runs with no shell, no web, no MCP server, and no settings of the user, and its file tools stay in the ledger. `codex` runs in its sandbox without a network. It has a shell, and it can read other files of this machine.
- The agent runs no check. Only workers run the source, in their sandbox.
- After each call, badstate restores every file that the step does not allow. That includes attempts, reviews, pins of tools, the source, and hooks of Git.
- A changed sentence, a removed control, or a dead claim is shown to you at the end.

A reader that is the same model as the author is weaker than a person. Read what matters yourself.

## What leaves this machine

- The agent sends what it reads to its provider.
- Checks of a repository send the source that they use to your hosts. A folder stays on this machine, unless you name `--hosts`.
- A snapshot of a folder leaves out what Git ignores, links, files over 2 MB, and names that look like secrets. The ledger does not have the path of the folder.
- Nothing is filed, pushed, or published.

Keep the ledger private. A refuted claim about code is a finding, and [FIXES.md](FIXES.md) says what comes next.

## Limits

- A model is only as good as the reading of the code. The readers and the checks on code exist for that reason.
- Rust and Go build with their dependencies, from their lock files. Java runs with released jars that the system pins. In other languages, a check on code needs files that build without a network, so the modeler slices them out. Node, Python, and a C compiler are available.
- Leads are a search for words. They are hints, and not evidence.
