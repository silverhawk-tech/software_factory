#!/usr/bin/env python3
"""guard-skill-install
PLAIN GOAL: Scan every NEW skill or plugin source with SkillSpector (static pass, no model call) before it is installed.
BLOCKS WHEN: A command adds a plugin marketplace, plugin or skill from a repo, URL or path (`claude|codex plugin marketplace add|install`, `agy plugin install`, `npx skills add`) and that source has no scan from the last 24 h, or its scan found HIGH or CRITICAL issues the owner has not accepted.
Also blocks `claude|codex plugin [marketplace] update` when a touched marketplace's upstream head has no accepted scan (official anthropics/example-org repos are exempt).
For our own repo (OWN_REPO, pinned sources only), a new scan with HIGH/CRITICAL findings passes without an ack when the newest acked own-repo baseline is verified, execution_successful is true, gate files are unchanged, and no finding has a new match_fingerprint and file pair.
IF BLOCKED: Run `python3 hooks/guard-skill-install.py scan <source>`, read the report, tell the owner what it found. Only after the owner says go in chat: `python3 hooks/guard-skill-install.py ack <source>`.
Installing `name@marketplace` from a marketplace that was already added is not gated (the marketplace was). See hooks/README.md.
"""
import os, sys
# search hooks/ last so no file here can shadow a standard-library module
_here = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [p for p in sys.path if os.path.abspath(p) != _here]
import hashlib, json, re, shlex, shutil, subprocess, tempfile, time

ST = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "model-guard")
DB = os.path.join(ST, "skill-scans.json")
BIN = os.environ.get("SKILLSPECTOR", os.path.expanduser("~/.local/share/skillspector/venv/bin/skillspector"))
MAX_AGE = 24 * 3600
OWN_REPO = ""
GATE_FILES = ("install.sh", "hooks/guard-skill-install.py", "hooks/dsconfig.py")
CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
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
if _here not in sys.path:
    sys.path.append(_here)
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

def file_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def live_checkout():
    try:
        lc = dsconfig.load().get("live_checkout")
        return os.path.realpath(os.path.expanduser(lc)) if isinstance(lc, str) and lc else None
    except Exception:
        return None

def is_own_url(url):
    if not OWN_REPO: return False
    u = re.sub(r"\.git$", "", url.rstrip("/"))
    return u in ("https://github.com/" + OWN_REPO, "git@github.com:" + OWN_REPO)

def is_own(src):
    if not OWN_REPO: return False
    s = norm(src)
    m = re.fullmatch(r"file://(.+)@([0-9a-fA-F]{40})", s)
    if m:
        lc = live_checkout()
        if not lc or os.path.realpath(m.group(1)) != lc: return False
        try: p = subprocess.run(["git", "-C", lc, "remote", "get-url", "origin"], capture_output=True, text=True, timeout=30)
        except Exception: return False
        return p.returncode == 0 and is_own_url(p.stdout.strip())
    m = re.fullmatch(r"(https://github\.com/\S+|git@github\.com:\S+)@(\S+)", s)
    return bool(m and is_own_url(m.group(1)))

def load_verified_report(rec):
    if not isinstance(rec, dict): return None, "record is not an object"
    rep, want = rec.get("report"), rec.get("report_sha")
    if not isinstance(rep, str) or not isinstance(want, str) or not want: return None, "missing report or report_sha"
    try:
        data = open(rep, "rb").read()
    except OSError:
        return None, "report unreadable"
    if hashlib.sha256(data).hexdigest() != want: return None, "report_sha mismatch"
    try:
        d = json.loads(data.decode("utf-8"))
    except Exception:
        return None, "report is not valid json"
    if not isinstance(d, dict) or not isinstance(d.get("issues"), list): return None, "report missing issues list"
    return d, None

def rec_commit(key, rec):
    c = rec.get("commit") if isinstance(rec, dict) else None
    if isinstance(c, str) and re.fullmatch(r"[0-9a-fA-F]{40}", c): return c
    m = re.search(r"@([0-9a-fA-F]{40})$", key)
    return m.group(1) if m else None

def hc_issues(rep):
    return [i for i in rep["issues"] if isinstance(i, dict) and i.get("severity") in ("HIGH", "CRITICAL")]

def issue_fp(i):
    fp = i.get("match_fingerprint")
    return fp if isinstance(fp, str) and fp else None

def issue_files(i):
    files = set()
    loc = i.get("location")
    if isinstance(loc, dict) and isinstance(loc.get("file"), str) and loc["file"]:
        files.add(loc["file"])
    occ = i.get("occurrences")
    if isinstance(occ, list):
        for o in occ:
            if isinstance(o, dict) and isinstance(o.get("file"), str) and o["file"]:
                files.add(o["file"])
    return files

def clean_text(v):
    if isinstance(v, (dict, list)): s = json.dumps(v, ensure_ascii=False)
    elif v is None: s = ""
    else: s = str(v)
    return CTRL.sub("", s).replace("\n", "\n    ")  # indented so scanner text cannot pose as a line of ours

def format_delta(d):
    lines = []
    for i in d["new"]:
        loc = i.get("location")
        if isinstance(loc, dict):
            loc_s = str(loc.get("file", ""))
            if loc.get("start_line") is not None: loc_s = "%s:%s" % (loc_s, loc["start_line"])
        else:
            loc_s = loc
        lines.append("[%s] %s | category=%s | pattern=%s | confidence=%s" % (
            clean_text(i.get("severity")), clean_text(loc_s),
            clean_text(i.get("category")), clean_text(i.get("pattern")),
            clean_text(i.get("confidence")),
        ))
        lines.append("  code_snippet: " + clean_text(i.get("code_snippet")))
        lines.append("  explanation: " + clean_text(i.get("explanation")))
    lines.append("%d new, %d unchanged" % (len(d["new"]), d["unchanged"]))
    return "\n".join(lines) + "\n"

def delta(src, rec, db):
    cands = [(k, v) for k, v in db.items() if isinstance(v, dict) and v.get("acked") is True and isinstance(v.get("time"), (int, float)) and not isinstance(v.get("time"), bool) and is_own(k)]
    if not cands: return None
    bkey, brec = max(cands, key=lambda kv: kv[1]["time"])
    base_rep, err = load_verified_report(brec)
    if err: return {"ok": False, "usable": False, "reason": "baseline " + err}
    cur_rep, err = load_verified_report(rec)
    if err: return {"ok": False, "usable": False, "reason": "current " + err}
    if cur_rep.get("execution_successful") is not True:
        return {"ok": False, "usable": False, "reason": "current report execution_successful is not true"}
    base_pairs = {(fp, f) for i in hc_issues(base_rep) if (fp := issue_fp(i)) for f in issue_files(i)}
    new_issues, unchanged = [], 0
    for i in hc_issues(cur_rep):
        fp, files = issue_fp(i), issue_files(i)
        if fp and files and all((fp, f) in base_pairs for f in files): unchanged += 1
        else: new_issues.append(i)
    bcommit, ccommit, lc = rec_commit(bkey, brec), rec_commit(src, rec), live_checkout()
    if not lc: gate_err = "live_checkout unavailable"
    elif not bcommit or not ccommit: gate_err = "missing baseline or current commit"
    else:
        gate_err = None
        if not re.search(r"@[0-9a-fA-F]{40}$", src):
            url, ref = src.rsplit("@", 1)
            if ccommit not in (head(url, ref + "^{}"), head(url, ref)):
                gate_err = "ref moved or unresolvable since the scan"
        if not gate_err:
            try:
                p = subprocess.run(["git", "-C", lc, "diff", "--quiet", bcommit, ccommit, "--", *GATE_FILES], capture_output=True, timeout=30)
                gate_err = None if p.returncode == 0 else ("gate files changed since baseline" if p.returncode == 1 else "git diff failed")
            except Exception:
                gate_err = "git diff failed"
    ok = not new_issues and not gate_err
    reason = gate_err or ("%d new HIGH/CRITICAL finding(s)" % len(new_issues) if new_issues else "")
    return {"ok": ok, "usable": True, "reason": reason, "new": new_issues, "unchanged": unchanged, "base_key": bkey}

def scan(src):
    tmp = tempfile.mkdtemp(prefix="skill-scan-")
    try: return _scan(norm(src), tmp)
    finally: shutil.rmtree(tmp, ignore_errors=True)  # the clone and the raw report are scratch; the kept report is in the state dir

def _scan(src, tmp):
    target = src; raw = os.path.join(tmp, "report.json"); commit = None
    m = re.fullmatch(r"(https?://\S+?|git@\S+?|file://.+?)@(\S+)", src)
    if m:  # a pinned ref: scan exactly that ref
        url, ref = m.group(1), m.group(2); target = os.path.join(tmp, "src")
        cmds = [["git", "init", "-q", target], ["git", "-C", target, "fetch", "-q", "--depth", "1", url, ref], ["git", "-C", target, "checkout", "-q", "FETCH_HEAD"]] if re.fullmatch(r"[0-9a-fA-F]{40}", ref) else [["git", "clone", "--depth", "1", "--branch", ref, url, target]]
        if any(subprocess.run(cmd, capture_output=True).returncode for cmd in cmds): print("could not fetch", src); return 1
        cp = subprocess.run(["git", "-C", target, "rev-parse", "HEAD"], capture_output=True, text=True)
        if cp.returncode == 0 and re.fullmatch(r"[0-9a-fA-F]{40}", cp.stdout.strip()): commit = cp.stdout.strip()
    p = subprocess.run([BIN, "scan", target, "--no-llm", "--recursive", "--format", "json", "--output", raw], capture_output=True, text=True, timeout=900)
    try: issues = json.load(open(raw))["issues"]
    except Exception: print("scan failed:", CTRL.sub("", (p.stderr or p.stdout)[-300:])); return 1
    out = os.path.join(ST, "skill-scan-reports", hashlib.sha256(src.encode()).hexdigest()[:16] + ".json")  # one report per source, replaced by the next scan
    os.makedirs(os.path.dirname(out), exist_ok=True); shutil.copyfile(raw, out)
    n = lambda s: sum(1 for i in issues if i.get("severity") == s)
    rec = {"time": time.time(), "critical": n("CRITICAL"), "high": n("HIGH"), "medium": n("MEDIUM"), "report": out, "report_sha": file_sha(out), "acked": False}
    if commit: rec["commit"] = commit
    db = load(); db[src] = rec; save(db)
    docs = lambda s: sum(1 for i in issues if i.get("severity") == s and str((i.get("location") if isinstance(i.get("location"), dict) else {}).get("file", "")).startswith("docs/"))  # prose, shown apart
    print("%s: CRITICAL %d, HIGH %d (%d in docs/), MEDIUM %d (%d in docs/). Report: %s" % (src, n("CRITICAL"), n("HIGH"), docs("HIGH"), n("MEDIUM"), docs("MEDIUM"), out))
    if is_own(src) and (rec["critical"] or rec["high"]):
        d = delta(src, rec, db)
        if d and d.get("usable"): sys.stdout.write(format_delta(d))
    return 0

def ack(src):
    src = norm(src); db = load()
    if src not in db: print("no scan on record for", src); return 2
    db[src]["acked"] = True; save(db); print("recorded"); return 0

def check_src(src):
    db = load(); r = db.get(src); me = os.path.abspath(__file__)
    try: t = r["time"]; bad = (r["critical"] or r["high"]) and not r["acked"]; rep = r["report"]; fresh = bool(SHA.search(src)) or time.time() - t <= MAX_AGE
    except Exception: fresh = False  # a broken record counts as no scan
    if not fresh:
        sys.stderr.write("guard-skill-install: %s has no scan from the last 24 h. Run: python3 %s scan %s  (static only, no model call), read the report, tell the owner.\n" % (src, me, src)); return 2
    if bad:
        if is_own(src):
            d = delta(src, r, db)
            if d:
                if d["ok"]:
                    sys.stderr.write("guard-skill-install: %s passed by delta against %s (%d unchanged HIGH/CRITICAL, 0 new); still not acked\n" % (src, d["base_key"], d["unchanged"]))
                    return 0
                if d.get("usable"):
                    sys.stderr.write(format_delta(d))
                sys.stderr.write("guard-skill-install: delta check fell back to full ask: %s\n" % d["reason"])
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
