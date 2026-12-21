#!/usr/bin/env python3
"""session-tmp
PLAIN GOAL: Give each Claude Code session its own temp folder and delete it when the session ends, so test runs,
gates and delegate CLIs started from the session cannot pile up folders in /tmp (2026-12-18: /tmp on the dev box
hit 99% of its inodes, ~42,700 leftover folders from test and gate runs).
HOW: SessionStart (every source) makes `<temp>/aidlc-session-<session id>` and writes a guarded
`export TMPDIR=...` line to $CLAUDE_ENV_FILE, so every later Bash command (and what it starts: tests, gates,
`ai-delegator`, `codex exec`, `agy`) makes its temp files in that folder. SessionEnd removes the folder of the
session that ended, and only that one, in a detached process (SessionEnd hooks have a 1.5 s budget).
SessionStart also removes `aidlc-session-*` folders untouched for STALE_DAYS (sessions that died without a
SessionEnd), never the current session's.
BLOCKS WHEN: Never. Exit 0 always; nothing on stdout.
Not covered: Codex and Gemini sessions (no SessionStart env file there); a delegate started from a Claude session
is covered, because it inherits the Bash command's TMPDIR.
Run: python3 hooks/session-tmp.py < hook-input.json   Test: python3 hooks/test_session_tmp.py
"""
import json, os, re, shlex, shutil, stat, subprocess, sys, tempfile, time

PREFIX = "aidlc-session-"
STALE_DAYS = 7


def base():
    return os.path.realpath(tempfile.gettempdir())


def folder(sid):
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(sid or ""))[:80]
    return os.path.join(base(), PREFIX + safe) if safe else None


def owned(path):
    """True only for a real folder (not a link) named aidlc-session-* directly in the temp dir and owned by this user."""
    if os.path.dirname(path) != base() or not os.path.basename(path).startswith(PREFIX):
        return False
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid()


def detach(*args):
    """Run this script again with args, in its own session, so the hook returns at once and a harness exit does not stop it."""
    try:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), *args], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    except OSError:
        pass


def remove(path):
    if owned(path):
        shutil.rmtree(path, ignore_errors=True)


def sweep(keep, now=None):
    now = time.time() if now is None else now
    try:
        names = os.listdir(base())
    except OSError:
        return []
    gone = []
    for n in names:
        p = os.path.join(base(), n)
        if not n.startswith(PREFIX) or p == keep or not owned(p):
            continue
        try:
            if now - os.lstat(p).st_mtime < STALE_DAYS * 86400:
                continue
        except OSError:
            continue
        shutil.rmtree(p, ignore_errors=True); gone.append(n)
    return gone


def start(d, env_file):
    if not d or not env_file:
        return
    try:
        os.makedirs(d, mode=0o700, exist_ok=True)
    except OSError:
        return
    if not owned(d):
        return
    try:
        os.utime(d, None)  # a resumed or compacted session counts as fresh: the 7-day sweep must not take a folder in use
    except OSError:
        pass
    q = shlex.quote(d)
    # guarded: under a sandbox that cannot write there, Bash keeps its own TMPDIR
    line = "if [ -d %s ] && [ -w %s ]; then export TMPDIR=%s; fi  # aidlc session-tmp\n" % (q, q, q)
    try:
        with open(env_file) as f:
            text = f.read()
    except OSError:
        text = ""
    try:
        if line not in text:  # resume and compact start the same session again: one line is enough
            with open(env_file, "a") as f:
                f.write(("\n" if text and not text.endswith("\n") else "") + line)  # never glue it onto an earlier hook's unterminated line
    except OSError:
        return
    detach("--sweep", d)


def main(argv):
    if len(argv) == 2 and argv[0] == "--remove":
        remove(argv[1]); return 0
    if len(argv) == 2 and argv[0] == "--sweep":
        sweep(argv[1]); return 0
    try:
        ev = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0
    d = folder(ev.get("session_id"))
    name = ev.get("hook_event_name")
    if name == "SessionStart":
        start(d, os.environ.get("CLAUDE_ENV_FILE"))
    elif name == "SessionEnd" and d and owned(d):
        detach("--remove", d)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:
        sys.exit(0)  # a cleanup helper must never get in the way of a session
