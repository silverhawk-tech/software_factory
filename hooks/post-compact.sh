#!/usr/bin/env bash
# SessionStart (matcher: compact) hook: stdout is added to the model's context.
# {{DS}} in standing-orders.md is this tree's own root, so the paths are right wherever it is installed.
here="$(cd "$(dirname "$0")" && pwd)"
ds="$(dirname "$here")"
text="$(cat "$here/standing-orders.md")"
printf '%s\n' "${text//\{\{DS\}\}/"$ds"}"
python3 -I -c '
import json, os, re, sys
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
PROJECT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
try:
    raw = sys.stdin.read()
    data = json.loads(raw) if raw.strip() else None
except Exception:
    sys.exit(0)
if not isinstance(data, dict):
    sys.exit(0)
sid = data.get("session_id")
if not isinstance(sid, str) or not UUID_RE.fullmatch(sid):
    sys.exit(0)
xdg = os.environ.get("XDG_STATE_HOME")
base = os.path.abspath(os.path.expanduser(xdg)) if xdg else os.path.abspath(os.path.expanduser("~/.local/state"))
inbox = os.path.join(base, "dev-skills", "inbox", sid + ".json")
if not os.path.isfile(inbox):
    sys.exit(0)
try:
    with open(inbox, encoding="utf-8") as fh:
        doc = json.load(fh)
except Exception:
    sys.exit(0)
if not isinstance(doc, dict) or doc.get("version") != 1 or doc.get("session_id") != sid:
    sys.exit(0)
project = doc.get("project")
if not isinstance(project, str) or not PROJECT_RE.fullmatch(project):
    sys.exit(0)
print(f"\nProject: {project}\nThis session is the manager for {project}.")
mem = doc.get("memory")
if isinstance(mem, str) and mem:
    leads_root = os.path.realpath(os.path.join(base, "dev-skills", "leads"))
    real = os.path.realpath(mem)
    try:
        inside = os.path.commonpath([leads_root, real]) == leads_root and real != leads_root
    except ValueError:
        inside = False
    if inside and os.path.isfile(real):
        with open(real, "rb") as fh:
            chunk = fh.read(4096)
        if chunk:
            print(chunk.decode("utf-8", errors="replace"))
' 2>/dev/null || true
