#!/usr/bin/env bash
# Lists the live models, compares with pins.json, applies the model policy (model_policy.py), writes the stamp the model-guard hook requires.
# Usage: check-models.sh            -> check, print NEW models (if any), write stamp
#        check-models.sh --ack <id> -> record that the owner was told about <id> (moves it to known_not_adopted)
set -u
DIR="$(cd "$(dirname "$0")" && pwd)"; PINS="$DIR/pins.json"
DSCONFIG="$DIR/../../hooks/dsconfig.py"
if [ -f "$DSCONFIG" ]; then
  CFG_PINS="$(python3 "$DSCONFIG" get models 2>/dev/null || true)"
  if [ -n "$CFG_PINS" ] && [ -r "$CFG_PINS" ] && python3 -c 'import json,sys; p=json.load(open(sys.argv[1])); assert isinstance(p["allowed"],dict) and all(isinstance(v,list) for v in p["allowed"].values()) and isinstance(p["banned"],list) and isinstance(p["ask_owner_first"],list)' "$CFG_PINS" 2>/dev/null; then
    PINS="$CFG_PINS"
  fi
fi
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/model-guard"; mkdir -p "$STATE"
if [ "${1:-}" = "--ack" ] && [ -n "${2:-}" ]; then
  python3 - "$PINS" "$2" <<'P'
import json,sys
p,i=sys.argv[1],sys.argv[2]; d=json.load(open(p))
if i not in d["known_not_adopted"]: d["known_not_adopted"].append(i)
open(p+".tmp","w").write(json.dumps(d,indent=2)+"\n"); __import__("os").replace(p+".tmp",p); print("acknowledged",i)
P
  exit 0
fi
agy_ids="$(agy models 2>/dev/null | awk -F'\t' 'NF>=1 && $1 ~ /^[a-z0-9]/ {print $1}')"
codex_ids="$(ai-delegator models codex --cwd "$PWD" 2>/dev/null | grep -oE '"model": *"[^"]+"' | sed -E 's/.*"([^"]+)"$/\1/')"
[ -z "$codex_ids" ] && codex_ids="$(python3 -c "import json,os;d=json.load(open(os.path.expanduser('~/.codex/models_cache.json')));print('\n'.join(m.get('slug',m.get('id','')) for m in d.get('models',[])))" 2>/dev/null)"
LIVE="$(python3 -c 'import json,sys; print(json.dumps({"agy":[x for x in sys.argv[1].split("\n") if x.strip()],"codex":[x for x in sys.argv[2].split("\n") if x.strip()]}))' "$agy_ids" "$codex_ids")"
# Model policy (issue 136): newer versions of known families are added per tier, ids with no family reference only get a report.
MD=""; [ "$PINS" = "$DIR/pins.json" ] && MD="$DIR/models.md"
python3 "$DIR/model_policy.py" "$PINS" "$STATE/stamp.json" "$LIVE" "$MD" "$STATE/new-model-reports"
