#!/usr/bin/env python3
"""Self-check for guard-ci-poll. Each case: (command, expected exit). Run: python3 hooks/test_guard_ci_poll.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys
G = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard-ci-poll.py")
CASES = [
    ("until gh pr view 5 --json state | grep -q MERGED; do sleep 30; done", 2),
    ("while true; do gh run view 123 --json status; sleep 20; done", 2),
    ("for i in 1 2 3; do gh pr checks 5; sleep 60; done", 2),
    ("while sleep 30; do /usr/bin/gh run list --limit 1; done", 2),
    ("gh pr status; for i in 1 2; do sleep 9; gh pr status; done", 2),
    ("until gh run watch 9; do sleep 5; done", 2),
    ("watch -n 30 gh pr checks 5", 2),
    ("while true; do \\\n gh pr checks 5; \\\n sleep 30; done", 2),
    ("bash -c 'until gh pr view 5; do sleep 3; done'", 2),
    ('echo "wait for CI" && sleep 5 && gh pr checks 5', 0),   # words, not a loop
    ('echo "until done"; sleep 5; gh pr view 5', 0),
    ("for f in a b; do echo $f; done; sleep 5; gh pr view 5", 0),  # unrelated loop, separate gh call
    ("# while waiting: sleep; gh pr view 5", 0),
    ("watch 'gh pr checks 5'", 2),
    ('watch -n 30 "gh pr checks 5"', 2),
    ("for f in a; do echo $f; done; sleep 5; gh pr view 5; for g in b; do echo $g; done", 0),
    ("while true; do for x in a; do echo $x; done; sleep 9; gh pr checks 5; done", 2),   # nested: sleep+gh in the outer body
    ("watch -n 5 ls", 0),
    ("gh pr view 5 --json state", 0),            # a single read is fine
    ("gh pr checks 5", 0),
    ("while true; do sleep 5; done", 0),         # sleep loop without gh
    ("for f in *.md; do gh issue view 1; done", 0),
    ("sleep 5 && gh pr view 5", 0),              # no loop
]
bad = 0
for cmd, want in CASES:
    r = subprocess.run([sys.executable, G], input=json.dumps({"tool_input": {"command": cmd}}), capture_output=True, text=True)
    if r.returncode != want or (want == 2 and "ccd_pr get_status" not in r.stderr) or (want == 0 and r.stderr): bad += 1; print("FAIL", want, r.returncode, cmd)
for raw in ("not json", "{}", '{"tool_input": null}', '{"tool_input": {"command": 5}}'):  # malformed input fails open
    if subprocess.run([sys.executable, G], input=raw, capture_output=True, text=True).returncode != 0: bad += 1; print("FAIL fail-open", raw)
print("guard-ci-poll: %d/%d ok" % (len(CASES) - bad, len(CASES))); sys.exit(1 if bad else 0)
