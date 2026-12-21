#!/usr/bin/env python3
"""qa-setup: QA kit level 0 for a project checkout.
  qa-setup.py init  [--dir .]                  copy the templates into the project (never overwrites a file)
  qa-setup.py check [--dir .] [<base-url>]     level-0 conformance: files present and valid, smoke script committed, credentials not in the repo
Paths default to docs/QA_GUIDELINES.md, qa-surfaces.json, smoke/smoke.mjs; override with --guidelines/--surfaces/--smoke (match the project's qa block).
Exit 0 only when every level-0 line passes. <base-url> is accepted for the level 1+ checks (test routes) that do not exist yet; level 0 never calls it."""
import argparse, json, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SURFACES = ("web", "api", "worker", "mail", "job", "cli")
CHAPTERS = ("Environment", "Identity", "State", "Surfaces", "Side effects and outward channels", "Outside systems", "Smoke journeys", "History")
CRED = re.compile(r"""(password|passwd|secret|token|api[_-]?key)["']?\s*[:=]\s*["'][^"'\s$]{6,}["']""", re.I)

def git(top, *a):
    r = subprocess.run(("git",) + a, capture_output=True, text=True, errors="replace", cwd=top, timeout=60)
    return r.returncode, r.stdout

def init(a):
    top = os.path.abspath(a.dir); made = []
    for src, dst in ((os.path.join(HERE, "templates", "QA_GUIDELINES.md"), a.guidelines), (os.path.join(HERE, "templates", "qa-surfaces.json"), a.surfaces), (os.path.join(HERE, "templates", "smoke", "smoke.mjs"), a.smoke)):
        t = os.path.join(top, dst)
        if os.path.exists(t): print("kept (exists):", dst); continue
        os.makedirs(os.path.dirname(t) or top, exist_ok=True); shutil.copyfile(src, t); made.append(dst); print("created:", dst)
    gi = os.path.join(top, ".gitignore"); have = open(gi).read() if os.path.exists(gi) else ""
    add = [l for l in ("smoke-result.json",) if l not in have.split()]
    if add: open(gi, "a").write(("" if have.endswith("\n") or not have else "\n") + "\n".join(add) + "\n"); print("gitignore +", ", ".join(add))
    print("next: fill every TODO, commit, then run: qa-setup.py check"); return 0

def check(a):
    top = os.path.abspath(a.dir); res = []
    ok = lambda name, good, why="": res.append((name, bool(good), why))
    rc, tracked = git(top, "ls-tree", "-r", "-z", "--name-only", "HEAD")  # the committed tree: staged or working-tree changes prove nothing
    if rc: print("qa-setup: not a git checkout with a commit:", top); return 2
    blob = lambda f: git(top, "show", "HEAD:" + f)[1]
    files = [f for f in tracked.split("\0") if f]
    if a.guidelines not in files: ok("guidelines file", False, a.guidelines + " missing or not committed (run init, then commit)")
    else:
        t = blob(a.guidelines)
        miss = [c for c in CHAPTERS if not re.search(r"^## \d+\. " + re.escape(c) + r"\s*$", t, re.M)]
        secs = re.split(r"^## ", t, flags=re.M)[1:]
        noverify = [s.splitlines()[0] for s in secs if not re.search(r"\*\*Verify\*\*\s*\n+```[^\n]*\n(?:(?!```).)*\S(?:(?!```).)*```", s, re.S)]
        ok("guidelines chapters", not miss, "missing: " + ", ".join(miss))
        ok("every chapter ends in a Verify block of commands", not noverify, "no Verify block: " + "; ".join(noverify))
        ok("no TODO left in the guidelines", "TODO" not in t, "%d TODO line(s) left" % t.count("TODO"))
    try: m = json.loads(blob(a.surfaces))["paths"]; assert isinstance(m, dict) and m
    except Exception: m = None; ok("surface map valid", False, a.surfaces + " missing, not committed, or has no paths object")
    if m is not None:
        badv = [k for k, v in m.items() if not (isinstance(v, list) and v and all(x in SURFACES for x in v))]
        ok("surface map valid", not badv, "bad surfaces for: " + ", ".join(badv) + " (use " + "/".join(SURFACES) + ")")
        cov = lambda f: any(f == k or (k.endswith("/") and f.startswith(k)) for k in m)
        top_missing = sorted({f.split("/")[0] + ("/" if "/" in f else "") for f in files if not cov(f) and f != a.surfaces and not f.startswith(".")})
        ok("surface map covers every tracked top-level path", not top_missing, "not covered: " + ", ".join(top_missing[:8]))
    ok("smoke script committed", a.smoke in files, a.smoke + " is not committed (commit it; it must not be gitignored)")
    # Credentials come from the secrets manager through `doppler run` into process.env; no env file exists for them (factory rule, owner 2026-12-13).
    envfiles = [f for f in files if re.search(r"(^|/)\.env\.smoke", f)]
    ok("credentials only from the process env (no smoke env file; heuristic: the script names none)", not envfiles and a.smoke in files and not re.search(r"""["'/]\.env(\.|["'])|dotenv|loadEnvFile|--env-file""", blob(a.smoke)), "tracked smoke env file or the smoke script mentions an env file: " + ", ".join(envfiles or [a.smoke]))
    leaks = []
    for f in files:
        if re.search(r"(^|/)\.env(\.|$)", f) and not f.endswith((".example", ".sample")): leaks.append(f)
        elif f == a.smoke or f.startswith("smoke/"):
            for n, l in enumerate(blob(f).splitlines(), 1):
                if CRED.search(l): leaks.append("%s:%d" % (f, n))
    ok("no credentials in tracked env or smoke files", not leaks, "look at: " + ", ".join(leaks[:6]))
    for n, good, why in res: print(("PASS " if good else "FAIL ") + n + ("" if good else ": " + why))
    bad = [n for n, good, _ in res if not good]
    print("level 0: " + ("PASS" if not bad else "FAIL (%d)" % len(bad)) + ("  [base-url not used at level 0]" if a.base_url else ""))
    return 1 if bad else 0

def main(argv):
    p = argparse.ArgumentParser(prog="qa-setup"); sub = p.add_subparsers(dest="cmd", required=True)
    for n in ("init", "check"):
        s = sub.add_parser(n); s.add_argument("--dir", default="."); s.add_argument("--guidelines", default="docs/QA_GUIDELINES.md"); s.add_argument("--surfaces", default="qa-surfaces.json"); s.add_argument("--smoke", default="smoke/smoke.mjs")
    sub.choices["check"].add_argument("base_url", nargs="?")
    a = p.parse_args(argv)
    for k in (a.guidelines, a.surfaces, a.smoke):
        if os.path.isabs(k) or ".." in k.split("/"): print("qa-setup: paths must be repo-relative"); return 2
    return init(a) if a.cmd == "init" else check(a)

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
