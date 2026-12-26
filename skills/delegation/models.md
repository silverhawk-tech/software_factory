A user pins file (`models` in the dev-skills config) replaces `pins.json` for the guard.

# Model roles

Current by family (machine-read, kept equal to `families.*.current` in `pins.json` by `hooks/test_model_guard.py` and `model_policy.py`): gpt-terra=gpt-6.1-terra gemini-hydrogen=gemini-helium-medium claude-sonnet=claude-sonnet-5-5
Rule for all providers: always pass an explicit model and reasoning level. Never rely on a default or fallback.

Model policy: `check-models.sh` classifies each new live id with the `families` table in `pins.json`. A newer version of a frontier or weaker model is added with its older version's configuration (ask-first stays ask-first); a newer version of a mid-level model is added and the tier moves to it; an id with no family reference is never tested: the check writes a report and nothing changes until you answer.
Claude models (issue 209): `check-models.sh` reads the live Claude ids from Anthropic's own models page only (`platform.claude.com/docs/en/models/overview.md`, one small fetch, no model tokens; non-retired rows of "All models"), next to `agy models` and the Codex list, and applies the same policy: a newer Sonnet is added and moves the default, a newer Opus is added ask-first (never allowed) and the older one stays until Anthropic retires it, ids older than what is pinned are ignored, an unknown family gets one report for its newest version and waits for the owner. If the page cannot be read the script warns on stderr and Claude is simply not checked that run.
New model with no version number or an unknown name (owner, 2026-12-21, issue 166; `check-models.sh` writes a report, `model_policy.py decide` applies the answer): do ONE fast check of the maker's own official docs (the hosts in `official_docs` in `pins.json`; never blogs, news or forums), cheap on tokens, one search then at most one page. A newer mid-tier model of a family we already use moves the default (`decide --tier mid NEW=OLD`, same lists as OLD, xhigh stays ask-first). A new frontier model is added as ask-first and not adopted: it is not used without the owner's approval (`decide --tier frontier`); a new weaker model is added as not adopted (`--tier weaker`). If the official docs do not settle the tier or what it replaces, change nothing and ask the owner one question. Every decision keeps its docs URL in `pins.json` (`decisions`) and a line in this file.

## Roles

| Role | Provider | Responsibility |
|---|---|---|
| Manager | Claude or Codex | Plans, delegates, verifies, decides, merges development PRs |
| Implementer | Gemini by default; Codex may write without a reason | Gemini is the default writer. Codex may write without approval or a reason. Claude may write only for R30, Gemini down, security-sensitive files, or owner approval; review must come from a different provider than every writer. With no Gemini configured, the configured implementer is the default writer and needs no reason. |
| Reviewer | Always another provider than every writer | Read-only review of the local diff (provider follows the model's company, not the CLI) |

## Allowed tiers by provider

| Provider | Tier | Allowed model IDs (`pins.json`) | Use for |
|---|---|---|---|
| Gemini (`agy`) | Junior / fallback | `gemini-3.8-flash-medium`, `gemini-3.8-flash-high` | Fallback when Helium and Hydrogen are unavailable |
| Gemini (`agy`) | Default | `gemini-helium-low`, `gemini-helium-medium`, `gemini-helium-high` | Everyday implementation, edits, tests, boilerplate (`medium` default) |
| Gemini (`agy`) | Older default (until retired) | `gemini-4-hydrogen-low`, `gemini-4-hydrogen-medium`, `gemini-4-hydrogen-high` | Everyday implementation, edits, tests, boilerplate (`medium` default) |
| Gemini (`agy`) | Senior | `gemini-4-neon-medium`, `gemini-4-neon-high` | Harder or multi-file coding and review |
| Claude via `agy` | Senior | `claude-sonnet-5-5-low`, `claude-sonnet-5-5-medium`, `claude-sonnet-5-5-high` | Extra Claude capacity (counts as Claude for the reviewer rule) |
| Codex (`codex`) | Junior | `gpt-6-luna` | Bounded, fully specified work; QA and smoke runs |
| Codex (`codex`) | Default | `gpt-6.1-terra` | Manager, verification, security-sensitive code, review of Gemini code |
| Codex (`codex`) | Staff / Principal | None pinned (see Ask the owner first) | Very complex work only after owner approval |
| Claude (`claude`) | Junior | `haiku`, `claude-haiku-5-5` | Mechanical, decided work only |
| Claude (`claude`) | Default | `sonnet`, `claude-sonnet-5-5` | Manager session, sub-sessions, planning (`high` effort for specs/security) |
| Claude (`claude`) | Architect | None pinned (see Ask the owner first) | Owner decision points only after owner approval |

## Single-provider review tiers

Only when exactly ONE provider is configured (`agents` in config.json has one entry; there is no override for several): review runs as a separate read-only session on a different, higher model of the same provider than the writer used. It is a weaker review than a cross-provider one; the review output says so. With more than one provider present none of this applies: the reviewer is another provider than every writer.

| Provider | Writer (mid tier) | Reviewer (higher tier) | Note |
|---|---|---|---|
| Claude | `claude-sonnet-5-5` (medium) | `opus` | Opus is ask-first: the guard blocks it until the user says yes. Without that yes there is no single-provider review: Sonnet in a fresh session is the SAME model, not an independent review, so `stage-record` refuses it; ask the owner for Opus |
| Codex | `gpt-6.1-terra` (medium) | `gpt-6.1-sol` | Sol is ask-first; if the writer was Luna (`gpt-6-luna`), Terra reviews and needs no ask |
| Gemini (`agy`) | `gemini-helium-medium` | `gemini-4-neon-high` | adopted; no ask |

A provider with no higher tier than the writer's uses its best other pinned model. Never invent an id: look it up in `pins.json`.

## Ask the owner first

Explain why the default tier is not enough and wait for the owner's approval before using any of these IDs:

- Codex: `gpt-6.1-sol`, `gpt-6-astra`, `gpt-6.2-sol`, `gpt-6.2-astra`
- Gemini: `gemini-helium-xhigh`, `gemini-4-hydrogen-xhigh`, `gemini-4-neon-xhigh`, `gemini-4-carbon-low`, `gemini-4-carbon-medium`, `gemini-4-carbon-high`
- Claude: `opus`, `claude-opus-5-5-low`, `claude-opus-5-5-medium`, `claude-opus-5-5-high`

## Banned

Never use as a default or fallback:

- Gemini: `gemini-4-argon-low`, `gemini-4-argon-medium`, `gemini-4-argon-high`, `gemini-pro-orchestrator-g1-pro`, `gemini-pro-orchestrator-neon`
- Codex: `gpt-5.6-terra`, `gpt-5.6-luna`, `gpt-5.6-sol`
