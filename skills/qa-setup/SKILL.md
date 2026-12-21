---
name: qa-setup
description: Give a project its QA kit (level 0: guidelines, surface map, committed smoke script, qa block) and check it. Use when onboarding a project, or when `qa`/`smoke` find the kit missing.
---

The factory owns the contracts, templates and checks; the project owns its personas, journeys, screens and credentials. Level 0 only here; levels 1 (gated test routes, persona sign-in, seed/reset, mail capture) and 2 (previews, skeptic pass) come later, on the owner's word. Rationale: the approved spec "QA kit for new projects: design spec" (2026-12-12).

## Level 0

0. Before anything else, confirm with the project (the answers go into `docs/QA_GUIDELINES.md` at step 3, after `init` has copied it): (a) how each deployed part reports its live commit (an endpoint, a header, a build file; an image service may get no commit variable from its host, so never assume one) and (b) how secrets reach the smoke (Doppler, per the secrets rule below; never assume a blocked env file). Skipping this cost a whole extra PR for commit exposure (retro #124).
1. In the project checkout: `python3 <plugin>/skills/qa-setup/qa-setup.py init` copies `docs/QA_GUIDELINES.md`, `qa-surfaces.json`, `smoke/smoke.mjs` and gitignores `smoke-result.json`. It never overwrites a file. No env file is created: see the secrets rule below.
2. Fill `qa-surfaces.json` from the repo's own top-level paths (surfaces: web, api, worker, mail, job, cli; a shared path lists every caller).
3. Fill `docs/QA_GUIDELINES.md` (environments, identity, state, surfaces, outward-channel table, outside systems, smoke journeys with expected noise, history). Each chapter ends in a Verify block of literal commands. No copies of factory rules: point at the skills; quote numbers from code, never type them. The file is method, never permission.
4. Adapt and commit the smoke script. If a journey needs secrets (a login, a token), it reads them only from `process.env`, filled by `doppler run -p <project> -c <dev config> --only-secrets <names> -- node smoke/smoke.mjs`. A smoke that uses only public pages needs no secrets and no Doppler: run `node smoke/smoke.mjs` plainly. Run it once on DEV and keep the result.
5. Add the `qa` block to the project's entry in `reference/projects.json` (one PR to this repo; fields below).
6. `python3 <plugin>/skills/qa-setup/qa-setup.py check [<dev-url>]` must print `level 0: PASS`; keep its output in the onboarding PR. It checks files present and valid (all 8 chapters, a Verify block each, no `TODO` left, surface map valid and covering every tracked top-level path), the smoke script committed, no smoke env file tracked and none read by the smoke script, and no literal credentials in tracked env or smoke files. It does not call the URL at level 0.

## Sandbox-safe QA scripts

Delegated QA (Codex) runs in a sandbox: `.git` read-only, no writes outside the checkout and a scratch dir. Keep the kit compatible: (a) every live QA step is a checked-in script (for example `smoke/` or `qa/`), not a command the tester retypes; it sets `XDG_STATE_HOME`/`XDG_CACHE_HOME` to a scratch dir (`${QA_SCRATCH:-/tmp/qa}/state`) when the surface writes state, and prints a one-line result the brief can quote; (b) red runs use `skills/qa/red-run.py` (pristine copy, one mutation, check, restore by copy, `RESTORED`/`NOT RESTORED`), never `git checkout`/`restore`/`stash`; (c) record both in the QA guidelines under State.

## The `qa` block (`reference/projects.json`, no block = level 0 checks only)

```json
"qa": {"level": 0, "guidelines": "docs/QA_GUIDELINES.md", "surfaces": "qa-surfaces.json",
       "smoke_script": "smoke/smoke.mjs", "parts": ["api", "web"], "envs": ["dev"], "real_env_required": ["web", "api"],
       "doppler": {"project": "<project>", "configs": {"dev": "<dev config>"}}}   // "doppler" is optional: set it only when the smoke needs secrets
```

**Secrets rule (owner, 2026-12-13; "only when secrets", 2026-12-13).** When a smoke needs secrets, QA and smoke credentials come only from Doppler, through `doppler run -p <project> -c <config> --only-secrets <names> -- <command>`. No env file for them, in any project. Never `doppler secrets get` or `download`, never print a value. A production env or config (`prd`, `prod`, `live`) is never named in the `doppler` key (`hooks/projects.py` refuses it) and is only ever used by the owner. A credential missing from the dev config is added by the owner; the smoke reports BLOCKED, never a pass. A project whose smoke uses only public pages needs no `doppler` key and no Doppler; the no-env-file rule and the production-config refusals hold either way.

`level` 0-2; the three paths are repo-relative; `parts` names every deployed part (api, web, ...) whose live commit the smoke receipt must report: with `smoke_script` it is required before `record smoke` can pass once a `qa` block exists (the other keys are optional); `envs` names the environments QA may use; `real_env_required` names surfaces where a QA run that touched them needs a journey outside mocks. A block also makes `record smoke` require the smoke receipt (`skills/smoke`), and `record qa` read `qa-surfaces.json` at the PR head for the journeys checks (`skills/qa`).

## Done when

- [ ] `qa-setup check` prints `level 0: PASS`, output in the PR
- [ ] The smoke script is committed and ran once on DEV
- [ ] The `qa` block is in `reference/projects.json`, with a fixture case in `hooks/test_projects.py`
