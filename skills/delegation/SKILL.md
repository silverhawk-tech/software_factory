---
name: delegation
description: Delegate coding, review, QA, or smoke execution to Codex, Gemini (agy), or a Claude subagent via CLI output files. Use whenever a manager hands work to another model or provider.
---

Hand off bounded implementation, review, QA, or smoke runs to another agent without flooding the manager's context.

## Before delegating

1. Check quota with `ai-delegator status <codex|claude|agy> --cwd <dir>` (prints the same JSON as the MCP `get_ai_status`); when any window has less than 15% left, start nothing new and report the resume point.
2. Look up live model IDs with `ai-delegator models <codex|claude|agy> --cwd <dir>` (or `agy models`); never hard-code IDs. `check-models.sh` also reads Claude's ids from Anthropic's models page.
3. Keep long jobs (local gate, QA, a delegate CLI) under the manager, started with the Bash tool's `run_in_background: true` and a `timeout` (25m for a delegate, 45m for a gate or QA): the harness wakes the manager when the job ends, pass or fail. Never `nohup`, `setsid`, `disown` or `&`: a detached job wakes no one (`guard-detach` refuses it). Size each delegated task to finish well inside 25 min; split anything bigger.
4. For headless Gemini (`agy`), name the exact skill file paths to read in the prompt rather than relying on auto-loaded skills.
5. Before every agy handoff: run `agy login --status`; close stdin with `</dev/null`; set an explicit `timeout`; capture stderr to a file (`2>file`) and read it afterwards for approvals that were quietly skipped (a skipped approval is a silent partial run). `ai-delegator delegate` writes the child's stderr to `--out` only when the run fails and drops it on success, so where skipped approvals matter, run `agy` directly with `2>file` until the CLI exposes it. A configured MCP server that never connects hangs `-p` (antigravity-cli issues 1087, 1088), another reason to delegate through the CLI.

## Model table

Who is who and which job each model gets: read `models.md` (dev titles, work-type table).

| Role | Default | Escalation |
|---|---|---|
| Manager | Claude Sonnet / Codex Terra (`medium`) | Planning in a Sonnet `high` subagent |
| Implementer | Gemini Helium (`medium`; Hydrogen stays allowed until retired). Gemini is the default writer. Codex may write without approval or a reason. Claude may write only for R30, Gemini down, security-sensitive files, or owner approval; review must come from a different provider than every writer. With no Gemini configured, the configured implementer is the default writer and needs no reason. | `high` only on measured defects; record it. Harder or multi-file work: Gemini Neon `medium`/`high` (owner-approved 2026-11-22) |
| Codex delegate | Codex Terra (`medium`); Luna for mechanical work | Manager bumps to `high` per task if needed |
| Claude through agy | Sonnet (`medium`) when Claude Code quota is low; still counts as Claude for the reviewer rule | Opus: ask the owner first |
| Higher tier (Sol, Astra, Opus, Carbon, Fable) | Never by default; only when the manager judges it necessary, and then only after the owner says yes (the guard blocks them until then) | Explain why the default tier is not enough and ask the owner first |
| Never | Gemini Argon and Orchestrator (Argon) as default or fallback | If the chosen model is unavailable, stop and report |

Always pass an explicit model and reasoning level. For agy the model id carries the effort (`gemini-4-neon-medium`), so `--reasoning` must match it; a mismatch (`low` on `-medium`) fails with "invalid model selection". New models follow the model policy in `pins.json` `families` (see `models.md`): newer frontier/weaker versions are added like their older version, a newer mid-level version is added and the tier moves to it, and a model with no family reference is never tested (report to the owner, nothing changes until they answer).

New models always start at `medium`; move to `high` only when checks or reviews show defects, and record the change.

Calibration so far (unconfirmed, refine with measurements): Gemini flash needed `high`; Sonnet ≈ Codex Terra, Opus ≈ Sol; Codex Luna is clearly stronger than Haiku. A lower model at higher reasoning is not assumed equal to a higher model.

## Reviewer & fallback rules

- **Independent reviewer:** must be a different provider than every actual code writer (delegates included):
  - Gemini code → Codex (`read-only`)
  - Claude or Codex code → Gemini (`read-only`)
- **Single-provider mode** (`python3 hooks/dsconfig.py review` prints the plan; derived from `agents` in config.json: exactly one agent = single; with more than one agent the reviewer is always another provider, no override): the same provider reviews in a fresh read-only session on the higher model from the `models.md` tier table ("Single-provider review tiers"), never the model that wrote the code. It is weaker than cross-provider review (shared blind spots): the reviewer output starts with `SINGLE-PROVIDER REVIEW (weaker: same provider, different model)`. Record it with `hooks/stage-record.py record review ... --writer-model <id> --reviewer-model <id>`. Ask-first tiers still need the user's yes; the same model in a fresh session (Sonnet by Sonnet) is not an independent review and is refused. `stage-record` checks both ids against `review_tiers` in `pins.json`.
- **Advisory read-only guard:** `agy` read-only is advisory, not enforced. For guaranteed non-mutating work, prefer Claude or Codex `read-only`; after any Gemini read-only review, run `git status` to confirm the tree is unchanged.
- **Provider-outage fallback:** if a provider is down or out of quota, pick the remaining provider that preserves writer ≠ reviewer:
  - Implementer down → fall back to Codex (`medium`) or a Claude subagent, and route review to the third provider.
  - Reviewer down → route review to the third provider (different from the writer). If no independent provider is available, stop and report the outage.
  - Claude exceptions require `python3 hooks/writer.py register <code> --cwd <dir>` before committing; `record review --writer-reason` starts with `r30`, `gemini-down`, `security` or `owner`. Codex needs no reason.

## Invocation & reading results

- Native subagents of the same tool (for example Codex `luna_worker`, Claude subagents) are not CLI delegation; the rules below are for handing work to another provider.
- Run via the `ai-delegator delegate` CLI (`ai-delegator` must be on `PATH`; the installer links the pinned version from `installer/tools.json` to `~/.local/bin/ai-delegator` when it installs the MCP server) with an output file, the standard path (not the MCP tool, which dumps full transcripts into context); `model-guard` checks every `--model` flag on it like `codex exec` (the CLI accepts `--model`, not `-m`):
  - `ai-delegator delegate <codex|claude|agy> --model <id> --reasoning <level> --cwd <dir> --task-type <read-only|file-edit|command-required> --out <file> "<task>"`
  - `codex exec -o <file> ...`
- For a writing delegate use a literal `--cwd <dir>` and `--task-type file-edit` or `--task-type command-required` so the branch run is logged.
- Pass `--task-type` (`read-only`, `file-edit`, or `command-required`) explicitly; omitting it defaults to `read-only` (`EROFS`). Reserve `command-required` for trusted repos.
- Run `codex exec` from a trusted checkout (the repo), never from `/tmp`: outside one it exits at once and writes nothing (retro 2026-12-09).
- Close stdin on every headless CLI call (`</dev/null`): a Codex run without it can wait on stdin for hours and write nothing (LW-273 retro lost 11 h). The `model-guard` hook blocks it for Claude managers; Codex and Gemini managers must do it by hand.
- When the brief quotes owner-approved wording (UI copy, terms, names), paste the exact text or name its source file; never paraphrase it (a paraphrase gave a false QA FAIL in LW-273).
- A QA brief carries a "By design, do not flag" section copied from the spec (LW-218 warn-then-acknowledge 409 and LW-206 optional 300-char flag note were reported as defects but were by design). Steps use role or label selectors, never literal text or CSS.
- Instruct delegates to run **one shell command per call** (no chaining or pipes).
- Ask for a short **PASS/FAIL table** as the final message.
- Use a **fresh output path** (or verify `mtime` before reading); from large logs, extract only the last `agent_message`.
- **A run that did nothing is FAILED, not finished (even with exit 0):**
  - A writing run briefed to change files (an implementer/writer run, `file-edit` or `command-required`) is **FAILED** only when `git status --short` is empty in the worktree AND `HEAD` did not move after exiting 0 (a delegate that committed its work leaves `git status --short` empty). A review, QA or smoke run (even with `--task-type command-required`) is judged by its report (verdict, receipt), never by an empty `git status`.
  - A review or QA run with a missing verdict, a cut-off reply, a blocked or errored run, or a trailing note after the verdict is **FAILED** (once the PR is open with the reviewed SHA as its head, `python3 hooks/stage-record.py check <pr> --stage review|qa --sha <40-hex> --evidence <output file> [--criteria <ids file>]` catches these before `record` — `--criteria` is required for `--stage qa`; at stage 5 before a PR exists, read the verdict line yourself). A reply that contains a `FAIL` verdict is a finished review, **not** a failed run: never rerun it on the same head (`skills/review/SKILL.md`).
  - Next step for the manager: never read an empty or verdict-less run as done; inspect why the delegate stopped (sandbox limit, missing tool, ambiguous brief), fix the brief, and rerun once.

## Troubleshooting

- **Env vars:** Doppler env does not pass through `ai-delegator`; pass required test/smoke env vars via a gitignored file.
- **Codex config:** `~/.codex/config.toml` allows only one `[sandbox_workspace_write]` table; a duplicate invalidates the file.
- **AGY flags:** pass `--model <id>` before `--print="<prompt>"` (attach prompt with `=`).
- **Process checks:** use `pgrep -af "[x]..."` instead of `pkill -f` so you do not kill your own shell.

## Done when

- [ ] Quota checked (`ai-delegator status`) and model/reasoning looked up and passed explicitly.
- [ ] Reviewer provider differs from every actual code writer (single-provider mode: a different, higher model, output headed as weaker).
- [ ] Output written to a fresh file and only the final PASS/FAIL message read.
- [ ] `git status` confirms a clean tree after any Gemini read-only review.
- [ ] Delegate changes verified locally before trusting any PASS report.

## Judgement rules from the decision table (`hooks/sdlc-table.json`)

- **R03 quota:** before a quota figure stops or pauses work, read what it means (used vs remaining) and check every window with `ai-delegator status`; the 15% reserve is breached only when the verified remaining figure is under 15%.
- **R13 "done" from a delegate:** its report is not evidence. Read its diff, `git status` and commits, rerun lint, types, tests and build yourself, and get the read-only cross-provider review. Uncommitted or unreviewed work is not done.
- **R14 the brief:** name the implementer, the reviewer (a different provider), the bounded scope, the permitted tools (read-only, file-edit or command), the checks and the evidence expected; paste your own test results when the delegate may not run commands. Sub-sessions you start run on Sonnet (see `models.md`).
- **Sub-session lifecycle:** a brief for development work tells the sub session, as its first step, to register its Feature (`mcp__manager-watch__feature_watch`, `action: on`, its branch, its worktree as `cwd`, its own session id) and to register again on each new branch (a session cannot look up its own `local_` id: the manager sends it right after `start_session` returns it): an unregistered session is invisible to the band, page and Telegram (2026-12-10: a whole day of installer PRs pushed nothing). A sub session owns every stage of its job, including those after the manager merges (smoke on the deployed app when the merge deploys, any post-merge check). Only when nothing is left it cleans up: `feature_watch` off, its worktree removed (`git worktree remove`, after `git status --porcelain` is clean), its local branch deleted; then it reports "done and cleaned" to the manager. The manager verifies all stages done and cleaned (worktree gone, branch gone, watch off), then archives the sub session.
- **R15 off-assignment:** if a delegate handed the work on, wrote outside its scope or wrote while read-only, quarantine the run, do not use its output, tighten the brief and retry once; after a Gemini read-only run, confirm the tree is unchanged.
