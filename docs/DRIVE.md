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

**Preview the work before you pay for any calls.** The shortlist starts with the highest scoring source file. Subsequent choices favor different questions and directories. Each file in `leads.yaml` has example lines and a question to test against the public contract. The scores count patterns in source text. They cannot tell you how likely a bug is. If nothing matches, start with the public operations, documentation, and tests.

**With a headless agent.** Name the agent only when you are ready to send source to its provider. Use `--calls` to set a budget for each invocation.

Give the driver exclusive use of the ledger. During an agent call it can revert concurrent file edits. The CLI blocks concurrent assessments, steering notes and other driver runs in the same ledger. Wait for the driver to stop before using an editor or other commands that write files.

```sh
badstate drive project --show                                # Preview the next step.
badstate drive project --agent claude --calls 12             # Start or resume.
badstate drive project --claims 6 --show                     # Preview a wider search.
badstate drive project --claims 6 --agent claude --calls 20  # Aim for six claims in total.
```

To start directly from a repository, use `badstate drive owner/project "can a job run twice?" --show`. This pins the source and previews the next step without calling an agent. You can also give a folder. The supported agents are `claude` and `codex`. Use `--model` to choose a model.

By default, the miner proposes up to three claims in a new system. On a later run, the planner finishes existing work. If you specify a larger total with `--claims`, it then allocates new IDs and asks for distinct promises in batches. Previous claims, including retired ones, count toward that total. The miner can stop early if it finds no more credible tests. To continue after a call limit, repeat the command with the same total.

When you name an existing system, a new question overrides its saved focus for discovery during this invocation. For example, use `badstate drive project "what survives a restart?" --claims 6 --show`. The new question does not change existing claims.

**With your own agent.** Open it in the directory of the ledger, and ask it to drive. `AGENTS.md` tells it to run `badstate step`, to do that step, and to run it again.

```sh
badstate step
badstate step --claims 6
```

Read the result with `badstate status`, or open the pages with `badstate serve`. `badstate serve ~/badstate` shows all ledgers of that folder.

For a new explanation, the headless driver asks the explainer to assess the contract in the same call. Badstate checks the proposed label against the evidence and saves it privately. If the reply is missing or invalid, the claim remains unassessed. The driver never replaces an existing assessment. Use `badstate assess` to record or revise one yourself. The [evidence rules](EVIDENCE.md) explain why a code counterexample can be expected behavior.

## The page

`drive` ends with `report.html` in the ledger: one file with every problem and every promise. `badstate report` writes it at any time. It can hold findings that nobody may know yet, so send it to nobody before you decide that.

| Part | Comes from |
| --- | --- |
| Headline, severity, scenario, repair, limits | `explain/ID.yaml`, with a reference for each sentence |
| Steps with lanes | The trace of a checker, or `steps` of a harness |
| Chart of states | `badstate chart`, for a TLA+ check with `chart`. It is a picture, and not evidence |
| Tables, code, and charts of the real code | `exhibits` of a harness |
| Lines of the code | The pinned source |
| Controls | The expected and actual results, with the settings and lines that change |

No text on the page can change a verdict.

## The steps

| Step | Who | Ends when |
| --- | --- | --- |
| Atlas | Cartographer | `system.yaml` names the parts, the state, and the steps that are not atomic |
| Claims | Miner | Each claim identifies an observable promise or an explicit hypothesis. |
| Checks | Modeler | The claim gives a rationale. Each check has a main run and a control with the opposite expected answer. A search or test declares its bounds. |
| Runs | badstate | Each run has a verdict, and each control has its known answer |
| Surprise | Breaker | The result is explained. A failure seen only in a model stays a model result. |
| Reading | Reader, a separate call | The formal statement means what the sentence says |
| Second host | badstate | Two hosts agree, if there are two |
| Explanation | Explainer | It has a headline, a scenario, and limits, and each sentence has a reference |
| Charts | badstate | Each model with `chart` has its picture |

If a step repeatedly makes no progress, the planner asks you to decide. Completion means that the selected claims have no pending steps. It says nothing about the rest of the project.

## Decide whether a result is a bug

The planner checks that the rationale and bounds are present. A reader must still verify their meaning. For a code counterexample, examine the following evidence.

1. Identify a caller and the contract that requires the expected answer. Check the exceptions and defaults at the pinned revision.
2. Confirm that a supported call can reach the failing state. Check what the harness patches, replaces, or assumes.
3. Replay the smallest failing case and its control. Compare the first difference between expected and observed behavior. A passing control can isolate a cause without demonstrating a complete repair.
4. Check whether other claims describe the same cause. Count distinct defects separately from failing checks.

Use `badstate assess ID --kind conditional --reason "The caller must enable this optional mode."` to record an interpretation. Choose `bug`, `conditional`, `expected`, `supported`, or `unresolved` to fit the evidence. This optional judgment does not change the check or the reader's verdict.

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
- If you have only remote workers, a folder check stops before it sends any jobs. Enable a local worker or explicitly select a trusted remote worker. Proof searches for a folder require a local worker.
- `badstate resume` uses local workers by default because queued inputs may predate the current ledger. To resume a trusted run on remote workers, name their aliases with `--hosts`.
- A snapshot of a folder leaves out what Git ignores, links, files over 2 MB, and names that look like secrets. The ledger does not have the path of the folder.
- Nothing is filed, pushed, or published.

Keep the ledger private. A finding is a counterexample on code. The project may permit that behavior. If a fix is warranted, see [FIXES.md](FIXES.md).

## Limits

- A model is only as good as the reading of the code. The readers and the checks on code exist for that reason.
- Rust and Go build with their dependencies, from their lock files. Java runs with released jars that the system pins. In other languages, a check on code needs files that build without a network, so the modeler slices them out. Node, Python, and a C compiler are available.
- Leads are a search for words. They are hints, and not evidence.
