#!/usr/bin/env python3
"""retro-reminder
PLAIN GOAL: After a pull request is merged, remind the assistant to run or ask for a retro according to config (stage 11).
BLOCKS WHEN: never; it only adds a reminder to the conversation after a `gh pr merge` that reported a merge.
IF IT FIRES: Run the retro after smoke if configured auto; otherwise ask and run only on yes.
See hooks/README.md for the full guide.
"""
import json, re, sys
import dsconfig
try:
    ev = json.load(sys.stdin); ti = ev.get("tool_input")
    c = ti.get("command") if isinstance(ti, dict) else ""
    out = json.dumps(ev.get("tool_response"))  # stdout, stderr and the rest, whatever shape the tool returned
except Exception: sys.exit(0)
if not isinstance(c, str) or not re.search(r"(?:^|[;&|({!'\"\n`]|\$\()\s*(?:\w+=\S+\s+)*(?:[\w./~-]*/)?gh\b[^\n;&|]*?\bpr\b[^\n;&|]*?\smerge(?=\s|$)", c): sys.exit(0)
if not re.search(r"\bmerged\b", out, re.I) or re.search(r"not mergeable|cannot be merged|failed|error", out, re.I): sys.exit(0)
action = ("run the retro yourself without asking" if dsconfig.get("retro") == "auto"
          else "ask the owner \"Run a retro?\"; run the retro skill only on a yes")
print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
    "retro-reminder: a pull request was just merged. At the end of this Feature (after the smoke on the deployed app), " + action + ". Do not start the next Feature unasked."}}))
