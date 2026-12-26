#!/usr/bin/env python3
"""Self-check for sdlc-judge: a real git repo and remote, a fake `gh`, a fake transcript. Run: python3 hooks/test_sdlc_judge.py"""
import atexit, datetime, json, os, re, shutil, subprocess, sys, tempfile, time
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import testcfg; CFG = testcfg.use_fixture_policy()
J = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdlc-judge.py")
T = tempfile.mkdtemp(prefix="sdlc-judge-")
atexit.register(shutil.rmtree, T, True)  # each run leaves git repos (~600 inodes) behind otherwise: 346 of them filled /tmp on 2026-12-17
BIN, STATE, WORK, PR = os.path.join(T, "bin"), os.path.join(T, "state"), os.path.join(T, "work"), os.path.join(T, "pr.json")
os.makedirs(BIN)
GH_STUB = '#!/bin/sh\nif [ "$2" = list ]; then [ "$3" = --head ] && [ "$4" = "$(git branch --show-current)" ] || { echo 0; exit 0; }; grep -q \'"state": "OPEN"\' "%s" 2>/dev/null && echo 1 || echo 0; exit 0; fi\n[ -f "%s" ] || { echo "no pull requests found for branch" >&2; exit 1; }\ncat "%s"\n' % (PR, PR, PR)
with open(os.path.join(BIN, "gh"), "w") as f: f.write(GH_STUB)
os.chmod(os.path.join(BIN, "gh"), 0o755)
def git(*a, cwd=WORK): return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()
git("init", "-q", "--bare", "-b", "main", os.path.join(T, "origin.git"), cwd=T)
git("clone", "-q", os.path.join(T, "origin.git"), WORK, cwd=T)
for k, v in (("user.email", "t@t"), ("user.name", "t"), ("commit.gpgsign", "false")): git("config", k, v)
open(os.path.join(WORK, "a.txt"), "w").write("1\n"); git("add", "."); git("commit", "-qm", "one"); git("push", "-q", "origin", "HEAD:main")
git("checkout", "-qb", "feat/x"); git("push", "-qu", "origin", "feat/x")
ENV = dict(os.environ, PATH=BIN + os.pathsep + os.environ["PATH"], XDG_STATE_HOME=STATE, SDLC_JUDGE_CLAUDE_PID="1", SDLC_JUDGE_DEBUG="1")

def transcript(rows):
    p = os.path.join(T, "t.jsonl")
    with open(p, "w") as f:
        for r in rows: f.write(json.dumps(r) + "\n")
    return p
def tool(name, inp): return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}}
PROMPT = {"type": "user", "message": {"content": "go"}}
def pr(state="OPEN", base="main", checks=(("ci", "SUCCESS"),), repo="dev-skills", head="feat/x"):
    json.dump({"number": 5, "state": state, "isDraft": False, "baseRefName": base, "headRefName": head, "headRefOid": git("rev-parse", "HEAD"),
               "url": "https://github.com/o/%s/pull/5" % repo,
               "statusCheckRollup": [{"name": n, "conclusion": c, "status": "COMPLETED" if c else "IN_PROGRESS"} for n, c in checks]}, open(PR, "w"))
def records(repo="dev-skills", **stages):
    os.makedirs(os.path.join(STATE, "model-guard"), exist_ok=True)
    json.dump({"%s#%s" % (repo, git("rev-parse", "HEAD")): {k: {"by": "x"} for k in stages}}, open(os.path.join(STATE, "model-guard", "stage-records.json"), "w"))
def run(rows=(PROMPT,), cwd=WORK, sid="s1", env=None):
    h = {"session_id": sid, "cwd": cwd, "transcript_path": transcript(list(rows)), "hook_event_name": "Stop"}
    return subprocess.run([sys.executable, J], input=json.dumps(h), capture_output=True, text=True, env=env or ENV)

bad, n, SEEN = 0, 0, set()
AUD = os.path.join(STATE, "model-guard", "sdlc-judge-audit.jsonl")
def last_row():
    try: l = json.loads(open(AUD).read().splitlines()[-1])
    except Exception: return None
    return l["row"] + ("." + l["step"] if l.get("step") else "")
def check(label, r, want, text="", row=None):
    global bad, n
    n += 1
    if row: SEEN.add(row.split(".")[0])
    if r.returncode != want or text not in r.stderr or (row and last_row() != row): bad += 1; print("FAIL", label, r.returncode, r.stderr.strip()[:200], "| row", last_row(), "want", row)

def expect(label, ok):
    global bad, n
    n += 1
    if not ok: bad += 1; print("FAIL", label)
# not a git folder, a base branch, malformed input: allowed
check("not git", run(cwd=T), 0)
git("checkout", "-q", "main"); open(os.path.join(WORK, "a.txt"), "a").write("x\n")
check("base branch", run(), 0)
git("checkout", "-q", "a.txt"); git("checkout", "-q", "feat/x")

check("malformed", subprocess.run([sys.executable, J], input="nope", capture_output=True, text=True, env=ENV), 0)

# uncommitted, then unpushed (the 2026-12-03 example-app miss)
open(os.path.join(WORK, "a.txt"), "a").write("2\n")
check("dirty", run(sid="d"), 2, "uncommitted", row="R32.dirty")
git("commit", "-qam", "two")
check("unpushed", run(sid="u"), 2, "not pushed", row="R32.unpushed")
job = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "shell-snapshots"])
check("job running", run(sid="u2", env=dict(ENV, SDLC_JUDGE_CLAUDE_PID=str(os.getpid()))), 0, row="R33.job_running")
job.kill(); job.wait()
check("job ended", run(sid="u3", env=dict(ENV, SDLC_JUDGE_CLAUDE_PID=str(os.getpid()))), 2, "not pushed")
check("AskUserQuestion is answered in-turn, not a wait", run([PROMPT, tool("AskUserQuestion", {"questions": []})], sid="u4"), 2, "not pushed")
check("wrap_up ask", run([PROMPT, tool("mcp__ccd_turn__wrap_up", {"recap": "r", "ask": "Go?"})], sid="u5"), 0, row="R33.waiting_owner")
check("wrap_up recap only", run([PROMPT, tool("mcp__ccd_turn__wrap_up", {"recap": "r"})], sid="u6"), 2, "not pushed")
check("question then new prompt", run([tool("mcp__ccd_turn__wrap_up", {"ask": "x"}), PROMPT], sid="u7"), 2, "not pushed")
for i in range(3): run(sid="loop")
check("4th same block lets it stop", run(sid="loop"), 0)
check("a folder the session only read (cd, git status, git log) is not its Feature", run([PROMPT, tool("Bash", {"command": "cd %s && git status && git log -1" % WORK}), tool("Bash", {"command": "git -C '%s' log -1" % WORK})], cwd=T, sid="f"), 0)
check("a folder the session committed in is its Feature", run([PROMPT, tool("Bash", {"command": "cd %s && git commit -qm x" % WORK})], cwd=T, sid="f1"), 2, "not pushed")
check("git -C folder with a push counts", run([PROMPT, tool("Bash", {"command": "git -C '%s' push" % WORK})], cwd=T, sid="f2"), 2, "not pushed")
check("a later call in a folder reached by an earlier cd counts when it writes", run([PROMPT, tool("Bash", {"command": "cd %s" % WORK}), tool("Bash", {"command": "git add -A"})], cwd=T, sid="f3"), 2, "not pushed")
WAKE = tool("mcp__ccd_session__start_session", {"initiation": "user_asked", "prompt": "x", "wake_when_done": True})
check("waiting on a session started with wake_when_done is a legitimate stop", run([PROMPT, WAKE], cwd=WORK, sid="w1"), 0, row="R33.waiting_session")
EVT = {"type": "user", "message": {"content": "<side-sessions-event>session done</side-sessions-event>"}}
check("once it has reported, the Feature goes on", run([PROMPT, WAKE, EVT], cwd=WORK, sid="w2"), 2, "not pushed")
check("a session started without wake_when_done is not waited on", run([PROMPT, tool("mcp__ccd_session__start_session", {"initiation": "user_asked", "prompt": "x"})], cwd=WORK, sid="w3"), 2, "not pushed")
# round 4: what counts as a write, and what does not
OTHER = tempfile.mkdtemp(dir=T)
check("a quoted => or -> is not a redirect", run([PROMPT, tool("Bash", {"command": "cd %s && rg \"=>\" src && git log -> x" % WORK})], cwd=OTHER, sid="h1"), 0)
check("a redirect to /tmp writes in /tmp, not in the repo it ran from", run([PROMPT, tool("Bash", {"command": "cd %s && git log > /tmp/sdlc-x.txt" % WORK})], cwd=OTHER, sid="h2"), 0)
check("a (subshell) cd does not move the session", run([PROMPT, tool("Bash", {"command": "(cd %s && git status)" % WORK}), tool("Bash", {"command": "git commit -qm x"})], cwd=OTHER, sid="h3"), 0)
check("cd - returns to the previous folder", run([PROMPT, tool("Bash", {"command": "cd %s" % WORK}), tool("Bash", {"command": "cd %s" % OTHER}), tool("Bash", {"command": "cd -"}), tool("Bash", {"command": "git commit -qm x"})], cwd=OTHER, sid="h4"), 2, "not pushed")
check("git -c k=v commit counts", run([PROMPT, tool("Bash", {"command": "cd %s && git -c commit.gpgsign=false commit -qm x" % WORK})], cwd=OTHER, sid="h5"), 2, "not pushed")
check("git -C with a relative path resolves against the cd", run([PROMPT, tool("Bash", {"command": "cd %s" % os.path.dirname(WORK)}), tool("Bash", {"command": "git -C work push"})], cwd=OTHER, sid="h6"), 2, "not pushed")
check("a redirect into the repo counts", run([PROMPT, tool("Bash", {"command": "echo hi > %s/new.txt" % WORK})], cwd=OTHER, sid="h7"), 2, "not pushed")
QUOTE = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "zz", "content": "if '<side-sessions-event>' in text"}]}}
check("a tool result quoting the event tag does not end the wait", run([PROMPT, WAKE, QUOTE], cwd=WORK, sid="w4"), 0, row="R33.waiting_session")
check("two waiting sessions: one report leaves the other waited on", run([PROMPT, WAKE, WAKE, EVT], cwd=WORK, sid="w5"), 0, row="R33.waiting_session")
check("two waiting sessions, both reported", run([PROMPT, WAKE, WAKE, EVT, EVT], cwd=WORK, sid="w6"), 2, "not pushed")
WAKE_ID = tool("mcp__ccd_session__start_session", {"wake_when_done": True, "initiation": "user_asked", "prompt": "x"}); WAKE_ID["message"]["content"][0]["id"] = "ss1"
FAILED = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "ss1", "is_error": True, "content": "refused"}]}}
check("a start_session that failed is not waited on", run([PROMPT, WAKE_ID, FAILED], cwd=WORK, sid="w7"), 2, "not pushed")
check("a session the manager stopped is not waited on", run([PROMPT, WAKE, tool("mcp__ccd_session_mgmt__stop_session", {"session_id": "local_x"})], cwd=WORK, sid="w8"), 2, "not pushed")
check("a file edit in the folder counts", run([PROMPT, tool("Edit", {"file_path": os.path.join(WORK, "a.txt")})], cwd=T, sid="f4"), 2, "not pushed")
check("the session's own cwd counts without any command", run([PROMPT], cwd=WORK, sid="f5"), 2, "not pushed")

# pushed: PR states
git("push", "-q")
check("no PR", run(sid="p0"), 2, "no PR", row="R32.no_pr")
pr(checks=(("ci", "FAILURE"),)); check("red CI", run(sid="p1"), 2, "CI is red", row="R32.ci_red")
pr(checks=(("ci", None),)); check("CI running, first stop", run(sid="p2"), 2, "monitor", row="R07"); check("CI running, second stop", run(sid="p2"), 0)
pr(); check("green, no records", run(sid="p3"), 2, "review and qa", row="R32.missing_record")
records(review=1, qa=1); check("dev PR all green", run(sid="p4"), 2, "merge it yourself", row="R21.merge")
pr(repo="example-app", checks=(("gates", "SUCCESS"), ("ci-required", "SUCCESS"))); records(repo="example-app", review=1, qa=1)
check("release, not asked", run(sid="p5"), 2, "stage-record.py ask", row="R22.ask")
records(repo="example-app", review=1, qa=1, asked=1); check("release, asked", run(sid="p6"), 0, row="R22.asked")
records(repo="example-app", review=1, qa=1, asked=1, owner=1); check("release, approved", run(sid="p7"), 2, "approved by the owner", row="R22.approved")
# release_head: only release/* into main is a release PR; an everyday PR into main stays a development PR
pr(repo="HeadRel", head="release/v1.2.0"); records(repo="HeadRel", review=1, qa=1)
check("release_head: a release/ PR, not asked", run(sid="p7a"), 2, "stage-record.py ask", row="R22.ask")
pr(repo="HeadRel", head="feat/x"); records(repo="HeadRel", review=1, qa=1)
check("release_head: an everyday PR into main is a development PR", run(sid="p7b"), 2, "merge it yourself", row="R21.merge")
pr(state="MERGED"); check("merged", run(sid="p8"), 0, row="R33.closed")
check("merged and clean wins over waiting on another session (done, so the watch can end)", run([PROMPT, tool("mcp__ccd_session__start_session", {"wake_when_done": True, "prompt": "x"})], sid="p9"), 0, row="R33.closed")
# found by the Gemini review (2026-12-04)
pr(); records(review=1, qa=1); d = json.load(open(PR)); d["isDraft"] = True; json.dump(d, open(PR, "w")); check("draft", run(sid="r1"), 2, "draft", row="R32.draft")
pr(checks=()); d = json.load(open(PR)); d["isDraft"] = True; json.dump(d, open(PR, "w")); check("draft with no checks yet", run(sid="r1b"), 2, "draft")
check("attachment prompt ends the old question", run([tool("mcp__ccd_turn__wrap_up", {"ask": "x"}), {"type": "user", "message": {"content": [{"type": "text", "text": "see"}]}}], sid="r1c"), 2, "draft")
pr(repo="example-app", base="develop"); records(repo="example-app", review=1, qa=1); check("required check missing", run(sid="r2"), 2, "required check", row="R32.missing_check")
os.remove(PR); open(os.path.join(BIN, "gh"), "w").write("#!/bin/sh\necho 'HTTP 502' >&2; exit 1\n"); check("gh broken: fail open", run(sid="r3"), 0, row="R32.gh_unreachable")
open(os.path.join(WORK, "a.txt"), "a").write("dirty\n"); check("gh broken, dirty tree: local check still blocks", run(sid="r3b"), 2, "uncommitted"); git("checkout", "-q", "--", ".")
open(os.path.join(BIN, "gh"), "w").write(GH_STUB)
git("checkout", "-qb", "feat/y"); git("push", "-q", "origin", "feat/y"); pr(); git("commit", "-q", "--allow-empty", "-m", "three")
check("no upstream, HEAD past the PR head", run(sid="r4"), 2, "not pushed")
# ---- every wave-1 judge row (the approved table, 2026-12-04) ----
def tool_id(name, inp, i, ago=0):
    r = tool(name, inp); r["message"]["content"][0]["id"] = i
    r["timestamp"] = datetime.datetime.fromtimestamp(time.time() - ago, datetime.timezone.utc).isoformat(); return r
def notice(i, out, status="completed"):
    return {"type": "user", "message": {"content": "<task-notification>\n<task-id>x</task-id>\n<tool-use-id>%s</tool-use-id>\n<output-file>%s</output-file>\n<status>%s</status>\n</task-notification>" % (i, out, status)}}
def cli(facts=None, rows=(PROMPT,), branch=None):
    a = [sys.executable, J, "--check", "--cwd", WORK, "--session", "c1", "--transcript", transcript(list(rows))] + (["--facts", json.dumps(facts)] if facts else []) + (["--branch", branch] if branch else [])
    p = subprocess.run(a, capture_output=True, text=True, env=ENV)
    try: return json.loads(p.stdout)
    except ValueError: print("cli failed:", p.stderr[-300:]); raise
def setup_green(branch="feat/g2", files=("src.txt",)):  # a pushed branch with an open PR, green CI, review and QA recorded
    git("checkout", "-q", "-B", branch, "main")
    for f in files:
        os.makedirs(os.path.dirname(os.path.join(WORK, f)) or WORK, exist_ok=True); open(os.path.join(WORK, f), "w").write(branch + "\n")
    git("add", "."); git("commit", "-qm", "work"); git("push", "-qf", "-u", "origin", branch); pr(); records(review=1, qa=1)
OUT = os.path.join(T, "delegate.out")
CMD = "codex exec -o %s 'task' </dev/null" % OUT
def delegate(ago, mtime_ago=None, size=5):
    if os.path.exists(OUT): os.remove(OUT)
    if mtime_ago is not None:
        open(OUT, "w").write("x" * size); os.utime(OUT, (time.time() - mtime_ago, time.time() - mtime_ago))
    return [PROMPT, tool_id("Bash", {"command": CMD, "run_in_background": True}, "d1", ago)]

setup_green()
check("R21 baseline", run(sid="n0"), 2, "merge it yourself", row="R21.merge")

# feature_watch registration, sub_session R21, delegate heredoc/command-position
setup_green("feat/reg"); pr(state="MERGED")
FW_ON = tool("mcp__manager-watch__feature_watch", {"action": "on", "branch": "feat/reg", "cwd": WORK})
FW_OFF = tool("mcp__manager-watch__feature_watch", {"action": "off"})
oth = os.path.join(T, "other-reg"); subprocess.run(["git", "clone", "-q", os.path.join(T, "origin.git"), oth]); subprocess.run(["git", "checkout", "-qb", "feat/o2"], cwd=oth); open(os.path.join(oth, "z.txt"), "w").write("z\n")
EDIT_OTHER = tool("Edit", {"file_path": os.path.join(oth, "z.txt")})
check("registered branch ignores second checkout", run([PROMPT, EDIT_OTHER, FW_ON], cwd=WORK, sid="reg1"), 0, row="R33.closed")
check("feature_watch off falls back to second checkout", run([PROMPT, EDIT_OTHER, FW_ON, FW_OFF], cwd=WORK, sid="reg2"), 2, "not pushed", row="R32.unpushed")

setup_green("feat/sub")
SUB_PROMPT = {"type": "user", "turnOrigin": "host_synthetic", "message": {"content": "go"}}
check("R21 sub session never merges", run([SUB_PROMPT], sid="sub1"), 2, "report it to the manager", row="R21.sub")
check("R21 non-sub session merges", run([PROMPT], sid="sub2"), 2, "merge it yourself", row="R21.merge")

HEREDOC_BG = [PROMPT, tool_id("Bash", {"command": "cat > t.md <<'EOF'\nuse agy to do x\nEOF", "run_in_background": True}, "hd1", 30 * 60)]
check("heredoc mentioning agy is not a delegate", run(HEREDOC_BG, sid="del1"), 2, "merge it yourself", row="R21.merge")
AGY_BG = [PROMPT, tool_id("Bash", {"command": 'cd w && timeout 25m agy --model m --print "x" > out.txt', "run_in_background": True}, "ag1", 8 * 60)]
check("timeout 25m agy in compound command is a delegate", run(AGY_BG, sid="del2"), 2, "wrote nothing for 8 min", row="R10.quiet")
check("echo ai-delegator is not a delegate", run([PROMPT, tool_id("Bash", {"command": "echo ai-delegator", "run_in_background": True}, "ad1", 30 * 60)], sid="del3"), 2, "merge it yourself", row="R21.merge")
PAD = [tool("Read", {"file_path": "/x"})] * 700  # past tail()'s 600 rows
pr(state="MERGED"); check("registration older than the tail still counts", run([PROMPT, FW_ON] + PAD + [EDIT_OTHER], cwd=WORK, sid="reg3"), 0, row="R33.closed"); pr()
check("sub session known although its first row left the tail", run([SUB_PROMPT] + PAD, sid="sub3"), 2, "report it to the manager", row="R21.sub")
META = {"type": "user", "isMeta": True, "message": {"content": "reminder"}}
TR = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "x", "content": "ok"}]}}
check("sub session: meta and tool-result rows before the prompt are skipped", run([META, TR, SUB_PROMPT], sid="sub4"), 2, "report it to the manager", row="R21.sub")
check("registered worktree gone: the session folder is judged", run([PROMPT, tool("mcp__manager-watch__feature_watch", {"action": "on", "branch": "feat/sub", "cwd": "/nonexistent/wt"})], sid="reg4"), 2, "merge it yourself", row="R21.merge")
FW_OFF_OTHER = tool("mcp__manager-watch__feature_watch", {"action": "off", "name": "other feature"})
FW_OFF_MIX = tool("mcp__manager-watch__feature_watch", {"action": "off", "cwd": WORK, "branch": "feat/other"})
pr(state="MERGED"); check("off with a matching cwd but another branch keeps the registration", run([PROMPT, EDIT_OTHER, FW_ON, FW_OFF_MIX], cwd=WORK, sid="reg6"), 0, row="R33.closed"); pr()
pr(state="MERGED"); check("off naming another Feature keeps the registration", run([PROMPT, EDIT_OTHER, FW_ON, FW_OFF_OTHER], cwd=WORK, sid="reg5"), 0, row="R33.closed"); pr()
FW_ON_SESS = tool("mcp__manager-watch__feature_watch", {"action": "on", "branch": "feat/reg", "cwd": WORK, "session": "local_s1"})
FW_OFF_REFUSED = tool_id("mcp__manager-watch__feature_watch", {"action": "off"}, "off1")
FW_OFF_REFUSED_RES = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "off1", "content": "feature_watch off: nothing removed. (no watches for this session)"}]}}
FW_OFF_SESS = tool("mcp__manager-watch__feature_watch", {"action": "off", "session": "local_other"})
pr(state="MERGED"); check("off whose result says nothing removed keeps the registration", run([PROMPT, EDIT_OTHER, FW_ON, FW_OFF_REFUSED, FW_OFF_REFUSED_RES], cwd=WORK, sid="reg7"), 0, row="R33.closed"); pr()
pr(state="MERGED"); check("off with another session keeps the registration", run([PROMPT, EDIT_OTHER, FW_ON_SESS, FW_OFF_SESS], cwd=WORK, sid="reg8"), 0, row="R33.closed"); pr()
FW_ON_X = tool("mcp__manager-watch__feature_watch", {"action": "on", "name": "x", "branch": "feat/reg", "cwd": WORK})
FW_OFF_X = tool("mcp__manager-watch__feature_watch", {"action": "off", "name": "x", "branch": "feat/other"})
pr(state="MERGED"); check("off with matching name ignores another branch and clears the registration", run([PROMPT, EDIT_OTHER, FW_ON_X, FW_OFF_X], cwd=WORK, sid="reg9"), 2, "not pushed", row="R32.unpushed"); pr()

# R04: an orphan working in this checkout
subprocess.run(["sh", "-c", "setsid sleep 40 >/dev/null 2>&1 &"], cwd=WORK); time.sleep(0.5)
check("R04 detached job", run(sid="n1"), 2, "detached", row="R04")
hj = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "shell-snapshots", "timeout 25m codex exec -o x"])
check("R04 not while a harness job runs (its end wakes the manager)", run(sid="n1b", env=dict(ENV, SDLC_JUDGE_CLAUDE_PID=str(os.getpid()))), 0, row="R33.job_running")  # the orphan is still there
hj.kill(); hj.wait()
# R00: a session that opened a PR but never registered its Feature is told to register (the 2026-12-10 Telegram miss)
OPENED = tool("Bash", {"command": "gh pr create --fill"})
hj = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "shell-snapshots", "timeout 25m codex exec -o x"]); JE = dict(ENV, SDLC_JUDGE_CLAUDE_PID=str(os.getpid()))
check("R00 opened a PR, never registered: register", run([PROMPT, OPENED], sid="u1", env=JE), 2, "branch \"feat/sub\", cwd \"%s\"" % os.path.realpath(WORK), row="R00.unregistered")
check("R00 registered: no reminder", run([PROMPT, OPENED, tool("mcp__manager-watch__feature_watch", {"action": "on", "branch": "feat/sub", "cwd": WORK})], sid="u2", env=JE), 0, row="R33.job_running")
check("R00 no PR opened: no reminder", run([PROMPT], sid="u3", env=JE), 0, row="R33.job_running")
check("R00 not when the turn asks the owner", run([PROMPT, OPENED, tool("mcp__ccd_turn__wrap_up", {"ask": "x"})], sid="u4", env=JE), 0)
check("R00 another session's folder (the manager reading it) is not its Feature", run([PROMPT, OPENED], cwd=T, sid="u5", env=JE), 0)
check("R00 a registration for another branch does not count", run([PROMPT, OPENED, tool("mcp__manager-watch__feature_watch", {"action": "on", "branch": "feat/old", "cwd": WORK})], sid="u6", env=JE), 2, "is another branch", row="R00.unregistered")
check("R00 an indented 'gh pr create' counts", run([PROMPT, tool("Bash", {"command": "  gh pr create --fill"})], sid="u10", env=JE), 2, row="R00.unregistered")
check("R00 'gh pr create' inside quotes after ; is not opening a PR", run([PROMPT, tool("Bash", {"command": "echo 'next; gh pr create'"})], sid="u11", env=JE), 0, row="R33.job_running")
check("R00 'gh pr create' in a shell comment is not opening a PR", run([PROMPT, tool("Bash", {"command": "echo done # ; gh pr create\necho x;# ; gh pr create"})], sid="u12", env=JE), 0, row="R33.job_running")
check("R00 an echoed 'gh pr create' is not opening a PR", run([PROMPT, tool("Bash", {"command": "echo 'run gh pr create later'"})], sid="u7", env=JE), 0, row="R33.job_running")
check("R00 a malformed row with the text does not break the hook", run([PROMPT, {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": "gh pr create"}]}}, OPENED], sid="u8", env=JE), 2, row="R00.unregistered")
pr(state="CLOSED"); check("R00 no open PR from the branch: no reminder", run([PROMPT, OPENED], sid="u9", env=JE), 0); pr()
hj.kill(); hj.wait()
pr(state="MERGED"); check("R04 not once the PR is closed and clean", run(sid="n1d"), 0, row="R33.closed"); pr(); records(review=1, qa=1)
subprocess.run(["pkill", "-f", "^sleep 40"]); time.sleep(0.3)
check("R04 gone", run(sid="n1c"), 2, "merge it yourself", row="R21.merge")

# R05: a finished job nobody read and whose result is empty
EMPTY = os.path.join(T, "empty.out"); open(EMPTY, "w").close()
check("R05 empty result", run([PROMPT, tool_id("Bash", {"command": "x", "run_in_background": True}, "b1"), notice("b1", EMPTY)], sid="n2"), 2, "empty or missing", row="R05")
check("R05 missing result", run([PROMPT, notice("b1", os.path.join(T, "nope.out"))], sid="n2b"), 2, "empty or missing", row="R05")
check("R05 failed job is not an empty result", run([PROMPT, notice("b1", EMPTY, "failed")], sid="n2c"), 2, "merge it yourself", row="R21.merge")
open(OUT, "w").write("done"); check("R05 result has content", run([PROMPT, notice("b1", OUT)], sid="n2d"), 2, "merge it yourself", row="R21.merge")
check("R05 read afterwards", run([PROMPT, notice("b1", EMPTY), tool("Read", {})], sid="n2e"), 2, "merge it yourself", row="R21.merge")

# ---- wave 2 rows built (owner, 2026-12-04): R01, R02, R08, R16 ----
def result(i, text, err=True): return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": i, "is_error": err, "content": text}]}}
def said(text): return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}
DENY = "Permission for this action was denied by the Claude Code auto mode classifier. Reason: merge"
check("R01 the turn's last tool result is a classifier denial", run([PROMPT, tool_id("Bash", {"command": "gh pr merge 20 --squash"}, "x1"), result("x1", DENY)], sid="w1"), 2, "gh pr merge 20", row="R01")
check("R01 a hook refusal counts too", run([PROMPT, tool_id("Bash", {"command": "cd x && gh pr merge 5"}, "x1"), result("x1", "PreToolUse:Bash hook error: [command hook 4]: guard-merge: do not cd")], sid="w1b"), 2, "denied", row="R01")
check("R01 not after a later call worked", run([PROMPT, tool_id("Bash", {"command": "gh pr merge 20"}, "x1"), result("x1", DENY), tool_id("Bash", {"command": "git status"}, "x2"), result("x2", "clean", False)], sid="w1c"), 2, "merge it yourself", row="R21.merge")
check("R01 not when the turn asks the owner", run([PROMPT, tool_id("Bash", {"command": "gh pr merge 20"}, "x1"), result("x1", DENY), tool("mcp__ccd_turn__wrap_up", {"recap": "r", "ask": "Merge it yourself?"})], sid="w1d"), 0)
check("R01 not for a denial in an earlier turn", run([tool_id("Bash", {"command": "gh pr merge 20"}, "x1"), result("x1", DENY), PROMPT, said("ok")], sid="w1e"), 2, "merge it yourself", row="R21.merge")
COMPACT = {"type": "system", "subtype": "compact_boundary", "content": "Conversation compacted"}
check("R02 compacted, nothing re-checked since", run([COMPACT, PROMPT, tool("Edit", {"file_path": "a"})], sid="w2"), 2, "re-anchor", row="R02")
check("R02 re-checked with git status", run([COMPACT, PROMPT, tool("Bash", {"command": "git status --short"})], sid="w2b"), 2, "merge it yourself", row="R21.merge")
check("R02 reading STATE.md alone still needs a re-anchor", run([COMPACT, tool("Read", {"file_path": "/x/docs/STATE.md"})], sid="w2c"), 2, "re-anchor", row="R02")
check("R02 no compaction", run([PROMPT, tool("Edit", {"file_path": "a"})], sid="w2d"), 2, "merge it yourself", row="R21.merge")
pr(checks=())
MON = tool("mcp__ccd_pr__set_monitor", {"enabled": True})
check("R08 no CI run, but called queued", run([PROMPT, MON, said("CI is queued on the farm.")], sid="w3"), 2, "called it queued", row="R08")
d8 = json.load(open(PR)); d8["mergeable"] = "CONFLICTING"; json.dump(d8, open(PR, "w"))
check("R08 names the mergeable state (a conflict means no run)", run([PROMPT, MON, said("CI is queued.")], sid="w3b"), 2, "mergeable: CONFLICTING", row="R08")
r = run([PROMPT, MON, said("Waiting for CI.")], sid="w3c"); check("R08 not without the word", r, r.returncode); expect("R08 not without the word: row %s" % last_row(), last_row() != "R08")
pr(); records(review=1, qa=1)
TIMEOUT = {"type": "user", "message": {"content": "<task-notification>\n<task-id>g</task-id>\n<tool-use-id>g1</tool-use-id>\n<output-file>%s</output-file>\n<status>failed</status>\n<summary>Background command \"gate\" failed with exit code 124</summary>\n</task-notification>" % OUT}}
open(OUT, "w").write("partial")
check("R16 a gate timed out while the machine is loaded", run([PROMPT, TIMEOUT], sid="w4", env=dict(ENV, SDLC_JUDGE_LOAD="2.5")), 2, "Serialize", row="R16")
_tsr = "<system-reminder>\n[SYSTEM NOTIFICATION - NOT USER INPUT]\n" + TIMEOUT["message"]["content"]  + "\n</system-reminder>"
_cut = _tsr.index("</summary>")
check("R16 a timeout logged after a compaction, split over text blocks", run([PROMPT, {"type": "api-request-blob", "message": {"role": "user", "content": [{"type": "text", "text": _tsr[:_cut]}, {"type": "text", "text": _tsr[_cut:]}]}}], sid="w4z", env=dict(ENV, SDLC_JUDGE_LOAD="2.5")), 2, "Serialize", row="R16")
_qt = {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": "task-notification", "origin": {"kind": "task-notification"}, "prompt": TIMEOUT["message"]["content"]}}
check("R16 a timeout notice queued mid-turn", run([PROMPT, _qt], sid="w4q", env=dict(ENV, SDLC_JUDGE_LOAD="2.5")), 2, "Serialize", row="R16")
_qok = {"type": "attachment", "attachment": dict(_qt["attachment"], prompt=TIMEOUT["message"]["content"].replace("<status>failed</status>", "<status>completed</status>").replace("exit code 124", "exit code 0"))}
check("R16 cleared by a later clean notice queued mid-turn", run([PROMPT, _qt, _qok], sid="w4r", env=dict(ENV, SDLC_JUDGE_LOAD="2.5")), 2, "merge it yourself", row="R21.merge")
check("R16 not on an idle machine", run([PROMPT, TIMEOUT], sid="w4b", env=dict(ENV, SDLC_JUDGE_LOAD="0.3")), 2, "merge it yourself", row="R21.merge")
check("R16 not without a timeout", run([PROMPT, said("x")], sid="w4c", env=dict(ENV, SDLC_JUDGE_LOAD="2.5")), 2, "merge it yourself", row="R21.merge")

# found by the Gemini review of wave 2
check("R01 not for a file that only mentions a denial", run([PROMPT, tool_id("Read", {"file_path": "x"}, "x1"), result("x1", DENY, False)], sid="v1"), 2, "merge it yourself", row="R21.merge")
check("R01 not for a grep line quoting the phrase", run([PROMPT, tool_id("Bash", {"command": "grep -r denied"}, "x1"), result("x1", "log.txt: " + DENY)], sid="v1b"), 2, "merge it yourself", row="R21.merge")
pr(state="MERGED")
check("R01 not on a closed PR", run([PROMPT, tool_id("Bash", {"command": "gh pr merge 5"}, "x1"), result("x1", DENY)], sid="v2"), 0, row="R33.closed")
check("R02 not on a closed PR", run([COMPACT, PROMPT, tool("Edit", {"file_path": "a"})], sid="v2b"), 0, row="R33.closed")
pr(checks=(("ci", ""),)); records(review=1, qa=1)
check("R02 not while the PR monitor waits on CI", run([COMPACT, PROMPT, MON, tool("Edit", {"file_path": "a"})], sid="v2c"), 0, row="R33.monitor_armed")
pr(); records(review=1, qa=1)
check("turn: the owner quoting <task-notification> mid-sentence is a prompt", run([PROMPT, TIMEOUT, {"type": "user", "message": {"content": "why did the <task-notification> fail?"}}, said("ok")], sid="v3", env=dict(ENV, SDLC_JUDGE_LOAD="2.5")), 2, "merge it yourself", row="R21.merge")
check("turn: a meta row is no prompt", run([PROMPT, TIMEOUT, {"type": "user", "isMeta": True, "message": {"content": "hook says hi"}}, said("ok")], sid="v3b", env=dict(ENV, SDLC_JUDGE_LOAD="2.5")), 2, "Serialize", row="R16")
OKNOTE = {"type": "user", "message": {"content": "<task-notification>\n<task-id>g</task-id>\n<tool-use-id>g2</tool-use-id>\n<output-file>%s</output-file>\n<status>completed</status>\n<summary>Background command \"gate\" completed (exit code 0)</summary>\n</task-notification>" % OUT}}
check("R16 not once a re-run passed", run([PROMPT, TIMEOUT, OKNOTE], sid="v4", env=dict(ENV, SDLC_JUDGE_LOAD="2.5")), 2, "merge it yourself", row="R21.merge")
pr(checks=())
r = run([PROMPT, MON, said("Added a retry queue to the worker.")], sid="v5"); expect("R08 not for 'queue' as a noun: row %s" % last_row(), last_row() != "R08")
r = run([PROMPT, MON, said("CI looks queued, checking."), tool("Bash", {"command": "gh run list --commit abc"})], sid="v5b"); expect("R08 not once the runs were checked: row %s" % last_row(), last_row() != "R08")
open(os.path.join(WORK, "src.txt"), "a").write("dirty\n"); r = run([PROMPT, MON, said("CI is queued.")], sid="v5c"); expect("R08 not on a dirty tree: row %s" % last_row(), last_row() != "R08"); git("checkout", "-q", "--", ".")
pr(); records(review=1, qa=1)
check("R02 re-checked with git options", run([COMPACT, PROMPT, tool("Bash", {"command": "git --no-pager -C '/a b' status"})], sid="v6"), 2, "merge it yourself", row="R21.merge")
check("R02 reading STATE.md in a shell still needs a re-anchor", run([COMPACT, PROMPT, tool("Bash", {"command": "tail -20 docs/STATE.md"})], sid="v6b"), 2, "re-anchor", row="R02")
p0 = os.path.join(T, "odd.jsonl"); open(p0, "w").write("null\n" + json.dumps({"type": "assistant", "message": "raw"}) + "\n" + json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": None}, {"type": "tool_use", "id": ["x"], "input": "raw"}, "junk"]}}) + "\n")
h0 = {"session_id": "v7", "cwd": WORK, "transcript_path": p0, "hook_event_name": "Stop"}
check("odd transcript rows do not crash the judge", subprocess.run([sys.executable, J], input=json.dumps(h0), capture_output=True, text=True, env=ENV), 2, "merge it yourself", row="R21.merge")

# found by the Gemini review of wave 2, round 2
pr(checks=(("ci", ""),)); records(review=1, qa=1)
check("R16 not while the PR monitor waits on CI", run([PROMPT, TIMEOUT, MON], sid="u1", env=dict(ENV, SDLC_JUDGE_LOAD="2.5")), 0, row="R33.monitor_armed")
pr(); records(review=1, qa=1)
GREPNOTE = {"type": "user", "message": {"content": "<task-notification>\n<task-id>g</task-id>\n<tool-use-id>g3</tool-use-id>\n<output-file>%s</output-file>\n<status>completed</status>\n<summary>Background command \"grep 'exit code 124' log\" completed (exit code 0)</summary>\n</task-notification>" % OUT}}
check("R16 a clean job that mentions 124 is no timeout", run([PROMPT, GREPNOTE], sid="u2", env=dict(ENV, SDLC_JUDGE_LOAD="2.5")), 2, "merge it yourself", row="R21.merge")
pr(checks=())
check("R08 comes before R07: no run at all is not 'still running'", run([PROMPT, said("CI is queued.")], sid="u3"), 2, "called it queued", row="R08")
r = run([PROMPT, MON, tool("Bash", {"command": "gh run list"}), said("No CI run is queued yet.")], sid="u4"); expect("R08 not for a negated queue: row %s" % last_row(), last_row() != "R08")
pr(); records(review=1, qa=1)
p1 = os.path.join(T, "odd2.jsonl"); open(p1, "w").write(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "z", "name": None, "input": {}}]}}) + "\n")
check("a tool_use without a name does not crash the judge", subprocess.run([sys.executable, J], input=json.dumps({"session_id": "u5", "cwd": WORK, "transcript_path": p1, "hook_event_name": "Stop"}), capture_output=True, text=True, env=ENV), 2, "merge it yourself", row="R21.merge")
check("asked the owner, then a meta row: still asked", run([PROMPT, tool("mcp__ccd_turn__wrap_up", {"recap": "r", "ask": "Go?"}), {"type": "user", "isMeta": True, "message": {"content": "hook note"}}], sid="u6"), 0)

# round 3: a job that failed with another code, whose command quotes 124, is no timeout
FAIL1 = {"type": "user", "message": {"content": "<task-notification>\n<task-id>g</task-id>\n<tool-use-id>g4</tool-use-id>\n<output-file>%s</output-file>\n<status>failed</status>\n<summary>Background command \"grep 'exit code 124' log\" failed with exit code 1</summary>\n</task-notification>" % OUT}}
check("R16 a job that failed with exit 1 is no timeout", run([PROMPT, FAIL1], sid="q1", env=dict(ENV, SDLC_JUDGE_LOAD="2.5")), 2, "merge it yourself", row="R21.merge")

# R09: a polling loop as the background job
poll = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "shell-snapshots", "until pgrep -f worker; do sleep 5; done"])
check("R09 polling job", run(sid="n3", env=dict(ENV, SDLC_JUDGE_CLAUDE_PID=str(os.getpid()))), 2, "polling loop", row="R09")
poll.kill(); poll.wait()
ok = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "shell-snapshots", "timeout 25m codex exec -o x"])
check("R09 a plain job is not polling", run(sid="n3b", env=dict(ENV, SDLC_JUDGE_CLAUDE_PID=str(os.getpid()))), 0, row="R33.job_running")
ok.kill(); ok.wait()
for i, cmd in enumerate(("agy --print 'while you wait, sleep on it, then gh pr view and test -f out'", "ps aux | grep -E 'while|until|sleep|pgrep'", "sleep 300; gh pr checks 5")):  # 2026-12-17: words in a prompt or a one-off command are not a polling loop
    ok = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "shell-snapshots", cmd])
    check("R09 no loop, no polling: %s" % cmd[:30], run(sid="n3c%d" % i, env=dict(ENV, SDLC_JUDGE_CLAUDE_PID=str(os.getpid()))), 0, row="R33.job_running")
    ok.kill(); ok.wait()
ok = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "shell-snapshots", "until [ -f done.txt ]\ndo sleep 10\ndone"])
check("R09 a multi-line file-wait loop is polling", run(sid="n3d", env=dict(ENV, SDLC_JUDGE_CLAUDE_PID=str(os.getpid()))), 2, "polling loop", row="R09")
ok.kill(); ok.wait()

# R07 again: an armed monitor is the observer
pr(checks=(("ci", None),)); records(review=1, qa=1)
check("R07 monitor armed", run([PROMPT, tool("mcp__ccd_pr__set_monitor", {"enabled": True})], sid="n4"), 0)
check("R07 monitor off", run([PROMPT, tool("mcp__ccd_pr__set_monitor", {"enabled": False})], sid="n4b"), 2, "monitor", row="R07")
check("R07 the latest monitor call decides", run([PROMPT, tool("mcp__ccd_pr__set_monitor", {"enabled": True}), tool("mcp__ccd_pr__set_monitor", {"enabled": False})], sid="n4c"), 2, "monitor", row="R07")
check("R33 monitor armed is audited, not silent", run([PROMPT, tool("mcp__ccd_pr__set_monitor", {"enabled": True})], sid="n4d"), 0, row="R33.monitor_armed")
pr(); records(review=1, qa=1)

# issue 150: the manager-watch CI ping is a wake source, and R07 never tells a session to do what auto mode refuses
FW_CI = tool("mcp__manager-watch__feature_watch", {"action": "on", "branch": "feat/x", "cwd": WORK})
pr(checks=(("ci", None),)); records(review=1, qa=1)
r = run([PROMPT], sid="w0"); check("R07 text never asks for set_monitor or bind_pr", r, 2, "feature_watch", row="R07"); expect("R07 text does not instruct set_monitor", "make sure the PR monitor" not in r.stderr and "bind_pr +" not in r.stderr)
check("R07 a registered Feature watch is a wake source", run([PROMPT, FW_CI], sid="w1"), 0, row="R33.ci_watch_armed")
check("R07 an unregistered (off) watch is not", run([PROMPT, FW_CI, FW_OFF], sid="w2"), 2, "feature_watch", row="R07")
pr(); records()
def qa_fail(sha=None, out="stage-record: evidence verdict is not PASS: e.md (last verdict: FAIL). Rerun the stage or fix the cause; do not record a failing stage."):
    c = tool_id("Bash", {"command": "python3 hooks/stage-record.py record qa 5 --sha %s --by gemini --evidence e.md --criteria c.txt" % (sha or git("rev-parse", "HEAD"))}, "qf1")
    return [c, result("qf1", out)]
check("a stage never run keeps the run-and-record text", run([PROMPT], sid="w3"), 2, "run the stage and record it", row="R32.missing_record")
check("a QA run that failed names the owner question", run([PROMPT] + qa_fail(), sid="w4"), 2, "ONE question for the owner", row="R32.failed_record")
check("a QA failure for another head is not this head's", run([PROMPT] + qa_fail("0" * 40), sid="w5"), 2, "run the stage and record it", row="R32.missing_record")
check("a refusal that is not a failed verdict is not a failed stage", run([PROMPT] + qa_fail(out="stage-record: evidence is missing the receipt"), sid="w6"), 2, "run the stage and record it", row="R32.missing_record")
records(qa=1); check("a failed review is not mixed up with a recorded qa", run([PROMPT] + qa_fail(), sid="w7"), 2, "run the stage and record it", row="R32.missing_record")
pr(); records(review=1, qa=1)

# R10: a delegate that wrote nothing for a while
check("R10 quiet", run(delegate(8 * 60, 6 * 60), sid="n5"), 2, "wrote nothing for 6 min", row="R10.quiet")
check("R10 past the review allowance", run(delegate(20 * 60, 16 * 60), sid="n5b"), 2, "past the 15 min", row="R10.review")
check("R10 stuck: stop it, then a smaller task", run(delegate(30 * 60, 26 * 60), sid="n5c"), 2, "Stop it (TaskStop), then re-delegate a smaller task", row="R10.stuck")
check("R10 writing: no row", run(delegate(30 * 60, 60), sid="n5d"), 2, "merge it yourself", row="R21.merge")
check("R10 finished", run(delegate(30 * 60, 26 * 60) + [notice("d1", OUT)], sid="n5e"), 2, "merge it yourself", row="R21.merge")
BLOB = lambda c: {"type": "api-request-blob", "message": {"role": "user", "content": c}}
SR = lambda n: "<system-reminder>\n[SYSTEM NOTIFICATION - NOT USER INPUT]\n" + n["message"]["content"] + "\n</system-reminder>"
check("R10 finished: notice logged after a compaction (text blocks)", run(delegate(30 * 60, 26 * 60) + [BLOB([{"type": "text", "text": SR(notice("d1", OUT))}])], sid="n5g"), 2, "merge it yourself", row="R21.merge")
check("R10 finished: notice logged after a compaction (string)", run(delegate(30 * 60, 26 * 60) + [BLOB(SR(notice("d1", OUT)))], sid="n5h"), 2, "merge it yourself", row="R21.merge")
check("R10 still stuck: a compaction-format notice for another job", run(delegate(30 * 60, 26 * 60) + [BLOB(SR(notice("other", OUT)))], sid="n5i"), 2, "treat it as stuck", row="R10.stuck")
check("R10 finished: the notice after another reminder in the same blob", run(delegate(30 * 60, 26 * 60) + [BLOB([{"type": "text", "text": "<system-reminder>\nNote from a plugin\n</system-reminder>\n"}, {"type": "text", "text": SR(notice("d1", OUT))}])], sid="n5l"), 2, "merge it yourself", row="R21.merge")
QUEUED = lambda n, kind="task-notification": {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": kind, "origin": {"kind": kind}, "prompt": n["message"]["content"]}}
check("R10 finished: notice queued mid-turn", run(delegate(30 * 60, 26 * 60) + [QUEUED(notice("d1", OUT))], sid="n5m"), 2, "merge it yourself", row="R21.merge")
check("R10 still stuck: a human's queued prompt quoting the notice", run(delegate(30 * 60, 26 * 60) + [QUEUED(notice("d1", OUT), "human")], sid="n5n"), 2, "treat it as stuck", row="R10.stuck")
_spoof = QUEUED(notice("d1", OUT)); _spoof["attachment"]["origin"] = {"kind": "human"}  # commandMode still says task-notification
check("R10 still stuck: notification commandMode but a human origin", run(delegate(30 * 60, 26 * 60) + [_spoof], sid="n5o"), 2, "treat it as stuck", row="R10.stuck")
check("R10 still stuck: ordinary blob text quoting the notice", run(delegate(30 * 60, 26 * 60) + [BLOB("as quoted: " + notice("d1", OUT)["message"]["content"])], sid="n5j"), 2, "treat it as stuck", row="R10.stuck")
check("R10 still stuck: an assistant blob with the notice", run(delegate(30 * 60, 26 * 60) + [{"type": "api-request-blob", "message": {"role": "assistant", "content": SR(notice("d1", OUT))}}], sid="n5k"), 2, "treat it as stuck", row="R10.stuck")
check("R10 not while waiting on the owner", run(delegate(30 * 60, 26 * 60) + [tool("mcp__ccd_turn__wrap_up", {"ask": "x"})], sid="n5f"), 0, row="R33.waiting_owner")

# a delegate stopped on purpose (TaskStop) is dropped; a redirected log is the live output
STARTED = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "d1", "content": "Command running in background with ID: bk1. Output is being written to: /nonexistent/bk1.output"}]}}
STOPPED = lambda err=False: [STARTED, tool_id("TaskStop", {"task_id": "bk1"}, "ts1"), {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "ts1", "is_error": err, "content": "x"}]}}]
check("R10 TaskStop denied: still stuck", run(delegate(30 * 60, 26 * 60) + STOPPED(True), sid="n5w"), 2, "treat it as stuck", row="R10.stuck")
check("R10 stopped on purpose: dropped", run(delegate(30 * 60, 26 * 60) + STOPPED(), sid="n5s"), 2, "merge it yourself", row="R21.merge")
check("R10 TaskStop of another job: still stuck", run(delegate(30 * 60, 26 * 60) + [STARTED, tool("TaskStop", {"task_id": "other"})], sid="n5t"), 2, "treat it as stuck", row="R10.stuck")
LOG = os.path.join(T, "live.log"); open(LOG, "w").write("x")
LOGGED = [PROMPT, tool_id("Bash", {"command": "codex exec 'task' </dev/null > %s 2>&1" % LOG, "run_in_background": True}, "d2", 30 * 60)]
check("R10 live log written now: not quiet", run(LOGGED, sid="n5u"), 2, "merge it yourself", row="R21.merge")
QLOG = [PROMPT, tool_id("Bash", {"command": "codex exec 'task' </dev/null &> \"%s\"" % LOG, "run_in_background": True}, "d3", 30 * 60)]
check("R10 quoted live log path (&>) written now: not quiet", run(QLOG, sid="n5x"), 2, "merge it yourself", row="R21.merge")
QUOTED = delegate(30 * 60, 26 * 60); QUOTED[1]["message"]["content"][0]["input"]["command"] = "codex exec -o %s 'echo hi > %s' </dev/null" % (OUT, LOG)
check("R10 a redirect inside the prompt text is not a live log", run(QUOTED, sid="n5v"), 2, "treat it as stuck", row="R10.stuck")

# 2026-12-17 replay: a delegate that finished long ago but whose end the transcript does not show, plus a live background gate: the stop is allowed
PV = dict(ENV, SDLC_JUDGE_CLAUDE_PID=str(os.getpid()))  # the hook sees this test's children as the session's background jobs
gate = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "shell-snapshots", "timeout 45m ./gate.sh > gate.log"])
check("Dec 17 replay: finished delegate (138 min, no notice) + live gate: stop allowed", run(delegate(138 * 60, 120 * 60), sid="dec17", env=PV), 0, row="R33.job_running")
NOO_OLD = [PROMPT, tool_id("Bash", {"command": "agy --model x --print='review' </dev/null", "run_in_background": True}, "d5", 138 * 60)]
check("Dec 17 replay: finished delegate without -o + live gate: stop allowed", run(NOO_OLD, sid="dec17b", env=PV), 0, row="R33.job_running")
live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "shell-snapshots", CMD])
r = run(delegate(30 * 60, 26 * 60), sid="dec17c", env=PV)
check("a delegate whose process still runs is still judged stuck", r, 2, "treat it as stuck", row="R10.stuck")
expect("while a job runs the hook does not say nothing will wake the session", "nothing will wake you" not in r.stderr and "will wake you" in r.stderr)
# a running delegate wakes the session when it ends: quiet time alone does not block; a hung one (past the stuck allowance) is warned once, not at every stop
check("running delegate, quiet 6 min: no reminder", run(delegate(8 * 60, 6 * 60), sid="run1", env=PV), 0, row="R33.job_running")
check("running delegate, quiet 16 min: no reminder", run(delegate(20 * 60, 16 * 60), sid="run2", env=PV), 0, row="R33.job_running")
check("running delegate past the stuck allowance: warned once", run(delegate(30 * 60, 26 * 60), sid="run3", env=PV), 2, "treat it as stuck", row="R10.stuck")
check("the same delegate at the next stop: not warned again", run(delegate(30 * 60, 26 * 60), sid="run3", env=PV), 0)
check("still not warned after a new owner prompt", run([PROMPT] + delegate(31 * 60, 27 * 60), sid="run3", env=PV), 0)
NEW = [PROMPT, tool_id("Bash", {"command": "agy --model x --print='old' </dev/null", "run_in_background": True}, "d6", 138 * 60), tool_id("Bash", {"command": "agy --model x --print='new' </dev/null", "run_in_background": True}, "d7", 3 * 60)]
live.kill(); live.wait(); live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "shell-snapshots", "agy --model x --print=new"])
check("two delegates, one live job: the timer counts from the newest, not the finished one", run(NEW, sid="dec17d", env=PV), 0, row="R33.job_running")
live.kill(); live.wait(); gate.kill(); gate.wait()
# one series of reminders across rows: R10 stuck, review, quiet, then stuck again on the same state is the 4th block in a row, so the stop is allowed; a new background job starts a new series
check("series 1: R10 stuck", run(delegate(30 * 60, 26 * 60), sid="ser"), 2, "treat it as stuck", row="R10.stuck")
check("series 2: R10 review", run(delegate(20 * 60, 16 * 60), sid="ser"), 2, "Reminder 2 of 3.", row="R10.review")
r = run(delegate(8 * 60, 6 * 60), sid="ser")
check("series 3: R10 quiet is the last reminder", r, 2, "This is the last reminder", row="R10.quiet")
check("series 4: another row on the same state lets it stop (by the series cap, not the once rule)", run(delegate(20 * 60, 16 * 60), sid="ser"), 0)
check("a new background job starts a new series", run(delegate(20 * 60, 16 * 60) + [tool_id("Bash", {"command": "timeout 45m ./gate.sh", "run_in_background": True}, "g9", 60)], sid="ser"), 2, "past the 15 min", row="R10.review")

# R11: a delegate with no worker and no output
check("R11 never started", run(delegate(4 * 60), sid="n6"), 2, "no worker process", row="R11")
check("R11 just launched", run(delegate(20), sid="n6b"), 2, "merge it yourself", row="R21.merge")
worker = subprocess.Popen(["sh", "-c", "sleep 30 # " + OUT])
check("R11 worker is running", run(delegate(4 * 60), sid="n6c"), 2, "merge it yourself", row="R21.merge")
worker.kill(); worker.wait()
if os.path.exists(OUT): os.remove(OUT)
# issue 169: --out $VAR/... forms
def vdelegate(form, ago):
    c = "S=%s; codex exec --out %s 'task' </dev/null > $S/run.log" % (T, form)
    return [PROMPT, tool_id("Bash", {"command": c, "run_in_background": True}, "v1", ago)]
VO = os.path.join(T, "o.md")
if os.path.exists(VO): os.remove(VO)
w = subprocess.Popen(["sh", "-c", "sleep 30 # " + VO])
check("169.1 $S/o.md with a live worker: no R11", run(vdelegate("$S/o.md", 4 * 60), sid="v1"), 2, "merge it yourself", row="R21.merge")
w.kill(); w.wait()
open(VO, "w").write("done")
check("169.2 finished (process gone, out file written): no R11", run(vdelegate("$S/o.md", 4 * 60), sid="v2"), 2, "merge it yourself", row="R21.merge")
os.remove(VO)
check("169.3 no process, no out file: R11 with the real age", run(vdelegate("$S/o.md", 4 * 60), sid="v3"), 2, "started 4 min ago has no worker", row="R11")
open(os.path.join(T, "old.md"), "w").write("done")
check("169.4 old finished + new live at 10 s: no R11", run(vdelegate("$S/old.md", 20 * 60) + [tool_id("Bash", {"command": "S=%s; codex exec --out $S/new.md 'x' </dev/null" % T, "run_in_background": True}, "v9", 10)], sid="v4"), 2, "merge it yourself", row="R21.merge")
os.remove(os.path.join(T, "old.md"))
check("169.5a ${S}/x.md", run(vdelegate("${S}/x.md", 4 * 60), sid="v5a"), 2, "has no worker", row="R11")
check("169.5b ~/x.md expands", run([PROMPT, tool_id("Bash", {"command": "codex exec --out ~/.sdlc-test-x.md 't' </dev/null", "run_in_background": True}, "v6", 4 * 60)], sid="v5b"), 2, "has no worker", row="R11")
check("169.3b same, under a visible process tree: the minutes are the delegate's real age, not 0", run(vdelegate("$S/o.md", 4 * 60), sid="v3b", env=PV), 2, "started 4 min ago has no worker", row="R11")
check("169.9 unexpandable path, no process: judged as no -o (R10), never as never-started", run([PROMPT, tool_id("Bash", {"command": "codex exec --out $S/zz.md 't' </dev/null", "run_in_background": True}, "v11", 8 * 60)], sid="v9"), 2, "wrote nothing", row="R10.quiet")
check("169.7 expanded -o whose basename holds a $VAR: no crash, judged by the expanded name", run([PROMPT, tool_id("Bash", {"command": "S=%s; N=zz; codex exec --out $S/$N.md 't' </dev/null" % T, "run_in_background": True}, "v8", 4 * 60)], sid="v7"), 2, "has no worker", row="R11")
open(os.path.join(T, "q.md"), "w").write("done")
check("169.8 VAR=text inside the prompt does not override the real assignment (the real out file is found: no R11)", run([PROMPT, tool_id("Bash", {"command": "S=%s; codex exec --out $S/q.md 'why does S=/nope break?' </dev/null" % T, "run_in_background": True}, "v10", 4 * 60)], sid="v8"), 2, "merge it yourself", row="R21.merge")
os.remove(os.path.join(T, "q.md"))
check("169.10 a backtick or mixed-quote assignment is unknowable: no R11", run([PROMPT, tool_id("Bash", {"command": "S=`mktemp -d`; codex exec --out $S/o.md 't' </dev/null", "run_in_background": True}, "v12", 8 * 60)], sid="v10"), 2, "wrote nothing", row="R10.quiet")
w = subprocess.Popen(["sh", "-c", "sleep 30 # new.md"])
check("169.6 unexpandable $S (set earlier) with a live worker: quiet (R10), not R11", run([PROMPT, tool_id("Bash", {"command": "codex exec --out $S/new.md 't' </dev/null", "run_in_background": True}, "v7", 8 * 60)], sid="v6", env=ENV), 2, "wrote nothing", row="R10.quiet")
w.kill(); w.wait()

# R12: a sub-session idle (measured by the watchdog, passed in with --facts)
d = cli({"subsession_idle_min": 9}); SEEN.add("R12")
expect("R12 idle sub-session", d["row"] == "R12" and "idle 9 min" in d["next"])
expect("--check carries the stage and whether the owner is needed", d["stage"] == "implement" and d["needs_owner"] is False)
expect("--check carries the head, which the watchdog's per-commit cap key needs", isinstance(d["head"], str) and len(d["head"]) == 7)
SF = os.path.join(WORK, ".aidlc", git("branch", "--show-current").replace("/", "-") + ".json")
def sf(): return json.load(open(SF))
expect("--check writes the next step into the Feature's state file (created if missing)", "idle 9 min" in sf()["next"] and sf()["branch"] == git("branch", "--show-current"))
json.dump(dict(sf(), steps={"review": {"sha": "a"}}, stage="review"), open(SF, "w")); cli({"subsession_idle_min": 12})
expect("--check rewrites only next and keeps what stage-record wrote", "idle 12 min" in sf()["next"] and sf()["steps"] == {"review": {"sha": "a"}} and sf()["stage"] == "review")
# the gate stages its files and its pre-commit run takes minutes: that is the Gate stage, not Build again (Telegram flap, 2026-12-21)
open(os.path.join(WORK, "a.txt"), "a").write("flap\n")
expect("unstaged changes are still Build", cli()["stage"] == "implement" and cli()["row"] == "R32")
git("add", "a.txt")
s = cli()
expect("every change staged is Gate, not Build", s["stage"] == "gate" and "being committed" in s["next"])
open(os.path.join(WORK, "a.txt"), "a").write("more\n")
expect("a staged file edited again is Build", cli()["stage"] == "implement")
git("checkout", "-q", "HEAD", "--", "a.txt")
os.remove(SF); run(sid="nf")
expect("the Stop hook does not create a state file", not os.path.exists(SF))
json.dump({"branch": "feat/x", "next": "old"}, open(SF, "w")); run(sid="nf2")
expect("the Stop hook refreshes an existing state file", sf()["next"] != "old")
os.remove(SF)
# Bug 1: tracked .aidlc/<branch>.json modified or committed alone after merge must not block R33.closed
B = git("branch", "--show-current")
os.makedirs(os.path.dirname(SF), exist_ok=True)
json.dump({"branch": B, "next": "old"}, open(SF, "w")); git("add", SF); git("commit", "-qm", "track state"); git("push", "-q")
pr(state="MERGED"); records(review=1, qa=1)
json.dump({"branch": B, "next": "step1"}, open(SF, "w"))
check("tracked state file modified after merge is R33.closed", run(sid="b1a"), 0, row="R33.closed")
cli({"subsession_idle_min": 5})
check("judge run twice with a different next step stays not dirty", run(sid="b1b"), 0, row="R33.closed")
open(os.path.join(WORK, "a.txt"), "a").write("other\n")
check("state file plus another file is R32.dirty", run(sid="b1c"), 2, "uncommitted", row="R32.dirty")
git("checkout", "-q", "--", "a.txt")
OTHER_SF = os.path.join(WORK, ".aidlc", "other.json")
json.dump({"branch": "other"}, open(OTHER_SF, "w")); git("add", OTHER_SF); json.dump({"branch": "other", "next": "unstaged"}, open(OTHER_SF, "w"))
check("another .aidlc file is R32.dirty", run(sid="b1d"), 2, "uncommitted", row="R32.dirty")
git("rm", "-qf", OTHER_SF)
json.dump({"branch": B, "next": "committed"}, open(SF, "w")); git("add", SF); git("commit", "-qm", "state only")
check("state-only local commit after merge is R33.closed", run(sid="b1e"), 0, row="R33.closed")
d = json.load(open(PR)); d["state"] = "OPEN"; json.dump(d, open(PR, "w"))
check("state-only commit with an OPEN PR is still R32.unpushed", run(sid="b1f"), 2, "not pushed", row="R32.unpushed")
d = json.load(open(PR)); d["state"] = "MERGED"; json.dump(d, open(PR, "w"))
open(os.path.join(WORK, "a.txt"), "a").write("real\n"); git("commit", "-qam", "real commit")
check("state commit plus a real commit after merge is still blocked", run(sid="b1g"), 2, "not pushed", row="R32.unpushed")
git("reset", "-q", "--hard", "HEAD~2")
git("rm", "-qf", SF); git("commit", "-qm", "drop state"); git("push", "-q")
pr(); records(review=1, qa=1)
expect("R12 not idle", cli({"subsession_idle_min": 1})["row"] == "R21")
# --check reads the folder it is given and nothing the transcript wandered into; no branch read is not "nothing left"
other = os.path.join(T, "other"); subprocess.run(["git", "clone", "-q", os.path.join(T, "origin.git"), other]); subprocess.run(["git", "checkout", "-qb", "feat/o"], cwd=other)
open(os.path.join(other, "z.txt"), "w").write("z"); subprocess.run(["git", "add", "."], cwd=other)
wander = [PROMPT, tool("Bash", {"command": "cd %s && git status" % other})]
expect("--check ignores folders the transcript visited", cli(rows=wander)["row"] == "R21")
nogit = json.loads(subprocess.run([sys.executable, J, "--check", "--cwd", T, "--session", "c2"], capture_output=True, text=True, env=ENV).stdout)
expect("--check in a folder with no branch is not nothing-left", nogit["done"] is False and nogit["row"] is None)

# R17 and R19: records made for an older head of this PR
old = "0" * 40
def stale_records(**stages):
    os.makedirs(os.path.join(STATE, "model-guard"), exist_ok=True)
    json.dump({"dev-skills#" + old: {k: {"by": "x", "pr": "5"} for k in stages}}, open(os.path.join(STATE, "model-guard", "stage-records.json"), "w"))
stale_records(review=1, qa=1)
check("R17 reviewed on an older head", run(sid="n7"), 2, "re-review the new head", row="R17")
records(review=1); stale_records(qa=1); db = json.load(open(os.path.join(STATE, "model-guard", "stage-records.json"))); db["dev-skills#" + git("rev-parse", "HEAD")] = {"review": {"by": "x"}}; json.dump(db, open(os.path.join(STATE, "model-guard", "stage-records.json"), "w"))
check("R19 QA on an older head", run(sid="n7b"), 2, "rerun the affected rows", row="R19")
records(review=1, qa=1)
check("R17 and R19 quiet when the head has its records", run(sid="n7c"), 2, "merge it yourself", row="R21.merge")

# R31: governance
setup_green("feat/gov", ("hooks/x.py",)); json.dump({}, open(os.path.join(STATE, "model-guard", "stage-records.json"), "w"))
check("R31 governance without a review record", run(sid="n8"), 2, "line by line", row="R31")
records(review=1, qa=1); check("R31 satisfied: dev merge", run(sid="n8b"), 2, "merge it yourself", row="R21.merge")

# R29: docs-only change, unpushed
git("checkout", "-q", "-B", "feat/doc", "main"); git("push", "-qf", "-u", "origin", "feat/doc"); os.makedirs(os.path.join(WORK, "docs"), exist_ok=True)
open(os.path.join(WORK, "docs", "x.md"), "w").write("d\n"); git("add", "."); git("commit", "-qm", "doc"); os.path.exists(PR) and os.remove(PR)
check("R29 docs profile", run(sid="n9"), 2, "docs profile", row="R29")
git("push", "-q"); pr(); records(review=1); check("docs lane: review and green CI are enough, no qa record asked for", run(sid="n9q"), 2, "merge it yourself", row="R21.merge")
os.path.exists(PR) and os.remove(PR)

# R24: a version tag on the base branch that the remote does not have
git("checkout", "-q", "main"); git("tag", "v9.9")
check("R24 tag not pushed", run(sid="n10"), 2, "ask the owner for the push", row="R24")
git("push", "-q", "origin", "v9.9"); check("R24 tag pushed", run(sid="n10b"), 0)
git("tag", "-d", "v9.9")

# ---- found by the Gemini review (round 1 and 2) ----
setup_green("feat/r2")
git("checkout", "-q", "main"); git("tag", "v1.0"); git("tag", "v1.0.1"); git("push", "-q", "origin", "v1.0.1")
check("R24 an unpushed v1.0 is not hidden by a pushed v1.0.1", run(sid="g1"), 2, "v1.0", row="R24")
git("remote", "set-url", "origin", os.path.join(T, "gone.git"))
check("R24 offline origin: no guess, the turn ends", run(sid="g1b"), 0)
git("remote", "set-url", "origin", os.path.join(T, "origin.git")); git("tag", "-d", "v1.0"); git("tag", "-d", "v1.0.1")
git("checkout", "-q", "feat/r2")
stale_records(review=1, qa=1); pr(checks=(("ci", "FAILURE"),))
check("R17 does not preempt red CI", run(sid="g2"), 2, "CI is red", row="R32.ci_red")
pr(checks=(("ci", None),)); check("R17 does not preempt a running CI", run(sid="g2b"), 2, "monitor", row="R07")
pr(); records(review=1, qa=1)
git("checkout", "-q", "-B", "feat/gov2", "main"); os.makedirs(os.path.join(WORK, "hooks"), exist_ok=True); open(os.path.join(WORK, "hooks", "y.py"), "w").write("y"); git("add", "."); git("commit", "-qm", "g"); git("push", "-qf", "-u", "origin", "feat/gov2")
json.dump({}, open(os.path.join(STATE, "model-guard", "stage-records.json"), "w")); pr(checks=(("ci", "FAILURE"),))
check("R31 does not preempt red CI", run(sid="g3"), 2, "CI is red", row="R32.ci_red")
pr(); records(review=1, qa=1); git("checkout", "-q", "feat/r2")
# a delegate that never started is R11, not R10; a relative -o path is the checkout's; without -o only the harness file is known
check("R11 before R10 for a delegate that never started", run(delegate(8 * 60), sid="g4"), 2, "no worker process", row="R11")
REL = [PROMPT, tool_id("Bash", {"command": "codex exec -o rel.out 'task' </dev/null", "run_in_background": True}, "d3", 8 * 60)]
open(os.path.join(WORK, "rel.out"), "w").write("output"); check("a relative -o file in the checkout counts as output", run(REL, cwd=WORK, sid="g5", env=ENV), 2, "merge it yourself", row="R21.merge")
os.remove(os.path.join(WORK, "rel.out"))
# round 3: a live delegate with a relative -o is found by the raw argument in /proc, not by the resolved path
REL2 = [PROMPT, tool_id("Bash", {"command": "codex exec -o rel2.out 'task' </dev/null", "run_in_background": True}, "d3b", 8 * 60)]
lp = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "codex exec -o rel2.out"])
check("a live delegate with a relative -o is quiet (R10), not never-started (R11)", run(REL2, cwd=WORK, sid="g5b", env=ENV), 2, "wrote nothing", row="R10.quiet")
lp.kill(); lp.wait()
check("the same delegate once its process is gone is R11", run(REL2, cwd=WORK, sid="g5c", env=ENV), 2, "no worker process", row="R11")
HARNESS = os.path.join(T, "harness.output"); open(HARNESS, "w").close()
NOO = [PROMPT, tool_id("Bash", {"command": "agy --model x --print='review' </dev/null", "run_in_background": True}, "d4", 6 * 60),
       {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "d4", "content": "Command running in background with ID: b1. Output is being written to: %s. You will be notified" % HARNESS}]}}]
check("no -o: a buffering review is quiet (R10), never 'never started' (R11)", run(NOO, sid="g6"), 2, "wrote nothing for 6 min", row="R10.quiet")
# the cap counts per head: a new commit is progress and starts the count again
open(os.path.join(WORK, "a.txt"), "a").write("cap\n")
for i in range(4): last = run(sid="cap")
check("cap holds on one head", last, 0)
git("commit", "-qam", "progress"); open(os.path.join(WORK, "a.txt"), "a").write("more\n")
check("a new head resets the cap", run(sid="cap"), 2, "uncommitted", row="R32.dirty"); git("reset", "-q", "--hard", "HEAD~1")

# the ladder, the cap and the audit line
git("checkout", "-q", "feat/x")

git("checkout", "-q", "feat/x"); os.path.exists(PR) and os.remove(PR)
open(os.path.join(WORK, "a.txt"), "a").write("ladder\n")
r1, r2, r3, r4 = (run(sid="lad") for _ in range(4))
check("ladder 1", r1, 2, "Next step", row="R32.dirty"); check("ladder 2 says which reminder", r2, 2, "Reminder 2 of 3 for R32")
check("ladder 3 is the last and points to the owner", r3, 2, "last reminder: if you cannot take it, end the turn with wrap_up"); check("ladder 4 lets it stop", r4, 0)
git("checkout", "-q", "--", ".")
line = json.loads(open(AUD).read().splitlines()[-1])
expect("audit line: row, time, facts, result", {"row", "time", "facts", "result"} <= set(line) and line["result"] == "allow (cap)" and "dirty" in line["facts"])

# ---- R23 and R28 built (owner, 2026-12-04): smoke after a deploying merge; open decisions before the build ----
setup_green("feat/r23"); SR = os.path.join(STATE, "model-guard", "stage-records.json")
pr(state="MERGED", base="develop", repo="example-app"); records(repo="example-app", review=1, qa=1)
check("R23 merged into a base that deploys, no smoke yet", run(sid="r23a"), 2, "no smoke is recorded", row="R23")
check("R23 says smoke comes after the merge and names the record command", run(sid="r23b"), 2, "record smoke 5 --sha " + git("rev-parse", "HEAD"), row="R23")
records(repo="example-app", review=1, qa=1, smoke=1); check("R23 not once smoke is recorded", run(sid="r23c"), 0, row="R33.closed")
records(repo="example-app", review=1, qa=1); pr(state="MERGED", base="main", repo="example-app"); check("a PROD merge is not R23", run(sid="r23d"), 0, row="R34.check")
pr(state="MERGED", base="develop"); check("R23 not for a repo with no deploy", run(sid="r23e"), 0, row="R33.closed")
pr(state="OPEN", base="develop", repo="example-app"); r = run(sid="r23f"); expect("R23 not before the merge: row %s" % last_row(), last_row() != "R23")
pr(state="CLOSED", base="develop", repo="example-app"); check("R23 not for a PR closed without merging", run(sid="r23h"), 0, row="R33.closed")
pr(state="MERGED", base="develop", repo="example-app"); merged = git("rev-parse", "HEAD"); open(os.path.join(WORK, "src.txt"), "a").write("after\n"); git("commit", "-qam", "after merge")
check("R23 names the merged PR head, not a later local commit", run(sid="r23i"), 2, "record smoke 5 --sha " + merged, row="R23"); git("reset", "-q", "--keep", "HEAD~1")
pr(state="MERGED", base="develop", repo="example-app"); check("R23 not while the owner is asked", run([PROMPT, tool("mcp__ccd_turn__wrap_up", {"ask": "Smoke now?", "recap": "x"})], sid="r23g"), 0, row="R33.waiting_owner")

# ---- R34: Owner check stage after a PROD merge ----
pr(state="MERGED", base="main", repo="example-app"); records(repo="example-app", review=1, qa=1)
r34_1 = run(sid="r34a")
check("R34 merge into a PROD base, no owner check", r34_1, 0, row="R34.check")
expect("R34 is never a block", r34_1.stderr == "")
d34 = cli()
expect("R34 cli fields", d34["stage"] == "owner" and d34["needs_owner"] is True and d34["done"] is False and d34["next"] is None and "smoke PROD" in (d34.get("owner_step") or ""))
records(repo="example-app", review=1, qa=1, asked=1, owner=1)
check("R34 the release approval is not an owner check", run(sid="r34b"), 0, row="R34.check")
records(repo="example-app", review=1, qa=1, ownercheck=1)
check("R34 with the ownercheck record the Feature is done", run(sid="r34c"), 0, row="R34.signed")
d34s = cli()
expect("R34 signed cli fields", d34s["done"] is True and d34s["stage"] == "owner" and d34s["needs_owner"] is False)
pr(state="MERGED", base="develop", repo="example-app"); records(repo="example-app", review=1, qa=1, smoke=1)
check("R34 not for a merge into a base that does not reach PROD", run(sid="r34d1"), 0, row="R33.closed")
pr(state="MERGED", base="main", repo="dev-skills"); records(repo="dev-skills", review=1, qa=1)
check("R34 not for a plain repo merge", run(sid="r34d2"), 0, row="R33.closed")
pr(state="MERGED", base="main", repo="example-app"); records(repo="example-app", review=1, qa=1)
open(os.path.join(WORK, "src.txt"), "a").write("dirty\n")
check("R34 not while the tree is dirty", run(sid="r34e"), 2, "uncommitted", row="R32.dirty")
git("checkout", "-q", "--", ".")
check("R34 sits before R33 with a waiting session", run([PROMPT, tool("mcp__ccd_session__start_session", {"wake_when_done": True, "prompt": "x"})], sid="r34h"), 0, row="R34.check")
# --branch: the session's registered Feature, not the folder's checkout (the 2026-12-05 Hebrew miss)
feat = git("branch", "--show-current"); git("checkout", "-qb", "docs/other"); git("commit", "-q", "--allow-empty", "-m", "other")
db = cli(branch=feat)
expect("--branch judges the registered branch's merged PROD PR while another branch is checked out", db["stage"] == "owner" and db["needs_owner"] is True)
expect("a --branch led by '-' is ignored", cli(branch="--help")["stage"] == cli()["stage"])
head = git("rev-parse", feat); git("branch", "-qD", feat)
expect("a deleted local branch falls back to the PR head", cli(branch=feat)["stage"] == "owner")
git("checkout", "-q", "-b", feat, head); git("commit", "-q", "--allow-empty", "-m", "pushed later"); git("push", "-qf", "origin", feat); pr(state="MERGED", base="main", repo="example-app")
git("checkout", "-q", "docs/other"); git("branch", "-qf", feat, head)
expect("a local branch left behind its pushed head is judged on the pushed head", cli(branch=feat)["stage"] == "owner")
git("checkout", "-q", feat); git("reset", "-q", "--hard", "origin/" + feat); git("branch", "-qD", "docs/other"); records(repo="example-app", review=1, qa=1)
git("checkout", "-qB", "develop"); pr(state="MERGED", base="main", repo="example-app"); records(repo="example-app", review=1, qa=1)
check("R34 on a checkout of develop (a BASE branch)", run(sid="r34f1"), 0, row="R34.check")
git("commit", "--allow-empty", "-qm", "moved"); git("push", "-qf", "-u", "origin", "develop")
r34_moved = run(sid="r34f2")
expect("R34 not once develop moved past PR head", r34_moved.returncode == 0 and cli()["row"] is None)
git("checkout", "-q", "feat/r23")

setup_green("feat/r28", ("src.txt", "docs/plan.md"))
open(os.path.join(WORK, "docs", "plan.md"), "w").write("# Plan\n- OPEN DECISION: cap the list at 100 or no cap?\n  * OPEN DECISION: which base?\nThe marker is `OPEN DECISION:` (not a decision).\n")
open(os.path.join(WORK, "x.py"), "w").write("OPEN DECISION: in code, not counted\n")
git("add", "."); git("commit", "-qm", "plan"); git("push", "-q"); pr(); records(review=1, qa=1)
check("R28 open decisions before the build", run(sid="r28a"), 2, "2 open decision(s) marked `OPEN DECISION:` in docs/plan.md", row="R28")
check("R28 comes before the merge step", run(sid="r28a2"), 2, "one batched question", row="R28")
check("R28 not while the owner is asked", run([PROMPT, tool("mcp__ccd_turn__wrap_up", {"ask": "Cap at 100?", "recap": "x"})], sid="r28b"), 0, row="R33.waiting_owner")
open(os.path.join(WORK, "docs", "plan.md"), "w").write("# Plan\n- DECIDED (owner, 2026-12-04): no cap\n  * DECIDED (owner, 2026-12-04): develop\n")
check("R28 not once answered (an uncommitted answer counts)", run(sid="r28c"), 2, "uncommitted", row="R32.dirty")
git("commit", "-qam", "decided"); git("push", "-q"); pr(); records(review=1, qa=1)
check("R28 not once answered and pushed", run(sid="r28d"), 2, "merge it yourself", row="R21.merge")
# review round 1: a spec-only branch is the docs profile and still has the ready gate; an old marker on the base is not this Feature's; a ':' in a path
setup_green("feat/r28s", ("docs/spec.md",)); open(os.path.join(WORK, "docs", "spec.md"), "w").write("- OPEN DECISION: which base?\n")
git("commit", "-qam", "spec"); git("push", "-q"); pr(); records(review=1, qa=1)
check("R28 on a spec-only (docs) branch", run(sid="r28e"), 2, "1 open decision(s)", row="R28")
git("checkout", "-q", "main"); os.makedirs(os.path.join(WORK, "docs"), exist_ok=True); open(os.path.join(WORK, "docs", "old.md"), "w").write("OPEN DECISION: from long ago\n"); git("add", "."); git("commit", "-qm", "old"); git("push", "-q", "origin", "main")
setup_green("feat/r28o"); check("R28 not for a marker the branch did not touch", run(sid="r28f"), 2, "merge it yourself", row="R21.merge")
setup_green("feat/r28c", ("docs/a:b.md",)); open(os.path.join(WORK, "docs", "a:b.md"), "w").write("* OPEN DECISION: colon\n"); git("commit", "-qam", "c"); git("push", "-q"); pr(); records(review=1, qa=1)
check("R28 a ':' in the path is read whole", run(sid="r28g"), 2, "in docs/a:b.md", row="R28")
git("checkout", "-q", "feat/x")


# a broken table fails open, never blocks
open(os.path.join(WORK, "a.txt"), "a").write("broken\n")
def with_table(text, sid):
    p = os.path.join(T, "t-%s.json" % sid); open(p, "w").write(text); return run(sid=sid, env=dict(ENV, SDLC_JUDGE_TABLE=p))
good = json.load(open(os.path.join(os.path.dirname(J), "sdlc-table.json")))
def mutate(f):
    t = json.loads(json.dumps(good)); f(t); return json.dumps(t)
check("table: unparseable", with_table("{nope", "t1"), 0)
last = json.loads(open(AUD).read().splitlines()[-1])
expect("audit of a broken table", last["row"] == "table" and "broken table" in last["result"])
check("table: unknown placeholder in a next step", with_table(mutate(lambda t: [r.update(next=r["next"] + " {nope}") for r in t["rows"] if r["id"] == "R29"]), "t1b"), 0)
expect("audit of an unknown placeholder", "unknown {nope}" in json.loads(open(AUD).read().splitlines()[-1])["result"])
check("table: missing file", run(sid="t2", env=dict(ENV, SDLC_JUDGE_TABLE=os.path.join(T, "none.json"))), 0)
check("table: unknown fact in a wave 1 row", with_table(mutate(lambda t: [r["match"].append("nonsense") for r in t["rows"] if r["id"] == "R04"]), "t3"), 0)
check("table: a row without next", with_table(mutate(lambda t: [(r.pop("variants"), r.pop("next")) for r in t["rows"] if r["id"] == "R32"]), "t4"), 0)
check("table: duplicate id", with_table(mutate(lambda t: t["rows"].append(dict(t["rows"][0]))), "t5"), 0)
check("table: bad threshold", with_table(mutate(lambda t: [r["match"].append("delegate_quiet_min>=nope") for r in t["rows"] if r["id"] == "R10"]), "t6"), 0)
check("table: good copy still blocks", with_table(json.dumps(good), "t7"), 2, "uncommitted", row="R32.dirty")
check("table: a wave 2 row without a match is not evaluated", with_table(mutate(lambda t: [(r.pop("match"), r.update(next="x {nope}", cap=1)) for r in t["rows"] if r["id"] == "R28"]), "t8"), 2, "uncommitted", row="R32.dirty")
check("table: a built wave 2 row is checked like wave 1", with_table(mutate(lambda t: [r["match"].append("no_such_fact") for r in t["rows"] if r["id"] == "R01"]), "t8b"), 0)
check("table: R34 variant with a bad fact fails open", with_table(mutate(lambda t: [r["match"].append("no_such_fact") for r in t["rows"] if r["id"] == "R34"]), "t8c"), 0)
check("table: skill rows are not evaluated", with_table(mutate(lambda t: [r.update(match=["dirty"], next="x") for r in t["rows"] if r["id"] == "R03"]), "t9"), 2, "uncommitted", row="R32.dirty")
git("checkout", "-q", "--", ".")

# the table: 34 rows, 17 + 6 judge, 11 skill; every wave 1 judge row has a test above; every skill row is wording in its skill
rows = good["rows"]
shape = (len(rows), sum(r["enforce"] == "judge" and r["wave"] == 1 for r in rows), sum(r["enforce"] == "judge" and r["wave"] == 2 for r in rows), sum(r["enforce"] == "skill" for r in rows))
expect("table shape 34 = 17 + 6 judge + 11 skill: %s" % (shape,), shape == (34, 17, 6, 11))
untested = sorted(r["id"] for r in rows if r["enforce"] == "judge" and "match" in r and r["id"] not in SEEN)
expect("every evaluated judge row has a test: %s" % untested, not untested)
expect("wave 2 built: all six", sorted(r["id"] for r in rows if r["wave"] == 2 and "match" in r) == ["R01", "R02", "R08", "R16", "R23", "R28"])
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(J)))
for r in rows:
    if r["enforce"] == "skill":
        expect("skill row %s is wording in skills/%s" % (r["id"], r["skill"]), r["id"] in open(os.path.join(ROOT, "skills", r["skill"], "SKILL.md")).read())
ts_src = open(os.path.join(ROOT, "mods", "manager-watch", "hooks", "register.tsx")).read()
r10 = next(r for r in rows if r["id"] == "R10")["thresholds"]
expect("the watchdog's constants equal the table's R10 thresholds and cap", ("const STALL = %d * 60_000" % r10["quiet_min"]) in ts_src and ("const STUCK = %d * 60_000" % r10["stuck_min"]) in ts_src and "const CAP = 3" in ts_src)
r11 = next(r for r in rows if r["id"] == "R11")["thresholds"]
expect("R10 and R11 share one start grace (R10 evaluates the fact first and the result is cached)", r10["start_grace_min"] == r11["start_grace_min"])
expect("README names the table", "sdlc-table.json" in open(os.path.join(ROOT, "hooks", "README.md")).read())
print("sdlc-judge: %d/%d ok" % (n - bad, n)); sys.exit(1 if bad else 0)

