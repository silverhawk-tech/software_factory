#!/usr/bin/env bash
# Records the owner's PROD go (valid 6 h) so guard-prod.py lets PROD writes through. Call ONLY after the owner approved in chat.
[ -z "${1:-}" ] && { echo "usage: prod-go.sh \"what and exact counts the owner approved\""; exit 2; }
S="${XDG_STATE_HOME:-$HOME/.local/state}/model-guard"; mkdir -p "$S"
python3 -c "import json,sys,time;json.dump({'time':time.time(),'approved':sys.argv[1]},open(sys.argv[2],'w'))" "$1" "$S/prod-go.json"
echo "$(date '+%F %T') GO $1" >> "$S/prod-audit.log"; echo "recorded"
