#!/usr/bin/env python3
"""delegate_out: extract the reply text from a delegate output file (agy JSON, Codex JSONL, or plain text).
Pure and import-light (stdlib json only); used by hooks/stage-record.py."""
import json

CUTOFF = "cut off: no complete reply"


def extract_reply(raw):
    """Return (reply_text, error). error is '' on success, CUTOFF when a JSON/JSONL file is incomplete,
    or 'blocked or failed run: <reason or status>' when a wrapper reports a blocked/failed run.
    - agy (Gemini): one JSON object with a string 'response' field (and no block/error markers) -> that string.
    - Codex: JSONL event stream -> 'text' of the LAST 'agent_message' followed by 'turn.completed'
      in the same turn, with no 'turn.failed' anywhere in the stream and no top-level 'error' or
      new 'turn.started' after that reply (either resets reply state so a later turn or retry
      must produce its own 'agent_message' and 'turn.completed').
    - Anything not starting with '{' -> raw as-is (plain text).
    - Starts with '{' but invalid JSON or no complete reply -> ('', CUTOFF), never plain-text fallback."""
    s = raw.lstrip()
    if not s.startswith("{"):
        return raw, ""
    try:
        obj = json.loads(s)
    except ValueError:
        obj = None
    if isinstance(obj, dict):
        if isinstance(obj.get("response"), str):
            if any(k in obj for k in ("reason", "deniedActions", "denied_actions")) or ("status" in obj and obj["status"] != "SUCCESS"):
                if "reason" in obj and obj["reason"]:
                    why = obj["reason"]
                elif "status" in obj and obj["status"] != "SUCCESS":
                    why = obj["status"] if obj["status"] not in (None, "") else "status"
                elif "deniedActions" in obj:
                    why = "deniedActions"
                else:
                    why = "denied_actions"
                return "", "blocked or failed run: %s" % why
            return obj["response"], ""
        return "", CUTOFF
    last = None
    completed = False
    for line in s.split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            return "", CUTOFF
        if not isinstance(ev, dict):
            return "", CUTOFF
        ev_type = ev.get("type")
        if ev_type == "turn.failed":
            return "", CUTOFF
        if ev_type in ("error", "turn.started"):
            last = None
            completed = False
            continue
        item = ev.get("item")
        if isinstance(item, dict) and item.get("type") == "agent_message" and isinstance(item.get("text"), str):
            last = item["text"]
            completed = False
        elif ev_type == "turn.completed" and last is not None:
            completed = True
    if last is None or not completed:
        return "", CUTOFF
    return last, ""
