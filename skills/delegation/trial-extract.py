#!/usr/bin/env python3
"""trial-extract.py <delegate output> <final-message file> [provider model reasoning seconds]: writes the last agent_message to the second file, prints input+output tokens of the last turn.completed (nothing if absent). With the 4 extra args it also appends a CLI receipt row (same shape as hooks/delegation-log.py) to the delegation log: trial.sh runs the delegator inside a script, so the hook never sees it."""
import fcntl, json, os, sys, time
msg, tok = "", None
for l in open(sys.argv[1], errors="replace"):
    try: j = json.loads(l)
    except ValueError: continue
    if not isinstance(j, dict): continue
    it = j.get("item") if isinstance(j.get("item"), dict) else {}
    if it.get("type") == "agent_message" and isinstance(it.get("text"), str): msg = it["text"]
    if j.get("type") == "turn.completed" and isinstance(j.get("usage"), dict): tok = j["usage"].get("input_tokens", 0) + j["usage"].get("output_tokens", 0)
open(sys.argv[2], "w").write(msg)
if tok is not None: print(tok)
if len(sys.argv) == 7:
    db = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "model-guard", "delegations.jsonl")
    os.makedirs(os.path.dirname(db), exist_ok=True)
    row = {"time": time.time(), "kind": "cli", "id": None, "provider": sys.argv[3], "branch": None, "stage": "trial", "model": sys.argv[4], "reasoning": sys.argv[5],
           "status": "ran", "duration_seconds": float(sys.argv[6]), "out": sys.argv[1], "cwd": os.path.basename(os.getcwd()), "tokens": tok, "verdict": None}
    with open(db, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX); f.write(json.dumps(row) + "\n")
