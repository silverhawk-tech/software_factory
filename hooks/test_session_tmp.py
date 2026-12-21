#!/usr/bin/env python3
"""Self-check for session-tmp (per-session TMPDIR) and testtmp (per-test-run temp root). Run: python3 hooks/test_session_tmp.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, signal, subprocess, sys, tempfile, time

H = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(H, "session-tmp.py")
failed = 0


def check(name, got, want):
    global failed
    failed += got != want
    print("PASS" if got == want else "FAIL", name, "expected", want, "got", got)


def wait_gone(p, secs=10):
    end = time.time() + secs
    while os.path.exists(p) and time.time() < end: time.sleep(0.05)
    return not os.path.exists(p)


def hook(tmp, ev, env_file=None):
    env = dict(os.environ, TMPDIR=tmp)
    env.pop("CLAUDE_ENV_FILE", None)
    if env_file: env["CLAUDE_ENV_FILE"] = env_file
    return subprocess.run([sys.executable, HOOK], input=json.dumps(ev), capture_output=True, text=True, env=env, timeout=30)


def bash_tmpdir(env_file, tmp):  # what a Bash command of the session sees: the env file runs before the command
    return subprocess.run(["bash", "-c", '. "$1"; mktemp -d', "x", env_file], capture_output=True, text=True, env=dict(os.environ, TMPDIR=tmp)).stdout.strip()


# 1. start makes the folder and the env file points TMPDIR at it; temp files of a Bash command land inside
T = os.path.realpath(tempfile.mkdtemp()); ef = os.path.join(tempfile.mkdtemp(), "env")
r = hook(T, {"hook_event_name": "SessionStart", "source": "startup", "session_id": "abc-123"}, ef)
D = os.path.join(T, "aidlc-session-abc-123")
check("start: exit 0, no stdout", (r.returncode, r.stdout), (0, ""))
check("start: folder made, private", (os.path.isdir(D), oct(os.stat(D).st_mode & 0o777)), (True, "0o700"))
check("start: a Bash command's mktemp lands in the session folder", os.path.dirname(bash_tmpdir(ef, T)), D)
check("start again (resume/compact): same folder, still exit 0", (hook(T, {"hook_event_name": "SessionStart", "source": "resume", "session_id": "abc-123"}, ef).returncode, os.path.isdir(D)), (0, True))

# 2. the folder is not writable (a sandbox): Bash keeps its own TMPDIR
os.chmod(D, 0o500)
if os.access(D, os.W_OK):
    print("SKIP unwritable folder: running as root")
else:
    made = bash_tmpdir(ef, T)  # lands straight in T (TMPDIR left alone): check it, then remove it so the listing at step 4 stays clean
    check("unwritable session folder: TMPDIR left alone", os.path.dirname(made), T)
    if os.path.dirname(made) == T: os.rmdir(made)
os.chmod(D, 0o700)

# 3. no CLAUDE_ENV_FILE: nothing made
r = hook(T, {"hook_event_name": "SessionStart", "session_id": "noenv"})
check("no env file: no folder", (r.returncode, os.path.exists(os.path.join(T, "aidlc-session-noenv"))), (0, False))

# 4. end removes only that session's folder, with its contents, even a big one
other = os.path.join(T, "aidlc-session-other"); os.makedirs(other)
for i in range(2000): os.makedirs(os.path.join(D, "tmp%04d" % i, "x"))
t0 = time.time(); r = hook(T, {"hook_event_name": "SessionEnd", "reason": "other", "session_id": "abc-123"}); took = time.time() - t0
check("end: returns inside the 1.5 s SessionEnd budget", (r.returncode, took < 1.5), (0, True))
check("end: the session folder is removed", wait_gone(D), True)
check("end: another session's folder stays", os.path.isdir(other), True)
check("end: other temp entries stay", sorted(os.listdir(T)), ["aidlc-session-other"])

# 5. end never removes something it does not own: a link, a name outside the pattern, a path outside the temp dir
outside = tempfile.mkdtemp(); keep = os.path.join(outside, "keep"); open(keep, "w").write("x")
os.symlink(outside, os.path.join(T, "aidlc-session-link"))
hook(T, {"hook_event_name": "SessionEnd", "session_id": "link"}); time.sleep(0.5)
check("end: a link named like a session folder is not followed", (os.path.islink(os.path.join(T, "aidlc-session-link")), os.path.exists(keep)), (True, True))
hook(T, {"hook_event_name": "SessionEnd", "session_id": "../" + os.path.basename(outside)}); time.sleep(0.5)
check("end: a session id with ../ cannot reach outside", os.path.exists(keep), True)
subprocess.run([sys.executable, HOOK, "--remove", outside], env=dict(os.environ, TMPDIR=T))
check("--remove refuses a path outside the temp dir", os.path.exists(keep), True)
os.unlink(os.path.join(T, "aidlc-session-link"))

# 6. start sweeps session folders untouched for STALE_DAYS, never fresh ones or the current one
old = os.path.join(T, "aidlc-session-old"); os.makedirs(os.path.join(old, "x"))
long_ago = time.time() - 8 * 86400; os.utime(old, (long_ago, long_ago))
cur = os.path.join(T, "aidlc-session-new"); os.makedirs(os.path.join(cur, "x")); os.utime(cur, (long_ago, long_ago))  # the current session's own folder is stale too: it must still stay
ef3 = os.path.join(tempfile.mkdtemp(), "env")
hook(T, {"hook_event_name": "SessionStart", "session_id": "new"}, ef3)
hook(T, {"hook_event_name": "SessionStart", "source": "resume", "session_id": "new"}, ef3)
check("start: the folder timestamp is refreshed (a resumed session is not stale)", os.lstat(cur).st_mtime > long_ago + 86400, True)
ef4 = os.path.join(tempfile.mkdtemp(), "env"); open(ef4, "w").write("export A=1")  # an earlier hook left no final newline
hook(T, {"hook_event_name": "SessionStart", "session_id": "new"}, ef4)
check("start: the env line is not glued onto an unterminated line", open(ef4).read().split("\n")[0], "export A=1")
check("start: the env line is written once across resume", open(ef3).read().count("aidlc session-tmp"), 1)
check("start: a stale session folder is swept", wait_gone(old), True)
check("start: a fresh session folder stays", os.path.isdir(other), True)
check("start: the current session folder stays even when it looked stale (touched at start and kept by the sweep)", os.path.isdir(os.path.join(T, "aidlc-session-new")), True)

# 7. bad input never fails the hook
for raw in ("", "not json", json.dumps({"hook_event_name": "SessionEnd"})):
    p = subprocess.run([sys.executable, HOOK], input=raw, capture_output=True, text=True, env=dict(os.environ, TMPDIR=T))
    check("bad input %r: exit 0" % raw[:12], p.returncode, 0)

# 8. testtmp: a test run leaves nothing, also when it fails, raises or is stopped with SIGTERM
S = tempfile.mkdtemp()
def child(code, sig=None):
    p = subprocess.Popen([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import testtmp, tempfile, time\n" % H + code],
                         env=dict(os.environ, TMPDIR=S), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    if sig:
        p.stdout.readline(); p.send_signal(sig)
    p.wait(timeout=30)
    return p.returncode
child("tempfile.mkdtemp(); tempfile.mkdtemp(prefix='dscfg-')")
check("testtmp: a passing run leaves nothing", os.listdir(S), [])
child("tempfile.mkdtemp(); sys.exit(1)")
check("testtmp: a failing run leaves nothing", os.listdir(S), [])
child("tempfile.mkdtemp(); raise RuntimeError('boom')")
check("testtmp: an uncaught error leaves nothing", os.listdir(S), [])
rc = child("tempfile.mkdtemp(); print('ready', flush=True); time.sleep(30)", signal.SIGTERM)
check("testtmp: SIGTERM leaves nothing and still ends by the signal", (os.listdir(S), rc), ([], -signal.SIGTERM))
child("import os, subprocess; subprocess.run([sys.executable, '-c', 'import tempfile; tempfile.mkdtemp()'])")
check("testtmp: a child process's temp dirs go too (TMPDIR is inherited)", os.listdir(S), [])
# a run killed with SIGKILL cannot clean up; the next run removes its root once it is old
dead = os.path.join(S, "aidlc-test-999999999-zz"); os.makedirs(os.path.join(dead, "x")); os.utime(dead, (long_ago, long_ago))
fresh_dead = os.path.join(S, "aidlc-test-999999998-zz"); os.makedirs(fresh_dead)
live = os.path.join(S, "aidlc-test-%d-zz" % os.getpid()); os.makedirs(live); os.utime(live, (long_ago, long_ago))
child("pass")
check("testtmp: an old root of a dead run is swept; a new one and a live run's stay", sorted(os.listdir(S)), sorted([os.path.basename(fresh_dead), os.path.basename(live)]))

# 9. every hook self-check imports testtmp before it makes any temp dir (a new test that forgets would leak again)
import glob, re
late = []
for t in sorted(glob.glob(os.path.join(H, "test_*.py"))):
    lines = open(t, encoding="utf-8").read().splitlines()
    idx = next((i for i, l in enumerate(lines) if l.startswith("import testtmp")), None)
    # before it: no temp-dir call and no testcfg anywhere in the code (comments and docstrings excepted by the first-line rule), not only on import lines
    if idx is None or any(re.search(r"mkdtemp|mkstemp|TemporaryDirectory|NamedTemporaryFile|testcfg", l) for l in lines[:idx] if not l.lstrip().startswith("#")): late.append(os.path.basename(t))
check("every hooks/test_*.py imports testtmp first", late, [])

sys.exit(1 if failed else 0)
