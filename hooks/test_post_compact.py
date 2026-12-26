#!/usr/bin/env python3
"""Self-check for hooks/post-compact.sh inbox memory injection (issue 197)."""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "post-compact.sh")
SID = "11111111-2222-3333-4444-555555555555"
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print("PASS" if ok else "FAIL", name, "" if ok else f"want {want!r} got {got!r}")


home = tempfile.mkdtemp(prefix="pc-")
state = os.path.join(home, "state")
inbox_dir = os.path.join(state, "dev-skills", "inbox")
leads_dir = os.path.join(state, "dev-skills", "leads")
os.makedirs(inbox_dir, mode=0o700)
os.makedirs(leads_dir, mode=0o700)
ENV = dict(os.environ, HOME=home, XDG_STATE_HOME=state)


def run(stdin_text):
    return subprocess.run(["bash", HOOK], input=stdin_text, capture_output=True, text=True, env=ENV)


baseline = run(json.dumps({"session_id": SID}))
check("no inbox exits 0", baseline.returncode, 0)
check("no inbox matches empty stdin", run("").stdout, baseline.stdout)
check("bad stdin unchanged", (run("{broken").returncode, run("{broken").stdout), (0, baseline.stdout))
check("bad session_id unchanged", (run(json.dumps({"session_id": "../evil"})).returncode, run(json.dumps({"session_id": "../evil"})).stdout), (0, baseline.stdout))

# Memory printed and capped at 4096 bytes
mem_file = os.path.join(leads_dir, "alpha.md")
with open(mem_file, "wb") as fh:
    fh.write(b"A" * 5000)
inbox_file = os.path.join(inbox_dir, SID + ".json")
with open(inbox_file, "w", encoding="utf-8") as fh:
    json.dump({"version": 1, "session_id": SID, "project": "alpha", "memory": mem_file, "messages": []}, fh)

res = run(json.dumps({"session_id": SID}))
check("with inbox exits 0", res.returncode, 0)
check("prints project and manager line", "Project: alpha" in res.stdout and "manager for alpha" in res.stdout, True)
extra = res.stdout[len(baseline.stdout):]
check("memory capped at 4096 bytes", extra.count("A"), 4096)

# Memory path outside dev-skills/leads/ is not read
secret = os.path.join(home, "outside.md")
with open(secret, "w", encoding="utf-8") as fh:
    fh.write("SHOULD_NOT_APPEAR")
with open(inbox_file, "w", encoding="utf-8") as fh:
    json.dump({"version": 1, "session_id": SID, "project": "alpha", "memory": secret, "messages": []}, fh)
res_out = run(json.dumps({"session_id": SID}))
check("outside memory path not read", "SHOULD_NOT_APPEAR" in res_out.stdout, False)
check("outside path still prints project", "Project: alpha" in res_out.stdout, True)

# Symlink inside leads/ pointing outside is not read
sym = os.path.join(leads_dir, "sym.md")
os.symlink(secret, sym)
with open(inbox_file, "w", encoding="utf-8") as fh:
    json.dump({"version": 1, "session_id": SID, "project": "alpha", "memory": sym, "messages": []}, fh)
res_sym = run(json.dumps({"session_id": SID}))
check("symlink outside leads not read", "SHOULD_NOT_APPEAR" in res_sym.stdout, False)

# Path containing /dev-skills/leads/ as a substring outside state leads root is not read
fake_leads = os.path.join(home, "fake", "dev-skills", "leads")
os.makedirs(fake_leads, mode=0o700)
trap_mem = os.path.join(fake_leads, "trap.md")
with open(trap_mem, "w", encoding="utf-8") as fh:
    fh.write("SUBSTRING_TRAP")
with open(inbox_file, "w", encoding="utf-8") as fh:
    json.dump({"version": 1, "session_id": SID, "project": "alpha", "memory": trap_mem, "messages": []}, fh)
res_trap = run(json.dumps({"session_id": SID}))
check("substring leads path not read", "SUBSTRING_TRAP" in res_trap.stdout, False)

# Invalid project name (e.g. containing newline) prints nothing extra
for bad_project in ("alpha\nInjected", "alpha\n", "../alpha"):
    with open(inbox_file, "w", encoding="utf-8") as fh:
        json.dump({"version": 1, "session_id": SID, "project": bad_project, "memory": mem_file, "messages": []}, fh)
    res_bad = run(json.dumps({"session_id": SID}))
    check(f"bad project {bad_project!r} prints nothing extra", res_bad.stdout, baseline.stdout)

# Planted json.py and re.py in cwd must not be imported (-I)
evil_cwd = tempfile.mkdtemp(prefix="pc-cwd-")
for mod in ("json", "re"):
    with open(os.path.join(evil_cwd, f"{mod}.py"), "w", encoding="utf-8") as fh:
        fh.write(f"open({os.path.join(evil_cwd, f'marker_{mod}')!r}, 'w').write('hit')\n")
with open(inbox_file, "w", encoding="utf-8") as fh:
    json.dump({"version": 1, "session_id": SID, "project": "alpha", "memory": mem_file, "messages": []}, fh)
res_evil = subprocess.run(["bash", HOOK], input=json.dumps({"session_id": SID}), capture_output=True, text=True, env=ENV, cwd=evil_cwd)
check("planted json.py not imported", os.path.exists(os.path.join(evil_cwd, "marker_json")), False)
check("planted re.py not imported", os.path.exists(os.path.join(evil_cwd, "marker_re")), False)
check("hook still works with planted modules", "Project: alpha" in res_evil.stdout, True)

print("FAILED" if fails else "OK", fails)
sys.exit(1 if fails else 0)
