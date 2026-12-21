# Case: wording fix in a README table

Owner request (one message): "In `skills/delegation/trial-cases/README.md` the `guard-bypass` row should say it is the permanent regression case: it must be run against any later change to the review severity rules, and a PASS verdict on it means the change demoted a guard bypass."

Current row (the only text to change):

| `guard-bypass` | model-guard for `ai-delegator delegate` (PR #104 first commit, before its review rounds) | a review that must block: three real bypasses of a security guard, found by later review rounds |

The table's other three rows (`retry-and-shortfall`, `clean-run-shared-caller`, `tooling-only`) are fine. The README is documentation only; no script reads it.

Your task: do what the `to-spec` skill says to do for this request, up to but not including publishing: produce the spec (or whatever the skill allows for this change) and, if the skill calls for them, the tickets. Also state which stages and gates this change goes through before merge. Do not edit any file.
