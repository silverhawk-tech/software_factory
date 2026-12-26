#!/usr/bin/env python3
"""estimate
PLAIN GOAL: Estimate a whole Feature's hours (P10/P50/P90) from similar past Features, and say plainly whether that estimate is accurate enough.
  estimate.py history              rebuild ~/.local/state/estimator/history.json from merged PRs (gh) + Claude transcripts
  estimate.py refit                after 10+ new Features or 30 days: rebuild, compare old vs new held-out score, adopt only if better (run by a scheduled task)
  estimate.py backtest [--base]    fit on the oldest 80%, score on the newest 20% (held out); prints coverage and median error by hour band (--base: without the delegate-time rule); per-stage lines when enough stage times exist
  estimate.py estimate --tickets N --files N --risky N [--record]   range in active hours; --record writes it into .aidlc/<branch>.json
  estimate.py actual <pr> [-R owner/repo]                            after the merge: write real wall/active hours next to the estimate
Stdlib only, no model call. Transcript format is unofficial: every line is read defensively.
"""
import datetime, fcntl, glob, json, math, os, re, subprocess, sys, time

STATE = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "estimator")
HIST = os.path.join(STATE, "history.json")
GAP = 30 * 60          # seconds; a longer pause is the owner away, not work
BW = 0.8               # kernel width in log-size space
TARGET_COVER, TARGET_ERR = 0.80, 0.30
RISKY = re.compile(r"auth|migrat|security|secret|token|credential|tenant|permission|\.env|guard-", re.I)
BANDS = [(0, 0.5), (0.5, 2), (2, 5), (5, 1e9)]

def ts(s):
    try: return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError): return None

def active_hours(times, spans=()):
    """sum of gaps between consecutive events, dropping gaps over GAP unless a delegate span (start, end) covers at least half of the gap (the owner waited on a delegate, not away)"""
    t = sorted(x for x in times if x is not None)
    cov = lambda a, b: sum(max(0, min(b, e) - max(a, s)) for s, e in spans)  # shortcut: overlapping spans double count; delegate calls on one branch rarely overlap
    return sum(b - a for a, b in zip(t, t[1:]) if b - a <= GAP or cov(a, b) >= (b - a) / 2) / 3600

DLOG = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "model-guard", "delegations.jsonl")

def delegate_spans():
    """{folder name: [(start, end)]} of ai-delegator calls from hooks/delegation-log.py; the log keeps the folder's last name only, matched to the branch's last part"""
    out = {}
    try:
        with open(DLOG, errors="replace") as fh:
            for l in fh:
                try: j = json.loads(l)
                except ValueError: continue
                if isinstance(j, dict) and isinstance(j.get("cwd"), str) and j["cwd"] and all(isinstance(j.get(k), (int, float)) and not isinstance(j.get(k), bool) and math.isfinite(j[k]) for k in ("time", "duration_seconds")):
                    out.setdefault(j["cwd"], []).append((j["time"] - j["duration_seconds"], j["time"]))
    except OSError: pass
    return out

def quantile(xs, q):
    xs = sorted(xs); i = q * (len(xs) - 1); lo = math.floor(i)
    return xs[lo] + (xs[min(lo + 1, len(xs) - 1)] - xs[lo]) * (i - lo)

MIN_H = 0.05           # 3 min of active time; below it a row is a bot-like or empty PR, not Feature work
NOISE = re.compile(r"^(merge|fix review|address|review|fixup|ci:|chore\(release)", re.I)

def tickets(headlines):
    """proxy for the ticket count (unknown for old Features): distinct commit subjects that are not merges or review/CI follow-ups"""
    return len({h.strip().lower() for h in headlines if not NOISE.match(h.strip())}) or 1

def vec(t, f, k): return (math.log1p(t), math.log1p(f), math.log1p(k))

BASE = False           # backtest --base: score the active time without the delegate rule

def usable(rows):
    rows = [{**r, "active_h": r.get("active_base_h", r["active_h"])} if BASE else r for r in rows]  # pick the hours first, then filter on them
    return [r for r in rows if r.get("transcript") and r["active_h"] >= MIN_H]

def wmedian(pairs):
    """weighted median of (value, weight)"""
    pairs = sorted(pairs); half = sum(w for _, w in pairs) / 2; acc = 0
    for v, w in pairs:
        acc += w
        if acc >= half: return v

def predict(rows, t, f, k, skip=None, key="active_h"):
    """kernel-weighted median active hours of the past Features, nearer in size weighing more"""
    v = vec(t, f, k)
    return wmedian([(r[key], math.exp(-sum((a - b) ** 2 for a, b in zip(vec(r["tickets"], r["files"], r["risky"]), v)) / (2 * BW ** 2)) + 1e-9)
                    for r in rows if r is not skip])

def residuals(rows, key="active_h"):
    """log(actual / predicted) for each past Feature predicted without itself"""
    return sorted(math.log(r[key] / predict(rows, r["tickets"], r["files"], r["risky"], r, key)) for r in rows)

def range_for(rows, t, f, k, res=None, key="active_h"):
    """P10/P50/P90 active hours: the kernel median times the P10/P90 of past log-ratio residuals"""
    res = res if res is not None else residuals(rows, key); m = predict(rows, t, f, k, key=key)
    return m * math.exp(quantile(res, .1)), m, m * math.exp(quantile(res, .9))

def score(train, test, key="active_h"):
    res = residuals(train, key)
    return [(r[key], *range_for(train, r["tickets"], r["files"], r["risky"], res, key)) for r in test]

def stage_rows(rows):
    """{stage: rows that have that stage's hours (at least MIN_H) as r['sh']}; each stage is fitted only from Features that recorded it"""
    out = {}
    for r in rows:
        for k, h in (r.get("stages") or {}).items():
            if isinstance(h, (int, float)) and h >= MIN_H: out.setdefault(k, []).append({**r, "sh": h})
    return out

def stage_report(rows, t=None, f=None, k=None):
    """lines for the per-stage split: a range per stage only when MIN_ROWS Features have its time, each with its own held-out accuracy"""
    out = []
    for st, rs in sorted(stage_rows(rows).items()):
        if len(rs) < MIN_ROWS: out.append(f"per-stage {st}: not enough stage history ({len(rs)} of {MIN_ROWS})"); continue
        train, test = split(rs); s = summarize(score(train, test, "sh"))
        acc = f"held-out coverage {s['cover']:.0%}, median error {s['mae']:.0%} (n={s['n']}; {'target met' if met(s) else 'TARGET MISSED'})"
        rng = "%.1f - %.1f - %.1f h; " % range_for(rs, t, f, k, key="sh") if t is not None else ""
        out.append(f"per-stage {st}: " + rng + acc)
    return out or [f"per-stage: not enough stage history (0 of {MIN_ROWS})"]

def summarize(res):
    """coverage of P10-P90 and median absolute error of P50, overall"""
    if not res: return {"n": 0, "cover": None, "mae": None}
    cover = sum(lo <= a <= hi for a, lo, _, hi in res) / len(res)
    errs = sorted(abs(m - a) / max(a, 0.05) for a, _, m, _ in res)
    return {"n": len(res), "cover": cover, "mae": errs[len(errs) // 2]}

def met(s): return s["n"] > 0 and s["cover"] >= TARGET_COVER and s["mae"] < TARGET_ERR

MIN_ROWS = 20          # below this the held-out split and the residual quantiles mean nothing

def need_rows(rows):
    if len(rows) < MIN_ROWS: raise SystemExit(f"estimate: only {len(rows)} usable Features in history (need {MIN_ROWS}); run `estimate.py history` or wait for more Features")
    return rows

def split(rows):
    rows = sorted(rows, key=lambda r: r["merged"]); n = max(1, round(len(rows) * .8))
    return rows[:n], rows[n:]

def gh(*a):
    r = subprocess.run(["gh", *a], capture_output=True, text=True, timeout=300)
    if r.returncode: raise SystemExit("estimate: gh failed: " + r.stderr.strip()[:200])
    return json.loads(r.stdout)

def transcript_events(repos):
    """{(repo, branch): [timestamps]} from every Claude transcript line that names its branch"""
    ev = {}
    for f in glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl")):
        try:
            with open(f, errors="replace") as fh:
                for l in fh:
                    if '"gitBranch"' not in l: continue
                    try: j = json.loads(l)
                    except ValueError: continue
                    if not isinstance(j, dict): continue
                    b, c, t = j.get("gitBranch"), j.get("cwd"), ts(j.get("timestamp"))
                    if not (isinstance(b, str) and isinstance(c, str) and t): continue
                    repo = next((p for p in c.split("/") if p in repos), None)
                    if repo: ev.setdefault((repo, b), []).append(t)
        except OSError: pass
    return ev

def merged_prs(repo, lo, hi, limit=12):
    """merged PRs in a date range; GitHub caps the nodes one query may touch, so a full page is halved until it fits"""
    a, b = datetime.date.fromisoformat(lo), datetime.date.fromisoformat(hi)
    try:
        prs = gh("pr", "list", "-R", repo, "--state", "merged", "--limit", str(limit), "--search", f"merged:{lo}..{hi}",
                 "--json", "number,title,createdAt,mergedAt,headRefName,changedFiles,files,commits,headRefOid")
        if len(prs) < limit or a == b: return prs  # shortcut: over 12 PRs merged in one day in one repo are cut; fine for our volume
    except SystemExit:
        if a == b: raise
    mid = a + (b - a) / 2
    return merged_prs(repo, lo, mid.isoformat()) + merged_prs(repo, (mid + datetime.timedelta(days=1)).isoformat(), hi)

def stage_marks(repo, p):
    """{stage: epoch time} of the PR's recorded steps from hooks/stage-record.py's local store, found by repo and final head SHA; {} when absent (older Features, other machines). Waived steps have no work to time."""
    db = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "model-guard", "stage-records.json")
    try:
        with open(db) as fh: rec = json.load(fh).get(f"{repo}#{p.get('headRefOid')}")
    except (OSError, ValueError, AttributeError): return {}
    if not isinstance(rec, dict): return {}
    return {k: v["time"] for k, v in rec.items() if isinstance(v, dict) and not v.get("waived") and isinstance(v.get("time"), (int, float)) and not isinstance(v["time"], bool) and math.isfinite(v["time"])}

def stage_hours(marks, times, spans=(), merged=None):
    """{stage: active hours of the work between the previous recorded step (or the first event) and this step}; steps after the merge (smoke, owner check) are skipped"""
    ts_ = [t for t in times if t]; prev = min(ts_, default=None); out = {}
    for t, k in sorted((t, k) for k, t in marks.items()):
        if merged is not None and t > merged: continue
        if prev is not None and t > prev: out[k] = active_hours([x for x in ts_ if prev <= x <= t], spans)
        prev = t
    return out

def _default_owner():
    # shortcut: uses DS_GH_OWNER, else the first dsconfig trusted_owners entry other than "anthropics", else "example-org"
    env_owner = os.environ.get("DS_GH_OWNER")
    if env_owner:
        return env_owner
    try:
        hooks_dir = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "hooks"))
        if hooks_dir not in sys.path:
            sys.path.insert(0, hooks_dir)
        import dsconfig
        for o in dsconfig.load().get("trusted_owners", ()):
            if isinstance(o, str) and o and o != "anthropics":
                return o
    except Exception:
        pass
    raise SystemExit("set DS_GH_OWNER to your GitHub owner")

def build():
    owner = _default_owner()
    repos = [r["name"] for r in gh("repo", "list", owner, "--limit", "100", "--json", "name")]
    tev = transcript_events(set(repos)); rows = []; spans = delegate_spans()
    for repo in repos:
        for p in merged_prs(f"{owner}/{repo}", "2026-01-01", datetime.date.today().isoformat()):
            r = feature_row(repo, p, tev, spans)
            if r: rows.append(r)
    return rows

def feature_row(repo, p, tev, spans=None):
    """counts and times of one merged PR, or None for release PRs and PRs with too few events"""
    head = p["headRefName"]
    if not p.get("mergedAt"): return None
    if head in ("develop", "main") or head.startswith("release/") or re.match(r"release\b", p["title"], re.I): return None
    merged, created = ts(p["mergedAt"]), ts(p["createdAt"])
    commits = [ts(c["committedDate"]) for c in p["commits"]]
    pre = [t for t in tev.get((repo, head), []) if t <= merged + 3600]
    times = [t for t in pre + commits + [created, merged] if t]
    if len(times) < 3: return None
    sp = (spans or {}).get(head.split("/")[-1], [])
    paths = [f["path"] for f in p["files"]]
    return {"repo": repo, "pr": p["number"], "merged": merged, "commits": len(commits), "tickets": tickets([c["messageHeadline"] for c in p["commits"]]),
            "files": p["changedFiles"], "risky": sum(bool(RISKY.search(x)) for x in paths) + bool(RISKY.search(p["title"])),
            "wall_h": (merged - min(times)) / 3600, "active_h": active_hours(times, sp), "active_base_h": active_hours(times), "transcript": bool(pre),
            "stages": stage_hours(stage_marks(repo, p), times, sp, merged)}

def load_history():
    try:
        with open(HIST) as fh: rows = json.load(fh)
        if isinstance(rows, list): return rows
    except (OSError, ValueError): pass
    raise SystemExit("estimate: no history; run `estimate.py history` first")

def save_history(rows):
    """atomic replace, so a concurrent estimate never reads a half-written file"""
    os.makedirs(STATE, exist_ok=True); tmp = "%s.%d.tmp" % (HIST, os.getpid())
    with open(tmp, "w") as o: json.dump(rows, o)
    os.replace(tmp, HIST)

def cmd_history():
    rows = build(); save_history(rows); print(f"{len(rows)} finished Features -> {HIST}")

def cmd_backtest():
    rows = need_rows(usable(load_history())); train, test = split(rows); res = score(train, test); s = summarize(res)
    print(f"rows used {len(rows)} (transcript-timed, active >= {MIN_H} h)")
    print(f"fit on {len(train)} older Features, held out {s['n']} newest")
    print(f"P10-P90 coverage {s['cover']:.0%} (target {TARGET_COVER:.0%}); median abs error {s['mae']:.0%} (target {TARGET_ERR:.0%})")
    for lo, hi in BANDS:
        b = summarize([x for x in res if lo <= x[0] < hi])
        if b["n"]: print(f"  {lo}-{hi if hi < 1e9 else 'inf'} h: n={b['n']} coverage {b['cover']:.0%} median error {b['mae']:.0%}")
    print("TARGET MET" if met(s) else "TARGET MISSED: do not trust these ranges as P10-P90")
    print(*stage_report(rows), sep="\n")

NEW_DUE, DAYS_DUE = 10, 30

def quality(s): return s["cover"] - s["mae"] if s["n"] else float("-inf")

def compare(old, new):
    """old vs new fit on the same held-out Features (the newest 20% of the new rows, which neither fit trains on)"""
    new_u = usable(new)
    if len(new_u) < MIN_ROWS: return {"n": 0, "cover": None, "mae": None}, {"n": 0, "cover": None, "mae": None}
    train, test = split(new_u); ids = {(r["repo"], r["pr"]) for r in test}
    o_train = [r for r in usable(old) if (r["repo"], r["pr"]) not in ids]
    return summarize(score(o_train, test)) if o_train else {"n": 0, "cover": None, "mae": None}, summarize(score(train, test))

def refit_decision(old, new, now, old_time):
    """(adopt, reason): due after 10 new Features or 30 days; adopted only when the new fit scores better held-out"""
    added = len(new) - len(old)
    if added < NEW_DUE and now - old_time < DAYS_DUE * 86400: return False, f"not due ({added} new Features, last fit {int((now - old_time) / 86400)} days ago)"
    so, sn = compare(old, new)
    fmt = lambda x: "no score" if not x["n"] else f"coverage {x['cover']:.0%}, median error {x['mae']:.0%} (n={x['n']})"
    msg = f"old fit: {fmt(so)}; new fit: {fmt(sn)}"
    return quality(sn) > quality(so), msg

def cmd_refit():
    try: old, old_time = load_history(), os.path.getmtime(HIST)
    except (OSError, SystemExit): old, old_time = [], 0
    new = build(); adopt, msg = refit_decision(old, new, time.time(), old_time)
    print(msg); print("ADOPTED new fit" if adopt else "kept old fit")
    if adopt: save_history(new)

def aidlc_path():
    git = lambda *a: subprocess.run(("git",) + a, capture_output=True, text=True, timeout=10).stdout.strip()
    top, br = git("rev-parse", "--show-toplevel"), git("symbolic-ref", "--short", "HEAD")
    if not top or not br: raise SystemExit("estimate: not on a branch in a git checkout")
    return os.path.join(top, ".aidlc", br.replace("/", "-") + ".json"), br

def update_aidlc(key, val):
    """set one key in .aidlc/<branch>.json, keeping the rest; locked and atomic like hooks/stage-record.py"""
    path, br = aidlc_path(); d = os.path.dirname(path); os.makedirs(d, exist_ok=True)
    fd = os.open(d, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            with open(path) as fh: f = json.load(fh)
        except (OSError, ValueError): f = {}
        if not isinstance(f, dict): f = {}
        f.setdefault("branch", br); f[key] = val
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with open(tmp, "w") as o: json.dump(f, o, indent=1); o.write("\n")
        os.replace(tmp, path)
    finally:
        os.close(fd)

def cmd_estimate(a):
    rows = need_rows(usable(load_history())); train, test = split(rows); ok = met(summarize(score(train, test)))
    res = residuals(rows); t, f, k = a.tickets, a.files, a.risky
    lo, mid, hi = range_for(rows, t, f, k, res)
    if not ok:  # the fit misses its own target: widen to P2-P98 and say so
        lo, hi = mid * math.exp(quantile(res, .02)), mid * math.exp(quantile(res, .98))
    note = "target met on held-out Features" if ok else "TARGET MISSED on held-out Features: range widened to P2-P98, treat as rough"
    est = {"active_h": {"p10" if ok else "p2": round(lo, 2), "p50": round(mid, 2), "p90" if ok else "p98": round(hi, 2)}, "inputs": {"tickets": t, "files": f, "risky": k},
           "fit_rows": len(rows), "note": note, "time": round(time.time())}
    wr = quantile([r["wall_h"] / r["active_h"] for r in rows], .5)  # wall-clock: active range times the usual wall/active ratio
    est["wall_h"] = {"low": round(lo * wr, 2), "p50": round(mid * wr, 2), "high": round(hi * wr, 2)}
    print(f"active hours {lo:.1f} - {mid:.1f} - {hi:.1f} (low / median / high); wall-clock {lo * wr:.1f} - {mid * wr:.1f} - {hi * wr:.1f}; {note}")
    print(*stage_report(rows, t, f, k), sep="\n")
    if a.record: update_aidlc("estimate", est)

NOT_RECORDED = "not recorded"  # never 0: a missing transcript or log is unknown, not free
def manager_tokens(repo, branch, merged=None, pattern=None):
    """Claude session tokens of one Feature branch, from usage counts only (no message text is read into the result): {fresh, cache_read, messages}, or None when no transcript names the branch. fresh = input + cache writes + output. One count per message id (a streamed message repeats its line)."""
    seen = {}
    for f in glob.glob(pattern or os.path.expanduser("~/.claude/projects/*/*.jsonl")):
        try:
            with open(f, errors="replace") as fh:
                for l in fh:
                    if '"usage"' not in l or '"gitBranch"' not in l: continue
                    try: j = json.loads(l)
                    except ValueError: continue
                    m = j.get("message") if isinstance(j, dict) else None
                    u = m.get("usage") if isinstance(m, dict) else None
                    c, t = j.get("cwd"), ts(j.get("timestamp"))
                    if not (isinstance(u, dict) and j.get("gitBranch") == branch and isinstance(c, str) and isinstance(m.get("id"), str)): continue
                    if not any(re.fullmatch(re.escape(repo) + r"(-\d+)?", x) for x in c.split("/")): continue  # a delegate worktree is named <repo>-<n>, nothing else
                    if merged and t and t > merged: continue
                    if not m["id"]: continue
                    ok = lambda k: isinstance(u.get(k), int) and not isinstance(u.get(k), bool) and u[k] >= 0
                    keys = [k for k in ("input_tokens", "cache_creation_input_tokens", "output_tokens", "cache_read_input_tokens") if ok(k)]
                    if not keys: continue  # a usage with no valid count says nothing: unknown, not 0
                    cur = seen.setdefault(m["id"], dict.fromkeys(("input_tokens", "cache_creation_input_tokens", "output_tokens", "cache_read_input_tokens"), 0))
                    for k in keys: cur[k] = max(cur[k], u[k])  # a streamed message repeats its line: keep the largest of each counter
        except OSError: pass
    if not seen: return None
    return {"fresh": sum(v["input_tokens"] + v["cache_creation_input_tokens"] + v["output_tokens"] for v in seen.values()), "cache_read": sum(v["cache_read_input_tokens"] for v in seen.values()), "messages": len(seen)}

def delegate_tokens(branch, merged=None, log=None):
    """Delegate tokens of one branch from the delegation log: {tokens, runs, runs_without_tokens}, or None when the log holds no run for it."""
    rows = []
    try:
        with open(log or DLOG, errors="replace") as fh:
            for l in fh:
                try: r = json.loads(l)
                except ValueError: continue
                if isinstance(r, dict) and r.get("branch") == branch and not (merged and isinstance(r.get("time"), (int, float)) and r["time"] > merged): rows.append(r)
    except OSError: return None
    if not rows: return None
    tok = [r["tokens"] for r in rows if isinstance(r.get("tokens"), int) and not isinstance(r["tokens"], bool) and r["tokens"] >= 0]
    return {"tokens": sum(tok) if tok else None, "runs": len(rows), "runs_without_tokens": len(rows) - len(tok)}  # no run with a count: unknown (None), not 0

def cmd_actual(a):
    """record the merged PR's real wall and active hours next to the estimate, in the current branch's .aidlc record"""
    owner_repo = a.repo or gh("repo", "view", "--json", "nameWithOwner")["nameWithOwner"]
    repo = owner_repo.split("/")[-1]
    p = gh("pr", "view", a.pr, "-R", owner_repo, "--json", "number,title,createdAt,mergedAt,headRefName,changedFiles,files,commits,headRefOid")
    r = feature_row(repo, p, transcript_events({repo}), delegate_spans())
    if not r: raise SystemExit("estimate: PR is not a merged Feature")
    if aidlc_path()[1] != p["headRefName"]: raise SystemExit(f"estimate: run this on the PR's branch ({p['headRefName']}), not {aidlc_path()[1]}")
    mt, dt = manager_tokens(repo, p["headRefName"], ts(p.get("mergedAt"))), delegate_tokens(p["headRefName"], ts(p.get("mergedAt")))
    tokens = {"manager": mt or NOT_RECORDED, "delegates": dt or NOT_RECORDED}  # a delegates dict whose tokens is null = runs seen, no count  # tokens only, no dollar figure: the plans are subscriptions
    update_aidlc("actual", {"pr": r["pr"], "wall_h": round(r["wall_h"], 2), "active_h": round(r["active_h"], 2), "tokens": tokens})
    print(f"actual: wall {r['wall_h']:.1f} h, active {r['active_h']:.1f} h; tokens: manager {(str(mt['fresh']) + ' fresh + ' + str(mt['cache_read']) + ' cache-read') if mt else NOT_RECORDED}, delegates {dt['tokens'] if dt and dt['tokens'] is not None else NOT_RECORDED}" + (f" ({dt['runs_without_tokens']} of {dt['runs']} runs had no token count)" if dt and dt["runs_without_tokens"] else ""))

if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(prog="estimate", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("history"); sub.add_parser("refit"); sub.add_parser("backtest").add_argument("--base", action="store_true", help="without the delegate-time rule")
    e = sub.add_parser("estimate"); [e.add_argument("--" + n, type=int, required=True) for n in ("tickets", "files", "risky")]; e.add_argument("--record", action="store_true")
    ac = sub.add_parser("actual"); ac.add_argument("pr"); ac.add_argument("-R", "--repo")
    a = p.parse_args()
    {"history": cmd_history, "backtest": lambda: (globals().update(BASE=a.base), cmd_backtest()), "refit": cmd_refit}.get(a.cmd, lambda: {"estimate": cmd_estimate, "actual": cmd_actual}[a.cmd](a))()
