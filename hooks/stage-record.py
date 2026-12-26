#!/usr/bin/env python3
"""stage-record
PLAIN GOAL: Leave a small proof, tied to the exact head commit of a PR, that review and QA happened before the merge and smoke after it, and show release approval when needed.
Not a hook: a command the manager runs. Records live in ~/.local/state/model-guard/stage-records.json (key repo#head-sha, so any new commit voids them).
Also writes .aidlc/<branch>.json in the current checkout when it is on the PR's branch: feature, branch, pr, stage, steps{review,qa,ci,...: sha, by, at (UTC ISO time of the step)}, started (UTC time the file was first written), next (empty, reserved).
  record review <pr> --sha <40-hex> --writer <claude,gemini,...> [--writer-reason "<why>"] [--tier small|default|full] --by <provider> --evidence <file>   reviewer must differ from every writer (single-provider mode: same provider, add --writer-model/--reviewer-model); evidence's last non-empty line must be the verdict PASS alone
  record qa     <pr> --sha <40-hex> --by <provider> --evidence <file> --criteria <ids file>                                 refused unless CI is green on that sha now; evidence's last non-empty line must be the verdict PASS alone; the evidence must also hold a ```qa-receipt JSON block (skills/qa/SKILL.md), checked here
  record smoke  <pr> --sha <40-hex> --by <provider> --evidence <smoke report>                         after the merge, once the build is live (stage 10); PASS or FAIL, the report names any follow-up; with a ```smoke-receipt block (required when the project has a qa block in reference/projects.json) every deployed commit must equal the merge commit and the script hash the committed script (run inside the checkout)
  record ownercheck <pr> --sha <40-hex> --by owner --evidence <note>                                   only after the owner says so in chat; after a merge into PROD
  check  <pr> --stage review|qa --sha <40-hex> --evidence <file> [--criteria <ids file>]               read-only: run the same evidence checks as record (reply extraction, verdict, QA receipt + file:line) without writing state
  review-findings <pr> --sha <40-hex> --by <provider> --evidence <file> [--tier small|default|full]   log one review round (any verdict) into review-findings.jsonl: counts, severity and file path per finding, never the text; `record review` logs its PASS round itself
  review-outcome  <pr> --id <r1.2> --outcome fixed|declined|follow-up|false [--class <slug>]   the manager's call on one logged finding (receiving-code-review)
  waive  review|qa|smoke <pr> --sha <40-hex>                                                           only after the owner says so in chat
  status <pr>                                                                                          what is recorded for the current head
  preflight <pr> --criteria <ids file> [--surfaces <file>] [--brief <file>]   before launching QA: the ids file holds bare ids, and the surface file is the current `surfaces <pr>` output for the PR head; exits 2 with the reason
  surfaces <pr>   the changed files plus shared callers the QA receipt must list, for the QA brief; run inside the checkout
  ask    <pr> --sha <40-hex>                                                                           release PR, every gate green: marks the head shown to the owner
Add -R owner/repo outside the repo folder (except record qa: run it inside the checkout, it diffs origin/<base>...<head> locally). See hooks/README.md.
"""
import argparse, datetime, fcntl, json, os, re, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import projects, dsconfig, lane, review_findings, writer, delegate_out

DB = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "model-guard", "stage-records.json")
def _tiers(provider):
    try: return json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "delegation", "pins.json")))["review_tiers"][provider]
    except Exception: return []
PROVIDERS = {"claude", "codex", "gemini"}
OK = ("SUCCESS", "SKIPPED", "NEUTRAL")
POLICY_ERR = ""
try:
    _POLICY = projects.load()
except ValueError as e:
    _POLICY, POLICY_ERR = {}, str(e)
REQUIRED = {k: v["required"] for k, v in _POLICY.items() if "required" in v}
DEPLOY = {k: v["deploy"] for k, v in _POLICY.items() if "deploy" in v}
QA = {k: v["qa"] for k, v in _POLICY.items() if "qa" in v}  # QA kit block (skills/qa-setup); none = level 0 checks only
PROD = {k: (v["release_base"],) for k, v in _POLICY.items() if "release_base" in v and "release_head" not in v}  # a project that marks releases by branch name (release_head) has no separate PROD branch: its release PR is not a PROD deploy

def die(m): print("stage-record:", m); sys.exit(2)

def view(pr, repo):
    cmd = ["gh", "pr", "view", pr] + (["-R", repo] if repo else []) + ["--json", "headRefOid,url,statusCheckRollup,baseRefName,state,isDraft,headRefName,title,mergeCommit,additions,deletions"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if r.returncode: die("cannot read PR %s (%s)" % (pr, r.stderr.strip()[:120]))
        return json.loads(r.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as e: die("cannot read PR %s (%s)" % (pr, type(e).__name__))

OUT = {"pass", "fail", "failed-then-recovered", "premise-not-met", "NOT TESTED"}

def _ere(s): return "".join("\\" + c if c in ".+*?()[]{}|^$\\" else c for c in s)

def callers(git, sha, f):  # files at sha (non-.md) referencing f by path, same-dir basename, or Python module
    d, n = os.path.dirname(f), os.path.basename(f)
    delim = lambda p: r"(^|[^A-Za-z0-9_.-])" + p + r"($|[^A-Za-z0-9_.-]|\.($|[^A-Za-z0-9]))"
    def grep(pat):
        g = git("grep", "-z", "-l", "-E", "-e", pat, sha, "--")
        if g.returncode > 1: raise RuntimeError("cannot search for shared callers of %s (%s)" % (f, g.stderr.strip()[:80]))
        return {c[len(sha) + 1:] for c in g.stdout.split("\0") if c.startswith(sha + ":") and not c.endswith(".md")} - {f}
    out = grep(delim(_ere(f))) if d else set()
    out |= {c for c in grep(delim(_ere(n))) if os.path.dirname(c) == d}
    if n.endswith(".py"):
        # shortcut: multi-line parenthesised and parent-relative (`from .. import`) Python imports are not detected
        s = n[:-3].replace("-", "_")
        es = _ere(s)
        mod = lambda p, pkg="", rel=False: r"(^|;)[[:space:]]*(import[[:space:]]+([^#;]*,[[:space:]]*)?%s([^A-Za-z0-9_%s]|$)|from[[:space:]]+%s%s[[:space:]]+import([^A-Za-z0-9_]|$)%s)" % (p, "." if rel else "", r"\.?" if rel else "", p, (r"|from[[:space:]]+%s[[:space:]]+import[[:space:]]+\(?[[:space:]]*([A-Za-z0-9_]+([[:space:]]+as[[:space:]]+[A-Za-z0-9_]+)?[[:space:]]*,[[:space:]]*)*%s([^A-Za-z0-9_]|$)" % (pkg, es)) if pkg else "")
        if s: out |= {c for c in grep(mod(es, r"\.", True)) if c.endswith(".py") and os.path.dirname(c) == d}
        if s and not d: out |= {c for c in grep(mod(es)) if c.endswith(".py")}
        if s and d:
            ed = _ere(d.replace("/", "."))
            out |= {c for c in grep(mod(ed + r"\." + es, ed)) if c.endswith(".py")}
    return out

def surface_list(base, sha):
    try: top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired): top = ""
    if not top: return None, "not in a git checkout of this repo (run inside it): cannot derive the diff and shared callers"
    git = lambda *a: subprocess.run(("git",) + a, capture_output=True, text=True, timeout=60, cwd=top)  # -z everywhere: no path quoting, no 100-file cap
    try:
        df = git("diff", "-z", "--name-only", "origin/%s...%s" % (base, sha))
        if df.returncode: return None, "cannot diff origin/%s...%s (%s)" % (base, sha[:7], df.stderr.strip()[:80])
        files = [f for f in df.stdout.split("\0") if f]; need = set(files)
        for f in files:  # shared callers: files of the PR head (not the working tree) that reference a changed file
            need |= callers(git, sha, f)
    except RuntimeError as e: return None, str(e)
    except (OSError, subprocess.TimeoutExpired): return None, "git failed while deriving the diff and shared callers"
    return sorted(need), ""


JENV = {"mock", "local-real", "dev", "preview"}
def nodup(items):  # a JSON object with a repeated key could hide a stale value behind a current one
    d = {}
    for k, v in items:
        if k in d: raise ValueError("duplicate key %r" % k)
        d[k] = v
    return d
HEX40 = re.compile(r"[0-9a-f]{40}")

def top_of():
    try: return subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired): return ""

def git_show(sha, path):  # file content at a commit of this checkout, or None
    top = top_of()
    if not top: return None
    try: r = subprocess.run(["git", "show", "%s:%s" % (sha, path)], capture_output=True, text=True, timeout=30, cwd=top)
    except (OSError, subprocess.TimeoutExpired): return None
    return r.stdout if r.returncode == 0 else None

def reached_surfaces(qa, sha, need):  # surfaces of qa-surfaces.json (path prefix or exact file -> [surface]) reached by the changed files and shared callers; (set, error)
    txt = git_show(sha, qa["surfaces"]) if qa.get("surfaces") else None
    if txt is None: return None, "surface map %s not readable at the PR head" % qa.get("surfaces", "(qa.surfaces not set)")
    try: m = json.loads(txt)["paths"]
    except (ValueError, KeyError, TypeError): return None, "surface map %s is not valid JSON with a paths object" % qa["surfaces"]
    if not isinstance(m, dict) or not all(isinstance(v, list) and all(x in projects.SURFACES for x in v) for v in m.values()): return None, "surface map %s: paths must map to lists of %s" % (qa["surfaces"], "/".join(projects.SURFACES))
    return {s for f in need for k, v in m.items() if f == k or (k.endswith("/") and f.startswith(k)) for s in v}, ""

def journey_warnings(r, qa, need, waived):  # level-0 journeys checks, WARN mode (decision 3): the text goes to not_clean, never refuses
    w, j = [], r.get("journeys")
    ne = lambda v: isinstance(v, str) and bool(v.strip())
    if j is None: j = []
    if not isinstance(j, list) or not all(isinstance(i, dict) for i in j): return ["journeys is not a list of objects"]
    good = []
    for i in j:
        name = i.get("journey") if ne(i.get("journey")) else "(unnamed)"
        bad = [k for k in ("persona", "scenario", "journey", "evidence") if not ne(i.get(k))] + (["surface"] if not (isinstance(i.get("surface"), str) and i["surface"] in projects.SURFACES) else []) + (["env"] if not (isinstance(i.get("env"), str) and i["env"] in JENV) else []) + (["outcome"] if not isinstance(i.get("outcome"), str) or i["outcome"] not in OUT | {"cannot-reach"} else [])
        if bad: w.append("journey %s: missing or invalid %s" % (name, ", ".join(bad))); continue
        if i["outcome"] == "cannot-reach" or (i.get("cannot_reach") and i["outcome"] == "pass"): w.append("journey %s: cannot-reach is not a pass; mark it NOT TESTED with an owner waiver" % name); continue
        if i["outcome"] in ("fail", "NOT TESTED") and name not in waived: w.append("journey %s: %s and no waiver with a reason" % (name, i["outcome"])); continue
        good.append(i)
    if qa is None or need is None: return w
    reach, err = reached_surfaces(qa, r["_sha"], need)
    if reach is None: return w + [err]
    for s in sorted(reach):
        js = [i for i in good if i["surface"] == s and i["outcome"] != "NOT TESTED"] + [i for i in good if i["surface"] == s and i["outcome"] == "NOT TESTED" and i["journey"] in waived]
        if not js: w.append("surface %s is reached by the diff and has no journey (or a NOT TESTED without a waiver)" % s)
        elif s in qa["real_env_required"] and all(i["env"] == "mock" for i in good if i["surface"] == s): w.append("surface %s needs a journey outside mocks (local-real, dev or preview); every journey on it is mock" % s)
    return w

_LINE_REF_FULL = re.compile(r"(.+?):(\d+)(?:-(\d+))?")
_LINE_REF_SCAN = re.compile(r"([^\s,;()\[\]<>'\"`*]+):(\d+)(?:-(\d+))?")

def _resolve_ref(path, ev_dir):
    if ev_dir and not os.path.isabs(path):
        cand = os.path.join(ev_dir, path)
        if os.path.isfile(cand):
            return cand
    return path if os.path.isfile(path) else ""

def _check_line_refs(item_name, ref, ev_dir, line_counts, err):
    """Refuse any cited path:line (or path:start-end) whose file exists and has fewer lines than cited."""
    m = _LINE_REF_FULL.fullmatch(ref.strip())
    matches = [m] if (m and _resolve_ref(m.group(1), ev_dir)) else list(_LINE_REF_SCAN.finditer(ref))
    for mm in matches:
        path, s1, s2 = mm.group(1), mm.group(2), mm.group(3)
        fp = _resolve_ref(path, ev_dir)
        if not fp: continue
        if fp not in line_counts:
            try: line_counts[fp] = len(open(fp, errors="replace").read().splitlines())
            except OSError: continue
        nlines = line_counts[fp]
        start, end = int(s1), int(s2) if s2 else int(s1)
        if start < 1 or end < start or end > nlines:
            err.append("%s: evidence cites %s:%s, but the file has only %d line(s)" % (item_name, path, s1 + ("-" + s2 if s2 else ""), nlines))

def receipt_errors(txt, base, sha, crit, qa=None, ev_dir=None):  # QA receipt (skills/qa/SKILL.md): returns (errors, shown), shown = items recorded but never collapsed into a bare PASS
    m = re.findall(r"^```qa-receipt[ \t]*\n(.*?)^```[ \t]*$", txt, re.S | re.M)
    if len(m) != 1: return ["need exactly one ```qa-receipt JSON block, found %d" % len(m)], []
    try: r = json.loads(m[0], object_pairs_hook=nodup)
    except ValueError as e: return ["qa-receipt is not valid JSON (%s)" % e], []
    if not isinstance(r, dict): return ["qa-receipt must be a JSON object"], []
    err, shown, t, line_counts = [], [], r.get("tests"), {}
    num = lambda v: isinstance(v, int) and not isinstance(v, bool)
    if not (isinstance(t, dict) and num(t.get("expected")) and num(t.get("observed")) and t["expected"] > 0): err.append("tests.expected and tests.observed must be integers, expected > 0")
    elif t["observed"] < t["expected"]: err.append("observed %d tests, expected %d: a run that ran fewer than named is a FAIL" % (t["observed"], t["expected"]))
    ne = lambda v: isinstance(v, str) and bool(v.strip())  # wrong types (numbers, lists) never count as evidence or a reason
    w = r.get("waived", [])
    if not isinstance(w, list) or not all(isinstance(i, dict) for i in w): return err + ["waived must be a list of {item, reason} objects"], shown
    waived = {i["item"]: i["reason"] for i in w if ne(i.get("item")) and ne(i.get("reason"))}
    for i in w:  # every waiver names its root cause and its gap ticket (or why none); see skills/qa/SKILL.md
        rs = i.get("reason") if ne(i.get("reason")) else ""
        if not re.search(r"\bcause:[ \t]*(?!gap:)\S", rs, re.I): err.append("waiver %s: reason needs a one-line 'cause: <root cause>'" % i.get("item"))
        if not re.search(r"\bgap:\s*(#\d+\b|none,\s*because\s+\S)", rs, re.I): err.append("waiver %s: reason needs 'gap: #<n>' or 'gap: none, because <reason>'" % i.get("item"))
    def items(kind, key, need):
        got = r.get(kind)
        if not isinstance(got, list) or (need and not got) or not all(isinstance(i, dict) for i in got): err.append("%s must be a non-empty list of objects" % kind); return set()
        ids = set()
        for i in got:
            n = i.get(key)
            if not ne(n): err.append("%s item without %s" % (kind, key)); continue
            ids.add(n); o = i.get("outcome")
            if not isinstance(o, str) or o not in OUT: err.append("%s has no valid outcome (one of %s)" % (n, ", ".join(sorted(OUT)))); continue
            if not ne(i.get("evidence")): err.append("%s: outcome %s has no evidence pointer (for a waived NOT TESTED, point at the waiver)" % (n, o))
            else: _check_line_refs(n, i["evidence"], ev_dir, line_counts, err)
            if o == "failed-then-recovered":
                if not ne(i.get("first_failure")): err.append("%s: failed-then-recovered needs first_failure (the original failure evidence)" % n)
                else: _check_line_refs(n, i["first_failure"], ev_dir, line_counts, err)
            if o in ("fail", "NOT TESTED") and n not in waived: err.append("%s: %s, and no waiver with a reason" % (n, o))
            if o != "pass": shown.append("%s %s: %s" % (o, n, waived.get(n) or i.get("first_failure") or i.get("evidence") or ""))
        return ids
    got = items("criteria", "id", True)
    for c in sorted(crit - got): err.append("criterion missing from receipt: " + c)
    for c in sorted(got - crit): err.append("criterion in receipt but not in the --criteria file: " + c)
    have = items("surfaces", "path", True)
    need, serr = surface_list(base, sha)
    if need is None: return err + [serr], shown
    for c in sorted(set(need) - have): err.append("surface missing from receipt (changed file or shared caller): " + c)
    if qa is not None or "journeys" in r:  # a project with a qa block, or any receipt that brings journeys
        shown += ["journeys: " + x for x in journey_warnings(dict(r, _sha=sha), qa, need, waived)]
    return err, shown

def check_evidence(stage, evidence, base, sha, criteria=None, qa=None):
    """Shared evidence check for `record review|qa` and `check --stage review|qa`.
    Returns (reply_text, not_clean_list, errors_list). Never writes state."""
    try: ok = os.path.isfile(evidence) and os.path.getsize(evidence) > 0
    except OSError: ok = False
    if not ok: return "", [], ["evidence file missing or empty: " + evidence]
    try: raw = open(evidence, errors="replace").read()
    except OSError: return "", [], ["evidence file unreadable: " + evidence]
    txt, derr = delegate_out.extract_reply(raw)
    if derr: return "", [], ["evidence %s: %s" % (evidence, derr)]
    # DECISION: the verdict must be the last non-empty line alone; text after it is refused
    # because a note after PASS can hide a failure and the receipt/verdict pair is the audit trail.
    lines = [l for l in txt.splitlines() if l.strip()]
    m = re.fullmatch(r"[\W_]*(PASS|FAIL)(?:-with-notes)?[\W_]*", lines[-1]) if lines else None
    last = m.group(1) if m else "none"
    errs, rcpt = [], []
    if last != "PASS":
        if last == "FAIL":
            errs.append("evidence verdict is not PASS: %s (last verdict: FAIL). Rerun the stage or fix the cause; do not record a failing stage." % evidence)
        else:
            offending = lines[-1].strip()[:80] if lines else "(empty)"
            errs.append("evidence verdict is not PASS: %s (last line: %r). The verdict must be the last line alone; ask the delegate to end with it, or fix the report." % (evidence, offending))
    if stage == "qa" and (last == "PASS" or criteria):
        try: crit = {l.strip() for l in open(criteria or os.devnull, errors="replace") if l.strip()}
        except OSError: crit = set()
        if not crit:
            errs.append("record qa needs --criteria <file>: one acceptance-criterion id per line, written by the manager from the spec or tickets, not by the QA run.")
        else:
            rerr, shown = receipt_errors(txt, base, sha, crit, qa, ev_dir=os.path.dirname(os.path.abspath(evidence)))
            if rerr: errs.extend(rerr)
            rcpt = shown
    return txt, rcpt, errs


def smoke_errors(txt, d, repo):  # ```smoke-receipt (skills/smoke/SKILL.md): errors refuse the record; a FAIL verdict with a consistent receipt is recordable
    qa = QA.get(repo)
    m = re.findall(r"^```smoke-receipt[ \t]*\n(.*?)^```[ \t]*$", txt, re.S | re.M)
    if not m: return ([] if qa is None else ["need exactly one ```smoke-receipt JSON block (this project has a qa block), found 0"]), ""
    if len(m) != 1: return ["need exactly one ```smoke-receipt JSON block, found %d" % len(m)], ""
    try: r = json.loads(m[0], object_pairs_hook=nodup)
    except ValueError as e: return ["smoke-receipt is not valid JSON (%s)" % e], ""
    if not isinstance(r, dict): return ["smoke-receipt must be a JSON object"], ""
    lines = [l for l in txt.splitlines() if l.strip()]
    v = re.fullmatch(r"[\W_]*(PASS|FAIL)[\W_]*", lines[-1]) if lines else None
    if not v: return ["the last non-empty line must be the verdict, PASS or FAIL alone"], ""
    verdict, err = v.group(1), []
    ne = lambda x: isinstance(x, str) and bool(x.strip())
    mc = (d.get("mergeCommit") or {}).get("oid") if isinstance(d.get("mergeCommit"), dict) else None
    if not (isinstance(mc, str) and HEX40.fullmatch(mc)): return ["cannot read the merge commit of the PR"], verdict
    dep = r.get("deployed")
    if not isinstance(dep, dict) or not dep: err.append("deployed must map every deployed part (api, web, ...) to its live commit")
    else:
        if qa is not None and not qa.get("parts"): err.append("the project's qa block has no parts list (reference/projects.json): the deployed parts to check are not configured")
        for part in (qa or {}).get("parts", ()):
            if part not in dep: err.append("deployed.%s missing: every part in the project's qa.parts must report its commit" % part)
        for part, c in sorted(dep.items()):
            if not (isinstance(c, str) and HEX40.fullmatch(c)): err.append("deployed.%s must be a full 40-hex commit" % part)
            elif c != mc: err.append("deployed.%s runs %s, not the merge commit %s: wait for the deploy, then smoke again" % (part, c[:7], mc[:7]))
    sc = r.get("script")
    if not isinstance(sc, dict) or not ne(sc.get("path")) or not (isinstance(sc.get("hash"), str) and HEX40.fullmatch(sc["hash"])): err.append("script needs path and hash (git hash-object of the committed script)")
    else:
        if qa is not None and not qa.get("smoke_script"): err.append("the project's qa block has no smoke_script (reference/projects.json)")
        if qa and qa.get("smoke_script") and sc["path"] != qa["smoke_script"]: err.append("script.path %s is not the project's smoke_script %s" % (sc["path"], qa["smoke_script"]))
        top = top_of()
        try:
            g = subprocess.run(["git", "rev-parse", "%s:%s" % (mc, sc["path"])], capture_output=True, text=True, timeout=30, cwd=top or None) if top else None
            lt = subprocess.run(["git", "ls-tree", "%s" % mc, "--", sc["path"]], capture_output=True, text=True, timeout=30, cwd=top).stdout.split() if g is not None and g.returncode == 0 else []
            ty = "blob" if lt[:2] in (["100644", "blob"], ["100755", "blob"]) else ("symlink" if lt[:1] == ["120000"] else (lt[1] if len(lt) > 1 else ""))  # a symlink is a blob in git but its hash names the link text, not the script that runs
        except (OSError, subprocess.TimeoutExpired): g, ty = None, ""
        if g is not None and g.returncode == 0 and ty != "blob": err.append("%s at the merge commit is a %s, not a regular committed file" % (sc["path"], ty or "unknown object"))
        elif g is None or g.returncode: err.append("cannot read %s at the merge commit (run inside the checkout; fetch the merge commit first)" % sc["path"])
        elif g.stdout.strip() != sc["hash"]: err.append("script hash %s differs from %s at the merge commit (%s): the script that ran is not the committed one" % (sc["hash"][:7], sc["path"], g.stdout.strip()[:7]))
    jr = r.get("journeys")
    if not isinstance(jr, list) or not jr or not all(isinstance(i, dict) for i in jr): err.append("journeys must be a non-empty list of {journey, outcome, evidence}")
    else:
        for i in jr:
            if not ne(i.get("journey")) or i.get("outcome") not in ("pass", "fail") or not ne(i.get("evidence")): err.append("journey row needs journey, outcome pass|fail and evidence: %s" % json.dumps(i)[:80])
            elif verdict == "PASS" and i["outcome"] != "pass": err.append("verdict PASS but journey %s failed" % i["journey"])
    un = r.get("unexpected")
    if not isinstance(un, dict) or not all(isinstance(un.get(k), list) for k in ("http_errors", "console_errors")): err.append("unexpected needs http_errors and console_errors lists (empty when none)")
    elif verdict == "PASS" and (un["http_errors"] or un["console_errors"]): err.append("verdict PASS but unexpected 4xx/5xx or console errors are listed")
    return err, verdict

def load():
    try: d = json.load(open(DB))
    except Exception: return {}
    return d if isinstance(d, dict) else {}

def _is_minimal():
    try:
        with open(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "install.json"), encoding="utf-8") as f:
            return json.load(f).get("profile") == "minimal"
    except Exception:
        return False

def stages_needed(d):  # (stages, docs?) before the merge: qa drops out only when the live file list says docs-only (hooks/lane.py), the same call guard-merge makes
    u = d["url"].rstrip("/").split("/")
    docs = lane.pr_is_docs(u[-4] + "/" + u[-3], u[-1], d["headRefOid"], _POLICY.get(u[-3], {}).get("docs_lane"), top_of() or None)
    st = _POLICY.get(u[-3], {}).get("stages", ("review",) if _is_minimal() else ("review", "qa"))  # the same stage list guard-merge reads
    return (tuple(s for s in st if s != "qa") if docs else tuple(st)), docs

def key(d): return d["url"].rstrip("/").split("/")[-3] + "#" + d["headRefOid"]

def green(d):  # same rule as guard-merge: at least one check, none failing or pending (a red of the same name is never hidden by a green)
    st = {}
    for x in d["statusCheckRollup"] or []:
        k, v = x.get("name") or x.get("context"), x.get("conclusion") or x.get("state") or "PENDING"
        if st.get(k, "SUCCESS") in OK: st[k] = v
    req = REQUIRED.get(d["url"].rstrip("/").split("/")[-3], ())
    return bool(st) and all(v in OK for v in st.values()) and all(st.get(k) == "SUCCESS" for k in req)

def put(d, stage, rec):
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    with open(DB + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        db = load(); cur = db.get(key(d)); db[key(d)] = cur if isinstance(cur, dict) else {}; db[key(d)][stage] = dict({"pr": d["url"].rstrip("/").split("/")[-1]}, **rec, time=time.time())  # pr lets the judge see a record made for an older head
        tmp = "%s.%d.tmp" % (DB, os.getpid())
        with open(tmp, "w") as f: json.dump(db, f, indent=1)
        os.replace(tmp, DB)
        feature_file(d, stage, rec)

def feature_file(d, stage, rec):  # the Feature's state file, .aidlc/<branch>.json, written when the checkout is on the PR's branch; never fails a record. Committed only with code commits: committing it after a record would move the head and void the records.
    try:
        git = lambda *a: subprocess.run(("git",) + a, capture_output=True, text=True, timeout=10).stdout.strip()
        top, br = git("rev-parse", "--show-toplevel"), git("symbolic-ref", "--short", "HEAD")
        if not top or not br or br != d.get("headRefName"): return
        if "/".join(d["url"].rstrip("/").split("/")[-4:-2]).lower() not in git("remote", "get-url", "origin").lower(): return  # -R another repo on a same-named branch
        path = os.path.join(top, ".aidlc", br.replace("/", "-") + ".json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                with open(path) as fh: f = json.load(fh)
            except Exception: f = {}
            if not isinstance(f, dict): f = {}
            steps = f.get("steps") if isinstance(f.get("steps"), dict) else {}
            now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # stage times for skills/estimate; old records have none
            steps[stage] = {k: v for k, v in dict(rec, sha=d["headRefOid"], at=now).items() if k in ("sha", "by", "waived", "evidence", "at", "not_clean")}
            if stage == "qa": steps["ci"] = {"sha": d["headRefOid"], "green": True}  # qa is refused unless CI is green on this head
            f = {"feature": d.get("title", ""), "branch": br, "pr": d["url"], "stage": stage, "steps": steps, "next": f.get("next", ""), "started": f.get("started") or now, **{k: f[k] for k in ("estimate", "actual") if k in f}}  # estimate/actual: written by skills/estimate, kept; next: left for the judge to fill (not built yet)
            tmp = "%s.%d.tmp" % (path, os.getpid())
            with open(tmp, "w") as o: json.dump(f, o, indent=1); o.write("\n")
            os.replace(tmp, path)
        finally:
            os.close(fd)
    except Exception: pass

def main(a):
    p = argparse.ArgumentParser(prog="stage-record"); sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record"); r.add_argument("stage", choices=["review", "qa", "smoke", "ownercheck"]); r.add_argument("pr"); r.add_argument("--sha", required=True)
    r.add_argument("--by", required=True); r.add_argument("--writer", default=""); r.add_argument("--writer-reason", default=""); r.add_argument("--evidence", required=True); r.add_argument("--writer-model", default=""); r.add_argument("--reviewer-model", default=""); r.add_argument("--criteria"); r.add_argument("--tier", choices=["small", "default", "full"]); r.add_argument("-R", "--repo")
    ck = sub.add_parser("check"); ck.add_argument("pr"); ck.add_argument("--stage", required=True, choices=["review", "qa"]); ck.add_argument("--sha", required=True); ck.add_argument("--evidence", required=True); ck.add_argument("--criteria"); ck.add_argument("-R", "--repo")
    rf = sub.add_parser("review-findings"); rf.add_argument("pr"); rf.add_argument("--sha", required=True); rf.add_argument("--by", required=True); rf.add_argument("--evidence", required=True); rf.add_argument("--tier", choices=["small", "default", "full"]); rf.add_argument("-R", "--repo")
    ro = sub.add_parser("review-outcome"); ro.add_argument("pr"); ro.add_argument("--id", required=True); ro.add_argument("--outcome", required=True); ro.add_argument("--class", dest="cls"); ro.add_argument("-R", "--repo")
    w = sub.add_parser("waive"); w.add_argument("stage", choices=["review", "qa", "smoke"]); w.add_argument("pr"); w.add_argument("--sha", required=True); w.add_argument("-R", "--repo")
    s = sub.add_parser("status"); s.add_argument("pr"); s.add_argument("-R", "--repo")
    u = sub.add_parser("surfaces"); u.add_argument("pr"); u.add_argument("-R", "--repo")
    pf = sub.add_parser("preflight"); pf.add_argument("pr"); pf.add_argument("--criteria", required=True); pf.add_argument("--surfaces"); pf.add_argument("--brief"); pf.add_argument("-R", "--repo")
    q = sub.add_parser("ask"); q.add_argument("pr"); q.add_argument("--sha", required=True); q.add_argument("-R", "--repo")
    x = p.parse_args(a)
    if POLICY_ERR: die("project policy file unreadable (%s)" % POLICY_ERR)
    d = view(x.pr, x.repo)
    rk = (d["url"].rstrip("/").split("/")[-3], d["url"].rstrip("/").split("/")[-1])
    if x.cmd == "review-outcome":
        try: msg, ok = review_findings.set_outcome(rk[0], rk[1], x.id, x.outcome, x.cls)
        except (OSError, ValueError) as e: die("findings log unusable (%s)" % type(e).__name__)
        print("stage-record:", msg); return 0 if ok else 2
    if x.cmd == "review-findings":
        if not re.fullmatch(r"[0-9a-f]{40}", x.sha): die("--sha must be 40 hex characters.")
        if x.by.lower() not in PROVIDERS: die("--by must be one of " + ", ".join(sorted(PROVIDERS)))
        try:
            if not os.path.isfile(x.evidence) or os.path.getsize(x.evidence) > 1 << 20: die("evidence must be a regular file under 1 MiB: " + x.evidence)
            with open(x.evidence, errors="replace") as ef: raw = ef.read()
            txt, derr = delegate_out.extract_reply(raw)
            if derr: die("evidence %s: %s" % (x.evidence, derr))
            msg, ok = review_findings.ingest(rk[0], rk[1], d["headRefName"], x.sha, x.by.lower(), txt, x.tier)
        except (OSError, ValueError) as e: die("evidence or findings log unusable (%s)" % type(e).__name__)
        print("stage-record:", msg); return 0 if ok else 2
    if x.cmd == "surfaces":
        need, serr = surface_list(d["baseRefName"], d["headRefOid"])
        if need is None: die(serr)
        print("# head " + d["headRefOid"])
        for path in need: print(path)
        return 0
    if x.cmd == "preflight":  # the two refusals that wasted QA runs (retro #124 row 3): fail before launching, not after
        rd = lambda f: [l.strip() for l in open(f, errors="replace") if l.strip()]
        try: ids = rd(x.criteria)
        except OSError: die("preflight: criteria file unreadable: " + x.criteria)
        bad = [i for i in ids if not re.fullmatch(r"[A-Za-z0-9][\w.-]*", i)]
        if not ids: die("preflight: criteria file is empty: one bare id per line (e.g. AC1), no text")
        if bad: die("preflight: criteria file holds more than bare ids (one id per line, no bullets, colons or text): " + "; ".join(b[:40] for b in bad[:3]))
        if len(set(ids)) != len(ids): die("preflight: criteria file repeats an id")
        if not x.surfaces: die("preflight: pass --surfaces <file> holding the output of `stage-record.py surfaces %s` run on the final head" % x.pr)
        try: lines = rd(x.surfaces)
        except OSError: die("preflight: surface file unreadable: " + x.surfaces)
        hd = [l for l in lines if l.startswith("# head ")]
        if hd != ["# head " + d["headRefOid"]]: die("preflight: surface list is not for the PR head %s (header %s): rebuild it with `surfaces %s`" % (d["headRefOid"][:7], hd[0][7:14] if hd else "missing", x.pr))
        need, serr = surface_list(d["baseRefName"], d["headRefOid"])
        if need is None: die(serr)
        have = {l for l in lines if not l.startswith("#")}
        miss = sorted(set(need) - have)
        if miss: die("preflight: surface list misses %d path(s), e.g. %s: rebuild it from the final head" % (len(miss), ", ".join(miss[:3])))
        if x.brief:  # the Codex QA sandbox cannot write .git: a git restore in a red run silently does nothing and mutations stack (issue 140)
            try: bl = open(x.brief, errors="replace").read().splitlines()
            except OSError: die("preflight: brief unreadable: " + x.brief)
            for n, l in enumerate(bl, 1):
                if re.search(r"\bgit\s+(checkout|restore|stash)\b", l): print("preflight warn: %s:%d uses git checkout/restore/stash; restore red runs by file copy (skills/qa/red-run.py)" % (x.brief, n))
        print("preflight ok: %d criteria, %d surfaces, head %s" % (len(ids), len(need), d["headRefOid"][:7])); return 0
    if x.cmd == "status":
        have = load().get(key(d), {})
        need, docs = stages_needed(d)
        print("lane", "docs (QA not required: full CI and one cross-provider review still are)" if docs else "normal")
        for st in need: print(st, "recorded" + (" (waived by owner)" if have.get(st, {}).get("waived") else "") if isinstance(have.get(st), dict) else "MISSING")
        repo = d["url"].rstrip("/").split("/")[-3]
        if projects.is_release(_POLICY.get(repo, {}), d["baseRefName"], d.get("headRefName")): print("owner approved" if isinstance(have.get("owner"), dict) else 'owner NEEDED (release PR: run "ask %s --sha %s", then the owner replies "approve release #%s")' % (d["url"].rstrip("/").split("/")[-1], d["headRefOid"], d["url"].rstrip("/").split("/")[-1]))
        if d.get("state") == "MERGED" and d["baseRefName"] in DEPLOY.get(repo, ()): print("smoke", ("recorded" + (" (waived by owner)" if have["smoke"].get("waived") else "")) if isinstance(have.get("smoke"), dict) else "MISSING (merged: smoke the live build, then record smoke)")
        if d.get("state") == "MERGED" and d["baseRefName"] in PROD.get(repo, ()): print("owner check", "recorded" if isinstance(have.get("ownercheck"), dict) else "MISSING (merged into PROD: the owner smokes it, then the owner's chat word and: record ownercheck %s --sha %s --by owner --evidence <note>)" % (d["url"].rstrip("/").split("/")[-1], d["headRefOid"]))
        print("ci", "green" if green(d) else "NOT green", "| head", d["headRefOid"])
        return 0 if all(isinstance(have.get(st), dict) for st in need) and green(d) else 2
    if len(x.sha) != 40 or any(c not in "0123456789abcdef" for c in x.sha): die("--sha must be the full 40-character commit id")
    if x.sha != d["headRefOid"]: die("PR head is %s, not %s; the head moved, redo the stage on the new head." % (d["headRefOid"], x.sha))
    if x.cmd == "check":
        _, _, errs = check_evidence(x.stage, x.evidence, d["baseRefName"], x.sha, x.criteria, QA.get(d["url"].rstrip("/").split("/")[-3]))
        if errs: die("\n  - ".join(errs))
        print("ok: verdict PASS, receipt ok" if x.stage == "qa" else "ok: verdict PASS")
        return 0
    if x.cmd == "ask":  # marks the head the owner is shown, so "approve release #<n>" approves that head and nothing pushed later
        repo = d["url"].rstrip("/").split("/")[-3]
        if not projects.is_release(_POLICY.get(repo, {}), d["baseRefName"], d.get("headRefName")): die("not a release PR (base %s, head %s); development PRs are merged by the manager, no owner question." % (d["baseRefName"], d.get("headRefName")))
        if d.get("state") != "OPEN" or d.get("isDraft"): die("the PR must be open and not a draft.")
        have = load().get(key(d), {})
        if not (all(isinstance(have.get(st), dict) for st in stages_needed(d)[0]) and green(d)): die("review, QA (not in the docs lane) and green CI first; ask the owner only when every gate passed on %s." % x.sha[:7])
        n = d["url"].rstrip("/").split("/")[-1]; put(d, "asked", {"pr": n})
        print('asked recorded for head %s. Ask the owner now, ending your message with "Approve release #%s?" as its own last paragraph; the reply "approve release #<n>", a plain "approved"/"yes", or the option "Approve" in a pop-up question with that same text, approves this head only.' % (x.sha[:7], n)); return 0
    if x.cmd in ("record", "waive") and x.stage == "smoke":
        repo = d["url"].rstrip("/").split("/")[-3]
        if d.get("state") != "MERGED": die("smoke comes after the merge, once the new build is live; #%s is %s." % (d["url"].rstrip("/").split("/")[-1], d.get("state")))
        if d["baseRefName"] not in DEPLOY.get(repo, ()): die("a merge into %s deploys nothing here; no smoke record needed." % d["baseRefName"])
    if x.cmd == "record" and x.stage == "ownercheck":
        repo = d["url"].rstrip("/").split("/")[-3]
        if d.get("state") != "MERGED": die("the owner check comes after the merge; #%s is %s." % (d["url"].rstrip("/").split("/")[-1], d.get("state")))
        if d["baseRefName"] not in PROD.get(repo, ()): die("a merge into %s does not reach PROD here; no owner check needed." % d["baseRefName"])
    if x.cmd == "waive": put(d, x.stage, {"waived": True}); print("waiver recorded for", x.stage, "(run only after the owner said so in chat)"); return 0
    rcpt = []
    if x.stage in ("review", "qa"):
        txt, rcpt, errs = check_evidence(x.stage, x.evidence, d["baseRefName"], x.sha, x.criteria, QA.get(d["url"].rstrip("/").split("/")[-3]))
        if errs: die("\n  - ".join(errs))
    else:
        try: ok = os.path.isfile(x.evidence) and os.path.getsize(x.evidence) > 0
        except OSError: ok = False
        if not ok: die("evidence file missing or empty: " + x.evidence)
    by = x.by.lower()
    if x.stage == "ownercheck":
        if by != "owner": die("--by must be owner for ownercheck")
    elif by not in PROVIDERS: die("--by must be one of " + ", ".join(sorted(PROVIDERS)))
    if x.stage == "review":
        writers = {t.strip().lower() for t in x.writer.split(",") if t.strip()}
        if not writers or not writers <= PROVIDERS: die("--writer must list every code writer, delegates included, from " + ", ".join(sorted(PROVIDERS)))
        writer_reason = " ".join(x.writer_reason.split())
        if not _is_minimal():
            err = writer.merge_check(d, {"writer": sorted(writers), "writer_reason": writer_reason}, _POLICY.get(d["url"].rstrip("/").split("/")[-3], {}), top_of() or None)
            if err: die(err)
        same = by in writers
        wm, rm = x.writer_model.strip().casefold(), x.reviewer_model.strip().casefold()
        if same:  # single-provider review: exactly one configured agent, a higher model of it, and evidence that owns up to the weaker review
            plan = dsconfig.review_plan()
            if plan["mode"] != "single-provider" or len(dsconfig.get("agents")) != 1 or writers != {by}: die("the reviewer (%s) wrote code on this PR; use a different provider (same-provider review only when exactly one agent is configured and it is the only writer)." % by)
            if by != plan["reviewer"] or by not in dsconfig.get("agents"): die("--by must be the configured reviewer (%s)." % plan["reviewer"])
            tiers = _tiers(by)
            rank = lambda m: next((i for i, g in enumerate(tiers) if m in g), -1)
            if not wm or not rm or rank(wm) < 0 or rank(rm) < 0: die("--writer-model and --reviewer-model must be model ids in the review_tiers of skills/delegation/pins.json for %s." % by)
            if rank(rm) <= rank(wm): die("the reviewer model (%s) must be a higher tier than the writer's (%s); the same model (aliases and reasoning levels included) is not an independent review: ask the owner for the higher tier (Opus, Sol)." % (rm, wm))
            first = next((l.strip() for l in txt.splitlines() if l.strip()), "")
            if first != "SINGLE-PROVIDER REVIEW (weaker: same provider, different model)": die("single-provider evidence must start with the line 'SINGLE-PROVIDER REVIEW (weaker: same provider, different model)'.")
        try: print("stage-record:", review_findings.ingest(rk[0], rk[1], d["headRefName"], x.sha, by, txt, x.tier)[0])  # best-effort: the findings log never blocks a record
        except Exception as e: print("stage-record: findings not logged (%s)" % type(e).__name__)
        put(d, "review", dict({"by": by, "writer": sorted(writers), "evidence": x.evidence}, **({"writer_reason": writer_reason} if writer_reason else {}), **({"same_provider": True, "writer_model": wm, "reviewer_model": rm} if same else {})))
    elif x.stage == "smoke":
        try: stxt = open(x.evidence, errors="replace").read()
        except OSError: die("evidence file unreadable: " + x.evidence)
        serr, sv = smoke_errors(stxt, d, d["url"].rstrip("/").split("/")[-3])
        if serr: die("smoke receipt refused (%s):\n  - %s" % (x.evidence, "\n  - ".join(serr)))
        put(d, "smoke", dict({"by": by, "evidence": x.evidence}, **({"verdict": sv} if sv else {})))
    elif x.stage == "ownercheck": put(d, "ownercheck", {"by": by, "evidence": x.evidence})
    else:
        if not green(d): die("CI is not green on %s; QA starts only after CI is green." % x.sha[:7])
        put(d, "qa", dict({"by": by, "evidence": x.evidence}, **({"not_clean": rcpt} if rcpt else {})))
        if rcpt: print("QA recorded WITH:\n  " + "\n  ".join(rcpt))
    print("recorded", x.stage, "for head", x.sha[:7]); return 0

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
