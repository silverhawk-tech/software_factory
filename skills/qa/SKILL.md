---
name: qa
description: Run Stage 8 QA (functional, regression, UI visual/geometry, and clean-VM installer/restore checks) on the final reviewed commit before merge.
---

Stage 8 verification gate, separate from code review (`review`). Run all applicable checks on the **final reviewed commit** (`HEAD`). If any code changes after QA, rerun the affected and regression checks on the new `HEAD`.

If delegating QA execution, use `delegation` (keep long-running suites under manager control). The QA brief quotes owner-approved wording verbatim or points to its source file; QA checks against that source, not against the brief's paraphrase.

- Not run in the docs lane (`stage-record.py status` prints `lane docs`; `hooks/lane.py`): the gate computes it from the PR's files, not the agent.
- Start QA only after CI is green on the exact `HEAD` SHA; never run it in parallel with CI.
- Before launching QA run `python3 hooks/stage-record.py preflight <pr> --criteria <ids file> --surfaces <surfaces file>` (the file is the saved output of `surfaces <pr>` on the final head): it fails early when the criteria file holds more than bare ids or the surface list is stale or incomplete (`--brief <file>` also warns on `git checkout|restore|stash`), instead of after a full QA run.
- Fill every QA brief from `skills/qa/brief-template.md` (delegated QA runs use task type `command-required`).
- Every QA brief has a **"By design, do not flag"** section copied from the spec (or the PR body in the light lane) (behaviour that looks like a defect but is intended, for example a warn-then-acknowledge 409 or an optional field). Check steps use role or label selectors, not literal text or CSS.
- Name the exact test set and its count in the brief (the full suite, or the affected set on a rerun); where the project has `scripts/prepush.sh`, name that script instead of a retyped list of commands, set `XDG_STATE_HOME` and `XDG_CACHE_HOME` inside `<worktree>/.qa-scratch/` while keeping `TMPDIR` outside the checkout (with `TMPDIR` inside the checkout, `scripts/prepush.sh` fails its installer checks with false `LEAK: installer/test_blocks.py` errors), and read its last line (a `not run` step is not a pass: say which). A result that ran fewer than named is a FAIL, never a PASS (retro 2026-12-09: Codex QA ran 6 or 13 of 16, three times).
- **Prove each new check can fail.** For every check added or changed in this Feature (a test, assert, grep, selector, script), the run output must hold a red run of it: in a throwaway worktree, change what the check guards (add the forbidden line, remove the required one), run the check, see it fail, restore, see it green. Cite the red run's `file:line` in that criterion's `evidence`. "Never seen red" means the output has only the green run: a check that passes and was never shown to fail proves nothing, so that criterion is `NOT TESTED` with the reason `check never seen to fail`, never `pass`, even though the check printed ok.
- **Sandbox-safe briefs (Codex QA can write only the worktree and its own scratch; `.git` and `/tmp/claude-...` are outside its writable area).** (1) Put the scratch folder and evidence files in the gitignored folder `<worktree>/.qa-scratch/` inside the worktree (listed in `.gitignore`), never in `/tmp/claude-...`. Keep `TMPDIR` outside the checkout (never point `TMPDIR` at `.qa-scratch/`, because with `TMPDIR` inside the checkout `scripts/prepush.sh` fails its installer checks with false `LEAK: installer/test_blocks.py` errors); `XDG_STATE_HOME` and `XDG_CACHE_HOME` may point inside `<worktree>/.qa-scratch/`. (2) **Pre-QA write probe:** before spending the full QA brief, run a tiny Codex probe that writes one file inside `<worktree>/.qa-scratch/`, reads it back, and prints its content; if the probe fails, fix the brief or report the sandbox limit instead of launching the full QA run. (3) Red runs restore by file copy from a pristine copy taken before the first mutation, never `git checkout`/`restore`/`stash`: `skills/qa/red-run.py` does it and prints `RESTORED`/`NOT RESTORED`; the tester checks that line before the next step. (4) Every live step is a checked-in script (repo or QA kit); the brief names it and its expected output, the tester runs it and reports exit code and output. Retyped inline commands lose quoting (PR 138: a JSON argument plus an empty-string argument dropped one); inline only for one-word checks. (5) Run `preflight ... --brief <brief file>` to catch `git checkout|restore|stash` in a brief (warns), and run `python3 hooks/stage-record.py check <pr> --stage qa --sha <40-hex> --evidence <result file> --criteria <ids file>` as soon as QA finishes (works directly on `agy` JSON and Codex JSONL output files) before `record qa`.
- **A FAIL never rewords a criterion.** After a QA FAIL the session sends the finding to the manager before touching any criterion, receipt id or criterion text. A criterion changes only when the manager agrees it was wrong, and the change is recorded in the PR body (retro #124: three criteria reworded mid-QA, one real defect nearly reworded away).
- **Cannot reach is its own outcome.** A target the check could not reach (host down, connection refused, timeout, missing credential or fixture, tool absent) is `NOT TESTED` with `evidence` starting `cannot-reach:` and the error line. It is not a pass, and not a product failure: never say the target works or is broken. Retry once, the same way, and cite both attempts. If the second also cannot reach, stop and hand it to a human: the report names the owner (via the manager) as the one who must reach the target or waive the item in `waived`, and says what is needed (the host, credential or fixture). Never retry more than once, never substitute a mock and call it a pass. The verdict stays off `PASS` until the owner has acted; the report's last line is still `PASS` or `FAIL` alone, and `NOT TESTED` is only ever a per-item outcome, never the verdict.
- The result is the **QA receipt**: one ` ```qa-receipt ` JSON block in the QA report, then the verdict `PASS` alone as the last line. `record qa` checks it and refuses a bad one (no free-text fallback: a report without a receipt cannot be recorded). Evidence comes from the run itself; every "no X" claim names the check that proved it.

```qa-receipt
{"tests": {"expected": 16, "observed": 16},
 "criteria": [{"id": "AC1", "outcome": "pass", "evidence": "run.txt:41"}],
 "surfaces": [{"path": "hooks/stage-record.py", "outcome": "pass", "evidence": "run.txt:77"}],
 "waived": [{"item": "AC4", "reason": "owner waived in chat; cause: Codex retyped an inline command, quoting broke; gap: #140"}]}
```

  - `tests`: the count the brief named and the count the run observed; observed below expected is refused.
  - `criteria`: every acceptance criterion, none dropped, each with an `outcome` and an `evidence` pointer on every item (file:line of the raw output; for a waived `NOT TESTED`, point at the waiver). The ids must equal the `--criteria` file: a missing or extra id is refused.
  - `surfaces`: every file in `git diff --name-only origin/<base>...<head>` plus every non-markdown file at the head that really references a changed file (shared callers: its path, its name from a file in the same directory, or a Python `import` of it); `python3 hooks/stage-record.py surfaces <pr>` prints the exact list for the QA brief and `record qa` computes the same list itself; both must run inside the checkout (no `-R` elsewhere); one entry per path, same outcomes. A missing one is refused.
  - `outcome` is `pass`, `fail`, `failed-then-recovered` (add `first_failure`: the evidence of the original failure; a retry that passed is never a plain `pass`), `premise-not-met` (the check's precondition did not hold; say so in `evidence`), or `NOT TESTED`.
  - `fail` and `NOT TESTED` (including `cannot-reach:` and `check never seen to fail`) are refused unless `waived` names the item with a reason from the owner.
  - **Every waiver traces its cause.** Each `waived[]` entry's `reason` carries `cause: <one-line root cause>` and either `gap: #<n>` (a ticket that closes the gap) or `gap: none, because <reason>`; `record qa` refuses an entry missing either part, even one on a passing item. Examples: PR 138 AC4 `cause: Codex retyped an inline command's quoting; gap: #140`; PR 132 check-models surface `cause: brief did not point XDG_STATE_HOME at a scratch dir, so the stamp write hit a read-only path; gap: #140`. `failed-then-recovered` and `premise-not-met` are recorded and listed in the record (`not_clean`), never folded into a bare PASS.
- Record the result against the exact `HEAD` SHA with `python3 hooks/stage-record.py record qa <pr> --sha <40-hex head> --by <provider> --evidence <result file> --criteria <ids file>` (`--criteria` is one acceptance-criterion id per line, written by the manager from the spec, tickets or (light lane) PR body before QA, never by the QA run; the receipt must list exactly those ids; it refuses unless CI is green on that SHA; `guard-merge` refuses a merge without it; a waiver is `... waive qa <pr> --sha <sha>`, only after the owner says so in chat).

- **Journeys** (QA kit, `skills/qa-setup`): the receipt may carry `"journeys": [{"surface": "api", "persona": "...", "scenario": "...", "env": "mock|local-real|dev|preview", "journey": "what the user sees", "outcome": "<as above>", "evidence": "file:line"}]`. `surface` is from the project's `qa-surfaces.json`. `record qa` lists in `not_clean` (warn mode, never refuses): a surface the diff reaches with no journey, a `real_env_required` surface whose journeys are all `mock`, a `cannot-reach` journey counted as a pass, a failed or NOT TESTED journey with no waiver.

## Functional & Regression

- Run the full relevant regression suite on the reviewed commit.
- Exercise critical user journeys end-to-end with real functional verification, not unit tests or mocks alone.
- Confirm expected behavior across role boundaries, error paths, and edge cases.

## UI Visual & Geometry QA

Required whenever a change affects user-visible UI; DOM/functional tests alone do not pass this gate. Use the `impeccable` skill (audit/critique) for the visual review where it is installed.

- **Real browser rendering:** Inspect the live rendered UI, not source code alone. Verify role shell/navigation, visual hierarchy, accessibility, and loading/empty/error/interaction states with zero unexpected console or network errors.
- **Geometry assertions:** Assert bounding-box layout (stage coverage, alignment, no overlaps, no clipping) with active banners/toasts present and nothing covering the target surface.
- **No transform-centring on oversize layers:** Use plain offsets or `margin: auto` instead of `transform: translate(-50%, -50%)` (prevents GPU/compositor offset bugs).
- **Viewports & directions:** Capture and inspect real screenshots across wide, desktop, and phone widths in both LTR and RTL:

| Tier | Widths | Directions |
|---|---|---|
| Wide | `2560x1440` | LTR, RTL |
| Desktop | `1440x900`, `1280x800`, `1024x768` | LTR, RTL |
| Phone | `375x812`, `320x568` | LTR, RTL |

- **Side-by-side design review:** Have the owner of the approved design/mockup compare the real screenshots side-by-side against the design to catch typography, native-control styling, button prominence, or unapproved design drift.

## Installers, Uninstallers & Restore Runbooks

Required when adding or modifying setup scripts, uninstallers, or backup/restore runbooks.

- Test on a **clean VM or isolated container**, never only on a dirty dev host or by code review.
- Verify dry-run/preflight, full install, self-check/smoke, failure rollback, and clean uninstall/purge (including service and user cleanup).
- Rehearse backup/restore runbooks end-to-end with timing and verify restored state.

## Done when

- [ ] Functional and regression checks pass on the final reviewed `HEAD` SHA.
- [ ] The QA receipt lists every acceptance criterion and every surface with an outcome and evidence, and `record qa` accepts it.
- [ ] For UI changes: bounding-box geometry asserts and real screenshots pass at wide, desktop, and phone widths in LTR and RTL, with no oversize-layer transform-centring.
- [ ] For UI changes: side-by-side comparison with the approved design is completed and approved by the design's owner.
- [ ] For installer/runbook changes: clean-VM or container execution of install, rollback, uninstall, and restore passes.
- [ ] No code edits occurred after the final passing QA run (or QA was rerun on the new `HEAD`).

## Judgement rules from the decision table (`hooks/sdlc-table.json`)

- **R20 "checked off" without a run:** keep a gate, rollback or live-behaviour item open until it was exercised. Say what was documented vs demonstrated (rollback, live probe, live smoke); a changed script that was only syntax-checked is not QA. Only an exception or a disruptive live test goes to the owner.
