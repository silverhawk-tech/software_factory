#!/usr/bin/env bash
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
  cat <<'EOF'
Usage:
  DS_REPO=<local dir> [DS_HOME=..] [CLAUDE_CONFIG_DIR=..] [CLAUDE_BIN=claude] [CODEX_HOME=..] [CODEX_BIN=codex] [AGY_BIN=agy] ./install.sh [--dry-run] [--yes] [--profile minimal|core|standard|full|public] [--agents claude[,codex][,gemini]] [--replace-marketplace] [--install-tools] [--instructions] [--with mcp:markitdown,mcp:firecrawl,mcp:ai-delegator,permissions-deny,third-party,aidlc-watch] [--delegator-path DIR] [--ci-master-path DIR] [--ci-starter DIR] [--upgrade]
  [DS_HOME=..] [CLAUDE_CONFIG_DIR=..] [CLAUDE_BIN=claude] [CODEX_HOME=..] [CODEX_BIN=codex] [AGY_BIN=agy] ./install.sh --uninstall [--purge] [--remove-config] [--dry-run] [--yes]
  [DS_HOME=..] ./install.sh --status
  [DS_HOME=..] ./install.sh --prune [--keep N] [--dry-run] [--yes]
  ./install.sh --configure [--yes] [--dry-run]
  ./install.sh --prereqs
EOF
}

err() {
  printf 'error: %s\n' "$1" >&2
}

# No pipe on purpose: under pipefail, `printf big | grep -q` dies of SIGPIPE when grep exits at the first match, and a
# 4.6 MB `codex plugin list` made the installer report a false "does not show dev-skills" (issue 184).
list_mentions() {
  case "$2" in
    *"$1"*) return 0 ;;
    *) return 1 ;;
  esac
}
list_mentions_dev_skills() {
  list_mentions dev-skills "$1"
}

# Prerequisite table: name|requirement|scope
# scope: bootstrap (checked by bootstrap.sh), git-repo (needed when $DS_REPO/.git exists), always (install and uninstall)
PREREQS=(
  "gh|GitHub CLI, logged in via gh auth login|bootstrap"
  "git|needed for bootstrap and git-checkout installs|git-repo"
  "python3|3.9 or newer|always"
  "tar|needed to copy the release tree|install"
)

print_prereqs() {
  local row name req _scope
  for row in "${PREREQS[@]}"; do
    IFS='|' read -r name req _scope <<< "$row"
    [[ ( "$PROFILE" == "public" || "$PROFILE" == "minimal" ) && "$name" == "gh" ]] && continue # public and minimal do not need gh to install
    printf '%s\t%s\n' "$name" "$req"
  done
}

check_prereq() {
  case "$1" in
    gh) command -v gh >/dev/null 2>&1 ;;
    git) command -v git >/dev/null 2>&1 ;;
    tar) command -v tar >/dev/null 2>&1 ;;
    python3) command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' ;;
    *) return 1 ;;
  esac
}

verify_prereqs() {
  local want_scope="$1"
  local row name req scope
  for row in "${PREREQS[@]}"; do
    IFS='|' read -r name req scope <<< "$row"
    if [[ "$scope" != "$want_scope" ]]; then
      continue
    fi
    if ! check_prereq "$name"; then
      err "missing prerequisite: $name ($req)"
      exit 2
    fi
  done
}

expand_path() {
  local p="$1"
  # shellcheck disable=SC2088
  case "$p" in
    "~") p="$HOME" ;;
    "~/"*) p="$HOME/${p#\~/}" ;;
  esac
  case "$p" in
    /*) ;;
    *) p="$PWD/$p" ;;
  esac
  while [[ "$p" != "/" && "$p" == */ ]]; do
    p="${p%/}"
  done
  printf '%s' "$p"
}

DRY_RUN=0
YES=0
UNINSTALL=0
PURGE=0
REMOVE_CONFIG=0
PRINT_PREREQS=0
REPLACE_MARKETPLACE=0
INSTALL_TOOLS=0
INSTRUCTIONS=0
WITH=""
DELEGATOR_PATH=""
CI_MASTER_PATH=""
CI_STARTER=""
CLAUDE_JSON_DIR="${CLAUDE_CONFIG_DIR:-}" # where claude keeps .claude.json: the config dir when one is set, else HOME
UPGRADE=0
STATUS=0
CONFIGURE=0
PRUNE=0
KEEP=1
AGENTS_EXPLICIT=0
PROFILE="core"
PROFILE_GIVEN=0
TP_PINS="third-party.json"
AGENTS="claude"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --yes)
      YES=1
      shift
      ;;
    --uninstall)
      UNINSTALL=1
      shift
      ;;
    --purge)
      PURGE=1
      shift
      ;;
    --remove-config)
      REMOVE_CONFIG=1
      shift
      ;;
    --replace-marketplace)
      REPLACE_MARKETPLACE=1
      shift
      ;;
    --install-tools)
      INSTALL_TOOLS=1
      shift
      ;;
    --instructions)
      INSTRUCTIONS=1
      shift
      ;;
    --with)
      if [[ $# -lt 2 ]]; then
        err "--with requires a list"
        exit 2
      fi
      WITH="$WITH,$2"
      shift 2
      ;;
    --delegator-path)
      if [[ $# -lt 2 ]]; then
        err "--delegator-path requires a directory"
        exit 2
      fi
      DELEGATOR_PATH="$2"
      shift 2
      ;;
    --ci-master-path)
      if [[ $# -lt 2 ]]; then
        err "--ci-master-path requires a directory"
        exit 2
      fi
      CI_MASTER_PATH="$2"
      shift 2
      ;;
    --ci-starter)
      if [[ $# -lt 2 ]]; then
        err "--ci-starter requires your project directory"
        exit 2
      fi
      if [[ -z "$2" ]]; then
        err "--ci-starter needs a non-empty directory"
        exit 2
      fi
      CI_STARTER="$2"
      shift 2
      ;;
    --upgrade)
      UPGRADE=1
      shift
      ;;
    --status)
      STATUS=1
      shift
      ;;
    --configure)
      CONFIGURE=1
      shift
      ;;
    --prune)
      PRUNE=1
      shift
      ;;
    --keep)
      if [[ $# -lt 2 || ! "$2" =~ ^[0-9]+$ ]]; then
        err "--keep requires a number"
        exit 2
      fi
      KEEP="$2"
      shift 2
      ;;
    --profile)
      if [[ $# -lt 2 ]]; then
        err "--profile requires a value"
        exit 2
      fi
      PROFILE="$2"
      PROFILE_GIVEN=1
      shift 2
      ;;
    --profile=*)
      PROFILE="${1#--profile=}"
      PROFILE_GIVEN=1
      shift
      ;;
    --agents)
      if [[ $# -lt 2 ]]; then
        err "--agents requires a value"
        exit 2
      fi
      AGENTS="$2"
      AGENTS_EXPLICIT=1
      shift 2
      ;;
    --agents=*)
      AGENTS="${1#--agents=}"
      AGENTS_EXPLICIT=1
      shift
      ;;
    --prereqs)
      PRINT_PREREQS=1 # printed after parsing, so --profile public can come before or after it
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      err "unknown flag: $1"
      exit 2
      ;;
  esac
done

if [[ "$REMOVE_CONFIG" -eq 1 && "$UNINSTALL" -eq 0 ]]; then
  err "--remove-config requires --uninstall"
  exit 2
fi
if [[ "$PURGE" -eq 1 && "$UNINSTALL" -eq 0 ]]; then
  err "--purge requires --uninstall"
  exit 2
fi

if [[ "$PROFILE" != "minimal" && "$PROFILE" != "core" && "$PROFILE" != "standard" && "$PROFILE" != "full" && "$PROFILE" != "public" ]]; then
  err "unsupported profile '$PROFILE' (expected 'minimal', 'core', 'standard', 'full' or 'public')"
  exit 2
fi
if [[ "$PRINT_PREREQS" -eq 1 ]]; then
  print_prereqs
  exit 0
fi
_EARLY_DS_HOME="$(expand_path "${DS_HOME:-$HOME/.local/share/dev-skills}")"
REC_PROFILE=""
REC_AGENTS_LIST=""
if [[ -f "$_EARLY_DS_HOME/install.json" ]]; then
  REC_PROFILE="$(python3 -c 'import json, sys; v=json.load(open(sys.argv[1], encoding="utf-8")).get("profile",""); print(v if isinstance(v,str) else "")' "$_EARLY_DS_HOME/install.json" 2>/dev/null || true)"
  REC_AGENTS_LIST="$(python3 -c 'import json, sys; print(",".join(a for a in json.load(open(sys.argv[1], encoding="utf-8")).get("agents", []) if a in ("claude", "codex", "gemini")))' "$_EARLY_DS_HOME/install.json" 2>/dev/null || true)"
fi
if [[ "$PROFILE_GIVEN" -eq 0 && "$UNINSTALL" -eq 0 && "$STATUS" -eq 0 && "$CONFIGURE" -eq 0 && "$PRUNE" -eq 0 && "$REC_PROFILE" == "minimal" ]]; then
  PROFILE="minimal"
fi
MANAGER_WATCH=0
# uninstall keeps ~/.config/dev-skills (config.json and the model pins file it names) unless --remove-config asks for full removal
remove_config() {
  python3 - "${XDG_CONFIG_HOME:-$HOME/.config}/dev-skills" "$@" <<'PYEOF'
import json, os, sys
d, dry = os.path.abspath(sys.argv[1]), "--dry-run" in sys.argv[2:]
if os.path.islink(d):
    print("skipped: " + d + " is a symlink; remove your config by hand")
    raise SystemExit(0)
cfg = os.path.join(d, "config.json")
targets = [cfg]
try:
    pins = json.load(open(cfg, encoding="utf-8")).get("models")
    if isinstance(pins, str):
        pins = os.path.abspath(os.path.join(d, os.path.expanduser(pins)))  # a relative value is relative to the config dir
        if os.path.dirname(pins) == d and pins not in targets:  # a pins file outside the config dir is the user's own, never touched
            targets.append(pins)
except (OSError, ValueError, AttributeError):
    pass
for t in targets:
    try:
        if os.path.isfile(t) and not os.path.islink(t):
            print(("would: remove " if dry else "removed ") + t)
            if not dry:
                os.remove(t)
    except (OSError, ValueError):
        print("skipped: " + t.replace("\0", "?"))
if not dry:
    try:
        os.rmdir(d)
    except OSError:
        pass
PYEOF
}
if [[ "$PROFILE_GIVEN" -eq 1 && ( "$UNINSTALL" -eq 1 || "$STATUS" -eq 1 || "$CONFIGURE" -eq 1 || "$PRUNE" -eq 1 ) ]]; then
  err "--profile $PROFILE goes with an install or --upgrade"
  exit 2
fi
if [[ "$PROFILE" == "minimal" ]]; then
  if [[ -n "$WITH" || "$INSTRUCTIONS" -eq 1 || -n "$DELEGATOR_PATH" || -n "$CI_MASTER_PATH" ]]; then
    err "--profile minimal does not accept --with, --instructions, --delegator-path or --ci-master-path"
    exit 2
  fi
fi
CLAUDE_SECTION="claude"
CODEX_SECTION="codex"
if [[ "$PROFILE" == "minimal" ]]; then
  CLAUDE_SECTION="claude-minimal"
  CODEX_SECTION="codex-minimal"
fi
SWITCHING_MINIMAL=0
SWITCHING_TO_MINIMAL=0
if [[ -n "$REC_PROFILE" && "$UNINSTALL" -eq 0 && "$STATUS" -eq 0 && "$CONFIGURE" -eq 0 && "$PRUNE" -eq 0 ]]; then
  if [[ "$REC_PROFILE" != "minimal" && "$PROFILE" == "minimal" ]]; then
    SWITCHING_MINIMAL=1
    SWITCHING_TO_MINIMAL=1
  elif [[ "$REC_PROFILE" == "minimal" && "$PROFILE" != "minimal" ]]; then
    SWITCHING_MINIMAL=1
  fi
fi
if [[ "$PROFILE" == "standard" || "$PROFILE" == "full" || "$PROFILE" == "station" || "$PROFILE" == "public" ]]; then
  MANAGER_WATCH=1 # standard and up: the manager-watch mod, and the instruction-file blocks
  [[ "$PROFILE" != "station" ]] && INSTRUCTIONS=1
fi
if [[ "$PROFILE" == "public" ]]; then
  # standard, minus the owner's parts: no station, no ci-master, no markitdown; third-party plugins stay an option (--with third-party)
  if [[ "$WITH" == *mcp:markitdown* || "$WITH" == *mcp:ci-master* || -n "$CI_MASTER_PATH" ]]; then
    err "--profile public does not include markitdown or ci-master"
    exit 2
  fi
fi
if [[ "$PROFILE" == "full" ]]; then
  # needs the third-party scans first; without them use standard plus the --with items you want
  WITH="$WITH,mcp:markitdown,mcp:firecrawl,mcp:ai-delegator,third-party,aidlc-watch"
fi
if [[ "$PROFILE" == "station" ]]; then
  if [[ ! -d "$SCRIPT_DIR/station" ]]; then
    err "--profile station needs the private station/ masters, which this copy does not have"
    exit 2
  fi
  if [[ "$DRY_RUN" -eq 0 && "$YES" -eq 0 ]]; then
    err "--profile station replaces your instruction and settings files with the masters (the old ones are backed up first); pass --yes, or --dry-run to see what changes"
    exit 2
  fi
  WITH="$WITH,third-party,mcp:ai-delegator"
  REPLACE_MARKETPLACE=1 # the masters register dev-skills from GitHub and replace whatever is registered
  TP_PINS="third-party-station.json" # the commits installed on the station, not the tag pins of the core profile
fi

if [[ $((UPGRADE + STATUS + CONFIGURE + PRUNE + UNINSTALL)) -gt 1 ]]; then
  err "--upgrade, --status, --configure, --prune and --uninstall are separate commands; pass one"
  exit 2
fi
if [[ "$INSTRUCTIONS" -eq 1 && $((STATUS + CONFIGURE + PRUNE + UNINSTALL)) -gt 0 ]]; then
  err "--instructions goes with an install or --upgrade (uninstall removes the blocks itself)"
  exit 2
fi
if [[ -n "$WITH$DELEGATOR_PATH$CI_MASTER_PATH$CI_STARTER" && $((STATUS + CONFIGURE + PRUNE + UNINSTALL)) -gt 0 ]]; then
  err "--with, --delegator-path, --ci-master-path and --ci-starter go with an install or --upgrade"
  exit 2
fi
if [[ -n "$CI_STARTER" && ! -d "$CI_STARTER" ]]; then
  err "--ci-starter: '$CI_STARTER' is not a directory"
  exit 2
fi
for w in ${WITH//,/ }; do
  case "$w" in
    mcp:markitdown | mcp:firecrawl | mcp:ai-delegator | permissions-deny | third-party | aidlc-watch) ;;
    *)
      err "unknown --with value '$w' (known: mcp:markitdown, mcp:firecrawl, mcp:ai-delegator, permissions-deny, third-party, aidlc-watch)"
      exit 2
      ;;
  esac
done
if [[ "$KEEP" != "1" && "$PRUNE" -eq 0 ]]; then
  err "--keep only goes with --prune"
  exit 2
fi

# An upgrade or minimal profile switch keeps the agents the install was made for unless --agents says otherwise
if [[ ( "$UPGRADE" -eq 1 || "$SWITCHING_MINIMAL" -eq 1 ) && "$AGENTS_EXPLICIT" -eq 0 && -n "$REC_AGENTS_LIST" ]]; then
  AGENTS="$REC_AGENTS_LIST"
fi
if [[ "$SWITCHING_MINIMAL" -eq 1 && "$AGENTS_EXPLICIT" -eq 1 && -n "$REC_AGENTS_LIST" ]]; then
  IFS=',' read -r -a _REC_AGENT_ITEMS <<< "$REC_AGENTS_LIST"
  for _rec_agent in "${_REC_AGENT_ITEMS[@]}"; do
    case ",$AGENTS," in
      *",$_rec_agent,"*) ;;
      *)
        err "switching profile between '$REC_PROFILE' and '$PROFILE' must include previously installed agent '$_rec_agent' (otherwise it keeps the old hooks); pass --agents including '$_rec_agent'"
        exit 2
        ;;
    esac
  done
fi

AGENT_CLAUDE=0
AGENT_CODEX=0
AGENT_GEMINI=0
if [[ -z "$AGENTS" || "$AGENTS" == ,* || "$AGENTS" == *, || "$AGENTS" == *,,* ]]; then
  err "unsupported agents '$AGENTS' (expected comma list of 'claude', 'codex', and/or 'gemini')"
  exit 2
fi
IFS=',' read -r -a AGENT_ITEMS <<< "$AGENTS"
for agent_item in "${AGENT_ITEMS[@]}"; do
  case "$agent_item" in
    claude) AGENT_CLAUDE=1 ;;
    codex) AGENT_CODEX=1 ;;
    gemini) AGENT_GEMINI=1 ;;
    *)
      err "unsupported agents '$AGENTS' (expected comma list of 'claude', 'codex', and/or 'gemini')"
      exit 2
      ;;
  esac
done

if [[ "$PROFILE" == "station" && "$AGENT_CLAUDE" -eq 0 ]]; then
  err "--profile station needs the claude agent (its settings and third-party plugins are Claude's); add claude to --agents"
  exit 2
fi

verify_prereqs "always"

DS_HOME="$(expand_path "${DS_HOME:-$HOME/.local/share/dev-skills}")"
CLAUDE_CONFIG_DIR="$(expand_path "${CLAUDE_CONFIG_DIR:-$HOME/.claude}")"
CLAUDE_BIN="${CLAUDE_BIN:-claude}"
CODEX_HOME="$(expand_path "${CODEX_HOME:-$HOME/.codex}")"
CODEX_BIN="${CODEX_BIN:-codex}"
AGY_BIN="${AGY_BIN:-agy}"

if [[ "$STATUS" -eq 1 ]]; then
  exec python3 "$SCRIPT_DIR/installer/manage.py" status "$DS_HOME"
fi

if [[ "$CONFIGURE" -eq 1 ]]; then
  cfg_args=(configure)
  if [[ "$YES" -eq 1 ]]; then
    cfg_args+=(--yes)
  fi
  if [[ "$DRY_RUN" -eq 1 ]]; then
    cfg_args+=(--dry-run)
  fi
  exec python3 "$SCRIPT_DIR/hooks/dsconfig.py" "${cfg_args[@]}"
fi

if [[ "$PRUNE" -eq 1 ]]; then
  prune_args=(prune "$DS_HOME" --keep "$KEEP")
  if [[ "$DRY_RUN" -eq 1 ]]; then
    exec python3 "$SCRIPT_DIR/installer/manage.py" "${prune_args[@]}" --dry-run
  fi
  if [[ "$YES" -eq 0 ]]; then
    if [[ ! -t 0 ]]; then
      err "non-interactive stdin: pass --yes"
      exit 2
    fi
    python3 "$SCRIPT_DIR/installer/manage.py" "${prune_args[@]}" --dry-run || exit 1
    printf 'Remove these old versions? [y/N] '
    read -r reply
    if [[ ! "$reply" =~ ^[Yy]$ ]]; then
      printf 'Aborted.\n' >&2
      exit 1
    fi
  fi
  exec python3 "$SCRIPT_DIR/installer/manage.py" "${prune_args[@]}"
fi

marketplace_status() {
  # Prints: "none", "ours", or "conflict"
  local settings_file="$1"
  local ds_home="$2"
  if [[ ! -f "$settings_file" ]]; then
    printf 'none'
    return 0
  fi
  python3 -c '
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as f:
        d = json.load(f)
except Exception:
    print("none")
    raise SystemExit(0)
if not isinstance(d, dict):
    print("none")
    raise SystemExit(0)
mkts = d.get("extraKnownMarketplaces")
if not isinstance(mkts, dict) or "dev-skills" not in mkts:
    print("none")
    raise SystemExit(0)
entry = mkts["dev-skills"]
src = entry.get("source") if isinstance(entry, dict) else None
prefix = sys.argv[2].rstrip("/") + "/"
if (
    isinstance(src, dict)
    and src.get("source") == "directory"
    and isinstance(src.get("path"), str)
    and src["path"].startswith(prefix)
):
    print("ours")
else:
    print("conflict")
' "$settings_file" "$ds_home"
}

file_sha256() {
  python3 -c '
import hashlib, sys
with open(sys.argv[1], "rb") as f:
    print(hashlib.sha256(f.read()).hexdigest())
' "$1"
}

codex_marketplace_status() {
  # Prints: "none", "ours", or "conflict"
  local config_file="$1"
  local ver_dir="$2"
  local ds_home="$3"
  if [[ ! -f "$config_file" ]]; then
    printf 'none'
    return 0
  fi
  awk -v ver_dir="$ver_dir" -v prefix="${ds_home%/}/" '
    BEGIN { in_sec = 0; in_mkts = 0; found_sec = 0; src = ""; found_src = 0 }
    { sub(/\r$/, "") }
    /^[[:space:]]*\[/ {
      line = $0
      sub(/^[[:space:]]*/, "", line)
      sub(/[[:space:]]*(#.*)?$/, "", line)
      if (line == "[marketplaces.dev-skills]" || line == "[marketplaces.\"dev-skills\"]" || line == "[marketplaces.\047dev-skills\047]") {
        in_sec = 1
        found_sec = 1
      } else {
        in_sec = 0
      }
      in_mkts = (line == "[marketplaces]")
      next
    }
    # other valid TOML spellings of a dev-skills marketplace: an entry under [marketplaces], or a dotted key
    (in_mkts && /^[[:space:]]*["\047]?dev-skills["\047]?[[:space:]]*=/) || /^[[:space:]]*marketplaces\.["\047]?dev-skills/ {
      found_sec = 1
    }
    in_sec && /^[[:space:]]*source[[:space:]]*=/ {
      val = $0
      sub(/^[[:space:]]*source[[:space:]]*=[[:space:]]*/, "", val)
      if (substr(val, 1, 1) == "\"") {
        sub(/^"/, "", val)
        sub(/"[[:space:]]*(#.*)?$/, "", val)
      } else if (substr(val, 1, 1) == "\047") {
        sub(/^\047/, "", val)
        sub(/\047[[:space:]]*(#.*)?$/, "", val)
      } else {
        sub(/[[:space:]]*(#.*)?$/, "", val)
      }
      src = val
      found_src = 1
    }
    END {
      if (!found_sec) {
        print "none"
      } else if (found_src && ((ver_dir != "" && src == ver_dir) || index(src, prefix) == 1)) {
        print "ours"
      } else {
        print "conflict"
      }
    }
  ' "$config_file"
}

codex_plugin_registered() {
  local config_file="$1"
  local ver_dir="$2"
  if [[ ! -f "$config_file" ]]; then
    return 1
  fi
  awk -v ver_dir="$ver_dir" '
    BEGIN { sec = ""; mkt_src = ""; plug_enabled = 0 }
    { sub(/\r$/, "") }
    /^[[:space:]]*\[/ {
      line = $0
      sub(/^[[:space:]]*/, "", line)
      sub(/[[:space:]]*(#.*)?$/, "", line)
      if (line == "[marketplaces.dev-skills]" || line == "[marketplaces.\"dev-skills\"]" || line == "[marketplaces.\047dev-skills\047]") {
        sec = "mkt"
      } else if (line == "[plugins.\"dev-skills@dev-skills\"]" || line == "[plugins.\047dev-skills@dev-skills\047]") {
        sec = "plug"
      } else {
        sec = ""
      }
      next
    }
    sec == "mkt" && /^[[:space:]]*source[[:space:]]*=/ {
      val = $0
      sub(/^[[:space:]]*source[[:space:]]*=[[:space:]]*/, "", val)
      if (substr(val, 1, 1) == "\"") {
        sub(/^"/, "", val)
        sub(/"[[:space:]]*(#.*)?$/, "", val)
      } else if (substr(val, 1, 1) == "\047") {
        sub(/^\047/, "", val)
        sub(/\047[[:space:]]*(#.*)?$/, "", val)
      } else {
        sub(/[[:space:]]*(#.*)?$/, "", val)
      }
      mkt_src = val
    }
    sec == "plug" && /^[[:space:]]*enabled[[:space:]]*=/ {
      val = $0
      sub(/^[[:space:]]*enabled[[:space:]]*=[[:space:]]*/, "", val)
      sub(/[[:space:]]*(#.*)?$/, "", val)
      if (val == "true") {
        plug_enabled = 1
      } else {
        plug_enabled = 0
      }
    }
    END {
      exit (mkt_src == ver_dir && plug_enabled == 1) ? 0 : 1
    }
  ' "$config_file"
}

gemini_plugin_status() {
  # Prints: "none", "current", or "other"
  local want_ver="$1"
  local list_json
  if ! list_json="$("$AGY_BIN" plugin list --json </dev/null 2>/dev/null)"; then
    printf 'none'
    return 0
  fi
  python3 -c '
import json, sys
want_ver = sys.argv[1]
try:
    items = json.loads(sys.argv[2])
except Exception:
    print("none")
    raise SystemExit(0)
if not isinstance(items, list):
    print("none")
    raise SystemExit(0)
for item in items:
    if isinstance(item, dict) and item.get("name") == "dev-skills":
        if want_ver and item.get("version") == want_ver and item.get("enabled") is True:
            print("current")
        else:
            print("other")
        raise SystemExit(0)
print("none")
' "$want_ver" "$list_json"
}

# Prints "present", "absent" or "unknown" (agy missing, list failed, or unparseable output)
gemini_plugin_presence() {
  local list_json
  if ! command -v "$AGY_BIN" >/dev/null 2>&1 || ! list_json="$("$AGY_BIN" plugin list --json </dev/null 2>/dev/null)"; then
    printf 'unknown'
    return 0
  fi
  python3 -c '
import json, sys
try:
    items = json.loads(sys.argv[1])
except Exception:
    print("unknown")
    raise SystemExit(0)
if not isinstance(items, list) or not all(isinstance(i, dict) and isinstance(i.get("name"), str) for i in items):
    print("unknown")
    raise SystemExit(0)
print("present" if any(isinstance(i, dict) and i.get("name") == "dev-skills" for i in items) else "absent")
' "$list_json"
}

TMP_DIR=""
SRC_TMP=""
PREV_CURRENT="" # the version this run moved `current` away from; put back if the run fails
SNAPSHOT_RUN_DIR=""
SNAPSHOT_DIR=""
SNAPSHOT_TAKEN=0
SNAPSHOT_SRCS=()
SNAPSHOT_DSTS=()

# shellcheck disable=SC2329
cleanup() {
  local rc=$? i src dst
  if [[ "$rc" -ne 0 && -n "$PREV_CURRENT" && -d "$DS_HOME/$PREV_CURRENT" ]]; then
    { ln -sfn "$PREV_CURRENT" "$DS_HOME/current.tmp" && mv -T "$DS_HOME/current.tmp" "$DS_HOME/current" \
      && printf 'note: the install failed; current is back on %s\n' "$PREV_CURRENT" >&2; } || true
  fi
  if [[ "$SNAPSHOT_TAKEN" -eq 1 && -d "$DS_HOME/backups" ]]; then
    for i in "${!SNAPSHOT_DSTS[@]}"; do
      src="${SNAPSHOT_SRCS[$i]}"
      dst="${SNAPSHOT_DSTS[$i]}"
      if [[ -f "$dst" && -f "$src" ]] && cmp -s -- "$dst" "$src"; then
        rm -f -- "$dst" || true
      fi
    done
    if [[ -n "$SNAPSHOT_RUN_DIR" && -d "$SNAPSHOT_RUN_DIR" ]]; then
      find "$SNAPSHOT_RUN_DIR" -depth -type d -empty -delete 2>/dev/null || true
    fi
    # leave no empty backups dir behind when this run made it and nothing stayed (e.g. refused uninstall, test G-f)
    rmdir "$DS_HOME/backups" 2>/dev/null || true
    if [[ -d "$DS_HOME/backups" ]]; then
      local chmod_ok=1
      find "$DS_HOME/backups/" -type d -exec chmod 700 {} + 2>/dev/null || chmod_ok=0
      find "$DS_HOME/backups/" -type f -exec chmod 600 {} + 2>/dev/null || chmod_ok=0
      if [[ "$chmod_ok" -eq 0 ]]; then
        printf 'warning: could not tighten permissions under %s\n' "$DS_HOME/backups" >&2
      fi
    fi
  fi
  if [[ -n "$TMP_DIR" && -d "$TMP_DIR" ]]; then
    rm -rf "$TMP_DIR"
  fi
  if [[ -n "$SRC_TMP" && -d "$SRC_TMP" ]]; then
    rm -rf "$SRC_TMP"
  fi
}
trap cleanup EXIT

snapshot_before() {
  local mode="$1" # "install" or "uninstall"
  local claude_on="$2" claude_dir="$3"
  local codex_on="$4" codex_dir="$5"
  local gemini_on="$6" gemini_home="$7"
  local suffix=""
  [[ "$mode" == "uninstall" ]] && suffix="-uninstall"
  local run_id
  run_id="$(date -u +%Y%m%dT%H%M%SZ)-$$${suffix}"
  SNAPSHOT_SRCS=()
  SNAPSHOT_DSTS=()
  SNAPSHOT_TAKEN=1 # tighten DS_HOME/backups modes on exit even if no file was copied (python helpers may write there)

  if ! mkdir -p -- "$DS_HOME/backups"; then
    err "backup could not be made ($DS_HOME/backups); nothing was changed"
    exit 1
  fi
  if ! SNAPSHOT_RUN_DIR="$(mktemp -d -- "$DS_HOME/backups/${run_id}-XXXXXX")"; then
    err "backup could not be made ($DS_HOME/backups/${run_id}-XXXXXX); nothing was changed"
    exit 1
  fi
  SNAPSHOT_DIR="$SNAPSHOT_RUN_DIR/before"

  local -a entries=()
  if [[ "$claude_on" -eq 1 && -n "$claude_dir" ]]; then
    entries+=("claude:$claude_dir/CLAUDE.md" "claude:$claude_dir/settings.json")
  fi
  if [[ "$codex_on" -eq 1 && -n "$codex_dir" ]]; then
    entries+=("codex:$codex_dir/AGENTS.md" "codex:$codex_dir/hooks.json" "codex:$codex_dir/config.toml")
  fi
  if [[ "$gemini_on" -eq 1 && -n "$gemini_home" ]]; then
    entries+=("gemini:$gemini_home/.gemini/GEMINI.md" "gemini:$gemini_home/.gemini/antigravity-cli/settings.json")
  fi

  local entry agent src name dst
  for entry in "${entries[@]}"; do
    agent="${entry%%:*}"
    src="${entry#*:}"
    if [[ ! -f "$src" ]]; then
      continue
    fi
    name="$(basename -- "$src")"
    dst="$SNAPSHOT_DIR/$agent/$name"
    if ! mkdir -p -- "$SNAPSHOT_DIR/$agent"; then
      err "backup could not be made ($SNAPSHOT_DIR/$agent); nothing was changed"
      exit 1
    fi
    if ! cp -- "$src" "$dst"; then
      err "backup could not be made ($src -> $dst); nothing was changed"
      exit 1
    fi
    SNAPSHOT_SRCS+=("$src")
    SNAPSHOT_DSTS+=("$dst")
  done
}

if [[ "$UNINSTALL" -eq 1 ]]; then
  INSTALL_JSON="$DS_HOME/install.json"
  if [[ ! -f "$INSTALL_JSON" ]]; then
    err "not installed by this installer"
    exit 2
  fi

  HOME_NORM="$(expand_path "$HOME")"
  if [[ "$PURGE" -eq 1 ]]; then
    if [[ "$DS_HOME" == "/" || "$DS_HOME" == "$HOME_NORM" ]]; then
      err "refusing to purge unsafe DS_HOME: $DS_HOME"
      exit 2
    fi
    STATE_NORM="$(expand_path "${XDG_STATE_HOME:-$HOME/.local/state}")"
    case "$STATE_NORM/" in
      "$DS_HOME"/*) err "refusing to purge DS_HOME that contains the state dir: $DS_HOME"; exit 2 ;;
    esac
    case "$HOME_NORM/" in
      "$DS_HOME"/*) err "refusing to purge DS_HOME that contains HOME: $DS_HOME"; exit 2 ;;
    esac
  fi

  INSTALL_META="$(python3 -c '
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as f:
        d = json.load(f)
except Exception as exc:
    sys.stderr.write(f"error: could not read {sys.argv[1]}: {exc}\n")
    raise SystemExit(2)
if not isinstance(d, dict):
    sys.stderr.write(f"error: invalid install.json: {sys.argv[1]}\n")
    raise SystemExit(2)
c = d.get("claude") if isinstance(d.get("claude"), dict) else None
x = d.get("codex") if isinstance(d.get("codex"), dict) else None
g = d.get("gemini") if isinstance(d.get("gemini"), dict) else None
print(d.get("version") or "")
print("1" if c is not None else "0")
print((c.get("settings") or sys.argv[2]) if c is not None else "")
print("1" if (c is not None and c.get("existed") is True) else "0")
print((c.get("original_backup") or "") if c is not None else "")
print((c.get("sha256_after") or "") if c is not None else "")
print("1" if (c is not None and c.get("drifted") is True) else "0")
print("1" if x is not None else "0")
print((x.get("hooks") or sys.argv[3]) if x is not None else "")
print("1" if (x is not None and x.get("existed") is True) else "0")
print((x.get("original_backup") or "") if x is not None else "")
print((x.get("sha256_after") or "") if x is not None else "")
print("1" if (x is not None and x.get("drifted") is True) else "0")
print("1" if g is not None else "0")
print((g.get("home") or "") if g is not None else "")
print("END")
' "$INSTALL_JSON" "$CLAUDE_CONFIG_DIR/settings.json" "$CODEX_HOME/hooks.json")"

  {
    IFS= read -r INSTALLED_VER
    IFS= read -r HAS_CLAUDE
    IFS= read -r SETTINGS_PATH
    IFS= read -r SETTINGS_EXISTED
    IFS= read -r ORIGINAL_BACKUP
    IFS= read -r SHA256_AFTER
    IFS= read -r DRIFTED
    IFS= read -r HAS_CODEX
    IFS= read -r CODEX_HOOKS_PATH
    IFS= read -r CODEX_HOOKS_EXISTED
    IFS= read -r CODEX_ORIGINAL_BACKUP
    IFS= read -r CODEX_SHA256_AFTER
    IFS= read -r CODEX_DRIFTED
    IFS= read -r HAS_GEMINI
    IFS= read -r GEMINI_HOME_REC
  } <<< "$INSTALL_META"

  # Refuse before any change when the Gemini plugin belongs to another HOME
  if [[ "$HAS_GEMINI" -eq 1 && -n "$GEMINI_HOME_REC" && "$GEMINI_HOME_REC" != "$HOME" ]]; then
    err "Gemini plugin was installed under HOME=$GEMINI_HOME_REC; rerun with that HOME"
    exit 1
  fi

  if [[ "$DRY_RUN" -eq 0 && "$YES" -eq 0 ]]; then
    if [[ ! -t 0 ]]; then
      err "non-interactive stdin: pass --yes"
      exit 2
    fi
    printf 'Uninstall dev-skills v%s from %s? [y/N] ' "$INSTALLED_VER" "$DS_HOME"
    read -r reply
    if [[ ! "$reply" =~ ^[Yy]$ ]]; then
      printf 'Aborted.\n' >&2
      exit 1
    fi
  fi

  # Take the managed instruction blocks out of the agents' instruction files (a no-op where none was added)
  remove_blocks() {
    local f rc=0 pair
    [[ -f "$DS_HOME/current/installer/blocks.py" ]] || return 0
    for pair in "$HAS_CLAUDE:$(dirname "$SETTINGS_PATH")/CLAUDE.md" "$HAS_CODEX:$(dirname "${CODEX_HOOKS_PATH:-/}")/AGENTS.md" "$HAS_GEMINI:$HOME/.gemini/GEMINI.md"; do
      [[ "${pair%%:*}" -eq 1 ]] || continue
      f="${pair#*:}"
      python3 "$DS_HOME/current/installer/blocks.py" remove --file "$f" "$@" || { printf 'warning: could not clean the dev-skills block in %s\n' "$f" >&2; rc=1; }
    done
    return "$rc"
  }
  # refuse before any change when a block cannot be removed cleanly (damaged markers)
  if ! remove_blocks --dry-run >/dev/null; then
    err "an instruction file has damaged dev-skills markers; fix it by hand, then rerun the uninstall"
    exit 1
  fi

  HASH_MATCHED=0
  MKT_STATE="none"
  if [[ "$HAS_CLAUDE" -eq 1 ]]; then
    if [[ -f "$SETTINGS_PATH" && -n "$SHA256_AFTER" && "$DRIFTED" != "1" ]]; then
      CURRENT_SHA="$(file_sha256 "$SETTINGS_PATH")"
      if [[ "$CURRENT_SHA" == "$SHA256_AFTER" ]]; then
        HASH_MATCHED=1
      fi
    fi
    MKT_STATE="$(marketplace_status "$SETTINGS_PATH" "$DS_HOME")"
  fi

  CODEX_HASH_MATCHED=0
  CODEX_MKT_STATE="none"
  CODEX_DIR=""
  if [[ "$HAS_CODEX" -eq 1 ]]; then
    if [[ -f "$CODEX_HOOKS_PATH" && -n "$CODEX_SHA256_AFTER" && "$CODEX_DRIFTED" != "1" ]]; then
      CODEX_CURRENT_SHA="$(file_sha256 "$CODEX_HOOKS_PATH")"
      if [[ "$CODEX_CURRENT_SHA" == "$CODEX_SHA256_AFTER" ]]; then
        CODEX_HASH_MATCHED=1
      fi
    fi
    CODEX_DIR="$(dirname "$CODEX_HOOKS_PATH")"
    CODEX_MKT_STATE="$(codex_marketplace_status "$CODEX_DIR/config.toml" "" "$DS_HOME")"
  fi

  if [[ "$DRY_RUN" -eq 1 ]]; then
    if [[ "$HAS_CLAUDE" -eq 1 ]]; then
      if command -v "$CLAUDE_BIN" >/dev/null 2>&1 && [[ "$MKT_STATE" == "ours" ]]; then
        printf 'would: uninstall plugin dev-skills@dev-skills and remove marketplace dev-skills via %s\n' "$CLAUDE_BIN"
      fi
      if [[ "$HASH_MATCHED" -eq 1 ]]; then
        if [[ "$SETTINGS_EXISTED" -eq 1 ]]; then
          printf 'would: restore %s byte-exact from %s\n' "$SETTINGS_PATH" "$ORIGINAL_BACKUP"
        else
          printf 'would: remove %s\n' "$SETTINGS_PATH"
        fi
      elif [[ -f "$SETTINGS_PATH" ]]; then
        printf 'would: remove managed hooks from %s (settings.json changed since install)\n' "$SETTINGS_PATH"
        if [[ -f "$DS_HOME/current/installer/merge.py" && -f "$DS_HOME/current/hooks/wiring.json" ]]; then
          python3 "$DS_HOME/current/installer/merge.py" \
            --target "$SETTINGS_PATH" \
            --template "$DS_HOME/current/hooks/wiring.json" \
            --section claude \
            --prefix "$DS_HOME/current" \
            --remove \
            --dry-run
        fi
      fi
    fi
    if [[ "$HAS_CODEX" -eq 1 ]]; then
      if command -v "$CODEX_BIN" >/dev/null 2>&1 && [[ "$CODEX_MKT_STATE" == "ours" ]]; then
        printf 'would: remove plugin dev-skills@dev-skills and marketplace dev-skills via %s\n' "$CODEX_BIN"
      fi
      if [[ "$CODEX_HASH_MATCHED" -eq 1 ]]; then
        if [[ "$CODEX_HOOKS_EXISTED" -eq 1 ]]; then
          printf 'would: restore %s byte-exact from %s\n' "$CODEX_HOOKS_PATH" "$CODEX_ORIGINAL_BACKUP"
        else
          printf 'would: remove %s\n' "$CODEX_HOOKS_PATH"
        fi
      elif [[ -f "$CODEX_HOOKS_PATH" ]]; then
        printf 'would: remove managed hooks from %s (hooks.json changed since install)\n' "$CODEX_HOOKS_PATH"
        if [[ -f "$DS_HOME/current/installer/merge.py" && -f "$DS_HOME/current/hooks/wiring.json" ]]; then
          python3 "$DS_HOME/current/installer/merge.py" \
            --target "$CODEX_HOOKS_PATH" \
            --template "$DS_HOME/current/hooks/wiring.json" \
            --section codex \
            --prefix "$DS_HOME/current" \
            --remove \
            --dry-run
        fi
      fi
    fi
    if [[ "$HAS_GEMINI" -eq 1 ]]; then
      case "$(gemini_plugin_presence)" in
        absent) ;;
        present) printf 'would: uninstall plugin dev-skills via %s\n' "$AGY_BIN" ;;
        *)
          err "cannot confirm the Gemini plugin state ($AGY_BIN missing or its plugin list failed); a real uninstall would refuse"
          exit 1
          ;;
      esac
    fi
    remove_blocks --dry-run || true
    if [[ "$REMOVE_CONFIG" -eq 1 ]]; then remove_config --dry-run; else printf 'would: keep your config and model pins in %s/dev-skills (--remove-config removes them)\n' "${XDG_CONFIG_HOME:-$HOME/.config}"; fi
    if [[ "$PURGE" -eq 1 ]]; then
      printf 'would: purge %s\n' "$DS_HOME"
    else
      printf 'would: remove %s/current, %s/v*, and %s/install.json (keeping %s/backups)\n' "$DS_HOME" "$DS_HOME" "$DS_HOME" "$DS_HOME"
    fi
    exit 0
  fi

  SNAP_CLAUDE_DIR=""
  [[ "$HAS_CLAUDE" -eq 1 ]] && SNAP_CLAUDE_DIR="$(dirname -- "$SETTINGS_PATH")"
  SNAP_CODEX_DIR=""
  [[ "$HAS_CODEX" -eq 1 ]] && SNAP_CODEX_DIR="$(dirname -- "$CODEX_HOOKS_PATH")"
  snapshot_before uninstall "$HAS_CLAUDE" "$SNAP_CLAUDE_DIR" "$HAS_CODEX" "$SNAP_CODEX_DIR" "$HAS_GEMINI" "${GEMINI_HOME_REC:-$HOME}"

  # Gemini first: if agy cannot confirm removal, stop before touching the other agents
  if [[ "$HAS_GEMINI" -eq 1 ]]; then
    case "$(gemini_plugin_presence)" in
      absent) ;;
      present)
        "$AGY_BIN" plugin uninstall dev-skills </dev/null >/dev/null 2>&1 || true
        if [[ "$(gemini_plugin_presence)" != "absent" ]]; then
          err "agy could not confirm the dev-skills plugin is removed; remove it yourself (agy plugin uninstall dev-skills) and rerun"
          exit 1
        fi
        ;;
      *)
        err "cannot confirm the Gemini plugin state ($AGY_BIN missing or its plugin list failed); fix agy or remove the plugin yourself, then rerun"
        exit 1
        ;;
    esac
  fi

  TS=""
  if [[ "$HAS_CLAUDE" -eq 1 ]]; then
    if command -v "$CLAUDE_BIN" >/dev/null 2>&1 && [[ "$MKT_STATE" == "ours" ]]; then
      CLAUDE_CONFIG_DIR="$(dirname "$SETTINGS_PATH")"
      export CLAUDE_CONFIG_DIR
      "$CLAUDE_BIN" plugin uninstall dev-skills@dev-skills >/dev/null 2>&1 || true
      "$CLAUDE_BIN" plugin marketplace remove dev-skills >/dev/null 2>&1 || true
    fi

    if [[ "$HASH_MATCHED" -eq 1 ]]; then
      if [[ "$SETTINGS_EXISTED" -eq 1 ]]; then
        if [[ -n "$ORIGINAL_BACKUP" && -f "$ORIGINAL_BACKUP" ]]; then
          cp "$ORIGINAL_BACKUP" "$SETTINGS_PATH"
        else
          err "original backup missing: $ORIGINAL_BACKUP"
          exit 1
        fi
      else
        rm -f "$SETTINGS_PATH"
      fi
    elif [[ -f "$SETTINGS_PATH" ]]; then
      TS="$(date -u +%Y%m%dT%H%M%SZ)-$$"
      python3 "$DS_HOME/current/installer/merge.py" \
        --target "$SETTINGS_PATH" \
        --template "$DS_HOME/current/hooks/wiring.json" \
        --section claude \
        --prefix "$DS_HOME/current" \
        --remove \
        --backup-dir "$DS_HOME/backups/${TS}-uninstall/claude"
      printf 'note: %s changed since install; removed only managed hooks\n' "$SETTINGS_PATH"
    fi
  fi

  if [[ "$HAS_CODEX" -eq 1 ]]; then
    if command -v "$CODEX_BIN" >/dev/null 2>&1 && [[ "$CODEX_MKT_STATE" == "ours" ]]; then
      CODEX_HOME="$CODEX_DIR"
      export CODEX_HOME
      "$CODEX_BIN" plugin remove dev-skills@dev-skills </dev/null >/dev/null 2>&1 || true
      "$CODEX_BIN" plugin marketplace remove dev-skills </dev/null >/dev/null 2>&1 || true
    fi

    if [[ "$CODEX_HASH_MATCHED" -eq 1 ]]; then
      if [[ "$CODEX_HOOKS_EXISTED" -eq 1 ]]; then
        if [[ -n "$CODEX_ORIGINAL_BACKUP" && -f "$CODEX_ORIGINAL_BACKUP" ]]; then
          cp "$CODEX_ORIGINAL_BACKUP" "$CODEX_HOOKS_PATH"
        else
          err "original backup missing: $CODEX_ORIGINAL_BACKUP"
          exit 1
        fi
      else
        rm -f "$CODEX_HOOKS_PATH"
      fi
    elif [[ -f "$CODEX_HOOKS_PATH" ]]; then
      TS="${TS:-$(date -u +%Y%m%dT%H%M%SZ)-$$}"
      python3 "$DS_HOME/current/installer/merge.py" \
        --target "$CODEX_HOOKS_PATH" \
        --template "$DS_HOME/current/hooks/wiring.json" \
        --section codex \
        --prefix "$DS_HOME/current" \
        --remove \
        --backup-dir "$DS_HOME/backups/${TS}-uninstall/codex"
      printf 'note: %s changed since install; removed only managed hooks\n' "$CODEX_HOOKS_PATH"
    fi
  fi

  remove_blocks || true
  if [[ "$REMOVE_CONFIG" -eq 1 ]]; then remove_config; fi

  if [[ "$PURGE" -eq 1 ]]; then
    rm -rf "$DS_HOME"
    printf 'uninstalled dev-skills v%s and purged %s\n' "$INSTALLED_VER" "$DS_HOME"
  else
    rm -f "$DS_HOME/current"
    for vdir in "$DS_HOME"/v*; do
      if [[ -d "$vdir" ]]; then
        rm -rf "$vdir"
      fi
    done
    rm -f "$DS_HOME/install.json"
    printf 'uninstalled dev-skills v%s from %s (kept %s/backups)\n' "$INSTALLED_VER" "$DS_HOME" "$DS_HOME"
  fi
  exit 0
fi

if [[ -z "${DS_REPO:-}" ]]; then
  err "DS_REPO is required (path to local repo containing .claude-plugin/plugin.json)"
  exit 2
fi

DS_REPO="$(expand_path "$DS_REPO")"
if [[ ! -d "$DS_REPO" ]]; then
  err "DS_REPO must be a local directory"
  exit 2
fi
# a git source is read from its committed tree below, so only a plain directory needs the working-tree file now
if [[ ! -e "$DS_REPO/.git" && ! -L "$DS_REPO/.git" && ! -f "$DS_REPO/.claude-plugin/plugin.json" ]]; then
  err "DS_REPO must contain .claude-plugin/plugin.json"
  exit 2
fi

if [[ -e "$DS_REPO/.git" || -L "$DS_REPO/.git" ]]; then
  verify_prereqs "git-repo"
fi

verify_prereqs "install"

# A git source is read from one resolved commit only: archive it, then use the archive for everything below,
# so the version, merge.py and the installed tree all come from the commit recorded in .ds-commit.
SOURCE_COMMIT=""
DS_REPO_LABEL="$DS_REPO"
if [[ -e "$DS_REPO/.git" || -L "$DS_REPO/.git" ]]; then
  export GIT_NO_REPLACE_OBJECTS=1 # a local refs/replace entry must not swap the archived tree
  if ! SOURCE_COMMIT="$(git -C "$DS_REPO" rev-parse --verify 'HEAD^{commit}' 2>/dev/null)" || [[ -z "$SOURCE_COMMIT" ]]; then
    err "cannot resolve HEAD in $DS_REPO"
    exit 2
  fi
  SRC_TMP="$(mktemp -d)"
  if ! git -C "$DS_REPO" archive --format=tar "$SOURCE_COMMIT" | tar -C "$SRC_TMP" -xf -; then
    err "cannot export commit ${SOURCE_COMMIT:0:12} from $DS_REPO"
    exit 1
  fi
  DS_REPO="$SRC_TMP"
fi
if [[ "$WITH" == *station-listener* ]]; then  # before any change: the listener makes worktrees from a real ai-dlc git checkout
  sl_repo="${STATION_LISTENER_REPO:-}"
  if [[ -z "$sl_repo" && -e "$DS_REPO_LABEL/.git" ]]; then sl_repo="$DS_REPO_LABEL"; fi
  if [[ -n "$sl_repo" ]]; then sl_repo="$(cd "$sl_repo" 2>/dev/null && pwd -P)" || sl_repo=""; fi
  if [[ ! -f "$DS_REPO/services/station-listener/station-listener.service" || ! -f "$DS_REPO/installer/stationlistener.py" ]]; then
    err "--with station-listener: this copy does not include the station listener (it is owner-only)"
    exit 2
  fi
  # a real checkout of this repo: the listener files are committed at HEAD and an origin remote exists (the listener fetches its base from it)
  sl_ok=1
  [[ -n "$sl_repo" ]] || sl_ok=0
  if [[ "$sl_ok" -eq 1 ]]; then
    for sl_f in services/station-listener/station_listener.py services/station-listener/station-listener.service installer/stationlistener.py; do
      git -C "$sl_repo" cat-file -e "HEAD:$sl_f" 2>/dev/null || sl_ok=0
    done
    git -C "$sl_repo" remote get-url origin >/dev/null 2>&1 || sl_ok=0
  fi
  if [[ "$sl_ok" -ne 1 ]]; then
    err "--with station-listener needs your ai-dlc git checkout with the listener committed and an origin remote (DS_REPO from a checkout, or STATION_LISTENER_REPO=<path>); '${STATION_LISTENER_REPO:-$DS_REPO_LABEL}' is not one"
    exit 2
  fi
  for sl_path in "$sl_repo" "$DS_HOME/current/services/station-listener/station_listener.py"; do  # both go unquoted into ExecStart
    if [[ ! "$sl_path" =~ ^/[A-Za-z0-9._/@+-]+$ ]]; then
      err "--with station-listener: the path '$sl_path' cannot go into a systemd ExecStart line unquoted; use a plain absolute path (letters, digits and . _ / @ + - only)"
      exit 2
    fi
  done
fi
if [[ ! -f "$DS_REPO/.claude-plugin/plugin.json" ]]; then
  err "the source has no .claude-plugin/plugin.json"
  exit 2
fi

# Scan gate: inside an agent session the source must have a fresh scan (and an owner ack for HIGH/CRITICAL).
# Read-only: this never writes the scan state. DS_AGENT_SESSION=1 can only turn the gate ON (tests); nothing turns it off.
in_agent_session() {
  [[ "${DS_AGENT_SESSION:-0}" == "1" || -n "${CLAUDECODE:-}" || -n "${CLAUDE_CODE_ENTRYPOINT:-}" || -n "${CODEX_THREAD_ID:-}" || -n "${CODEX_SANDBOX:-}" || -n "${GEMINI_CLI:-}" ]]
}
if [[ "$SWITCHING_TO_MINIMAL" -eq 1 ]] && in_agent_session; then
  if [[ "$DRY_RUN" -eq 1 ]]; then
    printf 'note: inside an agent session a real run would stop here: switching from %s to minimal removes guards, so run it in a plain terminal\n' "$REC_PROFILE"
  else
    err "switching from $REC_PROFILE to minimal removes guards; run it in a plain terminal"
    exit 1
  fi
fi
if in_agent_session; then
  # a git source is keyed to the exact commit that gets archived and installed, so a pull or a dirty tree cannot reuse an older scan
  # the key always carries the commit being installed, and comes from the source itself, never from an environment override;
  # a bootstrap clone (DS_SOURCE set) is keyed by the GitHub URL of its origin
  SCAN_SRC="${SOURCE_COMMIT:+file://$DS_REPO_LABEL@$SOURCE_COMMIT}"
  if [[ -n "$SOURCE_COMMIT" && -n "${DS_SOURCE:-}" ]]; then
    scan_origin="$(git -C "$DS_REPO_LABEL" remote get-url origin 2>/dev/null || true)"
    scan_slug=""
    case "$scan_origin" in
      https://github.com/*) scan_slug="${scan_origin#https://github.com/}" ;;
      git@github.com:*) scan_slug="${scan_origin#git@github.com:}" ;;
    esac
    scan_slug="${scan_slug%.git}"
    if [[ "$scan_slug" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]]; then
      SCAN_SRC="https://github.com/$scan_slug@$SOURCE_COMMIT"
    fi
  fi
  SCAN_SRC="${SCAN_SRC:-$DS_REPO_LABEL}"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    printf 'note: inside an agent session a real install stops unless %s has a scan and, for HIGH/CRITICAL, an owner ack\n' "$SCAN_SRC"
  else
    CHECK_GUARD="$DS_REPO/hooks/guard-skill-install.py"
    if [[ -f "$DS_HOME/current/hooks/guard-skill-install.py" ]]; then
      CHECK_GUARD="$DS_HOME/current/hooks/guard-skill-install.py"
    fi
    if [[ ! -f "$DS_REPO/hooks/guard-skill-install.py" ]] || [[ "$(python3 "$CHECK_GUARD" check "$SCAN_SRC" </dev/null)" != "scan-ok" ]]; then
      # prefer the installed guard so a new release does not judge its own scan;
      # a bootstrap clone is deleted on exit, so only a real local checkout counts
      GUARD_NOTE=""
      if [[ -f "$DS_HOME/current/hooks/guard-skill-install.py" ]]; then
        GUARD_PATH="$DS_HOME/current/hooks/guard-skill-install.py"
      elif [[ -z "${DS_SOURCE:-}" && -f "$DS_REPO_LABEL/hooks/guard-skill-install.py" ]]; then
        GUARD_PATH="$DS_REPO_LABEL/hooks/guard-skill-install.py"
      else
        GUARD_PATH="hooks/guard-skill-install.py"
        GUARD_NOTE="run these from a checkout of this repository"
      fi
      err "stopped at the scan gate: $SCAN_SRC has no fresh scan, or has HIGH/CRITICAL findings without an owner ack."
      {
        [[ -z "$GUARD_NOTE" ]] || printf 'note: %s\n' "$GUARD_NOTE"
        printf 'run: python3 %q scan %q\n' "$GUARD_PATH" "$SCAN_SRC"
        printf 'read the report and tell the owner; only after the owner says go in chat run: python3 %q ack %q\n' "$GUARD_PATH" "$SCAN_SRC"
        printf 'then rerun this install\n'
      } >&2
      exit 1
    fi
  fi
fi

VER="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["version"])' "$DS_REPO/.claude-plugin/plugin.json")"
if [[ -z "$VER" ]]; then
  err "could not read version from $DS_REPO/.claude-plugin/plugin.json"
  exit 2
fi
if [[ ! "$VER" =~ ^[0-9A-Za-z][0-9A-Za-z._+-]*$ || "$VER" == *".."* ]]; then
  err "invalid version '$VER' in $DS_REPO/.claude-plugin/plugin.json"
  exit 2
fi

if [[ "$UPGRADE" -eq 1 ]]; then
  if [[ ! -f "$DS_HOME/install.json" ]]; then
    err "nothing is installed in $DS_HOME; run the installer without --upgrade"
    exit 1
  fi
  OLD_VER="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("version", ""))' "$DS_HOME/install.json" 2>/dev/null || true)"
  if [[ -z "$OLD_VER" ]]; then
    err "install.json has no version; run --status"
    exit 1
  fi
  OLD_COMMIT=""
  [[ -f "$DS_HOME/v$OLD_VER/.ds-commit" ]] && OLD_COMMIT="$(cat "$DS_HOME/v$OLD_VER/.ds-commit")"
  UPGRADE_CMP="$(python3 -c '
import re, sys
def key(v):
    base, _, pre = v.split("+")[0].partition("-")
    nums = [int(p) if p.isdigit() else -1 for p in base.split(".")]
    ident = [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")] if pre else []
    return (nums, 0 if pre else 1, ident)  # a release sorts after its own prereleases; rc.2 < rc.10
a, b = key(sys.argv[1]), key(sys.argv[2])
print("same" if a == b else ("newer" if b > a else "older"))' "$OLD_VER" "$VER")"
  if [[ "$UPGRADE_CMP" == "older" ]]; then
    err "the source is v$VER, older than the installed v$OLD_VER; downgrades are not done here (uninstall, then install the older release)"
    exit 1
  fi
  if [[ "$UPGRADE_CMP" == "same" ]]; then
    if [[ -n "$SOURCE_COMMIT" && "$OLD_COMMIT" != "$SOURCE_COMMIT" ]]; then
      err "the source is v$VER like the installed one but from a different commit; bump the version to upgrade"
      exit 1
    fi
    if [[ "$PROFILE_GIVEN" -eq 1 && "$SWITCHING_MINIMAL" -eq 1 ]]; then
      printf 'switching profile %s -> %s (v%s)\n' "$REC_PROFILE" "$PROFILE" "$VER"
    else
      printf 'already up to date (v%s)\n' "$VER"
      exit 0
    fi
  fi
  printf 'upgrade v%s -> v%s\n' "$OLD_VER" "$VER"
  python3 "$DS_REPO/installer/manage.py" diffstat "$DS_HOME/v$OLD_VER" "$DS_REPO" || true
  if [[ "$DRY_RUN" -eq 0 && "$YES" -eq 0 ]]; then
    if [[ ! -t 0 ]]; then
      err "non-interactive stdin: pass --yes"
      exit 2
    fi
    printf 'Upgrade dev-skills from v%s to v%s in %s? [y/N] ' "$OLD_VER" "$VER" "$DS_HOME"
    read -r reply
    if [[ ! "$reply" =~ ^[Yy]$ ]]; then
      printf 'Aborted.\n' >&2
      exit 1
    fi
    YES=1
  fi
fi

SELECTED_AGENTS=""
ALSO_FOUND=""
if [[ "$AGENT_CLAUDE" -eq 1 ]]; then
  SELECTED_AGENTS="${SELECTED_AGENTS:+$SELECTED_AGENTS,}claude"
elif command -v "$CLAUDE_BIN" >/dev/null 2>&1; then
  ALSO_FOUND="${ALSO_FOUND:+$ALSO_FOUND,}claude"
fi
if [[ "$AGENT_CODEX" -eq 1 ]]; then
  SELECTED_AGENTS="${SELECTED_AGENTS:+$SELECTED_AGENTS,}codex"
elif command -v "$CODEX_BIN" >/dev/null 2>&1; then
  ALSO_FOUND="${ALSO_FOUND:+$ALSO_FOUND,}codex"
fi
if [[ "$AGENT_GEMINI" -eq 1 ]]; then
  SELECTED_AGENTS="${SELECTED_AGENTS:+$SELECTED_AGENTS,}gemini"
elif command -v "$AGY_BIN" >/dev/null 2>&1; then
  ALSO_FOUND="${ALSO_FOUND:+$ALSO_FOUND,}gemini"
fi
if [[ -n "$ALSO_FOUND" ]]; then
  printf 'agents: %s; also found: %s (add with --agents ...)\n' "$SELECTED_AGENTS" "$ALSO_FOUND"
else
  printf 'agents: %s\n' "$SELECTED_AGENTS"
fi
if [[ "$PROFILE" == "minimal" && $((AGENT_CLAUDE + AGENT_CODEX + AGENT_GEMINI)) -eq 1 ]]; then
  printf 'note: one provider selected: review is single-provider (weaker), not cross-provider; see install.sh --configure\n'
fi

VER_DIR="$DS_HOME/v$VER"
PREFIX="$DS_HOME/current"

# --with mcp:ai-delegator without a local checkout: the pinned npm package (sha512 checked, no install scripts).
# Fetched before any agent is touched, so a network or npm failure leaves nothing half done.
DELEGATOR_NPM_PATH=""
fetch_delegator() {
  local out rc=0
  out="$(python3 "$DS_REPO/installer/tools.py" install-delegator --dest "$DS_HOME/tools" "$@")" || rc=$?
  printf '%s\n' "$out"
  DELEGATOR_NPM_PATH="$(printf '%s\n' "$out" | sed -n 's/^path: //p')"
  return "$rc"
}

# --with third-party: Claude plugins from pinned commits (installer/third-party.json). Every pin needs a scan, and an owner ack for
# HIGH/CRITICAL findings, in any session; the scan state is only read. Gate and fetch run before any change; the plugin installs come later.
# --with aidlc-watch: the systemd user unit only (never started, no token); the owner runs set-token, enable and pair
aidlc_watch_wanted() { [[ "$WITH" == *aidlc-watch* ]]; }
# --with station-listener: the systemd user unit only (opt-in, never in a profile, never started, no token)
station_listener_wanted() { [[ "$WITH" == *station-listener* ]]; }
station_listener_install() {
  local repo="${sl_repo:-}"  # validated and made absolute before any change (see the check after the source export)
  if [[ ! -f "$DS_REPO/services/station-listener/station-listener.service" || -z "$repo" ]]; then
    err "--with station-listener: this copy does not include the station listener (it is owner-only), or no checkout was resolved"
    return 1
  fi
  python3 "$DS_REPO/installer/stationlistener.py" install --unit "$DS_REPO/services/station-listener/station-listener.service" \
    --script "$PREFIX/services/station-listener/station_listener.py" --repo "$repo" --dest-dir "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user" \
    --backup-dir "$DS_HOME/backups/$(date -u +%Y%m%dT%H%M%SZ)-$$-station-listener" "$@"
}
aidlc_watch_install() {
  python3 "$DS_REPO/installer/aidlcwatch.py" install --unit "$DS_REPO/services/aidlc-watch/aidlc-watch.service" \
    --script "$PREFIX/services/aidlc-watch/aidlc_watch.py" --dest-dir "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user" \
    --backup-dir "$DS_HOME/backups/$(date -u +%Y%m%dT%H%M%SZ)-$$-aidlc-watch" "$@"
}
third_party_wanted() { [[ "$WITH" == *third-party* && "$AGENT_CLAUDE" -eq 1 ]]; }
third_party_prepare() {
  local guard shown note=""
  guard="$DS_REPO/hooks/guard-skill-install.py"
  if [[ -z "${DS_SOURCE:-}" && -f "$DS_REPO_LABEL/hooks/guard-skill-install.py" ]]; then
    shown="$DS_REPO_LABEL/hooks/guard-skill-install.py"
  elif [[ -f "$DS_HOME/current/hooks/guard-skill-install.py" ]]; then
    shown="$DS_HOME/current/hooks/guard-skill-install.py"
  else
    shown="hooks/guard-skill-install.py"
    note="note: run these from a checkout of this repository"
  fi
  [[ -z "$note" ]] || printf '%s\n' "$note"
  python3 "$DS_REPO/installer/thirdparty.py" gate --pins "$DS_REPO/installer/$TP_PINS" --guard "$guard" --guard-shown "$shown" "$@" || return 1
  python3 "$DS_REPO/installer/thirdparty.py" fetch --pins "$DS_REPO/installer/$TP_PINS" --dest "$DS_HOME/third-party" "$@"
}
third_party_install() {
  CLAUDE_CONFIG_DIR="$CLAUDE_CONFIG_DIR" python3 "$DS_REPO/installer/thirdparty.py" install --pins "$DS_REPO/installer/$TP_PINS" --dest "$DS_HOME/third-party" --claude-bin "$CLAUDE_BIN" "$@"
}

# --profile station: the owner's masters from station/ replace the managed files (old ones backed up), then the re-login checklist
station_restore() {
  local agents=""
  [[ "$AGENT_CLAUDE" -eq 1 ]] && agents="claude"
  [[ "$AGENT_CODEX" -eq 1 ]] && agents="${agents:+$agents,}codex"
  [[ "$AGENT_GEMINI" -eq 1 ]] && agents="${agents:+$agents,}gemini"
  python3 "$DS_REPO/installer/station.py" restore --src "$DS_REPO/station" --repo "$DS_REPO" --agents "$agents" \
    --claude-dir "$CLAUDE_CONFIG_DIR" --claude-json "${CLAUDE_JSON_DIR:-$HOME}/.claude.json" --codex-dir "$CODEX_HOME" \
    --gemini-dir "$HOME/.gemini" --systemd-dir "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user" \
    --backup-dir "$DS_HOME/backups/$(date -u +%Y%m%dT%H%M%SZ)-station" "$@"
}

# masters free of secrets and all present, before anything is installed
station_check() {
  local agents=""
  [[ "$AGENT_CLAUDE" -eq 1 ]] && agents="claude"
  [[ "$AGENT_CODEX" -eq 1 ]] && agents="${agents:+$agents,}codex"
  [[ "$AGENT_GEMINI" -eq 1 ]] && agents="${agents:+$agents,}gemini"
  python3 "$DS_REPO/installer/station.py" check --src "$DS_REPO/station" --agents "$agents"
}

# --ci-starter DIR: the starter workflow into a project that has no workflows yet. Never overwrites or touches an existing one; uninstall leaves it (it is the user's file).
ci_starter_install() {
  local wf="$CI_STARTER/.github/workflows" f found=0
  for f in "$wf"/*.yml "$wf"/*.yaml; do # DIR is taken literally; an unmatched pattern stays literal and fails -e and -L
    if [[ -e "$f" || -L "$f" ]]; then found=1; fi
  done
  if [[ "$found" -eq 1 ]]; then
    printf 'ci-starter: %s already has workflows, nothing added\n' "$CI_STARTER"
  elif [[ -e "$wf/ci.yml" || -L "$wf/ci.yml" ]]; then
    printf 'ci-starter: %s/ci.yml exists, not overwritten\n' "$wf"
  elif [[ "${1:-}" == "--dry-run" ]]; then
    printf 'would: add %s/ci.yml (starter CI on GitHub-hosted runners; edit its test command)\n' "$wf"
  else
    if ! mkdir -p -- "$wf" || ! cp -- "$DS_REPO/installer/templates/ci-starter.yml" "$wf/ci.yml"; then
      err "ci-starter: could not write $wf/ci.yml"
      return 1
    fi
    printf 'ci-starter: added %s/ci.yml; edit its test command\n' "$wf"
  fi
}

# --with: MCP servers and deny permissions. Only missing entries are added, nothing is removed or overwritten, no key is written.
apply_wiring() {
  local agent f rc=0 bdir
  bdir="$DS_HOME/backups/$(date -u +%Y%m%dT%H%M%SZ)-$$-wiring"
  local -a common=(--with "$WITH")
  local deleg="$DELEGATOR_PATH"
  if [[ "$WITH" == *mcp:ai-delegator* && -z "$deleg" ]]; then
    deleg="$DELEGATOR_NPM_PATH" # fetched before any change (fetch_delegator)
    [[ -n "$deleg" ]] || deleg="$DS_HOME/tools/ai-delegator-pending" # the pre-check runs before the fetch; it only validates the other files
    [[ "$*" == *--dry-run* ]] && common+=(--trust-delegator)
  fi
  [[ -n "$deleg" ]] && common+=(--delegator-path "$deleg")
  [[ -n "$CI_MASTER_PATH" ]] && common+=(--ci-master-path "$CI_MASTER_PATH")
  if [[ "$WITH" == *mcp:* ]]; then
    for agent in claude codex gemini; do
      f=""
      if [[ "$agent" == "claude" && "$AGENT_CLAUDE" -eq 1 ]]; then f="${CLAUDE_JSON_DIR:-$HOME}/.claude.json"; fi
      if [[ "$agent" == "gemini" && "$AGENT_GEMINI" -eq 1 ]] && { [[ "${GEMINI_INSTALLED:-0}" -eq 1 || "${BLOCKS_PRECHECK:-0}" -eq 1 ]] || { [[ "$DRY_RUN" -eq 1 ]] && command -v "$AGY_BIN" >/dev/null 2>&1; }; }; then f="$HOME/.gemini/config/mcp_config.json"; fi
      if [[ "$agent" == "codex" && "$AGENT_CODEX" -eq 1 ]]; then f="codex"; fi
      [[ -n "$f" ]] || continue
      CODEX_HOME="$CODEX_HOME" CODEX_BIN="$CODEX_BIN" python3 "$DS_REPO/installer/mcp.py" wire --agent "$agent" --file "$f" "${common[@]}" --backup-dir "$bdir/$agent" "$@" || rc=1
    done
  fi
  if [[ "$WITH" == *permissions-deny* && "$AGENT_CLAUDE" -eq 1 ]]; then
    python3 "$DS_REPO/installer/mcp.py" deny --file "$CLAUDE_CONFIG_DIR/settings.json" --template "$DS_REPO/installer/templates/permissions-deny.json" --backup-dir "$bdir/claude" "$@" || rc=1
  fi
  return "$rc"
}

# --instructions: put (or refresh in place) the managed dev-skills block in each selected agent's instruction file
apply_blocks() {
  local agent f="" rc=0
  for agent in claude codex gemini; do
    f=""
    if [[ "$agent" == "claude" && "$AGENT_CLAUDE" -eq 1 ]]; then f="$CLAUDE_CONFIG_DIR/CLAUDE.md"; fi
    if [[ "$agent" == "codex" && "$AGENT_CODEX" -eq 1 ]]; then f="$CODEX_HOME/AGENTS.md"; fi
    if [[ "$agent" == "gemini" && "$AGENT_GEMINI" -eq 1 ]] && { [[ "${GEMINI_INSTALLED:-0}" -eq 1 || "${BLOCKS_PRECHECK:-0}" -eq 1 ]] || { [[ "$DRY_RUN" -eq 1 ]] && command -v "$AGY_BIN" >/dev/null 2>&1; }; }; then f="$HOME/.gemini/GEMINI.md"; fi
    [[ -n "$f" ]] || continue
    python3 "$DS_REPO/installer/blocks.py" apply --file "$f" --template "$DS_REPO/installer/templates/$agent.md" --ds "$PREFIX" "$@" || rc=1
  done
  return "$rc"
}

remove_selected_blocks() {
  local agent f="" rc=0 bpy="$PREFIX/installer/blocks.py"
  [[ -f "$bpy" ]] || bpy="$DS_REPO/installer/blocks.py"
  [[ -f "$bpy" ]] || return 0
  for agent in claude codex gemini; do
    f=""
    if [[ "$agent" == "claude" && "$AGENT_CLAUDE" -eq 1 ]]; then f="$CLAUDE_CONFIG_DIR/CLAUDE.md"; fi
    if [[ "$agent" == "codex" && "$AGENT_CODEX" -eq 1 ]]; then f="$CODEX_HOME/AGENTS.md"; fi
    if [[ "$agent" == "gemini" && "$AGENT_GEMINI" -eq 1 ]] && { [[ "${GEMINI_INSTALLED:-0}" -eq 1 || "${BLOCKS_PRECHECK:-0}" -eq 1 ]] || { [[ "$DRY_RUN" -eq 1 ]] && command -v "$AGY_BIN" >/dev/null 2>&1; }; }; then f="$HOME/.gemini/GEMINI.md"; fi
    [[ -n "$f" ]] || continue
    python3 "$bpy" remove --file "$f" "$@" || { printf 'warning: could not clean the dev-skills block in %s\n' "$f" >&2; rc=1; }
  done
  return "$rc"
}

if [[ "$DRY_RUN" -eq 0 && "$YES" -eq 0 ]]; then
  if [[ ! -t 0 ]]; then
    err "non-interactive stdin: pass --yes"
    exit 2
  fi
  printf 'Install dev-skills v%s to %s? [y/N] ' "$VER" "$DS_HOME"
  read -r reply
  if [[ ! "$reply" =~ ^[Yy]$ ]]; then
    printf 'Aborted.\n' >&2
    exit 1
  fi
fi

# the masters must be clean and complete before anything on the machine changes (tools, delegator, plugins)
if [[ "$PROFILE" == "station" ]]; then
  station_check || exit 1
fi

# --install-tools: install what is missing (node and the selected agents' CLIs) at pinned versions, checked against
# their published checksums; present tools are skipped. Never signs in. The helper comes from the verified source.
if [[ "$INSTALL_TOOLS" -eq 1 ]]; then
  tools_args=(install --agents "$AGENTS")
  if [[ "$DRY_RUN" -eq 1 ]]; then
    tools_args+=(--dry-run)
  fi
  if ! python3 "$DS_REPO/installer/tools.py" "${tools_args[@]}"; then
    err "tool install failed; nothing else was changed"
    exit 1
  fi
  case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) PATH="$HOME/.local/bin:$PATH" ;;
  esac
fi

if [[ "$AGENT_CLAUDE" -eq 1 && "$REPLACE_MARKETPLACE" -eq 0 && "$(marketplace_status "$CLAUDE_CONFIG_DIR/settings.json" "$DS_HOME")" == "conflict" ]]; then
  if [[ "$DRY_RUN" -eq 1 ]]; then
    printf 'would: stop, a dev-skills marketplace from another source is registered\n'
    exit 0
  fi
  err "a marketplace named dev-skills from another source is already registered; remove it yourself (claude plugin marketplace remove dev-skills) or rerun with --replace-marketplace"
  exit 1
fi

if [[ "$AGENT_CODEX" -eq 1 && "$REPLACE_MARKETPLACE" -eq 0 && "$(codex_marketplace_status "$CODEX_HOME/config.toml" "$VER_DIR" "$DS_HOME")" == "conflict" ]]; then
  if [[ "$DRY_RUN" -eq 1 ]]; then
    printf 'would: stop, a dev-skills codex marketplace from another source is registered\n'
    exit 0
  fi
  err "a codex marketplace named dev-skills from another source is already registered; remove it yourself (codex plugin marketplace remove dev-skills) or rerun with --replace-marketplace"
  exit 1
fi

# A rerun for a different CLAUDE_CONFIG_DIR or CODEX_HOME would mix two homes' backups in one install.json
if [[ -f "$DS_HOME/install.json" ]]; then
  NEW_CLAUDE_PATH=""
  NEW_CODEX_PATH=""
  NEW_GEMINI_HOME=""
  [[ "$AGENT_GEMINI" -eq 1 ]] && NEW_GEMINI_HOME="$HOME"
  [[ "$AGENT_CLAUDE" -eq 1 ]] && NEW_CLAUDE_PATH="$CLAUDE_CONFIG_DIR/settings.json"
  [[ "$AGENT_CODEX" -eq 1 ]] && NEW_CODEX_PATH="$CODEX_HOME/hooks.json"
  python3 -c '
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
want = {"claude": ("settings", sys.argv[2]), "codex": ("hooks", sys.argv[3]), "gemini": ("home", sys.argv[4])}
for agent, (key, new) in want.items():
    old = (d.get(agent) or {}).get(key)
    if old and new and old != new:
        sys.stderr.write("error: installed for %s %s; uninstall first or use the same directory\n" % (agent, old))
        raise SystemExit(1)
' "$DS_HOME/install.json" "$NEW_CLAUDE_PATH" "$NEW_CODEX_PATH" "$NEW_GEMINI_HOME" || exit 1
fi

PRE_SHA=""
if [[ "$AGENT_CLAUDE" -eq 1 && -f "$CLAUDE_CONFIG_DIR/settings.json" ]]; then
  PRE_SHA="$(file_sha256 "$CLAUDE_CONFIG_DIR/settings.json")"
fi

CODEX_PRE_SHA=""
if [[ "$AGENT_CODEX" -eq 1 && -f "$CODEX_HOME/hooks.json" ]]; then
  CODEX_PRE_SHA="$(file_sha256 "$CODEX_HOME/hooks.json")"
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
  printf 'would: copy %s to %s (if missing)\n' "$DS_REPO_LABEL" "$VER_DIR"
  printf 'would: point %s -> v%s\n' "$PREFIX" "$VER"
  if [[ "$AGENT_CLAUDE" -eq 1 ]]; then
    if command -v "$CLAUDE_BIN" >/dev/null 2>&1; then
      printf 'would: register marketplace and install dev-skills@dev-skills via %s\n' "$CLAUDE_BIN"
    else
      printf 'would: skip claude plugin install (%s not found)\n' "$CLAUDE_BIN"
    fi
    printf 'would: merge hooks into %s/settings.json (prefix %s)\n' "$CLAUDE_CONFIG_DIR" "$PREFIX"
    python3 "$DS_REPO/installer/merge.py" \
      --target "$CLAUDE_CONFIG_DIR/settings.json" \
      --template "$DS_REPO/hooks/wiring.json" \
      --section "$CLAUDE_SECTION" \
      --prefix "$PREFIX" \
      --dry-run
    printf 'would: verify installed hook scripts, guard-secrets.py, and claude plugin list\n'
    [[ "$MANAGER_WATCH" -eq 1 ]] && printf 'would: install manager-watch@dev-skills\n'
    if [[ "$SWITCHING_TO_MINIMAL" -eq 1 ]] && command -v "$CLAUDE_BIN" >/dev/null 2>&1; then
      mw_dry_out="$(CLAUDE_CONFIG_DIR="$CLAUDE_CONFIG_DIR" "$CLAUDE_BIN" plugin list 2>/dev/null || true)"
      if list_mentions "manager-watch@dev-skills" "$mw_dry_out"; then
        printf 'would: uninstall manager-watch@dev-skills\n'
      fi
    fi
  fi
  if [[ "$AGENT_CODEX" -eq 1 ]]; then
    if command -v "$CODEX_BIN" >/dev/null 2>&1; then
      printf 'would: register marketplace and add dev-skills@dev-skills via %s\n' "$CODEX_BIN"
    else
      printf 'would: skip codex plugin install (%s not found)\n' "$CODEX_BIN"
    fi
    printf 'would: merge hooks into %s/hooks.json (prefix %s)\n' "$CODEX_HOME" "$PREFIX"
    python3 "$DS_REPO/installer/merge.py" \
      --target "$CODEX_HOME/hooks.json" \
      --template "$DS_REPO/hooks/wiring.json" \
      --section "$CODEX_SECTION" \
      --prefix "$PREFIX" \
      --dry-run
    printf 'would: verify installed codex hook scripts, guard-secrets.py, and codex plugin list\n'
  fi
  if [[ "$AGENT_GEMINI" -eq 1 ]]; then
    if command -v "$AGY_BIN" >/dev/null 2>&1; then
      printf 'would: validate %s via %s plugin validate\n' "$VER_DIR" "$AGY_BIN"
      agy_status="none"
      if [[ -d "$HOME/.gemini" ]]; then
        agy_status="$(gemini_plugin_status "$VER")"
      fi
      if [[ "$agy_status" == "current" ]]; then
        printf 'would: skip gemini plugin install (already installed at v%s)\n' "$VER"
      else
        if [[ "$agy_status" == "other" ]]; then
          printf 'would: uninstall existing dev-skills plugin via %s plugin uninstall dev-skills\n' "$AGY_BIN"
        fi
        printf 'would: install %s via %s plugin install\n' "$VER_DIR" "$AGY_BIN"
      fi
      printf 'would: verify dev-skills v%s enabled via %s plugin list --json\n' "$VER" "$AGY_BIN"
    else
      printf 'would: skip gemini plugin install (%s not found)\n' "$AGY_BIN"
    fi
  fi
  if [[ "$INSTRUCTIONS" -eq 1 ]]; then
    printf 'would: add or refresh the dev-skills block in the instruction files:\n'
    apply_blocks --dry-run
  fi
  if [[ "$SWITCHING_TO_MINIMAL" -eq 1 ]]; then
    remove_selected_blocks --dry-run || true
  fi
  if [[ -n "$WITH" ]]; then
    printf 'would: wire (adds only what is missing):\n'
    if [[ "$WITH" == *mcp:ai-delegator* && -z "$DELEGATOR_PATH" ]]; then fetch_delegator --dry-run || exit 1; fi
    apply_wiring --dry-run || exit 1
  fi
  if [[ -n "$CI_STARTER" ]]; then ci_starter_install --dry-run; fi
  if third_party_wanted; then
    printf 'would: install the pinned third-party plugins (after their scans):\n'
    third_party_prepare --dry-run || exit 1
    third_party_install --dry-run || exit 1
  fi
  if aidlc_watch_wanted; then
    printf 'would: put the aidlc-watch unit in place (not started, no token):\n'
    aidlc_watch_install --dry-run || exit 1
  fi
  if station_listener_wanted; then
    printf 'would: put the station-listener unit in place (not started, no token):\n'
    station_listener_install --dry-run || exit 1
  fi
  if [[ "$PROFILE" == "station" ]]; then
    printf 'would: restore the station masters:\n'
    station_restore --dry-run || exit 1
  fi
  exit 0
fi

plugin_registered() {
  python3 -c 'import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    ok = d["extraKnownMarketplaces"]["dev-skills"]["source"]["path"] == sys.argv[2] and d["enabledPlugins"]["dev-skills@dev-skills"] is True
except Exception:
    ok = False
raise SystemExit(0 if ok else 1)' "$CLAUDE_CONFIG_DIR/settings.json" "$VER_DIR"
}

# damaged markers are found before anything is installed
if [[ "$INSTRUCTIONS" -eq 1 ]]; then
  BLOCKS_PRECHECK=1 apply_blocks --dry-run >/dev/null || exit 1
fi
if [[ -n "$WITH" ]]; then
  BLOCKS_PRECHECK=1 apply_wiring --dry-run >/dev/null || exit 1
fi
if [[ "$WITH" == *mcp:ai-delegator* && -z "$DELEGATOR_PATH" ]]; then
  fetch_delegator || exit 1
fi
if third_party_wanted; then
  third_party_prepare || exit 1
fi

snapshot_before install "$AGENT_CLAUDE" "$CLAUDE_CONFIG_DIR" "$AGENT_CODEX" "$CODEX_HOME" "$AGENT_GEMINI" "$HOME"

mkdir -p "$DS_HOME"

# A version dir is reused by version number only, so tie it to the commit it was copied from
if [[ -d "$VER_DIR" && -n "$SOURCE_COMMIT" ]]; then
  if [[ ! -f "$VER_DIR/.ds-commit" ]]; then
    err "v$VER is already installed without a recorded source commit; uninstall first, then reinstall"
    exit 1
  fi
  if [[ "$(cat "$VER_DIR/.ds-commit")" != "$SOURCE_COMMIT" ]]; then
    err "v$VER is already installed from commit $(cut -c1-12 "$VER_DIR/.ds-commit"), but the source is at ${SOURCE_COMMIT:0:12}; bump the version or uninstall first"
    exit 1
  fi
fi

if [[ ! -d "$VER_DIR" ]]; then
  TMP_DIR="$(mktemp -d "$DS_HOME/.tmp.XXXXXX")"
  tar --exclude=.git --exclude=.aidlc --exclude=.claude --exclude=__pycache__ -C "$DS_REPO" -cf - . | tar -C "$TMP_DIR" -xf -
  if [[ -n "$SOURCE_COMMIT" ]]; then
    printf '%s\n' "$SOURCE_COMMIT" > "$TMP_DIR/.ds-commit"
  fi
  python3 "$DS_REPO/installer/manage.py" treehash write "$TMP_DIR" >/dev/null
  mv "$TMP_DIR" "$VER_DIR"
  TMP_DIR=""
fi

if [[ ! -L "$PREFIX" || "$(readlink "$PREFIX")" != "v$VER" ]]; then
  if [[ -L "$PREFIX" ]]; then
    PREV_CURRENT="$(readlink "$PREFIX")"
  fi
  ln -sfn "v$VER" "$DS_HOME/current.tmp"
  mv -T "$DS_HOME/current.tmp" "$PREFIX"
fi

TS="$(date -u +%Y%m%dT%H%M%SZ)-$$" # pid keeps two runs in one second apart
SETTINGS_EXISTED=0
RUN_BACKUP=""
HOOK_COUNT=0
if [[ "$AGENT_CLAUDE" -eq 1 ]]; then
  if [[ -f "$CLAUDE_CONFIG_DIR/settings.json" ]]; then
    SETTINGS_EXISTED=1
    pending="$(python3 "$PREFIX/installer/merge.py" \
      --target "$CLAUDE_CONFIG_DIR/settings.json" \
      --template "$PREFIX/hooks/wiring.json" \
      --section "$CLAUDE_SECTION" --prefix "$PREFIX" --dry-run)"
    if [[ -n "$pending" ]] || { command -v "$CLAUDE_BIN" >/dev/null 2>&1 && ! plugin_registered; } || [[ ! -f "$DS_HOME/install.json" ]]; then
      mkdir -p "$DS_HOME/backups/$TS/claude"
      if [[ ! -e "$DS_HOME/backups/$TS/claude/settings.json" ]]; then
        cp -p "$CLAUDE_CONFIG_DIR/settings.json" "$DS_HOME/backups/$TS/claude/settings.json"
      fi
      RUN_BACKUP="$DS_HOME/backups/$TS/claude/settings.json"
    fi
  fi

  if command -v "$CLAUDE_BIN" >/dev/null 2>&1; then
    export CLAUDE_CONFIG_DIR
    # Skip when already registered at this version: claude rewrites settings.json key order on remove+add.
    if [[ "$SWITCHING_TO_MINIMAL" -eq 1 ]]; then
      mw_list_out="$("$CLAUDE_BIN" plugin list || true)"
      if list_mentions "manager-watch@dev-skills" "$mw_list_out"; then
        "$CLAUDE_BIN" plugin uninstall manager-watch@dev-skills || printf 'warning: could not uninstall manager-watch@dev-skills; run it yourself: claude plugin uninstall manager-watch@dev-skills\n' >&2
      fi
    fi
    mw_was_installed=0
    if plugin_registered; then
      printf 'claude plugin already installed at v%s\n' "$VER"
    else
      # `marketplace remove` also removes every plugin installed from it, manager-watch included: remember it and put it back
      # (a core-profile update on 2026-12-20 dropped the mod this way and no session reached the Telegram bot).
      mw_list_out="$("$CLAUDE_BIN" plugin list || true)"
      if list_mentions "manager-watch@dev-skills" "$mw_list_out"; then mw_was_installed=1; fi
      "$CLAUDE_BIN" plugin marketplace remove dev-skills >/dev/null 2>&1 || true
      "$CLAUDE_BIN" plugin marketplace add "$VER_DIR"
      "$CLAUDE_BIN" plugin install dev-skills@dev-skills
    fi
    if [[ "$MANAGER_WATCH" -eq 1 || "$mw_was_installed" -eq 1 ]]; then
      "$CLAUDE_BIN" plugin install manager-watch@dev-skills || printf 'warning: could not install manager-watch@dev-skills; run it yourself: claude plugin install manager-watch@dev-skills\n' >&2
    fi
  else
    printf 'warning: %s not found; skipping claude plugin install\n' "$CLAUDE_BIN" >&2
  fi

  python3 "$PREFIX/installer/merge.py" \
    --target "$CLAUDE_CONFIG_DIR/settings.json" \
    --template "$PREFIX/hooks/wiring.json" \
    --section "$CLAUDE_SECTION" \
    --prefix "$PREFIX" \
    --backup-dir "$DS_HOME/backups/$TS/claude"

  HOOK_COUNT="$(python3 -c '
import json, os, shlex, sys

settings_path, prefix = sys.argv[1], sys.argv[2]
with open(settings_path, encoding="utf-8") as f:
    data = json.load(f)

prefix_slash = prefix + "/"
count = 0
missing = []
for groups in data.get("hooks", {}).values():
    for group in groups:
        for hook in group.get("hooks", []):
            cmd = hook.get("command", "")
            if prefix_slash in cmd:
                count += 1
                tokens = shlex.split(cmd)
                matched = [t for t in tokens if t.startswith(prefix_slash)]
                if not matched:
                    missing.append(cmd)
                else:
                    for path in matched:
                        if not os.path.exists(path):
                            missing.append(path)

if missing:
    sys.stderr.write("missing hook script(s): " + ", ".join(missing) + "\n")
    raise SystemExit(1)
if count == 0:
    sys.stderr.write("no managed hooks found in " + settings_path + "\n")
    raise SystemExit(1)
print(count)
' "$CLAUDE_CONFIG_DIR/settings.json" "$PREFIX")"

  set +e
  printf '%s\n' '{"tool_name":"Bash","tool_input":{"command":"printenv"}}' | python3 "$PREFIX/hooks/guard-secrets.py" >/dev/null 2>&1
  GUARD_RC=$?
  set -e
  if [[ "$GUARD_RC" -ne 2 ]]; then
    err "guard-secrets.py verification failed (expected exit 2, got $GUARD_RC)"
    exit 1
  fi

  if command -v "$CLAUDE_BIN" >/dev/null 2>&1; then
    export CLAUDE_CONFIG_DIR
    claude_list_rc=0
    claude_list_out="$("$CLAUDE_BIN" plugin list)" || claude_list_rc=$?
    if [[ "$claude_list_rc" -ne 0 ]] || ! list_mentions_dev_skills "$claude_list_out"; then
      err "claude plugin list does not show dev-skills"
      exit 1
    fi
  fi
fi

CODEX_HOOKS_EXISTED=0
CODEX_RUN_BACKUP=""
CODEX_HOOK_COUNT=0
if [[ "$AGENT_CODEX" -eq 1 ]]; then
  if [[ -f "$CODEX_HOME/hooks.json" ]]; then
    CODEX_HOOKS_EXISTED=1
    codex_pending="$(python3 "$PREFIX/installer/merge.py" \
      --target "$CODEX_HOME/hooks.json" \
      --template "$PREFIX/hooks/wiring.json" \
      --section "$CODEX_SECTION" --prefix "$PREFIX" --dry-run)"
    if [[ -n "$codex_pending" || ! -f "$DS_HOME/install.json" ]]; then
      mkdir -p "$DS_HOME/backups/$TS/codex"
      if [[ ! -e "$DS_HOME/backups/$TS/codex/hooks.json" ]]; then
        cp -p "$CODEX_HOME/hooks.json" "$DS_HOME/backups/$TS/codex/hooks.json"
      fi
      CODEX_RUN_BACKUP="$DS_HOME/backups/$TS/codex/hooks.json"
    fi
  fi

  if command -v "$CODEX_BIN" >/dev/null 2>&1; then
    mkdir -p "$CODEX_HOME"
    export CODEX_HOME
    if codex_plugin_registered "$CODEX_HOME/config.toml" "$VER_DIR"; then
      printf 'codex plugin already installed at v%s\n' "$VER"
    else
      "$CODEX_BIN" plugin marketplace remove dev-skills </dev/null >/dev/null 2>&1 || true
      "$CODEX_BIN" plugin marketplace add "$VER_DIR" </dev/null
      "$CODEX_BIN" plugin add dev-skills@dev-skills </dev/null
    fi
  else
    printf 'warning: %s not found; skipping codex plugin install\n' "$CODEX_BIN" >&2
  fi

  python3 "$PREFIX/installer/merge.py" \
    --target "$CODEX_HOME/hooks.json" \
    --template "$PREFIX/hooks/wiring.json" \
    --section "$CODEX_SECTION" \
    --prefix "$PREFIX" \
    --backup-dir "$DS_HOME/backups/$TS/codex"

  CODEX_HOOK_COUNT="$(python3 -c '
import json, os, shlex, sys

hooks_path, prefix = sys.argv[1], sys.argv[2]
with open(hooks_path, encoding="utf-8") as f:
    data = json.load(f)

prefix_slash = prefix + "/"
count = 0
missing = []
for groups in data.get("hooks", {}).values():
    for group in groups:
        for hook in group.get("hooks", []):
            cmd = hook.get("command", "")
            if prefix_slash in cmd:
                count += 1
                tokens = shlex.split(cmd)
                matched = [t for t in tokens if t.startswith(prefix_slash)]
                if not matched:
                    missing.append(cmd)
                else:
                    for path in matched:
                        if not os.path.exists(path):
                            missing.append(path)

if missing:
    sys.stderr.write("missing codex hook script(s): " + ", ".join(missing) + "\n")
    raise SystemExit(1)
if count < 2:
    sys.stderr.write(f"expected at least 2 managed codex hooks in {hooks_path}, found {count}\n")
    raise SystemExit(1)
print(count)
' "$CODEX_HOME/hooks.json" "$PREFIX")"

  set +e
  printf '%s\n' '{"hook_event_name":"PreToolUse","tool_name":"Bash","cwd":"/tmp","tool_input":{"command":"printenv"}}' | python3 "$PREFIX/hooks/guard-secrets.py" >/dev/null 2>&1
  CODEX_GUARD_RC=$?
  set -e
  if [[ "$CODEX_GUARD_RC" -ne 2 ]]; then
    err "codex guard-secrets.py verification failed (expected exit 2, got $CODEX_GUARD_RC)"
    exit 1
  fi

  if command -v "$CODEX_BIN" >/dev/null 2>&1; then
    export CODEX_HOME
    codex_list_rc=0
    codex_list_out="$("$CODEX_BIN" plugin list </dev/null)" || codex_list_rc=$?
    if [[ "$codex_list_rc" -ne 0 ]] || ! list_mentions_dev_skills "$codex_list_out"; then
      err "codex plugin list does not show dev-skills"
      exit 1
    fi
  fi

  printf 'note: Codex asks you to trust new hooks: open Codex once and approve them (/hooks). Hook loading in a live Codex session is not verified by this installer.\n'
fi

GEMINI_INSTALLED=0
if [[ "$AGENT_GEMINI" -eq 1 ]]; then
  if command -v "$AGY_BIN" >/dev/null 2>&1; then
    set +e
    agy_validate_out="$("$AGY_BIN" plugin validate "$VER_DIR" </dev/null 2>&1)"
    agy_validate_rc=$?
    set -e
    if [[ -n "$agy_validate_out" ]]; then
      printf '%s\n' "$agy_validate_out"
    fi
    if [[ "$agy_validate_rc" -ne 0 ]]; then
      err "agy plugin validate failed (exit $agy_validate_rc)"
      exit 1
    fi

    agy_status="$(gemini_plugin_status "$VER")"
    if [[ "$agy_status" == "current" ]]; then
      printf 'gemini plugin already installed at v%s\n' "$VER"
    else
      if [[ "$agy_status" == "other" ]]; then
        "$AGY_BIN" plugin uninstall dev-skills </dev/null
      fi
      "$AGY_BIN" plugin install "$VER_DIR" </dev/null
    fi

    if [[ "$(gemini_plugin_status "$VER")" != "current" ]]; then
      err "agy plugin list does not show dev-skills v$VER enabled"
      exit 1
    fi

    GEMINI_INSTALLED=1
    printf 'note: Gemini has no hook support; the guard hooks do not run in Gemini sessions (documented gap).\n'
    printf 'note: agy reports rules/ and skills as loaded in validate output; loading in a live Gemini session is not verified by this installer.\n'
  else
    printf 'warning: %s not found; skipping gemini plugin install\n' "$AGY_BIN" >&2
  fi
fi

if [[ "$INSTRUCTIONS" -eq 1 ]]; then
  apply_blocks
fi
if [[ "$SWITCHING_TO_MINIMAL" -eq 1 ]]; then
  remove_selected_blocks || true
fi
if [[ -n "$WITH" ]]; then
  apply_wiring
fi
if third_party_wanted; then
  third_party_install
fi
if aidlc_watch_wanted; then
  aidlc_watch_install || exit 1
fi
if station_listener_wanted; then
  station_listener_install || exit 1
fi
if [[ -n "$CI_STARTER" ]]; then ci_starter_install || exit 1; fi
if [[ "$PROFILE" == "station" ]]; then
  station_restore || exit 1
fi

python3 -c '
import datetime, hashlib, json, os, sys, tempfile

(
    install_json_path,
    ver,
    profile,
    ds_repo,
    agent_claude,
    settings_path,
    existed_arg,
    run_backup,
    pre_sha,
    agent_codex,
    codex_hooks_path,
    codex_existed_arg,
    codex_run_backup,
    codex_pre_sha,
    gemini_installed,
) = sys.argv[1:16]

old_raw = None
old_data = None
if os.path.isfile(install_json_path):
    try:
        with open(install_json_path, encoding="utf-8") as f:
            old_raw = f.read()
        parsed = json.loads(old_raw)
        if isinstance(parsed, dict):
            old_data = parsed
    except Exception:
        old_data = None

claude_obj = None
if agent_claude == "1":
    with open(settings_path, "rb") as f:
        sha256_after = hashlib.sha256(f.read()).hexdigest()
    if old_data and isinstance(old_data.get("claude"), dict):
        old_claude = old_data["claude"]
        existed = bool(old_claude.get("existed", existed_arg == "1"))
        original_backup = old_claude.get("original_backup")
        # settings.json edited outside the installer since the last run: uninstall must not restore an old backup
        drifted = bool(old_claude.get("drifted")) or (old_claude.get("sha256_after") not in (None, pre_sha))
    else:
        existed = existed_arg == "1"
        original_backup = run_backup if (existed and run_backup) else None
        drifted = False
    claude_obj = {
        "settings": settings_path,
        "existed": existed,
        "original_backup": original_backup,
        "sha256_after": sha256_after,
        "drifted": drifted,
    }
elif old_data and isinstance(old_data.get("claude"), dict):
    claude_obj = old_data["claude"]

codex_obj = None
if agent_codex == "1":
    with open(codex_hooks_path, "rb") as f:
        codex_sha256_after = hashlib.sha256(f.read()).hexdigest()
    if old_data and isinstance(old_data.get("codex"), dict):
        old_codex = old_data["codex"]
        c_existed = bool(old_codex.get("existed", codex_existed_arg == "1"))
        c_original_backup = old_codex.get("original_backup")
        # hooks.json edited outside the installer since the last run: uninstall must not restore an old backup
        c_drifted = bool(old_codex.get("drifted")) or (old_codex.get("sha256_after") not in (None, codex_pre_sha))
    else:
        c_existed = codex_existed_arg == "1"
        c_original_backup = codex_run_backup if (c_existed and codex_run_backup) else None
        c_drifted = False
    codex_obj = {
        "hooks": codex_hooks_path,
        "existed": c_existed,
        "original_backup": c_original_backup,
        "sha256_after": codex_sha256_after,
        "drifted": c_drifted,
    }
elif old_data and isinstance(old_data.get("codex"), dict):
    codex_obj = old_data["codex"]

gemini_obj = None
if gemini_installed == "1":
    gemini_obj = {
        "version": ver,
        "plugin": "dev-skills",
        "home": os.environ.get("HOME", ""),
    }
elif old_data and isinstance(old_data.get("gemini"), dict):
    gemini_obj = old_data["gemini"]

agents_list = []
if claude_obj is not None:
    agents_list.append("claude")
if codex_obj is not None:
    agents_list.append("codex")
if gemini_obj is not None:
    agents_list.append("gemini")

payload = {
    "version": ver,
    "time": "",
    "profile": profile,
    "agents": agents_list,
    "source": ds_repo,
}
if claude_obj is not None:
    payload["claude"] = claude_obj
if codex_obj is not None:
    payload["codex"] = codex_obj
if gemini_obj is not None:
    payload["gemini"] = gemini_obj

old_time = old_data.get("time") if old_data else None
same_except_time = False
if old_data and old_time:
    old_cmp = dict(old_data)
    old_cmp["time"] = ""
    same_except_time = (old_cmp == payload)

if same_except_time:
    payload["time"] = old_time
else:
    payload["time"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

new_raw = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
if old_raw == new_raw:
    raise SystemExit(0)

parent = os.path.dirname(install_json_path)
fd, tmp_path = tempfile.mkstemp(dir=parent, prefix=".install.json.", suffix=".tmp")
try:
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(new_raw)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, install_json_path)
except BaseException:
    try:
        os.unlink(tmp_path)
    except OSError:
        pass
    raise
' "$DS_HOME/install.json" "$VER" "$PROFILE" "${DS_SOURCE:-$DS_REPO_LABEL}" "$AGENT_CLAUDE" "$CLAUDE_CONFIG_DIR/settings.json" "$SETTINGS_EXISTED" "$RUN_BACKUP" "$PRE_SHA" "$AGENT_CODEX" "$CODEX_HOME/hooks.json" "$CODEX_HOOKS_EXISTED" "$CODEX_RUN_BACKUP" "$CODEX_PRE_SHA" "$GEMINI_INSTALLED"

PREV_CURRENT="" # the install is complete: install.json now matches current, nothing to put back
TOTAL_HOOKS=$((HOOK_COUNT + CODEX_HOOK_COUNT))
printf 'installed dev-skills v%s (%s hooks, prefix %s)\n' "$VER" "$TOTAL_HOOKS" "$PREFIX"
if [[ "$PROFILE" == "station" ]]; then
  python3 "$DS_REPO/installer/station.py" checklist --agents "$(printf '%s' "${AGENTS}")"
fi
exit 0
