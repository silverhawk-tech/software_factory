#!/usr/bin/env python3
"""Self-check for delegate_out. Run: python3 hooks/test_delegate_out.py"""
import testtmp  # first: a private temp root, removed on exit
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import delegate_out

FIX = os.path.join(HERE, "testdata", "delegate-out")
failed = 0


def check(name, got, want):
    global failed
    failed += got != want
    print("PASS" if got == want else "FAIL", name, "expected", want, "got", got)


def read_fix(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


# agy JSON fixtures
txt, err = delegate_out.extract_reply(read_fix("agy-pass.json"))
check("agy pass: no error and ends with PASS", (err, txt.strip().splitlines()[-1]), ("", "PASS"))

txt, err = delegate_out.extract_reply(read_fix("agy-fail.json"))
check("agy fail: no error and ends with FAIL", (err, txt.strip().splitlines()[-1]), ("", "FAIL"))

txt, err = delegate_out.extract_reply(read_fix("agy-pass-with-note.json"))
check("agy pass-with-note: keeps trailing note line", (err, txt.strip().splitlines()[-1]), ("", "Note: skipped one optional check."))

txt, err = delegate_out.extract_reply(read_fix("agy-no-verdict.json"))
check("agy no-verdict: extracts response text", (err, "All files inspected" in txt), ("", True))

txt, err = delegate_out.extract_reply(read_fix("agy-cutoff.json"))
check("agy cut-off: empty reply with cut-off reason", (txt, err), ("", delegate_out.CUTOFF))

txt, err = delegate_out.extract_reply(read_fix("agy-blocked.json"))
check("agy blocked: refused with blocked reason", (txt, err), ("", "blocked or failed run: read-only-violation"))

txt, err = delegate_out.extract_reply(read_fix("agy-error-status.json"))
check("agy error status: refused with status reason", (txt, err), ("", "blocked or failed run: ERROR"))

txt, err = delegate_out.extract_reply('{"status":"SUCCESS","denied_actions":["run_command"],"response":"PASS\\n"}\n')
check("agy denied_actions: refused", (txt, err), ("", "blocked or failed run: denied_actions"))

# Codex JSONL fixtures
txt, err = delegate_out.extract_reply(read_fix("codex-pass.jsonl"))
check("codex pass: takes LAST agent_message, ends with PASS", (err, txt.strip().splitlines()[-1]), ("", "PASS"))

txt, err = delegate_out.extract_reply(read_fix("codex-fail.jsonl"))
check("codex fail: ends with FAIL", (err, txt.strip().splitlines()[-1]), ("", "FAIL"))

txt, err = delegate_out.extract_reply(read_fix("codex-pass-with-note.jsonl"))
check("codex pass-with-note: keeps trailing note line", (err, txt.strip().splitlines()[-1]), ("", "Note: minor follow-up left for later."))

txt, err = delegate_out.extract_reply(read_fix("codex-no-verdict.jsonl"))
check("codex no-verdict: extracts final agent_message", (err, "Everything looks fine." in txt), ("", True))

txt, err = delegate_out.extract_reply(read_fix("codex-cutoff.jsonl"))
check("codex cut-off: does not fall back to earlier commentary", (txt, err), ("", delegate_out.CUTOFF))

txt, err = delegate_out.extract_reply(read_fix("codex-no-turn-completed.jsonl"))
check("codex no turn.completed: refused as cut off", (txt, err), ("", delegate_out.CUTOFF))

txt, err = delegate_out.extract_reply(read_fix("codex-turn-failed.jsonl"))
check("codex turn.failed: refused as cut off", (txt, err), ("", delegate_out.CUTOFF))

txt, err = delegate_out.extract_reply('{"type":"item.completed","item":{"type":"agent_message","text":"All good\\nPASS"}}\n{"type":"turn.completed"}\n{"type":"turn.failed"}\n')
check("codex turn.failed after turn.completed: refused as cut off", (txt, err), ("", delegate_out.CUTOFF))

txt, err = delegate_out.extract_reply('{"type":"item.completed","item":{"type":"agent_message","text":"All good\\nPASS"}}\n{"type":"turn.completed"}\n{"type":"turn.started"}\n{"type":"item.completed","item":{"type":"command_execution","command":"ls"}}\n')
check("codex turn.started after turn.completed with cut-off next turn: refused as cut off", (txt, err), ("", delegate_out.CUTOFF))

txt, err = delegate_out.extract_reply('{"type":"thread.started"}\n{"type":"turn.started"}\n{"type":"item.completed","item":{"type":"agent_message","text":"PASS"}}\n{"type":"turn.completed"}\n')
check("codex normal one-turn stream: accepted", (txt, err), ("PASS", ""))

txt, err = delegate_out.extract_reply('{"type":"item.completed","item":{"type":"agent_message","text":"PASS"}}\n{"type":"error","message":"boom"}\n{"type":"turn.completed"}\n')
check("codex top-level error event: refused as cut off", (txt, err), ("", delegate_out.CUTOFF))

txt, err = delegate_out.extract_reply('{"type":"error","message":"transient"}\n{"type":"item.completed","item":{"type":"agent_message","text":"PASS"}}\n{"type":"turn.completed"}\n')
check("codex top-level error then retry agent_message and turn.completed: accepted", (txt, err), ("PASS", ""))

txt, err = delegate_out.extract_reply('{"type":"item.completed","item":{"type":"agent_message","text":"PASS"}}\n{"type":"turn.completed"}\n{"type":"error","message":"boom"}\n')
check("codex top-level error after turn.completed: refused as cut off", (txt, err), ("", delegate_out.CUTOFF))

txt, err = delegate_out.extract_reply('{"type":"item.completed","item":{"type":"error","message":"deprecated flag"}}\n{"type":"item.completed","item":{"type":"agent_message","text":"PASS"}}\n{"type":"turn.completed"}\n')
check("codex item.completed error warning before agent_message: accepted", (txt, err), ("PASS", ""))

txt, err = delegate_out.extract_reply('{"type":"item.completed","item":{"type":"agent_message","text":"line1\u2028line2\\nPASS"}}\n{"type":"turn.completed"}\n')
check("codex JSONL with U+2028 inside JSON string: parsed without splitting", (txt, err), ("line1\u2028line2\nPASS", ""))

# Edge cases
check("plain text passes through unchanged", delegate_out.extract_reply("No findings\nPASS\n"), ("No findings\nPASS\n", ""))
check("empty text passes through", delegate_out.extract_reply(""), ("", ""))
check("codex stream with no agent_message is cut off", delegate_out.extract_reply('{"type":"thread.started"}\n{"type":"turn.started"}\n'), ("", delegate_out.CUTOFF))
check("single JSON object without response is cut off", delegate_out.extract_reply('{"type":"thread.started"}\n'), ("", delegate_out.CUTOFF))
check("agy object with null response is cut off", delegate_out.extract_reply('{"status":"ERROR","response":null}\n'), ("", delegate_out.CUTOFF))
check("single-line codex agent_message without turn.completed is cut off", delegate_out.extract_reply('{"type":"item.completed","item":{"type":"agent_message","text":"PASS"}}\n'), ("", delegate_out.CUTOFF))
check("codex agent_message followed by turn.completed works", delegate_out.extract_reply('{"type":"item.completed","item":{"type":"agent_message","text":"PASS"}}\n{"type":"turn.completed"}\n'), ("PASS", ""))

print("FAILED" if failed else "OK", failed)
sys.exit(1 if failed else 0)
