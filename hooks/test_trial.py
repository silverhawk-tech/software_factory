#!/usr/bin/env python3
"""Self-check for skills/delegation/trial.sh with a fake delegator. Run: python3 hooks/test_trial.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import os, subprocess, sys, tempfile
root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
t = tempfile.mkdtemp()
fake = os.path.join(t, "fake"); open(fake, "w").write('#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = --out ] && o=$2; shift; done\necho \'{"item":{"type":"agent_message","text":"hi"}}\' > "$o"\necho \'{"type":"turn.completed","usage":{"input_tokens":40,"output_tokens":2}}\' >> "$o"\n'); os.chmod(fake, 0o755)
env = dict(os.environ, TRIAL_DELEGATOR=fake, XDG_STATE_HOME=os.path.join(t, "state"))
sh = lambda *a, cwd=root: subprocess.run(["bash", os.path.join(root, "skills/delegation/trial.sh"), *a], capture_output=True, text=True, env=env, cwd=cwd)
# a tiny repo with an old and a new skill file
repo = os.path.join(t, "r"); os.makedirs(os.path.join(repo, "case")); g = lambda *a: subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True)
g("init", "-q"); open(os.path.join(repo, "s.md"), "w").write("old\n"); g("add", "s.md"); g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a")
open(os.path.join(repo, "case/input.md"), "w").write("do it\n"); open(os.path.join(repo, "case/obligations.md"), "w").write("- obeys\n")
a = ["--provider", "codex", "--model", "m", "--reasoning", "medium"]
r = sh(*a, "s.md", "HEAD", "out", "case", cwd=repo); assert r.returncode == 2 and "identical" in r.stderr, r
open(os.path.join(repo, "s.md"), "w").write("new\n")
r = sh(*a, "s.md", "HEAD", "out", "case", cwd=repo); assert r.returncode == 0, r.stderr
sheet = open(os.path.join(repo, "out/scorer/score.md")).read(); mp = open(os.path.join(repo, "out/private/mapping")).read()
assert "- [ ] obeys" in sheet and "Tokens" not in sheet and "Minutes" not in sheet, sheet
assert open(os.path.join(repo, "out/private/metrics")).read().count("tokens=42 minutes=") == 2
assert sorted(l.split()[1] for l in mp.splitlines()) == ["A", "B"] and {l.split()[2] for l in mp.splitlines()} == {"old", "new"}, mp
assert open(os.path.join(repo, "out/private/case-A.prompt")).read().count("=== CASE ===") == 1
assert sh("--provider", "codex", cwd=repo).returncode == 2 and sh("--provider", "codex", "--model", cwd=repo).returncode == 2
open(os.path.join(t, "bad"), "w").write("#!/bin/sh\nexit 1\n"); os.chmod(os.path.join(t, "bad"), 0o755)
r = subprocess.run(["bash", os.path.join(root, "skills/delegation/trial.sh"), *a, "s.md", "HEAD", "out2", "case"], capture_output=True, text=True, env=dict(env, TRIAL_DELEGATOR=os.path.join(t, "bad")), cwd=repo)
assert r.returncode == 1 and "no score written" in r.stderr and not os.path.exists(os.path.join(repo, "out2/score.md.done")), r
files = sorted(os.path.relpath(os.path.join(d, f), os.path.join(repo, "out/scorer")) for d, _, fs in os.walk(os.path.join(repo, "out/scorer")) for f in fs)
assert files == ["case/A.txt", "case/B.txt", "case/input.md", "case/obligations.md", "score.md"], files  # the scorer's dir holds only these
assert "mapping" not in sheet and "private" not in sheet
assert sh(*a, "s.md", "HEAD", "out", "case", cwd=repo).returncode == 2  # a reused out-dir is refused
rows = [__import__("json").loads(l) for l in open(os.path.join(t, "state/model-guard/delegations.jsonl"))]
assert len(rows) == 2 and rows[0]["model"] == "m" and rows[0]["tokens"] == 42 and rows[0]["provider"] == "codex", rows
r = sh(*a, "--repeat", "3", "s.md", "HEAD", "outr", "case", cwd=repo); assert r.returncode == 0, r.stderr
assert open(os.path.join(repo, "outr/private/metrics")).read().count("tokens=42") == 6 and os.path.isdir(os.path.join(repo, "outr/scorer/case.r3")), r
assert sh(*a, "--repeat", "0", "s.md", "HEAD", "outz", "case", cwd=repo).returncode == 2
dec = lambda txt: (open(os.path.join(t, "runs"), "w").write(txt), subprocess.run([sys.executable, os.path.join(root, "skills/delegation/trial-decide.py"), os.path.join(t, "runs")], capture_output=True, text=True).stdout)[1]
assert "CLOSE: run 1 more" in dec("c 5 6\nc 5 5\n")                      # close, too few runs
assert "[1, 0, 1] median 1 -> new wins" in dec("c 5 6\nc 5 5\nc 5 6\n")  # close, decided on the aggregate with all runs shown
assert "old wins" in dec("c 8 5\nc 8 4\nc 8 5\n") and "new wins" in dec("c 4 8\n")  # a wide margin needs no repeat
assert "tie" in dec("c 5 5\nc 5 5\nc 5 5\n") and "INCONCLUSIVE" in dec("c 5 7\nc 5 7\nc 5 4\nc 5 4\n")  # no majority: not a win
assert sh(*a, "--repeat", "00", "s.md", "HEAD", "outy", "case", cwd=repo).returncode == 2
assert "INCONCLUSIVE" in dec("c 5 4\nc 5 5\nc 5 6\n") and "INCONCLUSIVE" in dec("c 5 3\nc 5 7\n")  # a zero median without a majority of zeros is not a tie
print("ok")
