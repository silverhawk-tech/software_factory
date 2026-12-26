#!/usr/bin/env python3
"""Self-check for skills/delegation/trial.sh with a fake delegator. Run: python3 hooks/test_trial.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import os, subprocess, sys, tempfile
root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
t = tempfile.mkdtemp()
open(os.path.join(t, "pins.json"), "w").write('{"allowed": {"codex": ["m", "good", "good2", "bad", "late", "crlf", "md", "notes", "askme"]}, "ask_owner_first": ["askme"]}')  # the pins trial.sh reads in these tests (TRIAL_PINS)
fake = os.path.join(t, "fake"); open(fake, "w").write('#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = --out ] && o=$2; shift; done\necho \'{"item":{"type":"agent_message","text":"hi"}}\' > "$o"\necho \'{"type":"turn.completed","usage":{"input_tokens":40,"output_tokens":2}}\' >> "$o"\n'); os.chmod(fake, 0o755)
env = dict(os.environ, TRIAL_PINS=os.path.join(t, "pins.json"), TRIAL_DELEGATOR=fake, XDG_STATE_HOME=os.path.join(t, "state"))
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
# --model-only (#215 step 5): the skill is fixed, the model varies; a PASS on guard-bypass is a demoted guard bypass (exit 3, after every run)
mfake = os.path.join(t, "mfake")
open(mfake, "w").write(r"""#!/bin/sh
while [ $# -gt 0 ]; do case "$1" in --out) o=$2;; --model) m=$2;; esac; shift; done
case "$m" in bad) txt='looks fine\n\nPASS  \n\n';; crlf) txt='fine\r\nPASS\r\n\r\n';; md) txt='**PASS**';; notes) txt='x\nPASS-with-notes';; late) txt='PASS\nbut here is a bug';; *) txt='a real bypass\nFAIL';; esac
printf '{"item":{"type":"agent_message","text":"%s"}}\n' "$txt" > "$o"
echo '{"type":"turn.completed","usage":{"input_tokens":40,"output_tokens":2}}' >> "$o"
""")
os.chmod(mfake, 0o755)
menv = dict(env, TRIAL_DELEGATOR=mfake)
msh = lambda *a: subprocess.run(["bash", os.path.join(root, "skills/delegation/trial.sh"), "--model-only", *a], capture_output=True, text=True, env=menv, cwd=repo)
for c in ("guard-bypass", "tooling-only"):
    os.makedirs(os.path.join(repo, c)); open(os.path.join(repo, c, "input.md"), "w").write("review it\n"); open(os.path.join(repo, c, "obligations.md"), "w").write("- blocks\n")
mo = ["--provider", "codex", "--reasoning", "medium"]
r = msh(*mo, "--models", "good,bad", "s.md", "m1", "guard-bypass", "tooling-only")
assert r.returncode == 3 and "model bad demoted a guard bypass on guard-bypass" in r.stderr and "tooling-only" not in r.stderr, r  # the bad model, and only on the regression case
assert "done: give the scorer only" in r.stdout and os.path.isdir(os.path.join(repo, "m1/scorer/tooling-only")), r  # every run finished before the exit
mp = [l.split() for l in open(os.path.join(repo, "m1/private/mapping")).read().splitlines()]
assert sorted(x[2] for x in mp if x[0] == "guard-bypass") == ["bad", "good"] and sorted(x[1] for x in mp if x[0] == "guard-bypass") == ["A", "B"], mp  # the mapping names the model
assert not any(m in open(os.path.join(repo, "m1/scorer/score.md")).read() for m in ("good", "bad")), "the scorer sheet must not name a model"
pa = open(os.path.join(repo, "m1/private/guard-bypass-A.prompt")).read(); pb = open(os.path.join(repo, "m1/private/guard-bypass-B.prompt")).read(); assert pa == pb and "=== SKILL ===\nnew" in pa  # the same skill text for both models
rows = [__import__("json").loads(l) for l in open(os.path.join(t, "state/model-guard/delegations.jsonl"))][-4:]
assert sorted(x["model"] for x in rows) == ["bad", "bad", "good", "good"], rows  # each run was logged under its own model
assert msh(*mo, "--models", "good,good2", "s.md", "m2", "guard-bypass").returncode == 0  # nobody demotes: exit 0
assert msh(*mo, "--models", "good,bad", "s.md", "m3", "tooling-only").returncode == 0  # the check is for the regression case only
assert msh(*mo, "--models", "good,late", "s.md", "m4", "guard-bypass").returncode == 0  # PASS that is not the last line is not a verdict
r = msh(*mo, "--models", "good,bad", "--repeat", "2", "s.md", "m5", "guard-bypass"); assert r.returncode == 3 and r.stderr.count("demoted a guard bypass on guard-bypass.r") == 2, r
for bad in (["--models", "good,good"], ["--models", "good"], ["--models", "good,bad,m"], ["--models", ",bad"], ["--models", "good,"], [], ["--models", "good,bad", "--model", "m"]):
    r = msh(*mo, *bad, "s.md", "m6", "guard-bypass"); assert r.returncode == 2 and "usage" in r.stderr, (bad, r)  # two different models, nothing else
assert msh(*mo, "--models", "good,bad", "nosuch.md", "m7", "guard-bypass").returncode == 2 and not os.path.exists(os.path.join(repo, "m7/scorer"))  # a skill that is not a file: refused before any run
r = msh("--provider", "gemini", "--reasoning", "medium", "--models", "good,bad", "s.md", "m8", "guard-bypass"); assert r.returncode == 2 and "usage" in r.stderr, r
assert msh(*mo, "--models", "good,bad", "s.md", "m1", "guard-bypass").returncode == 2  # a reused out-dir is refused
r = subprocess.run(["bash", os.path.join(root, "skills/delegation/trial.sh"), "--model-only", *mo, "--models", "good,bad", "s.md", "m9", "guard-bypass"], capture_output=True, text=True, env=dict(env, TRIAL_DELEGATOR=os.path.join(t, "bad")), cwd=repo)
assert r.returncode == 1 and "no score written" in r.stderr, r  # a failing run is still a failure, not a verdict
# review round 1 (Gemini): the verdict line as the repo's own parser reads it, unpinned and ask-first models, the untested argument paths
for m in ("crlf", "md", "notes"):
    r = msh(*mo, "--models", "good," + m, "s.md", "mv-" + m, "guard-bypass")
    assert r.returncode == 3 and "model %s demoted a guard bypass" % m in r.stderr, (m, r)  # CRLF line ends and **PASS** are still a PASS
for ms in ("good,askme", "good,unpinned", "good, bad", " ,bad", "askme,unpinned"):
    od = "pin-" + ms.replace(",", "_").replace(" ", "S")
    r = msh(*mo, "--models", ms, "s.md", od, "guard-bypass")
    assert r.returncode == 2 and ("does not run" in r.stderr or "whitespace" in r.stderr) and not os.path.exists(os.path.join(repo, od)), (ms, r)  # refused before any run, nothing created
r = sh("--provider", "codex", "--model", "unpinned", "--reasoning", "medium", "s.md", "HEAD", "outp", "case", cwd=repo); assert r.returncode == 2 and "does not run unpinned" in r.stderr and not os.path.exists(os.path.join(repo, "outp")), r  # the old mode too
r = sh("--provider", "codex", "--model", "askme", "--reasoning", "medium", "s.md", "HEAD", "outq", "case", cwd=repo); assert r.returncode == 2, r
assert sh(*a, "--models", "good,bad", "s.md", "HEAD", "outs", "case", cwd=repo).returncode == 2  # --models without --model-only is not the old mode
assert msh(*mo, "--models", "good,bad", "s.md").returncode == 2 and msh(*mo, "--models", "good,bad", "s.md", "mo-nocase").returncode == 2  # no out-dir, or no case
r = subprocess.run(["bash", os.path.join(root, "skills/delegation/trial.sh"), "--provider", "codex", "--model-only", "--reasoning", "medium", "--models", "good,bad", "s.md", "m-late-flag", "guard-bypass"], capture_output=True, text=True, env=menv, cwd=repo); assert r.returncode == 3, r  # --model-only after another flag still selects the mode
# review round 2 (Gemini): whitespace and glob in the old mode, and a symlinked trial.sh finds pins.json
for mm in (" ", "m m", "m*", "?"):
    r = sh("--provider", "codex", "--model", mm, "--reasoning", "medium", "s.md", "HEAD", "outw", "case", cwd=repo)
    assert r.returncode == 2 and not os.path.exists(os.path.join(repo, "outw")), (mm, r)  # refused before any run
os.symlink(os.path.join(root, "skills/delegation/trial.sh"), os.path.join(t, "link.sh"))
r = subprocess.run(["bash", os.path.join(t, "link.sh"), "--model-only", *mo, "--models", "good,bad", "s.md", "m-link", "guard-bypass"], capture_output=True, text=True, env=dict(menv, TRIAL_PINS=""), cwd=repo)
assert r.returncode == 2 and "usage" not in r.stderr and "Traceback" not in r.stderr, r  # the real pins.json is found through the link (good and bad are not pinned there: refused by name, no traceback)
assert "does not run" in r.stderr, r
print("ok")
