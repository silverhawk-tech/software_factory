#!/usr/bin/env python3
"""guard-ci-poll
PLAIN GOAL: Stop agents polling CI or PR status in a sleep loop; the PR tooling already reports it.
BLOCKS WHEN: one Bash command has a while/until/for loop with `sleep` and `gh pr view|checks|status` or `gh run view|list|watch` inside it, or `watch ... gh <those>`. Words in quotes or comments do not count.
IF BLOCKED: Do not poll. Read the PR once with ccd_pr get_status (bind the PR with bind_pr, set Auto-fix with set_monitor) and wait for the ci-monitor events.
See hooks/README.md for the full guide.
"""
import json, re, sys
try:
    ti = json.load(sys.stdin).get("tool_input"); c = ti.get("command") if isinstance(ti, dict) else ""
except Exception: sys.exit(0)
if not isinstance(c, str): sys.exit(0)
c = c.replace("\\\n", " ")
raw = c  # unstripped: `watch 'gh pr checks 5'` keeps its quoted argument
if not re.search(r"\b(?:ba|z|da)?sh\s+-c\b", c):  # words in quotes/comments are not a loop; but `bash -c "until ..."` is code, keep it
    c = re.sub(r"\"(?:\\.|[^\"\\])*\"|'[^']*'", '""', c)
    c = re.sub(r"(?:^|(?<=\s))#[^\n]*", "", c)
CMD = r"(?:^|\b(?:do|then|else)|[;&|({!'\"\n`]|\$\()\s*"  # a command position
STATUS = r"(?:^|[;&|({!'\"\n`]|\$\(|\s)(?:[\w./~-]*/)?gh\b[^\n;&|]*?\b(?:pr\s+(?:view|checks|status)|run\s+(?:view|list|watch))\b"
# sleep and the gh status call must sit inside the same loop (loop keyword ... done), or be a `watch ... gh <status>`
def in_loop():  # stack of loop starts; each `done` closes the innermost, and its body must hold both sleep and gh status
    stack = []
    for m in re.finditer(r"(?:" + CMD + r")(?P<kw>while|until|for)\b|\bdone\b", c):
        if m.group("kw"): stack.append(m.end())
        elif stack:
            body = c[stack.pop():m.start()]
            if re.search(r"\bsleep\b", body) and re.search(STATUS, body): return True
    return False
loop = in_loop()
watch = re.search(CMD + r"watch\b[^\n;&|]*" + STATUS, raw)
if loop or watch:
    sys.stderr.write("guard-ci-poll: do not poll CI or PR status in a sleep/watch loop. Use ccd_pr get_status once (bind_pr first, set_monitor for Auto-fix) and wait for the ci-monitor events.\n")
    sys.exit(2)
sys.exit(0)
