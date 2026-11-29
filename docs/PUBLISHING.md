# Publishing

## Places

| Place | Holds | Who sees it |
| --- | --- | --- |
| A private ledger | Every claim, attempt, win, and fix | You |
| `badstate` | The engine, and an example without records | Everyone |
| `badstate-results` | Results that a person approved, with their models, proofs, records, and scripts | Everyone |
| The website | The story, and the pages of the results | Everyone |

The results repository is separate for four reasons:

1. **It cannot leak.** The publisher copies only the files that an approved claim names. The history of a private ledger never goes there.
2. **It has another rhythm.** A result is final when it is published. The engine changes every day.
3. **It has other terms.** Text is under CC BY 4.0, and code is under the MIT license.
4. **It can be checked.** `rerun/` has plain shell scripts with pinned public tools. The repository is also a ledger, so `badstate verify` and `badstate check` work in it.

## Wins

A win is a file in `wins/`. It points at claims, and adds no evidence. `badstate pin` remembers the evidence at that time. A change of the evidence or of the text makes the pin and the approval stale.

| Gate | Passes when |
| --- | --- |
| verdict | Each check holds or is refuted |
| hosts | At least two hosts agree on each run |
| controls | Each control gives its known answer, and each check has one |
| reader | A reader who did not write the statement found it faithful |
| explained | Each claim has an explanation with references |
| pinned | The evidence and the text did not change since the pin |
| novelty | Someone searched for earlier work, and wrote down what was found |
| disclosure | Nobody must hear about it first |
| approved | A person approved this pin at a terminal |

| State | Meaning |
| --- | --- |
| open | Evidence is missing |
| held | The evidence is complete, and it may not be told yet |
| ready | Only the approval is missing |
| approved | `badstate publish` adds it |
| published | The results repository has it |

## Disclosure

`private` means that the owner of the code does not know, or that a fix is not released. `reported`, `fixed`, and `public` follow. Only `none-needed`, `fixed`, and `public` pass.

One private finding holds back its whole system. The atlas, a model, or a shared harness can give it away. A finding that no win decides about holds back its system too.

A ledger with a private finding never becomes public, because its history keeps the finding. Results leave it only through `badstate publish`.

## Publish

```sh
badstate wins                                          # what is ready
badstate publish --to ~/preview --preview              # look at every win, marked as a preview
badstate approve W-001                                 # a person, at a terminal
badstate publish --to ~/badstate-results --commit      # one signed commit per result
badstate verify ~/badstate-results                     # each file, each record, and each verdict
git -C ~/badstate-results push                         # by hand
```

`publish` adds the approved wins that the results repository does not have. It scans for private facts and stops if it finds one. It does not push.

## The results repository

| Path | Holds |
| --- | --- |
| `results/<month>/<name>/result.json` | The text, the evidence, the job of each run, and the digest of each file |
| `results/<month>/<name>/README.md` | The same for a reader |
| `systems/<name>/` | Claims, models, proofs, readings, and one record per run |
| `rerun/<system>/<check>/` | Scripts that run without badstate |
| `index.jsonl` | One line per result, in order of date |

The repository must stay useful with thousands of results, so it follows these rules:

- **One result is one commit.** A commit adds files and one line of the index.
- **A result is final.** It changes no file of another result. The publisher refuses that.
- **Each result carries its own manifest.** `badstate verify --only <name>` needs only its files.
- **A verdict does not depend on the version of the engine.** A result keeps the job IDs of its runs and the digests of its statements.
- **A correction is visible.** New evidence is a new result that names the old one. A new text of a result needs a new approval, and changes only its own files.

The repository runs `badstate verify` on each push.

## Website

```sh
BADSTATE_LEDGER=~/badstate-results badstate site site/
badstate audit site/
python3 -m http.server 8651 --bind 127.0.0.1 -d site
```

The website comes from the engine and the results repository, and reads nothing else. A workflow builds it on each push and once per day. The landing page is rendered at build time. `site/results/` is a static copy of the pages.

`badstate site --public` builds a website from a private ledger, without systems under an embargo. It searches the output for their names, and deletes the output if it finds one.

`web/site/state_space.py` draws the figure at the top from the output of TLC.

## Logo

`brand/` has the logo, the mark, the favicon, and the social image. `uv run brand/build.py` draws the vector files. The mark is the letter b as a state graph. A run leads to its last state, which is bad.
