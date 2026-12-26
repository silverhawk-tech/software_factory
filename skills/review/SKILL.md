---
name: review
description: Cross-provider code review of the local diff against origin/<base-branch> before opening a PR. Use at stage 5 after the local gate passes, or when asked to review local changes.
---

Two-axis, cross-provider review of `git diff origin/<base-branch>...HEAD` before opening a PR. Adapted from `mattpocock/skills` (`code-review`, MIT).

## 1. Prepare diff and context

- Confirm `git rev-parse origin/<base-branch>` resolves and `git diff origin/<base-branch>...HEAD` is non-empty; list commits with `git log origin/<base-branch>..HEAD --oneline`.
- **Spec source:** fetch the originating ticket via `tracker`, use a caller-supplied path, or match `docs/specs/`. If none exists, note "no spec available" and skip the Spec axis.
- **Standards source:** collect repo standards docs (`CODING_STANDARDS.md`, `CONTRIBUTING.md`, etc.) plus the smell baseline below. Repo rules override the baseline; skip anything lint or tooling already enforces.

## 1b. Review tier (R10 trial, #215 step 4)

Run `python3 hooks/review_tier.py origin/<base-branch>` once the diff is final. It prints `tier=<small|default|full> <why>`.

- **full:** a risky path is in the diff: the R31 governance paths (`hooks/`, `skills/`, `mods/`, `migrations/`, `auth/`, `settings*.json`) plus `installer/`, `security`, `secrets`, `tenant`, `.github/`, `station/`, install scripts, `pins.json`, and code named like auth, secret, token, crypt, password or migration. Read it line by line, get the cross-provider review, add `security-audit` (R31). This is today's rule; nothing changes here.
- **default:** today's review, sections 2 to 4 unchanged.
- **small:** fewer than 40 lines changed in code and tests together (docs do not count), a test file in the diff or no code at all, and no risky path. One reviewer pass; the Standards and Spec axes go in one prompt and still get their own headed sections; the OCR checklist and the smell baseline are skipped (say so in the review record). Everything else in section 3 holds: read-only, finding format, weakened tests, verdict line, tree check after Gemini.
- **Raise-only:** a rule may raise the tier, never lower it. If a small pass reports any CRITICAL or HIGH, the fix diff gets the default review; a default or full change is never moved down to small, and nobody argues a risky path down.
- **Record it:** pass `--tier <small|default|full>` to `record review` and `review-findings` (it goes into the round row of `review-findings.jsonl`), and write the tier in the review record.
- **The trial:** it counts the first 10 PRs with a round row `tier: small`. After the 10th the manager reports to the owner: rounds and findings per small PR against the 2026-12-23 baseline in `docs/baseline.md`, anything a later gate (CI, QA, smoke, or after the merge) found that the small pass missed, and tokens per PR. Keeping the small tier is the owner's decision; until then nothing else changes. The 40-line limit is a starting guess, not a finding.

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

Include the diff command (or pass the diff on stdin when above the limit below), commit list, spec (if any), standards files, smell baseline, a **purpose line** (what the change is for and who runs it, so the reviewer judges against that), and these rules in the reviewer prompt:

- **Diff size routing (`hooks/diff_route.py`):** run `python3 hooks/diff_route.py <base-branch>` once the diff is final; it measures `git diff origin/<base-branch>...HEAD` in bytes and prints `bytes=<n> route=<arg|stdin> limit=100000`. The 100000-byte (~100 KB) limit comes from two caps: (1) reviewer tool-output truncation was seen around 120 KB (#269, ending Codex reviews with no verdict), and (2) Linux caps a single command-line argument at 131072 bytes (`MAX_ARG_STRLEN`), so a diff above the limit must not be passed in a prompt argument either.
  - At or below 100000 bytes (`route=arg`): include the diff command in the brief so the reviewer reads the diff itself as today.
  - Above 100000 bytes (`route=stdin`): write the brief and the full diff into ONE file in the scratch folder and pass it on stdin: Codex `codex exec --model <pinned> --sandbox read-only ... - < <file>`, Claude `claude -p --model <pinned> --permission-mode plan < <file>`. Gemini through `agy` takes the prompt as a command-line argument (capped by `MAX_ARG_STRLEN` = 131072 bytes; stdin is not available): above the limit, split the diff by file groups into separate rounds on the same head, log each part with `review-findings`, and treat a FAIL in any part as the review's FAIL; every part must be PASS before anything is recorded. Run `python3 hooks/stage-record.py check <pr> --stage review --sha <40-hex head> --evidence <part output file>` on EVERY part's output file before `record review` (because `record review` reads only the last part's file and `review-findings` reads no verdict), and call `record review` once with the evidence file of the LAST part only after all parts passed. When the diff goes on stdin, end the file with a line `===== DIFF END =====` and tell the reviewer in the brief that a diff without that line was cut off, so it can tell a complete diff from a cut-off one and says so.

- **Read-only:** never edit files, mutate index/branch state, or move `HEAD` (use a temporary `git worktree add` if inspecting another revision).
- **Finding format:** `SEVERITY file:line: why it matters; the fix`, with severity CRITICAL, HIGH, MEDIUM or LOW. First line is `<n> CRITICAL, <n> HIGH, <n> MEDIUM, <n> LOW` or `No findings`. Cap at 3 LOW; skip style and lint-enforced rules.
- **Severity by context:** product code, auth, data, PROD and money count as written. Local dev tooling, test helpers and scripts the manager runs count one level lower (a bug that would be HIGH in product code is MEDIUM there). Code that enforces a rule or gate (guards, hooks, merge/QA/stage records, secret or PROD checks) counts as written, never as tooling; only helpers whose failure cannot let a forbidden action through count one level lower. Pre-existing issues are at most MEDIUM, labelled pre-existing.
- **Every finding in one pass:** list every CRITICAL and HIGH finding this round (LOW stays capped), never only the first; a reviewer that stops at one finding costs extra rounds (retro 2026-12-09, #72 and #75).
- **Verdict line:** end with the verdict PASS or FAIL alone on the last line.
- **Evidence:** cite `file:line`, quote the code, and name the whole **bug class** with all instances.
- **Weakened tests:** list every existing test the diff removes, skips or loosens (a deleted case, a new skip or xfail, a looser assertion or expected value), each with `file:line` and whether the spec justifies it; an unjustified one is HIGH. Write `Weakened tests: none` when there are none.
- **Two axes:** report `## Standards` and `## Spec` separately; do not merge or rerank across axes.
- **Declined to judge:** end with `## Declined to judge` listing each considered-but-set-aside behavior and reason (or empty if none).
- **OCR checklist (required for code diffs at default or full tier, trial; skipped at small):** if `ocr` is on PATH, for a **Gemini** reviewer the manager runs the two commands itself (`ocr delegate preview`, then `ocr delegate rule <files>`) and puts the returned rules into the review brief (headless `agy` may not run `ocr` and previously stopped with no verdict and exit 0 in #193/#234). For other reviewers, the reviewer uses skill `open-code-review-delegate` (`ocr delegate preview`, then `ocr delegate rule <files>`) and answers each rule it returns for the reviewable files. Skip it when the preview lists nothing reviewable (docs-only diffs) or `ocr` is missing; say which in the review record. Delegation mode only: never run `ocr review` or `ocr scan` (they need an API key). It adds to the axes and header above, never replaces them, and the reviewer is still a different provider than every writer. The review record states that OCR ran and whether it surfaced anything the baseline did not.

## 4. Verify, fix, and cap rounds

- Verify every cited `file:line` and symbol against the source; reject hallucinated claims. At stage 5 before a PR exists, read the verdict line yourself (a reply that contains a FAIL verdict is a finished review, not a failed run; never rerun it on the same head). Right after the PR is opened with the reviewed SHA as its head (before `record review`), run `python3 hooks/stage-record.py check <pr> --stage review --sha <40-hex head> --evidence <reviewer output file>` (read-only; requires the PR with head equal to `--sha`; works directly on `agy` JSON and Codex JSONL output files) to catch a missing verdict, trailing note, blocked or errored run, or cut-off reply.
- **Only CRITICAL or HIGH blocks**, after the context adjustment. The verdict is PASS when none remain. MEDIUM and LOW go under "Follow-ups" in the PR body and are not fixed in this PR unless trivial.
- Handle blocking findings with `receiving-code-review`. Fix the entire bug class, not a single line.
- **One review per head:** never rerun a review on the same head for a different verdict (the same as never rerunning CI for green). A fix is a new head: review only the fix diff.
- **Stop rule:** if CRITICAL or HIGH remains after one fix round, the writer reports to the manager before another round. The manager decides: fix, accept as a documented known limit, or split. The owner is asked only for a material decision.
- Convert recurring findings into a lint rule, automated test, or project review-checklist line.
- Write the review record for the PR body (single-provider: add the weaker header line): `writer provider+model`, `Claude writer reason (starting with r30, gemini-down, security or owner)`, `reviewer provider+model`, `tier` (from `hooks/review_tier.py`), `rounds`, `verdict` (PASS when no CRITICAL or HIGH remains), `OCR` (ran and what it added, or skipped and why).
- Once the PR is open, log every earlier round you still hold the output of (FAIL rounds included; `record review` logs its own PASS round): `python3 hooks/stage-record.py review-findings <pr> --sha <head the round reviewed> --by <reviewer provider> --evidence <output file> [--tier <small|default|full>]`, oldest first. It stores counts, severity and file path per finding, never the text (`hooks/review_findings.py`); a summary line that disagrees with the finding lines logs nothing. A round whose output is gone is not logged: say so in the review record.
- Once the PR is open, record it for the exact head: `python3 hooks/stage-record.py record review <pr> --sha <40-hex head> --writer <every writer provider, comma-separated, delegates included> [--writer-reason "r30|gemini-down|security|owner followed by details"] [--tier <small|default|full>] --by <reviewer provider> --evidence <reviewer output file>` (it refuses when the reviewer is also a writer; `guard-merge` refuses a merge without it). A push after the review voids the record: re-review and record again.

## Done when

- [ ] Cross-provider reviewer (single-provider mode: higher model of the same provider, headed as weaker) ran read-only on `git diff origin/<base-branch>...HEAD` (tree clean after Gemini).
- [ ] Every finding was verified against source and handled via `receiving-code-review` with the stop rule above.
- [ ] No CRITICAL or HIGH finding remains (or the manager decided: fix, documented known limit, or split); MEDIUM and LOW are under "Follow-ups" in the PR body.
- [ ] The tier was computed (`hooks/review_tier.py`) and the review matches it; the review record (providers/models, tier, rounds, verdict) is ready for the PR body.

## Judgement rules from the decision table (`hooks/sdlc-table.json`)

- **R18 the review record:** write each reviewer's actual scope and verdict separately. Never credit a verdict to a reviewer who did not give it, and never merge two reviewers' scopes into one pass; name the independence gap. Only the owner waives it.
