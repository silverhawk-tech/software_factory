#!/usr/bin/env python3
"""Self-check for delegation-log with a throwaway state folder. Run: python3 hooks/test_delegation_log.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys, tempfile, time

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "delegation-log.py")
d = tempfile.mkdtemp()
LOG = os.path.join(d, "model-guard", "delegations.jsonl")
ENV = dict(os.environ, XDG_STATE_HOME=d, HOME=d)
SAVED = os.path.join(d, ".claude", "projects", "p", "tool-results"); os.makedirs(SAVED)
failed = 0

def run(payload):
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([sys.executable, HOOK], input=raw, capture_output=True, text=True, env=ENV)

def rows():
    if not os.path.exists(LOG): return []
    return [json.loads(line) for line in open(LOG) if line.strip().startswith("{") and line.strip().endswith("}")]

def check(name, got, want):
    global failed
    failed += got != want
    print("PASS" if got == want else "FAIL", name, "expected", want, "got", got)

run({"tool_name": "Bash", "tool_input": {"command": "echo ok;# note; codex exec -s workspace-write x"}, "tool_response": "PASS"})
check("comment hides delegation", len(rows()), 0)
run({"tool_name": "Bash", "tool_input": {"command": "# note\ncodex exec -s workspace-write x"}, "tool_response": "PASS"})
check("comment line preserves delegation", len(rows()), 1)
os.remove(LOG)
before = len(rows())
run({"tool_name": "Bash", "tool_input": {"command": "echo ok # note\ncodex exec -o /tmp/result 'review'"}, "tool_response": "PASS"})
check("inline comment preserves next delegation", len(rows()), before + 1)
os.remove(LOG)

p1 = run({
    "tool_name": "mcp__ai-delegator__delegate_agy",
    "cwd": "/home/user/my-repo",
    "tool_input": {"model": "gemini-3-flash", "reasoning": "medium", "taskType": "coding", "task": "token=sk-SECRET123 Implement feature X"},
    "tool_response": {"duration_seconds": 12.5, "total_tokens": 1500, "response": "Done\nPASS"},
})
r1 = rows()
check("agy dict exits 0 and silent", (p1.returncode, p1.stdout, p1.stderr), (0, "", ""))
check("agy dict logs 1 row with fields", (len(r1), r1[0]["provider"], r1[0]["model"], r1[0]["reasoning"], r1[0]["taskType"], r1[0]["cwd"], r1[0]["duration_seconds"], r1[0]["tokens"], r1[0]["verdict"], isinstance(r1[0]["time"], (int, float))), (1, "agy", "gemini-3-flash", "medium", "coding", "my-repo", 12.5, 1500, "PASS", True))
check("task text is never logged", "SECRET" in open(LOG).read(), False)

p2 = run({
    "tool_name": "mcp__ai-delegator__delegate_codex",
    "cwd": "/home/user/other-repo/",
    "tool_input": {"model": "gpt-5.4", "reasoning": "high", "taskType": "review", "task": "Review PR"},
    "tool_response": '{"type":"turn.completed","usage":{"input_tokens":100,"output_tokens":50}}\n{"type":"turn.completed","usage":{"input_tokens":200,"cached_input_tokens":40,"output_tokens":80}}\nFindings:\nFAIL',
})
r2 = rows()
check("codex string exits 0 and silent", (p2.returncode, p2.stdout, p2.stderr), (0, "", ""))
check("codex string logs LAST turn.completed usage and FAIL", (len(r2), r2[1]["provider"], r2[1]["cwd"], r2[1]["duration_seconds"], r2[1]["tokens"], r2[1]["verdict"]), (2, "codex", "other-repo", None, 280, "FAIL"))

tmp_txt = os.path.join(SAVED, "report.txt")
open(tmp_txt, "w").write("Checks complete.\nPASS\n")
p3 = run({
    "tool_name": "mcp__ai-delegator__delegate_claude",
    "cwd": "/home/user/repo3",
    "tool_input": {"model": "sonnet", "reasoning": "medium", "taskType": "qa", "task": "Run QA"},
    "tool_response": [{"type": "text", "text": "Report saved to " + tmp_txt}],
})
r3 = rows()
check("saved-to file exits 0 and silent", (p3.returncode, p3.stdout, p3.stderr), (0, "", ""))
check("saved-to file reads PASS from tmpfile", (len(r3), r3[2]["provider"], r3[2]["verdict"]), (3, "claude", "PASS"))

p4 = run({"tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_response": "ok"})
check("non-delegator tool logs nothing", (p4.returncode, p4.stdout, p4.stderr, len(rows())), (0, "", "", 3))

p5 = run("not json {{{")
check("garbage stdin exits 0 and logs nothing", (p5.returncode, p5.stdout, p5.stderr, len(rows())), (0, "", "", 3))

outside = os.path.join(d, "outside.txt"); open(outside, "w").write("PASS\n")
run({"tool_name": "mcp__ai-delegator__delegate_codex", "tool_input": {}, "tool_response": "Output saved to " + outside})
check("file outside saved results is not read", rows()[-1]["verdict"], None)
link = os.path.join(SAVED, "link.txt"); os.symlink(outside, link)
run({"tool_name": "mcp__ai-delegator__delegate_codex", "tool_input": {}, "tool_response": "Output saved to " + link})
check("symlink in saved results is not read", rows()[-1]["verdict"], None)
run({"tool_name": "mcp__ai-delegator__delegate_codex", "tool_input": {}, "tool_response": "FAIL\nDo not record PASS"})
check("verdict is the last line only, not a word in prose", rows()[-1]["verdict"], None)
run({"tool_name": "mcp__ai-delegator__delegate_codex", "tool_input": {}, "tool_response": '{"type":"item.completed","item":{"type":"agent_message","text":"table\\n**PASS**"}}\n{"type":"turn.completed","usage":{"input_tokens":1,"output_tokens":2}}'})
check("codex JSONL final agent_message verdict", rows()[-1]["verdict"], "PASS")
big = os.path.join(SAVED, "big.txt"); open(big, "w").write("PASS\n" + "x" * (3 * 1024 * 1024) + "\nFAIL\n")
run({"tool_name": "mcp__ai-delegator__delegate_codex", "tool_input": {}, "tool_response": "Output saved to " + big})
check("large saved result: verdict from its end", rows()[-1]["verdict"], "FAIL")
import time as _t
pre = {"tool_name": "mcp__ai-delegator__delegate_codex", "tool_use_id": "toolu_T1", "tool_input": {"cwd": "/x/dev-skills-wt"}}
n_before = len(rows())
subprocess.run([sys.executable, HOOK, "pre"], input=json.dumps(pre), capture_output=True, text=True, env=ENV)
check("pre logs no row", len(rows()), n_before)
_t.sleep(1.1)
run(dict(pre, tool_response="done\nPASS"))
r = rows()[-1]
check("codex row gets a duration from the pre stamp", r["duration_seconds"] is not None and r["duration_seconds"] >= 1, True)
check("cwd is the delegate's folder", r["cwd"], "dev-skills-wt")
check("stamp is consumed", os.listdir(os.path.join(d, "model-guard", "delegation-starts")), [])
subprocess.run([sys.executable, HOOK, "pre"], input=json.dumps(dict(pre, tool_use_id="../../evil")), capture_output=True, text=True, env=ENV)
check("unsafe tool_use_id writes no stamp", os.listdir(os.path.join(d, "model-guard", "delegation-starts")), [])
subprocess.run([sys.executable, HOOK, "pre"], input=json.dumps(dict(pre, tool_use_id="toolu_T2")), capture_output=True, text=True, env=ENV)
run(dict(pre, tool_use_id="toolu_T2", tool_response='{"duration_seconds": ...}\nPASS'))
check("odd duration text: stamp consumed, row logged with the stamp's duration", (os.listdir(os.path.join(d, "model-guard", "delegation-starts")), rows()[-1]["duration_seconds"] is not None), ([], True))
subprocess.run([sys.executable, HOOK, "pre"], input=json.dumps(dict(pre, tool_use_id="toolu_T3")), capture_output=True, text=True, env=ENV)
run(dict(pre, tool_use_id="toolu_T3", tool_response='{"duration_seconds": 1e3}\nPASS'))
check("exponent duration is not misread as 1", rows()[-1]["duration_seconds"] != 1.0, True)
run({"tool_name": "mcp__ai-delegator__delegate_agy", "tool_input": {}, "tool_response": '{"duration_seconds": 12.5}\nPASS'})
check("plain duration still read", rows()[-1]["duration_seconds"], 12.5)
run({"tool_name": "mcp__ai-delegator__delegate_agy", "tool_input": {}, "tool_response": '{"duration_seconds": 12ms}\nPASS'})
check("12ms is not read as 12", rows()[-1]["duration_seconds"], None)
# CLI delegations: a receipt per run, never the prompt or output
def bash(cmd, tid, post=None, event=None, **kw):
    ev = {"tool_name": "Bash", "tool_use_id": tid, "cwd": REPO, "tool_input": {"command": cmd}}
    subprocess.run([sys.executable, HOOK, "pre"], input=json.dumps(ev), capture_output=True, text=True, env=ENV)
    if post is not False: run(dict(ev, tool_response=post or {"stdout": "SECRETOUT", "interrupted": False}, **kw))
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
n0 = len(rows())
bash("codex exec -m gpt-x -c model_reasoning_effort=high -o /tmp/o1.txt 'token=sk-PROMPTSECRET review' </dev/null", "toolu_C1")
bash("agy -m gem-y --reasoning low -p='token=sk-PROMPTSECRET2 do' -o /tmp/o2.txt", "toolu_A1")
c, a = rows()[n0:]
check("codex CLI receipt", (c["kind"], c["id"], c["provider"], c["model"], c["reasoning"], c["status"], c["out"], c["verdict"], c["duration_seconds"] is not None), ("cli", "toolu_C1", "codex", "gpt-x", "high", "ran", "/tmp/o1.txt", None, True))
check("agy CLI receipt", (a["provider"], a["model"], a["reasoning"], a["status"], a["out"]), ("agy", "gem-y", "low", "ran", "/tmp/o2.txt"))
check("CLI receipts keep the folder name", (c["cwd"], a["cwd"]), (os.path.basename(REPO), os.path.basename(REPO)))
bash("codex exec -m gpt-x go 2>/tmp/err.log", "toolu_E1")
bash("codex exec -m gpt-x go 2>/tmp/err.log >/tmp/out.txt", "toolu_E2")
check("a stderr redirect is not the output file", [r["out"] for r in rows()[-2:]], [None, "/tmp/out.txt"])
n0 += 2
import importlib.util as _u
_s = _u.spec_from_file_location("dl", HOOK); _m = _u.module_from_spec(_s); _s.loader.exec_module(_m)
check("timeout_of: only the delegation's own timeout, per binary, up to --", [_m.timeout_of(x) for x in (
    "timeout 5s codex -p myprofile login && timeout 25m codex exec -m gpt-x go",
    "timeout 5s codex login -- exec", "timeout 5s agy chat exec", "timeout 5s codex review exec", "timeout 5s agy -p x", "timeout 5s ai-delegator delegate && timeout 25m codex exec -m gpt-x go")], [1500.0, None, None, None, 5.0, 1500.0])
check("timeout_of: a redirect or an earlier untimed delegation never lends its timeout", [_m.timeout_of(x) for x in (
    "timeout 5s ai-delegator delegate </dev/null && timeout 25m codex exec -m gpt-x go",
    "timeout 5s ai-delegator delegate 2>&1 && timeout 25m codex exec -m gpt-x go",
    "agy -m g -p x && timeout 5s codex exec -m gpt-x go",
    "timeout -k 5 24m codex exec -m gpt-x go 2>&1 | tail -3",
    "timeout 5s ai-delegator delegate >/tmp/log && timeout 25m codex exec -m gpt-x go",
    "timeout 5s ai-delegator delegate 2>/tmp/err.log && timeout 25m codex exec -m gpt-x go",
    "timeout 5s ai-delegator delegate --help && timeout 25m codex exec -m gpt-x go")], [1500.0, 1500.0, None, 1440.0, 1500.0, 1500.0, 1500.0])
check("receipt has a branch", isinstance(c["branch"], str) and bool(c["branch"]) or c["branch"] is None, True)
check("prompt and output never logged", ("PROMPTSECRET" in open(LOG).read(), "SECRETOUT" in open(LOG).read()), (False, False))
bash("ls -la && git status", "toolu_L1")
bash("echo 'codex exec is a phrase'", "toolu_L2")
ENV["QA_DIR"] = "/tmp/qa-x"
bash("ai-delegator delegate codex --model gpt-x --out $QA_DIR/o.txt go </dev/null", "toolu_V1")
bash("ai-delegator delegate codex --model gpt-x --out $NOPE_UNSET/o.txt go </dev/null", "toolu_V2")
check("receipt out keeps a $VAR as written, even a known one (the shell may have set it differently)", [r["out"] for r in rows()[-2:]], ["$QA_DIR/o.txt", "$NOPE_UNSET/o.txt"])
n0 += 2
check("other Bash logs nothing", len(rows()), n0 + 2)
bash("codex exec -m gpt-x -o /tmp/o3.txt go", "toolu_C2", post={"interrupted": True})
check("interrupted run is timed_out", rows()[-1]["status"], "timed_out")
bash("codex exec -m gpt-x -o /tmp/o4.txt go", "toolu_C3", post="", hook_event_name="PostToolUseFailure", error="exit 1")
check("failed run is crashed", rows()[-1]["status"], "crashed")
bash("codex exec -m gpt-x -o /tmp/o5.txt go", "toolu_C4", post="", hook_event_name="PostToolUseFailure", error="Command timed out")
check("failed by timeout is timed_out", rows()[-1]["status"], "timed_out")
# review round 1: heredoc prompt, background, ai-delegator CLI, redirect, lookalikes
bash("codex exec -m gpt-x - <<'EOF'\n--reasoning SECRETLEVEL -o /evil\nEOF", "toolu_H1")
check("heredoc body is never parsed", (rows()[-1]["reasoning"], rows()[-1]["out"]), (None, None))
bash("agy -m gem-y -p='x' > /tmp/o9.txt", "toolu_A2")
check("agy redirect is the output path", rows()[-1]["out"], "/tmp/o9.txt")
bash("ai-delegator delegate agy --model gem-y --reasoning medium --out /tmp/o8.txt 'task'", "toolu_D1")
check("ai-delegator CLI receipt", (rows()[-1]["provider"], rows()[-1]["model"], rows()[-1]["out"]), ("agy", "gem-y", "/tmp/o8.txt"))
n2 = len(rows()); bash("agy models", "toolu_M1"); bash("agy models && echo hi", "toolu_M2")
check("agy without a prompt flag is not a delegation", len(rows()), n2)
bash("codex exec -m gpt-x -o /tmp/o7.txt go &", "toolu_B1", post={"interrupted": False})
subprocess.run([sys.executable, HOOK, "pre"], input=json.dumps({"tool_name": "Bash", "tool_use_id": "toolu_B2", "tool_input": {"command": "codex exec -m gpt-x go", "run_in_background": True}}), capture_output=True, text=True, env=ENV)
run({"tool_name": "Bash", "tool_use_id": "toolu_B2", "tool_input": {"command": "codex exec -m gpt-x go", "run_in_background": True}, "tool_response": {}})
check("background launch is status background, no duration", (rows()[-1]["status"], rows()[-1]["duration_seconds"]), ("background", None))
bash("codex exec -m gpt-x -- -o secret_prompt", "toolu_P1")
check("options after -- are the prompt", rows()[-1]["out"], None)
bash("codex exec -m gpt-x -o /tmp/res.txt go > /tmp/log.txt", "toolu_P2")
check("-o beats a redirect", rows()[-1]["out"], "/tmp/res.txt")
bash("codex exec -m gpt-x -o /tmp/res2.txt go &", "toolu_P3")
check("shell & is background", (rows()[-1]["status"], rows()[-1]["duration_seconds"]), ("background", None))
bash("codex exec -m gpt-x 'compare << in code'", "toolu_Q1")
check("<< inside a quoted prompt still gets a receipt", rows()[-1]["id"], "toolu_Q1")
bash("agy --print 'task' -m gem-y", "toolu_Q2")
check("agy --print is a delegation", rows()[-1]["id"], "toolu_Q2")
bash("codex exec -m gpt-x 'model_reasoning_effort=SECRET'", "toolu_Q3")
check("prompt text is not config", rows()[-1]["reasoning"], None)
# reconcile: 10 launched runs, exactly one receipt each, MCP still logged alongside
ids = ["toolu_R%d" % i for i in range(10)]
n1 = len(rows())
for i, tid in enumerate(ids):
    cmd = ("codex exec -m gpt-x -o /tmp/r%d.txt go" if i % 2 else "agy -m gem-y -p=go -o /tmp/r%d.txt") % i
    if i % 5 == 4: bash(cmd, tid, post="", hook_event_name="PostToolUseFailure", error="exit 2")
    else: bash(cmd, tid)
run({"tool_name": "mcp__ai-delegator__delegate_codex", "tool_input": {"model": "m"}, "tool_response": "PASS"})
got = [r.get("id") for r in rows()[n1:] if r.get("kind") == "cli"]
check("10 runs reconcile: one receipt each, no orphans", sorted(got), sorted(ids))
check("MCP call still logged", (rows()[-1]["provider"], rows()[-1].get("kind"), rows()[-1]["verdict"]), ("codex", None, "PASS"))
check("all stamps consumed", os.listdir(os.path.join(d, "model-guard", "delegation-starts")), [])
# reconcile: a row that only saw the launch is closed from its output file
def seed(**kw):
    row = dict({"time": time.time() - 4000, "kind": "cli", "id": "x", "provider": "codex", "status": "background", "duration_seconds": None,
                "out": None, "tokens": None, "verdict": None, "limit_seconds": None}, **kw)
    open(LOG, "a").write(json.dumps(row) + "\n")
    return row["id"]
def out_file(name, text, age):
    f = os.path.join(d, name); open(f, "w").write(text); t = time.time() - age; os.utime(f, (t, t)); return f
def reconcile(): return subprocess.run([sys.executable, HOOK, "reconcile"], capture_output=True, text=True, env=ENV, timeout=30)
def by(i): return next(r for r in rows() if r.get("id") == i)
def ev(t, **x): return json.dumps(dict({"type": t}, **x)) + "\n"
now = time.time()
msg = ev("item.completed", item={"type": "agent_message", "text": "all good\nPASS"})
done = ev("thread.started") + msg + ev("turn.completed", usage={"input_tokens": 100, "output_tokens": 50})
seed(id="C-ran", out=out_file("c-ran.jsonl", done, 600), time=now - 700)
seed(id="C-quiet", out=out_file("c-quiet.jsonl", ev("thread.started") + msg, 300), time=now - 700)  # a progress message, no turn.completed: still going
seed(id="C-plain", out=out_file("c-plain.txt", "findings\nFAIL\n", 5), time=now - 700)  # codex -o writes its file once, at the end
seed(id="C-empty", out=out_file("c-empty.txt", "", 600), time=now - 700)  # a redirect creates the file at launch
seed(id="C-empty-dead", out=out_file("c-empty-dead.txt", "", 2000), time=now - 2100)
seed(id="C-limit", out=out_file("c-limit.jsonl", ev("thread.started"), 1700), time=now - 1900, limit_seconds=1500)  # killed at its limit
seed(id="C-limit-open", out=out_file("c-limit-open.jsonl", ev("thread.started"), 300), time=now - 900, limit_seconds=1500)  # limit not reached yet
seed(id="C-fail", out=out_file("c-fail.jsonl", ev("thread.started") + ev("turn.failed", error={"message": "auth"}), 600), time=now - 700, limit_seconds=1500)
seed(id="C-snippet", out=out_file("c-snippet.txt", 'Found a bug:\n{"type": "error", "message": "bad"}\nFAIL\n', 5), time=now - 700)
seed(id="C-limit-empty", out=out_file("c-limit-empty.txt", "", 1700), time=now - 1900, limit_seconds=1500)
big = ev("thread.started") + ev("item.completed", item={"type": "command_execution", "output": "x" * 1200000}) + ev("item.updated")
seed(id="C-big", out=out_file("c-big.jsonl", big, 300), time=now - 700)  # a live stream over 1 MiB: the first line is outside the tail that is read
seed(id="C-quote", out=out_file("c-quote.txt", 'review quotes a log:\n{"type": "turn.failed", "error": {"message": "auth"}}\nFAIL\n', 5), time=now - 700)
seed(id="C-none", out=os.path.join(d, "never-written.txt"), time=now - 4000)
seed(id="C-young", out=os.path.join(d, "not-yet.txt"), time=now - 60)
seed(id="C-reused", out=out_file("c-reused.txt", "an older run\nPASS\n", 3000), time=now - 700)  # the file predates this launch
seed(id="C-agy", provider="agy", out=out_file("c-agy.json", json.dumps({"response": "notes\nFAIL"}), 600), time=now - 700)
os.symlink(os.path.join(d, "c-plain.txt"), os.path.join(d, "c-link.txt")); seed(id="C-link", out=os.path.join(d, "c-link.txt"), time=now - 700)
os.mkfifo(os.path.join(d, "c-fifo")); seed(id="C-fifo", out=os.path.join(d, "c-fifo"), time=now - 700)
seed(id="C-nul", out=os.path.join(d, "x\0y"), time=now - 700)
open(LOG, "a").write(json.dumps({"time": now, "provider": "codex", "status": "background", "out": os.path.join(d, "c-ran.jsonl")}) + "\n")  # an MCP-style row carrying the same word
open(LOG, "a").write("not json {\n")
r = reconcile()
check("reconcile exits 0 and silent", (r.returncode, r.stdout, r.stderr), (0, "", ""))
check("ended run is closed with duration, tokens and verdict", (by("C-ran")["status"], abs(by("C-ran")["duration_seconds"] - 100) < 2, by("C-ran")["tokens"], by("C-ran")["verdict"]), ("ran", True, 150, "PASS"))
check("a quiet run with no turn.completed stays open", (by("C-quiet")["status"], by("C-quiet")["verdict"]), ("background", None))
check("a -o file is complete when it exists", (by("C-plain")["status"], by("C-plain")["verdict"]), ("ran", "FAIL"))
check("a redirect file that is still empty stays open", by("C-empty")["status"], "background")
check("empty and quiet for 30 minutes is crashed", (by("C-empty-dead")["status"], by("C-empty-dead")["verdict"]), ("crashed", None))
check("no end past the time limit is timed_out with the limit as duration", (by("C-limit")["status"], by("C-limit")["duration_seconds"]), ("timed_out", 1500.0))
check("before the time limit it stays open", by("C-limit-open")["status"], "background")
check("a failed turn is crashed, not a clean run", (by("C-fail")["status"], by("C-fail")["verdict"]), ("crashed", None))
check("a JSON-looking line inside a plain file does not make it a stream", (by("C-snippet")["status"], by("C-snippet")["verdict"]), ("ran", "FAIL"))
check("an empty file past the limit is crashed, not timed_out", by("C-limit-empty")["status"], "crashed")
check("a live stream over 1 MiB is not closed as ran", by("C-big")["status"], "background")
check("a plain file that quotes turn.failed is a clean run", (by("C-quote")["status"], by("C-quote")["verdict"]), ("ran", "FAIL"))
check("no output an hour later is crashed", by("C-none")["status"], "crashed")
check("no output yet, young run stays open", by("C-young")["status"], "background")
check("an older run's file under the same name is not this run's output", (by("C-reused")["status"], by("C-reused")["verdict"]), ("background", None))
check("agy response gives the verdict", (by("C-agy")["status"], by("C-agy")["verdict"]), ("ran", "FAIL"))
check("a symlink, a FIFO and a NUL in the path are never read", [by(i)["status"] for i in ("C-link", "C-fifo", "C-nul")], ["background"] * 3)
check("a row without kind cli is never touched", [json.loads(l) for l in open(LOG) if l.startswith("{") and '"kind"' not in l][-1]["status"], "background")
check("a garbage line survives", "not json {" in open(LOG).read(), True)
before = open(LOG).read(); reconcile()
check("reconcile is idempotent", open(LOG).read(), before)
check("no temp file is left behind", os.path.exists(LOG + ".tmp"), False)
# a receipt appended after a rewrite is kept, and the lock file keeps appenders off the replaced file
bash("codex exec -m gpt-x go &", "toolu_Z1")
check("append after reconcile lands in the live log", by("toolu_Z1")["status"], "background")
# the hook closes rows by itself, at most once a minute
seed(id="C-hook", out=out_file("c-hook.jsonl", done, 600), time=now - 700)
mark = os.path.join(d, "model-guard", "delegation-reconciled")
if os.path.exists(mark): os.remove(mark)
run({"tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_response": "ok"})
check("any matched call through the hook reconciles", by("C-hook")["status"], "ran")
seed(id="C-hook2", out=out_file("c-hook2.jsonl", done, 600), time=now - 700)
run({"tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_response": "ok"})
check("but not twice inside a minute", by("C-hook2")["status"], "background")
os.utime(mark, (now + 9999, now + 9999))  # a clock that went backwards must not stall it
run({"tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_response": "ok"})
check("a future marker time does not stall it", by("C-hook2")["status"], "ran")
# the launch records its time limit
bash("timeout 25m codex exec -m gpt-x go &", "toolu_L1")
check("a shell timeout is the limit", by("toolu_L1")["limit_seconds"], 1500)
subprocess.run([sys.executable, HOOK], input=json.dumps({"tool_name": "Bash", "tool_use_id": "toolu_L2", "cwd": "/x", "tool_input": {"command": "codex exec -m gpt-x go", "run_in_background": True, "timeout": 600000}, "tool_response": "started"}), capture_output=True, text=True, env=ENV)
check("a Bash timeout is the limit", by("toolu_L2")["limit_seconds"], 600.0)
def limit(cmd, ms=None, i=[0]):
    i[0] += 1; tid = "toolu_M%d" % i[0]
    ti = {"command": cmd, "run_in_background": True}
    if ms: ti["timeout"] = ms
    subprocess.run([sys.executable, HOOK], input=json.dumps({"tool_name": "Bash", "tool_use_id": tid, "cwd": "/x", "tool_input": ti, "tool_response": "started"}), capture_output=True, text=True, env=ENV)
    return by(tid)["limit_seconds"]
check("the smaller of the two wins (command)", limit("timeout 5m codex exec -m gpt-x go", 1800000), 300)
check("the smaller of the two wins (Bash)", limit("timeout 20m codex exec -m gpt-x go", 600000), 600.0)
check("timeout -k takes its own duration", limit("timeout -k 10 25m codex exec -m gpt-x go"), 1500)
check("timeout in the prompt is not a limit", limit("codex exec -m gpt-x -o /tmp/o.txt 'set timeout 5s on retry' </dev/null"), None)
check("timeout 0 means no limit and keeps the Bash one", limit("timeout 0 codex exec -m gpt-x go", 600000), 600.0)
check("a timeout on an earlier command is not the delegate's", limit("timeout 5s sleep 1 && codex exec -m gpt-x go"), None)
check("the delegate's own timeout wins over an earlier one", limit("timeout 30s git fetch && timeout 25m codex exec -m gpt-x go"), 1500)
check("echo timeout is not a limit", limit("echo timeout 5s && codex exec -m gpt-x go"), None)
check("a path that ends in codex does not move the delegate", limit("cd /home/user/codex && timeout 25m codex exec -m gpt-x go"), 1500)
check("timeout in a heredoc is not a limit", limit("codex exec -m gpt-x go <<EOF\ntimeout 10s\nEOF"), None)
# review round 3: a relative output path is the call's folder, never the later hook's
run({"tool_name": "Bash", "tool_use_id": "toolu_R1", "cwd": "/work/repo", "tool_input": {"command": "codex exec -m gpt-x -o review.txt go", "run_in_background": True}, "tool_response": {}})
check("a relative -o path stays as written (close() skips it)", rows()[-1]["out"], "review.txt")
run({"tool_name": "Bash", "tool_use_id": "toolu_R2", "cwd": "/work/repo", "tool_input": {"command": "cd /other/repo && codex exec -m gpt-x -o review.txt go", "run_in_background": True}, "tool_response": {}})
check("after a cd the relative path is left as written", rows()[-1]["out"], "review.txt")
run({"tool_name": "Bash", "tool_use_id": "toolu_R3", "cwd": "/work/repo", "tool_input": {"command": "codex exec -m gpt-x -o ~ghost/review.txt go", "run_in_background": True}, "tool_response": {}})
check("an unexpandable ~user path is left as written", rows()[-1]["out"], "~ghost/review.txt")
import importlib.util
spec = importlib.util.spec_from_file_location("dl", HOOK); dl = importlib.util.module_from_spec(spec); spec.loader.exec_module(dl)
old = {"time": time.time() - 4000, "kind": "cli", "id": "old-rel", "provider": "codex", "status": "background", "duration_seconds": None, "out": "review.txt", "tokens": None, "verdict": None, "limit_seconds": None}
check("an old row with a relative out is skipped, never crashed", dl.close(old, time.time()), None)
check("an old row with a NUL in out is skipped", dl.close(dict(old, out="/a\0b"), time.time()), None)
check("an old row with no out at all is still crashed", dl.close(dict(old, out=None), time.time())["status"], "crashed")
for n, c in (("attached -Csub", "codex exec -Csub -m gpt-x -o review.txt go"), ("combined -iC", "env -iC /other/repo codex exec -m gpt-x -o review.txt go"), ("env -C", "env -C /other/repo codex exec -m gpt-x -o review.txt go"), ("env --chdir", "env --chdir=/other/repo codex exec -m gpt-x -o review.txt go"), ("popd", "popd && codex exec -m gpt-x -o review.txt go"), ("codex -C", "codex exec -C /other/repo -m gpt-x -o review.txt go")):
    run({"tool_name": "Bash", "tool_use_id": "toolu_D" + n[-2:], "cwd": "/work/repo", "tool_input": {"command": c + " </dev/null", "run_in_background": True}, "tool_response": {}})
    check("a folder change (%s) leaves the relative path as written" % n, rows()[-1]["out"], "review.txt")
check("an old row with an unexpanded variable in an absolute out is skipped", dl.close(dict(old, out="/tmp/$SUB/review.txt"), time.time()), None)
run({"tool_name": "Bash", "tool_use_id": "toolu_BT", "cwd": "/work/repo", "tool_input": {"command": "codex exec -m gpt-x -o \"`pwd`/review.txt\" go </dev/null", "run_in_background": True}, "tool_response": {}})
check("a backtick substitution in out is left as written", "`" in rows()[-1]["out"] and not rows()[-1]["out"].startswith("/work/repo"), True)
check("an old row with a backtick in an absolute out is skipped", dl.close(dict(old, out="/tmp/`date`/review.txt"), time.time()), None)
run({"tool_name": "Bash", "tool_use_id": "toolu_PW", "cwd": "/work/repo", "tool_input": {"command": "cd /other/repo && codex exec -m gpt-x -o \"$PWD/review.txt\" go </dev/null", "run_in_background": True}, "tool_response": {}})
check("after a cd the hook's own $PWD is not used", rows()[-1]["out"], "$PWD/review.txt")
check("a timeout on a non-delegation codex command is not the delegate's", limit("timeout 5s codex login status && timeout 25m codex exec -m gpt-x go"), 1500)
for n, c in (("TMPDIR", 'TMPDIR=/tmp/other codex exec -m gpt-x -o "$TMPDIR/review.txt" go'), ("HOME", "HOME=/tmp/alt codex exec -m gpt-x -o ~/review.txt go"), ("single quote", "codex exec -m gpt-x -o '/tmp/$USER/review.txt' go"), ("quoted -C", 'env "-C" /other/repo codex exec -m gpt-x -o "$PWD/review.txt" go')):
    run({"tool_name": "Bash", "tool_use_id": "toolu_E" + n[:3], "cwd": "/work/repo", "tool_input": {"command": c + " </dev/null", "run_in_background": True}, "tool_response": {}})
    o = rows()[-1]["out"]
    check("a shell-dependent path (%s) is recorded as written, never expanded by the hook's env" % n, ("$" in o or o.startswith("~")) and not o.startswith("/work/repo") and "/tmp/aidlc" not in o, True)
    check("and its old row is skipped on close (%s)" % n, dl.close(dict(old, out=o), time.time()), None)
run({"tool_name": "Bash", "tool_use_id": "toolu_T2", "cwd": "/work/repo", "tool_input": {"command": "timeout 25m agy -m gem-y -p='task' -o /tmp/o.txt </dev/null", "run_in_background": True}, "tool_response": {}})
check("agy -p=... under timeout keeps its limit", rows()[-1]["limit_seconds"], 1500)
sys.exit(1 if failed else 0)
