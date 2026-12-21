#!/usr/bin/env python3
"""guard-detach
PLAIN GOAL: Every long job (gate, QA, delegate CLI) runs where the harness can see it, so its end wakes the manager, and no job runs long enough to be forgotten.
BLOCKS WHEN: a Bash command detaches a job (`nohup`, `setsid`, `disown`, or `&` sending a job to the background), or a `run_in_background` command has no `timeout <dur>` (above 0) or a longer one than the cap: 25 min when it runs a delegate CLI (agy, codex, gemini, claude; decision-rights: still running after 25 min = stuck), 45 min otherwise. Words in quotes, comments and heredoc bodies do not count.
IF BLOCKED: Run it with the Bash tool's `run_in_background: true` and prefix `timeout 25m` (delegate) or `timeout 45m` (gate, QA). A task that needs longer is too big: split it.
See hooks/README.md for the full guide.
"""
import json, re, sys
try:
    ti = json.load(sys.stdin).get("tool_input"); c = ti.get("command"); bg = ti.get("run_in_background") is True
except Exception: sys.exit(0)
if not isinstance(c, str): sys.exit(0)
c = c.replace("\\\n", " ")
c = re.sub(r"\b(?:ba|z|da)?sh\s+-c\s+(?:'([^']*)'|\"((?:\\.|[^\"\\])*)\")", lambda m: "; " + (m.group(1) or re.sub(r"\\(.)", r"\1", m.group(2) or "")) + " ;", c)  # `bash -c '...'` is code: unwrap it
def drop_heredocs(s):  # heredoc bodies not fed to a shell are a file being written, not commands
    out, lines, i = [], s.split("\n"), 0
    while i < len(lines):
        line = lines[i]; out.append(line); i += 1
        h = re.search(r"(?<!<)<<-?\s*\\?(['\"]?)([\w-]+)\1", line)
        if h and not re.search(r"(?<![\w.])(?:bash|sh|zsh|dash|eval|source)\b(?!\.)", line):
            while i < len(lines) and lines[i].strip() != h.group(2): i += 1
    return "\n".join(out)
c = re.sub(r"\"(?:\\.|[^\"\\])*\"|'[^']*'|(?:^|(?<=\s))#[^\n]*", '""', drop_heredocs(c))  # quotes and comments, whichever starts first
def drop_arith(s):  # $(( ... )) with nested parentheses
    while "$((" in s:
        i = s.index("$(("); j, depth = i + 3, 2
        while j < len(s) and depth: depth += {"(": 1, ")": -1}.get(s[j], 0); j += 1
        s = s[:i] + s[j:]
    return s
c = re.sub(r"\\.|\$\{[^}]*\}", "", drop_arith(c))  # escaped chars, $(( arithmetic )), ${parameter expansion}: their & is not a job
CMD = r"(?:^|[;&|({\n`]|(?:^|(?<=\s))!|\$\(|\b(?:do|then|else|if|elif|while|until)\b)\s*"  # a command position
OPTS = r"(?:\s+(?:-[ks]|--(?:kill-after|signal))(?:=|\s+)\S+|\s+--?(?![ks]\s|kill-after\b|signal\b)\w[\w-]*(?:=\S+)?)*"  # timeout's own options
def die(msg): sys.stderr.write("guard-detach: " + msg + "\n"); sys.exit(2)
if re.search(r"(?<![\w./-])(?:nohup|setsid|disown)(?![\w.-])", c) or re.search(r"(?<![&|<>])&(?![&>])", c):
    die("a detached job (nohup, setsid, disown, `&`) is invisible to the harness, so nothing wakes you when it ends. "
        "Use the Bash tool with run_in_background: true and `timeout 25m` (delegate) or `timeout 45m` (gate, QA). "
        "A dev server for screenshots: preview_start, or its own run_in_background call with a timeout.")
if bg:
    prefix = r"(?:\w+=\S*\s+|timeout" + OPTS + r"\s+\d\S*\s+|(?:env|nice|exec|command)(?:\s+-\S+(?:\s+(?!\w+=|(?:env|nice|exec|command|timeout)\b)[^-\s]\S*)?)*\s+)*"
    delegate = re.search(CMD + prefix + r"(?:\S*/)?(?:agy|codex|gemini|claude)\b", c)
    cap = 25 * 60 if delegate else 45 * 60
    t = re.search(CMD + r"(?:\w+=\S*\s+)*timeout" + OPTS + r"\s+(\d+(?:\.\d+)?)([smhd]?)\b", c)
    # shortcut: one `timeout` anywhere satisfies the check; upgrade to per-command if a session games it with `timeout 1 true; long-job`
    secs = float(t.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[t.group(2)] if t else 0
    if not 0 < secs <= cap:
        die("a background job needs `timeout <dur>` above 0 and at most %dm%s, so it always ends and wakes you. "
            "A job that needs longer is too big: split it." % (cap // 60, " (a delegate still running after 25 min is stuck)" if delegate else ""))
sys.exit(0)
