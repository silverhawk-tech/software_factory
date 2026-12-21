---
name: tracker
description: Configure the project issue tracker (Jira, GitHub Issues, or none) and run tracker operations for specs, stories, transitions, and release checks. Use during setup (`grilling`) or when `to-spec`, `to-tickets`, or `merge-gate` reads or updates `<tracker>`.
---

Single interface for `<tracker>` setup and operations. `<tracker>` and the PR own live status; never create a second status file (a private state file may hold only compact-recovery pointers and approved decisions). Always pair every ticket or feature `<key>` with its short name and goal when reporting to the owner.

## Setup

Run during `grilling` or on first use when `AGENTS.md` / `CLAUDE.md` lacks a `Tracker:` line:

1. Ask the owner which tracker the project uses: **Jira**, **GitHub Issues**, or **none** (local specs).
2. Record one `Tracker: <jira | github | none>` line (with `<project>` or `<owner/repo>` if applicable) in `AGENTS.md` / `CLAUDE.md`.

## Operations

Use the backend matching the recorded `Tracker:` line:

| Operation (caller) | Jira (Atlassian MCP) | GitHub Issues (`gh`) | None (`docs/specs/`) |
|---|---|---|---|
| Publish spec (`to-spec`) | Update the Feature issue description | Create or update the Feature issue body | Write `docs/specs/<key>.md` |
| Create Story (`to-tickets`) | Create Story under `<feature-key>` | Create sub-issue (or issue referencing `<feature-key>`) | Write `docs/specs/<key>/<NN>-<slug>.md` |
| Add "Blocks" link (`to-tickets`) | Add native Blocks link from `<blocker-key>` | Add native blocking link, or `Blocked by: #<n>` in body | Add `Blocked by: <NN>` in ticket file |
| Transition status | Transition issue to target status | Update status label or close on merge | Update `Status:` in the ticket file |
| Query not-Done (`merge-gate`) | Query all in-scope `<project>` items not Done | List open in-scope issues/milestones via `gh` | Scan `docs/specs/` for items not Done |

- Publish tickets in dependency order (blockers first) so blocking edges reference real IDs.
- Mark `<tracker>` items Done on the Feature PR before merge, never in a separate post-merge closure PR.

## Release completeness check

Before opening or approving any release PR in `merge-gate`:

1. Run the not-Done query across all in-scope items (never rely on a reordered list or memory).
2. List every not-Done item with its `<key>`, short name, and goal.
3. Get the owner's explicit decision on each exception before proceeding.

## Done when

- [ ] `Tracker:` line is recorded in `AGENTS.md` / `CLAUDE.md` (if setup ran).
- [ ] Requested `<tracker>` operation is complete with parent and blocking links preserved.
- [ ] Every reported `<key>` includes its short name and goal.
- [ ] No second live-status file exists outside `<tracker>` and the PR; any private state file holds only compact-recovery pointers and approved decisions.
- [ ] For releases, every in-scope not-Done item is listed and any exception is owner-approved.
