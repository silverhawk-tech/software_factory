#!/usr/bin/env python3
"""guard-skill-install
PLAIN GOAL: Scan every NEW skill or plugin source with SkillSpector (static pass, no model call) before it is installed.
BLOCKS WHEN: A command adds a plugin marketplace, plugin or skill from a repo, URL or path (`claude|codex plugin marketplace add|install`, `agy plugin install`, `npx skills add`) and that source has no scan from the last 24 h, or its scan found HIGH or CRITICAL issues the owner has not accepted.
Also blocks `claude|codex plugin [marketplace] update` when a touched marketplace's upstream head has no accepted scan (official anthropics/example-org repos are exempt).
IF BLOCKED: Run `python3 hooks/guard-skill-install.py scan <source>`, read the report, tell the owner what it found. Only after the owner says go in chat: `python3 hooks/guard-skill-install.py ack <source>`.
Installing `name@marketplace` from a marketplace that was already added is not gated (the marketplace was). See hooks/README.md.
"""
import hashlib, json, os, re, shlex, shutil, subprocess, sys, tempfile, time

ST = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "model-guard")
DB = os.path.join(ST, "skill-scans.json")
BIN = os.environ.get("SKILLSPECTOR", os.path.expanduser("~/.local/share/skillspector/venv/bin/skillspector"))
MAX_AGE = 24 * 3600
PLUGINS = os.environ.get("CLAUDE_PLUGINS_DIR")  # tests only
CFG = re.compile(r"\bCLAUDE_CONFIG_DIR=((?:'[^']*'|\"[^\"]*\"|\\.|[^\s;&|'\"\\])*)")

ENVX = re.compile(r"(?:^|[\s;&|(])HOME=|\bunset\s|\bexport\s+-n\b|\benv\b[^;&|\n]*\s(?:-[a-zA-Z]*[iu]|--ignore-environment|--unset)")

def plugins_dir(c, end):  # the config dir the update will use: the last CLAUDE_CONFIG_DIR= before it in the command, else this env, else ~/.claude
    # shortcut: an assignment that does not reach the update (a subshell or an unrelated command before it) still counts; our agents do not write that, upgrade if seen
    if PLUGINS: return PLUGINS
    found = [m.group(1) for m in CFG.finditer(c, 0, end)]
    if ENVX.search(c, 0, end): return None  # HOME= or a cleared/unset environment changes which config is read: fail closed
    if found:
        if any(ch in found[-1] for ch in "$`"): return None  # expansion: unresolvable, fail closed
        try: v = shlex.split(found[-1])  # the shell's own quote and escape rules
        except ValueError: return None
        if len(v) != 1: return None
        d = os.path.expanduser(v[0]) if found[-1].startswith("~") else v[0]  # the shell expands only an unquoted ~
    else: d = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")
    if not os.path.isabs(d): return None  # relative to a cwd the command may change: fail closed
    return os.path.join(d, "plugins")
_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)
try:
    import dsconfig
    _owners = list(dsconfig.load().get("trusted_owners", ()))
except Exception:
    _owners = []
_owners = sorted({"anthropics"} | {o for o in _owners if isinstance(o, str) and re.fullmatch(r"[\w-]+", o)})
EXEMPT = re.compile(r"https://github\.com/(?:" + "|".join(re.escape(o) for o in _owners) + r")/[\w-][\w.-]*")  # exact owner, no dot segments
SHA = re.compile(r"^(?:(?:https://|git@)\S+|file://.+)@[0-9a-fA-F]{40}$")  # a commit: immutable, never stale (a bare local path is not)
# assignments and wrapper commands (timeout 5m, nice -n 10, sudo, ...) before the real command
# shortcut: a command name hidden by quotes or escapes ("agy", a''gy, \\agy) is not matched; this guard catches ordinary commands from our own agents, not deliberate shell obfuscation (as on main)
# shortcut: `command -v ...` (a lookup) followed by install words is blocked too: a false block fails closed, fine for a guard
# shortcut: a wrapper option whose value is not a number or an UPPER word (timeout -s kill) hides the command; upgrade if seen
PRE = r"\s*(?:(?:\w+=(?:'[^']*'|\"[^\"]*\"|\$\([^)]*\)|`[^`]*`|\\.|[^\s'\"\\])*|(?:[\w./~-]*/)?(?:sudo|env|nice|nohup|timeout|time|command|exec|stdbuf|ionice|chronic|if|then|else|elif|do|while|until)(?:\s+(?:-\S+(?:\s+[A-Z_][A-Z0-9_]*)?|[\d.][\w.]*|'[^']*'|\"[^\"]*\"|\w+=(?:'[^']*'|\"[^\"]*\"|\$\([^)]*\)|`[^`]*`|\\.|[^\s'\"\\])*))*)\s+)*(?:[\w./~-]*/)?"
CMD = re.compile(r"(?:^|[;&|({!\n`]|\$\()" + PRE + r"(?:(?:claude|codex)\s+plugin\s+(?:marketplace\s+add|install)|agy\s+plugin\s+install|npx\s+(?:-{1,2}[\w-]+\s+)*skills(?:@\S+)?\s+add)\s+([^\n;&|]*)")
UPD = re.compile(r"(?:^|[;&|({!\n`]|\$\()" + PRE + r"(?:claude|codex)\s+plugin\s+(marketplace\s+update|update)\b(?:\s+([^\n;&|]*))?")

def norm(src):  # keeps @ref: a scan of the default branch must not approve another ref
    s = src.strip().strip("'\")`")
    if re.fullmatch(r"[\w.-]+/[\w.-]+(?:@\S+)?", s) and not os.path.exists(s): s = "https://github.com/" + s  # owner/repo[@ref] shorthand
    return re.sub(r"\.git(?=@|$)", "", s.rstrip("/"))

def args_only(toks, raw):  # update args only: drop shell redirections (2>&1, > /dev/null) and their targets
    if any(q in raw for q in "'\"\\(`$"): return toks  # quoting, escapes, <(...) or expansions: a ">" may be a real argument, keep every token (fail closed)
    out, skip = [], False
    for t in toks:
        if skip: skip = False; continue
        if re.fullmatch(r"\d*(?:>>?|<)&?", t): skip = True; continue
        if re.match(r"\d*(?:>>?|<)", t): continue
        out.append(t)
    return out

def picks(args):  # every argument that looks like a repo, URL or path (flags and plugin@marketplace names are skipped)
    try: toks = shlex.split(args)
    except ValueError: toks = args.split()
    toks = args_only(toks, args)  # </dev/null, 2>&1 ... are redirections, not sources
    return [norm(t) for t in toks if not t.startswith("-") and (("/" in t) or t.startswith(".") or t.startswith("git@"))]

def load_json(path):
    try: d = json.load(open(path))
    except Exception: return {}
    return d if isinstance(d, dict) else {}

def load(): return load_json(DB)

def head(url, ref):
    if "GUARD_FAKE_HEAD" in os.environ: return os.environ["GUARD_FAKE_HEAD"] or None
    try: p = subprocess.run(["git", "ls-remote", url, ref or "HEAD"], capture_output=True, text=True, timeout=30)
    except Exception: return None
    return p.stdout.split()[0] if p.returncode == 0 and p.stdout.strip() else None

def save(db):
    os.makedirs(ST, exist_ok=True)
    json.dump(db, open(DB, "w"), indent=1)

def scan(src):
    tmp = tempfile.mkdtemp(prefix="skill-scan-")
    try: return _scan(norm(src), tmp)
    finally: shutil.rmtree(tmp, ignore_errors=True)  # the clone and the raw report are scratch; the kept report is in the state dir

def _scan(src, tmp):
    target = src; raw = os.path.join(tmp, "report.json")
    m = re.fullmatch(r"(https?://\S+?|git@\S+?|file://.+?)@(\S+)", src)
    if m:  # a pinned ref: scan exactly that ref
        url, ref = m.group(1), m.group(2); target = os.path.join(tmp, "src")
        cmds = [["git", "init", "-q", target], ["git", "-C", target, "fetch", "-q", "--depth", "1", url, ref], ["git", "-C", target, "checkout", "-q", "FETCH_HEAD"]] if re.fullmatch(r"[0-9a-fA-F]{40}", ref) else [["git", "clone", "--depth", "1", "--branch", ref, url, target]]
        if any(subprocess.run(cmd, capture_output=True).returncode for cmd in cmds): print("could not fetch", src); return 1
    p = subprocess.run([BIN, "scan", target, "--no-llm", "--recursive", "--format", "json", "--output", raw], capture_output=True, text=True, timeout=900)
    try: issues = json.load(open(raw))["issues"]
    except Exception: print("scan failed:", (p.stderr or p.stdout)[-300:]); return 1
    out = os.path.join(ST, "skill-scan-reports", hashlib.sha256(src.encode()).hexdigest()[:16] + ".json")  # one report per source, replaced by the next scan
    os.makedirs(os.path.dirname(out), exist_ok=True); shutil.copyfile(raw, out)
    n = lambda s: sum(1 for i in issues if i.get("severity") == s)
    db = load(); db[src] = {"time": time.time(), "critical": n("CRITICAL"), "high": n("HIGH"), "medium": n("MEDIUM"), "report": out, "acked": False}
    save(db)
    docs = lambda s: sum(1 for i in issues if i.get("severity") == s and str((i.get("location") if isinstance(i.get("location"), dict) else {}).get("file", "")).startswith("docs/"))  # prose, shown apart
    print("%s: CRITICAL %d, HIGH %d (%d in docs/), MEDIUM %d (%d in docs/). Report: %s" % (src, n("CRITICAL"), n("HIGH"), docs("HIGH"), n("MEDIUM"), docs("MEDIUM"), out))
    return 0

def ack(src):
    src = norm(src); db = load()
    if src not in db: print("no scan on record for", src); return 2
    db[src]["acked"] = True; save(db); print("recorded"); return 0

def check_src(src):
    r = load().get(src); me = os.path.abspath(__file__)
    try: t = r["time"]; bad = (r["critical"] or r["high"]) and not r["acked"]; rep = r["report"]; fresh = bool(SHA.search(src)) or time.time() - t <= MAX_AGE
    except Exception: fresh = False  # a broken record counts as no scan
    if not fresh:
        sys.stderr.write("guard-skill-install: %s has no scan from the last 24 h. Run: python3 %s scan %s  (static only, no model call), read the report, tell the owner.\n" % (src, me, src)); return 2
    if bad:
        sys.stderr.write("guard-skill-install: scan of %s found CRITICAL %d, HIGH %d (report %s). Tell the owner; only after their go in chat run: python3 %s ack %s\n" % (src, r["critical"], r["high"], rep, me, src)); return 2
    return 0

def hook():
    try:
        ti = json.load(sys.stdin).get("tool_input"); c = ti.get("command") if isinstance(ti, dict) else ""
        c = (c if isinstance(c, str) else "").replace("\\\n", " ")
    except Exception: return 0
    for m in CMD.finditer(c):
      for src in picks(m.group(1)):
        rc = check_src(src)
        if rc: return rc
    for m in UPD.finditer(c):
        pd = plugins_dir(c, m.start(1))
        if not pd: sys.stderr.write("guard-skill-install: cannot resolve CLAUDE_CONFIG_DIR, update blocked\n"); return 2
        km = load_json(os.path.join(pd, "known_marketplaces.json"))
        args = m.group(2) or ""
        try: toks = shlex.split(args)
        except ValueError: toks = args.split()
        toks = [t for t in args_only(toks, args) if not t.startswith("-")]
        if m.group(1).startswith("marketplace"):
            names = toks or list(km)
            if not names: sys.stderr.write("guard-skill-install: cannot resolve marketplace for update, update blocked\n"); return 2
        else:
            if not toks: sys.stderr.write("guard-skill-install: cannot resolve plugin for update, update blocked\n"); return 2
            ip = load_json(os.path.join(pd, "installed_plugins.json")).get("plugins")
            names = []
            for t in toks:
                if "@" in t: names.append(t.split("@", 1)[1])
                else:
                    k = next((k for k in ip if k.startswith(t + "@")), None) if isinstance(ip, dict) else None
                    if not k: sys.stderr.write("guard-skill-install: cannot resolve marketplace for plugin %s, update blocked\n" % t); return 2
                    names.append(k.split("@", 1)[1])
        for name in names:
            src = km.get(name, {}).get("source") if isinstance(km.get(name), dict) else None
            if not isinstance(src, dict): sys.stderr.write("guard-skill-install: unknown marketplace %s, update blocked\n" % name); return 2
            kind = src.get("source")
            if kind == "github" and src.get("repo"): url = "https://github.com/" + src["repo"]
            elif kind == "git" and src.get("url"): url = src["url"]
            else: sys.stderr.write("guard-skill-install: marketplace %s has an unsupported source, update blocked\n" % name); return 2
            url = norm(url)
            if EXEMPT.fullmatch(url) and ".." not in url: continue
            # shortcut: the update re-fetches after this check (a ref moving in between slips through) and sh -c wrapping is not parsed, same as CMD; upgrade if either is seen in practice
            sha = head(url, src.get("ref"))
            if not sha: sys.stderr.write("guard-skill-install: cannot resolve upstream head of %s, update blocked\n" % url); return 2
            rc = check_src(url + "@" + sha)
            if rc: return rc
    return 0

if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 2 and a[0] == "scan": sys.exit(scan(a[1]))
    if len(a) == 2 and a[0] == "ack": sys.exit(ack(a[1]))
    if len(a) == 2 and a[0] == "check":
        rc = check_src(norm(a[1]))
        if rc == 0: print("scan-ok")
        sys.exit(rc)  # read-only: used by install.sh
    sys.exit(hook())
