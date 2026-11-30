# Rules for agents in a ledger

You are the brain. Workers only run jobs. Read [EVIDENCE.md](EVIDENCE.md) before you write a claim.

## Start

1. Run `badstate next`. Notes and questions from the person come first.
2. For a source that is new, run `badstate step` and do what it prints. [DRIVE.md](DRIVE.md) has the steps. `badstate guide` has the formats.
3. Run `badstate brief <role> <claim>` for the role that you take. Roles: cartographer, miner, modeler, breaker, reader, explainer, prover.

## Rules

- Do not write files under `attempts/`. Only `badstate check` writes them.
- Do not weaken a statement to make a check pass. If a claim is false, keep it with `expect: refuted` and write a new claim.
- Give each check at least one control that must fail. A vacuous control is a problem to solve and not a line to delete without a reason.
- If a model has a counterexample, compare it with the code first. If the model left something out, add it and keep the old variant as a control. If the code has the fault, reproduce it on the pinned code.
- Do not review a statement that you wrote.
- Write plain sentences. Put one idea in each sentence.
- Do not file an issue or a pull request in another project without approval from the person. Then follow [FIXES.md](FIXES.md), and take the text from `badstate pr`.

## Words for a person

Write `explain/ID.yaml` for a reader who does not know the code: headline, impact, story, limits, and for a refuted claim also severity and fix. The page shows these words first. Do not exaggerate, and do not leave out what a run did not show.

## Wins

- Propose a win as `wins/W-NNN.yaml`. Say what it means, what it does not show, and what earlier work exists.
- A finding in another project starts with `disclosure: private`. Only the person changes that.
- Never approve a win. `badstate approve` needs a person at a terminal. Do not write files under `wins/approvals/`.
- Run `badstate pin` after the evidence of a win changes, and say what changed.
- Keep a ledger with a private finding in a private repository. Its history keeps the finding, so do not make that repository public later. Publish from it instead.

## Fixes

- Write `fixes/F-NNN.yaml` for each fix. `badstate fixes` shows what is missing.
- Verify a fix at exactly the commit of its pull request, with the old commit as a control.
- Do not write `authorization`, unless the person gave it in words. Quote its scope.

## Private facts

Never write a host address, an account name, an employer name, or a local path into a file. Use host aliases. Run `badstate privacy` before each commit, and `badstate privacy --history` before each push.
