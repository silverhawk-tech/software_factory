---
name: review
description: Cross-provider code review of the local diff against origin/<base-branch> before opening a PR. Use at stage 5 after the local gate passes, or when asked to review local changes.
---

Two-axis, cross-provider review of `git diff origin/<base-branch>...HEAD` before opening a PR. Adapted from `mattpocock/skills` (`code-review`, MIT).

## 1. Prepare diff and context

- Confirm `git rev-parse origin/<base-branch>` resolves and `git diff origin/<base-branch>...HEAD` is non-empty; list commits with `git log origin/<base-branch>..HEAD --oneline`.
- **Spec source:** fetch the originating ticket via `tracker`, use a caller-supplied path, or match `docs/specs/`. If none exists, note "no spec available" and skip the Spec axis.
- **Standards source:** collect repo standards docs (`CODING_STANDARDS.md`, `CONTRIBUTING.md`, etc.) plus the smell baseline below. Repo rules override the baseline; skip anything lint or tooling already enforces.

## 2. Smell baseline (Standards axis)

Apply as labelled judgement calls when no repo rule overrides:

- **Mysterious Name:** name hides intent -> rename; if none fits, simplify the design.
- **Duplicated Code:** same logic shape in multiple hunks/files -> extract shared helper.
- **Feature Envy:** method uses another object's data more than its own -> move it there.
- **Data Clumps:** same fields/params travel together -> bundle into one type.
- **Primitive Obsession:** primitive standing in for a domain concept -> wrap in a small type.
- **Repeated Switches:** same type-dispatch cascade recurs -> replace with map or polymorphism.
- **Shotgun Surgery:** one logical change scatters edits across many files -> colocate in one module.
- **Divergent Change:** one module edited for unrelated reasons -> split by reason to change.
- **Speculative Generality:** unused abstractions or hooks -> delete and inline.
- **Message Chains:** long `a.b().c().d()` navigation -> hide behind one method on `a`.
- **Middle Man:** wrapper that only delegates -> call target directly.
- **Refused Bequest:** subclass ignores most inherited members -> use composition.

## 3. Dispatch cross-provider reviewer

First run `python3 hooks/dsconfig.py review`. `cross-provider` (the default with more than one provider): as below. `single-provider` (exactly one agent configured): use the same provider in a fresh read-only session on the higher model from `delegation`'s `models.md` ("Single-provider review tiers"), never the writer's model (the same model in a fresh session is not a review: ask the owner for the higher tier). This review is weaker (same blind spots): tell the reviewer to make the FIRST non-empty line of its output exactly `SINGLE-PROVIDER REVIEW (weaker: same provider, different model)`, copy it into the review record and the PR body, and record with `--writer-model` and `--reviewer-model`. Everything else below applies unchanged.

Select a reviewer from a **different provider** than the actual code writer (delegates included) and run one read-only review through `delegation` (CLI with an output file). After a Gemini review, run `git status` to confirm the working tree is clean.

Include the diff command, commit list, spec (if any), standards files, smell baseline, a **purpose line** (what the change is for and who runs it, so the reviewer judges against that), and these rules in the reviewer prompt:

- **Read-only:** never edit files, mutate index/branch state, or move `HEAD` (use a temporary `git worktree add` if inspecting another revision).
- **Finding format:** `SEVERITY file:line: why it matters; the fix`, with severity CRITICAL, HIGH, MEDIUM or LOW. First line is `<n> CRITICAL, <n> HIGH, <n> MEDIUM, <n> LOW` or `No findings`. Cap at 3 LOW; skip style and lint-enforced rules.
- **Severity by context:** product code, auth, data, PROD and money count as written. Local dev tooling, test helpers and scripts the manager runs count one level lower (a bug that would be HIGH in product code is MEDIUM there). Code that enforces a rule or gate (guards, hooks, merge/QA/stage records, secret or PROD checks) counts as written, never as tooling; only helpers whose failure cannot let a forbidden action through count one level lower. Pre-existing issues are at most MEDIUM, labelled pre-existing.
- **Every finding in one pass:** list every CRITICAL and HIGH finding this round (LOW stays capped), never only the first; a reviewer that stops at one finding costs extra rounds (retro 2026-12-09, #72 and #75).
- **Verdict line:** end with the verdict PASS or FAIL alone on the last line.
- **Evidence:** cite `file:line`, quote the code, and name the whole **bug class** with all instances.
- **Weakened tests:** list every existing test the diff removes, skips or loosens (a deleted case, a new skip or xfail, a looser assertion or expected value), each with `file:line` and whether the spec justifies it; an unjustified one is HIGH. Write `Weakened tests: none` when there are none.
- **Two axes:** report `## Standards` and `## Spec` separately; do not merge or rerank across axes.
- **Declined to judge:** end with `## Declined to judge` listing each considered-but-set-aside behavior and reason (or empty if none).
- **OCR checklist (required for code diffs, trial):** if `ocr` is on PATH, the reviewer uses skill `open-code-review-delegate` (`ocr delegate preview`, then `ocr delegate rule <files>`) and answers each rule it returns for the reviewable files. Skip it when the preview lists nothing reviewable (docs-only diffs) or `ocr` is missing; say which in the review record. Delegation mode only: never run `ocr review` or `ocr scan` (they need an API key). It adds to the axes and header above, never replaces them, and the reviewer is still a different provider than every writer. The review record states that OCR ran and whether it surfaced anything the baseline did not.

## 4. Verify, fix, and cap rounds

- Verify every cited `file:line` and symbol against the source; reject hallucinated claims.
- **Only CRITICAL or HIGH blocks**, after the context adjustment. The verdict is PASS when none remain. MEDIUM and LOW go under "Follow-ups" in the PR body and are not fixed in this PR unless trivial.
- Handle blocking findings with `receiving-code-review`. Fix the entire bug class, not a single line.
- **One review per head:** never rerun a review on the same head for a different verdict (the same as never rerunning CI for green). A fix is a new head: review only the fix diff.
- **Stop rule:** if CRITICAL or HIGH remains after one fix round, the writer reports to the manager before another round. The manager decides: fix, accept as a documented known limit, or split. The owner is asked only for a material decision.
- Convert recurring findings into a lint rule, automated test, or project review-checklist line.
- Write the review record for the PR body (single-provider: add the weaker header line): `writer provider+model`, `reviewer provider+model`, `rounds`, `verdict` (PASS when no CRITICAL or HIGH remains), `OCR` (ran and what it added, or skipped and why).
- Once the PR is open, record it for the exact head: `python3 hooks/stage-record.py record review <pr> --sha <40-hex head> --writer <every writer provider, comma-separated, delegates included> --by <reviewer provider> --evidence <reviewer output file>` (it refuses when the reviewer is also a writer; `guard-merge` refuses a merge without it). A push after the review voids the record: re-review and record again.

## Done when

- [ ] Cross-provider reviewer (single-provider mode: higher model of the same provider, headed as weaker) ran read-only on `git diff origin/<base-branch>...HEAD` (tree clean after Gemini).
- [ ] Every finding was verified against source and handled via `receiving-code-review` with the stop rule above.
- [ ] No CRITICAL or HIGH finding remains (or the manager decided: fix, documented known limit, or split); MEDIUM and LOW are under "Follow-ups" in the PR body.
- [ ] Review record (providers/models, rounds, verdict) is ready for the PR body.

## Judgement rules from the decision table (`hooks/sdlc-table.json`)

- **R18 the review record:** write each reviewer's actual scope and verdict separately. Never credit a verdict to a reviewer who did not give it, and never merge two reviewers' scopes into one pass; name the independence gap. Only the owner waives it.
