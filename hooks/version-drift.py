#!/usr/bin/env python3
"""SessionStart check: is dev-skills at one version across Claude, Codex and Gemini?
Prints one line on drift; exit 0 always (SessionStart passes stdout to the agent only on 0).
Retro 2026-12-09: Codex and Gemini sat on 1.0.6 while Claude was on 1.0.13.
Every version found counts (all Claude scopes, every Codex cache folder: Codex keeps one after an upgrade, so two is itself a warning).
Run: python3 hooks/version-drift.py   Test: python3 hooks/test_version_drift.py"""
import glob, json, os, re, sys

H = os.environ.get("DRIFT_HOME") or os.path.expanduser("~")  # tests point this at a fake home

def claude():
    try: return {e["version"] for e in json.load(open(os.path.join(H, ".claude/plugins/installed_plugins.json")))["plugins"]["dev-skills@dev-skills"] if e.get("version")}
    except Exception: return set()

def codex():
    return {v for v in (os.path.basename(p) for p in glob.glob(os.path.join(H, ".codex/plugins/cache/dev-skills/dev-skills/*"))) if re.fullmatch(r"\d+(\.\d+)*", v)}

def gemini():
    try: return {json.load(open(os.path.join(H, ".gemini/config/plugins/dev-skills/.antigravity-plugin/plugin.json")))["version"]}
    except Exception: return set()

def main():
    got = {"claude": claude(), "codex": codex(), "gemini": gemini()}
    seen = {k: v for k, v in got.items() if v}  # a provider without dev-skills installed is not drift
    if len(set().union(*seen.values())) <= 1: return 0
    print("dev-skills version drift: " + ", ".join("%s %s" % (k, "/".join(sorted(v))) for k, v in seen.items()) + ". Update the older ones (release flow, last steps).")
    return 0

if __name__ == "__main__": sys.exit(main())
