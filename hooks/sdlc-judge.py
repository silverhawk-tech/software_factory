#!/usr/bin/env python3
"""sdlc-judge (Stop hook)
PLAIN GOAL: The manager does not end its turn with its own Feature half-way through the pipeline and nothing set to wake it.
HOW: the decision table `hooks/sdlc-table.json` (approved rows, first match wins, `enforce: judge` rows with a `match`) is walked over facts measured now: git and gh state of a feature branch this session worked on (its cwd, or a folder it ran `cd`/`git -C` into recently), the stage records, running and detached jobs, delegates and the transcript. A matching row names the exact next step; the stop is refused with it. No block while a background job of this session runs (its end wakes the manager) or when the turn ended on a question to the owner (wrap_up with an ask), except the rows that watch the job itself (a polling loop, a silent or stuck delegate).
The same row is repeated at most `cap` times in a row (3, CI running 1), then the stop is allowed (no endless loop). Every decision adds one line (row id, time, facts, result) to `sdlc-judge-audit.jsonl` beside the state file. A broken table, or any other error, lets the turn end.
`--check --cwd DIR --session ID [--transcript FILE] [--facts JSON]` prints the decision as JSON without blocking or counting (the manager-watch watchdog uses it).
IF BLOCKED: take the named next step (`reference/decision-rights.md`: the manager does it, never asks), or start the long part with run_in_background, or ask the owner if it is on the owner's list.
See hooks/README.md for the full guide.
"""
import datetime, fcntl, importlib.util, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lane
SD = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "model-guard")
STATE, AUDIT = os.path.join(SD, "sdlc-judge.json"), os.path.join(SD, "sdlc-judge-audit.jsonl")
TABLE = os.environ.get("SDLC_JUDGE_TABLE") or os.path.join(HERE, "sdlc-table.json")
BASE = {"main", "master", "develop", "HEAD"}
TAIL, MAX_BRANCHES, SERIES = 600, 4, 3  # SERIES: blocks in a row across all rows while nothing moves (no commit, owner prompt or new background job)

def sh(cmd, cwd):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired): return 1, ""

def claude_pid():
    if os.environ.get("SDLC_JUDGE_CLAUDE_PID"): return int(os.environ["SDLC_JUDGE_CLAUDE_PID"])  # tests
    pid = os.getpid()
    for _ in range(8):
        pid = int(open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[1])
        if pid <= 1: return 0
        if open("/proc/%d/comm" % pid).read().strip() == "claude": return pid
    return 0

def harness_view():  # command lines of the run_in_background Bash jobs: child shells of this claude process; a detached one is not (guard-detach). None: the process tree cannot be seen
    try: pid = claude_pid()
    except Exception: return None
    if pid <= 1: return None
    out = []
    try: tasks = os.listdir("/proc/%d/task" % pid)
    except OSError: return None
    for t in tasks:
        try: kids = open("/proc/%d/task/%s/children" % (pid, t)).read().split()
        except OSError: continue
        for k in kids:
            try: cl = open("/proc/%s/cmdline" % k).read()
            except OSError: continue
            if "shell-snapshots" in cl: out.append(cl.replace("\0", " "))
    return out

def harness_jobs(): return harness_view() or []

_LOOP = re.compile(r"\b(?:while|until)\s+(.+?)[;\n]\s*do\b(.+?)\bdone\b", re.S)
_WAITS = re.compile(r"pgrep|kill -0|\bgh\s|\[ -[ef] |test -[ef]")
def polls(cmd):  # R09: a real `while|until COND; do ... sleep ... done` loop that waits on a process, gh or a file; loose words in a prompt or a one-off command (`ps`, a single `sleep`) are not a loop
    return any(re.search(r"\bsleep\b", m.group(1) + " " + m.group(2)) and _WAITS.search(m.group(1) + " " + m.group(2)) for m in _LOOP.finditer(cmd))

def detached(top):  # shortcut: orphans (parent init or systemd) working inside this checkout; a daemon started there on purpose counts too, capped like any row
    n, me = 0, os.getpid()
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) == me: continue
        try:
            ppid = int(open("/proc/%s/stat" % d).read().rsplit(")", 1)[1].split()[1])
            cwd = os.readlink("/proc/%s/cwd" % d)
            if (ppid == 1 or open("/proc/%d/comm" % ppid).read().strip() == "systemd") and (cwd == top or cwd.startswith(top + "/")) and open("/proc/%s/cmdline" % d).read(): n += 1
        except (OSError, ValueError, IndexError): continue
    return n

def tail(path):
    try: lines = open(path).read().splitlines()[-TAIL:]
    except Exception: return []
    out = []
    for l in lines:
        try: r = json.loads(l)
        except ValueError: continue
        if not isinstance(r, dict): continue
        m = r.get("message")
        if m is not None:
            if not isinstance(m, dict): r["message"] = m = {}
            c = m.get("content")
            if isinstance(c, list):
                m["content"] = c = [b for b in c if isinstance(b, dict)]
                for b in c:  # every helper may then read text, input and ids without checking
                    if "text" in b and not isinstance(b["text"], str): b["text"] = ""
                    if "input" in b and not isinstance(b["input"], dict): b["input"] = {}
                    if "name" in b and not isinstance(b["name"], str): b["name"] = ""
                    for k in ("id", "tool_use_id"):
                        if k in b and not isinstance(b[k], str): b[k] = str(b[k])
            elif c is not None and not isinstance(c, str): m["content"] = None
        out.append(r)
    return out

HARNESS = ("<task-notification>", "<side-sessions-event>", "Stop hook feedback")
def is_prompt(r):  # the owner's prompt: a user row with no tool result that is not a meta row or a harness event
    c = (r.get("message") or {}).get("content")
    if r.get("type") != "user" or r.get("isMeta") or r.get("isCompactSummary") or (isinstance(c, list) and any(b.get("type") == "tool_result" for b in c)): return False
    text = c if isinstance(c, str) else " ".join(str(b.get("text") or "") for b in c or [] if b.get("type") == "text")
    return not text.lstrip().startswith(HARNESS)

def asked_owner(rows):  # the turn ended on a question to the owner (wrap_up with an ask); AskUserQuestion waits for its answer inside the turn
    for r in reversed(rows):
        c = (r.get("message") or {}).get("content")
        if is_prompt(r): return False  # the owner's last prompt: nothing after it asked
        for b in reversed(c if isinstance(c, list) else []):
            if b.get("type") == "tool_use":
                n, i = b.get("name", ""), b.get("input") or {}
                return n.endswith("wrap_up") and bool(i.get("ask"))
    return False

def waiting_session(rows):  # sessions this one started with wake_when_done that have not reported yet: the app continues the manager when they do
    # shortcut: the transcript cannot show a session the user stopped or archived (it never reports); the watchdog's R12 covers an idle one. Upgrade with a live session list.
    started, failed, n = {}, set(), 0
    for r in rows:
        for b in blocks(r, "tool_use"):
            nm, i = b.get("name", ""), b.get("input") or {}
            if nm.endswith("start_session") and i.get("wake_when_done") is True: started[b.get("id")] = True; n += 1
            elif nm.endswith(("stop_session", "archive_session")): n = max(0, n - 1)  # the manager ended one itself: it will not report
        for b in blocks(r, "tool_result"):
            if b.get("is_error") and b.get("tool_use_id") in started and b["tool_use_id"] not in failed: failed.add(b["tool_use_id"]); n = max(0, n - 1)  # refused or failed to start
        c = (r.get("message") or {}).get("content")
        text = c if isinstance(c, str) else " ".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text") if isinstance(c, list) else ""
        if r.get("type") == "user" and "<side-sessions-event>" in text: n = max(0, n - 1)  # one report; a tool result that merely quotes the tag does not count
    return n > 0

GIT = r"\bgit\b(?:\s+(?:-[cC]\s+(?:\"[^\"]*\"|'[^']*'|\S+)|--[\w-]+(?:=\S+)?))*\s+(?:commit|push|add|merge|rebase|tag|mv|rm|reset|cherry-pick|apply|am|checkout|switch|restore|stash|pull)\b"
WRITE = re.compile(GIT + r"|\bsed\s+-[a-z]*i|\b(?:tee|touch|mv|cp|rm|mkdir)\s")
REDIR = re.compile(r"(?<![\d&=<-])>>?\s*(?!&)(\S+)")
FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")

def folders(rows, cwd):  # the session's cwd, then every folder it wrote in (a commit, push or file edit); most recent last. A repo it only read is not its Feature.
    seen, cur, prev = [cwd], cwd, cwd
    def at(p, base): p = os.path.expanduser(p.strip("'\"")); return None if "$" in p else os.path.normpath(p if os.path.isabs(p) else os.path.join(base, p))
    for r in rows:
        for b in ((r.get("message") or {}).get("content") or []) if isinstance((r.get("message") or {}).get("content"), list) else []:
            if b.get("type") != "tool_use": continue
            i = b.get("input") or {}
            if b.get("name") in FILE_TOOLS:
                p = i.get("file_path") or i.get("notebook_path")
                if isinstance(p, str) and os.path.isabs(p): seen.append(os.path.dirname(p))
            elif b.get("name") == "Bash":
                for seg in re.split(r"&&|\|\||[;|\n]", str(i.get("command", ""))):
                    m = re.match(r"\s*(\(?)\s*cd(?:\s+(\"[^\"]+\"|'[^']+'|[^\s;&|)]+))?\s*\)?\s*$", seg)
                    if m and not m.group(1):  # cd carries to the next call in the main session; a (subshell) cd does not
                        t = prev if m.group(2) == "-" else at(m.group(2) or "~", cur)
                        if t: prev, cur = cur, t
                    plain = re.sub(r"\"[^\"]*\"|'[^']*'", "''", seg)  # a quoted `=>` or `->` is not a redirect
                    c = re.search(r"\bgit\s+-C\s+(\"[^\"]+\"|'[^']+'|\S+)", seg)
                    where = (at(c.group(1), cur) if c else cur)
                    if where and WRITE.search(plain if not c else seg): seen.append(where)
                    for t in REDIR.findall(plain):
                        if t != "/dev/null": seen.append(os.path.dirname(at(t, cur) or "") or cur)  # a redirect writes where its target is
    return [x for x in seen if x]


def stage():
    s = importlib.util.spec_from_file_location("stage_record", os.path.join(HERE, "stage-record.py")); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m

# ---- the table -------------------------------------------------------------
COND = re.compile(r"^(!?)(\w+)(?:(==|!=|>=|<=|>|<)([\w.\-]+))?$")

STAGES = (None, "implement", "gate", "review", "pr", "ci", "qa", "merge", "smoke", "owner")  # the console draws these in order

class TableError(Exception): pass

def load_table(path=TABLE):
    try: t = json.load(open(path))
    except (OSError, ValueError) as e: raise TableError("cannot read %s: %s" % (path, e))
    if not isinstance(t, dict) or not isinstance(t.get("rows"), list) or not isinstance(t.get("guard"), list): raise TableError("table needs `guard` and `rows`")
    seen = set()
    def conds(where, cs, th):
        if not isinstance(cs, list): raise TableError("%s: conditions must be a list" % where)
        for c in cs:
            m = COND.match(c) if isinstance(c, str) else None
            if not m or m.group(2) not in CALC: raise TableError("%s: bad condition %r" % (where, c))
            if m.group(1) and m.group(3): raise TableError("%s: no ! with a comparison: %r" % (where, c))
            if m.group(3) in (">=", "<=", ">", "<") and m.group(4) not in th and not re.match(r"^\d+(\.\d+)?$", m.group(4)): raise TableError("%s: unknown threshold in %r" % (where, c))
    for r in t["rows"]:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or r["id"] in seen: raise TableError("row without a unique id")
        seen.add(r["id"])
        if r.get("enforce") not in ("judge", "skill") or r.get("wave") not in (1, 2): raise TableError("%s: enforce or wave" % r["id"])
        if r["enforce"] != "judge" or (r["wave"] == 2 and "match" not in r): continue  # skill rows and unbuilt wave 2 rows are kept, not evaluated
        th = r.get("thresholds")
        if not isinstance(th, dict) or not isinstance(r.get("cap"), int) or r["cap"] < 1 or not isinstance(r.get("profile"), str): raise TableError("%s: thresholds, cap or profile" % r["id"])
        for w in [r.get("next")] + [v.get("next") for v in r.get("variants") or [] if isinstance(v, dict)]:  # a name that is no fact would crash when the row fires
            for ph in re.findall(r"\{([^{}]*)\}", w if isinstance(w, str) else ""):
                if ph not in CALC and ph not in th: raise TableError("%s: unknown {%s} in the next step" % (r["id"], ph))
        conds(r["id"], r.get("guard", t["guard"]), th)
        conds(r["id"], r.get("match"), th)
        vs = r.get("variants")
        if vs is None and not (r.get("allow") or isinstance(r.get("next"), str)): raise TableError("%s: needs next, allow or variants" % r["id"])
        for v in vs or []:
            if not isinstance(v, dict) or not isinstance(v.get("id"), str): raise TableError("%s: variant without id" % r["id"])
            conds(r["id"] + "." + v["id"], v.get("when"), th)
            if not (v.get("allow") or r.get("allow") or isinstance(v.get("next"), str) or isinstance(r.get("next"), str)): raise TableError("%s.%s: needs next or allow" % (r["id"], v["id"]))
            if not isinstance(v.get("cap", r["cap"]), int): raise TableError("%s.%s: cap" % (r["id"], v["id"]))
            if v.get("stage", r.get("stage")) not in STAGES: raise TableError("%s.%s: stage" % (r["id"], v["id"]))
        if r.get("stage") not in STAGES: raise TableError("%s: stage" % r["id"])
    return t

# ---- facts, measured when a condition asks for them ------------------------
def ts(r):
    try: return datetime.datetime.fromisoformat(r["timestamp"]).timestamp()
    except Exception: return None

def blocks(r, kind):
    c = (r.get("message") or {}).get("content")
    return [b for b in c if isinstance(b, dict) and b.get("type") == kind] if isinstance(c, list) else []

def notice_text(r):  # the text of a row that can carry a background-job notice, else ""
    a = r.get("attachment")
    if r.get("type") == "attachment":  # a notice that arrives mid-turn is queued; only the harness sets this origin
        ok = isinstance(a, dict) and a.get("type") == "queued_command" and (a.get("origin") or {}).get("kind") == "task-notification"
        return a["prompt"] if ok and isinstance(a.get("prompt"), str) else ""
    m = r.get("message") or {}
    c = m.get("content") if r.get("type") in ("user", "api-request-blob") else None
    if isinstance(c, list): c = "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(c, str): return ""
    # after a compaction the harness logs a notice as an api-request-blob row (role user), inside its own system-notification reminder;
    # other reminders may come first, and text outside that reminder never counts
    if r.get("type") == "api-request-blob":
        if m.get("role") != "user": return ""
        return "\n".join(re.findall(r"<system-reminder>\n\[SYSTEM NOTIFICATION - NOT USER INPUT\].*?</system-reminder>", c, re.S))
    return c

def notices(r):  # (tool-use id, output file, status) of every background-job notice in a transcript row
    c = notice_text(r)
    return [(m.group(1), m.group(2), m.group(3)) for m in re.finditer(r"<tool-use-id>([^<]+)</tool-use-id>\s*<output-file>([^<]+)</output-file>\s*<status>([^<]+)</status>", c)]

def _strip_cmd(s, quotes=True):  # drop heredoc bodies and (unless quotes=False) quoted strings before matching a delegate command
    out, lines, i = [], s.split("\n"), 0
    while i < len(lines):
        line = lines[i]; out.append(line); i += 1
        h = re.search(r"(?<!<)<<-?\s*\\?(['\"]?)([\w-]+)\1", line)
        if h:
            while i < len(lines) and lines[i].strip() != h.group(2): i += 1
    return re.sub(r"\"(?:\\.|[^\"\\])*\"|'[^']*'", '""', "\n".join(out)) if quotes else "\n".join(out)

_DEL_CMD = re.compile(
    r"(?:^|[;&|(\n])\s*(?:\w+=\S*\s+)*"
    r"(?:timeout(?:\s+(?:-[ks]|--(?:kill-after|signal))(?:=|\s+)\S+|\s+--?(?![ks]\s|kill-after\b|signal\b)\w[\w-]*(?:=\S+)?)*\s+\d\S*\s+(?:\w+=\S*\s+)*)?"
    r"(?:agy|codex\s+exec|ai-delegator)\b"
)

# a quoted string is skipped whole (prompt text), unless it is the target of a redirect or tee
_LOG = re.compile(r"\"(?:\\.|[^\"\\])*\"|'[^']*'|(?:^|[\s|;&])(?:&?\d?>>?|tee(?:\s+-\w+)*\s)\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s&|;<>'\"]+))")

def _expand(s, cmd):  # a path as the shell saw it: $VAR, ${VAR} from assignments in the same command (then the hook's env), and ~. None if a $ is left (set in an earlier command: not knowable)
    env = dict(os.environ)  # assignments are read outside quoted text; a quoted value ("$(mktemp -d)") is not knowable, so it must not fall back to the env
    env.update((k, "$" if any(c in v for c in "\"'`") else v) for k, v in re.findall(r"(?:^|[;&\s])(\w+)=([^\s;&|]*)", _strip_cmd(cmd)))
    for _ in range(2):
        s = re.sub(r"\$\{?(\w+)\}?", lambda m: env.get(m.group(1), m.group(0)), s)
        if len(s) > 4096: return None  # a self-referencing assignment must not grow without bound
    s = os.path.expanduser(s)
    return None if "$" in s else s

def delegates(rows, now, top=None):  # background delegate CLIs started in this transcript and not yet reported finished
    run, ended, bg, stops = {}, set(), {}, {}  # bg: the harness task id -> tool-use id; stops: a TaskStop call id -> the job it stops
    for r in rows:
        for b in blocks(r, "tool_use"):
            i = b.get("input") or {}
            if b.get("name") == "TaskStop" and isinstance(i.get("task_id"), str) and i["task_id"] in bg: stops[b.get("id")] = bg[i["task_id"]]  # stopped on purpose (once the call succeeds): it will not report, so it is not waited on
            cmd = str(i.get("command", ""))
            stripped = _strip_cmd(cmd) if b.get("name") == "Bash" and i.get("run_in_background") else ""
            if stripped and _DEL_CMD.search(stripped):
                m = re.search(r"(?:\s-o|\s--out(?:put)?)[ =]['\"]?([^\s'\"]+)", cmd)
                e = _expand(m.group(1), cmd) if m else None
                p = os.path.join(top or "", e) if e else None  # a relative -o path is the checkout's, not the hook's; an unexpandable one is treated as no -o
                logs = [os.path.join(top or "", x) for m2 in _LOG.finditer(_strip_cmd(cmd, False)) if any(m2.groups()) and not (m2.group(1) or m2.group(2) or m2.group(3)).startswith("/dev/") for x in [_expand(next(g for g in m2.groups() if g), cmd)] if x]  # the job's own live log: the harness output file stays empty for a redirected job
                base = os.path.basename(e or m.group(1)) if m else ""
                run[b.get("id")] = {"id": b.get("id"), "t": ts(r) or now, "out": ([p] if p else []) + logs, "explicit": p, "raw": base if base and "$" not in base else None}  # raw: the -o basename, which /proc/<pid>/cmdline holds whether or not the shell had expanded the directory
        for b in blocks(r, "tool_result"):
            m = re.search(r"written to: (\S+)", json.dumps(b.get("content")))
            if b.get("tool_use_id") in stops and not b.get("is_error"): ended.add(stops[b["tool_use_id"]])
            t = re.search(r"background with ID: ([\w-]+)", json.dumps(b.get("content")))
            if t and b.get("tool_use_id") in run: bg[t.group(1)] = b["tool_use_id"]
            if m and b.get("tool_use_id") in run: run[b["tool_use_id"]]["out"].append(m.group(1).rstrip(".\\\""))
        ended.update(n[0] for n in notices(r))
    return [d for k, d in run.items() if k not in ended]

_DEL_LIVE = re.compile(r"\b(?:agy|codex\s+exec|ai-delegator)\b")
def live_delegates(rows, now, top=None):  # R10: only delegates whose process still runs. A delegate whose end the transcript never showed (no notice parsed, the result read another way) is not stuck: it is gone. Without a view of the process tree (tests, no /proc), the transcript decides alone
    ds = delegates(rows, now, top)
    jobs = harness_view() if ds else None
    if jobs is None: return ds, False
    live = [j for j in jobs if _DEL_LIVE.search(j)]
    out, free = [], list(live)
    for d in ds:  # a delegate with its own -o is matched by that argument
        j = next((j for j in free if d["raw"] and d["raw"] in j), None)
        if j: out.append(d); free.remove(j)
    rest = sorted((d for d in ds if not d["raw"]), key=lambda d: d["t"])  # a delegate with -o whose argument is in no live job has ended
    return out + (rest[-len(free):] if free else []), True  # the others: as many as there are live delegate jobs left, newest first (the older ones ended first)

def fsize(p):
    try: return os.path.getsize(p)
    except OSError: return None

def in_proc_cmdlines(needle):
    for d in os.listdir("/proc"):
        if d.isdigit() and int(d) != os.getpid():
            try:
                if needle in open("/proc/%s/cmdline" % d).read().replace("\0", " "): return True
            except OSError: pass
    return False

def state_rel(br): return ".aidlc/" + br.replace("/", "-") + ".json"  # shared by assign() and Facts.git()

class Facts:
    def __init__(self, rows, now, extra, sr, top=None, br=None, checked=True):
        # checked: br is the branch checked out in top. A registered Feature's branch (--branch) may not be: its facts come from the branch and its PR, never from the worktree.
        self.rows, self.now, self.extra, self.sr, self.top, self.br, self.checked, self.c, self.used, self.th = rows, now, extra, sr, top, br, checked, {}, {}, {}
    def rev(self):  # the commit this branch's facts are about
        return "HEAD" if self.checked else (self.git()["head"] or "refs/heads/" + self.br)  # gone everywhere: a ref git cannot resolve gives empty facts, never the checkout's
    def __getitem__(self, k):
        if k in self.th and k not in CALC: return self.th[k]  # a threshold named in the next-step wording
        if k not in self.c: self.c[k] = self.extra[k] if k in self.extra else CALC[k](self)
        return self.c[k]
    def fact(self, k):
        v = self[k]; self.used[k] = v if isinstance(v, (int, float, bool)) else str(v)[:80]; return v
    def git(self):
        if "_git" not in self.c:
            top, sf = self.top, state_rel(self.br)
            excl = ["--", ".", ":(top,exclude,literal)" + sf]  # assign() writes the next step here; any other change still counts
            _, dirty = sh(["git", "status", "--porcelain", "--untracked-files=no"] + excl, top) if self.checked else (0, "")
            staged_only = bool(dirty) and sh(["git", "diff", "--quiet"] + excl, top)[0] == 0  # every change is staged: the gate is committing them (its pre-commit run takes minutes), not the story being built
            rc, ahead = sh(["git", "rev-list", "--count", "@{u}..HEAD" if self.checked else "origin/%s..refs/heads/%s" % (self.br, self.br)], top)
            hrc, head = sh(["git", "rev-parse", "HEAD" if self.checked else "refs/heads/%s" % self.br], top)
            if hrc: head = ""  # a registered branch deleted after its merge: its head is the PR's
            if not self.checked and not rc and ahead.strip() == "0":  # nothing unpushed: the pushed branch is the head; a local ref left behind is stale
                orc, oh = sh(["git", "rev-parse", "refs/remotes/origin/%s" % self.br], top)
                if not orc: head = oh
            try: g = subprocess.run(["gh", "pr", "view", self.br, "--json", "number,state,isDraft,baseRefName,headRefName,headRefOid,url,statusCheckRollup,mergeable"], cwd=top, capture_output=True, text=True, timeout=30)
            except (OSError, subprocess.TimeoutExpired): g = None
            broken = g is None or bool(g.returncode and "no pull requests found" not in g.stderr)  # gh offline, no remote, logged out
            try: pr = json.loads(g.stdout) if g and g.returncode == 0 else None
            except ValueError: pr, broken = None, True
            if pr and not head: head = pr["headRefOid"]
            if pr and rc: ahead = "0" if head == pr["headRefOid"] else "some"; rc = 0  # no upstream: compare with the PR head
            if pr and pr["state"] != "OPEN" and ahead != "0":  # state-only local commits after close/merge must not block R33.closed or R34
                rng = "%s..%s" % (pr["headRefOid"], "HEAD" if self.checked else "refs/heads/" + self.br)
                lrc, paths = sh(["git", "log", "--format=", "--name-only", "--no-renames", "--diff-merges=separate", rng], top)
                if lrc == 0 and paths and all(p == sf for p in paths.splitlines() if p): ahead, rc, head = "0", 0, pr["headRefOid"]
            self.c["_git"] = dict(dirty=bool(dirty), staged_only=staged_only, rc=rc, ahead=ahead, head=head, pr=pr, broken=broken)
        return self.c["_git"]
    def ci(self):
        if "_ci" not in self.c:
            st = {}
            for x in (self.git()["pr"] or {}).get("statusCheckRollup") or []:
                k, v = x.get("name") or x.get("context"), x.get("conclusion") or x.get("state") or "PENDING"
                if x.get("status") not in (None, "COMPLETED") and not x.get("conclusion"): v = "PENDING"
                if st.get(k, "SUCCESS") in self.sr.OK: st[k] = v
            self.c["_ci"] = st
        return self.c["_ci"]
    def have(self):
        pr = self.git()["pr"]
        return self.sr.load().get(self.sr.key(pr), {}) if pr else {}
    def stale(self, stage):  # this stage was recorded for an older head of the same PR, not for the current head
        pr = self.git()["pr"]
        if not pr or isinstance(self.have().get(stage), dict): return False
        repo = pr["url"].rstrip("/").split("/")[-3]
        return any(k.startswith(repo + "#") and isinstance(v, dict) and isinstance(v.get(stage), dict) and str(v[stage].get("pr")) == str(pr["number"]) for k, v in self.sr.load().items() if k != self.sr.key(pr))
    def files(self):
        if "_files" not in self.c:
            pr, out = self.git()["pr"], ""
            head = sh(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], self.top)[1].replace("origin/", "")
            for b in ([pr["baseRefName"]] if pr else []) + [x for x in (head, "develop", "main", "master") if x]:
                rc, o = sh(["git", "diff", "--name-only", "origin/%s...%s" % (b, self.rev())], self.top)
                if rc == 0: out = o; self.c["_base"] = b; break
            self.c["_files"] = out.split("\n") if out else []
        return self.c["_files"]
    def docs_only(self):  # the shared docs-lane test (hooks/lane.py); a rename counts both paths because the diff is taken without rename detection
        if "_docs" not in self.c:
            self.files()
            rc, o = sh(["git", "diff", "--no-renames", "--name-only", "-z", "origin/%s...%s" % (self.c.get("_base", ""), self.rev())], self.top) if "_base" in self.c else (1, "")
            pr = self.git()["pr"]; extra = None
            if pr:
                try: extra = self.sr.projects.load().get(pr["url"].rstrip("/").split("/")[-3], {}).get("docs_lane")
                except ValueError: rc = 1  # unreadable policy: the normal path
            self.c["_docs"] = rc == 0 and lane.docs_only([{"filename": p} for p in o.split("\0") if p], lane.git_scan(self.rev(), extra, self.top), extra)
        return self.c["_docs"]

def _tag(f):  # a version tag on HEAD that the remote does not have
    rc, tags = sh(["git", "tag", "--points-at", f.rev()], f.top)
    mine = [t for t in tags.split() if re.match(r"^v?\d", t)] if rc == 0 else []
    if not mine: return ""
    rc, remote = sh(["git", "ls-remote", "--tags", "origin"], f.top)
    if rc: return ""  # offline or no origin: say nothing rather than call every tag unpushed
    have = {l.split("\trefs/tags/")[-1] for l in remote.splitlines() if "\trefs/tags/" in l}
    return next((t for t in mine if t not in have), "")

def _profile(f):
    pr = f.git()["pr"]
    if pr and f.sr.projects.is_release(f.sr._POLICY.get(pr["url"].rstrip("/").split("/")[-3], {}), pr["baseRefName"], pr.get("headRefName")) or _tag(f): return "release"
    fs = f.files()
    if f.docs_only(): return "docs"
    if any(re.search(r"(^|/)(hooks|skills|mods|migrations?|auth)(/|$)|(^|/)settings[^/]*\.json$", x) for x in fs): return "governance"
    return "feature"

def _delegate(f, pick, live=True):
    if "_live" not in f.c: f.c["_live"], f.c["_live_seen"] = live_delegates(f.rows, f.now, f.top)
    ds = f.c["_live"] if live else delegates(f.rows, f.now, f.top)
    return pick(f, ds) if ds else 0

def _elapsed(f, ds):  # minutes since the oldest live delegate started; it is the warning's subject (one warning per delegate)
    d = min(ds, key=lambda d: d["t"]); f.c["_subject"] = str(d.get("id") or "")
    return int((f.now - d["t"]) // 60)

def _quiet(f, d):
    ages = [f.now - os.path.getmtime(p) for p in d["out"] if fsize(p)] or [f.now - d["t"]]
    return int(min(ages) // 60)

def _never(f, ds):  # minutes since the first delegate that never started (0: none)
    if not os.path.isdir("/proc"): return 0  # no view of the process tree: no verdict
    for d in ds:  # only a delegate with its own -o file can be judged: the harness output file is not in any command line
        if d["explicit"] and f.now - d["t"] >= 60 * f.th.get("start_grace_min", 2) and d["raw"] and not any(fsize(p) for p in d["out"]) and not in_proc_cmdlines(d["raw"]): return int((f.now - d["t"]) // 60) or 1
    return 0

def _job_result_empty(f):  # the last event of the turn is a finished background job whose result file is empty or missing: nothing read it
    last_note = last_use = -1; out = ""
    for n, r in enumerate(f.rows):
        if blocks(r, "tool_use"): last_use = n
        for (_, o, status) in notices(r):
            if status == "completed": last_note, out = n, o
    return last_note > last_use and not fsize(out)

def turn(rows):  # the rows since the owner's last prompt
    for n in range(len(rows) - 1, -1, -1):
        if is_prompt(rows[n]): return rows[n + 1:]
    return rows

DENIAL = re.compile(r"^\W*(?:Permission for this action was denied|PreToolUse:\w+ hook error)")
def _denied(f):  # R01: an error result in the turn's last batch of tool results is a classifier or hook refusal; names the refused call
    calls, last = {}, []
    for r in turn(f.rows):
        for b in blocks(r, "tool_use"):
            i = b.get("input") if isinstance(b.get("input"), dict) else {}
            calls[str(b.get("id"))] = "%s: %s" % (b.get("name"), str(i.get("command") or "")[:60])
        if blocks(r, "tool_result"): last = blocks(r, "tool_result")
    for b in last:
        c = b.get("content"); text = c if isinstance(c, str) else " ".join(str(x.get("text") or "") for x in c if isinstance(x, dict)) if isinstance(c, list) else ""
        if b.get("is_error") is True and DENIAL.search(text): return calls.get(str(b.get("tool_use_id")), "a tool call")
    return ""

ANCHOR = re.compile(r"\bgit\b(?:\s+(?:-C\s+(?:'[^']*'|\"[^\"]*\"|\S+)|-c\s+\S+|--[\w-]+(?:=\S+)?))*\s+(?:status|log|fetch|rev-parse|diff|branch|worktree)\b|\bgh\s+(?:pr\s+(?:view|checks|status)|run\b)")
def _unanchored(f):  # R02: a compaction, and no live re-check (git or gh state, the session list) since
    cut = max((n for n, r in enumerate(f.rows) if r.get("type") == "system" and r.get("subtype") == "compact_boundary"), default=None)
    if cut is None: return False
    for r in f.rows[cut + 1:]:
        for b in blocks(r, "tool_use"):
            i = b.get("input") if isinstance(b.get("input"), dict) else {}
            if ANCHOR.search(str(i.get("command", ""))) or str(b.get("name", "")).endswith(("list_sessions", "get_session", "ci_status")): return False
    return True

def _said_queued(f):  # R08: the manager's last words this turn call CI queued, and it did not look at the runs after saying so
    said = False
    for r in turn(f.rows):
        for b in blocks(r, "text"):
            if r.get("type") == "assistant":
                t = str(b.get("text") or "")
                said = bool(re.search(r"\bqueued\b|\bin (?:the )?queue\b", t, re.I)) and not re.search(r"\b(?:no|not|nothing|never|isn'?t|wasn'?t)\b[^.?!]{0,30}\b(?:queued|queue)\b", t, re.I)
        for b in blocks(r, "tool_use"):
            i = b.get("input") if isinstance(b.get("input"), dict) else {}
            if re.search(r"\bgh\s+(?:run|pr\s+checks)\b", str(i.get("command", ""))) or str(b.get("name", "")).endswith("ci_status"): said = False
    return said

def _timeouts(f):  # R16: background jobs that hit their timeout (exit 124) this turn, since the last job that completed cleanly
    n = 0
    for r in turn(f.rows):
        if not notices(r): continue
        c, st = notice_text(r), [x[2] for x in notices(r)]
        code = re.search(r"exit code (\d+)\)?\s*</summary>", c)  # the job's own exit code ends the summary; the command text may quote any number
        if "completed" in st and code and code.group(1) == "0": n = 0  # shortcut: a later foreground pass does not clear it; the cap (2) bounds that
        elif "failed" in st and code and code.group(1) == "124": n += 1
    return n

def _load(f):  # load average per CPU; SDLC_JUDGE_LOAD for tests
    try: return round(float(os.environ.get("SDLC_JUDGE_LOAD") or os.getloadavg()[0] / (os.cpu_count() or 1)), 2)
    except (OSError, ValueError): return 0.0

def _smoke_due(f):  # R23: this branch's PR merged into a base that deploys, and no smoke record for its head yet. shortcut: seen only while the session still has the merged branch's folder, upgrade if smoke is missed after a worktree is removed
    pr = f.git()["pr"]
    return bool(pr) and pr["state"] == "MERGED" and pr["baseRefName"] in getattr(f.sr, "DEPLOY", {}).get(pr["url"].rstrip("/").split("/")[-3], ()) and not isinstance(f.have().get("smoke"), dict)

def _prod_merged(f):  # R34: this branch's PR merged into a base that reaches PROD, still at the PR head (a develop checkout that moved on is not this release)
    pr = f.git()["pr"]
    return bool(pr) and pr["state"] == "MERGED" and pr["baseRefName"] in f.sr.PROD.get(pr["url"].rstrip("/").split("/")[-3], ()) and pr["headRefOid"] == f.git()["head"]

DECISION = r"^[[:space:]]*([-*][[:space:]]+)?OPEN DECISION:"  # R28: the marker, at the start of a markdown line; answered ones become "DECIDED (owner, <date>): ..."
def _decisions(f):  # {file: count} of open decision markers in the markdown files this branch changed, as they are now (an answer not yet committed counts); an old marker elsewhere is not this Feature's. shortcut: a spec not yet committed, or a branch whose base is not on origin, counts 0 (fails open like every judge error); upgrade if a spec is written and built without a commit
    if "_dec" not in f.c:
        md = [x for x in f.files() if x.endswith(".md")]
        rev = [] if f.checked else [f.rev()]  # not checked out: grep the branch's commit; git prefixes each line with it
        rc, out = sh(["git", "grep", "-c", "-E", DECISION] + rev + ["--"] + md, f.top) if md else (1, "")
        lines = [l[len(rev[0]) + 1:] if rev and l.startswith(rev[0] + ":") else l for l in out.splitlines()]
        f.c["_dec"] = dict((a, int(b)) for a, _, b in (l.rpartition(":") for l in lines) if a and b.isdigit()) if rc == 0 else {}
    return f.c["_dec"]

def _bad(f): return sorted(k for k, v in f.ci().items() if v not in f.sr.OK and v not in ("PENDING", "EXPECTED", "QUEUED", "IN_PROGRESS"))

def _stages(f): return ("review",) if f.docs_only() else ("review", "qa")  # docs lane: no qa record is needed

def _missing(f): return " and ".join(s for s in _stages(f) if not isinstance(f.have().get(s), dict))

_REC = re.compile(r"stage-record(?:\.py)?\s+record\s+(review|qa)\b.*--sha[ =]([0-9a-f]{40})")
def _failed(f):  # stages whose `stage-record record` for THIS head was refused because the evidence verdict was not PASS (a failing stage is never recorded, so the transcript is the only trace); named only while still unrecorded. shortcut: a failure older than the transcript tail is not seen, that stage then reads as never run
    ran = {}
    for r in f.rows:
        for b in blocks(r, "tool_use"):
            m = _REC.search(str((b.get("input") or {}).get("command", "")))
            if b.get("name") == "Bash" and m and m.group(2) == f.git()["head"]: ran[b.get("id")] = m.group(1)
        for b in blocks(r, "tool_result"):
            if b.get("tool_use_id") in ran and "evidence verdict is not PASS" in json.dumps(b.get("content")): f.c.setdefault("_fail", set()).add(ran[b["tool_use_id"]])
    return " and ".join(s for s in _stages(f) if s in f.c.get("_fail", ()) and not isinstance(f.have().get(s), dict))

def _pr(f, k):
    pr = f.git()["pr"]
    return pr[k] if pr else ""

CALC = {
    # session
    "job_running": lambda f: bool(harness_jobs()),
    "asked_owner": lambda f: asked_owner(f.rows),
    "waiting_session": lambda f: waiting_session(f.rows),
    "detached": lambda f: detached(f.top) if f.top else 0,
    "polling_job": lambda f: any(polls(j) for j in harness_jobs()),  # shortcut: a loop that waits on a process, gh or a file, in a job's command line
    "job_result_empty": _job_result_empty,
    "observer_armed": lambda f: next(((b.get("input") or {}).get("enabled", True) is not False for r in reversed(f.rows) for b in blocks(r, "tool_use") if b.get("name", "").endswith("set_monitor")), False),  # the latest set_monitor call decides
    "delegate_alive": lambda f: bool(_delegate(f, lambda f, ds: 1)),
    "delegate_quiet_min": lambda f: _delegate(f, lambda f, ds: max(_quiet(f, d) for d in ds)),
    "delegate_elapsed_min": lambda f: _delegate(f, _elapsed),
    "delegate_running": lambda f: bool(_delegate(f, lambda f, ds: 1)) and f.c["_live_seen"],  # its process is seen running: its end wakes the session, so quiet time alone is no reason to block
    "delegate_never_started": lambda f: _delegate(f, _never, live=False),  # R11 judges every delegate the transcript started: one that never ran has no process either
    "subsession_idle_min": lambda f: 0,
    "denied": _denied,
    "compacted_unanchored": _unanchored,
    "said_queued": _said_queued,
    "gate_timeouts": _timeouts,
    "load": _load,  # measured by the watchdog, which knows the sub-sessions; passed with --facts
    "sub_session": lambda f: False,  # decide() reads it from the head of the whole transcript
    # branch
    "profile": _profile,
    "dirty": lambda f: f.git()["dirty"],
    "staged_only": lambda f: f.git()["staged_only"],
    "unpushed": lambda f: f.git()["rc"] == 0 and f.git()["ahead"] != "0",
    "ahead": lambda f: f.git()["ahead"],
    "gh_broken": lambda f: f.git()["broken"],
    "pr_exists": lambda f: bool(f.git()["pr"]),
    "pr_open": lambda f: bool(f.git()["pr"]) and f.git()["pr"]["state"] == "OPEN",
    "pr_closed": lambda f: bool(f.git()["pr"]) and f.git()["pr"]["state"] != "OPEN",
    "pr_draft": lambda f: bool(f.git()["pr"] and f.git()["pr"].get("isDraft")),
    "ci_red": lambda f: bool(_bad(f)),
    "ci_pending": lambda f: bool(f.git()["pr"]) and (not f.ci() or any(v not in f.sr.OK for v in f.ci().values())),
    "ci_none": lambda f: bool(f.git()["pr"]) and not (f.git()["pr"].get("statusCheckRollup") or []),
    "mergeable": lambda f: (f.git()["pr"] or {}).get("mergeable") or "UNKNOWN",
    "ci_missing": lambda f: bool(f.git()["pr"]) and not f.sr.green(f.git()["pr"]),
    "review_record": lambda f: isinstance(f.have().get("review"), dict),
    "qa_record": lambda f: "qa" not in _stages(f) or isinstance(f.have().get("qa"), dict),
    "missing_records": _missing,
    "failed_records": _failed,
    "ci_watch": lambda f: False,  # a manager-watch Feature registration (feature_watch on) pings when CI finishes; decide() passes it from the whole transcript
    "review_stale": lambda f: f.stale("review"),
    "qa_stale": lambda f: "qa" in _stages(f) and f.stale("qa"),
    "release_asked": lambda f: isinstance(f.have().get("asked"), dict),
    "release_owner": lambda f: isinstance(f.have().get("owner"), dict),
    "tag_unpushed": lambda f: bool(_tag(f)),
    "smoke_due": _smoke_due,
    "pr_merged_prod": _prod_merged,
    "owner_checked": lambda f: isinstance(f.have().get("ownercheck"), dict),
    "open_decisions": lambda f: sum(_decisions(f).values()),
    # for the next-step wording
    "br": lambda f: f.br, "n": lambda f: _pr(f, "number"), "head": lambda f: f.git()["head"], "head7": lambda f: f.git()["head"][:7], "pr_head": lambda f: _pr(f, "headRefOid"),
    "bad": lambda f: ", ".join(_bad(f))[:80], "tag": _tag, "base": lambda f: _pr(f, "baseRefName"),
    "decision_files": lambda f: ", ".join(sorted(_decisions(f)))[:120],
    "required": lambda f: ", ".join(f.sr.REQUIRED.get(f.git()["pr"]["url"].rstrip("/").split("/")[-3], ())),
}

def cond(f, c, th):
    neg, name, op, rhs = COND.match(c).groups()
    f.th = th
    v = f.fact(name)
    if not op: r = bool(v)
    else:
        rv = th.get(rhs, rhs)
        try: a, b = float(v), float(rv)
        except (TypeError, ValueError): a, b = str(v), str(rv)
        r = {"==": a == b, "!=": a != b, ">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}[op]
    return r != bool(neg)

def walk(table, f, on_base):  # the first evaluated judge row whose facts match wins
    for r in table["rows"]:
        if r["enforce"] != "judge" or "match" not in r or (on_base and not r.get("on_base")): continue
        th = r["thresholds"]
        if not all(cond(f, c, th) for c in r.get("guard", table["guard"]) + r["match"]): continue  # cheap facts first: the profile runs git and gh
        if r["profile"] != "all" and f.fact("profile") not in [x.strip() for x in r["profile"].split(",")]: continue
        v = r
        if r.get("variants"):
            v = next((x for x in r["variants"] if all(cond(f, c, th) for c in x["when"])), None)
            if v is None: continue
        f.th = th
        text = None if v.get("allow") or r.get("allow") else (v.get("next") or r["next"]).format_map(f)
        return {"row": r["id"], "step": v.get("id") if v is not r else None, "next": text, "cap": v.get("cap", r["cap"]), "allow": text is None, "done": bool(v.get("done")), "stage": v.get("stage") or r.get("stage"), "needs_owner": bool(v.get("needs_owner")), "owner_step": v.get("owner_step", r.get("owner_step")), "once": bool(v.get("once")), "subject": f.c.get("_subject", "") if v.get("once") else "", "facts": dict(f.used), "br": f.br, "head": (f.c.get("_git") or {}).get("head", "")[:7]}
    return None

def audit(**line):
    try:
        os.makedirs(SD, exist_ok=True)
        if (fsize(AUDIT) or 0) > 1_000_000: os.replace(AUDIT, AUDIT + ".1")
        with open(AUDIT, "a") as fh: fh.write(json.dumps(dict(line, time=time.strftime("%Y-%m-%dT%H:%M:%S%z"))) + "\n")
    except OSError: pass

def assign(top, br, d, create):  # v1.0.9: the step the judge just found goes into the Feature's state file (.aidlc/<branch>.json) up front; only `next` is touched, never fails the judge. shortcut: the Stop hook only refreshes a file that exists (it cannot tell a registered Feature), upgrade if a Feature without --check or a record needs one
    try:
        path = os.path.join(top, state_rel(br))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            try: f = json.load(open(path))
            except Exception: f = {}
            if not isinstance(f, dict) or not (f or create): return
            step = d["next"] if d and not d["allow"] else ""
            if f.get("next") == step and f: return
            tmp = "%s.%d.tmp" % (path, os.getpid())
            with open(tmp, "w") as o: json.dump(dict({"branch": br}, **dict(f, next=step)), o, indent=1); o.write("\n")
            os.replace(tmp, path)
        finally:
            os.close(fd)
    except Exception: pass

def sub_session(path):  # a session started by another: its first user row is host_synthetic. tail() may have dropped that row, so read the file head
    try:
        for l in open(path):
            try: r = json.loads(l)
            except ValueError: continue
            m = r.get("message") if isinstance(r, dict) else None; c = m.get("content") if isinstance(m, dict) else None
            if isinstance(r, dict) and r.get("type") == "user" and c is not None and not r.get("isMeta") and not (isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c)): return r.get("turnOrigin") == "host_synthetic"  # a meta or tool-result row before the prompt does not decide it
    except OSError: pass
    return False

def _top(d):  # the git top of a folder, or None
    if not d or not os.path.isdir(d): return None
    rc, top = sh(["git", "rev-parse", "--show-toplevel"], d)
    return None if rc else top

def opened_pr(path):  # the session ran `gh pr create` (a prefilter: unregistered() confirms an open PR on the branch). Whole transcript, like registered().
    try:
        for l in open(path):
            if "gh pr create" not in l: continue
            try: r = json.loads(l)
            except ValueError: continue
            if not isinstance(r, dict) or not isinstance(r.get("message"), dict): continue
            for b in blocks(r, "tool_use"):
                i = b.get("input")
                if b.get("name") == "Bash" and isinstance(i, dict) and isinstance(i.get("command"), str) and re.search(r"(?:^|[;&|(\n])\s*(?:\w+=\S*\s+)*gh\s+pr\s+create\b", re.sub(r"(^|[\s;&|(])#[^\n]*", r"\1", _strip_cmd(i["command"]))): return True
    except OSError: pass
    return False

def unregistered(h, reg, last):  # R00: the session's own checkout is on a Feature branch with an open PR it opened, and that branch is not the registered one
    top = _top(h.get("cwd"))
    if not top: return None
    _, cur = sh(["git", "branch", "--show-current"], top)
    if not cur or cur in BASE or (reg and reg[0] == cur): return None
    if last["br"] == cur and last["done"]: return None  # its PR is merged or closed: nothing left to see
    if not opened_pr(h.get("transcript_path") or ""): return None
    rc, n = sh(["gh", "pr", "list", "--head", cur, "--state", "open", "--json", "number", "--jq", "length"], top)
    if rc or n.strip() in ("", "0"): return None  # no open PR from this branch, or gh is down: let it stop
    _, head = sh(["git", "rev-parse", "--short=7", "HEAD"], top)
    again = " (the registered one, %s, is another branch)" % reg[0] if reg else ""
    return {"row": "R00", "step": "unregistered", "allow": False, "done": False, "cap": 3, "stage": last["stage"], "needs_owner": False, "owner_step": None, "facts": {"branch": cur, "registered": reg[0] if reg else None}, "br": cur, "head": head,
            "next": "this session works on Feature branch %s with an open PR but never registered it%s, so the owner's band, page and Telegram do not see it. Call mcp__manager-watch__feature_watch with action \"on\", branch \"%s\", cwd \"%s\", your session id as session, and the session title as name; register again for each new branch." % (cur, again, cur, top)}

def registered(path):  # (branch, cwd, name, session) of the last feature_watch call if action == "on", else None. Reads the whole transcript: tail() would lose an old registration.
    reg, uses, refused = None, [], set()
    try:
        for l in open(path):
            if "feature_watch" not in l: continue
            try: r = json.loads(l)
            except ValueError: continue
            if not isinstance(r, dict): continue
            uses.extend((b, r.get("cwd") if isinstance(r.get("cwd"), str) else None) for b in blocks(r, "tool_use") if b.get("name") == "mcp__manager-watch__feature_watch")
            for b in blocks(r, "tool_result"):
                c = b.get("content")
                text = c if isinstance(c, str) else " ".join(x.get("text", "") for x in c if isinstance(x, dict)) if isinstance(c, list) else ""
                if b.get("tool_use_id") and "feature_watch off: nothing removed" in text: refused.add(b["tool_use_id"])
        for b, rcwd in uses:
            i = b.get("input") or {}
            if i.get("action") == "on" and isinstance(i.get("branch"), str) and i["branch"]:
                cwd = i.get("cwd") if isinstance(i.get("cwd"), str) else None
                base = cwd or rcwd
                name = i.get("name") or (os.path.basename(base.rstrip("/")) if base else None) or None  # default to folder name, as the mod does
                reg = (i["branch"], cwd, name, i.get("session") if isinstance(i.get("session"), str) else None)
            elif i.get("action") == "off" and reg and b.get("id") not in refused:  # with name, match name only; without, compare branch/cwd/session; a refused off keeps it
                nm = i.get("name") if isinstance(i.get("name"), str) else ""
                if nm.strip():
                    if nm.strip() == reg[2]: reg = None
                elif all(i[k] == reg[n] for n, k in enumerate(("branch", "cwd", "name", "session")) if k != "name" and i.get(k) and (k != "session" or reg[n])): reg = None
    except OSError: pass
    return reg

def decide(h, extra=None, only=None):  # -> (rows that refuse the stop, nothing left to do, the decision to audit); `only`: that folder alone
    table = load_table()
    rows, sr = tail(h.get("transcript_path") or ""), stage()
    now, done, out, closed, last = time.time(), set(), [], 0, None
    seen = 0
    extra = dict({"sub_session": sub_session(h.get("transcript_path") or "")}, **(extra or {}))
    reg_all = registered(h.get("transcript_path") or "")
    extra["ci_watch"] = reg_all is not None
    reg = None if only else reg_all
    ps = [only] if only else ([next((d for d in (reg[1], h.get("cwd")) if d and os.path.isdir(d)), os.getcwd())] if reg else reversed(folders(rows, h.get("cwd") or os.getcwd())))
    for p in ps:
        if not os.path.isdir(p): continue
        rc, top = sh(["git", "rev-parse", "--show-toplevel"], p)
        if rc or top in done: continue
        done.add(top)
        _, cur = sh(["git", "branch", "--show-current"], top)
        br = (h.get("branch") if only else reg[0] if reg else None) or cur  # --check --branch or feature_watch: the session's registered Feature, whatever is checked out now
        if not br: continue
        seen += 1
        d = walk(table, Facts(rows, now, extra or {}, sr, top, br, br == cur), br in BASE)
        if br == cur and br not in BASE: assign(top, br, d, bool(only))
        if d and not d["allow"]: out.append(d)
        elif d and d["done"]: closed += 1
        if d and (last is None or last["allow"] and not d["allow"]): last = d
        if len(done) >= MAX_BRANCHES: break
    if not only and not out and last and not last["needs_owner"] and last["step"] not in ("waiting_owner", "asked", "gh_unreachable") and last["row"] != "R34":
        unreg = unregistered(h, reg, last)  # lowest priority: only when nothing else stops the turn
        if unreg: out.append(unreg)
    return out, not out and seen > 0 and closed == seen, last  # nothing left only when a branch was read and every one is closed

def progress(rows):  # what counts as the session moving on, for the cross-row cap: the owner's last prompt and the last background job it started
    p = j = ""
    for n, r in enumerate(rows):
        if is_prompt(r): p = str(r.get("uuid") or n)
        for b in blocks(r, "tool_use"):
            if (b.get("input") or {}).get("run_in_background"): j = str(b.get("id") or n)
    return p + "/" + j

def main():
    try: h = json.load(sys.stdin)
    except Exception: return 0
    if not isinstance(h, dict): return 0
    sid = str(h.get("session_id"))
    try: out, _, last = decide(h)
    except TableError as e:
        audit(session=sid, row="table", result="broken table, the turn is let end: %s" % e); return 0
    if not out:
        if last: audit(session=sid, row=last["row"], step=last["step"], facts=last["facts"], result="allow")
        return 0
    d = out[0]
    key = "%s.%s@%s@%s" % (d["row"], d["step"], d["br"], d["head"])  # a new commit is progress: the count starts again
    try: st = json.load(open(STATE))
    except Exception: st = {}
    prev = st.get(sid) or {}
    once = list(prev.get("once") or [])
    if d.get("once"):  # a `once` step (R10.stuck) warns one time per subject (the delegate), never again at later stops
        okey = "%s.%s@%s" % (d["row"], d["step"], d["subject"])
        if okey in once:
            audit(session=sid, row=d["row"], step=d["step"], facts=d["facts"], result="allow (warned once)"); return 0
        once = (once + [okey])[-50:]
    count = prev.get("count", 0) + 1 if prev.get("reason") == key else 1
    series = "%s@%s@%s" % (d["br"], d["head"], progress(tail(h.get("transcript_path") or "")))  # one series of reminders across all rows: R10, then R09, then R10 again on the same state is one series
    total = prev.get("total", 0) + 1 if prev.get("series") == series else 1
    capped = count > d["cap"] or total > SERIES  # said enough times: let it stop rather than loop
    st[sid] = {"reason": key, "count": count, "series": series, "total": total, "once": list(prev.get("once") or []) if capped else once}  # a warning the cap swallowed was never given: do not mark it warned
    os.makedirs(SD, exist_ok=True)
    with open(STATE + ".tmp", "w") as f: json.dump(st, f)
    os.replace(STATE + ".tmp", STATE)
    audit(session=sid, row=d["row"], step=d["step"], facts=d["facts"], count=count, result="allow (cap)" if capped else "block")
    if capped: return 0
    again = "Reminder %d of %d for %s. " % (count, d["cap"], d["row"]) if count > 1 else "Reminder %d of %d. " % (total, SERIES) if total > 1 else ""
    last_one = " This is the last reminder: if you cannot take it, end the turn with wrap_up carrying one question for the owner." if (count == d["cap"] and d["cap"] > 1) or total == SERIES else ""
    why = "a background job of this session is still running and will wake you, but this needs a look now." if harness_jobs() else "your Feature is not done and nothing will wake you."  # R09-R12 still fire while a job runs: never claim nothing will wake it then
    sys.stderr.write("sdlc-judge: %s %sNext step: %s [%s] If this needs the owner (reference/decision-rights.md owner list), end the turn with wrap_up carrying that one question.%s\n" % (why, again, d["next"], d["row"] + ("." + d["step"] if d["step"] else ""), last_one))
    return 2

def check(a):  # --check --cwd DIR --session ID [--transcript FILE] [--facts JSON] [--branch BR]: print the decision, block nothing, count nothing
    a = [x for x in a if x != "--check"]; o = dict(zip(a[::2], a[1::2]))
    h = {"cwd": o.get("--cwd"), "session_id": o.get("--session"), "transcript_path": o.get("--transcript"), "branch": o.get("--branch") if re.fullmatch(r"[A-Za-z0-9._/][A-Za-z0-9._/-]*", o.get("--branch") or "") else None}  # a name led by "-" would reach git/gh as a flag
    try:
        out, done, last = decide(h, json.loads(o.get("--facts") or "{}"), o.get("--cwd"))
        d = out[0] if out else last
        res = {"row": d and d["row"], "step": d and d["step"], "next": out[0]["next"] if out else None, "done": done, "stage": d and d["stage"], "needs_owner": bool(d and d["needs_owner"]), "owner_step": d and d.get("owner_step"), "head": d and d["head"]}
    except TableError as e: res = {"row": None, "step": None, "next": None, "done": False, "error": str(e)}
    audit(session=str(h["session_id"]), row=res["row"], step=res["step"], result="check")
    print(json.dumps(res)); return 0

if __name__ == "__main__":
    try: sys.exit(check(sys.argv[1:]) if "--check" in sys.argv else main())
    except SystemExit: raise
    except Exception as e:
        if os.environ.get("SDLC_JUDGE_DEBUG"): raise  # tests and debugging: show the error instead of failing open
        audit(row="error", result="failed open: %s" % type(e).__name__)  # fail open, but leave a trace
        sys.exit(0)
