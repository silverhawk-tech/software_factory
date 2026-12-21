#!/usr/bin/env python3
"""Self-check for retro-reminder: (command, tool response, should it remind?). Run: python3 hooks/test_retro_reminder.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys

GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "retro-reminder.py")
CASES = [
    ("gh pr merge 5 --squash", {"stdout": "✓ Squashed and merged pull request #5 (x)", "stderr": ""}, True),
    ("gh pr merge 5 --merge", "Merged pull request #5", True),                       # plain-text response
    ("cd x && gh pr merge 5 --squash", {"stdout": "✓ Squashed and merged pull request #5"}, True),
    ("gh pr merge 5 --squash", {"stderr": "X Pull request #5 is not mergeable"}, False),   # the merge did not happen
    ("gh pr merge 5 --squash", {"stderr": "GraphQL: error"}, False),
    ("gh pr view 5", {"stdout": "title: merged things"}, False),                    # not a merge command
    ('git commit -m "merged the work"', {"stdout": "merged"}, False),
    ("gh pr merge 5 --squash", None, False),                                        # no response: no reminder, no crash
]
failed = 0
for cmd, resp, want in CASES:
    p = subprocess.run([sys.executable, GUARD], input=json.dumps({"tool_input": {"command": cmd}, "tool_response": resp}), capture_output=True, text=True)
    got = p.returncode == 0 and "retro-reminder" in p.stdout
    ok = got == want
    failed += not ok
    print(("PASS" if ok else "FAIL"), "remind" if want else "quiet", "::", cmd[:50])
for bad in ({"tool_input": ["x"]}, {"tool_input": {"command": 7}}):  # odd input must never crash
    p = subprocess.run([sys.executable, GUARD], input=json.dumps(bad), capture_output=True, text=True)
    failed += p.returncode != 0
    print(("PASS" if p.returncode == 0 else "FAIL"), "odd input", bad)
sys.exit(1 if failed else 0)
