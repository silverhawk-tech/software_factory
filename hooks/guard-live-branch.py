#!/usr/bin/env python3
"""guard-live-branch
PLAIN GOAL: Keep the live dev-skills checkout on its base branch; new branches belong in a linked worktree.
BLOCKS WHEN: a Bash command runs `git checkout -b|-B` or `git switch -c|-C|--create|--force-create` (including after `git -C DIR` or `-c k=v`, or in a compound command) targeting the live checkout (`~/dev-skills`, or `DEV_SKILLS_LIVE`), rather than a linked worktree or another repo. Words in quotes, comments and heredoc bodies do not count.
IF BLOCKED: Create a worktree instead: `git worktree add ../dev-skills-<name> -b <branch> origin/main`.
See hooks/README.md for the full guide.
"""
import json, os, re, subprocess, sys

try:
    data = json.load(sys.stdin)
    ti = data.get("tool_input") or {}
    c = ti.get("command")
    hook_cwd = ti.get("cwd") or data.get("cwd") or os.getcwd()
except Exception:
    sys.exit(0)
if not isinstance(c, str):
    sys.exit(0)

_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)
try:
    import dsconfig
    _default_live = dsconfig.path("live_checkout") or "~/dev-skills"
except Exception:
    _default_live = "~/dev-skills"
LIVE = os.path.realpath(os.path.expanduser(os.environ.get("DEV_SKILLS_LIVE") or _default_live))

def drop_heredocs(s):
    out, lines, i = [], s.split("\n"), 0
    while i < len(lines):
        line = lines[i]; out.append(line); i += 1
        h = re.search(r"(?<!<)<<-?\s*\\?(['\"]?)([\w-]+)\1", line)
        if h and not re.search(r"(?<![\w.])(?:bash|sh|zsh|dash|eval|source)\b(?!\.)", line):
            while i < len(lines) and lines[i].strip() != h.group(2): i += 1
    return "\n".join(out)

c = c.replace("\\\n", " ")
c = re.sub(r"\b(?:ba|z|da)?sh\s+-c\s+(?:'([^']*)'|\"((?:\\.|[^\"\\])*)\")", lambda m: "; " + (m.group(1) or re.sub(r"\\(.)", r"\1", m.group(2) or "")) + " ;", c)
qs = []
def _mask(m):
    s = m.group(0)
    if s.startswith("#"): return ""
    qs.append(re.sub(r"\\(.)", r"\1", s[1:-1]) if s.startswith('"') else s[1:-1])
    return "__Q%d__" % (len(qs) - 1)
c = re.sub(r"\"(?:\\.|[^\"\\])*\"|'[^']*'|(?:^|(?<=\s))#[^\n]*", _mask, drop_heredocs(c))

def unq(t): return re.sub(r"__Q(\d+)__", lambda m: qs[int(m.group(1))], t)

def is_live_checkout(target):
    try:
        target = os.path.realpath(os.path.expanduser(target))
        if not os.path.isdir(target): return False
        r = subprocess.run(["git", "rev-parse", "--git-dir", "--git-common-dir", "--show-toplevel"], cwd=target, capture_output=True, text=True, timeout=5)
        if r.returncode != 0: return False
        lines = r.stdout.strip().splitlines()
        if len(lines) < 3: return False
        gd = os.path.realpath(os.path.join(target, lines[0]))
        gcd = os.path.realpath(os.path.join(target, lines[1]))
        top = os.path.realpath(lines[2])
        return gd == gcd and top == LIVE
    except Exception:
        return False

GIT_CMD = re.compile(r"(?:^|[\s(!])git\b((?:\s+(?:-[Cc]\s+\S+|-[Cc]\S+|--[\w-]+(?:=\S+)?|-[pP]))*)\s+(checkout|switch)\b(.*)$")
cur, prev = os.path.realpath(os.path.expanduser(str(hook_cwd))), os.path.realpath(os.path.expanduser(str(hook_cwd)))

for seg in re.split(r"&&|\|\||[;|\n]", c):
    m_cd = re.match(r"^\s*(\(?)\s*cd(?:\s+(\S+))?\s*\)?\s*$", seg)
    if m_cd:  # shortcut: a (subshell) cd counts too, so `(cd /tmp); git checkout -b x` slips past; upgrade if a session does that
        arg = unq(m_cd.group(2)) if m_cd.group(2) else "~"
        t = prev if arg == "-" else os.path.normpath(os.path.join(cur, os.path.expanduser(arg)))
        if "$" not in t: prev, cur = cur, t
    m = GIT_CMD.search(seg)
    if not m: continue
    opts, sub, args = m.group(1), m.group(2), m.group(3).split(" -- ")[0]
    new_br = re.search(r"(?:^|\s)-[a-zA-Z]*[bB]", args) if sub == "checkout" else re.search(r"(?:^|\s)(?:-[a-zA-Z]*[cC]|--(?:force-)?create\b)", args)
    if not new_br: continue
    target = cur
    for d in re.findall(r"(?:^|\s)-C\s*(\S+)", opts):
        target = os.path.normpath(os.path.join(target, os.path.expanduser(unq(d))))
    if is_live_checkout(target):
        sys.stderr.write("guard-live-branch: do not create a new branch in the live checkout (%s). Use `git worktree add ../dev-skills-<name> -b <branch> origin/main` instead.\n" % LIVE)
        sys.exit(2)

sys.exit(0)
