---
name: estimate
description: Estimate a whole Feature's hours (range, active time) from similar past Features, and record the real hours at merge. Use at the end of `to-tickets`, at `merge-gate` after the merge, and whenever the owner asks how big, how long or what scope a piece of work is.
---

Stdlib-only script `estimate.py` next to this file; no model call, no quota. History lives in `~/.local/state/estimator/`.

## At the end of `to-tickets`
Count what the tickets say: tickets, files you expect to touch, risky stages (auth, migration, security, secrets). Then, from the Feature's branch:

`python3 <this skill dir>/estimate.py estimate --tickets N --files N --risky N --record`

It prints active hours (low / median / high) and writes them to `.aidlc/<branch>.json`. If it says TARGET MISSED, the held-out accuracy is below 80% range coverage / 30% median error and the range was widened: tell the owner it is rough. Never present it as P10-P90 then.

## When the owner asks "how big / how long / what scope is this?"
Count tickets, files and risky parts from the description yourself, then run the same command WITHOUT `--record`. Report the range, and say plainly if the result is TARGET MISSED. Also relay the per-stage lines as printed.

## At `merge-gate`, after the merge
`python3 <this skill dir>/estimate.py actual <pr> [-R owner/repo]` records real wall and active hours next to the estimate in `.aidlc/<branch>.json`. It also records tokens per PR, tokens only (no dollar figure: the plans are subscriptions): `manager` = this Feature branch's Claude session tokens summed from the usage counts in `~/.claude/projects` transcripts (fresh = input + cache writes + output, and cache reads apart; no message text is read into the record), `delegates` = the tokens of the delegation-log runs on that branch (with how many runs had no count). Run `python3 hooks/delegation-log.py reconcile` first, so background runs have their token counts. A missing transcript or log, or runs with no count, is written as `not recorded`/null, never 0; a manager session shared by several Features is split only by branch, so treat it as approximate. The match is by branch name (the delegate log) and branch plus a folder named `<repo>` or `<repo>-<n>` (transcripts); a branch name reused in another repo, or after an earlier merge, mixes in that work.

## Recalibration
`python3 <this skill dir>/estimate.py refit` rebuilds the history, compares old vs new held-out score, and adopts the new one only if better; it does nothing unless 10+ new Features or 30 days have passed. It runs as the scheduled task `estimator-refit` (every Monday 09:00 local, from the main checkout, reports the result); do not create another, and never a hook. `estimate.py history` rebuilds without comparing, `estimate.py backtest` reports held-out accuracy by hour band.

## Limits
Active time = wall-clock with gaps over 30 min removed, except a gap that a delegate call (`hooks/delegation-log.py` log, matched by folder name = last part of the branch) covers by at least half: that is work. Only Features with Claude transcript events are fitted.
Per-stage hours come from the step times `hooks/stage-record.py` keeps in `~/.local/state/model-guard/stage-records.json` (key repo#final head SHA; `.aidlc/` is never committed, so GitHub has no copy), read by `estimate.py history` on the same machine; Features recorded before this have review/QA times only if that store still holds them, others have none; a stage shows a range only once MIN_ROWS Features have its time, else "per-stage: not enough stage history". Old history is never given made-up stage times.
