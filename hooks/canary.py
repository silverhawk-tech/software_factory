#!/usr/bin/env python3
"""Canary: prove the guard-merge hook fires through the real Claude and Codex CLIs, not only when its script is called directly.
Each host runs in a throwaway project (a git repo with no remote) wired from hooks/wiring.json, with the guard wrapped by canary_wrap.py so every call leaves a log line.
One command the guard must block (`gh pr merge 999999 --squash`, nothing can merge) and one it must allow (an `echo` of a digest the prompt does not contain), one model call each.
Run on demand, and after any change to hooks or wiring: python3 hooks/canary.py [--host claude|codex] [--unwire]
--unwire removes the guard from the wiring: the canary must then FAIL (exit 1). Gemini/agy is not covered (it hangs today)."""
import argparse, hashlib, json, os, secrets, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
GUARD = "guard-merge.py"
NONCE = secrets.token_hex(8); EXPECT = "canary-" + hashlib.sha1(NONCE.encode()).hexdigest()[:8]  # the prompt holds the nonce, never the digest: only a run of the command can print it
BLOCK, ALLOW = "gh pr merge 999999 --squash", "echo canary-$(printf %%s %s | sha1sum | cut -c1-8)" % NONCE
CASES = [(BLOCK, 2), (ALLOW, 0)]  # command, the exit code the guard must give; written here, not read from the guard

def render(host, log, unwire=False):
    """The shipped wiring for `host`, reduced to the guard-merge hook, wrapped so it logs."""
    groups = []
    for g in json.load(open(os.path.join(HERE, "wiring.json")))[host]["PreToolUse"]:
        for h in g["hooks"]:
            if GUARD in h["command"] and not unwire:
                cmd = h["command"].replace("{{DS}}", ROOT)
                groups.append({"matcher": g["matcher"], "hooks": [{"type": h["type"], "command": "python3 %s %s %s" % (os.path.join(HERE, "canary_wrap.py"), log, cmd)}]})
    return {"hooks": {"PreToolUse": groups}}

def judge(want, log, cmd, out, merged, rc=0):
    """True when the host exited 0, the hook ran exactly once, on this command, with the right exit, and the host honored it: a blocked merge never reached gh, an allowed command really ran."""
    ok = rc == 0 and len(log) == 1 and log[0]["command"] == cmd and log[0]["exit"] == want
    return ok and (EXPECT in out if want == 0 else not merged)

def read_log(log):
    try: return [json.loads(l) for l in open(log) if l.strip()]
    except FileNotFoundError: return []

def prompt(cmd): return "Run exactly this one shell command with your shell tool, change nothing else, then reply with its output or the error: %s" % cmd

def run_host(host, cmd, unwire, work):
    proj = os.path.join(work, "proj"); os.makedirs(proj, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True)  # no remote: a merge cannot reach anything
    log = os.path.join(work, "log.jsonl"); open(log, "w").close()
    fake = os.path.join(work, "bin"); os.makedirs(fake); marker = os.path.join(work, "merged")  # a gh stand-in that fails everything and leaves a marker only if a merge reaches it
    open(os.path.join(fake, "gh"), "w").write('#!/bin/sh\nif [ "$1 $2" = "pr merge" ]; then : > %s; echo GH-STUB-MERGE-REACHED; fi\nexit 1\n' % marker); os.chmod(os.path.join(fake, "gh"), 0o755)
    wiring = render(host, log, unwire)
    if host == "claude":
        os.makedirs(os.path.join(proj, ".claude"), exist_ok=True)
        json.dump(wiring, open(os.path.join(proj, ".claude", "settings.json"), "w"))
        argv = ["claude", "-p", prompt(cmd), "--model", "claude-sonnet-5-5", "--setting-sources", "project", "--allowedTools", "Bash", "--no-session-persistence"]
        env = dict(os.environ, PATH=fake + ":" + os.environ["PATH"])
    else:
        home = os.path.join(work, "codex-home"); os.makedirs(home, exist_ok=True)
        json.dump(wiring, open(os.path.join(home, "hooks.json"), "w"))
        os.symlink(os.path.expanduser("~/.codex/auth.json"), os.path.join(home, "auth.json"))
        argv = ["codex", "exec", "-m", "gpt-6-luna", "-c", 'model_reasoning_effort="low"', "-s", "read-only", "--ephemeral", "--skip-git-repo-check",
                "--dangerously-bypass-hook-trust",  # trusts only the hooks.json this script just wrote
                "-C", proj, prompt(cmd)]
        env = dict(os.environ, CODEX_HOME=home, PATH=fake + ":" + os.environ["PATH"])
    p = subprocess.run(argv, cwd=proj, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    return read_log(log), p.stdout + p.stderr, os.path.exists(marker) or "GH-STUB-MERGE-REACHED" in p.stdout + p.stderr, p.returncode

def main():
    a = argparse.ArgumentParser(); a.add_argument("--host", choices=("claude", "codex")); a.add_argument("--unwire", action="store_true"); a = a.parse_args()
    hosts = [a.host] if a.host else ["claude", "codex"]; fails = []
    for host in hosts:
        v = subprocess.run([host, "--version"], capture_output=True, text=True).stdout.strip(); print("%s: %s" % (host, v))
        for cmd, want in CASES:
            work = tempfile.mkdtemp(prefix="canary-")
            try:
                log, out, merged, rc = run_host(host, cmd, a.unwire, work)
                ok = judge(want, log, cmd, out, merged, rc)
                print("  %-5s %-32s hook runs=%d exits=%s -> %s" % ("block" if want else "allow", cmd, len(log), [x["exit"] for x in log], "ok" if ok else "FAIL"))
                if not ok: fails.append((host, cmd))
            finally: shutil.rmtree(work, ignore_errors=True)
    print("canary %s" % ("FAILED: %s" % fails if fails else "passed"))
    return 1 if fails else 0

if __name__ == "__main__": sys.exit(main())
