---
name: to-spec
description: "Turn the current conversation into a spec and publish it to the project issue tracker: no interview, just synthesis of what you've already discussed."
---

This skill takes the current conversation context and codebase understanding and produces a spec. Do NOT interview the user; just synthesize what you already know.

The issue tracker should have been provided to you. If not, use the `tracker` skill.

## Light lane (tiny changes)

Use it only when ALL hold: the purpose fits in one sentence (a typo, a one-line config, a wording fix); at most 3 files and at most 20 changed lines; no new behavior or interface; no hook, guard, gate, stage record, model pin, auth, tenant, secret, migration or deploy file or rule is touched; no open decision. Any doubt: use the full process.

Shortened planning only: no separate spec document, the purpose and acceptance criteria go in the PR body (`Light lane: <purpose>`); no `to-tickets`; no up-front estimate (`merge-gate` still records the real hours). Never skipped: local gate, cross-provider review, QA, CI, and the merge gate on one head. If review or QA finds the change is not tiny, drop to the full process.

## Docs lane (a verification lane, not a planning one)

The gate, not you, decides it after the diff exists: `hooks/lane.py` reads the PR's file list at merge. It applies only when EVERY changed path (both sides of a rename, every deletion) is an allowed doc (README files, `docs/**` limited to .md .mdx .rst .txt and image/PDF files, CHANGELOG, SOURCES.md; a project may add globs under `docs_lane` in `reference/projects.json`) and no file outside the docs mentions it by full path. Never docs: SKILL.md, CLAUDE.md, AGENTS.md, GEMINI.md, `installer/templates/**`, `station/**`, `hooks/**`, `skills/**`, `patches/**`, `.github/**`, and anything a skill, hook, template, test, script or workflow reads. So `to-spec` cannot check it first, and it never changes how you plan. Once it applies: full CI, one cross-provider review, no QA run, no estimate needed, real hours still recorded after merge. A path built in pieces in code is not seen by the reference scan. Any doubt: the normal path.

## Process

1. Explore the repo to understand the current state of the codebase, if you haven't already. Use the project's domain glossary vocabulary throughout the spec, and respect any ADRs in the area you're touching.

2. Sketch out the seams at which you're going to test the feature. Existing seams should be preferred to new ones. Use the highest seam possible. If new seams are needed, propose them at the highest point you can. The fewer seams across the codebase, the better - the ideal number is one.

3. Write the spec using the template below.

4. Before publishing, put every open decision (service deviations included) plus the test-seam check to the owner in ONE batched question (`grilling` format). Include every piece of owner-supplied wording that is still missing (user-visible copy, explanations, labels): copy that arrives after the push costs an extra gate and CI run. While a decision is open, keep it in the spec as a line starting `OPEN DECISION: <question>`; once the owner answers, rewrite it as `DECIDED (owner, <date>): <answer>`. `sdlc-judge` (R28) will not let a turn end on a branch with an open one unless the turn ends on the owner question.

5. Publish the spec using the `tracker` skill (or to `docs/specs/<key>.md` when there is no tracker), then call `to-tickets`.

<spec-template>

## Problem Statement

The problem that the user is facing, from the user's perspective.

## Solution

The solution to the problem, from the user's perspective.

## User Stories

A numbered list of user stories covering the whole accepted scope, no longer than that needs. Each user story should be in the format of:

1. As an <actor>, I want a <feature>, so that <benefit>

<user-story-example>
1. As a mobile bank customer, I want to see balance on my accounts, so that I can make better informed decisions about my spending
</user-story-example>

Cover the accepted scope, its boundaries and its acceptance criteria completely; length follows the change.

## Implementation Decisions

A list of implementation decisions that were made. This can include:

- Services chosen (database, auth, hosting, registry, email and so on): each with the rule number from the resources file (`python3 <DS>/hooks/dsconfig.py get resources_file`, where `<DS>` is the `live_checkout` setting (default `~/dev-skills`) or the installed copy; default file `~/.config/dev-skills/dev-resources.md`) that picked it, or the deviation and why. If the local file is missing, use the backup copy as `grilling` describes. The step-1 checklist answers go in here too
- The modules that will be built/modified
- The interfaces of those modules that will be modified
- Technical clarifications from the developer
- Architectural decisions
- Schema changes
- API contracts
- Specific interactions

Do NOT include specific file paths or code snippets. They may end up being outdated very quickly.

Exception: if a prototype produced a snippet that encodes a decision more precisely than prose can (state machine, reducer, schema, type shape), inline it within the relevant decision and note briefly that it came from a prototype. Trim to the decision-rich parts, not a working demo, just the important bits.

## Testing Decisions

A list of testing decisions that were made. Include:

- A description of what makes a good test (only test external behavior, not implementation details)
- Which modules will be tested
- Prior art for the tests (i.e. similar types of tests in the codebase)

## Out of Scope

One line per item: what is left out, why, and when to revisit it (`<item>: <reason>; revisit when <trigger>`).

## Further Notes

Any further notes about the feature.

</spec-template>
