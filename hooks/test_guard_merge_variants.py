#!/usr/bin/env python3
"""Generated variants of known block/allow commands for guard-merge (chaining, wrappers, flag order, quoting). Expected decisions are fixed here, not derived from the guard.
There is no `gh` on PATH, so any real merge is unreadable and must be blocked (exit 2). Run: python3 hooks/test_guard_merge_variants.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import itertools, json, os, subprocess, sys, tempfile
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import testcfg; CFG = testcfg.use_fixture_policy()
GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard-merge.py")
EMPTY = tempfile.mkdtemp()

FLAG = "--" + "admin"  # kept out of one literal so this file's own text is not a merge command
MERGES = ["gh pr merge 5 --squash", "gh pr merge --squash 5", "gh pr merge 5 -s", "gh pr merge 5 " + FLAG, "gh -R o/r pr merge 5 --squash", 'gh pr merge 5 --squash --body "x"']
WRAPS = ["{}", "true && {}", "echo x; {}", "({})", "( {} )", "false || {}", "{{ {}; }}", "! {}", "echo x | {}", "sleep 1 & {}",
         "if true; then {}; fi", "FOO=1 {}", "env {}", "nohup {} 2>/dev/null", "true\n{}", "x=1; ( {} )"]
HARMLESS = ["ls -la", "echo gh pr merge 5", "git commit -m 'run gh pr merge 5 later'", "true && echo done", "gh pr list", "gh pr view 5", "echo x; gh issue list"]
# regression seeds: forms that once slipped or are easy to get wrong; keep adding found cases here
SEEDS = [("true && gh pr merge 5 --squash", 2), ("echo x; gh pr merge 5 --squash", 2), ("(gh pr merge 5 --squash)", 2), ("true &&gh pr merge 5 --squash", 2), ("true;gh pr merge 5 --squash", 2)]

def exit_of(cmd):
    return subprocess.run([sys.executable, GUARD], input=json.dumps({"tool_input": {"command": cmd}}), capture_output=True, text=True, env=dict(os.environ, PATH=EMPTY, XDG_STATE_HOME=EMPTY)).returncode

def wrap(w, m): return w.replace("{{", "\0").replace("}}", "\1").replace("{}", m).replace("\0", "{").replace("\1", "}")

cases = [(wrap(w, m), 2) for m, w in itertools.product(MERGES, WRAPS)] + [(h, 0) for h in HARMLESS] + SEEDS
bad = [(c, want, got) for c, want in cases if (got := exit_of(c)) != want]
for c, want, got in bad: print("FAIL: %r expected %d got %d" % (c, want, got))
print("%d variants, %d failed" % (len(cases), len(bad))); sys.exit(1 if bad else 0)
