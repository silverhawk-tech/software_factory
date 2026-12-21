#!/usr/bin/env python3
"""guard-secrets
PLAIN GOAL: Keep secrets (passwords, keys, tokens) off the screen and out of logs.
BLOCKS WHEN: A command would print secret values, read .env files or dump the environment.
IF BLOCKED: List names only, or run the program through your secrets manager (for example doppler run) without printing.
See hooks/README.md for the full guide.
"""
import json, re, sys
try:
    ti = json.load(sys.stdin).get("tool_input"); c = ti.get("command") if isinstance(ti, dict) else ""
    c = c if isinstance(c, str) else ""
except Exception: sys.exit(0)
c = c.replace("\\\n", " ")  # line continuation
# Text inside a here-document is data written to a file, not a command: drop the BODY (the command line itself stays scanned).
# But a here-document fed to an interpreter IS a command, so keep its body when the line names one.
RUNS_CODE = re.compile(r"\b(bash|sh|zsh|dash|ksh|python3?|node|perl|ruby|ssh|psql|source|eval|xargs)\b")
def _heredoc(m):
    first = m.group(0).split("\n", 1)[0]
    before = first.split("<<", 1)[0]
    quoted = before.count("'") % 2 or before.count('"') % 2 or re.search(r"(^|\s)#", before)  # << inside a quote or a comment is not a here-document
    expands = not m.group(1) and re.search(r"\$\(|`", m.group(0))  # unquoted delimiter: the body is expanded and may run commands
    return m.group(0) if quoted or expands or RUNS_CODE.search(first) else first
c = re.sub(r"[^\n]*(?<!<)<<(?!<)-?\s*(['\"]?)(\w+)\1[^\n]*\n[\s\S]*?\n[ \t]*\2[ \t]*(?=\n|$)", _heredoc, c)
def block(m): sys.stderr.write("guard-secrets: " + m + "\n"); sys.exit(2)
DOP = r"\bdoppler(?:\s+-{1,2}[\w-]+(?:=\S+|\s(?!-)\S+)?)*\s+secrets\b"  # also with global flags between doppler and secrets
if re.search(DOP + r"\s+(get|download)\b", c): block("doppler secrets get/download prints values. Use your secrets manager (for example doppler) to list names only (`doppler secrets --only-names`) or run without echoing (`doppler run -- <cmd>`).")
for m in re.finditer(DOP + r"([^\n;&|#]*)", c):  # only the arguments of this command count, not a comment after it
    if not (re.search(r"--only-names(?:=true)?(?=\s|$)", m.group(1)) or re.search(r"(?<!\S)set(?!\S)", m.group(1))): block("use your secrets manager (for example doppler) with names only (`doppler secrets --only-names`).")
# Any use of a real .env file except writing it, loading it into a process (--env-file) or listing it. Example/sample files are fine.
P = r"(?:^|[;&|]\s*|(?<!\$)\(\s*|\bsudo\s+)"  # a command position ("$(" is not one: `cat $(ls .env)` reads the file)
def _strip(m):
    pre = m.string[:m.start()]
    inside = pre.count("$(") > pre.count(")") or pre.count("`") % 2  # inside a command substitution `ls` is run for its output, which another command reads
    return m.group(0) if m.group("ls") and inside else ""
RUNNERS = r"(?:node|docker|podman|deno|bun|uv|npm|npx|pnpm|yarn|dotenv|python3?)"  # programs that take --env-file to load a file without printing it
e = re.sub(r"[\w./-]*\.env\.(?:example|sample)[\w./-]*|\b" + RUNNERS + r"\b[^\n;&|]*?--env-file[= ]\S+|(?<!<)>>?\s*\S*\.env\S*|(?P<ls>" + P + r"(?:ls|stat|test|touch|chmod|rm)\b[^\n;&|)$`]*)", _strip, c, flags=re.M)
if re.search(r"(?:^|[\s'\"=@<:/{,(\\])\.env(?![A-Za-z0-9_-])", e): block("do not read .env files.")
PE = r"(?:^|[;&|(`]\s*|\$\(\s*|\bsudo\s+)"  # a command position, including inside $( )
if re.search(r"\bprintenv\b", c) or re.search(PE + r"(?:\S*/)?env\b(?:\s+-\S+(?:\s+\w+)?)*\s*(?:$|\d?[|;&><)`])", c, re.M) or re.search(r"doppler\s+run[^\n]*--\s*(?:\S*/)?(printenv|env)\b", c) \
   or re.search(r"/proc/[^\s/]+/environ|\bexport\s+-p\b|\bdeclare\s+-[xp]\b|\bcompgen\s+-e\b|" + PE + r"(set|export|declare|typeset)\s*($|[|;&>)])|\btypeset\s+-[a-zA-Z]*[xp]", c, re.M): block("do not dump the environment.")
if re.search(r"\b(echo|printf)\b[^\n;&|]*\$\{?[A-Z0-9_]*(KEY|SECRET|TOKEN|PASSWORD|URL)", c): block("do not echo secret-looking variables.")
sys.exit(0)
