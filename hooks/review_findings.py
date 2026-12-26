#!/usr/bin/env python3
"""review_findings
PLAIN GOAL: Keep a local record of what each review round found and what became of it, so a reviewer's hit rate and the rounds per PR can be counted instead of read by hand.
Used by hooks/stage-record.py (`review-findings`, `review-outcome`, and `record review`). Log: ~/.local/state/model-guard/review-findings.jsonl (mode 0600, local only, never in the repo or the public export).
Stored per round: repo, pr, branch (the same key as `branch` in delegations.jsonl), head sha, round number, reviewer, verdict, severity counts. Stored per finding: severity, file path, axis (standards|spec), outcome, class. NEVER the finding text, a code line or a line number: the reviewer's output can quote code and secrets (R8).
outcome is set later by the manager: fixed, declined, follow-up or false. class is a short slug the manager chooses (a-z, 0-9, dash, 40 chars), never free text.
"""
import fcntl, hashlib, json, os, re, tempfile, time

LOG = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "model-guard", "review-findings.jsonl")
SEV = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
OUTCOMES = ("fixed", "declined", "follow-up", "false")
_COUNTS = re.compile(r"(\d+) CRITICAL, (\d+) HIGH, (\d+) MEDIUM, (\d+) LOW")
_FIND = re.compile(r"\s*(?:[-*]\s+|\d+[.)]\s+)?\**(CRITICAL|HIGH|MEDIUM|LOW)\**\s+[`\[*]*([A-Za-z0-9_.][\w./+-]{0,199}):\d+")  # a plain repo path only: anything else is not read, the summary check then logs nothing
_VERDICT = re.compile(r"[\W_]*(PASS|FAIL)(?:-with-notes)?[\W_]*")

def parse(txt):
    """-> (counts dict or None, findings [(severity, path, axis)], verdict). Findings stop at '## Declined to judge'."""
    lines = [l for l in txt.splitlines() if l.strip()]
    counts = None
    for l in lines[:3]:
        m = _COUNTS.fullmatch(l.strip())
        if m: counts = dict(zip(SEV, map(int, m.groups()))); break
        if l.strip() == "No findings": counts = dict.fromkeys(SEV, 0); break
    v = _VERDICT.fullmatch(lines[-1]) if lines else None
    axis, out, fence = "none", [], False
    for l in lines:
        h = l.strip().lower()
        if h.startswith("```"): fence = not fence; continue
        if fence: continue  # quoted code or examples are never findings
        if h.startswith("## declined"): break
        if h.startswith("## standards"): axis = "standards"
        elif h.startswith("## spec"): axis = "spec"
        m = _FIND.match(l)
        if m and ".." not in m.group(2).split("/"): out.append((m.group(1), m.group(2), axis))
    return counts, out, (v.group(1) if v else "none")

def _rows():
    try:
        with open(LOG, encoding="utf-8") as f: rows = [json.loads(l) for l in f if l.strip()]
    except FileNotFoundError: return []  # any other read error aborts the rewrite: never start from [] over a log that exists
    if not all(isinstance(r, dict) for r in rows): raise ValueError("review-findings.jsonl holds a line that is not an object")
    return rows

def _write(rows):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(LOG), prefix=".review-findings-")  # mkstemp: 0600, never a followed symlink
    try:
        with os.fdopen(fd, "w") as f:
            for r in rows: f.write(json.dumps(r) + "\n")
            f.flush(); os.fsync(f.fileno())
        os.replace(tmp, LOG)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise

def _locked(fn):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        return fn()

def ingest(repo, pr, branch, sha, reviewer, txt, tier=None):
    """Log one review round (tier: small, default or full, or None when the manager did not say; see hooks/review_tier.py). Returns (message, ok). Same evidence on the same head is logged once; a different output on the same head is a new round (a rerun is allowed to be seen, not hidden)."""
    counts, found, verdict = parse(txt)
    if counts is None: return "no summary line ('<n> CRITICAL, <n> HIGH, <n> MEDIUM, <n> LOW' or 'No findings') in the first lines; nothing logged", False
    got = dict.fromkeys(SEV, 0)
    for s, _, _ in found: got[s] += 1
    if got != counts: return "the summary line says %s but %s finding lines were read; nothing logged" % (counts, got), False
    ev = hashlib.sha256(txt.encode("utf-8", "replace")).hexdigest()[:16]
    def go():
        rows = _rows()
        rnds = [r for r in rows if r.get("kind") == "round" and r.get("repo") == repo and r.get("pr") == pr]
        if any(r.get("ev") == ev and r.get("sha") == sha for r in rnds): return "round already logged", True
        n = len(rnds) + 1
        t = time.time()
        rows.append({"kind": "round", "repo": repo, "pr": pr, "branch": branch, "sha": sha, "round": n, "reviewer": reviewer, "verdict": verdict, "counts": counts, "tier": tier if tier in ("small", "default", "full") else None, "ev": ev, "time": t})
        for i, (s, p, a) in enumerate(found, 1):
            rows.append({"kind": "finding", "id": "r%d.%d" % (n, i), "repo": repo, "pr": pr, "branch": branch, "sha": sha, "round": n, "reviewer": reviewer, "severity": s, "path": p, "axis": a, "outcome": None, "class": None, "time": t})
        _write(rows)
        return "logged round %d: %d finding(s)%s" % (n, len(found), "".join("; r%d.%d %s %s" % (n, i, s, p) for i, (s, p, _) in enumerate(found, 1))), True
    return _locked(go)

def set_outcome(repo, pr, fid, outcome, cls=None):
    if outcome not in OUTCOMES: return "outcome must be one of " + ", ".join(OUTCOMES), False
    if cls is not None and not re.fullmatch(r"[a-z0-9-]{1,40}", cls): return "class must be a slug: a-z, 0-9 and dashes, up to 40 characters", False
    def go():
        rows = _rows(); hit = [r for r in rows if r.get("kind") == "finding" and r.get("repo") == repo and r.get("pr") == pr and r.get("id") == fid]
        if not hit: return "no finding %s logged for %s#%s" % (fid, repo, pr), False
        hit[0]["outcome"] = outcome
        if cls is not None: hit[0]["class"] = cls
        _write(rows)
        return "finding %s: %s" % (fid, outcome), True
    return _locked(go)
