#!/usr/bin/env python3
"""Self-check for delegation-log with a throwaway state folder. Run: python3 hooks/test_delegation_log.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys, tempfile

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
    return [json.loads(line) for line in open(LOG) if line.strip()]

def check(name, got, want):
    global failed
    failed += got != want
    print("PASS" if got == want else "FAIL", name, "expected", want, "got", got)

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
check("receipt has a branch", isinstance(c["branch"], str) and bool(c["branch"]) or c["branch"] is None, True)
check("prompt and output never logged", ("PROMPTSECRET" in open(LOG).read(), "SECRETOUT" in open(LOG).read()), (False, False))
bash("ls -la && git status", "toolu_L1")
bash("echo 'codex exec is a phrase'", "toolu_L2")
ENV["QA_DIR"] = "/tmp/qa-x"
bash("ai-delegator delegate codex --model gpt-x --out $QA_DIR/o.txt go </dev/null", "toolu_V1")
bash("ai-delegator delegate codex --model gpt-x --out $NOPE_UNSET/o.txt go </dev/null", "toolu_V2")
check("receipt out expands a known $VAR, keeps an unknown one", [r["out"] for r in rows()[-2:]], ["/tmp/qa-x/o.txt", "$NOPE_UNSET/o.txt"])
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
sys.exit(1 if failed else 0)
