#!/usr/bin/env python3
"""canary_wrap LOG CMD...: run a guard as the host does, and append one JSON line to LOG (the proof it was invoked). Used only by canary.py."""
import json, subprocess, sys
raw = sys.stdin.read()
r = subprocess.run(sys.argv[2:], input=raw, text=True, capture_output=True)
try: cmd = json.loads(raw)["tool_input"]["command"]
except Exception: cmd = None
with open(sys.argv[1], "a") as f: f.write(json.dumps({"command": cmd, "exit": r.returncode}) + "\n")
sys.stdout.write(r.stdout); sys.stderr.write(r.stderr); sys.exit(r.returncode)
