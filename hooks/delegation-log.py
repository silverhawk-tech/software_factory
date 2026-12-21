#!/usr/bin/env python3
"""delegation-log
PLAIN GOAL: Record every delegation (ai-delegator MCP call, or a CLI `codex exec` / `agy` run in Bash) to a local JSONL log for retro analysis.
LOGS WHEN: PostToolUse (and PostToolUseFailure, for a CLI run that crashed) on mcp__ai-delegator__delegate_* and Bash; always exits 0 and prints nothing on success.
A CLI row is a receipt: id, branch, provider, model, reasoning, status (ran / crashed / timed_out / background = only the launch was seen), duration, output path. Never the prompt or the output; the verdict stays null (gate verdict is read from the output file, not here).
With the argument `pre` (wire it as PreToolUse on the same matcher) it only stamps the start time by tool_use_id, so the row gets a duration for every provider.
See hooks/README.md for the full guide.
"""
import fcntl, json, os, re, shlex, subprocess, sys, time

DB = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "model-guard", "delegations.jsonl")
CAP = 64 * 1024 * 1024  # shortcut: a final message over 64 MiB is cut mid-JSON and logs verdict null (unknown, never wrong); saved results are ~100 KB today
STARTS = os.path.join(os.path.dirname(DB), "delegation-starts")
SAVED = os.path.realpath(os.path.expanduser("~/.claude/projects")) + os.sep

def to_text(resp):
    if resp is None: return ""
    if isinstance(resp, str): return resp
    if isinstance(resp, list):
        return "\n".join(str(x["text"]) if isinstance(x, dict) and "text" in x else (x if isinstance(x, str) else json.dumps(x)) for x in resp)
    return json.dumps(resp) if isinstance(resp, dict) else str(resp)

def stamp(tid):  # one empty file per call; its mtime is the start
    os.makedirs(STARTS, exist_ok=True)
    for f in os.listdir(STARTS):  # drop stamps of calls that never finished
        try:
            if time.time() - os.path.getmtime(os.path.join(STARTS, f)) > 86400: os.remove(os.path.join(STARTS, f))
        except OSError: pass
    open(os.path.join(STARTS, tid), "w").close()

def elapsed(tid):
    f = os.path.join(STARTS, tid)
    try: t = time.time() - os.path.getmtime(f); os.remove(f); return round(t, 1)
    except OSError: return None

def cli(cmd):  # shortcut: one receipt per Bash call, the first delegation in it; split a chained command into separate calls. (provider, tokens) of a CLI delegation in a Bash command, else None; tokens stop at the first shell operator
    for c in (cmd.split("<<")[0], cmd):  # a heredoc body is the prompt, never parsed; if cutting at << breaks the quoting, `<<` was inside a quoted prompt
        try:
            lx = shlex.shlex(c, posix=True, punctuation_chars=True); lx.whitespace_split = True; t = list(lx); break
        except ValueError: pass
    else: return None
    for i, w in enumerate(t):
        b, r = os.path.basename(w), t[i + 1:]
        seg = []
        for x in r:
            if x and set(x) <= set(";&|<>()") and x not in (">", ">>"): break
            if x == "--": break  # what follows is the prompt
            seg.append(x)
        if b == "codex" and seg[:1] == ["exec"]: return "codex", seg
        if b == "ai-delegator" and seg[:1] == ["delegate"] and len(seg) > 1: return seg[1], seg
        if b == "agy" and any(x in ("-p", "--print", "--prompt") or x.startswith(("-p=", "--print=", "--prompt=")) for x in seg): return "agy", seg
    return None

def opt(t, *names):  # the value of `--name v`, `--name=v` or `-n v`; or the target of a `> file` redirect when names has ">"
    if ">" in names:
        return opt(t, *[n for n in names if n != ">"]) or next((t[i + 1] for i, w in enumerate(t) if w in (">", ">>") and i + 1 < len(t)), None)  # the flag wins over a redirect (the redirect is the log)
    for i, w in enumerate(t):
        for n in names:
            if w == n and i + 1 < len(t): return t[i + 1]
            if w.startswith(n + "=") and n.startswith("--"): return w[len(n) + 1:]
    return None

def expand(p):  # shortcut: the hook's own env stands in for the shell's; a variable it does not have stays as written
    return os.path.expandvars(os.path.expanduser(p)) if p else p

def receipt(ev, tid, provider, t):
    cwd = ev.get("cwd") if isinstance(ev.get("cwd"), str) else ""
    try: branch = subprocess.run(["git", "-C", cwd or ".", "branch", "--show-current"], capture_output=True, text=True, timeout=5).stdout.strip() or None
    except Exception: branch = None
    cfg = next((t[i + 1].split("=", 1)[1] for i, w in enumerate(t[:-1]) if w in ("-c", "--config") and t[i + 1].startswith("model_reasoning_effort=")), None)
    r = ev.get("tool_response")
    took = elapsed(tid) if tid else None  # always consume the stamp
    if ev.get("hook_event_name") == "PostToolUseFailure": status = "timed_out" if re.search(r"time(d)? ?out", str(ev.get("error", "")), re.I) else "crashed"
    elif ev.get("tool_input", {}).get("run_in_background") or re.search(r"[^&]&\s*$", str(ev.get("tool_input", {}).get("command", ""))): status = "background"  # only the launch is seen; the end is not observed, read the output file
    elif isinstance(r, dict) and r.get("interrupted"): status = "timed_out"  # a Bash timeout or kill
    else: status = "ran"
    return {
        "time": time.time(), "kind": "cli", "id": tid, "provider": provider, "branch": branch,
        "stage": os.environ.get("AIDLC_STAGE") or None,  # shortcut: stage only when the manager exports it; no stage guessing
        "model": opt(t, "-m", "--model"), "reasoning": opt(t, "--reasoning", "--reasoning-effort", "--effort") or (cfg and cfg.strip("\"'")),
        "status": status, "duration_seconds": None if status == "background" else took,
        "out": expand(opt(t, "-o", "--output-last-message", "--out", ">")), "cwd": os.path.basename(cwd.rstrip("/")) if cwd else "",
        "tokens": None, "verdict": None,
    }

def append(rec):
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    with open(DB, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)  # a row is one short write; wait rather than lose a receipt
        f.write(json.dumps(rec) + "\n")

def main(pre=False):
    ev = json.load(sys.stdin)
    tn = ev.get("tool_name") if isinstance(ev, dict) else ""
    tid = ev.get("tool_use_id") if isinstance(ev, dict) else None; tid = tid if isinstance(tid, str) and re.fullmatch(r"[\w-]{1,128}", tid) else None
    if tn == "Bash":
        c = cli(str((ev.get("tool_input") or {}).get("command", "")))
        if not c: return
        if pre:
            if tid: stamp(tid)
        else: append(receipt(ev, tid, *c))
        return
    if not isinstance(tn, str) or not tn.startswith("mcp__ai-delegator__delegate_"): return
    if pre:
        if tid: stamp(tid)
        return
    ti = ev.get("tool_input") if isinstance(ev.get("tool_input"), dict) else {}
    R = to_text(ev.get("tool_response"))
    m = re.search(r"saved to\b[^\n]*?(/\S+?\.(?:txt|json))", R, re.I)
    if m:  # only Claude's own saved tool results, only regular files
        f = os.path.realpath(m.group(1))
        if f.startswith(SAVED) and os.path.isfile(f) and not os.path.islink(m.group(1)):
            try:
                with open(f, errors="replace") as fh:  # the tail: the final verdict is at the end
                    fh.seek(max(0, os.path.getsize(f) - CAP)); R += "\n" + fh.read()
            except OSError: pass
    took = elapsed(tid) if tid else None  # consume the stamp first, before anything can fail
    S = R.replace("\\", "")
    dm = re.search(r'"duration_seconds":\s*(\d+(?:\.\d+)?)(?=\s*[,}])', S)  # a plain JSON number only; any other form falls back to the stamp
    duration = float(dm.group(1)) if dm else took
    tm = re.search(r'"total_tokens":\s*(\d+)', S)
    if tm:
        tokens = int(tm.group(1))
    else:
        idx = S.rfind("turn.completed")
        tail = S[idx:] if idx != -1 else ""
        im, om = re.search(r'"input_tokens":\s*(\d+)', tail), re.search(r'"output_tokens":\s*(\d+)', tail)
        tokens = (int(im.group(1)) + int(om.group(1))) if (im and om) else None
    msgs, plain = [], []  # the delegate's final message: codex JSONL agent_message, agy "response", else the non-JSON lines
    for l in R.splitlines():
        try: j = json.loads(l)
        except Exception: plain.append(l); continue
        if isinstance(j, dict):
            it = j.get("item") if isinstance(j.get("item"), dict) else {}
            if it.get("type") == "agent_message" and isinstance(it.get("text"), str): msgs.append(it["text"])
            elif isinstance(j.get("response"), str): msgs.append(j["response"])
    final = msgs[-1] if msgs else "\n".join(plain)
    lines = [l for l in final.splitlines() if l.strip()]
    vm = re.fullmatch(r"[\W_]*(PASS|FAIL)(?:-with-notes)?[\W_]*", lines[-1]) if lines else None  # same rule as stage-record: the last non-empty line is the verdict alone
    cwd = ti.get("cwd") if isinstance(ti.get("cwd"), str) else (ev.get("cwd") if isinstance(ev.get("cwd"), str) else "")  # the delegate's folder, else the session's
    rec = {
        "time": time.time(),
        "provider": tn[len("mcp__ai-delegator__delegate_"):],
        "model": ti.get("model"),
        "reasoning": ti.get("reasoning"),
        "taskType": ti.get("taskType"),
        "cwd": os.path.basename(cwd.rstrip("/")) if cwd else "",
        "duration_seconds": duration,
        "tokens": tokens,
        "verdict": vm.group(1) if vm else None,
    }
    append(rec)

if __name__ == "__main__":
    try: main(pre=sys.argv[1:] == ["pre"])
    except Exception: pass
    sys.exit(0)
