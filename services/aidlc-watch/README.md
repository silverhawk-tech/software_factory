# AI-DLC watch

An optional, per-user helper. It reads the status files the manager-watch mod writes (Claude only) and serves them as a read-only Telegram bot and a local status page. It uses Python's standard library. Nothing here is needed for the rest of the toolkit, and the installer never starts it or holds a token.

Everything is yours alone: you create your own Telegram bot, you set its token, you pair your own chat. The token, the paired chat id and the pairing code live only in your own config folder (`${XDG_CONFIG_HOME:-~/.config}/aidlc-watch/`), never in this repository.

1. Create a bot with BotFather in Telegram (your own, not shared).
2. Run `python3 ~/.local/share/dev-skills/current/services/aidlc-watch/aidlc_watch.py set-token` and enter the token at the hidden prompt.
3. Install and start the user unit (`./install.sh --with aidlc-watch` writes the unit with the right script path for you; or by hand):
   ```sh
   mkdir -p ~/.config/systemd/user
   cp ~/.local/share/dev-skills/current/services/aidlc-watch/aidlc-watch.service ~/.config/systemd/user/
   loginctl enable-linger "$USER"
   systemctl --user daemon-reload && systemctl --user enable --now aidlc-watch
   ```
   The unit points at the install prefix (`~/.local/share/dev-skills/current`); adjust `ExecStart` in the installed unit if you installed elsewhere. Linger allows startup after reboot without a login. User-manager sandbox options are deliberately omitted for compatibility.
4. Run `python3 ~/.local/share/dev-skills/current/services/aidlc-watch/aidlc_watch.py pair`, then send the displayed code to your bot in a private chat. The code expires after 15 minutes and can be used once. A paired bot answers only that chat; `/status` shows the band. To pair a different chat, stop the service and remove `~/.config/aidlc-watch/chat` (or `$XDG_CONFIG_HOME/aidlc-watch/chat`), then restart and pair.
5. Optional, off by default: reach the status page from your phone through Tailscale. The service binds loopback only (`127.0.0.1:8788`), so without this step the page is local to the machine. If you use Tailscale, publish only to your tailnet: `tailscale serve --bg --https=8443 http://127.0.0.1:8788`, confirm with `tailscale funnel status` that nothing is funneled, and open `https://<machine>.<tailnet>.ts.net:8443`. Keep Tailscale connected and its DNS on, and battery use Unrestricted on the phone. The Telegram bot works without any of this.

If you use Tailscale, the page is available to every device and person on your tailnet; never use Tailscale Funnel. The service itself binds only loopback. The token is never logged. Run only one service instance per token: concurrent long polls conflict. Telegram webhooks conflict with `getUpdates`; a new bot has no webhook, but remove any previously configured webhook separately. Without a usable token the page remains available.

The mod writes `${CLAUDE_CONFIG_DIR:-~/.claude}/manager-watch/status/<writer>.json` (not atomically: engine 2.1.332 has no rename; the reader skips a half-written file until the next write). A version 1 file contains `version`, `writer`, `writtenAt` (epoch milliseconds), and `sessions` with `id`, `title`, `folder`, `state`, `stage`, `mark`, `next`, `ownerStep`, `judged`, `stalled`, and `at` (epoch milliseconds). A session is development only when it registered its Feature (`feature_watch on`, with its `branch`; a done Feature counts until the session is archived): then `judged` is true and it carries the stage the judge finds on that branch and its PR; any other session carries its mark from the app alone. The reader ignores files older than 120 seconds, lists only judged rows (development; a writer before v1.0.2 has no `judged`, so its rows are left out until that session restarts), and merges each id by newest `at`. Telegram pushes only a judged stage move or a judged Done, never a mark change alone. Files contain titles and local paths; their permissions depend on the mod and system umask, so a shared machine may expose them to other local users. The clocks are on the same machine.

The station listener is a second writer (`station-listener.json`, same format): its running job (a Codex job is named Codex) and its open owner-question items appear in the same list, as `In progress` and `Needs you` rows.

A Telegram line names the repo, the Feature (the name given to `feature_watch`, so put the issue number in it) and, when the Feature's branch has a pull request, the PR number and its link: `ai-dlc · Model discovery (#166): Review → QA · PR 194` and the link on the next line. The PR comes from `gh pr view <branch>` in the Feature's checkout (cached for a minute); without `gh` or a PR the line simply has no PR part. A move back to an earlier stage says why (the judge's next step). "Done" goes out once per Feature, not on every idle. The mod adds `feature`, `branch` and `featureCwd` to each judged row for this; an older mod without them shows the session title as before.
