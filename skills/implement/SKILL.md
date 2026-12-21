---
name: implement
description: "Implement a piece of work based on a spec or set of tickets."
---

Implement the work described by the user in the spec or tickets.

If the user passes a ticket reference, fetch it from the issue tracker and state its title before starting. If the reference or spec is ambiguous, stop and report.

Call the Skill tool with "tdd" where possible, at pre-agreed seams.

Run typechecking regularly, single test files regularly, and the full test suite once at the end.

Work on branch `feature/<key>-<slug>`, with one commit per story.

At the start of a Feature, switch the Feature watch on (tool `mcp__manager-watch__feature_watch`, `action: on`, the Feature's name, its worktree as `cwd`, its branch as `branch`, this session's id as `session`); only a session with a registered Feature is AI-DLC development (band, page, Telegram), and its stage is judged on that branch and its PR; about every 10 min, while you are idle, it sends you the judge's next step (3 nudges per table row, then the owner is told). Switch it off (`action: off`) when the Feature is done; it also switches itself off when nothing is left.

When done, run the local gate (`verification-before-completion`).

## Judgement rules from the decision table (`hooks/sdlc-table.json`)

- **R30 a small change** (about 10 lines, no new surface): do it directly and keep the review and the checks; a delegate brief costs more than the change. One Feature session; extra sessions only for context-heavy steps.
