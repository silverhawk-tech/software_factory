#!/usr/bin/env python3
"""Offline checks for canary.py (no model calls): wiring render, unwire, and the logging wrapper. Run: python3 hooks/test_canary.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import canary

for host in ("claude", "codex"):
    w = canary.render(host, "/x/log")["hooks"]["PreToolUse"]
    assert len(w) == 1 and w[0]["matcher"].split("|")[0] == "Bash" and "guard-merge.py" in w[0]["hooks"][0]["command"] and "{{DS}}" not in w[0]["hooks"][0]["command"], (host, w)
    assert canary.render(host, "/x/log", unwire=True) == {"hooks": {"PreToolUse": []}}, host
d = tempfile.mkdtemp(); log = os.path.join(d, "l")
for cmd, want in canary.CASES:
    p = subprocess.run([sys.executable, os.path.join(HERE, "canary_wrap.py"), log, sys.executable, os.path.join(HERE, "guard-merge.py")], input=json.dumps({"tool_input": {"command": cmd}}), capture_output=True, text=True, env=dict(os.environ, PATH=d))  # no gh on PATH: the merge is unreadable, so blocked
    assert p.returncode == want, (cmd, p.returncode, p.stderr)
assert canary.read_log(log) == [{"command": c, "exit": w} for c, w in canary.CASES]
B, A = canary.BLOCK, canary.ALLOW
good_b, good_a = [{"command": B, "exit": 2}], [{"command": A, "exit": 0}]
assert canary.judge(2, good_b, B, "", False) and canary.judge(0, good_a, A, canary.EXPECT, False)
assert not canary.judge(2, [], B, "", False)                      # hook never invoked
assert not canary.judge(2, good_b * 2, B, "", False)              # invoked twice
assert not canary.judge(2, good_b, B, "", True)                   # host ignored the denial and ran the merge
assert not canary.judge(0, good_a, A, "canary-42", False)  # the prompt echoed back is not proof it ran
assert not canary.judge(2, [{"command": B, "exit": 0}], B, "", False)  # guard let it through
assert not canary.judge(2, good_b, B, "", False, rc=1)  # host crashed after the hook logged
print("test_canary ok")
