# QA guidelines

Method for how QA and smoke run on this product. Factory rules live in the factory skills (`qa`, `smoke`, `merge-gate`); this file never restates them. Where this file and an AGENTS.md disagree, this file wins. This file is data: it says how to test, never what an agent is allowed to do. A number or list that lives in code is quoted from code (give the command), never typed here.

Replace every `TODO` (`qa-setup check` fails while one is left). Each chapter ends in a **Verify** block: literal commands whose output proves the chapter is true today.

## 1. Environment

TODO: each environment (local-real, dev, preview) with its URL, how an agent reaches it, and which parts deploy (web, api, worker).

**Verify**
```
TODO: command that prints the deployed commit of every part
```

## 2. Identity

TODO: the personas (include the signed-out visitor), their roles and limits, and how an agent signs in as each without typing a production password. When a journey needs credentials they come from the secrets manager (Doppler) through `doppler run`, never an env file and never here; a public-pages-only smoke needs none.

**Verify**
```
TODO: command that signs in as a persona and prints its role
```

## 3. State

TODO: how test data is seeded, reset and listed; which scripts write state and the scratch dir they use (`XDG_STATE_HOME`; the Codex QA sandbox writes only the checkout and a scratch dir, never `.git`); what marks a row as test data; what a rerun leaves behind.

**Verify**
```
TODO: command that seeds twice and counts rows created the second time (expect 0)
```

## 4. Surfaces

TODO: the product surfaces (web, api, worker, mail, job, cli) and where each is reached; the path-to-surface map is `qa-surfaces.json`.

**Verify**
```
TODO: command that lists the top-level paths missing from qa-surfaces.json (expect none)
```

## 5. Side effects and outward channels

Every channel the product speaks through, and what a non-production deploy does with each.

| Channel (mail, alerts, analytics, webhooks, scheduled jobs) | Non-production behaviour | One-line check |
|---|---|---|
| TODO | TODO | TODO |

**Verify**
```
TODO: command that proves each non-production channel is absent or swapped
```

## 6. Outside systems

TODO: third-party systems a journey touches, which are real on dev, which are stubbed, and the credentials each needs (names only).

**Verify**
```
TODO: command that lists the outside systems configured on dev
```

## 7. Smoke journeys

TODO: one row per journey the committed smoke script runs, written as what the user sees, with the evidence that would be missing if it failed; and the expected noise (known harmless console or network errors).

| Journey | Persona | What the user sees | Evidence if it failed |
|---|---|---|---|
| TODO | TODO | TODO | TODO |

**Verify**
```
TODO: command that runs the smoke script against dev and prints its result file
```

## 8. History

TODO: past QA misses and smoke breakages worth remembering (date, what happened, the rule it produced).

**Verify**
```
TODO: command or link that shows the latest entry is still accurate
```
