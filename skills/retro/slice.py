#!/usr/bin/env python3
"""Slice a session JSONL log to an inclusive ISO-8601 time window before redaction.

Usage: slice.py <log> <since> <until> <out>
Writes the same number of lines as <log>, blanking every line outside [<since>, <until>],
with no readable `timestamp`, or marked with `isCompactSummary`. Output mode is 0600.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys


def parse_ts(val):
    if not isinstance(val, str) or not val.strip():
        return None
    s = val.strip()
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def slice_text(text, since, until):
    out = []
    for ln in text.split("\n"):
        if ln.lstrip()[:1] != "{":
            out.append("")
            continue
        try:
            obj = json.loads(ln)
        except ValueError:
            out.append("")
            continue
        if not isinstance(obj, dict) or obj.get("isCompactSummary"):
            out.append("")
            continue
        ts = parse_ts(obj.get("timestamp"))
        out.append(ln if ts is not None and since <= ts <= until else "")
    return "\n".join(out)


def main(src, since_s, until_s, out):
    since = parse_ts(since_s)
    until = parse_ts(until_s)
    if since is None or until is None:
        sys.exit("slice: since and until must be valid ISO-8601 timestamps")
    if since > until:
        sys.exit("slice: since must not be after until")
    text = Path(src).read_text(encoding="utf-8", errors="replace")
    sliced = slice_text(text, since, until)
    if sliced.count("\n") != text.count("\n"):
        sys.exit("slice: line count changed")
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(sliced)


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
