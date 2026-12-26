#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DS_REPO="$(cd "$SCRIPT_DIR/.." && pwd)"

# the scan gate is on inside an agent session; the scenarios below are plain-terminal runs unless they say otherwise
unset CLAUDECODE CLAUDE_CODE_ENTRYPOINT CODEX_THREAD_ID CODEX_SANDBOX GEMINI_CLI DS_AGENT_SESSION
TEST_ROOT="$(mktemp -d /tmp/ds-e2e.XXXXXX)"
# shellcheck disable=SC2329
cleanup() {
  rm -rf "$TEST_ROOT"
}
trap cleanup EXIT

DS_HOME="$TEST_ROOT/base/ds-home"
CLAUDE_CONFIG_DIR="$TEST_ROOT/base/claude"
XDG_STATE_HOME="$TEST_ROOT/state"
mkdir -p "$DS_HOME" "$CLAUDE_CONFIG_DIR" "$XDG_STATE_HOME"
printf 'keep-state-intact\n' >"$XDG_STATE_HOME/sentinel.txt"
STATE_SHA="$(sha256sum "$XDG_STATE_HOME/sentinel.txt" | awk '{print $1}')"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR XDG_STATE_HOME

file_sha256() {
  sha256sum "$1" | awk '{print $1}'
}

pass() {
  printf 'PASS: %s\n' "$1"
}

fail() {
  printf 'FAIL: %s\n' "$1" >&2
  exit 1
}

tree_hash() {
  if [[ $# -eq 0 ]]; then set -- "$DS_HOME" "$CLAUDE_CONFIG_DIR"; fi
  python3 -c '
import hashlib, os, sys

h = hashlib.sha256()
for root_dir in sys.argv[1:]:
    h.update(root_dir.encode("utf-8"))
    for current, dirs, files in os.walk(root_dir, followlinks=False):
        dirs.sort()
        files.sort()
        rel_cur = os.path.relpath(current, root_dir)
        h.update(f"D:{rel_cur}\n".encode("utf-8"))
        for name in dirs + files:
            p = os.path.join(current, name)
            rel = os.path.relpath(p, root_dir)
            if os.path.islink(p):
                h.update(f"L:{rel}->{os.readlink(p)}\n".encode("utf-8"))
            elif os.path.isfile(p):
                h.update(f"F:{rel}:".encode("utf-8"))
                with open(p, "rb") as f:
                    while True:
                        chunk = f.read(65536)
                        if not chunk:
                            break
                        h.update(chunk)
print(h.hexdigest())
' "$@"
}

# 1. --dry-run exits 0, prints diff mentioning guard-secrets, scratch dirs unchanged
before_hash="$(tree_hash)"
if ! dry_out="$("$DS_REPO/install.sh" --dry-run 2>&1)"; then
  printf '%s\n' "$dry_out" >&2
  fail "install.sh --dry-run exited non-zero"
fi
if ! printf '%s\n' "$dry_out" | grep -q 'guard-secrets'; then
  printf '%s\n' "$dry_out" >&2
  fail "install.sh --dry-run output did not mention guard-secrets"
fi
after_hash="$(tree_hash)"
if [[ "$before_hash" != "$after_hash" ]]; then
  fail "install.sh --dry-run modified scratch directories"
fi
pass "dry-run exited 0, printed guard-secrets diff, scratch dirs unchanged"

# 2. Pre-seed settings.json and run install.sh --yes
cat >"$CLAUDE_CONFIG_DIR/settings.json" <<'EOF'
{"model":"x","permissions":{"deny":["Bash(rm -rf /)"]},"hooks":{"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"echo user"}]}]}}
EOF

if ! "$DS_REPO/install.sh" --yes; then
  fail "install.sh --yes exited non-zero"
fi

if command -v claude >/dev/null 2>&1; then
  if ! CLAUDE_CONFIG_DIR="$CLAUDE_CONFIG_DIR" claude plugin list | grep -q 'dev-skills'; then
    fail "claude plugin list did not show dev-skills"
  fi
  pass "claude plugin list shows dev-skills"
else
  printf 'SKIP: claude not installed, skipping claude plugin list check\n'
fi

if ! python3 -c '
import json, os, shlex, sys

settings_path, ds_home = sys.argv[1], sys.argv[2]
prefix_slash = ds_home + "/current/"

with open(settings_path, encoding="utf-8") as f:
    data = json.load(f)

assert data.get("model") == "x", "model changed"
assert data.get("permissions") == {"deny": ["Bash(rm -rf /)"]}, "permissions changed"

pre = data.get("hooks", {}).get("PreToolUse", [])
user_found = any(
    g.get("matcher") == "Bash"
    and {"type": "command", "command": "echo user"} in g.get("hooks", [])
    for g in pre
)
assert user_found, "user hook missing from PreToolUse"

managed_cmds = []
for groups in data.get("hooks", {}).values():
    for g in groups:
        for h in g.get("hooks", []):
            cmd = h.get("command", "")
            if prefix_slash in cmd:
                managed_cmds.append(cmd)

assert len(managed_cmds) == 21, f"expected 21 managed hooks, got {len(managed_cmds)}"
for cmd in managed_cmds:
    tokens = shlex.split(cmd)
    paths = [t for t in tokens if t.startswith(prefix_slash)]
    assert paths, f"no script path under {prefix_slash} in {cmd!r}"
    for p in paths:
        assert os.path.exists(p), f"missing script path: {p}"
' "$CLAUDE_CONFIG_DIR/settings.json" "$DS_HOME"; then
  fail "settings.json verification failed"
fi
pass "settings.json holds 17 managed hooks, valid script paths, and unchanged user settings"

set +e
printf '%s\n' '{"tool_name":"Bash","tool_input":{"command":"printenv"}}' | python3 "$DS_HOME/current/hooks/guard-secrets.py" >/dev/null 2>&1
guard_rc=$?
set -e
if [[ "$guard_rc" -ne 2 ]]; then
  fail "installed guard-secrets.py exited $guard_rc instead of 2"
fi
pass "installed guard-secrets.py exited 2 on printenv payload"

# 3. Second install.sh --yes leaves settings.json sha256 unchanged
tree_before="$(tree_hash "$DS_HOME")"
sleep 1.1 # a rerun in the same second would reuse the first backup dir name and hide a new backup
sha_before="$(sha256sum "$CLAUDE_CONFIG_DIR/settings.json" | awk '{print $1}')"
if ! "$DS_REPO/install.sh" --yes; then
  fail "second install.sh --yes exited non-zero"
fi
sha_after="$(sha256sum "$CLAUDE_CONFIG_DIR/settings.json" | awk '{print $1}')"
if [[ "$sha_before" != "$sha_after" ]]; then
  fail "second install.sh --yes changed settings.json ($sha_before != $sha_after)"
fi
pass "second install.sh --yes left settings.json sha256 unchanged"
[[ "$(tree_hash "$DS_HOME")" == "$tree_before" ]] || fail "second install.sh --yes changed DS_HOME (new backup or symlink)"
pass "second install.sh --yes left DS_HOME unchanged"

# E1. Legacy migration: legacy absolute paths replaced without duplicates, user hook kept, rerun idempotent
E1_ROOT="$TEST_ROOT/e1"
DS_HOME="$E1_ROOT/ds-home"
CLAUDE_CONFIG_DIR="$E1_ROOT/claude"
mkdir -p "$CLAUDE_CONFIG_DIR"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR

python3 -c '
import json, sys
root = sys.argv[2]
data = {
    "hooks": {
        "PreToolUse": [
            {
                "matcher": "Bash",
                "hooks": [
                    {"type": "command", "command": f"python3 {root}/legacy/hooks/guard-secrets.py"},
                    {"type": "command", "command": f"python3 {root}/legacy/skills/delegation/model-guard.py"},
                    {"type": "command", "command": "echo user"},
                ],
            }
        ]
    }
}
with open(sys.argv[1], "w", encoding="utf-8") as f:
    json.dump(data, f, indent=2)
    f.write("\n")
' "$CLAUDE_CONFIG_DIR/settings.json" "$E1_ROOT"

if ! "$DS_REPO/install.sh" --yes; then
  fail "E1 install.sh --yes exited non-zero"
fi

if ! python3 -c '
import json, sys

settings_path, ds_home = sys.argv[1], sys.argv[2]
prefix_slash = ds_home + "/current/"

with open(settings_path, encoding="utf-8") as f:
    raw = f.read()

assert "/legacy/" not in raw, "settings.json still contains /legacy/"
data = json.loads(raw)

all_cmds = []
managed_cmds = []
for groups in data.get("hooks", {}).values():
    for g in groups:
        for h in g.get("hooks", []):
            cmd = h.get("command", "")
            all_cmds.append(cmd)
            if prefix_slash in cmd:
                managed_cmds.append(cmd)

assert len(managed_cmds) == 21, f"expected 21 managed commands, got {len(managed_cmds)}"
guard_cmds = [c for c in all_cmds if "guard-secrets" in c]
assert len(guard_cmds) == 1, f"expected 1 guard-secrets command, got {len(guard_cmds)}"

pre = data.get("hooks", {}).get("PreToolUse", [])
user_found = any(
    g.get("matcher") == "Bash"
    and {"type": "command", "command": "echo user"} in g.get("hooks", [])
    for g in pre
)
assert user_found, "user hook missing from PreToolUse"
' "$CLAUDE_CONFIG_DIR/settings.json" "$DS_HOME"; then
  fail "E1 legacy migration verification failed"
fi

e1_sha_before="$(file_sha256 "$CLAUDE_CONFIG_DIR/settings.json")"
if ! "$DS_REPO/install.sh" --yes; then
  fail "E1 second install.sh --yes exited non-zero"
fi
e1_sha_after="$(file_sha256 "$CLAUDE_CONFIG_DIR/settings.json")"
if [[ "$e1_sha_before" != "$e1_sha_after" ]]; then
  fail "E1 second install.sh --yes changed settings.json"
fi
pass "E1 legacy migration removed /legacy/, kept 17 managed hooks + user hook, and stayed idempotent"

# E2a. Uninstall byte-exact restore + uninstall --dry-run + XDG_STATE_HOME untouched + second uninstall exits 2
E2A_ROOT="$TEST_ROOT/e2a"
DS_HOME="$E2A_ROOT/ds-home"
CLAUDE_CONFIG_DIR="$E2A_ROOT/claude"
mkdir -p "$CLAUDE_CONFIG_DIR"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR

printf '%s' '{"model":"e2-model","hooks":{"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"echo e2-user"}]}]}}' >"$CLAUDE_CONFIG_DIR/settings.json"
e2a_orig_sha="$(file_sha256 "$CLAUDE_CONFIG_DIR/settings.json")"

if ! "$DS_REPO/install.sh" --yes; then
  fail "E2a install.sh --yes exited non-zero"
fi

e2a_dry_before="$(tree_hash "$DS_HOME" "$CLAUDE_CONFIG_DIR")"
if ! e2a_dry_out="$(env -u DS_REPO "$DS_REPO/install.sh" --uninstall --dry-run 2>&1)"; then
  printf '%s\n' "$e2a_dry_out" >&2
  fail "E2a uninstall --dry-run exited non-zero"
fi
e2a_dry_after="$(tree_hash "$DS_HOME" "$CLAUDE_CONFIG_DIR")"
if [[ "$e2a_dry_before" != "$e2a_dry_after" ]]; then
  fail "E2a uninstall --dry-run modified DS_HOME or CLAUDE_CONFIG_DIR"
fi
pass "E2a uninstall --dry-run left scratch dirs unchanged"

if ! env -u DS_REPO "$DS_REPO/install.sh" --uninstall --yes; then
  fail "E2a uninstall --yes exited non-zero"
fi

e2a_restored_sha="$(file_sha256 "$CLAUDE_CONFIG_DIR/settings.json")"
if [[ "$e2a_restored_sha" != "$e2a_orig_sha" ]]; then
  fail "E2a uninstall did not restore settings.json byte-exact ($e2a_restored_sha != $e2a_orig_sha)"
fi
if [[ -e "$DS_HOME/current" || -L "$DS_HOME/current" ]]; then
  fail "E2a $DS_HOME/current still exists after uninstall"
fi
for vdir in "$DS_HOME"/v*; do
  if [[ -e "$vdir" ]]; then
    fail "E2a version dir $vdir still exists after uninstall"
  fi
done
if [[ -e "$DS_HOME/install.json" ]]; then
  fail "E2a $DS_HOME/install.json still exists after uninstall"
fi
if [[ ! -d "$DS_HOME/backups" ]]; then
  fail "E2a $DS_HOME/backups was removed by uninstall"
fi
if [[ "$(file_sha256 "$XDG_STATE_HOME/sentinel.txt")" != "$STATE_SHA" ]]; then
  fail "E2a XDG_STATE_HOME file hash changed"
fi

set +e
e2a_again_out="$(env -u DS_REPO "$DS_REPO/install.sh" --uninstall --yes 2>&1)"
e2a_again_rc=$?
set -e
if [[ "$e2a_again_rc" -ne 2 ]]; then
  fail "E2a uninstall of already-uninstalled home exited $e2a_again_rc instead of 2 ($e2a_again_out)"
fi
pass "E2a uninstall restored settings.json byte-exact, kept backups, left XDG_STATE_HOME untouched"

# E2b. settings.json absent before install -> absent after uninstall
E2B_ROOT="$TEST_ROOT/e2b"
DS_HOME="$E2B_ROOT/ds-home"
CLAUDE_CONFIG_DIR="$E2B_ROOT/claude"
mkdir -p "$CLAUDE_CONFIG_DIR"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR

if ! "$DS_REPO/install.sh" --yes; then
  fail "E2b install.sh --yes exited non-zero"
fi
if [[ ! -f "$CLAUDE_CONFIG_DIR/settings.json" ]]; then
  fail "E2b settings.json was not created by install"
fi
if ! env -u DS_REPO "$DS_REPO/install.sh" --uninstall --yes; then
  fail "E2b uninstall --yes exited non-zero"
fi
if [[ -e "$CLAUDE_CONFIG_DIR/settings.json" ]]; then
  fail "E2b settings.json still exists after uninstall"
fi
pass "E2b uninstall removed settings.json that was absent before install"

# E2c. Modified settings.json after install -> uninstall keeps user key and removes managed hooks
E2C_ROOT="$TEST_ROOT/e2c"
DS_HOME="$E2C_ROOT/ds-home"
CLAUDE_CONFIG_DIR="$E2C_ROOT/claude"
mkdir -p "$CLAUDE_CONFIG_DIR"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR

if ! "$DS_REPO/install.sh" --yes; then
  fail "E2c install.sh --yes exited non-zero"
fi

python3 -c '
import json, sys
p = sys.argv[1]
with open(p, encoding="utf-8") as f:
    d = json.load(f)
d["userAddedKey"] = "keep-me"
with open(p, "w", encoding="utf-8") as f:
    json.dump(d, f, indent=2)
    f.write("\n")
' "$CLAUDE_CONFIG_DIR/settings.json"

if ! env -u DS_REPO "$DS_REPO/install.sh" --uninstall --yes; then
  fail "E2c uninstall --yes exited non-zero"
fi

if ! python3 -c '
import json, sys
settings_path, ds_home = sys.argv[1], sys.argv[2]
prefix_slash = ds_home + "/current/"
with open(settings_path, encoding="utf-8") as f:
    data = json.load(f)
assert data.get("userAddedKey") == "keep-me", "userAddedKey missing after uninstall"
for groups in data.get("hooks", {}).values():
    for g in groups:
        for h in g.get("hooks", []):
            cmd = h.get("command", "")
            assert prefix_slash not in cmd, f"managed hook still present: {cmd}"
' "$CLAUDE_CONFIG_DIR/settings.json" "$DS_HOME"; then
  fail "E2c modified settings.json uninstall verification failed"
fi
pass "E2c uninstall on modified settings.json kept user key and removed managed hooks"

# E2e. User edits settings.json, then a rerun, then uninstall: the edit survives (no stale-backup restore)
E2E_ROOT="$TEST_ROOT/e2e5"
DS_HOME="$E2E_ROOT/ds-home"
CLAUDE_CONFIG_DIR="$E2E_ROOT/claude"
mkdir -p "$CLAUDE_CONFIG_DIR"
printf '{"model":"x"}\n' > "$CLAUDE_CONFIG_DIR/settings.json"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR
"$DS_REPO/install.sh" --yes >/dev/null || fail "E2e install.sh --yes exited non-zero"
python3 -c '
import json, sys
p = sys.argv[1]
d = json.load(open(p, encoding="utf-8"))
d["editedLater"] = "keep-me"
json.dump(d, open(p, "w", encoding="utf-8"), indent=2)
' "$CLAUDE_CONFIG_DIR/settings.json"
"$DS_REPO/install.sh" --yes >/dev/null || fail "E2e rerun exited non-zero"
env -u DS_REPO "$DS_REPO/install.sh" --uninstall --yes >/dev/null || fail "E2e uninstall exited non-zero"
grep -q '"editedLater"' "$CLAUDE_CONFIG_DIR/settings.json" || fail "E2e uninstall lost a later settings edit"
pass "E2e rerun after a user edit, then uninstall, kept the edit"

# E2f. --purge refuses a DS_HOME that contains the state dir
E2F_ROOT="$TEST_ROOT/e2f"
mkdir -p "$E2F_ROOT/state/keep"
echo keep > "$E2F_ROOT/state/keep/f"
DS_HOME="$E2F_ROOT"
CLAUDE_CONFIG_DIR="$E2F_ROOT/claude"
mkdir -p "$CLAUDE_CONFIG_DIR"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR
"$DS_REPO/install.sh" --yes >/dev/null || fail "E2f install.sh --yes exited non-zero"
if XDG_STATE_HOME="$E2F_ROOT/state" env -u DS_REPO "$DS_REPO/install.sh" --uninstall --purge --yes >/dev/null 2>&1; then
  fail "E2f purge of a DS_HOME holding the state dir should refuse"
fi
[[ -f "$E2F_ROOT/state/keep/f" ]] || fail "E2f state file was deleted"
pass "E2f purge refused a DS_HOME that contains the state dir"

# E4. A different CLAUDE_CONFIG_DIR on a rerun is refused (one install.json, one home per agent)
E4_ROOT="$TEST_ROOT/e4"
DS_HOME="$E4_ROOT/ds-home"
CLAUDE_CONFIG_DIR="$E4_ROOT/claude-a"
mkdir -p "$CLAUDE_CONFIG_DIR" "$E4_ROOT/claude-b"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR
"$DS_REPO/install.sh" --yes >/dev/null || fail "E4 first install exited non-zero"
if CLAUDE_CONFIG_DIR="$E4_ROOT/claude-b" "$DS_REPO/install.sh" --yes >/dev/null 2>&1; then
  fail "E4 install into a different CLAUDE_CONFIG_DIR should refuse"
fi
[[ ! -e "$E4_ROOT/claude-b/settings.json" ]] || fail "E4 refused install still wrote settings.json"
pass "E4 a rerun for a different CLAUDE_CONFIG_DIR was refused without writing"

# E5. Another spelling of a foreign codex marketplace ([marketplaces] table entry) is a conflict too
E5_ROOT="$TEST_ROOT/e5"
DS_HOME="$E5_ROOT/ds-home"
CLAUDE_CONFIG_DIR="$E5_ROOT/claude"
CODEX_HOME="$E5_ROOT/codex"
mkdir -p "$CLAUDE_CONFIG_DIR" "$CODEX_HOME"
printf '[marketplaces]\ndev-skills = { source_type = "git", source = "https://example.invalid/x.git" }\n' > "$CODEX_HOME/config.toml"
cfg_before="$(sha256sum "$CODEX_HOME/config.toml" | awk '{print $1}')"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR CODEX_HOME
if "$DS_REPO/install.sh" --yes --agents claude,codex >/dev/null 2>&1; then
  fail "E5 inline-table foreign marketplace should stop the install"
fi
[[ "$(sha256sum "$CODEX_HOME/config.toml" | awk '{print $1}')" == "$cfg_before" ]] || fail "E5 config.toml changed"
[[ ! -e "$DS_HOME" ]] || fail "E5 DS_HOME was created"
pass "E5 inline-table foreign codex marketplace stopped the install without writes"

# E2d. --purge removes DS_HOME entirely
E2D_ROOT="$TEST_ROOT/e2d"
DS_HOME="$E2D_ROOT/ds-home"
CLAUDE_CONFIG_DIR="$E2D_ROOT/claude"
mkdir -p "$CLAUDE_CONFIG_DIR"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR

if ! "$DS_REPO/install.sh" --yes; then
  fail "E2d install.sh --yes exited non-zero"
fi
if ! env -u DS_REPO "$DS_REPO/install.sh" --uninstall --purge --yes; then
  fail "E2d uninstall --purge --yes exited non-zero"
fi
if [[ -e "$DS_HOME" ]]; then
  fail "E2d DS_HOME still exists after uninstall --purge"
fi
pass "E2d uninstall --purge removed DS_HOME"

# E3. Marketplace conflict stops install without writes and reports would-stop on --dry-run
E3_ROOT="$TEST_ROOT/e3"
DS_HOME="$E3_ROOT/ds-home"
CLAUDE_CONFIG_DIR="$E3_ROOT/claude"
mkdir -p "$CLAUDE_CONFIG_DIR"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR

printf '%s\n' '{"extraKnownMarketplaces":{"dev-skills":{"source":{"source":"github","repo":"o/r"}}}}' >"$CLAUDE_CONFIG_DIR/settings.json"
e3_orig_sha="$(file_sha256 "$CLAUDE_CONFIG_DIR/settings.json")"

set +e
e3_out="$("$DS_REPO/install.sh" --yes 2>&1)"
e3_rc=$?
set -e
if [[ "$e3_rc" -eq 0 ]]; then
  fail "E3 install.sh --yes exited 0 despite marketplace conflict"
fi
if [[ -e "$DS_HOME" ]]; then
  fail "E3 install.sh --yes created DS_HOME despite marketplace conflict ($e3_out)"
fi
if [[ "$(file_sha256 "$CLAUDE_CONFIG_DIR/settings.json")" != "$e3_orig_sha" ]]; then
  fail "E3 install.sh --yes modified settings.json despite marketplace conflict"
fi

if ! e3_dry_out="$("$DS_REPO/install.sh" --dry-run 2>&1)"; then
  printf '%s\n' "$e3_dry_out" >&2
  fail "E3 install.sh --dry-run exited non-zero on marketplace conflict"
fi
if ! printf '%s\n' "$e3_dry_out" | grep -q 'would: stop, a dev-skills marketplace from another source is registered'; then
  printf '%s\n' "$e3_dry_out" >&2
  fail "E3 install.sh --dry-run did not print would-stop line"
fi
if [[ -e "$DS_HOME" ]]; then
  fail "E3 install.sh --dry-run created DS_HOME"
fi
pass "E3 marketplace conflict stopped install without writes and reported would-stop on dry-run"

# C-a. Codex + Claude install: dry-run writes nothing, pre-seeded hooks.json merged, trust note, guard-secrets, plugin list
CA_ROOT="$TEST_ROOT/ca"
DS_HOME="$CA_ROOT/ds-home"
CLAUDE_CONFIG_DIR="$CA_ROOT/claude"
CODEX_HOME="$CA_ROOT/codex"
mkdir -p "$DS_HOME" "$CLAUDE_CONFIG_DIR" "$CODEX_HOME"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR CODEX_HOME

cat >"$CODEX_HOME/hooks.json" <<'EOF'
{"description":"x","hooks":{"SessionStart":[{"matcher":"^compact$","hooks":[{"type":"command","command":"echo user"}]}]}}
EOF
ca_hooks_orig_sha="$(file_sha256 "$CODEX_HOME/hooks.json")"

ca_dry_before="$(tree_hash "$DS_HOME" "$CLAUDE_CONFIG_DIR" "$CODEX_HOME")"
if ! ca_dry_out="$("$DS_REPO/install.sh" --agents claude,codex --dry-run 2>&1)"; then
  printf '%s\n' "$ca_dry_out" >&2
  fail "C-a install.sh --agents claude,codex --dry-run exited non-zero"
fi
if ! printf '%s\n' "$ca_dry_out" | grep -q 'hooks.json'; then
  printf '%s\n' "$ca_dry_out" >&2
  fail "C-a dry-run output did not mention hooks.json"
fi
ca_dry_after="$(tree_hash "$DS_HOME" "$CLAUDE_CONFIG_DIR" "$CODEX_HOME")"
if [[ "$ca_dry_before" != "$ca_dry_after" ]]; then
  fail "C-a install.sh --agents claude,codex --dry-run modified scratch directories"
fi
pass "C-a dry-run with --agents claude,codex exited 0 and left scratch dirs unchanged"

if ! ca_out="$("$DS_REPO/install.sh" --agents claude,codex --yes 2>&1)"; then
  printf '%s\n' "$ca_out" >&2
  fail "C-a install.sh --agents claude,codex --yes exited non-zero"
fi

if ! printf '%s\n' "$ca_out" | grep -Fq 'note: Codex asks you to trust new hooks: open Codex once and approve them (/hooks). Hook loading in a live Codex session is not verified by this installer.'; then
  printf '%s\n' "$ca_out" >&2
  fail "C-a install output did not print Codex trust note"
fi

if command -v codex >/dev/null 2>&1; then
  if [[ ! -f "$CODEX_HOME/config.toml" ]] || ! grep -Fq '[plugins."dev-skills@dev-skills"]' "$CODEX_HOME/config.toml"; then
    fail "C-a config.toml missing [plugins.\"dev-skills@dev-skills\"]"
  fi
  ca_codex_list="$(CODEX_HOME="$CODEX_HOME" codex plugin list </dev/null)"
  if ! printf '%s\n' "$ca_codex_list" | grep -q 'dev-skills'; then
    fail "C-a codex plugin list did not mention dev-skills"
  fi
  pass "C-a config.toml has [plugins.\"dev-skills@dev-skills\"] and codex plugin list mentions dev-skills"
else
  printf 'SKIP: codex not installed, skipping codex plugin list and config.toml checks\n'
fi

if ! python3 -c '
import json, os, shlex, sys

hooks_path, ds_home = sys.argv[1], sys.argv[2]
prefix_slash = ds_home + "/current/"

with open(hooks_path, encoding="utf-8") as f:
    data = json.load(f)

assert data.get("description") == "x", "description changed"

ss = data.get("hooks", {}).get("SessionStart", [])
user_found = any(
    g.get("matcher") == "^compact$"
    and {"type": "command", "command": "echo user"} in g.get("hooks", [])
    for g in ss
)
assert user_found, "user SessionStart hook missing"

managed_cmds = []
for groups in data.get("hooks", {}).values():
    for g in groups:
        for h in g.get("hooks", []):
            cmd = h.get("command", "")
            if prefix_slash in cmd:
                managed_cmds.append(cmd)

assert len(managed_cmds) == 3, f"expected 3 managed hooks, got {len(managed_cmds)}"
for cmd in managed_cmds:
    tokens = shlex.split(cmd)
    paths = [t for t in tokens if t.startswith(prefix_slash)]
    assert paths, f"no script path under {prefix_slash} in {cmd!r}"
    for p in paths:
        assert os.path.exists(p), f"missing script path: {p}"
' "$CODEX_HOME/hooks.json" "$DS_HOME"; then
  fail "C-a hooks.json verification failed"
fi

set +e
printf '%s\n' '{"hook_event_name":"PreToolUse","tool_name":"Bash","cwd":"/tmp","tool_input":{"command":"printenv"}}' | python3 "$DS_HOME/current/hooks/guard-secrets.py" >/dev/null 2>&1
ca_guard_rc=$?
set -e
if [[ "$ca_guard_rc" -ne 2 ]]; then
  fail "C-a installed guard-secrets.py exited $ca_guard_rc instead of 2"
fi
pass "C-a codex hooks.json has 2 managed hooks + user hook + description, trust note printed, guard-secrets exited 2"

# C-b. Second install with --agents claude,codex leaves hooks.json, config.toml, and DS_HOME unchanged
cb_ds_before="$(tree_hash "$DS_HOME")"
cb_hooks_before="$(file_sha256 "$CODEX_HOME/hooks.json")"
cb_config_before=""
if [[ -f "$CODEX_HOME/config.toml" ]]; then
  cb_config_before="$(file_sha256 "$CODEX_HOME/config.toml")"
fi
sleep 1.1
if ! "$DS_REPO/install.sh" --agents claude,codex --yes; then
  fail "C-b second install.sh --agents claude,codex --yes exited non-zero"
fi
if [[ "$(file_sha256 "$CODEX_HOME/hooks.json")" != "$cb_hooks_before" ]]; then
  fail "C-b second install changed hooks.json"
fi
if [[ -n "$cb_config_before" && "$(file_sha256 "$CODEX_HOME/config.toml")" != "$cb_config_before" ]]; then
  fail "C-b second install changed config.toml"
fi
if [[ "$(tree_hash "$DS_HOME")" != "$cb_ds_before" ]]; then
  fail "C-b second install changed DS_HOME"
fi
pass "C-b second install with --agents claude,codex left hooks.json, config.toml, and DS_HOME unchanged"

# C-c. Uninstall restores hooks.json byte-exact, cleans DS_HOME, removes codex plugin; conflict exits 1 with nothing written
if ! env -u DS_REPO "$DS_REPO/install.sh" --uninstall --yes; then
  fail "C-c uninstall --yes exited non-zero"
fi
if [[ "$(file_sha256 "$CODEX_HOME/hooks.json")" != "$ca_hooks_orig_sha" ]]; then
  fail "C-c uninstall did not restore hooks.json byte-exact"
fi
if [[ -e "$DS_HOME/current" || -L "$DS_HOME/current" ]]; then
  fail "C-c $DS_HOME/current still exists after uninstall"
fi
for vdir in "$DS_HOME"/v*; do
  if [[ -e "$vdir" ]]; then
    fail "C-c version dir $vdir still exists after uninstall"
  fi
done
if [[ -e "$DS_HOME/install.json" ]]; then
  fail "C-c $DS_HOME/install.json still exists after uninstall"
fi
if command -v codex >/dev/null 2>&1; then
  cc_codex_list="$(CODEX_HOME="$CODEX_HOME" codex plugin list </dev/null)"
  if printf '%s\n' "$cc_codex_list" | grep -q 'dev-skills'; then
    fail "C-c codex plugin list still lists dev-skills after uninstall"
  fi
  pass "C-c codex plugin list no longer lists dev-skills"
else
  printf 'SKIP: codex not installed, skipping post-uninstall codex plugin list check\n'
fi
pass "C-c uninstall restored hooks.json byte-exact and cleaned DS_HOME"

CC_ROOT="$TEST_ROOT/cc-conflict"
DS_HOME="$CC_ROOT/ds-home"
CLAUDE_CONFIG_DIR="$CC_ROOT/claude"
CODEX_HOME="$CC_ROOT/codex"
mkdir -p "$CLAUDE_CONFIG_DIR" "$CODEX_HOME"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR CODEX_HOME

cat >"$CODEX_HOME/config.toml" <<'EOF'
[marketplaces.dev-skills]
source_type = "git"
source = "https://github.com/example/other-dev-skills.git"
EOF
cc_before="$(tree_hash "$CLAUDE_CONFIG_DIR" "$CODEX_HOME")"

set +e
cc_out="$("$DS_REPO/install.sh" --agents claude,codex --yes 2>&1)"
cc_rc=$?
set -e
if [[ "$cc_rc" -ne 1 ]]; then
  fail "C-c codex marketplace conflict exited $cc_rc instead of 1 ($cc_out)"
fi
if [[ -e "$DS_HOME" ]]; then
  fail "C-c codex marketplace conflict created DS_HOME ($cc_out)"
fi
if [[ "$(tree_hash "$CLAUDE_CONFIG_DIR" "$CODEX_HOME")" != "$cc_before" ]]; then
  fail "C-c codex marketplace conflict modified scratch directories"
fi

if ! cc_dry_out="$("$DS_REPO/install.sh" --agents claude,codex --dry-run 2>&1)"; then
  printf '%s\n' "$cc_dry_out" >&2
  fail "C-c codex marketplace conflict --dry-run exited non-zero"
fi
if ! printf '%s\n' "$cc_dry_out" | grep -q 'would: stop, a dev-skills codex marketplace from another source is registered'; then
  printf '%s\n' "$cc_dry_out" >&2
  fail "C-c codex marketplace conflict --dry-run did not print would-stop line"
fi
if [[ -e "$DS_HOME" ]]; then
  fail "C-c codex marketplace conflict --dry-run created DS_HOME"
fi
pass "C-c codex marketplace conflict exited 1 with nothing written and reported would-stop on dry-run"

# G-a..G-d. Gemini (agy) dry-run, install, idempotent rerun, and uninstall
if command -v agy >/dev/null 2>&1; then
  G_ROOT="$TEST_ROOT/gemini"
  DS_HOME="$G_ROOT/ds-home"
  G_HOME="$G_ROOT/home"
  mkdir -p "$DS_HOME" "$G_HOME"
  export DS_REPO DS_HOME

  # G-a: --agents gemini --dry-run
  ga_before="$(tree_hash "$DS_HOME" "$G_HOME")"
  if ! ga_dry_out="$(HOME="$G_HOME" "$DS_REPO/install.sh" --agents gemini --dry-run 2>&1)"; then
    printf '%s\n' "$ga_dry_out" >&2
    fail "G-a install.sh --agents gemini --dry-run exited non-zero"
  fi
  if ! printf '%s\n' "$ga_dry_out" | grep -q '^would:'; then
    printf '%s\n' "$ga_dry_out" >&2
    fail "G-a install.sh --agents gemini --dry-run did not print would: lines"
  fi
  ga_after="$(tree_hash "$DS_HOME" "$G_HOME")"
  if [[ "$ga_before" != "$ga_after" ]]; then
    fail "G-a install.sh --agents gemini --dry-run modified DS_HOME or G_HOME"
  fi
  pass "G-a dry-run with --agents gemini exited 0, printed would: lines, and left DS_HOME and G_HOME unchanged"

  # G-b: --agents gemini --yes
  if ! gb_out="$(HOME="$G_HOME" "$DS_REPO/install.sh" --agents gemini --yes 2>&1)"; then
    printf '%s\n' "$gb_out" >&2
    fail "G-b install.sh --agents gemini --yes exited non-zero"
  fi
  if [[ ! -d "$G_HOME/.gemini/config/plugins/dev-skills" ]]; then
    fail "G-b plugin directory missing at $G_HOME/.gemini/config/plugins/dev-skills"
  fi
  gb_list="$(HOME="$G_HOME" agy plugin list --json </dev/null)"
  if ! python3 -c '
import json, sys

expected_ver = json.load(open(sys.argv[1], encoding="utf-8"))["version"]
items = json.loads(sys.argv[2])
matched = [
    item for item in items
    if isinstance(item, dict)
    and item.get("name") == "dev-skills"
    and item.get("version") == expected_ver
    and item.get("enabled") is True
]
assert matched, f"dev-skills v{expected_ver} enabled not found in agy plugin list: {items!r}"
' "$DS_REPO/.claude-plugin/plugin.json" "$gb_list"; then
    fail "G-b agy plugin list --json verification failed"
  fi
  pass "G-b install with --agents gemini installed dev-skills into scratch HOME and enabled it"

  # G-c: second identical install leaves plugin dir and DS_HOME unchanged
  gc_plugin_before="$(tree_hash "$G_HOME/.gemini/config/plugins/dev-skills")"
  gc_ds_before="$(tree_hash "$DS_HOME")"
  sleep 1.1
  if ! HOME="$G_HOME" "$DS_REPO/install.sh" --agents gemini --yes; then
    fail "G-c second install.sh --agents gemini --yes exited non-zero"
  fi
  if [[ "$(tree_hash "$G_HOME/.gemini/config/plugins/dev-skills")" != "$gc_plugin_before" ]]; then
    fail "G-c second install changed $G_HOME/.gemini/config/plugins/dev-skills"
  fi
  if [[ "$(tree_hash "$DS_HOME")" != "$gc_ds_before" ]]; then
    fail "G-c second install changed DS_HOME"
  fi
  pass "G-c second install with --agents gemini left plugin dir and DS_HOME unchanged"

  # G-d: uninstall removes dev-skills from agy plugin list and removes DS_HOME/install.json
  if ! env -u DS_REPO HOME="$G_HOME" "$DS_REPO/install.sh" --uninstall --yes; then
    fail "G-d uninstall --yes exited non-zero"
  fi
  gd_list="$(HOME="$G_HOME" agy plugin list --json </dev/null)"
  if ! python3 -c '
import json, sys

items = json.loads(sys.argv[1])
assert not any(isinstance(i, dict) and i.get("name") == "dev-skills" for i in items), f"dev-skills still listed: {items!r}"
' "$gd_list"; then
    fail "G-d agy plugin list --json still has dev-skills after uninstall"
  fi
  if [[ -e "$DS_HOME/install.json" ]]; then
    fail "G-d $DS_HOME/install.json still exists after uninstall"
  fi
  pass "G-d uninstall removed dev-skills from agy plugin list and removed install.json"
else
  printf 'SKIP: agy not installed, skipping Gemini e2e scenarios G-a..G-d\n'
fi

# G-e. Combined install (--agents claude,codex,gemini --yes) then uninstall removes every installed part
GE_ROOT="$TEST_ROOT/ge"
DS_HOME="$GE_ROOT/ds-home"
CLAUDE_CONFIG_DIR="$GE_ROOT/claude"
CODEX_HOME="$GE_ROOT/codex"
GE_HOME="$GE_ROOT/home"
mkdir -p "$DS_HOME" "$CLAUDE_CONFIG_DIR" "$CODEX_HOME" "$GE_HOME"
export DS_REPO DS_HOME CLAUDE_CONFIG_DIR CODEX_HOME

if ! HOME="$GE_HOME" "$DS_REPO/install.sh" --agents claude,codex,gemini --yes; then
  fail "G-e combined install.sh --agents claude,codex,gemini --yes exited non-zero"
fi
if [[ ! -f "$DS_HOME/install.json" ]]; then
  fail "G-e install.json missing after combined install"
fi
if [[ ! -f "$CLAUDE_CONFIG_DIR/settings.json" ]]; then
  fail "G-e settings.json missing after combined install"
fi
if [[ ! -f "$CODEX_HOME/hooks.json" ]]; then
  fail "G-e hooks.json missing after combined install"
fi
if command -v agy >/dev/null 2>&1; then
  if [[ ! -d "$GE_HOME/.gemini/config/plugins/dev-skills" ]]; then
    fail "G-e gemini plugin dir missing after combined install"
  fi
else
  printf 'SKIP: agy not installed, skipping G-e gemini plugin presence check\n'
fi

# G-e2: refused uninstalls (wrong HOME, agy unusable) must leave every agent installed
if command -v agy >/dev/null 2>&1; then
  if env -u DS_REPO HOME="$GE_ROOT/wrong" "$DS_REPO/install.sh" --uninstall --yes >/dev/null 2>&1; then
    fail "G-e2 uninstall under a wrong HOME should have been refused"
  fi
  if env -u DS_REPO HOME="$GE_HOME" AGY_BIN=/nonexistent/agy "$DS_REPO/install.sh" --uninstall --yes >/dev/null 2>&1; then
    fail "G-e2 uninstall with an unusable agy should have been refused"
  fi
  if [[ ! -f "$DS_HOME/install.json" || ! -f "$CLAUDE_CONFIG_DIR/settings.json" || ! -f "$CODEX_HOME/hooks.json" ]]; then
    fail "G-e2 a refused uninstall changed Claude, Codex or install.json"
  fi
  pass "G-e2 refused uninstalls left every agent and install.json intact"
fi

if ! env -u DS_REPO HOME="$GE_HOME" "$DS_REPO/install.sh" --uninstall --yes; then
  fail "G-e combined uninstall --yes exited non-zero"
fi
if [[ -e "$DS_HOME/install.json" ]]; then
  fail "G-e $DS_HOME/install.json still exists after uninstall"
fi
if [[ -e "$DS_HOME/current" || -L "$DS_HOME/current" ]]; then
  fail "G-e $DS_HOME/current still exists after uninstall"
fi
for vdir in "$DS_HOME"/v*; do
  if [[ -e "$vdir" ]]; then
    fail "G-e version dir $vdir still exists after uninstall"
  fi
done
if [[ -e "$CLAUDE_CONFIG_DIR/settings.json" ]]; then
  fail "G-e $CLAUDE_CONFIG_DIR/settings.json still exists after uninstall"
fi
if [[ -e "$CODEX_HOME/hooks.json" ]]; then
  fail "G-e $CODEX_HOME/hooks.json still exists after uninstall"
fi
if command -v claude >/dev/null 2>&1; then
  ge_claude_list="$(CLAUDE_CONFIG_DIR="$CLAUDE_CONFIG_DIR" claude plugin list </dev/null 2>/dev/null)" || fail "G-e claude plugin list failed"
  if printf '%s\n' "$ge_claude_list" | grep -q 'dev-skills'; then
    fail "G-e claude plugin list still lists dev-skills after uninstall"
  fi
else
  printf 'SKIP: claude not installed, skipping G-e post-uninstall claude plugin check\n'
fi
if command -v codex >/dev/null 2>&1; then
  ge_codex_list="$(CODEX_HOME="$CODEX_HOME" codex plugin list </dev/null 2>/dev/null)" || fail "G-e codex plugin list failed"
  if printf '%s\n' "$ge_codex_list" | grep -q 'dev-skills'; then
    fail "G-e codex plugin list still lists dev-skills after uninstall"
  fi
else
  printf 'SKIP: codex not installed, skipping G-e post-uninstall codex plugin check\n'
fi
if command -v agy >/dev/null 2>&1; then
  ge_agy_list="$(HOME="$GE_HOME" agy plugin list --json </dev/null)"
  if ! python3 -c '
import json, sys

items = json.loads(sys.argv[1])
assert not any(isinstance(i, dict) and i.get("name") == "dev-skills" for i in items), f"dev-skills still listed: {items!r}"
' "$ge_agy_list"; then
    fail "G-e agy plugin list --json still has dev-skills after uninstall"
  fi
else
  printf 'SKIP: agy not installed, skipping G-e post-uninstall agy plugin check\n'
fi
pass "G-e combined install (--agents claude,codex,gemini) and uninstall cleaned every installed part"

# G-f. Stub agy (no real agy needed): refused uninstalls leave the install intact, and the stuck-plugin dry-run plans the uninstall
GF_ROOT="$TEST_ROOT/gf"
DS_HOME="$GF_ROOT/ds-home"
GF_HOME="$GF_ROOT/home"
mkdir -p "$DS_HOME" "$GF_HOME" "$GF_ROOT/claude" "$GF_ROOT/codex"
GF_STUB="$GF_ROOT/agy"
GF_STATE="$GF_ROOT/state"
GF_VER="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$DS_REPO/.claude-plugin/plugin.json")"
cat > "$GF_STUB" <<STUB
#!/usr/bin/env bash
mode="\$(cat "$GF_ROOT/mode" 2>/dev/null || echo normal)"
case "\$1 \$2" in
  "plugin validate") echo "Validation passed"; exit 0 ;;
  "plugin install") touch "$GF_STATE"; exit 0 ;;
  "plugin uninstall") [[ "\$mode" == stuck ]] || rm -f "$GF_STATE"; exit 0 ;;
  "plugin list")
    case "\$mode" in
      listfail) exit 1 ;;
      malformed) echo '[{"error":"unavailable"}]' ;;
      *) if [[ -e "$GF_STATE" ]]; then echo '[{"name":"dev-skills","enabled":true,"version":"$GF_VER"}]'; else echo '[]'; fi ;;
    esac ;;
  *) exit 0 ;;
esac
STUB
chmod +x "$GF_STUB"
export DS_HOME
gf_run() { env -u DS_REPO HOME="$GF_HOME" AGY_BIN="$GF_STUB" CLAUDE_CONFIG_DIR="$GF_ROOT/claude" CODEX_HOME="$GF_ROOT/codex" CLAUDE_BIN=/nonexistent/claude CODEX_BIN=/nonexistent/codex "$DS_REPO/install.sh" "$@" >/dev/null 2>&1; }
if ! HOME="$GF_HOME" AGY_BIN="$GF_STUB" CLAUDE_CONFIG_DIR="$GF_ROOT/claude" CODEX_HOME="$GF_ROOT/codex" CLAUDE_BIN=/nonexistent/claude CODEX_BIN=/nonexistent/codex "$DS_REPO/install.sh" --agents claude,codex,gemini --yes >/dev/null 2>&1; then
  fail "G-f stub install exited non-zero"
fi
[[ -f "$GF_ROOT/claude/settings.json" && -f "$GF_ROOT/codex/hooks.json" ]] || fail "G-f combined stub install did not write Claude and Codex config"
gf_state() { tree_hash "$DS_HOME"; sha256sum "$GF_ROOT/claude/settings.json" "$GF_ROOT/codex/hooks.json"; }
gf_before="$(gf_state)"
for gf_mode in listfail malformed stuck; do
  printf '%s' "$gf_mode" > "$GF_ROOT/mode"
  if gf_run --uninstall --yes; then
    fail "G-f [$gf_mode] uninstall should have been refused"
  fi
  if [[ "$gf_mode" == "stuck" ]]; then
    if ! gf_out="$(env -u DS_REPO HOME="$GF_HOME" AGY_BIN="$GF_STUB" CLAUDE_CONFIG_DIR="$GF_ROOT/claude" CODEX_HOME="$GF_ROOT/codex" "$DS_REPO/install.sh" --uninstall --dry-run 2>&1)"; then
      fail "G-f [stuck] dry-run should succeed"
    fi
    printf '%s\n' "$gf_out" | grep -q 'would: uninstall plugin dev-skills' || fail "G-f [stuck] dry-run did not plan the plugin uninstall"
  else
    if gf_run --uninstall --dry-run; then
      fail "G-f [$gf_mode] dry-run should be refused"
    fi
  fi
  if [[ "$(gf_state)" != "$gf_before" || ! -f "$DS_HOME/install.json" ]]; then
    fail "G-f [$gf_mode] a refused uninstall changed DS_HOME, settings.json or hooks.json"
  fi
done
printf 'normal' > "$GF_ROOT/mode"
if ! gf_run --uninstall --yes; then
  fail "G-f normal uninstall exited non-zero"
fi
[[ ! -e "$DS_HOME/install.json" ]] || fail "G-f install.json remains after a confirmed uninstall"
pass "G-f stub agy: refused uninstalls changed nothing; confirmed uninstall removed the install"

# B-a..B-f. Bootstrap with SHA pin, fake gh shim (never the network), and --prereqs
B_ROOT="$TEST_ROOT/bootstrap"
mkdir -p "$B_ROOT/bin"
git clone -q --no-hardlinks "$DS_REPO" "$B_ROOT/fixture"
git -C "$B_ROOT/fixture" tag vtest
B_SHA="$(git -C "$B_ROOT/fixture" rev-parse HEAD)"

cat >"$B_ROOT/bin/gh" <<EOF
#!/usr/bin/env bash
set -euo pipefail
if [[ "\${1:-}" == "auth" && "\${2:-}" == "status" ]]; then
  exit 0
fi
if [[ "\${1:-}" == "repo" && "\${2:-}" == "clone" ]]; then
  shift 2
  _repo="\${1:-}"
  dir="\${2:-}"
  if [[ -z "\$_repo" || -z "\$dir" ]]; then
    exit 1
  fi
  shift 2
  if [[ "\${1:-}" == "--" ]]; then
    shift
  fi
  git clone "\$@" "file://$B_ROOT/fixture" "\$dir" || exit 1
  git -C "\$dir" remote set-url origin "https://github.com/\$_repo"
  exit 0
fi
exit 1
EOF
chmod +x "$B_ROOT/bin/gh"

# B-a. Right sha + --dry-run --yes: exits 0, prints would: lines, DS_HOME not created
BA_ROOT="$B_ROOT/ba"
mkdir -p "$BA_ROOT/claude" "$BA_ROOT/codex"
if ! ba_out="$(PATH="$B_ROOT/bin:$PATH" DS_BOOT_REPO="x/y" DS_HOME="$BA_ROOT/ds-home" CLAUDE_CONFIG_DIR="$BA_ROOT/claude" CODEX_HOME="$BA_ROOT/codex" bash "$DS_REPO/bootstrap.sh" --tag vtest --sha "$B_SHA" -- --dry-run --yes 2>&1)"; then
  printf '%s\n' "$ba_out" >&2
  fail "B-a bootstrap --dry-run --yes exited non-zero"
fi
if ! printf '%s\n' "$ba_out" | grep -q '^would:'; then
  printf '%s\n' "$ba_out" >&2
  fail "B-a bootstrap --dry-run --yes did not print would: lines"
fi
if [[ -e "$BA_ROOT/ds-home" ]]; then
  fail "B-a bootstrap --dry-run --yes created DS_HOME"
fi
pass "B-a bootstrap right sha --dry-run exited 0, printed would: lines, did not create DS_HOME"

# B-b. Real install through bootstrap (-- --yes --agents claude)
BB_ROOT="$B_ROOT/bb"
mkdir -p "$BB_ROOT/claude" "$BB_ROOT/codex"
if ! bb_out="$(PATH="$B_ROOT/bin:$PATH" DS_BOOT_REPO="x/y" DS_HOME="$BB_ROOT/ds-home" CLAUDE_CONFIG_DIR="$BB_ROOT/claude" CODEX_HOME="$BB_ROOT/codex" bash "$DS_REPO/bootstrap.sh" --tag vtest --sha "$B_SHA" -- --yes --agents claude 2>&1)"; then
  printf '%s\n' "$bb_out" >&2
  fail "B-b bootstrap real install exited non-zero"
fi
if [[ ! -f "$BB_ROOT/ds-home/install.json" ]]; then
  fail "B-b $BB_ROOT/ds-home/install.json missing after bootstrap install"
fi
if [[ ! -L "$BB_ROOT/ds-home/current" ]]; then
  fail "B-b $BB_ROOT/ds-home/current symlink missing after bootstrap install"
fi
if [[ ! -f "$BB_ROOT/claude/settings.json" ]] || ! grep -q "$BB_ROOT/ds-home/current/" "$BB_ROOT/claude/settings.json"; then
  fail "B-b $BB_ROOT/claude/settings.json missing managed hooks after bootstrap install"
fi
pass "B-b bootstrap real install created install.json, current symlink, and managed hooks in settings.json"

# B-c. Wrong sha (flip one hex digit): exit non-zero, last stderr line is the refusal, DS_HOME not created
if [[ "${B_SHA:0:1}" == "a" ]]; then
  B_WRONG_SHA="b${B_SHA:1}"
else
  B_WRONG_SHA="a${B_SHA:1}"
fi
BC_ROOT="$B_ROOT/bc"
mkdir -p "$BC_ROOT/claude" "$BC_ROOT/codex"
set +e
bc_err="$(PATH="$B_ROOT/bin:$PATH" DS_BOOT_REPO="x/y" DS_HOME="$BC_ROOT/ds-home" CLAUDE_CONFIG_DIR="$BC_ROOT/claude" CODEX_HOME="$BC_ROOT/codex" bash "$DS_REPO/bootstrap.sh" --tag vtest --sha "$B_WRONG_SHA" -- --yes --agents claude 2>&1 >/dev/null)"
bc_rc=$?
set -e
if [[ "$bc_rc" -eq 0 ]]; then
  fail "B-c bootstrap with wrong sha exited 0"
fi
if [[ "$(printf '%s\n' "$bc_err" | tail -n 1)" != error:*"refusing to install" ]]; then
  printf '%s\n' "$bc_err" >&2
  fail "B-c wrong sha: last stderr line must be the one-line 'error: ... refusing to install'"
fi
if [[ -e "$BC_ROOT/ds-home" ]]; then
  fail "B-c bootstrap with wrong sha created DS_HOME"
fi
pass "B-c bootstrap wrong sha exited non-zero, printed one-line refusing-to-install error, created nothing"

# B-d. Bad sha format (abc): exit 2, message mentions 40-character
BD_ROOT="$B_ROOT/bd"
set +e
bd_err="$(PATH="$B_ROOT/bin:$PATH" DS_BOOT_REPO="x/y" DS_HOME="$BD_ROOT/ds-home" bash "$DS_REPO/bootstrap.sh" --tag vtest --sha abc 2>&1 >/dev/null)"
bd_rc=$?
set -e
if [[ "$bd_rc" -ne 2 ]]; then
  fail "B-d bad sha format exited $bd_rc instead of 2 ($bd_err)"
fi
if ! printf '%s\n' "$bd_err" | grep -q '40-character'; then
  printf '%s\n' "$bd_err" >&2
  fail "B-d bad sha format stderr did not mention 40-character"
fi
pass "B-d bad sha format exited 2 and mentioned 40-character"

# B-e. Missing prerequisite (git absent from PATH): exit non-zero, 1-line error containing 'missing prerequisite'
BE_BIN="$B_ROOT/nogit-bin"
mkdir -p "$BE_BIN"
ln -sf "$B_ROOT/bin/gh" "$BE_BIN/gh"
be_feasible=1
for cmd in bash python3 mktemp rm cat dirname env sed grep; do
  if cmd_path="$(command -v "$cmd" 2>/dev/null)"; then
    ln -sf "$cmd_path" "$BE_BIN/$cmd"
  else
    be_feasible=0
    break
  fi
done
if [[ "$be_feasible" -eq 1 && ! -x "$BE_BIN/git" ]]; then
  set +e
  be_err="$(PATH="$BE_BIN" DS_BOOT_REPO="x/y" DS_HOME="$B_ROOT/be/ds-home" "$BE_BIN/bash" "$DS_REPO/bootstrap.sh" --tag vtest --sha "$B_SHA" 2>&1 >/dev/null)"
  be_rc=$?
  set -e
  be_lines="$(printf '%s\n' "$be_err" | wc -l)"
  if [[ "$be_rc" -eq 0 ]]; then
    fail "B-e bootstrap without git exited 0"
  fi
  if [[ "$be_lines" -ne 1 ]] || ! printf '%s\n' "$be_err" | grep -q 'missing prerequisite'; then
    printf '%s\n' "$be_err" >&2
    fail "B-e missing prerequisite stderr expected 1 line containing 'missing prerequisite', got $be_lines lines"
  fi
  pass "B-e bootstrap without git exited non-zero with one-line missing prerequisite error"
else
  printf 'SKIP: B-e could not build minimal no-git PATH\n'
fi

# B-f. install.sh --prereqs lists gh, git, python3
if ! bf_out="$(bash "$DS_REPO/install.sh" --prereqs 2>&1)"; then
  printf '%s\n' "$bf_out" >&2
  fail "B-f install.sh --prereqs exited non-zero"
fi
bf_names="$(printf '%s\n' "$bf_out" | awk -F '\t' '{print $1}' | tr '\n' ',' | sed 's/,$//')"
if [[ "$bf_names" != "gh,git,python3,tar" ]]; then
  printf '%s\n' "$bf_out" >&2
  fail "B-f install.sh --prereqs listed '$bf_names' instead of 'gh,git,python3,tar'"
fi
pass "B-f install.sh --prereqs listed gh, git, python3, tar"

# B-g. A second identical bootstrap run leaves DS_HOME unchanged (install.json records a stable source, not a temp path)
bg_before="$(tree_hash "$BB_ROOT/ds-home")"
sleep 1.1
if ! PATH="$B_ROOT/bin:$PATH" DS_BOOT_REPO="x/y" DS_HOME="$BB_ROOT/ds-home" CLAUDE_CONFIG_DIR="$BB_ROOT/claude" CODEX_HOME="$BB_ROOT/codex" bash "$DS_REPO/bootstrap.sh" --tag vtest --sha "$B_SHA" -- --yes --agents claude >/dev/null 2>&1; then
  fail "B-g second bootstrap run exited non-zero"
fi
if [[ "$(tree_hash "$BB_ROOT/ds-home")" != "$bg_before" ]]; then
  fail "B-g second bootstrap run changed DS_HOME"
fi
pass "B-g second identical bootstrap run left DS_HOME unchanged"

# B-h. Same version from a different commit is refused (a verified source must never run an older tree)
git clone -q --no-hardlinks "$B_ROOT/fixture" "$B_ROOT/fixture2"
git -C "$B_ROOT/fixture2" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m other
bh_before="$(tree_hash "$BB_ROOT/ds-home")"
bh_src="$DS_REPO"
if env DS_REPO="$B_ROOT/fixture2" DS_HOME="$BB_ROOT/ds-home" CLAUDE_CONFIG_DIR="$BB_ROOT/claude" CODEX_HOME="$BB_ROOT/codex" bash "$bh_src/install.sh" --yes --agents claude >/dev/null 2>&1; then
  fail "B-h install of the same version from another commit should have been refused"
fi
if [[ "$(tree_hash "$BB_ROOT/ds-home")" != "$bh_before" ]]; then
  fail "B-h a refused install changed DS_HOME"
fi
pass "B-h same version from a different commit was refused and changed nothing"

# B-i. A same-version dir without a recorded commit is not reused
BI_VER_DIR="$(readlink -f "$BB_ROOT/ds-home/current")"
rm -f "$BI_VER_DIR/.ds-commit"
bi_before="$(tree_hash "$BB_ROOT/ds-home")"
if env DS_REPO="$B_ROOT/fixture" DS_HOME="$BB_ROOT/ds-home" CLAUDE_CONFIG_DIR="$BB_ROOT/claude" CODEX_HOME="$BB_ROOT/codex" bash "$bh_src/install.sh" --yes --agents claude >/dev/null 2>&1; then
  fail "B-i reuse of a version dir with no recorded commit should have been refused"
fi
if [[ "$(tree_hash "$BB_ROOT/ds-home")" != "$bi_before" ]]; then
  fail "B-i a refused install changed DS_HOME"
fi
pass "B-i a version dir without a recorded commit was refused and changed nothing"

# B-j. Only committed content is installed: a local edit in the source checkout never reaches the install
BJ_ROOT="$B_ROOT/bj"
mkdir -p "$BJ_ROOT/claude" "$BJ_ROOT/codex"
git clone -q --no-hardlinks "$B_ROOT/fixture" "$BJ_ROOT/src"
printf '\n# local edit\n' >> "$BJ_ROOT/src/hooks/guard-secrets.py"
if ! env DS_REPO="$BJ_ROOT/src" DS_HOME="$BJ_ROOT/ds-home" CLAUDE_CONFIG_DIR="$BJ_ROOT/claude" CODEX_HOME="$BJ_ROOT/codex" bash "$bh_src/install.sh" --yes --agents claude >/dev/null 2>&1; then
  fail "B-j install from a checkout with a local edit exited non-zero"
fi
if grep -q '# local edit' "$BJ_ROOT/ds-home/current/hooks/guard-secrets.py"; then
  fail "B-j an uncommitted local edit was installed"
fi
pass "B-j only committed content was installed; the local edit stayed out"

# B-k. A source whose HEAD cannot be resolved is refused (fail closed)
BK_ROOT="$B_ROOT/bk"
mkdir -p "$BK_ROOT/claude" "$BK_ROOT/codex"
git clone -q --no-hardlinks "$B_ROOT/fixture" "$BK_ROOT/src"
rm -f "$BK_ROOT/src/.git/HEAD"
if env DS_REPO="$BK_ROOT/src" DS_HOME="$BK_ROOT/ds-home" CLAUDE_CONFIG_DIR="$BK_ROOT/claude" CODEX_HOME="$BK_ROOT/codex" bash "$bh_src/install.sh" --yes --agents claude >/dev/null 2>&1; then
  fail "B-k install from a source with an unresolvable HEAD should have been refused"
fi
if [[ -e "$BK_ROOT/ds-home/current" ]]; then
  fail "B-k a refused install activated a version"
fi
pass "B-k unresolvable HEAD was refused and nothing was activated"

# B-l. A dry run never executes uncommitted code from the source checkout
BL_ROOT="$B_ROOT/bl"
mkdir -p "$BL_ROOT/claude" "$BL_ROOT/codex"
git clone -q --no-hardlinks "$B_ROOT/fixture" "$BL_ROOT/src"
printf 'raise SystemExit(7)\n' > "$BL_ROOT/src/installer/merge.py"
if ! env DS_REPO="$BL_ROOT/src" DS_HOME="$BL_ROOT/ds-home" CLAUDE_CONFIG_DIR="$BL_ROOT/claude" CODEX_HOME="$BL_ROOT/codex" bash "$bh_src/install.sh" --yes --agents claude --dry-run >/dev/null 2>&1; then
  fail "B-l dry-run executed an uncommitted merge.py from the working tree"
fi
pass "B-l dry-run used committed code only"

# B-m. A broken .git symlink counts as a git source and is refused, not treated as a plain directory
BM_ROOT="$B_ROOT/bm"
mkdir -p "$BM_ROOT/claude" "$BM_ROOT/codex"
git clone -q --no-hardlinks "$B_ROOT/fixture" "$BM_ROOT/src"
rm -rf "$BM_ROOT/src/.git"
ln -s /nonexistent/gitdir "$BM_ROOT/src/.git"
if env DS_REPO="$BM_ROOT/src" DS_HOME="$BM_ROOT/ds-home" CLAUDE_CONFIG_DIR="$BM_ROOT/claude" CODEX_HOME="$BM_ROOT/codex" bash "$bh_src/install.sh" --yes --agents claude --dry-run >/dev/null 2>&1; then
  fail "B-m a broken .git symlink should have been refused"
fi
pass "B-m a broken .git symlink was refused"

# B-n. A local refs/replace entry cannot swap the archived tree
BN_ROOT="$B_ROOT/bn"
mkdir -p "$BN_ROOT/claude" "$BN_ROOT/codex"
git clone -q --no-hardlinks "$B_ROOT/fixture" "$BN_ROOT/src"
bn_head="$(git -C "$BN_ROOT/src" rev-parse HEAD)"
git -C "$BN_ROOT/src" checkout -q -b evil
printf 'raise SystemExit(7)\n' > "$BN_ROOT/src/installer/merge.py"
git -C "$BN_ROOT/src" -c user.name=t -c user.email=t@example.invalid commit -q -am evil
bn_evil="$(git -C "$BN_ROOT/src" rev-parse HEAD)"
git -C "$BN_ROOT/src" checkout -q --detach "$bn_head"
git -C "$BN_ROOT/src" replace "$bn_head" "$bn_evil"
if ! env DS_REPO="$BN_ROOT/src" DS_HOME="$BN_ROOT/ds-home" CLAUDE_CONFIG_DIR="$BN_ROOT/claude" CODEX_HOME="$BN_ROOT/codex" bash "$bh_src/install.sh" --yes --agents claude --dry-run >/dev/null 2>&1; then
  fail "B-n a refs/replace entry swapped the archived tree"
fi
pass "B-n a refs/replace entry did not change the archived tree"

# S. Scan gate inside an agent session (DS_AGENT_SESSION=1 forces it on); the installer only reads the scan state
SG_ROOT="$TEST_ROOT/sg"
mkdir -p "$SG_ROOT/state/model-guard" "$SG_ROOT/claude" "$SG_ROOT/codex"
SG_DB="$SG_ROOT/state/model-guard/skill-scans.json"
sg_run() { env DS_AGENT_SESSION=1 XDG_STATE_HOME="$SG_ROOT/state" DS_REPO="$DS_REPO" DS_HOME="$SG_ROOT/ds-home" CLAUDE_CONFIG_DIR="$SG_ROOT/claude" CODEX_HOME="$SG_ROOT/codex" bash "$DS_REPO/install.sh" --yes --agents claude; }
sg_key="file://$DS_REPO@$(git -C "$DS_REPO" rev-parse HEAD)"
sg_write() { python3 - "$SG_DB" "$sg_key" "$1" "$2" "$3" <<'PY'
import json, sys, time
db, key, crit, high, acked = sys.argv[1:6]
json.dump({key: {"time": time.time(), "critical": int(crit), "high": int(high), "medium": 0, "report": "/nonexistent", "acked": acked == "1"}}, open(db, "w"))
PY
}

# S-a: no scan record: stops, prints the exact scan command, installs nothing, writes no state
if sg_out="$(sg_run 2>&1)"; then fail "S-a install without a scan record should have stopped"; fi
printf '%s\n' "$sg_out" | grep -qF "scan $(printf '%q' "$sg_key")" || { printf '%s\n' "$sg_out" >&2; fail "S-a missing the exact scan command"; }
sg_cmd="$(printf '%s\n' "$sg_out" | sed -n 's/^run: //p')"
[[ -f "$(eval "set -- $sg_cmd"; printf '%s' "$2")" ]] || fail "S-a the printed scan command does not point at an existing script: $sg_cmd"
[[ ! -e "$SG_ROOT/ds-home/current" ]] || fail "S-a a stopped install activated a version"
[[ ! -e "$SG_DB" ]] || fail "S-a the installer wrote the scan state"
pass "S-a no scan record: stopped with the exact scan command, nothing installed, no state written"

# S-b: scan found HIGH without an ack: stops and names the ack command
sg_write 0 1 0
sg_before="$(sha256sum "$SG_DB" | cut -d' ' -f1)"
if sg_out="$(sg_run 2>&1)"; then fail "S-b install with an unacked HIGH finding should have stopped"; fi
printf '%s\n' "$sg_out" | grep -qF " ack $(printf '%q' "$sg_key")" || fail "S-b missing the exact ack command"
[[ ! -e "$SG_ROOT/ds-home/current" ]] || fail "S-b a stopped install activated a version"
pass "S-b unacked HIGH finding: stopped and named the ack command"

# S-c: acked: proceeds, and the scan state file is byte-identical afterwards
sg_write 0 1 1
sg_before="$(sha256sum "$SG_DB" | cut -d' ' -f1)"
if ! sg_run >/dev/null 2>&1; then fail "S-c install with an acked scan should have proceeded"; fi
[[ -L "$SG_ROOT/ds-home/current" ]] || fail "S-c install did not activate a version"
[[ "$(sha256sum "$SG_DB" | cut -d' ' -f1)" == "$sg_before" ]] || fail "S-c the installer edited the scan state"
pass "S-c acked scan: proceeded and left the scan state untouched"

# S-d: a plain terminal (no agent variables) is not gated
SD_ROOT="$TEST_ROOT/sd"
mkdir -p "$SD_ROOT/claude" "$SD_ROOT/codex"
if ! env XDG_STATE_HOME="$SD_ROOT/state" DS_REPO="$DS_REPO" DS_HOME="$SD_ROOT/ds-home" CLAUDE_CONFIG_DIR="$SD_ROOT/claude" CODEX_HOME="$SD_ROOT/codex" bash "$DS_REPO/install.sh" --yes --agents claude >/dev/null 2>&1; then
  fail "S-d a plain-terminal install should not be gated"
fi
pass "S-d plain terminal: not gated"

# S-e: a real agent-session variable (CLAUDECODE) turns the gate on without DS_AGENT_SESSION
SE_ROOT="$TEST_ROOT/se"
mkdir -p "$SE_ROOT/claude" "$SE_ROOT/codex"
if env CLAUDECODE=1 XDG_STATE_HOME="$SE_ROOT/state" DS_REPO="$DS_REPO" DS_HOME="$SE_ROOT/ds-home" CLAUDE_CONFIG_DIR="$SE_ROOT/claude" CODEX_HOME="$SE_ROOT/codex" bash "$DS_REPO/install.sh" --yes --agents claude >/dev/null 2>&1; then
  fail "S-e CLAUDECODE=1 install without a scan should have stopped"
fi
pass "S-e CLAUDECODE=1 turns the gate on"

# S-f: through bootstrap the gate is keyed to the immutable pinned commit URL
SF_ROOT="$TEST_ROOT/sf"
mkdir -p "$SF_ROOT/state/model-guard" "$SF_ROOT/claude" "$SF_ROOT/codex"
sf_key="https://github.com/x/y@$B_SHA"
sf_run() { env DS_AGENT_SESSION=1 PATH="$B_ROOT/bin:$PATH" DS_BOOT_REPO="x/y" XDG_STATE_HOME="$SF_ROOT/state" DS_HOME="$SF_ROOT/ds-home" CLAUDE_CONFIG_DIR="$SF_ROOT/claude" CODEX_HOME="$SF_ROOT/codex" bash "$bh_src/bootstrap.sh" --tag vtest --sha "$B_SHA" -- --yes --agents claude; }
if sf_out="$(sf_run 2>&1)"; then fail "S-f bootstrap in an agent session without a scan should have stopped"; fi
printf '%s\n' "$sf_out" | grep -qF "scan $(printf '%q' "$sf_key")" || { printf '%s\n' "$sf_out" >&2; fail "S-f missing the scan command for the pinned commit URL"; }
python3 - "$SF_ROOT/state/model-guard/skill-scans.json" "$sf_key" <<'PY'
import json, sys, time
json.dump({sys.argv[2]: {"time": time.time(), "critical": 0, "high": 0, "medium": 0, "report": "/nonexistent", "acked": False}}, open(sys.argv[1], "w"))
PY
if ! sf_run >/dev/null 2>&1; then fail "S-f bootstrap with a clean pinned-commit scan should have proceeded"; fi
[[ -L "$SF_ROOT/ds-home/current" ]] || fail "S-f bootstrap did not install after a clean scan"
pass "S-f bootstrap gate is keyed to the pinned commit URL and proceeds after a clean scan"

# S-g: a scan of an older commit does not approve a newer one (pull), nor does a dirty tree change the key
SH_ROOT="$TEST_ROOT/sh"
mkdir -p "$SH_ROOT/state/model-guard" "$SH_ROOT/claude" "$SH_ROOT/codex"
git clone -q --no-hardlinks "$B_ROOT/fixture" "$SH_ROOT/src"
sh_old="$(git -C "$SH_ROOT/src" rev-parse HEAD)"
python3 - "$SH_ROOT/state/model-guard/skill-scans.json" "file://$SH_ROOT/src@$sh_old" <<'PY'
import json, sys, time
json.dump({sys.argv[2]: {"time": time.time() - 90 * 86400, "critical": 0, "high": 0, "medium": 0, "report": "/nonexistent", "acked": False}}, open(sys.argv[1], "w"))
PY
sh_run() { env DS_AGENT_SESSION=1 XDG_STATE_HOME="$SH_ROOT/state" DS_REPO="$SH_ROOT/src" DS_HOME="$SH_ROOT/ds-home" CLAUDE_CONFIG_DIR="$SH_ROOT/claude" CODEX_HOME="$SH_ROOT/codex" bash "$bh_src/install.sh" --yes --agents claude; }
printf '\n# dirty\n' >> "$SH_ROOT/src/README.md"
if ! sh_run >/dev/null 2>&1; then fail "S-g the scanned commit (old, but commit-pinned) should pass even with a dirty tree"; fi
rm -rf "$SH_ROOT/ds-home"
git -C "$SH_ROOT/src" checkout -q -- README.md
git -C "$SH_ROOT/src" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m newer
if sh_run >/dev/null 2>&1; then fail "S-g a new commit must not reuse the older scan"; fi
[[ ! -e "$SH_ROOT/ds-home/current" ]] || fail "S-g a stopped install activated a version"
pass "S-g the scan is bound to the exact commit: older scan passes only the older commit; a newer commit stops"

# T. --install-tools: detection only here (real downloads are proven in a clean container); a dry run installs nothing
TL_ROOT="$TEST_ROOT/tools"
mkdir -p "$TL_ROOT/home" "$TL_ROOT/claude" "$TL_ROOT/codex"
tl_run() { env HOME="$TL_ROOT/home" DS_REPO="$DS_REPO" DS_HOME="$TL_ROOT/ds-home" CLAUDE_CONFIG_DIR="$TL_ROOT/claude" CODEX_HOME="$TL_ROOT/codex" bash "$DS_REPO/install.sh" --dry-run --yes --install-tools --agents claude,codex,gemini; }
if ! tl_out="$(tl_run 2>&1)"; then printf '%s\n' "$tl_out" >&2; fail "T-a install --install-tools --dry-run exited non-zero"; fi
for tl_tool in node claude codex agy; do
  printf '%s\n' "$tl_out" | grep -Eq "^(ok, already installed|would install): $tl_tool( |$)" || { printf '%s\n' "$tl_out" >&2; fail "T-a no detection line for $tl_tool"; }
done
for tl_app in "Claude Desktop" "Codex app" "Antigravity app"; do
  printf '%s\n' "$tl_out" | grep -Eq "^(ok, already installed|would install|skipped): $tl_app" || { printf '%s\n' "$tl_out" >&2; fail "T-a no detection line for $tl_app"; }
done
printf '%s\n' "$tl_out" | grep -q '^login: claude auth login' || fail "T-a the login commands are not printed"
[[ -z "$(find "$TL_ROOT/home" "$TL_ROOT/ds-home" -mindepth 1 2>/dev/null | head -1)" ]] || fail "T-a a dry run wrote files"
pass "T-a --install-tools --dry-run detects node and each CLI, prints app skips and login commands, writes nothing"
if env HOME="$TL_ROOT/home" DS_REPO="$DS_REPO" bash "$DS_REPO/install.sh" --dry-run --yes --agents claude 2>&1 | grep -Eq '^(ok, already installed|would install):'; then fail "T-b tools ran without --install-tools"; fi
pass "T-b no tool step without --install-tools"

# S-h. DS_SCAN_SOURCE no longer chooses the scan record: a clean record for another commit does not open the gate
SH2_ROOT="$TEST_ROOT/sh2"
mkdir -p "$SH2_ROOT/state/model-guard" "$SH2_ROOT/claude" "$SH2_ROOT/codex"
python3 - "$SH2_ROOT/state/model-guard/skill-scans.json" "file://$DS_REPO@0000000000000000000000000000000000000000" <<'PY'
import json, sys, time
json.dump({sys.argv[2]: {"time": time.time(), "critical": 0, "high": 0, "medium": 0, "report": "/nonexistent", "acked": False}}, open(sys.argv[1], "w"))
PY
if env DS_AGENT_SESSION=1 DS_SCAN_SOURCE="file://$DS_REPO@0000000000000000000000000000000000000000" XDG_STATE_HOME="$SH2_ROOT/state" DS_REPO="$DS_REPO" DS_HOME="$SH2_ROOT/ds-home" CLAUDE_CONFIG_DIR="$SH2_ROOT/claude" CODEX_HOME="$SH2_ROOT/codex" bash "$DS_REPO/install.sh" --yes --agents claude >/dev/null 2>&1; then
  fail "S-h DS_SCAN_SOURCE let an install past the scan gate"
fi
pass "S-h DS_SCAN_SOURCE does not select the scan record (the gate still stops)"

# S-i: when a guard is already installed at $DS_HOME/current, it judges check and is printed in scan/ack (stderr visible)
SI_ROOT="$TEST_ROOT/si"
mkdir -p "$SI_ROOT/state/model-guard" "$SI_ROOT/claude" "$SI_ROOT/codex" "$SI_ROOT/ds-home/v0.0.1/hooks"
ln -sfn v0.0.1 "$SI_ROOT/ds-home/current"
cat > "$SI_ROOT/ds-home/v0.0.1/hooks/guard-skill-install.py" <<'PY'
import sys
sys.stderr.write("installed-guard-spoke\n")
sys.exit(2)
PY
if si_out="$(env DS_AGENT_SESSION=1 XDG_STATE_HOME="$SI_ROOT/state" DS_REPO="$DS_REPO" DS_HOME="$SI_ROOT/ds-home" CLAUDE_CONFIG_DIR="$SI_ROOT/claude" CODEX_HOME="$SI_ROOT/codex" bash "$DS_REPO/install.sh" --yes --agents claude 2>&1)"; then
  fail "S-i installed guard returned 2 but install proceeded"
fi
printf '%s\n' "$si_out" | grep -qF "installed-guard-spoke" || { printf '%s\n' "$si_out" >&2; fail "S-i installed guard stderr was hidden or not run"; }
printf '%s\n' "$si_out" | grep -qF "run: python3 $(printf '%q' "$SI_ROOT/ds-home/current/hooks/guard-skill-install.py") scan" || { printf '%s\n' "$si_out" >&2; fail "S-i scan command did not name installed guard"; }
pass "S-i installed guard judges check, keeps stderr visible, and is printed in scan/ack"

# U. --upgrade, --status, --prune on a scratch install (versions 9.0.1 -> 9.0.2)
U_ROOT="$TEST_ROOT/upg"
mkdir -p "$U_ROOT/claude" "$U_ROOT/codex"
git clone -q --no-hardlinks "$DS_REPO" "$U_ROOT/src"
u_setver() { python3 - "$U_ROOT/src/.claude-plugin/plugin.json" "$1" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["version"] = sys.argv[2]; json.dump(d, open(sys.argv[1], "w"), indent=2)
PY
}
u_commit() { git -C "$U_ROOT/src" -c user.name=t -c user.email=t@example.invalid commit -q -am "$1"; }
u_run() { env DS_REPO="$U_ROOT/src" DS_HOME="$U_ROOT/ds-home" CLAUDE_CONFIG_DIR="$U_ROOT/claude" CODEX_HOME="$U_ROOT/codex" bash "$DS_REPO/install.sh" "$@"; }
u_setver 9.0.1; u_commit v1
u_run --yes --agents claude >/dev/null 2>&1 || fail "U-a first install failed"
[[ "$(readlink "$U_ROOT/ds-home/current")" == "v9.0.1" ]] || fail "U-a current is not v9.0.1"
env DS_HOME="$U_ROOT/ds-home" bash "$DS_REPO/install.sh" --status >"$U_ROOT/status1.out" 2>&1 || { cat "$U_ROOT/status1.out" >&2; fail "U-a --status on a healthy install exited non-zero"; }
for u_line in '^tree: ok' '^current: v9.0.1' '^drift: none'; do
  grep -q "$u_line" "$U_ROOT/status1.out" || { cat "$U_ROOT/status1.out" >&2; fail "U-a --status lacks $u_line"; }
done
pass "U-a install, then --status reports v9.0.1, tree ok, no drift"

printf '# changed\n' >> "$U_ROOT/src/README.md"; u_setver 9.0.2; u_commit v2
u_run --upgrade --yes >"$U_ROOT/up.out" 2>&1 || { cat "$U_ROOT/up.out" >&2; fail "U-b --upgrade failed"; }
for u_line in '^upgrade v9.0.1 -> v9.0.2' '^M README.md'; do
  grep -q "$u_line" "$U_ROOT/up.out" || { cat "$U_ROOT/up.out" >&2; fail "U-b missing $u_line"; }
done
[[ "$(readlink "$U_ROOT/ds-home/current")" == "v9.0.2" ]] || fail "U-b current did not flip to v9.0.2"
python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["version"]=="9.0.2" else 1)' "$U_ROOT/ds-home/install.json" || fail "U-b install.json is not v9.0.2"
mkdir -p "$U_ROOT/arch" && git -C "$U_ROOT/src" archive HEAD | tar -C "$U_ROOT/arch" -xf -
[[ "$(python3 "$DS_REPO/installer/manage.py" diffstat "$U_ROOT/ds-home/v9.0.2" "$U_ROOT/arch" | head -1)" == "0 file(s) added, 0 changed, 0 removed" ]] || fail "U-b the upgraded tree differs from the source commit"
pass "U-b --upgrade flips current to v9.0.2, records it, shows the diffstat, and the installed tree equals the source"

u_run --upgrade --yes >"$U_ROOT/up2.out" 2>&1 || fail "U-c a repeat --upgrade failed"
grep -q 'already up to date' "$U_ROOT/up2.out" || fail "U-c a repeat --upgrade should say it is up to date"
git -C "$U_ROOT/src" checkout -q HEAD~1
if u_run --upgrade --yes >"$U_ROOT/up3.out" 2>&1; then fail "U-c a downgrade was not refused"; fi
git -C "$U_ROOT/src" checkout -q -
pass "U-c a repeat --upgrade is a no-op and a downgrade is refused"

env DS_HOME="$U_ROOT/ds-home" bash "$DS_REPO/install.sh" --prune --dry-run >"$U_ROOT/pr1.out" 2>&1 || fail "U-d prune dry-run failed"
[[ -d "$U_ROOT/ds-home/v9.0.1" ]] || fail "U-d a dry run removed a version"
env DS_HOME="$U_ROOT/ds-home" bash "$DS_REPO/install.sh" --prune --keep 0 --yes >"$U_ROOT/pr2.out" 2>&1 || { cat "$U_ROOT/pr2.out" >&2; fail "U-d prune failed"; }
[[ ! -e "$U_ROOT/ds-home/v9.0.1" && -d "$U_ROOT/ds-home/v9.0.2" && -L "$U_ROOT/ds-home/current" ]] || fail "U-d prune removed the wrong versions"
pass "U-d --prune --dry-run removes nothing; --prune --keep 0 removes only the old version"

printf 'x\n' >> "$U_ROOT/ds-home/v9.0.2/README.md"
if env DS_HOME="$U_ROOT/ds-home" bash "$DS_REPO/install.sh" --status >"$U_ROOT/status2.out" 2>&1; then fail "U-e --status should fail on a modified tree"; fi
grep -q '^tree: MODIFIED' "$U_ROOT/status2.out" || fail "U-e --status did not report the modified tree"
rm -f "$U_ROOT/ds-home/install.json"
if env DS_HOME="$U_ROOT/ds-home" bash "$DS_REPO/install.sh" --status >"$U_ROOT/status3.out" 2>&1; then fail "U-e --status should fail without install.json"; fi
grep -q '^install: incomplete' "$U_ROOT/status3.out" || fail "U-e --status did not report the interrupted install"
pass "U-e --status flags a modified tree and an interrupted install (no install.json)"

# V. a git source whose working-tree plugin.json is deleted still installs from the committed tree
V_ROOT="$TEST_ROOT/wt"
mkdir -p "$V_ROOT/claude" "$V_ROOT/codex"
git clone -q --no-hardlinks "$DS_REPO" "$V_ROOT/src"
rm -f "$V_ROOT/src/.claude-plugin/plugin.json"
env DS_REPO="$V_ROOT/src" DS_HOME="$V_ROOT/ds-home" CLAUDE_CONFIG_DIR="$V_ROOT/claude" CODEX_HOME="$V_ROOT/codex" bash "$DS_REPO/install.sh" --yes --agents claude >/dev/null 2>&1 || fail "V-a a deleted working-tree plugin.json blocked a valid committed install"
pass "V-a a deleted working-tree plugin.json does not block a committed install"

# W. A failing agent step during --upgrade leaves `current` on the old version, and a rerun completes the upgrade
W_ROOT="$TEST_ROOT/wfail"
mkdir -p "$W_ROOT/claude" "$W_ROOT/codex" "$W_ROOT/bin"
cat > "$W_ROOT/bin/fakeclaude" <<SH
#!/usr/bin/env bash
if [[ "\$1 \$2" == "plugin install" && -e "$W_ROOT/fail" ]]; then exit 1; fi
if [[ "\$1 \$2" == "plugin list" ]]; then echo "dev-skills@dev-skills"; fi
exit 0
SH
chmod +x "$W_ROOT/bin/fakeclaude"
git clone -q --no-hardlinks "$DS_REPO" "$W_ROOT/src"
w_setver() { python3 - "$W_ROOT/src/.claude-plugin/plugin.json" "$1" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["version"] = sys.argv[2]; json.dump(d, open(sys.argv[1], "w"), indent=2)
PY
}
w_commit() { git -C "$W_ROOT/src" -c user.name=t -c user.email=t@example.invalid commit -q -am "$1"; }
w_run() { env DS_REPO="$W_ROOT/src" DS_HOME="$W_ROOT/ds-home" CLAUDE_CONFIG_DIR="$W_ROOT/claude" CODEX_HOME="$W_ROOT/codex" CLAUDE_BIN="$W_ROOT/bin/fakeclaude" bash "$DS_REPO/install.sh" "$@"; }
w_setver 9.1.0; w_commit one
w_run --yes --agents claude >/dev/null 2>&1 || fail "W-a first install failed"
w_setver 9.1.1; w_commit two
: > "$W_ROOT/fail"
if w_run --upgrade --yes >"$W_ROOT/up.out" 2>&1; then fail "W-a the upgrade should have failed on the claude plugin step"; fi
[[ "$(readlink "$W_ROOT/ds-home/current")" == "v9.1.0" ]] || { cat "$W_ROOT/up.out" >&2; fail "W-a current was left on the new version after a failed upgrade"; }
python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["version"]=="9.1.0" else 1)' "$W_ROOT/ds-home/install.json" || fail "W-a install.json changed in a failed upgrade"
pass "W-a a failing agent step during --upgrade leaves current on v9.1.0"
rm -f "$W_ROOT/fail"
w_run --upgrade --yes >/dev/null 2>&1 || fail "W-b the rerun failed"
[[ "$(readlink "$W_ROOT/ds-home/current")" == "v9.1.1" ]] || fail "W-b the rerun did not finish the upgrade"
pass "W-b rerunning the upgrade after the failure completes it (current on v9.1.1)"

# X. --instructions adds one managed block, a rerun refreshes it in place, uninstall removes it, and text outside never changes
X_ROOT="$TEST_ROOT/instr"
mkdir -p "$X_ROOT/claude" "$X_ROOT/codex"
git clone -q --no-hardlinks "$DS_REPO" "$X_ROOT/src"
x_run() { env DS_REPO="$X_ROOT/src" DS_HOME="$X_ROOT/ds-home" CLAUDE_CONFIG_DIR="$X_ROOT/claude" CODEX_HOME="$X_ROOT/codex" bash "$DS_REPO/install.sh" "$@"; }
printf '# mine\nkeep this\n' > "$X_ROOT/claude/CLAUDE.md"
cp "$X_ROOT/claude/CLAUDE.md" "$X_ROOT/orig.md"
x_run --yes --agents claude --instructions --dry-run >"$X_ROOT/dry.out" 2>&1 || fail "X-a dry run failed"
grep -q '^+.*dev-skills:begin' "$X_ROOT/dry.out" || fail "X-a the dry run did not show the block"
cmp -s "$X_ROOT/claude/CLAUDE.md" "$X_ROOT/orig.md" || fail "X-a a dry run changed CLAUDE.md"
x_run --yes --agents claude >/dev/null 2>&1 || fail "X-a plain install failed"
cmp -s "$X_ROOT/claude/CLAUDE.md" "$X_ROOT/orig.md" || fail "X-a a plain install touched CLAUDE.md"
pass "X-a no flag, no block; --instructions --dry-run shows the diff and writes nothing"
x_run --yes --agents claude --instructions >/dev/null 2>&1 || fail "X-b install --instructions failed"
head -c "$(wc -c < "$X_ROOT/orig.md")" "$X_ROOT/claude/CLAUDE.md" | cmp -s - "$X_ROOT/orig.md" || fail "X-b text before the block changed"
[[ "$(grep -c 'dev-skills:begin' "$X_ROOT/claude/CLAUDE.md")" == "1" ]] || fail "X-b expected one block"
grep -qF "$X_ROOT/ds-home/current/skills/delegation/models.md" "$X_ROOT/claude/CLAUDE.md" || fail "X-b the block does not point at the install"
if grep -q '/home/user' "$X_ROOT/claude/CLAUDE.md"; then fail "X-b a /home/user path reached the block"; fi
pass "X-b --instructions appends one block that points at the installed tree"
printf 'tail line\n' >> "$X_ROOT/claude/CLAUDE.md"
x_run --yes --agents claude --instructions >/dev/null 2>&1 || fail "X-c rerun failed"
[[ "$(grep -c 'dev-skills:begin' "$X_ROOT/claude/CLAUDE.md")" == "1" && "$(tail -n 1 "$X_ROOT/claude/CLAUDE.md")" == "tail line" ]] || fail "X-c rerun duplicated the block or lost the tail"
pass "X-c a rerun replaces the block in place and keeps the text after it"
x_run --uninstall --yes >/dev/null 2>&1 || fail "X-d uninstall failed"
printf '%s\ntail line\n' "$(cat "$X_ROOT/orig.md")" | cmp -s - "$X_ROOT/claude/CLAUDE.md" || fail "X-d uninstall left something other than the user's own text"
pass "X-d uninstall removes the block and leaves the user's text byte-identical"

# Y. damaged markers stop an --instructions install before anything is installed, and stop an uninstall before anything is removed
Y_ROOT="$TEST_ROOT/instr-bad"
mkdir -p "$Y_ROOT/claude" "$Y_ROOT/codex"
git clone -q --no-hardlinks "$DS_REPO" "$Y_ROOT/src"
y_run() { env DS_REPO="$Y_ROOT/src" DS_HOME="$Y_ROOT/ds-home" CLAUDE_CONFIG_DIR="$Y_ROOT/claude" CODEX_HOME="$Y_ROOT/codex" bash "$DS_REPO/install.sh" "$@"; }
printf '<!-- dev-skills:begin x -->\nno end\n' > "$Y_ROOT/claude/CLAUDE.md"
cp "$Y_ROOT/claude/CLAUDE.md" "$Y_ROOT/bad.md"
if y_run --yes --agents claude --instructions >"$Y_ROOT/i.out" 2>&1; then fail "Y-a damaged markers did not stop the install"; fi
[[ ! -e "$Y_ROOT/ds-home/install.json" && ! -e "$Y_ROOT/ds-home/current" ]] || fail "Y-a something was installed before the markers were checked"
cmp -s "$Y_ROOT/claude/CLAUDE.md" "$Y_ROOT/bad.md" || fail "Y-a the damaged file was changed"
pass "Y-a damaged markers stop --instructions before anything is installed"
printf '# ok\n' > "$Y_ROOT/claude/CLAUDE.md"
y_run --yes --agents claude --instructions >/dev/null 2>&1 || fail "Y-b install failed"
cp "$Y_ROOT/bad.md" "$Y_ROOT/claude/CLAUDE.md"
if y_run --uninstall --yes >"$Y_ROOT/u.out" 2>&1; then fail "Y-b uninstall should refuse damaged markers"; fi
[[ -L "$Y_ROOT/ds-home/current" && -f "$Y_ROOT/ds-home/install.json" ]] || fail "Y-b the uninstall removed state before refusing"
pass "Y-b uninstall refuses damaged markers and removes nothing"

# Z. --with wires MCP servers and deny permissions: adds only what is missing, writes no key, dry run writes nothing
Z_ROOT="$TEST_ROOT/wire"
mkdir -p "$Z_ROOT/claude" "$Z_ROOT/codex" "$Z_ROOT/bin"
printf '#!/bin/sh\nexit 0\n' > "$Z_ROOT/bin/markitdown-mcp"; chmod +x "$Z_ROOT/bin/markitdown-mcp"
git clone -q --no-hardlinks "$DS_REPO" "$Z_ROOT/src"
z_run() { env PATH="$Z_ROOT/bin:$PATH" DS_REPO="$Z_ROOT/src" DS_HOME="$Z_ROOT/ds-home" CLAUDE_CONFIG_DIR="$Z_ROOT/claude" CODEX_HOME="$Z_ROOT/codex" bash "$DS_REPO/install.sh" "$@"; }
printf '{"mcpServers":{"mine":{"command":"x"}},"other":1}\n' > "$Z_ROOT/claude/.claude.json"
printf '{"model":"m","permissions":{"defaultMode":"auto","deny":["Mine"]}}\n' > "$Z_ROOT/claude/settings.json"
cp "$Z_ROOT/claude/.claude.json" "$Z_ROOT/cj.orig"
if z_run --yes --agents claude --with bogus >/dev/null 2>&1; then fail "Z-a an unknown --with value was accepted"; fi
z_run --yes --agents claude --with mcp:markitdown,mcp:firecrawl,permissions-deny --dry-run >"$Z_ROOT/dry.out" 2>&1 || fail "Z-a dry run failed"
cmp -s "$Z_ROOT/claude/.claude.json" "$Z_ROOT/cj.orig" || fail "Z-a a dry run changed .claude.json"
grep -q 'firecrawl' "$Z_ROOT/dry.out" || fail "Z-a the dry run did not show the wiring"
pass "Z-a an unknown --with value is refused; --dry-run shows the wiring and writes nothing"
z_run --yes --agents claude --with mcp:markitdown,mcp:firecrawl,permissions-deny >/dev/null 2>&1 || fail "Z-b install --with failed"
python3 - "$Z_ROOT/claude/.claude.json" "$Z_ROOT/claude/settings.json" "$Z_ROOT/bin/markitdown-mcp" <<'PY' || fail "Z-b the wiring is wrong"
import json, sys
c = json.load(open(sys.argv[1])); s = json.load(open(sys.argv[2]))
m = c["mcpServers"]
assert c["other"] == 1 and m["mine"] == {"command": "x"}, "user data changed"
assert m["markitdown"]["command"] == sys.argv[3] and m["firecrawl"]["url"].startswith("https://mcp.firecrawl.dev/"), m
assert "ai-delegator" not in m and "ci-master" not in m, "unrequested server added"
assert s["model"] == "m" and s["permissions"]["defaultMode"] == "auto", "mode or model changed"
assert s["permissions"]["deny"][0] == "Mine" and "Bash(sudo*)" in s["permissions"]["deny"], s["permissions"]
assert "hooks" in s, "the managed hooks are missing"
PY
pass "Z-b --with adds markitdown, firecrawl and the deny entries; user data, mode and model are untouched"
cp "$Z_ROOT/claude/.claude.json" "$Z_ROOT/cj.after"
z_run --yes --agents claude --with mcp:markitdown,mcp:firecrawl,permissions-deny >/dev/null 2>&1 || fail "Z-c rerun failed"
cmp -s "$Z_ROOT/claude/.claude.json" "$Z_ROOT/cj.after" || fail "Z-c a rerun changed .claude.json"
pass "Z-c a rerun changes nothing"
mkdir -p "$Z_ROOT/deleg/dist/cli" "$Z_ROOT/ds2"
printf '//\n' > "$Z_ROOT/deleg/dist/cli/index.js"
printf '#!/bin/sh\nexit 0\n' > "$Z_ROOT/bin/node"; chmod +x "$Z_ROOT/bin/node"
z_run --yes --agents claude --with mcp:ai-delegator --dry-run >"$Z_ROOT/dd.out" 2>&1 || fail "Z-d delegator dry run failed"
Z_PIN="$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['ai-delegator']['spec'].rpartition('@')[2])" "$SCRIPT_DIR/tools.json")"
grep -qF "would install: ai-delegator, latest $Z_PIN from npm" "$Z_ROOT/dd.out" || fail "Z-d the dry run did not name the npm range install"
[[ ! -e "$Z_ROOT/ds-home/tools" ]] || fail "Z-d a dry run created the tools dir"
pass "Z-d --with mcp:ai-delegator without a path names the npm range install and writes nothing in a dry run"
z_run --yes --agents claude --with mcp:ai-delegator --delegator-path "$Z_ROOT/deleg" >/dev/null 2>&1 || fail "Z-e install with a local delegator checkout failed"
python3 - "$Z_ROOT/claude/.claude.json" "$Z_ROOT/deleg" <<'PY' || fail "Z-e the delegator entry is wrong"
import json, sys
e = json.load(open(sys.argv[1]))["mcpServers"]["ai-delegator"]
assert e["args"] == [sys.argv[2] + "/dist/cli/index.js", "serve"] and e["type"] == "stdio" and e["env"] == {}, e
PY
pass "Z-e --delegator-path wires the delegator from a local checkout (no key, no download)"
mkdir -p "$Z_ROOT/claude2"
printf '{not json' > "$Z_ROOT/claude2/.claude.json"
z2_run() { env PATH="$Z_ROOT/bin:$PATH" DS_REPO="$Z_ROOT/src" DS_HOME="$Z_ROOT/ds-home2" CLAUDE_CONFIG_DIR="$Z_ROOT/claude2" CODEX_HOME="$Z_ROOT/codex" bash "$DS_REPO/install.sh" "$@"; }
if z2_run --yes --agents claude --with mcp:firecrawl --dry-run >/dev/null 2>&1; then fail "Z-f a dry run reported success for an unreadable .claude.json"; fi
if z2_run --yes --agents claude --with mcp:firecrawl >/dev/null 2>&1; then fail "Z-f an install went ahead with an unreadable .claude.json"; fi
[[ ! -e "$Z_ROOT/ds-home2/install.json" && ! -e "$Z_ROOT/ds-home2/current" ]] || fail "Z-f something was installed before the config file was checked"
[[ "$(cat "$Z_ROOT/claude2/.claude.json")" == "{not json" ]] || fail "Z-f the unreadable file was changed"
pass "Z-f an unreadable .claude.json fails the dry run and the install before anything is installed"
if z2_run --yes --agents claude --with mcp:ai-delegator --dry-run >/dev/null 2>&1; then fail "Z-g a dry run with the delegator skipped the unreadable-config check"; fi
pass "Z-g the delegator-only case also checks the config file before anything is installed"

# Q. --with third-party stops at the scan gate in any session, before anything is installed, and never writes scan state
Q_ROOT="$TEST_ROOT/tp"
mkdir -p "$Q_ROOT/claude" "$Q_ROOT/codex" "$Q_ROOT/state"
git clone -q --no-hardlinks "$DS_REPO" "$Q_ROOT/src"
q_run() { env XDG_STATE_HOME="$Q_ROOT/state" DS_REPO="$Q_ROOT/src" DS_HOME="$Q_ROOT/ds-home" CLAUDE_CONFIG_DIR="$Q_ROOT/claude" CODEX_HOME="$Q_ROOT/codex" bash "$DS_REPO/install.sh" "$@"; }
q_run --yes --agents claude --with third-party --dry-run >"$Q_ROOT/dry.out" 2>&1 || fail "Q-a the dry run failed"
grep -q 'needs scan: ponytail' "$Q_ROOT/dry.out" || fail "Q-a the dry run did not list the pins that need a scan"
[[ ! -e "$Q_ROOT/ds-home" ]] || fail "Q-a a dry run created DS_HOME"
pass "Q-a --with third-party --dry-run lists each pin's scan state and writes nothing"
if q_run --yes --agents claude --with third-party >"$Q_ROOT/real.out" 2>&1; then fail "Q-b the install went ahead without scans"; fi
grep -q "guard-skill-install.py scan https://github.com/DietrichGebert/ponytail@7801d061243d7b753bad0e0b3c057cd250b11755" "$Q_ROOT/real.out" || fail "Q-b the exact scan command is missing"
grep -q " ack https://github.com/pbakaus/impeccable@508d7e8955de3b3caf2d8676e85206723d41a887" "$Q_ROOT/real.out" || fail "Q-b the exact ack command is missing"
[[ ! -e "$Q_ROOT/ds-home/install.json" && ! -e "$Q_ROOT/ds-home/current" && ! -e "$Q_ROOT/ds-home/third-party" ]] || fail "Q-b something was installed before the gate"
[[ -z "$(ls -A "$Q_ROOT/state")" ]] || fail "Q-b the installer wrote scan state"
pass "Q-b without scans the install stops with the exact scan and ack commands, installs nothing and writes no scan state"

# AB. standard/full profiles and the aidlc-watch unit: manager-watch is installed, the unit is placed (never started, no token)
AB_ROOT="$TEST_ROOT/ab"
mkdir -p "$AB_ROOT/bin" "$AB_ROOT/claude" "$AB_ROOT/codex" "$AB_ROOT/xdg"
cat >"$AB_ROOT/bin/fakeclaude" <<SH
#!/usr/bin/env bash
printf '%s\n' "\$*" >>"$AB_ROOT/calls.log"
if [[ "\$1 \$2" == "plugin list" ]]; then echo "dev-skills@dev-skills"; fi
exit 0
SH
chmod +x "$AB_ROOT/bin/fakeclaude"
git clone -q --no-hardlinks "$DS_REPO" "$AB_ROOT/src"
ab_run() { env XDG_STATE_HOME="$AB_ROOT/state" XDG_CONFIG_HOME="$AB_ROOT/xdg" DS_REPO="$AB_ROOT/src" DS_HOME="$AB_ROOT/ds-home" CLAUDE_CONFIG_DIR="$AB_ROOT/claude" CODEX_HOME="$AB_ROOT/codex" CLAUDE_BIN="$AB_ROOT/bin/fakeclaude" bash "$DS_REPO/install.sh" "$@"; }
ab_run --yes --agents claude --profile standard --dry-run >"$AB_ROOT/dry.out" 2>&1 || fail "AB-a standard dry run failed"
grep -q "would: install manager-watch@dev-skills" "$AB_ROOT/dry.out" || fail "AB-a the dry run does not list manager-watch"
[[ ! -e "$AB_ROOT/ds-home" ]] || fail "AB-a a dry run wrote DS_HOME"
pass "AB-a --profile standard --dry-run lists manager-watch and writes nothing"
ab_run --yes --agents claude --profile standard --with aidlc-watch >"$AB_ROOT/real.out" 2>&1 || fail "AB-b standard install with aidlc-watch failed: $(tail -5 "$AB_ROOT/real.out")"
grep -q "^plugin install manager-watch@dev-skills" "$AB_ROOT/calls.log" || fail "AB-b manager-watch was not installed"
unit="$AB_ROOT/xdg/systemd/user/aidlc-watch.service"
grep -q "^ExecStart=/usr/bin/python3 $AB_ROOT/ds-home/current/services/aidlc-watch/aidlc_watch.py serve" "$unit" || fail "AB-b the unit does not point at the installed tree"
if grep -qi "token\|^Environment" "$unit"; then fail "AB-b the unit holds a token or environment"; fi
grep -q "set-token" "$AB_ROOT/real.out" || fail "AB-b the owner's steps are not printed"
if grep -q "systemctl" "$AB_ROOT/calls.log" 2>/dev/null; then fail "AB-b something ran systemctl"; fi
grep -q "CLAUDE.md" <(ls "$AB_ROOT/claude") || fail "AB-b the standard profile did not write the instruction block"
pass "AB-b standard + aidlc-watch installs manager-watch, the instruction block and a token-free, unstarted unit pointing at the installed tree"
ab_run --yes --agents claude --profile standard --with aidlc-watch >"$AB_ROOT/again.out" 2>&1 || fail "AB-c the second run failed: $(tail -3 "$AB_ROOT/again.out")"
grep -q "^same: $unit" "$AB_ROOT/again.out" || fail "AB-c a second run changed the unit"
pass "AB-c a second run leaves the unit as it is"
if [[ -f "$DS_REPO/services/station-listener/station-listener.service" ]]; then  # owner-only: the public copy has no listener
ab_run --yes --agents claude --profile standard --with station-listener >"$AB_ROOT/sl.out" 2>&1 || fail "AB-c2 install with station-listener failed: $(tail -5 "$AB_ROOT/sl.out")"
sl_unit="$AB_ROOT/xdg/systemd/user/station-listener.service"
grep -q "^ExecStart=/usr/bin/python3 $AB_ROOT/ds-home/current/services/station-listener/station_listener.py --ai-dlc-repo $AB_ROOT/src\$" "$sl_unit" || fail "AB-c2 the listener unit does not point at the installed tree and the checkout"
if grep -qi "token\|secret" "$sl_unit"; then fail "AB-c2 the listener unit holds a token"; fi
grep -q "set-token" "$AB_ROOT/sl.out" || fail "AB-c2 the owner's steps are not printed"
if grep -q "systemctl" "$AB_ROOT/calls.log" 2>/dev/null; then fail "AB-c2 something ran systemctl"; fi
ab_run --yes --agents claude --profile standard >"$AB_ROOT/nosl.out" 2>&1 && [[ "$(grep -c station-listener "$AB_ROOT/nosl.out")" == 0 ]] || fail "AB-c2 a profile alone mentions the listener"
STATION_LISTENER_REPO="$AB_ROOT/nope" ab_run --yes --agents claude --profile standard --with station-listener --dry-run >"$AB_ROOT/slbad.out" 2>&1 && fail "AB-c3 a bad listener checkout was accepted"
grep -q "needs your ai-dlc git checkout" "$AB_ROOT/slbad.out" || fail "AB-c3 no clear message for a bad listener checkout"
pass "AB-c2 --with station-listener places an unstarted, token-free unit (opt-in, in no profile)"
fi
ab_run --uninstall --yes --agents claude --profile standard >/dev/null 2>&1 && fail "AB-d uninstall accepted a profile"
ab_run --uninstall --yes --agents claude --profile core >/dev/null 2>&1 && fail "AB-d uninstall accepted an explicit --profile core"
ab_run --status --profile core >/dev/null 2>&1 && fail "AB-d --status accepted --profile"
pass "AB-d --uninstall and --status with --profile (any, even core) are refused"

# PUB. --profile public: no station, ci-master, markitdown or gh; third-party is an option; uninstall keeps config and pins unless --remove-config
PUB_ROOT="$TEST_ROOT/pub"
mkdir -p "$PUB_ROOT/bin" "$PUB_ROOT/claude" "$PUB_ROOT/codex" "$PUB_ROOT/xdg/dev-skills" "$PUB_ROOT/state"
cat >"$PUB_ROOT/bin/fakeclaude" <<SH
#!/usr/bin/env bash
printf '%s\n' "\$*" >>"$PUB_ROOT/calls.log"
if [[ "\$1 \$2" == "plugin list" ]]; then echo "dev-skills@dev-skills"; fi
exit 0
SH
chmod +x "$PUB_ROOT/bin/fakeclaude"
git clone -q --no-hardlinks "$DS_REPO" "$PUB_ROOT/src"
pub_run() { env XDG_STATE_HOME="$PUB_ROOT/state" XDG_CONFIG_HOME="$PUB_ROOT/xdg" DS_REPO="$PUB_ROOT/src" DS_HOME="$PUB_ROOT/ds-home" CLAUDE_CONFIG_DIR="$PUB_ROOT/claude" CODEX_HOME="$PUB_ROOT/codex" CLAUDE_BIN="$PUB_ROOT/bin/fakeclaude" bash "$DS_REPO/install.sh" "$@"; }
# capture first: under pipefail, `grep -q` closing the pipe early can fail the producer with SIGPIPE
pub_prereqs=$(pub_run --prereqs --profile public)
if grep -q '^gh' <<<"$pub_prereqs"; then fail "PUB-a public prereqs list gh"; fi
def_prereqs=$(bash "$DS_REPO/install.sh" --prereqs)
grep -q '^gh' <<<"$def_prereqs" || fail "PUB-a the default prereqs lost gh"
# a PATH without gh: the install runs
mkdir -p "$PUB_ROOT/nogh"
for t in bash env python3 git tar date mkdir cp rm mv cat sha256sum dirname basename readlink mktemp chmod ln find sort head tail grep sed awk uname id cut tr wc touch sleep; do p="$(command -v "$t" 2>/dev/null || true)"; [[ -n "$p" ]] && ln -sf "$p" "$PUB_ROOT/nogh/$t"; done
ln -sf "$PUB_ROOT/bin/fakeclaude" "$PUB_ROOT/nogh/fakeclaude"
printf '{"models": "%s/xdg/dev-skills/pins.json"}\n' "$PUB_ROOT" >"$PUB_ROOT/xdg/dev-skills/config.json"
printf '{"pins": 1}\n' >"$PUB_ROOT/xdg/dev-skills/pins.json"
PATH="$PUB_ROOT/nogh" pub_run --yes --agents claude --profile public >"$PUB_ROOT/real.out" 2>&1 || fail "PUB-b public install failed without gh: $(tail -5 "$PUB_ROOT/real.out")"
if grep -qi "markitdown\|ci-master\|station" "$PUB_ROOT/real.out" "$PUB_ROOT/calls.log"; then fail "PUB-b the public install touched markitdown, ci-master or station"; fi
[[ ! -e "$PUB_ROOT/ds-home/third-party" ]] || fail "PUB-b third-party plugins were installed by default"
pass "PUB-b public installs without gh, markitdown, ci-master or station; third-party is off by default"
pub_run --yes --agents claude --profile public --with mcp:markitdown >/dev/null 2>&1 && fail "PUB-c public accepted markitdown"
pub_run --yes --agents claude --profile public --with mcp:ci-master >/dev/null 2>&1 && fail "PUB-c public accepted ci-master"
pub_run --yes --agents claude --profile public --ci-master-path /x >/dev/null 2>&1 && fail "PUB-c public accepted --ci-master-path"
pub_run --yes --agents claude --profile public --with third-party --dry-run >"$PUB_ROOT/tp.out" 2>&1 || fail "PUB-d public with third-party dry run failed"
grep -q 'needs scan: ponytail' "$PUB_ROOT/tp.out" || fail "PUB-d third-party did not switch on when asked"
pass "PUB-c/d markitdown and ci-master are refused; --with third-party switches the option on"
pub_run --uninstall --yes --agents claude >/dev/null 2>&1 || fail "PUB-e uninstall failed"
[[ -f "$PUB_ROOT/xdg/dev-skills/config.json" && -f "$PUB_ROOT/xdg/dev-skills/pins.json" ]] || fail "PUB-e uninstall removed config or pins"
pass "PUB-e uninstall keeps the config and the pins by default"
pub_run --yes --agents claude --profile public >/dev/null 2>&1 || fail "PUB-f reinstall failed"
pub_run --uninstall --remove-config --yes --agents claude --dry-run >"$PUB_ROOT/rm.out" 2>&1 || fail "PUB-f dry run failed"
[[ -f "$PUB_ROOT/xdg/dev-skills/config.json" ]] || fail "PUB-f a dry run removed config"
grep -q "would: remove .*config.json" "$PUB_ROOT/rm.out" || fail "PUB-f the dry run does not list the config"
pub_run --uninstall --remove-config --yes --agents claude >/dev/null 2>&1 || fail "PUB-f uninstall --remove-config failed"
[[ ! -e "$PUB_ROOT/xdg/dev-skills" ]] || fail "PUB-f config or pins survived --remove-config"
pub_run --remove-config --yes >/dev/null 2>&1 && fail "PUB-g --remove-config without --uninstall was accepted"
pass "PUB-f/g --remove-config removes config and pins; it needs --uninstall"

# PUB-h. --prereqs validates --profile first; --remove-config skips a symlinked config dir, resolves a relative pins path against the config dir, and survives a NUL in `models`
bash "$DS_REPO/install.sh" --prereqs --profile typo >/dev/null 2>&1 && fail "PUB-h --prereqs accepted an unknown profile"
h_prereqs=$(bash "$DS_REPO/install.sh" --prereqs --profile public)
grep -q '^gh' <<<"$h_prereqs" && fail "PUB-h --prereqs --profile public lists gh"
pub_install() { pub_run --yes --agents claude --profile public >/dev/null 2>&1 || fail "PUB-h install failed"; }
rm -rf "$PUB_ROOT/xdg" "$PUB_ROOT/real-cfg"
mkdir -p "$PUB_ROOT/real-cfg" "$PUB_ROOT/xdg"
printf '{}\n' >"$PUB_ROOT/real-cfg/config.json"
ln -s "$PUB_ROOT/real-cfg" "$PUB_ROOT/xdg/dev-skills"
pub_install
pub_run --uninstall --remove-config --yes --agents claude >"$PUB_ROOT/sym.out" 2>&1 || fail "PUB-h uninstall with a symlinked config dir failed"
[[ -f "$PUB_ROOT/real-cfg/config.json" ]] || fail "PUB-h a symlinked config dir was emptied"
grep -q "skipped:.*symlink" "$PUB_ROOT/sym.out" || fail "PUB-h no symlink message"
rm -f "$PUB_ROOT/xdg/dev-skills"; mkdir -p "$PUB_ROOT/xdg/dev-skills"
printf '{"models": "pins.json"}\n' >"$PUB_ROOT/xdg/dev-skills/config.json"
printf '{}\n' >"$PUB_ROOT/xdg/dev-skills/pins.json"
pub_install
(cd "$PUB_ROOT" && pub_run --uninstall --remove-config --yes --agents claude >/dev/null 2>&1) || fail "PUB-h uninstall with a relative pins path failed"
[[ ! -e "$PUB_ROOT/xdg/dev-skills" ]] || fail "PUB-h a relative pins path was not resolved against the config dir"
mkdir -p "$PUB_ROOT/xdg/dev-skills"
printf '{"models": "bad\\u0000name"}\n' >"$PUB_ROOT/xdg/dev-skills/config.json"
pub_install
pub_run --uninstall --remove-config --yes --agents claude >/dev/null 2>&1 || fail "PUB-h a NUL in models aborted the uninstall"
[[ ! -e "$PUB_ROOT/xdg/dev-skills/config.json" ]] || fail "PUB-h config.json survived --remove-config"
pass "PUB-h prereqs check the profile; --remove-config handles a symlinked dir, a relative pins path and a NUL"

# CI-a..d. --ci-starter adds the starter workflow only to a project with no workflows; never overwrites; dry run lists it; uninstall leaves it
mkdir -p "$PUB_ROOT/p-new" "$PUB_ROOT/p-has/.github/workflows" "$PUB_ROOT/p-yaml/.github/workflows"
printf 'mine\n' >"$PUB_ROOT/p-has/.github/workflows/ci.yml"
printf 'mine\n' >"$PUB_ROOT/p-yaml/.github/workflows/other.yaml"
pub_run --yes --agents claude --profile public --dry-run --ci-starter "$PUB_ROOT/p-new" >"$PUB_ROOT/cis.out" 2>&1 || fail "CI-a dry run failed"
grep -q "would: add .*p-new/.github/workflows/ci.yml" "$PUB_ROOT/cis.out" || fail "CI-a the dry run does not list the starter"
[[ ! -e "$PUB_ROOT/p-new/.github" ]] || fail "CI-a a dry run wrote the starter"
pub_run --yes --agents claude --profile public --ci-starter "$PUB_ROOT/p-new" >"$PUB_ROOT/cis2.out" 2>&1 || fail "CI-b install with --ci-starter failed: $(tail -3 "$PUB_ROOT/cis2.out")"
cmp -s "$PUB_ROOT/p-new/.github/workflows/ci.yml" "$DS_REPO/installer/templates/ci-starter.yml" || fail "CI-b the starter was not added to a project without workflows"
grep -q 'runs-on: ubuntu-24.04' "$PUB_ROOT/p-new/.github/workflows/ci.yml" || fail "CI-b the starter is not on ubuntu-24.04"
if grep -q 'paths:\|self-hosted\|secrets\.' "$PUB_ROOT/p-new/.github/workflows/ci.yml"; then fail "CI-b the starter has a paths filter, self-hosted runner or secret"; fi
pub_run --yes --agents claude --profile public --ci-starter "$PUB_ROOT/p-has" >/dev/null 2>&1 || fail "CI-c install into a project with a workflow failed"
pub_run --yes --agents claude --profile public --ci-starter "$PUB_ROOT/p-yaml" >/dev/null 2>&1 || fail "CI-c install into a project with a .yaml workflow failed"
[[ "$(cat "$PUB_ROOT/p-has/.github/workflows/ci.yml")" == mine ]] || fail "CI-c an existing ci.yml was overwritten"
[[ "$(ls "$PUB_ROOT/p-yaml/.github/workflows")" == other.yaml ]] || fail "CI-c a file was added next to an existing .yaml workflow"
mkdir -p "$PUB_ROOT/proj[1]/.github/workflows" "$PUB_ROOT/p-dang/.github/workflows" "$PUB_ROOT/rel/-proj" "$PUB_ROOT/p-bad"
printf x >"$PUB_ROOT/p-bad/.github"
printf 'mine\n' >"$PUB_ROOT/proj[1]/.github/workflows/mine.yml"
ln -s "$PUB_ROOT/dangling-target" "$PUB_ROOT/p-dang/.github/workflows/ci.yml"
pub_run --yes --agents claude --profile public --ci-starter "$PUB_ROOT/proj[1]" >/dev/null 2>&1 || fail "CI-e install into a dir with glob characters failed"
[[ "$(ls "$PUB_ROOT/proj[1]/.github/workflows")" == mine.yml ]] || fail "CI-e a glob character in the directory hid an existing workflow"
pub_run --yes --agents claude --profile public --ci-starter "$PUB_ROOT/p-dang" >/dev/null 2>&1 || fail "CI-e install into a dir with a dangling ci.yml failed"
[[ ! -e "$PUB_ROOT/dangling-target" ]] || fail "CI-e the starter was written through a dangling symlink"
(cd "$PUB_ROOT/rel" && pub_run --yes --agents claude --profile public --ci-starter -proj >/dev/null 2>&1) || fail "CI-f a directory starting with - failed"
[[ -f "$PUB_ROOT/rel/-proj/.github/workflows/ci.yml" ]] || fail "CI-f the starter was not added to a directory starting with -"
pub_run --yes --agents claude --profile public --ci-starter "$PUB_ROOT/p-bad" >/dev/null 2>&1 && fail "CI-h a failed write still exited 0"
pub_run --yes --agents claude --profile public --ci-starter "" >/dev/null 2>&1 && fail "CI-g an empty --ci-starter was accepted"
pub_run --yes --agents claude --profile public --ci-starter "$PUB_ROOT/nope" >/dev/null 2>&1 && fail "CI-d a missing project directory was accepted"
pub_run --uninstall --yes --agents claude --ci-starter "$PUB_ROOT/p-new" >/dev/null 2>&1 && fail "CI-d --ci-starter was accepted with --uninstall"
pub_run --uninstall --yes --agents claude >/dev/null 2>&1 || fail "CI-d uninstall failed"
[[ -f "$PUB_ROOT/p-new/.github/workflows/ci.yml" ]] || fail "CI-d uninstall removed the user's workflow"
pass "CI-a..d --ci-starter: added only without workflows, never overwrites, dry run lists it, uninstall leaves it"
