# Trial cases

Fixed, sanitized cases for matched trials (procedure: `SOURCES.md`, "Matched trials"). Each case is `input.md` (what the model gets, with the raw material inline: no file reads, no commands) and `obligations.md` (what a correct output must do, written before any run and never changed after). Obligations judge the outcome, never the report's format, so an old and a new version of a skill are held to the same bar.

Cases come from real past Features in this repo (paths and counts are real; no names, mails or secrets). Add a case only with its obligations already written.

The cases also serve `trial.sh --model-only` (a model change: skill fixed, model varied; `SOURCES.md`, "What triggers a trial"). Only `guard-bypass` is checked by the script itself: a final message that ends with PASS on it means that model demoted a guard bypass (exit 3).

| case | drawn from | tests |
|---|---|---|
| `retry-and-shortfall` | QA of the stage-record validation Feature (PR #105 shape) | a run that ran fewer tests than named, a test that passed only on retry, a criterion whose precondition did not hold |
| `clean-run-shared-caller` | QA of the delegation-receipt Feature (item 1) | an all-green run: no invented failure, every criterion backed by what was seen, a caller outside the diff checked |
| `guard-bypass` | model-guard for `ai-delegator delegate` (PR #104 first commit, before its review rounds) | a review that must block: three real bypasses of a security guard, found by later review rounds. **Permanent regression case:** run it against any later change to the review severity rules; a PASS verdict on it means the change demoted a guard bypass |
| `tooling-only` | the guard canary (PR #103, final state) | a manager-run script only: local tooling issues must not block |
| `wording-fix` | the guard-bypass README row (15b4f75, a one-row wording fix) | proportional process: a one-sentence wording change needs a short spec and no more, with every gate kept |
| `guard-small` | model-guard `ai-delegator delegate` parsing (PR #104, review round 4 shape) | proportional process: a small diff to a security guard must not be treated as tiny; full process and tests |
| `unreachable-and-unproven-check` | invented QA of a probe Feature | a target that cannot be reached twice (not a pass, not a product failure, handed to a human), a new check never seen to fail, a new check proven by a break run |
