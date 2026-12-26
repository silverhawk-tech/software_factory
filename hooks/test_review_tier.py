#!/usr/bin/env python3
"""Self-check for review_tier (R10 trial #215 step 4). Run: python3 hooks/test_review_tier.py"""
import testtmp  # first: a private temp root, removed on exit
import os, re, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import review_tier as rt

failed = 0
def check(name, got, want):
    global failed
    failed += got != want
    print("PASS" if got == want else "FAIL", name, "expected", want, "got", got)
def t(files): return rt.tier(files)[0]

# the table: a hook, an auth change and a migration come out full; a small change with a test comes out small
check("a hook diff is full", t([("hooks/guard-bypass.py", 3, 1), ("hooks/test_guard_bypass.py", 5, 0)]), "full")
check("guard-small is full", t([("hooks/guard-small.py", 1, 1), ("hooks/test_guard_small.py", 2, 0)]), "full")
check("an auth diff is full", t([("src/auth/login.py", 4, 2), ("tests/test_login.py", 6, 0)]), "full")
check("a file named like auth is full", t([("app/oauth_token.py", 4, 2), ("tests/test_x.py", 6, 0)]), "full")
check("a migration is full", t([("db/migrations/0042_add_col.sql", 8, 0), ("tests/test_m.py", 4, 0)]), "full")
check("settings json is full", t([("station/claude/settings.json", 1, 1)]), "full")
check("a skill file is full", t([("skills/review/SKILL.md", 3, 1)]), "full")
check("a workflow file is full", t([(".github/workflows/ci.yml", 2, 2), ("tests/test_a.py", 1, 0)]), "full")
check("a 10 line code change with a test is small", t([("src/util.py", 6, 4), ("tests/test_util.py", 8, 0)]), "small")
check("a docs-only diff is small", t([("docs/baseline.md", 36, 0), ("README.md", 1, 1)]), "small")
check("39 code lines in all (tests count) is small", t([("src/a.py", 20, 14), ("tests/test_a.py", 5, 0)]), "small")
check("40 code lines is default (the limit is exclusive)", t([("src/a.py", 20, 20), ("tests/test_a.py", 0, 0)]), "default")
check("tests count as code lines too", t([("src/a.py", 20, 0), ("tests/test_a.py", 20, 0)]), "default")
check("code with no test file is default", t([("src/a.py", 3, 1)]), "default")
check("no diff is default", t([]), "default")
# the failing run of the plan: a small diff that also touches hooks/ must raise to full
check("a small diff that also touches hooks/ is full", t([("src/a.py", 2, 0), ("tests/test_a.py", 2, 0), ("hooks/x.py", 1, 0)]), "full")
check("a small diff that also touches skills/ is full", t([("src/a.py", 2, 0), ("tests/test_a.py", 2, 0), ("skills/x/helper.py", 1, 0)]), "full")
# raise-only: adding a file to a diff never lowers its tier
base = [("src/a.py", 30, 30), ("tests/test_a.py", 1, 0)]
for extra in [("docs/n.md", 1, 0), ("tests/test_b.py", 1, 0), ("README.md", 1, 0)]:
    check("adding %s never lowers default" % extra[0], rt.RANK[t(base + [extra])] >= rt.RANK[t(base)], True)
check("a risky file stays full when more small files join", t([("hooks/a.py", 1, 0)] + [("src/f%d.py" % i, 1, 0) for i in range(3)] + [("tests/test_f.py", 1, 0)]), "full")
check("the reason names the risky path", "hooks/a.py" in rt.tier([("hooks/a.py", 1, 0)])[1], True)

# review round 1 (Gemini): case, extensions, standing orders, binary, what counts as a doc or a test
T = ("tests/test_a.py", 5, 0)
for p in ["Hooks/guard.py", "src/AuthService.ts", "src/TokenManager.py", "Settings.json", "db/Migrations/001.sql", "src/auth_form.tsx", "src/token.mjs", "src/auth_login.jsx", "AGENTS.md", "sub/CLAUDE.md", "GEMINI.md"]:
    check("risky regardless of case or extension: " + p, t([(p, 2, 0), T]), "full")
check("a binary file of unknown size next to a test is default, not small", t([("dist/module.wasm", None, None), ("tests/test_m.py", 1, 0)]), "default")
check("a binary doc image is still a doc", t([("docs/shot.png", None, None)]), "small")
for p, n in [("src/sources.py", 120), ("app/sources/loader.ts", 100), ("src/changelog_gen.py", 60), ("src/readme_parser.js", 50), ("docs/conf.py", 100), ("docs/build.sh", 60)]:
    check("code that only looks like a doc counts as code: " + p, t([(p, n, 0), T]), "default")
check("code plus a markdown file named like a test has no test", t([("src/a.py", 20, 0), ("docs/test_plan.md", 1, 0)]), "default")
check("code plus tests/README.md has no test", t([("src/a.py", 20, 0), ("tests/README.md", 1, 0)]), "default")
check("a bare README is a doc", t([("README.md", 30, 30)]), "small")
check("a README.rst and a CHANGELOG are docs", t([("README.rst", 30, 30), ("CHANGELOG", 40, 0)]), "small")

# one path list: the governance regex is the one sdlc-judge.py uses for R31
src = open(os.path.join(HERE, "sdlc-judge.py")).read()
check("GOVERNANCE equals the regex in sdlc-judge.py _profile()", ('re.search(r"%s", x) for x in fs' % rt.GOVERNANCE) in src, True)
# every path the judge calls governance is full here
for p in ["hooks/a.py", "skills/q/SKILL.md", "mods/m/x.json", "db/migration/1.sql", "x/auth/y.py", "settings.json", "a/settings.local.json"]:
    check("judge governance path is full: " + p, t([(p, 1, 0), ("tests/test_a.py", 1, 0)]), "full")

# the command, on a real throwaway repo
def git(*a, cwd): return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True)
with tempfile.TemporaryDirectory() as d:
    git("init", "-q", "-b", "main", cwd=d); git("config", "user.email", "t@t", cwd=d); git("config", "user.name", "t", cwd=d)
    os.makedirs(os.path.join(d, "src")); os.makedirs(os.path.join(d, "tests"))
    open(os.path.join(d, "src/a.py"), "w").write("x = 1\n"); git("add", "-A", cwd=d); git("commit", "-qm", "base", cwd=d)
    git("checkout", "-qb", "feat", cwd=d)
    open(os.path.join(d, "src/a.py"), "w").write("x = 2\ny = 3\n"); open(os.path.join(d, "tests/test_a.py"), "w").write("assert 1\n")
    git("add", "-A", cwd=d); git("commit", "-qm", "small", cwd=d)
    run = lambda *a: subprocess.run([sys.executable, os.path.join(HERE, "review_tier.py"), *a], cwd=d, capture_output=True, text=True)
    p = run("main"); check("the command says small for a small diff", (p.returncode, p.stdout.split()[0]), (0, "tier=small"))
    os.makedirs(os.path.join(d, "hooks")); open(os.path.join(d, "hooks/g.py"), "w").write("pass\n"); git("add", "-A", cwd=d); git("commit", "-qm", "hook", cwd=d)
    p = run("main"); check("the command says full once a hook file joins", p.stdout.split()[0], "tier=full")
    # a rename into hooks/, a non-ASCII path, and a binary file, through real git
    git("checkout", "-q", "main", cwd=d); git("checkout", "-qb", "feat2", cwd=d)
    os.makedirs(os.path.join(d, "hooks")); open(os.path.join(d, "src/b.py"), "w").write("".join("x%d = %d\n" % (i, i) for i in range(8)))
    git("add", "-A", cwd=d); git("commit", "-qm", "b", cwd=d); git("checkout", "-q", "main", cwd=d); git("merge", "-q", "--ff-only", "feat2", cwd=d)
    git("checkout", "-qb", "feat3", cwd=d)
    os.makedirs(os.path.join(d, "tests"), exist_ok=True)
    git("mv", "src/b.py", "hooks/b.py", cwd=d)  # a pure rename: git would show `src/b.py => hooks/b.py`
    open(os.path.join(d, "tests/test_b.py"), "w").write("assert 1\n"); git("add", "-A", cwd=d); git("commit", "-qm", "rename", cwd=d)
    p = run("main"); check("a pure rename into hooks/ is full", p.stdout.split()[0], "tier=full")
    git("checkout", "-q", "main", cwd=d); git("checkout", "-qb", "feat4", cwd=d)
    os.makedirs(os.path.join(d, "hooks"), exist_ok=True); os.makedirs(os.path.join(d, "tests"), exist_ok=True); open(os.path.join(d, "hooks", "caf\u00e9.py"), "w").write("pass\n"); open(os.path.join(d, "tests/test_c.py"), "w").write("assert 1\n")
    git("add", "-A", cwd=d); git("commit", "-qm", "unicode", cwd=d)
    p = run("main"); check("a non-ASCII path under hooks/ is full (git does not quote it)", p.stdout.split()[0], "tier=full")
    git("checkout", "-q", "main", cwd=d); git("checkout", "-qb", "feat5", cwd=d)
    os.makedirs(os.path.join(d, "tests"), exist_ok=True); open(os.path.join(d, "src/blob.bin"), "wb").write(bytes(range(256))); open(os.path.join(d, "tests/test_d.py"), "w").write("assert 1\n")
    git("add", "-A", cwd=d); git("commit", "-qm", "binary", cwd=d)
    p = run("main"); check("a binary file next to a test is default", p.stdout.split()[0], "tier=default")
    p = run("nosuchbase"); check("an unknown base is an error, not a tier", (p.returncode != 0, "tier=" in p.stdout), (True, False))

print("FAILED" if failed else "OK", failed)
sys.exit(1 if failed else 0)
