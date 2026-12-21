# ai-delegator

A local MCP server that lets Codex, Claude Code, and Antigravity CLI delegate work to one another while keeping the user in control of the provider, model, and reasoning level.

The server runs locally over MCP stdio and calls the provider CLIs already installed and authenticated on your machine. It does not bundle provider credentials or share accounts between users.

## Platform status

| Platform | Status |
| --- | --- |
| Linux | ✅ Tested and working (Ubuntu 26.04: Codex CLI 0.161, Claude Code 2.1.292, AGY 1.3.1) |
| Windows | ✅ Tested and working (CI covers every release; live E2E last run on 1.1.6) |
| macOS | ⚪ Not tested |

On Ubuntu, live E2E covers all five tools through real MCP stdio, the read-only/file-edit/command-required matrix for each provider, exact denial reporting, and all six cross-provider directions (each client as orchestrator calling the installed server).

Windows has been verified with real, non-mocked `delegate_codex`, `delegate_claude`, and `delegate_agy` runs on native Windows 11, including AGY read-only, file-edit, command execution, normal Git workflow, and destructive-Git blocking, plus dedicated regression tests covering both a native `.exe` and an npm `.cmd` shim. On Windows, ai-delegator resolves the target executable itself (a PATH/PATHEXT search, same order Windows uses) and spawns a native `.exe` directly with `shell: false` — no `cmd.exe` involved at all. Only a genuine `.bat`/`.cmd` shim, which can't be run without an interpreter, falls back to `cmd.exe /d /s /c`.

## What it provides

The MCP server exposes five tools:

Every `delegate_*` tool takes an optional `taskType` of `read-only` (default), `file-edit`, or `command-required`. Omitting it keeps the most restrictive `read-only` behavior.

- `delegate_codex` — delegate a task to Codex. `read-only` runs `--sandbox read-only` and `file-edit` runs `--sandbox workspace-write`, both with `approval_policy="never"` so the run cannot escalate out of the sandbox (with an `on-request` policy and an automatic approvals reviewer, Codex can otherwise escalate a read-only run into writes). `command-required` inherits the user's own Codex sandbox/approval configuration; with the default `workspace-write` sandbox, `.git` is protected, so commits depend on that configuration's approvals.
- `delegate_claude` — delegate a task to Claude Code. `read-only` uses `--permission-mode plan`; `file-edit` and `command-required` use `--permission-mode acceptEdits`, which already allows read-only Git and simple filesystem commands such as `mkdir`. `command-required` additionally pre-approves, through `--allowedTools` for that one run only, `npm test`, `npm run test/lint/typecheck/build`, `git add`, and `git commit` (Bash and PowerShell forms). Nothing is added to the user's Claude settings, and user deny rules still win. Other commands need a narrow rule in `~/.claude/settings.json` (all projects) or the project's `.claude/settings.json`. Claude checks every part of a chained or piped command, so delegated tasks should run commands separately.
- `delegate_agy` — delegate a task to Antigravity CLI (`agy`). `read-only` uses `--mode plan`; `file-edit` uses `--mode accept-edits --sandbox` and is instructed to use native file-editing tools only; `command-required` uses `--mode accept-edits` without forcing terminal sandboxing so pre-approved shell commands can run headless under AGY's own allow/deny policy, and asks AGY to run each command on its own (AGY ends the whole headless run at the first denied command, including any denied part of a chained or piped command). ai-delegator runs AGY with `--output-format stream-json`, the only output that names the exact command AGY denied, and returns the same final result object as before. **AGY read-only is advisory, not enforced.** AGY 1.3 does not stop its native file tools in headless `--mode plan` (it also writes outside the workspace), and every setting that could block writes (`write_file(...)` rules, tool execution policy, non-workspace access) is global to AGY, so it would also block `file-edit`. ai-delegator therefore instructs read-only AGY tasks not to change anything and returns any workspace file AGY still writes as a `read-only-violation` error listing the files, but it cannot prevent the write. Route work that must be guaranteed not to modify files to `delegate_claude` or `delegate_codex` with `taskType: read-only`; both enforce it. ai-delegator never passes `--dangerously-skip-permissions` and never suggests a wildcard `command(*)` allow-rule.

Denials are returned as a structured `isError` result (`reason`, `provider`, `deniedActions`, `detail` with the exact denied command or file, `guidance`, and the provider's own `response`), never as a silent success. ai-delegator does not auto-approve, elevate, or fall back to another provider.
- `list_ai_models` — discover available models and supported reasoning levels.
- `get_ai_status` — read provider status/usage when a reliable interface is available. CLI equivalent: `ai-delegator status <codex|claude|agy> --cwd DIR` (added in 1.4.0).

`model` and `reasoning` are mandatory for every delegation. ai-delegator deliberately does not auto-select a provider or model.

### Provider capability matrix

Not every provider can do every kind of delegated task headless. This is real behavior, verified directly against each CLI, not a theoretical limitation:

| Task needs... | Codex | Claude | AGY |
| --- | --- | --- | --- |
| Read files / analyze / review | ✅ | ✅ | ✅ |
| Write / edit files | ✅ with `taskType: file-edit` (workspace only) | ✅ with `taskType: file-edit` | ✅ with `taskType: file-edit` |
| Run tests / lint / typecheck / build, `git add`/`commit` | ⚠️ `command-required` follows the user's Codex sandbox/approval configuration | ✅ with `taskType: command-required`; other commands need a matching allow-rule | ✅ with `taskType: command-required` and the installer's AGY baseline; other commands need a matching allow-rule |
| Call another MCP server (e.g. a GitHub MCP tool) | untested | untested | ⚠️ same allow-rule requirement, under a separate `mcp(...)` permission category |
| Fetch a URL | untested | untested | ⚠️ same allow-rule requirement, under a separate `read_url(...)` permission category |

AGY requires a matching allow-rule for headless shell commands and other gated actions, and has no live approval channel for them mid-run.

**Practical guidance for an orchestrator using this MCP server:** route review work with `taskType: read-only` (to Claude or Codex when it must be guaranteed not to modify files), and file-editing-only work with `taskType: file-edit`. If the delegated task requires any shell command — including tests, build, lint, typecheck, package-manager commands, `git`/`gh`, commit, or push — use `taskType: command-required` even when the task also edits files, and ask for each command to be run on its own rather than chained or piped. Claude and AGY cover normal verification and commits out of the box; neither pushes by default, so the orchestrator (or the user) pushes; Codex follows its own configuration.

Current status support:

- Codex — live rate-limit/status data.
- Claude Code — cached usage/status data.
- Antigravity CLI — status unavailable until a reliable headless interface exists.

## Requirements

- Git
- Node.js and npm
- Each provider CLI you want to use, installed, authenticated, and available on `PATH`:
  - `codex`
  - `claude`
  - `agy`

Provider subscriptions, authentication, quotas, and usage remain entirely under the user's own provider accounts.

## Install

> [!NOTE]
> The automated installer is **Linux only** (Ubuntu/Debian, Fedora/RHEL, and Arch).

The package must be installed globally first (`sudo npm i -g @maximus_shogun/ai-delegator@^1`) because `sudo npx` runs from root's cache which the dropped user cannot read:

```bash
sudo npm i -g @maximus_shogun/ai-delegator@^1
```

Then run the smart installer with root privileges (required for system dependencies):

```bash
sudo ai-delegator install
```

When run in a terminal without `--yes`, the installer prompts interactively for setup choices (agent selection, baseline directory, git repository URL, and MCP registration/removal) before showing a summary and asking for confirmation.

`doctor` should be run without sudo:

```bash
ai-delegator doctor
```

### What the installer does in order

1. **System dependencies (root):** Checks for `curl` and `git`. If missing, installs them via the system package manager (`apt-get`, `dnf`, or `pacman`).
2. **Privilege drop:** Permanently drops privileges from `root` to the target user (resolved from `SUDO_USER` and `/etc/passwd`), ensuring subsequent downloads, files, and configurations are user-owned.
3. **Official CLI scripts:** Detects missing provider CLIs. For any CLI not found on `PATH`, it downloads the vendor's official installer script into a temporary directory, displays the URL, and prompts for confirmation before execution (or skips confirmation when `--yes` is passed):
   - **Claude Code:** `https://claude.ai/install.sh`
   - **Codex:** `https://chatgpt.com/codex/install.sh`
   - **Antigravity CLI (AGY):** `https://antigravity.google/cli/install.sh`
4. **Baseline folder:** Ensures a baseline working directory exists (defaults to the git repository you run the command from, or `~/dev`, or `--dir DIR`). If empty or missing, clones `--repo URL` (or initializes a new git repository if `--repo` is omitted). Refuses non-empty non-git directories.
5. **Workspace trust:** Marks the baseline directory as trusted across all installed provider configurations:
   - Claude: adds trust to `~/.claude.json`
   - Codex: adds trusted entry to `~/.codex/config.toml`
   - AGY: appends to `trustedWorkspaces` in `~/.gemini/antigravity-cli/settings.json`
6. **Skill installation:** Copies the `ai-delegator` skill folder to each CLI's skills directory (`~/.claude/skills`, `~/.codex/skills`, `~/.gemini/skills`), configuring the `ai-delegator delegate` launch prefix.
7. **MCP registration fallback:** Unless `--no-mcp` is set, registers `ai-delegator` as an MCP server across installed clients as an optional fallback.

### Installer flags

```text
sudo ai-delegator install [--dir DIR] [--repo URL] [--agents claude,codex,agy] [--yes] [--no-mcp]
```

- `--dir <path>` or `--dir=<path>`: Baseline directory to create and trust (defaults to the git repository you run the command from, or `~/dev`).
- `--repo <url>` or `--repo=<url>`: Optional git repository to clone if `--dir` is empty or missing.
- `--agents <list>` or `--agents=<list>`: Limit CLI installation, trust configuration, and skill copying to specific agents (`claude`, `codex`, `agy`). Defaults to all three.
- `--yes`: Skip interactive questions and auto-confirm vendor CLI installation scripts without prompting.
- `--no-mcp`: Skip registering the MCP server fallback in client configurations.

### Authenticate provider CLIs (manual step)

`ai-delegator` does not handle or store provider credentials. After the installer completes, sign in to each installed CLI once:

```bash
claude
codex login
agy
```

Ensure your `~/.local/bin` is in your `PATH` (the installer prints a reminder if it is not).

### CLI commands: `models` and `delegate`

You can inspect provider models and delegate tasks directly from your shell or from skills:

- **List available models and reasoning levels:**
  ```bash
  ai-delegator models <codex|claude|agy> --cwd DIR
  ```
  Example:
  ```bash
  ai-delegator models claude --cwd ~/dev
  ai-delegator models codex --cwd ~/dev
  ai-delegator models agy --cwd ~/dev
  ```

- **Delegate a task and write output to a file:**
  ```bash
  ai-delegator delegate <codex|claude|agy> --model M --reasoning R --cwd DIR [--task-type read-only|file-edit|command-required] --out FILE "<task>"
  ```
  Delegation runs the provider CLI headless, writes the full transcript to the output file, and prints only the summary and file path.

### Desktop applications

Support for Codex and Antigravity desktop applications is currently **unverified**; desktop GUI apps may not inherit terminal `PATH` or detect CLI skills folders. The MCP fallback registration is maintained for environments where the MCP server is preferred.

### Verify the installation

Run the read-only health check at any time without sudo:

```bash
ai-delegator doctor [--dir DIR]
```

It validates Node.js, server entry points, client MCP configurations, baseline git status, trust settings, and skill installations without changing configuration.

## Example usage

Once ai-delegator is registered, your lead agent can call the MCP tools directly. For example:

```text
Delegate this code review to Claude using sonnet with medium reasoning.
```

```text
Ask Codex to review the implementation using gpt-5.6-terra with high reasoning.
```

```text
Delegate this focused read-only review to AGY using gemini-3.7-flash with medium reasoning.
```

The exact model names available on a machine can change with provider CLI updates. Use `list_ai_models` rather than hard-coding assumptions when possible.

## Safety guardrails

ai-delegator includes several controls intended to prevent accidental recursive delegation:

- Cross-provider delegation boundary tracking.
- Maximum delegation depth of 3.
- Default provider-command timeout of 15 minutes.
- Timed-out child processes receive termination before forced kill.
- Explicit provider/model/reasoning selection rather than automatic routing.

The timeout can be overridden with:

```bash
export AI_DELEGATOR_TIMEOUT_MS=900000
```

## Testing

Offline/unit suite:

```bash
npm test
npm run build
```

Real-provider integration tests are intentionally separate because they invoke installed provider CLIs and can consume quota.

They require all six explicit test variables:

```text
AI_TEST_CODEX_MODEL
AI_TEST_CODEX_REASONING
AI_TEST_CLAUDE_MODEL
AI_TEST_CLAUDE_REASONING
AI_TEST_AGY_MODEL
AI_TEST_AGY_REASONING
```

Then run:

```bash
npm run test:integration
```

The integration preflight fails before Vitest starts if required configuration is missing.

## Windows notes

On Windows, ai-delegator resolves the target command itself via a Node-only PATH/PATHEXT search (the same order Windows uses: each PATH directory tried against every PATHEXT extension before moving to the next directory). A resolved native executable (`.exe`, `.com`, ...) — how `agy`, `claude`, and `codex` actually ship on Windows — is spawned directly with `shell: false`; `cmd.exe` is never involved for that case, so free-form task text is never re-parsed by a shell. Only a genuine `.bat`/`.cmd` shim (for example, an npm-installed `npm`/`npx`), or a command ai-delegator can't resolve itself, falls back to `cmd.exe /d /s /c <command> ...args` (still `shell: false`). Because cmd.exe's own parser reinterprets `% & | < > ^ "` and literal newlines even inside a quoted argument, that fallback path refuses (throws) any argument containing one of those characters rather than risk corrupting it or leaking an environment variable — this only affects providers installed as `.cmd`/`.bat` shims, and only when the task text itself contains one of those characters. This assumes providers are invoked by their short `PATH`-resolved name (`agy`, `claude`, `codex`, `npm`, ...); it is not intended to carry an absolute executable path containing spaces through `cmd.exe`, which ai-delegator never does.

AGY's headless shell-command permission allow/deny rules live in `~/.gemini/antigravity-cli/settings.json` — not in a project-local `.agy/settings.json`. Keep command permissions narrow and explicit; avoid broad wildcard rules.

AGY 1.3 matches a `command(...)` rule against a *prefix* of the command line, one whole token per space-separated part of the rule; in a `regex:` rule each part, `.*` included, matches exactly one token. So `command(git push)` allows any trailing arguments, and `command(regex:git push .*--force.*)` only ever caught `--force` as the first argument. Because Git accepts options after positional arguments and unique abbreviations (`--de` for `--delete`), the installer denies each dangerous option pattern at argument positions 1–8 separately and, since AGY has no unbounded wildcard, denies those Git commands outright when they have more than eight arguments (AGY treats a quoted argument as one token, so commit messages are unaffected). Besides destructive options, it denies options that run an arbitrary program or overwrite an arbitrary file: `git push --receive-pack/--exec`, `git fetch/pull --upload-pack`, `git grep -O/--open-files-in-pager`, and `git diff/log/show --output`. Re-check your own `regex:` deny rules with this in mind: a pattern such as `.*--tags.*` only matches the first argument.

`git push`, `pull`, `fetch`, and `switch` are deliberately not in the AGY baseline: each review of these rules found another Git abbreviation (`--m` for `--mirror`, `--e` for `--exec`), remote history is the one change a delegated run cannot undo, fetch refspecs can force-move or prune local branches, and switching branches can overwrite ignored local files such as `.env`. Syncing with remotes and moving between branches stay with the orchestrator; AGY commits on the branch it is given. If you want AGY to push anyway, add `command(regex:git push)` yourself (the installer only removes its own former spelling, `command(git push)`); the push deny rules above still apply.

These rules stop accidental destructive Git operations by a cooperative model; they are not a sandbox. `command-required` lets AGY edit files (AGY's native file tools also write outside the workspace) and run project scripts such as `npm test`, which is arbitrary code execution by design, so use it only for repositories and tasks you trust.

The published installer intentionally stays project-agnostic: it does not add repository-layout-specific rules such as `npm --prefix server ...` or `npm --prefix frontend ...`, and it does not grant `npm ci`/`npm install`, unrestricted `npx`, database migration commands, generic file-content shell access, or file creation shell commands (only `mkdir`). Project-specific commands should be added by the user only where needed. `git checkout` and `git switch` are intentionally not allowed by the default policy. `git restore`, destructive checkout/switch variants, merge/rebase/cherry-pick, destructive branch operations, and destructive pushes remain denied by default. Existing user-owned broad rules such as `command(git)`, `command(gh)`, or broad `command(regex:...)` patterns are preserved rather than silently deleted, but `doctor` reports them as unsafe/stale because they can defeat subcommand-specific guardrails.

## Security and credentials

ai-delegator does not require you to place provider API keys in this repository. It invokes the locally installed provider CLIs, which continue to use their own authentication mechanisms.

Do not commit provider credentials, tokens, or private MCP environment values to Git.

## License

MIT — see [LICENSE](LICENSE).
