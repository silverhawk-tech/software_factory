# Installer reference

The quick start is in the README. This page is what it leaves out. Linux and WSL only.

## Install

```bash
curl -fsSL https://github.com/silverhawk-tech/software_factory/releases/latest/download/get.sh | bash -s -- --yes --profile public --agents claude
```

`get.sh` downloads the release tarball, checks it against the hash stamped into the script and against the release's `SHA256SUMS`, unpacks it and runs its `install.sh` with your flags. A mismatch stops before anything is installed. It needs `curl`, `tar`, `sha256sum` and `python3`. To read it first, download it with `curl -fsSLO`, then `bash get.sh <flags>`. `bash install.sh --prereqs --profile public` in the release tarball lists what the installer itself needs.

Run it in a plain terminal, never inside an agent session. Without a terminal (a pipe) pass `--yes`; `--dry-run` shows what would change and writes nothing.

## Profiles and flags

After a `get.sh` install, run every `install.sh` command below from the installed copy, which `get.sh` leaves behind (it removes its own temporary folder):

```bash
SF=~/.local/share/dev-skills/current
bash "$SF/install.sh" --status
```

| Profile | What it adds |
|---|---|
| `core` (default) | the plugin per selected agent, the hooks wiring (Claude, Codex), Gemini rules, the state folder |
| `standard` | core + the manager-watch mod (Claude) + the marked rule block in each agent's instruction file (`--instructions`) |
| `public` | standard, built for a release install: no GitHub login needed, nothing from the owner's private setup |

`--with` items (comma-separated): `mcp:firecrawl`, `mcp:ai-delegator`, `permissions-deny`, `third-party`, `aidlc-watch`.

Other flags: `--agents claude,codex,gemini` (default `claude`), `--yes`, `--dry-run`, `--install-tools`, `--replace-marketplace`, `--instructions`, `--delegator-path DIR`, `--ci-starter DIR`, `--upgrade`, `--status`, `--prune [--keep N]`, `--configure`, `--uninstall [--purge] [--remove-config]`, `--prereqs`.

- `--install-tools` installs `git` and `python3` from your package manager (sudo asked once), then `node` and the CLI of each selected agent at pinned versions, each download checked against the vendor's checksum. Anything already present is skipped.
- `mcp:*` and `permissions-deny` only add what is missing, never overwrite, and write no key. `mcp:ai-delegator` installs a pinned npm package (checksum checked, no install scripts) unless `--delegator-path DIR` points at a built checkout.
- `third-party` installs ponytail, impeccable, illuminate and diagram-design for Claude at pinned commits. It stops until every pin has a scan and, for HIGH or CRITICAL findings, your acknowledgement; the installer prints the exact `guard-skill-install.py scan` and `ack` commands and never writes the scan state.
- `aidlc-watch` writes a user systemd unit with no token in it. You create your own Telegram bot, then run `python3 "$SF/services/aidlc-watch/aidlc_watch.py" set-token`, enable the user unit with `systemctl` and run the same script with `pair` (see `services/aidlc-watch/README.md`). Tailscale for phone access is optional.

## CI starter

`bash "$SF/install.sh" --ci-starter DIR` copies a starter GitHub Actions workflow to `DIR/.github/workflows/ci.yml`: tests on every pull request, GitHub-hosted runner, read-only token, no secrets. It adds nothing when `DIR` already has any workflow, never overwrites a file, and uninstall leaves it. Edit its test step for your project.

## Where things live

- Install home `~/.local/share/dev-skills` (`DS_HOME`): versioned trees, the `current` link, `install.json`, `backups/`, `tools/`, `third-party/`. Every file the installer replaces is backed up under `backups/` first.
- Config and pins: `~/.config/dev-skills/config.json` (or under `XDG_CONFIG_HOME`), plus the model pins file its `models` key names. `bash "$SF/install.sh" --configure [--yes] [--dry-run]` creates or updates the config (mode `0600`, only keys that differ from defaults).
- Per agent: Claude `settings.json` (hooks, marketplace, plugins) and `CLAUDE.md` block; Codex `hooks.json`, `config.toml` and `AGENTS.md` block; Gemini plugin (through `agy`) and `GEMINI.md` block.

## Status, update, uninstall

- `bash "$SF/install.sh" --status`: read-only; version, drift, whether the installed tree was modified.
- Update: run the install command again with the newer release, or `bash install.sh --upgrade` from a newer unpacked release (shows a diffstat and asks). `bash "$SF/install.sh" --prune [--keep N]` removes old versions; the previous one is kept by default.
- `bash "$SF/install.sh" --uninstall` removes what the installer added (hook entries, instruction blocks, plugins, the marketplace entry) and keeps your own settings, your config and your pins. `--remove-config` removes the config and pins file too (only a pins file in the same folder); `--purge` removes `DS_HOME` including backups. It leaves MCP servers, third-party plugins, the manager-watch mod and the aidlc-watch unit in place; they may be yours now.

## What stays manual

Signing in to each agent, the Telegram token for aidlc-watch, and every scan acknowledgement.

## Troubleshooting

- *"scan gate"*: a pinned source has no scan or has HIGH or CRITICAL findings without an ack. Run the printed `scan` command, read the report, then `ack`. The installer never writes scan state.
- *Run from an agent session*: the scan gate is on there; run the installer from a plain terminal.
- *Marketplace conflict*: a `dev-skills` marketplace from another source is registered; remove it or pass `--replace-marketplace`.
- *Codex asks to trust hooks*: open Codex once and approve them (`/hooks`).
- *Nothing changed after install*: restart the agent.
- *Something half-done*: rerun the same command; every step is idempotent, and `bash "$SF/install.sh" --status` shows drift.
