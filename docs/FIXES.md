# From a finding to a fix

A finding is a claim that fails on real code. This document says how it becomes a pull request, and when its details may be told.

## Steps

| Step | Who | What exists at the end |
| --- | --- | --- |
| 1. Found | Agent | A claim that is refuted on code, on two hosts, with working controls |
| 2. Decided | Person | A channel: a public pull request or a private report |
| 3. Fixed | Agent | A commit with a regression test that fails before it and passes after it |
| 4. Verified | Agent | Claims that hold at exactly that commit, with the old commit as a control |
| 5. Explained | Agent | A model or a proof that says why the fix is enough, if one exists |
| 6. Read | Reader | A faithful review of each claim that the text uses |
| 7. Authorized | Person | `authorization` in the fix record, with its scope |
| 8. Opened | Agent | A pull request whose text comes from `badstate pr` |
| 9. Released | Project | A release that has the fix |
| 10. Told | Person | `disclosure: fixed` in the win, and an approval to publish |

Steps 2, 7, and 10 belong to the person. An agent does not skip them, and does not write them.

## Channel

Use a **private report** if someone can use the fault against another person: code execution, access to data, denial of service over a network, or a break of a security promise. Follow the security policy of the project. Wait for its maintainers.

Use a **public pull request** if the fault harms only the person who runs the program, or if the maintainer asks for it. A public pull request tells everyone about the fault, so it is a disclosure.

## The record

Write `fixes/F-NNN.yaml`. `badstate fixes` shows its gates.

| Gate | Passes when |
| --- | --- |
| finding | The claim is refuted on code |
| verified | Each claim in `verified_by` holds |
| same-commit | Each verification check uses the fix source and repeats at least one case that failed on the base |
| solid | Each check has two hosts and working controls |
| reader | Each check has a faithful review |
| test | A regression test exists, and the record says how it fails before the fix |
| gaps | The record says what was not validated |
| authorized | A person allowed a message to this project |
| privacy | The text has no private fact |

Use `owner/project` for `repository` and full Git commit IDs for `base` and `commit`. Pin the finding to the base. All verification claims must use the same repository.

For each Python or Cargo check in `verified_by`, use `pinned` with `commit` or `slice.files` with `slice.commit`. Every main run must use the fix commit. If you omit a revision, the engine uses the system pin. Add a control that selects the base and expects `refuted`. Keep the harness, input and other settings identical to one main run. For a matrix, select the matching point in the control's `constants`.

The matched pair cannot patch the source. An overlay may add a test file. If it replaces a pinned file or the local mirror cannot verify the path, the gate stays closed. Models and proofs belong in `reasons`. A release binary can show the original failure, but verification needs source runs at both commits.

The gate checks the configured inputs. The reader must check that the harness runs the intended code and that the base fails for the reported reason. Before opening or updating a pull request, compare its head with `commit`.

## The change

- Fix one finding per pull request.
- Make the smallest change that the evidence supports. Do not add a feature.
- Follow the rules, the template, and the style of the project.
- Add a regression test in the style of the project. Run it on the old code first.
- Do not add models, proofs, or badstate files to the project, unless its maintainers ask.
- If the model shows that an easier fix is too weak, say so. It saves a round of review.

## The text

`badstate pr F-001` prints the text. It opens nothing. The sections are Why, What changed, Validation, Evidence, and Risk. If the project has a template, put its checklist into the record.

- **Why** starts with what a user sees. The next paragraph says how likely it is. Say it if the fault does not happen by accident.
- **Cause** names the assumption that nobody stated, in one or two sentences.
- **Validation** lists commands and results, and then what was not validated.
- **Evidence** is a table from the ledger: the claim before the fix, the claim after it, and the proof or model. Each row says whether it is about code or about a model. Bounds follow.
- **Risk** covers compatibility, stored data, platforms, and speed.

Do not write test counts, praise, or urgency. Do not name an agent as an author. Do not mention a person or a team. Do not link to a private page.

## Details and proofs

A pull request has what a maintainer needs: the steps to see the fault, the regression test, and the evidence table. Models, proofs, and recorded runs go to the results repository, after the fix is released and the win is approved. Then add one comment with a link to the result.

Until then, nothing that names the finding leaves this machine, except the pull request itself. The embargo of [the publisher](PUBLISHING.md#disclosure) covers the website and the results repository.

## After the pull request

1. Write its address into `pull_request`.
2. If the head changes, run the claims again at the new commit, and update the text.
3. If a maintainer finds a fault in the reasoning, change the claim first, and then the code.
4. After the release, write `released_in`. Ask the person to set `disclosure: fixed`.
