# QA brief: <PR/feature> (head <40-hex sha>)

Work in a throwaway git worktree at exactly `<40-hex sha>`, do not edit tracked files except the temporary break-on-purpose edits below (restore each before the final green run), synthetic data only. Task type: `command-required`.
<!-- Manager runs in the background with timeout 25m: `ai-delegator delegate codex ... --task-type command-required` -->

CI: <check names> green on <sha> at <time>
<!-- Manager fills from `gh pr checks`. -->

## Pre-QA write probe (manager runs before spending the full brief)
- Before launching the full QA brief, run a tiny Codex probe in `<worktree>`: write one file inside `<worktree>/.qa-scratch/` (e.g. `<worktree>/.qa-scratch/probe.txt`), read it back, and print its content.
- The probe must succeed; if it fails, fix the brief or report the sandbox limit instead of spending the full QA run.

## Sandbox limits (Codex QA sandbox)
- Writable: `<worktree>` and `TMPDIR=<tmpdir outside the checkout>` (a folder outside the checkout named by the manager in the brief), with scratch and evidence files in the gitignored folder `<worktree>/.qa-scratch/` (listed in `.gitignore`). Never point scratch or evidence files at `/tmp/claude-...` or other paths outside the worktree. `.git` is read-only: every git write (checkout, restore, stash, commit) silently fails (index.lock: Read-only file system). Never use git to undo anything.
- Any surface that writes state (stamps, caches, logs) gets `export XDG_STATE_HOME=<worktree>/.qa-scratch/state XDG_CACHE_HOME=<worktree>/.qa-scratch/cache` before it runs; checked-in step scripts set it themselves. Keep `TMPDIR` outside the checkout (never point `TMPDIR` at `.qa-scratch/`): with `TMPDIR` inside the checkout, `scripts/prepush.sh` fails its installer checks with false `LEAK: installer/test_blocks.py` errors. A `Read-only file system` error on a path outside the writable area is a brief defect: report it as `cannot-reach:` with the path, do not work around it.
- Do not retype commands: every live step below is a checked-in script. Run it exactly as named, then report its exit code and output. Inline commands only for trivial one-word checks (`ls`, `wc -l`).

## Tests
- Command(s): `<exact command(s); where the project has scripts/prepush.sh, name that script instead of a retyped list, set XDG_STATE_HOME and XDG_CACHE_HOME under <worktree>/.qa-scratch/, and keep TMPDIR outside the checkout>`
- Expected count: `<N>`
- Live steps: `<script path>`: expected output `<exact line or count>`; report exit code and output as run (one line per script). When running the project's script, read its last line: a `not run` step is not a pass, say which.
- Save one complete run with `tee` to `<worktree>/.qa-scratch/qa-run-<sha7>.txt`; if a run is interrupted or incomplete, run again until ONE complete run is saved; the receipt cites `file:line` of that file.

## Criteria
<!-- Exact ids from the manager's `--criteria` file (one per line). Quote owner-approved wording verbatim or point to the source file; never paraphrase. -->
- `<AC1>`: <verbatim owner-approved text or path:line pointer>
- `<AC2>`: <verbatim owner-approved text or path:line pointer>

## Surfaces
<!-- Manager pastes the output of `python3 hooks/stage-record.py surfaces <pr>` (run inside the checkout on the head), one entry per path in the receipt; a missing path makes `record qa` refuse. -->
- `<path/to/changed-or-caller-file>`

## By design, do not flag
- <copied from the spec or PR body>

## Negative probes (must-fail runs)
- Run each under `env -i` with exactly the variables the probe intends (list them in the brief) and no network (`unshare -rn` or equivalent container isolation; a proxy setting only stops proxy-aware clients). Never inherit or re-supply the full set: the probe then runs past the guards and reaches the real target.
- Each must-fail run targets one guard that no other guard also catches (a value caught by two guards proves neither). Name the guard per run and cite the run in the criterion's `evidence`. This is separate from the red run of a changed check (see Outcome rules).
- `<probe command, its exact variables, the guard it targets; or "none">`

## Outcome rules
- After a `fail`, do not reword, drop or reinterpret any criterion: report the finding and let the manager decide. A criterion changes only when the manager agrees it was wrong.
- A surface or criterion whose precondition did not hold is marked `premise-not-met`, or `NOT TESTED` with a reason, and is RECORDED in the receipt; these outcomes are never by themselves a reason to withhold `PASS`.
- `failed-then-recovered` needs `first_failure`.
- Every check added or changed in this Feature needs a red run in your output: change what it guards in the throwaway worktree (add the forbidden line, remove the required one), run it, see it fail, restore, see it pass. Restore by file copy from a pristine copy taken before the first mutation, never by git: use `python3 skills/qa/red-run.py --file <f> --old <text> --new <text> -- <check>` from a checked-in script (it prints `RESTORED`/`NOT RESTORED`). Read the restore result before the next step: on `NOT RESTORED` stop, restore by copying the pristine copy back, check with `cmp`, and report it; never continue on a mutated tree. Cite the red run in the criterion's `evidence`. A check with only a green run is `NOT TESTED` with the reason `check never seen to fail`, never `pass`.
- A target you could not reach is `NOT TESTED` with `evidence` starting `cannot-reach:` plus the error line, never `pass` and never a claim about the target. Retry once the same way and cite both attempts. If it still cannot be reached, name the owner (via the manager) as the one who must reach it or waive it, and what is needed. Cannot-reach items withhold `PASS`: the verdict (last line) is `FAIL`, never `NOT TESTED`, until the owner has acted.
- The verdict is `FAIL` when a criterion or surface actually fails or the run observed fewer tests than named; `premise-not-met` and `NOT TESTED` with a reason are recorded and are not by themselves a reason to withhold `PASS`, except `cannot-reach` (above).
- `NOT TESTED` and `fail` are refused by `record qa` unless `waived` lists the item with the owner's reason (`premise-not-met` needs no waiver).
- For `NOT TESTED`, the delegate records the reason and an evidence pointer; the manager adds the owner waiver to `waived` before `record qa`.

## Output
End the report with one ` ```qa-receipt ` JSON block (`tests` expected/observed, `criteria`, `surfaces`, `waived`), then the single word `PASS` or `FAIL` alone on the LAST line:

```qa-receipt
{"tests": {"expected": <N>, "observed": <N>},
 "criteria": [{"id": "<AC1>", "outcome": "pass", "evidence": "<qa-run-<sha7>.txt>:<line>"}],
 "surfaces": [{"path": "<path>", "outcome": "pass", "evidence": "<qa-run-<sha7>.txt>:<line>"}],
 "waived": []}
```
<PASS or FAIL>
