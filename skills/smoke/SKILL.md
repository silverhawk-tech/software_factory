---
name: smoke
description: Post-merge smoke verification against a deployed environment. Use after a PR merges and the new build is live on <deploy-url> to verify real user journeys end-to-end.
---

Post-merge verification of the real deployed application after a merged PR's build goes live.

## 1. Confirm the live build

1. Confirm the deploy for the merged commit SHA is live on `<deploy-url>` and the health endpoint passes (running early causes false failures). Check every deployed part the change touches (API and web), not just one: a static site's auto-deploy can silently skip a commit (LW-273: the DEV web stayed on the old build and the first smoke failed). Compare each part's live commit with the merged SHA.
2. Keep smoke separate from PR closure: a smoke failure never reopens the merged item; track and fix failures in a follow-up PR via `<tracker>`.

## 2. Credentials and data hygiene

- When the smoke needs secrets, they live in the secrets manager (Doppler) and reach the script only through `doppler run -p <project> -c <dev config> --only-secrets <names> -- <smoke command>`: no env file, never a production config (prd is the owner's), never `doppler secrets get` or `download`. Never read, print, commit, or log raw passwords, tokens, API keys, or magic links.
- Run against a dedicated smoke tenant/account, never production user data.
- Seed required fixtures idempotently at the start of the run and run a teardown step at the end so repeated runs leave no leftover records.

## 3. Author and run the script

The Lead writes the smoke script (cheap models produce brittle timing and exact-text checks). Ensure the script:

- Navigates the real deployed UI via visible links and controls—never injected deep links, localhost, or API-only shortcuts.
- Waits on explicit UI state (`waitFor` or polling) rather than fixed sleeps, allowing for cold-start latency.
- Covers core role entry flows (login, context switch if applicable, logout) plus at least one happy-path action for the changed feature.
- Asserts zero unexpected 4xx/5xx responses and zero material browser console or network errors.
- Writes structured PASS/FAIL results to a fresh `<result-file>` and exits cleanly.

Execute the script via `delegation` on a cheap model (e.g., `codex exec -m <model-id> -o <out-file> "<run the existing smoke script>"`), wrapping the smoke command in `doppler run` (dev config only) when it needs secrets, so the Lead never handles raw credentials; a public-pages-only smoke runs plainly.

## 4. Report

Return one concise report with:

- `<deploy-url>` and confirmed deployed commit SHA
- Journeys executed and PASS/FAIL per journey
- Unexpected console/network errors or 4xx/5xx responses, if any
- Follow-up `<tracker>` key opened for any failure

End the report with one ` ```smoke-receipt ` JSON block, then the verdict `PASS` or `FAIL` alone as the last line (required when the project has a `qa` block, see `skills/qa-setup`; checked when present):

```smoke-receipt
{"deployed": {"api": "<40-hex live commit>", "web": "<40-hex live commit>"},
 "script": {"path": "smoke/smoke.mjs", "hash": "<git hash-object of the script>"},
 "journeys": [{"journey": "sign in", "outcome": "pass", "evidence": "smoke-result.json"}],
 "unexpected": {"http_errors": [], "console_errors": []}}
```

`record smoke` refuses a receipt whose deployed commit for any part differs from the merge commit, whose script hash differs from the script at the merge commit (or is not the project's `smoke_script`), or whose verdict PASS contradicts a failed journey or a listed error; run it inside the checkout with the merge commit fetched. A consistent FAIL receipt stays recordable.

Record it against the merged PR's head, PASS or FAIL (the report is the evidence): `python3 hooks/stage-record.py record smoke <pr> --sha <40-hex head> --by <provider> --evidence <report file>`. Until it is recorded, `sdlc-judge` (R23) will not let the Feature end after a merge into a base that deploys. A waiver is `... waive smoke <pr> --sha <sha>`, only after the owner says so in chat.

This ends the Feature. When the config’s `retro` is `auto`, run the retro yourself without asking; otherwise ask "Run a retro?" and run it only on yes.

## Done when

- [ ] New build for the merged SHA confirmed live on `<deploy-url>`
- [ ] Lead authored the script; delegate only executed it
- [ ] Real deployed UI exercised via visible navigation with idempotent seed and teardown
- [ ] Zero unexpected 4xx/5xx or console/network errors, and no credentials printed or logged
- [ ] Report includes `<deploy-url>`, deployed SHA, journeys, and PASS/FAIL

## Judgement rules from the decision table (`hooks/sdlc-table.json`)

- **R25 after a development merge:** run the deploy-identity check and the DEV smoke without asking, and report any limitation. Start the next Feature only if the owner asked.
