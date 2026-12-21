#!/usr/bin/env python3
"""model_policy: classify new live model ids against the `families` table in pins.json and act per tier (issue 136).
Usage: model_policy.py PINS STAMP LIVE_JSON [MODELS_MD [REPORT_DIR]]   (LIVE_JSON = {"agy": [...], "codex": [...]})
- newer version of a known frontier/weaker family: add with the SAME lists as its older version (ask-first stays ask-first, never `allowed` if the family is ask_first)
- newer version of a known mid family: same, and the family's `current` moves to it
- no family reference: change nothing, write a report file for the owner; the id stays in the stamp's `new` (model-guard blocks until --ack)
- a family member whose newer sibling is live and which is no longer live itself: removed (the maker retired it)
- `decide` (issue 166): an id with no version number (or any unknown name) gets ONE check of the maker's own official docs (hosts in `official_docs`, never blogs or news); then
  model_policy.py decide PINS --provider agy|codex|claude --tier mid|frontier|weaker --source URL [--models-md MD] NEW[=OLD] ...
  mid: each NEW copies the lists of the id OLD it replaces and the family's `current` moves; frontier: ask-first and not adopted; weaker: not adopted. A source off the official hosts is refused.
"""
import json, os, re, sys, time
from urllib.parse import urlparse

LISTS = ("allowed", "ask_owner_first", "banned", "known_not_adopted")

def write_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh: fh.write(text); fh.flush(); os.fsync(fh.fileno())
    os.replace(tmp, path)

def ids_in(pins, lists=LISTS):
    out = set()
    for k in lists:
        v = pins.get(k, [])
        out |= set(sum(v.values(), [])) if isinstance(v, dict) else set(v)
    return out

def parse(pins, mid):
    """-> (family, key, version tuple) or None. key = id with the version replaced, so effort/suffix variants stay apart."""
    for fam, f in pins.get("families", {}).items():
        m = re.fullmatch(f["match"], mid)
        if m:
            return fam, mid[:m.start("v")] + "{v}" + mid[m.end("v"):], tuple(int(x) for x in re.split(r"[.-]", m.group("v")))
    return None

def add_like(pins, new, ref, ask_first):
    for k in LISTS:
        if k == "allowed":
            for prov, ids in pins[k].items():
                if ref in ids and not ask_first and new not in ids: ids.append(new)
        elif ref in pins.get(k, []) and new not in pins[k]: pins[k].append(new)

def sync_current(pins, models_md):  # keep the machine-read defaults line equal to `current` (issue 142)
    txt = open(models_md, encoding="utf-8").read()
    cur = " ".join(f"{k}={f['current']}" for k, f in pins["families"].items() if f["tier"] == "mid" and f.get("current"))
    new_txt = re.sub(r"(?m)^(Current by family [^\n]*?\): ).*$", lambda m: m.group(1) + cur, txt)
    if new_txt != txt: write_atomic(models_md, new_txt)

def host_ok(pins, provider, url):
    if "\\" in url: return False  # parsers disagree about a backslash in the authority
    p = urlparse(url)
    h = (p.hostname or "").lower()
    return p.scheme == "https" and "@" not in p.netloc and any(h == d or h.endswith("." + d) for d in pins.get("official_docs", {}).get(provider, []))

def decide(pins, provider, tier, source, items, models_md=None):
    """Apply the owner's answer for ids with no family reference (issue 166). items: ["NEW"] or ["NEW=OLD"]. Raises ValueError and changes nothing if the call is not allowed."""
    if tier not in ("mid", "frontier", "weaker"): raise ValueError("tier must be mid, frontier or weaker")
    if not host_ok(pins, provider, source): raise ValueError(f"source {source!r} is not on the maker's official docs {pins.get('official_docs', {}).get(provider, [])}: no blogs, no news")
    pairs = [(i.split("=", 1) + [None])[:2] for i in items]
    known = ids_in(pins)
    for new, old in pairs:
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", new): raise ValueError(f"{new!r} is not a model id")
        if new in known: raise ValueError(f"{new} is already in pins.json")
        if tier == "mid" and (not old or old not in known): raise ValueError(f"mid needs NEW=OLD with OLD already pinned (got {new}={old})")
    fam = None
    if tier == "mid":
        fams = [k for k, f in pins["families"].items() if f["tier"] == "mid" and f.get("current") in {o for _, o in pairs} and f["current"] in pins["allowed"].get(provider, [])]
        if len(fams) != 1: raise ValueError("mid: exactly one pair must replace the current id of one mid family of this provider")
        fam = fams[0]; cur = pins["families"][fam]["current"]; fpre = re.sub(r"-(?:low|medium|high|xhigh)$", "", cur)
        for new, old in pairs:  # OLD is the current id itself or one of its effort variants, nothing else
            if not (old == cur or re.fullmatch(re.escape(fpre) + r"-(?:low|medium|high|xhigh)", old)): raise ValueError(f"{old} is not part of the family of {cur}: one family per call")
    for new, old in pairs:
        if tier == "mid": add_like(pins, new, old, False)
        else:
            for k in ("known_not_adopted",) + (("ask_owner_first",) if tier == "frontier" else ()):
                pins.setdefault(k, []); (pins[k].append(new) if new not in pins[k] else None)
    if fam: pins["families"][fam]["current"] = next(n for n, o in pairs if o == pins["families"][fam]["current"])
    pins.setdefault("decisions", []).append({"date": time.strftime("%Y-%m-%d"), "provider": provider, "tier": tier, "ids": [n for n, _ in pairs], "source": source})
    if models_md and os.path.exists(models_md):
        with open(models_md, "a", encoding="utf-8") as fh:
            fh.write(f"- {time.strftime('%Y-%m-%d')}: {', '.join('`'+n+'`' for n, _ in pairs)} ({tier}, no version number) decided from the maker's official docs: {source}" + ("; the tier now uses it" if fam else "; not used until the owner approves it") + "\n")
        if fam: sync_current(pins, models_md)
    return fam

def newest_unknown(ids, known):
    """Ids with no family reference: of a name that ends in a version (claude-fable-5-2), report only the newest one, and none at or below a pinned one."""
    vkey = lambda m: tuple(int(x) for x in re.split(r"[.-]", re.search(r"(\d+(?:[.-]\d+)*)$", m).group(1)))
    base = lambda m: re.sub(r"-?\d+(?:[.-]\d+)*$", "", m)
    top = {}
    for m in set(ids) | set(known):
        if re.search(r"-\d+(?:[.-]\d+)*$", m): top[base(m)] = max(top.get(base(m), vkey(m)), vkey(m))
    return [m for m in ids if not re.search(r"-\d+(?:[.-]\d+)*$", m) or vkey(m) == top[base(m)] and m not in known]

CLAUDE_ROW = re.compile(r"(?m)^\| \[Claude [^\]]+\]\(https://(?:[a-z0-9-]+\.)*claude\.com/docs/en/models/([a-z0-9-]+)/overview\)")
def claude_ids(md):
    """Live Claude ids from Anthropic's models page ('All models' table): a row with a model-page link is available, a retired row has none."""
    sec = re.search(r"(?ms)^## All models\n(.*?)(?=^## |\Z)", md)
    return sorted({"claude-" + s for s in CLAUDE_ROW.findall(sec.group(1))}) if sec else []

def apply(pins, live, models_md=None, report_dir=None):
    known = ids_in(pins)
    flat = sorted({m for v in live.values() for m in v if m})
    log, new_unref = [], []
    todo = []
    seen = {}  # family -> newest version already pinned (any effort variant): older or equal ids are not new
    for k in known:
        q = parse(pins, k)
        if q: seen[q[0]] = max(seen.get(q[0], q[2]), q[2])
    for m in flat:
        if m in known: continue
        p = parse(pins, m)
        if p and (p[2] < seen.get(p[0], ()) or p[2] == seen.get(p[0]) and not re.search(r"-(?:low|medium|high|xhigh)$", m)): continue  # an unpinned effort variant of a pinned version is still reported
        (todo.append((p[0], p[2], m)) if p else new_unref.append(m))
    for fam, ver, m in sorted(todo):  # oldest first so a chain of versions resolves
        _, key, _ = parse(pins, m)
        f = pins["families"][fam]
        refs = sorted((parse(pins, k)[2], k) for k in ids_in(pins) if (parse(pins, k) or (0, 0, 0))[:2] == (fam, key) and parse(pins, k)[2] < ver)
        if not refs and f.get("ask_first"):  # ask-first never lands in `allowed`, so any older member (e.g. an effort variant) is a safe reference
            refs = sorted((parse(pins, k)[2], k) for k in ids_in(pins) if (parse(pins, k) or (0, 0, 0))[0] == fam and parse(pins, k)[2] < ver)
        if not refs: new_unref.append(m); continue
        add_like(pins, m, refs[-1][1], f.get("ask_first", False))
        cur = parse(pins, f.get("current", ""))
        if f["tier"] == "mid" and any(m in v for v in pins["allowed"].values()) and (not cur or cur[:2] == (fam, key)): f["current"] = m  # only an allowed id of the same shape as `current` moves the tier (not an effort variant)
        log.append((fam, f["tier"] if f["tier"] != "mid" or f.get("current") == m else "mid-variant", m, refs[-1][1]))
    new_unref = newest_unknown(new_unref, known)
    liveset = set(flat)
    for k in ("allowed", "ask_owner_first", "known_not_adopted"):  # retired: not live, newer sibling live
        for old in sorted(ids_in(pins, (k,)) - liveset):
            p = parse(pins, old)
            if p and any((q := parse(pins, l)) and q[:2] == p[:2] and q[2] > p[2] for l in liveset):
                for prov in (pins[k] if k == "allowed" else {"": pins[k]}).values():
                    if old in prov: prov.remove(old)
                if (p[0], "retired", old, None) not in log: log.append((p[0], "retired", old, None))
    if models_md and os.path.exists(models_md) and log:
        with open(models_md, "a", encoding="utf-8") as fh:
            if "## Auto-updated by check-models.sh" not in open(models_md, encoding="utf-8").read(): fh.write("\n## Auto-updated by check-models.sh (model policy, issue 136)\n")
            for fam, tier, m, ref in log:
                fh.write(f"- {time.strftime('%Y-%m-%d')}: `{m}` " + (f"retired by the maker, removed from pins" if tier == "retired" else f"({tier}, family `{fam}`) added with the same configuration as `{ref}`" + ("; the tier now uses it (`current`)" if tier == "mid" else "")) + "\n")
    if models_md and os.path.exists(models_md) and log: sync_current(pins, models_md)
    reports = []
    for m in new_unref:
        if report_dir:
            os.makedirs(report_dir, exist_ok=True)
            path = os.path.join(report_dir, re.sub(r"[^A-Za-z0-9._-]", "_", m) + ".md")
            with open(path, "w", encoding="utf-8") as fh:
                prov = "agy" if m in live.get("agy", []) else "codex" if m in live.get("codex", []) else "claude"
                hosts = ", ".join(pins.get("official_docs", {}).get(prov, [])) or "(none configured)"
                fh.write(f"# New model with no family reference: {m}\n\nNOT TESTED, nothing changed in pins.json or models.md. Next: ONE fast check of the maker's own official docs, then decide.\n\n"
                         f"- Check: one search limited to these hosts only ({hosts}); never blogs or news. Look for: what the model is, its tier (frontier / mid / weaker), and which model it replaces.\n"
                         "- Same family, newer mid-tier model: `model_policy.py decide PINS --provider " + prov + " --tier mid --source <docs URL> " + m + "=<older id it replaces>` (the default moves).\n"
                         "- New frontier model: `decide --tier frontier` adds it as ask-first and not adopted; do not use it without the owner's yes. Weaker: `--tier weaker`.\n"
                         "- The official docs do not settle it: change nothing and ask the owner one question.\n")
            reports.append(path)
    return log, new_unref, reports

if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "claude-ids":  # stdin: the models page as markdown
    print("\n".join(claude_ids(sys.stdin.read())))
elif __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "decide":
    import argparse
    ap = argparse.ArgumentParser(prog="model_policy.py decide"); ap.add_argument("_"); ap.add_argument("pins"); ap.add_argument("--provider", required=True, choices=["agy", "codex", "claude"])
    ap.add_argument("--tier", required=True); ap.add_argument("--source", required=True); ap.add_argument("--models-md"); ap.add_argument("ids", nargs="+")
    a = ap.parse_args(); pins = json.load(open(a.pins))
    try: fam = decide(pins, a.provider, a.tier, a.source, a.ids, a.models_md)
    except ValueError as e: print("REFUSED:", e); sys.exit(2)
    write_atomic(a.pins, json.dumps(pins, indent=2) + "\n"); print("decided", a.tier, a.ids, ("family " + fam + " moved") if fam else "not used until the owner approves"); print("Run check-models.sh to refresh the stamp.")
elif __name__ == "__main__":
    pins_path, stamp, live_json = sys.argv[1:4]
    models_md = sys.argv[4] if len(sys.argv) > 4 else None
    report_dir = sys.argv[5] if len(sys.argv) > 5 else None
    pins = json.load(open(pins_path)); live = json.loads(live_json)
    log, new, reports = apply(pins, live, models_md, report_dir)
    if log: write_atomic(pins_path, json.dumps(pins, indent=2) + "\n")
    flat = [m for v in live.values() for m in v if m]
    write_atomic(stamp, json.dumps({"time": time.time(), "live_count": len(flat), "new": sorted(new)}))
    print(f"live models: {len(flat)}; NEW with no reference: {sorted(new) if new else 'none'}")
    for fam, tier, m, ref in log:
        print(f"POLICY: {m} {'retired, removed' if tier == 'retired' else f'added like {ref} ({tier})'}")
    for r in reports: print("REPORT for the owner (nothing changed, not tested):", r)
    if new: print("NO FAMILY REFERENCE for the ids above: do the one official-docs check in the report (decide), or ask the owner if the docs do not settle it; then --ack <id>.")
