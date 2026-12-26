---
name: merge-gate
description: Verify all pre-merge gates on the exact head SHA before merging any PR or preparing a release PR. Use at Stage 9 when a PR is ready to merge or before releasing to <base-branch>.
---

Verify every pre-merge gate with evidence on the exact head commit SHA before merging.

## Pre-merge evidence checklist

Confirm every item for the current `HEAD` SHA before requesting approval or running `gh pr merge`:

| Gate | Required evidence |
|---|---|
| Local gate | Passing prepush record matching `git rev-parse HEAD^{tree}` on a clean tree |
| Cross-provider review | PR body review record naming two distinct providers (writer vs. reviewer), rounds, and verdict |
| QA & regression | Passing functional/regression result recorded against the exact head SHA, run after CI was green on that SHA (plus UI visual QA if UI changed). A waived QA row counts only if the owner said so in chat and the receipt's `waived[]` entry shows both `cause: <root cause>` and `gap: #<n>` (or `gap: none, because <reason>`); check it before merging. Docs lane: when `stage-record.py status` prints `lane docs` (computed from the live file list, `hooks/lane.py`), QA is not required for this PR and this row is not applicable; review and CI still are. The gate scans the PR head with git, so the head must exist locally (`git fetch origin pull/<n>/head`) before the merge command; otherwise the lane silently stays normal and QA is required (safe, but confusing). |
| QA kit | For a project with a `qa` block (`skills/qa-setup`): the QA receipt's `journeys` and any `not_clean` warnings read and disclosed in the report; smoke later needs the smoke receipt |
| CI checks | Every required check green on the exact head SHA |
| Bookkeeping | In-scope `<tracker>` items and PR body show Done with no open pre-merge gate |
| Merge authority | Development PR (into the development branch, or `main` where the repo has no release branch, unless it is a `release_head` release PR below): the manager, once every row above is green. Release PR (base `release_base`; where the policy also sets `release_head`, only a head branch starting with it, e.g. `release/v1.2.0` into `main` in ai-dlc): the owner's `approve release #<n>` for the head the manager asked about (recorded by the `owner-approve` hook) |

Who decides what: `reference/decision-rights.md`. `guard-merge` enforces review, QA and CI records on the exact head for every PR, and the owner's approval for release PRs.

- **Development PR:** run `python3 hooks/stage-record.py status <pr>`. When it exits 0 and the local gate and bookkeeping rows are verified, merge it yourself and list the merge in the milestone report. Do not ask the owner.
- **Release PR:** run the same checks. When all pass, run `python3 hooks/stage-record.py ask <pr> --sha <head sha>` (refused unless review, QA and CI passed on that head), then send the owner one message: every gate green, the head SHA, the release scope (below), and the reply that approves it: `approve release #<n>` (a button with that label works too). The approval covers only the head you asked about: anything pushed afterwards needs the checks and the question again. Never ask before the stages ran.
- **Exact SHA binding:** State the head SHA before merging. Any new commit voids every record and the owner's approval; rerun the affected gates (and, for a release, ask again).
- **Done timing:** Mark `<tracker>` items Done via `tracker` on the PR before requesting merge, not in a post-merge closure PR. Post-merge verification is a separate `smoke` stage.
- **Merge command:** Run `gh pr merge <n> --squash|--merge --match-head-commit <head sha>` only after all gates and authority are verified; the guard refuses a merge without that flag, so a commit pushed after the checks cannot slip in. Never pass `--admin` or `--auto`, and never work around CLI permission denials; if the CLI forbids merging, ask the owner to run `gh pr merge`.

## Release PRs

When opening or approving a release PR (such as `develop` → `main` where `develop` exists):

1. Query `<tracker>` via `tracker` and list every in-scope item that is not Done. Obtain the owner's explicit decision on each incomplete item before proceeding.
2. Where a `develop` branch exists, merge `develop` → `main` with a merge commit (`gh pr merge --merge`), never squash-merge, so branch histories stay joined.
3. Merge a release PR only after the owner's `approve release #<n>` (or a plain `approved` / `yes` in reply, when your message ended with "Approve release #<n>?" as its own last paragraph, or the owner picking the option labelled exactly `Approve` in an AskUserQuestion dialog whose question is exactly "Approve release #<n>?") for the head you asked about; `guard-merge` refuses it otherwise.
4. After the release merge, wait for the PROD deploy gate run on the new `main` commit to succeed before asking for the promote go; the guard refuses the promote dispatch until it has.

## After merge

1. Confirm the merge state with `gh pr view <pr> --json state`.
2. Run `estimate` `actual <pr>` (`skills/estimate/SKILL.md`) to record the real hours next to the estimate.
3. Run `finishing-a-development-branch` step 6 to clean up local worktrees and branches.
4. If the merge deploys to `<deploy-url>`, hand off to `smoke` once the new build is live.
5. If nothing deploys, this ends the Feature. When the config’s `retro` is `auto`, run the retro yourself without asking; otherwise ask "Run a retro?" and run it only on yes.

## Done when

- [ ] Every item in the pre-merge evidence checklist is verified for the exact head SHA
- [ ] `<tracker>` items are marked Done on the PR (and release scope checked if releasing)
- [ ] Merge completed with valid authority and without `--admin` or `--auto`
- [ ] Merge confirmed via `gh pr view --json state` and `finishing-a-development-branch` step 6 completed
