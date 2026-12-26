#!/usr/bin/env python3
"""guard-config
PLAIN GOAL: Agents must not edit ~/.config/dev-skills/config.json (it holds trusted_owners and live_checkout, which gate owner approvals and hook paths) or station-repos.json (the station listener repo registry; `dsconfig.py repos add/remove` are owner-only).
BLOCKS WHEN: Write/Edit targets that file, or a Bash command redirects into it, or runs sed -i, tee, cp, mv, install, ln, dd, truncate, rm or an interpreter that writes to it; or runs `dsconfig.py configure` / `install.sh --configure` at all (agents may not run configure; the owner does).
IF BLOCKED: Ask the owner to edit it, or have the owner run `./install.sh --configure`.
THREAT MODEL: a best-effort check against an agent that edits the config or runs configure by habit or by mistake. It blocks plain, quoted and path-prefixed forms (redirects, sed -i, tee, cp, mv, Write/Edit, `dsconfig.py configure`, `install.sh --configure`). It is NOT a boundary against an agent that hides what it does: deliberate obfuscation (eval, variables, base64, another interpreter, globs) is out of scope. A plain or quoted form that gets through is a bug.
See hooks/README.md.
"""
import json, os, re, shlex, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dsconfig
try:
    d = json.load(sys.stdin); ti = d.get("tool_input"); ti = ti if isinstance(ti, dict) else {}
except Exception: sys.exit(0)
def block(m): sys.stderr.write("guard-config: " + m + "\n"); sys.exit(2)
MSG = "the dev-skills config file (trusted_owners, live_checkout) is owner-only. Ask the owner to change it or to run ./install.sh --configure."
cwd = next((c for c in (d.get("cwd"), ti.get("cwd")) if isinstance(c, str) and os.path.isdir(c)), os.getcwd())  # the directory the command runs in, from the payload
real = lambda p: os.path.realpath(os.path.join(cwd, os.path.expandvars(os.path.expanduser(p))))  # cwd follows `cd` in the command (below)
home = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
TARGET = real(os.path.join(home, "dev-skills", "config.json"))
WRITER_OK = real(os.path.join(os.environ.get("XDG_STATE_HOME") or "~/.local/state", "model-guard", "writer-ok.json"))
TARGETS = {TARGET, real(os.path.join(home, "dev-skills", "station-repos.json")), WRITER_OK}  # the station repo registry (issue 179) is owner-only too
M = re.compile(r"\.config/dev-skills|XDG_CONFIG_HOME|DEV_SKILLS_CONFIG|" + re.escape(TARGET) + r"|station-repos\.json|writer-ok\.json")
# MW: a word that names the dir or the file (not prose or a sed script that only mentions the folder).
MW = re.compile(r"\.config/dev-skills/?(?:config\.json|station-repos\.json)?$|XDG_CONFIG_HOME|DEV_SKILLS_CONFIG|" + "|".join(re.escape(t) for t in TARGETS))
PROSE = re.compile(r"(?:^|(?<=[\s'\"(]))(and|at|of|the|under|see|is|are|into|or|with|not|remove|delete|edit|keep|keeps|use|uses|like)\s+(?:~|\$HOME|\$\{HOME\})/\.config/dev-skills/?(?=[\s'\".,;:)])")  # the folder named in a sentence: after a plain word like "and" or "see", never after a command or flag (chmod 777 <dir>)
def unprose(c): return re.sub(r"'[^']*'|\"[^\"]*\"", lambda m: PROSE.sub(r"\1", m.group(0)), c)
def hit(p): return real(p) in TARGETS or bool(re.search(r"\.config/dev-skills/(?:config|station-repos)\.json$", p))
for k in ("file_path", "notebook_path", "path"):
    if isinstance(ti.get(k), str) and hit(ti[k]): block(MSG)
cmd = ti.get("command") if isinstance(ti.get("command"), str) else ""
if d.get("tool_name") != "Bash":  # Codex apply_patch carries the patch text in `command`
    for p in re.findall(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$", cmd, re.M):
        if hit("".join(p).strip()): block(MSG)
    sys.exit(0)
cmd = cmd.replace("\\\n", " ")
writer_dir = os.path.dirname(WRITER_OK)
variables = {}
cdhit = bool(re.search(r"\.config/dev-skills|XDG_CONFIG_HOME", cmd))
def on(t):  # does this word name the file (or a variable/glob that may, when the command names the dir)?
    t = t.strip("'\"")
    t = variables.get(t.lstrip("$"), t) if t.startswith("$") and "/" not in t else t
    if t.startswith("$XDG_STATE_HOME/") and not os.environ.get("XDG_STATE_HOME"): t = os.path.expanduser("~/.local/state/") + t[len("$XDG_STATE_HOME/"):]
    if t and real(t) in TARGETS: return True  # a symlink, or a relative path after cd
    if t and real(t) == os.path.dirname(TARGET): return True  # the config dir itself (cp x . / -t DIR)
    if re.search(r"\s", t): return False  # a sentence (a commit message, a quoted text), not a path
    return bool(MW.search(t)) or (cdhit and (os.path.basename(t) in ("config.json", "station-repos.json") or re.search(r"[$`*?\[]", t) is not None))
bare = re.sub(r"\d*[<>]+&?[^\s;&|]*", " ", cmd.replace("\"", "").replace("'", ""))  # quotes do not hide a word from the shell
if re.search(r"stationrepos(?:\.py)?\s+(?:add|remove|manager)\b|stationrepos\.(?:write_file|main)\b", bare): block("agents may not run the station repo registry writer (add, remove, manager, write_file); the owner does.")
if re.search(r"dsconfig\.py\s+repos\s+(?:add|remove|manager)\b", bare): block("agents may not run `dsconfig.py repos add`, `remove`, or `manager`; the owner does. They write the owner-only station repo registry. (`repos list` and `repos check` are fine.)")
if re.search(r"dsconfig\.py\s+configure\b|install\.sh\b[^\n;&|]*--configure\b", bare): block("agents may not run configure (dry run or not); the owner does. It writes the owner-only config file. (A search for that text is blocked too: read the file instead.)")
SPLIT = re.compile(r"\n|;|&&|\|\||\||&(?!>)|\$\(|`")
WRITERS = {"tee", "truncate", "rm", "rmdir", "shred", "unlink", "touch", "chmod", "chown", "sponge", "mv", "ed", "ex", "vi", "vim", "nano", "emacs", "patch"}  # mv: moving the file or its dir away is a write too
DEST = {"cp", "mv", "install", "ln", "rsync", "dd"}  # only the destination (last word) is written
WRITEY = re.compile(r"\bopen\([^)]*['\"](?:[wax]|[rwax]b?t?\+)|unlink|rmtree|write_bytes|truncate|chmod|chown|rmdir|rename|\.touch|\.write|write_text|shutil|os\.(?:rename|replace|remove|unlink)|\bcopy|\bmove|dump|\bw\+?\b")
INTERP = re.compile(r"\b(python3?|node|perl|ruby|php|awk|bash|sh|zsh)\b")
def _segments(c):  # split on shell separators, but not on ; | & inside quotes
    mask = re.sub(r"'[^']*'|\"[^\"]*\"", lambda m: re.sub(r"[;&|\n`]|\$\(", "_", m.group(0)), c)
    out, last = [], 0
    for m in SPLIT.finditer(mask): out.append(c[last:m.start()]); last = m.end()
    return out + [c[last:]]
segs = _segments(cmd)
for n, seg in enumerate(segs):
    try: w = shlex.split(seg)
    except ValueError: w = seg.split()
    if not w: continue
    for x in w:
        if re.match(r"^[A-Za-z_]\w*=", x):
            k, value = x.split("=", 1); variables[k] = value
    if w[0] in ("cd", "pushd") and len(w) > 1: cwd = real(w[1])
    for i, t in enumerate(w):  # redirects, with or without a space after >
        m = re.search(r"\d*(?:>>?|>\|)(?!&)(.*)$", t)  # also `x>file` with no space
        if m and on(m.group(1) or (w[i + 1] if i + 1 < len(w) else "")): block(MSG)
    v = [os.path.basename(x) for x in w]
    names = set(v)
    if "git" in names and re.search(r"\b(checkout|restore|reset|rm|mv|apply|clean|stash|switch)\b", seg) and any(on(x) for x in w[1:]): block(MSG)
    for i, x in enumerate(v):  # issue 193: the script of `bash -c` (also -lc, behind a wrapper) is checked next, as commands
        if x in ("bash", "sh", "zsh", "dash"):
            c = next((j for j in range(i + 1, len(w)) if re.match(r"-[A-Za-z]*c[A-Za-z]*$", w[j])), len(w))
            segs[n + 1:n + 1] = _segments(next((a for a in w[c + 1:] if a[:1] not in "-+"), ""))
    if (names & WRITERS or "find" in names and "-delete" in w) and any(on(x) for x in w[1:]): block(MSG)
    if names & {"rm", "mv", "shred", "unlink"} and any(os.path.exists(real(x)) and any(T.startswith(real(x).rstrip(os.sep) + os.sep) for T in TARGETS) for x in w[1:] if not x.startswith("-")): block(MSG)  # removing or moving a parent dir
    if names & {"sed", "perl", "ruby"} and any(re.match(r"^-\w*i|^--in-place", x) for x in w) and any(on(x) for x in w[1:]): block(MSG)
    if names & DEST:
        args = [x for x in w[1:] if not x.startswith("-") or x.startswith("of=")]
        ts = [x[3:] if x.startswith("of=") else x for x in args]
        if (ts and (on(ts[-1]) or real(ts[-1]) == writer_dir)) or any(x.startswith("-t") and (on(x[2:]) or real(x[2:]) == writer_dir) for x in w) or any(x.startswith("--target-directory=") and (on(x.split("=", 1)[1]) or real(x.split("=", 1)[1]) == writer_dir) for x in w) or any((on(w[j + 1]) or real(w[j + 1]) == writer_dir) for j, x in enumerate(w[:-1]) if x in ("-t", "--target-directory")): block(MSG)
cmd2 = unprose(cmd)
if INTERP.search(cmd) and WRITEY.search(cmd) and (M.search(cmd2) or any(on(x) for x in re.findall(r"[^\s'\"()=,;]*/[^\s'\"()=,;]*", cmd2))): block(MSG)  # scripts span segments (; and here-documents), so the whole command is checked; the folder named in a sentence is not a path
sys.exit(0)
