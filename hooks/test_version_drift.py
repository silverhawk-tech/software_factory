#!/usr/bin/env python3
"""1 = drift line printed, 0 = quiet (always exit 0). Self-check for version-drift.py with a fake home. Run: python3 hooks/test_version_drift.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys, tempfile

S = os.path.join(os.path.dirname(os.path.abspath(__file__)), "version-drift.py")
failed = 0

def home(claude=None, codex=(), gemini=None, claude2=None):
    h = tempfile.mkdtemp()
    if claude:
        os.makedirs(os.path.join(h, ".claude/plugins"))
        json.dump({"plugins": {"dev-skills@dev-skills": [{"version": claude}] + ([{"version": claude2}] if claude2 else [])}}, open(os.path.join(h, ".claude/plugins/installed_plugins.json"), "w"))
    for v in codex: os.makedirs(os.path.join(h, ".codex/plugins/cache/dev-skills/dev-skills", v))
    if gemini:
        os.makedirs(os.path.join(h, ".gemini/config/plugins/dev-skills/.antigravity-plugin"))
        json.dump({"version": gemini}, open(os.path.join(h, ".gemini/config/plugins/dev-skills/.antigravity-plugin/plugin.json"), "w"))
    return h

def check(name, h, want):
    global failed
    p = subprocess.run([sys.executable, S], capture_output=True, text=True, env=dict(os.environ, DRIFT_HOME=h))
    got = 1 if p.returncode == 0 and "drift" in p.stdout else 0 if p.returncode == 0 and not p.stdout else "exit %d" % p.returncode
    failed += got != want
    print("PASS" if got == want else "FAIL", name, "expected", want, "got", got)

check("all three equal: quiet", home("1.0.16", ["1.0.16"], "1.0.16"), 0)
check("codex and gemini behind: drift", home("1.0.16", ["1.0.15"], "1.0.15"), 1)
check("two codex cache folders: drift", home("1.0.10", ["1.0.9", "1.0.10"], "1.0.10"), 1)
check("claude scopes differ: drift", home("1.0.16", ["1.0.16"], "1.0.16", claude2="1.0.15"), 1)
check("gemini not installed: not drift", home("1.0.16", ["1.0.16"]), 0)
check("nothing installed: quiet", home(), 0)
sys.exit(1 if failed else 0)
