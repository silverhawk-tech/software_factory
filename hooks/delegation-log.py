#!/usr/bin/env python3
"""delegation-log
PLAIN GOAL: Record every delegation (ai-delegator MCP call, or a CLI `codex exec` / `agy` run in Bash) to a local JSONL log for retro analysis.
LOGS WHEN: PostToolUse (and PostToolUseFailure, for a CLI run that crashed) on mcp__ai-delegator__delegate_* and Bash; always exits 0 and prints nothing on success.
A CLI row is a receipt: id, branch, provider, model, reasoning, status (ran / crashed / timed_out / background = only the launch was seen), duration, output path. Never the prompt or the output. For a run that ended in the foreground the verdict stays null (the gate verdict is read from the output file); `reconcile` fills it for a background run it closes.
With the argument `pre` (wire it as PreToolUse on the same matcher) it only stamps the start time by tool_use_id, so the row gets a duration for every provider.
A background launch is only seen at its start, so its row first says `background`. `reconcile` (the hook runs it at most once a minute; `delegation-log.py reconcile` runs it by hand, for example before a retro reads the log) closes such a row from its output file: `ran` with duration, tokens and verdict once the output shows the end (a codex JSONL stream's turn.completed, or any content in a file written once at the end); `timed_out` when no end appears past the launch's time limit (the `timeout` it was given, in seconds, is kept as `limit_seconds`); `crashed` when no end appears and the output has been quiet 30 minutes (or never appeared an hour after the launch). An output file older than the launch is not this run's. The log is rewritten whole through a temp file under a lock that appends also take.
See hooks/README.md for the full guide.
"""
import fcntl, json, os, re, shlex, stat, subprocess, sys, time
import writer

DB = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "model-guard", "delegations.jsonl")
CAP = 64 * 1024 * 1024  # shortcut: a final message over 64 MiB is cut mid-JSON and logs verdict null (unknown, never wrong); saved results are ~100 KB today
STARTS = os.path.join(os.path.dirname(DB), "delegation-starts")
END_GRACE = 120  # seconds past a launch's time limit before a run with no end is called timed_out
DEAD_AFTER = 1800  # a run with no end whose output has been quiet this long, and no known time limit, crashed
NO_OUTPUT_AFTER = 3600  # a background launch with no output file this long after the start crashed
TAIL = 1024 * 1024  # shortcut: only the last MiB of a delegate's output is read for tokens and verdict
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

def cli_at(cmd):  # shortcut: one receipt per Bash call, the first delegation in it; split a chained command into separate calls. (index of the binary, provider, tokens after it, all tokens) of a CLI delegation in a Bash command, else None; the tokens after it stop at the first shell operator
    for c in (cmd.split("<<")[0], cmd):  # a heredoc body is the prompt, never parsed; if cutting at << breaks the quoting, `<<` was inside a quoted prompt
        try:
            c = writer.strip_comments(c)
            lx = shlex.shlex(c, posix=True, punctuation_chars=";&|<>()\n"); lx.whitespace = lx.whitespace.replace("\n", ""); lx.whitespace_split = True; lx.commenters = ""; t = list(lx); break
        except ValueError: pass
    else: return None
    start = 0
    for i, w in enumerate(t):
        if w and set(w) <= set(";&|()\n"):
            start = i + 1; continue
        pos, _ = writer.command_start(t[start:i+1], "")
        if start + pos != i: continue
        b, r = os.path.basename(w), t[i + 1:]
        seg = []
        for x in r:
            if x and set(x) <= set(";&|<>()\n") and x not in (">", ">>"):
                if seg and seg[-1].isdigit(): seg.pop()  # `2>&1`, `2<f`: the fd before an operator is not an argument
                break
            if x == "--": break  # what follows is the prompt
            seg.append(x)
        if b == "codex" and seg[:1] == ["exec"]: return i, "codex", seg, t
        if b == "ai-delegator" and seg[:1] == ["delegate"] and seg[1:2] and seg[1] in ("codex", "agy", "claude"): return i, seg[1], seg, t  # the provider word, never a redirect or a flag
        if b == "agy" and any(x in ("-p", "--print", "--prompt") or x.startswith(("-p=", "--print=", "--prompt=")) for x in seg): return i, "agy", seg, t
    return None

def cli(cmd):  # (provider, tokens) of the first CLI delegation, else None
    r = cli_at(cmd)
    return r and (r[1], r[2])

def opt(t, *names):  # the value of `--name v`, `--name=v` or `-n v`; or the target of a `> file` redirect when names has ">"
    if ">" in names:
        return opt(t, *[n for n in names if n != ">"]) or next((t[i + 1] for i, w in enumerate(t) if w in (">", ">>") and i + 1 < len(t) and not (i and t[i - 1].isdigit() and t[i - 1] != "1")), None)  # the flag wins over a redirect (the redirect is the log)
    for i, w in enumerate(t):
        for n in names:
            if w == n and i + 1 < len(t): return t[i + 1]
            if w.startswith(n + "=") and n.startswith("--"): return w[len(n) + 1:]
            if n in ("-C", "-s") and w.startswith(n) and len(w) > len(n): return w[len(n):]
    return None

def receipt(ev, tid, provider, t):
    cwd = ev.get("cwd") if isinstance(ev.get("cwd"), str) else os.getcwd()
    command = str((ev.get("tool_input") or {}).get("command", "")); parsed = cli_at(command)
    prefix = parsed[3][:parsed[0]] if parsed else []
    for i, w in enumerate(prefix[:-1]):
        if w == "cd": cwd = os.path.join(cwd, os.path.expanduser(prefix[i + 1]))
    target = opt(t, "--cwd", "-C", "--cd")
    if target: cwd = os.path.join(cwd, os.path.expanduser(target))
    repo, branch = writer.identity(cwd)
    task = opt(t, "--task-type", "--taskType")
    if not task:
        sandbox = opt(t, "-s", "--sandbox")
        if sandbox in ("workspace-write", "danger-full-access") or any(x in t for x in ("--full-auto", "--dangerously-bypass-approvals-and-sandbox", "--dangerously-skip-permissions")) or opt(t, "--mode") == "accept-edits": task = "file-edit"
    cfg = next((t[i + 1].split("=", 1)[1] for i, w in enumerate(t[:-1]) if w in ("-c", "--config") and t[i + 1].startswith("model_reasoning_effort=")), None)
    r = ev.get("tool_response")
    took = elapsed(tid) if tid else None  # always consume the stamp
    if ev.get("hook_event_name") == "PostToolUseFailure": status = "timed_out" if re.search(r"time(d)? ?out", str(ev.get("error", "")), re.I) else "crashed"
    elif ev.get("tool_input", {}).get("run_in_background") or re.search(r"[^&]&\s*$", str(ev.get("tool_input", {}).get("command", ""))): status = "background"  # only the launch is seen; the end is not observed, read the output file
    elif isinstance(r, dict) and r.get("interrupted"): status = "timed_out"  # a Bash timeout or kill
    else: status = "ran"
    return {
        "time": time.time(), "kind": "cli", "id": tid, "provider": provider, "branch": branch, "repo": repo, "taskType": task,
        "stage": os.environ.get("AIDLC_STAGE") or None,  # shortcut: stage only when the manager exports it; no stage guessing
        "model": opt(t, "-m", "--model"), "reasoning": opt(t, "--reasoning", "--reasoning-effort", "--effort") or (cfg and cfg.strip("\"'")),
        "status": status, "duration_seconds": None if status == "background" else took,
        "out": opt(t, "-o", "--output-last-message", "--out", ">"),  # as written: a relative path or one with $VAR, ~ or a backtick is never guessed, close() skips it
        "cwd": os.path.basename(cwd.rstrip("/")) if cwd else "",
        "tokens": None, "verdict": None,
        "limit_seconds": limit_of(ev),
    }

def timeout_of(cmd):  # seconds of a GNU `timeout [opts] DURATION` written directly in front of the delegation cli_at() found (the one the receipt is for), never another command's
    r = cli_at(cmd)
    if not r: return None
    i, t = r[0], r[3]
    m = re.fullmatch(r"(\d{1,6}(?:\.\d+)?)([smhd]?)", t[i - 1]) if i >= 2 else None
    if not m or float(m.group(1)) <= 0: return None
    k = i - 2
    while k > 0 and (t[k].startswith("-") or t[k - 1] in ("-k", "-s", "--kill-after", "--signal")): k -= 1
    if os.path.basename(t[k]) != "timeout": return None
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]

def limit_of(ev):  # seconds the launch was allowed to run: the smaller of the Bash timeout (ms in the tool input) and the command's own `timeout`
    c = []
    v = (ev.get("tool_input") or {}).get("timeout")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 1e9: c.append(v / 1000)
    t = timeout_of(str((ev.get("tool_input") or {}).get("command", "")))
    if t: c.append(t)
    return min(c) if c else None

def tokens_of(S):  # same rules as the MCP path: total_tokens, else the last turn.completed usage
    tm = re.search(r'"total_tokens":\s*(\d{1,15})(?!\d)', S.replace("\\", ""))
    if tm: return int(tm.group(1))
    tail = S[S.rfind("turn.completed"):] if "turn.completed" in S else ""
    im, om = re.search(r'"input_tokens":\s*(\d{1,15})(?!\d)', tail), re.search(r'"output_tokens":\s*(\d{1,15})(?!\d)', tail)
    return int(im.group(1)) + int(om.group(1)) if im and om else None

def final_of(R):  # the delegate's final message: codex JSONL agent_message, agy "response", else the non-JSON lines
    msgs, plain = [], []
    for l in R.splitlines():
        try: j = json.loads(l)
        except Exception: plain.append(l); continue
        if isinstance(j, dict):
            it = j.get("item") if isinstance(j.get("item"), dict) else {}
            if it.get("type") == "agent_message" and isinstance(it.get("text"), str): msgs.append(it["text"])
            elif isinstance(j.get("response"), str): msgs.append(j["response"])
    return msgs[-1] if msgs else "\n".join(plain)

def verdict_of(final):  # same rule as stage-record: the last non-empty line is the verdict alone
    lines = [l for l in final.splitlines() if l.strip()]
    vm = re.fullmatch(r"[\W_]*(PASS|FAIL)(?:-with-notes)?[\W_]*", lines[-1]) if lines else None
    return vm.group(1) if vm else None

def stream(first):  # is the file a codex JSONL stream? Judged by its real first line, which may lie outside the tail that is read
    j = _json(first)
    return isinstance(j, dict) and "type" in j and "response" not in j

def ended(R, is_stream):  # does this output show the run finished? A codex JSONL stream ends with turn.completed or turn.failed; anything else (the -o file, agy's JSON, plain text) is written once, at the end
    if is_stream: return any(isinstance(e, dict) and e.get("type") in ("turn.completed", "turn.failed") for e in map(_json, R.splitlines()))
    return bool(R.strip())

def failed(R):  # a codex stream that says its turn failed
    return any(isinstance(e, dict) and e.get("type") == "turn.failed" for e in map(_json, R.splitlines()))

def _json(l):
    try: return json.loads(l)
    except ValueError: return None

def tail_of(path, start):  # (mtime, last TAIL bytes) of a regular file written after `start`, else None; never follows a symlink, never blocks on a FIFO
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_mtime < start: return None  # an older run's file under the same name is not this run's output
        n = min(st.st_size, TAIL)
        first = os.pread(fd, 65536, 0).decode("utf-8", "replace").split("\n", 1)[0]
        return st.st_mtime, os.pread(fd, n, st.st_size - n).decode("utf-8", "replace"), first
    finally: os.close(fd)

def close(row, now):  # the row with its end filled in, or None while the run may still be going
    if row.get("kind") != "cli" or row.get("status") != "background": return None
    out, start, lim = row.get("out"), row.get("time"), row.get("limit_seconds")
    if not isinstance(start, (int, float)) or isinstance(start, bool) or not 0 < start < now + 86400: return None
    lim = lim if isinstance(lim, (int, float)) and not isinstance(lim, bool) and 0 < lim < 1e9 else None
    got = None
    if isinstance(out, str) and out and (not os.path.isabs(out) or "\0" in out or "$" in out or "`" in out): return None  # not a path this hook can trust: leave the row as it is
    if isinstance(out, str) and os.path.isabs(out):
        try: got = tail_of(out, start)
        except OSError: got = None
    if got is None or not got[1].strip():  # no file, or a redirect that never got a byte: the run produced nothing
        if lim and now - start >= lim + END_GRACE or now - start > NO_OUTPUT_AFTER or (got and now - got[0] >= DEAD_AFTER): return dict(row, status="crashed")
        return None
    mt, R, first = got
    is_stream = stream(first)
    if ended(R, is_stream):
        if is_stream and failed(R): return dict(row, status="crashed", duration_seconds=round(max(0.0, mt - start), 1))
        final = final_of(R).strip()
        return dict(row, status="ran", duration_seconds=round(max(0.0, mt - start), 1), tokens=tokens_of(R), verdict=verdict_of(final) if final else None)
    if lim and now - start >= lim + END_GRACE: return dict(row, status="timed_out", duration_seconds=round(lim, 1))  # output but no end: it was killed at its limit
    if now - mt >= DEAD_AFTER: return dict(row, status="crashed", duration_seconds=round(max(0.0, mt - start), 1))
    return None

class locked:  # one lock for the log, taken before the log is opened, so a rewrite that replaces the file never strands an appender on the old one
    def __enter__(self):
        os.makedirs(os.path.dirname(DB), exist_ok=True)
        self.f = open(DB + ".lock", "a"); fcntl.flock(self.f, fcntl.LOCK_EX); return self
    def __exit__(self, *a): self.f.close()  # closing releases the lock

def reconcile(now=None):
    now = time.time() if now is None else now
    with locked():
        try:
            with open(DB, errors="replace") as f: lines = f.read().split("\n")
        except OSError: return
        changed = False
        for i, l in enumerate(lines):
            if '"background"' not in l: continue
            try: row = json.loads(l); new = close(row, now) if isinstance(row, dict) else None
            except Exception: continue  # one odd row never stops the others
            if new: lines[i], changed = json.dumps(new), True
        if not changed: return
        tmp = DB + ".tmp"
        with open(tmp, "w") as f: f.write("\n".join(lines)); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, DB)  # the log is whole before and after, whatever kills the hook

def due(now):  # at most once a minute from the hook; any trouble with the marker means "not now", never a lost receipt
    mark = os.path.join(os.path.dirname(DB), "delegation-reconciled")
    try:
        if 0 <= now - os.path.getmtime(mark) < 60: return False
    except OSError: pass
    try: os.makedirs(os.path.dirname(DB), exist_ok=True); open(mark, "w").close(); return True
    except OSError: return False

def append(rec):
    with locked():
        with open(DB, "a") as f: f.write(json.dumps(rec) + "\n")  # a row is one short write

def main(pre=False):
    if not pre and sys.argv[1:] == ["reconcile"]: return reconcile()
    ev = json.load(sys.stdin)
    if not pre:
        try:
            if due(time.time()): reconcile()
        except Exception: pass  # closing old rows must never cost this call its own receipt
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
    cwd = os.path.expanduser(cwd)
    repo, branch = writer.identity(cwd)
    rec = {
        "time": time.time(),
        "repo": repo, "branch": branch, "status": "timed_out" if ev.get("hook_event_name") == "PostToolUseFailure" and re.search(r"time(d)? ?out", str(ev.get("error", "")), re.I) else ("crashed" if ev.get("hook_event_name") == "PostToolUseFailure" else "ran"),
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
