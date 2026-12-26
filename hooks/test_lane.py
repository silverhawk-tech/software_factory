#!/usr/bin/env python3
"""Self-check for the docs-only lane (hooks/lane.py) and its three users. Run: python3 hooks/test_lane.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import glob, json, os, re, stat, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import testcfg; CFG = testcfg.use_fixture_policy()
import lane, projects

bad = 0
def check(name, got, want=True):
    global bad
    ok = bool(got) == want; bad += not ok
    print(("PASS " if ok else "FAIL ") + name)

def git(repo, *a): return subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, check=True).stdout.strip()
repo = tempfile.mkdtemp(prefix="lane-repo-")
FILES = {
    "README.md": "# r\n", "docs/baseline.md": "free\n", "docs/ref.md": "x\n", "docs/README.md": "d\n", "docs/STATE.md": "s\n", "CHANGELOG.md": "c\n", "SOURCES.md": "s\n", "docs/new.md": "n\n",
    "skills/s/SKILL.md": "see docs/ref.md\n", "installer/test_docs.py": "open('README.md')\n", "hooks/h.py": "SOURCES.md\n", "src/app.py": "x\n", "docs/other.md": "mentions docs/ref.md and docs/baseline.md\n",
}
for p, t in FILES.items():
    os.makedirs(os.path.dirname(os.path.join(repo, p)) or repo, exist_ok=True); open(os.path.join(repo, p), "w").write(t)
git(repo, "init", "-q"); git(repo, "add", "."); git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"); SHA = git(repo, "rev-parse", "HEAD")
scan = lane.git_scan(SHA, cwd=repo)
def docs(*files, extra=None, sc=scan): return lane.docs_only([f if isinstance(f, dict) else {"filename": f} for f in files], sc, extra)

check("docs-only PR gets the lane", docs("docs/baseline.md", "docs/new.md"))
check("an empty file list is not docs", docs(), False)
check("mixed PR falls back", docs("docs/baseline.md", "src/app.py"), False)
check("rename INTO skills/ falls back", docs({"filename": "skills/s/x.md", "previous_filename": "docs/baseline.md", "status": "renamed"}), False)
check("rename OUT of skills/ (previous_filename) falls back", docs({"filename": "docs/baseline.md", "previous_filename": "skills/s/x.md", "status": "renamed"}), False)
check("deletion of a non-allowed file falls back", docs({"filename": "src/app.py", "status": "removed"}), False)
check("deletion of an allowed, unreferenced file is docs", docs({"filename": "docs/baseline.md", "status": "removed"}))
check("a doc referenced by a skill falls back", docs("docs/ref.md"), False)
check("a doc referenced only by another doc is docs", docs("docs/baseline.md"))
check("README.md falls back (a test reads it)", docs("README.md"), False)
check("docs/README.md is not the root README.md (full path, no basename collision)", docs("docs/README.md"))
check("SOURCES.md falls back (a hook mentions it)", docs("SOURCES.md"), False)
check("docs/STATE.md unreferenced here is docs", docs("docs/STATE.md"))
check("an unreferenced CHANGELOG is docs", docs("CHANGELOG.md"))
for n in ("skills/x/SKILL.md", "docs/CLAUDE.md", "docs/AGENTS.md", "x/GEMINI.md", "docs/skill.md.bak/../SKILL.md", "installer/templates/claude.md", "station/a.md", "hooks/README.md", "skills/a/README.md", "patches/README.md", ".github/README.md"):
    check("never docs: " + n, docs(n), False)
check("a scan error fails closed", docs("docs/new.md", sc=lambda p: 1 / 0), False)
check("git cannot search a missing sha: fails closed", docs("docs/new.md", sc=lane.git_scan("0" * 40, cwd=repo)), False)
check("a malformed entry fails closed", lane.docs_only([{"nofile": 1}], scan), False)
check("a too-long list is never docs", lane.docs_only([{"filename": "docs/a%d.md" % i} for i in range(lane.MAX_FILES)], lambda p: False), False)

check("README.py is not a doc", docs({"filename": "scripts/README.py"}), False)
check("CHANGELOG_gen.py is not a doc", docs({"filename": "scripts/CHANGELOG_gen.py"}), False)
os.makedirs(os.path.join(repo, "t"), exist_ok=True); open(os.path.join(repo, "t", "x.py"), "w").write("open('../CHANGELOG.md'); open('./docs/new2.md')\n"); open(os.path.join(repo, "docs", "new2.md"), "w").write("n\n")
git(repo, "add", "."); git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "y"); SHA2 = git(repo, "rev-parse", "HEAD")
check("../CHANGELOG.md in a script falls back", lane.docs_only([{"filename": "CHANGELOG.md"}], lane.git_scan(SHA2, cwd=repo)), False)
check("./docs/new2.md in a script falls back", lane.docs_only([{"filename": "docs/new2.md"}], lane.git_scan(SHA2, cwd=repo)), False)
for n in ("docs/run.sh", "docs/conf.py", "docs/package.json", "docs/x.yml", "docs/Makefile", "docs/a/b.toml", "docs/js.JS"):
    check("not a doc inside docs/: " + n, docs(n), False)
check("docs/img.png and docs/a/b.md qualify", docs("docs/img.png", "docs/a/b.md", "docs/DIAGRAM.SVG"))
check("override allow docs/**/*.json lifts .json only", docs("docs/package.json", extra={"allow": ("docs/**/*.json",)}) and not docs("docs/run.sh", extra={"allow": ("docs/**/*.json",)}))
check("a scan run from a subfolder still sees the whole tree", lane.docs_only([{"filename": "docs/ref.md"}], lane.git_scan(SHA2, cwd=os.path.join(repo, "docs"))), False)
# override: adds, never removes
check("override allow adds a path", docs("src/app.py", extra={"allow": ("src/**",)}))
check("override never adds a path", docs("docs/baseline.md", extra={"never": ("docs/baseline.md",)}), False)
check("override allow cannot lift a built-in never", docs("skills/y/z.md", "hooks/q.md", extra={"allow": ("skills/**", "hooks/**", "**")}), False)
check("override allow cannot lift SKILL.md or CLAUDE.md", docs("docs/SKILL.md", extra={"allow": ("**/SKILL.md",)}), False)
os.environ["_X"] = ""
def policy(entry):
    p = os.path.join(tempfile.mkdtemp(), "p.json"); json.dump({"R": entry}, open(p, "w"))
    c = os.path.join(os.path.dirname(p), "c.json"); json.dump({"projects_file": p}, open(c, "w"))
    old = os.environ["DEV_SKILLS_CONFIG"]; os.environ["DEV_SKILLS_CONFIG"] = c
    try: return projects.load()
    except ValueError: return None
    finally: os.environ["DEV_SKILLS_CONFIG"] = old
check("valid docs_lane loads", (policy({"docs_lane": {"allow": ["notes/**"], "never": ["docs/x.md"]}}) or {}).get("R", {}).get("docs_lane") == {"allow": ("notes/**",), "never": ("docs/x.md",)})
for name, v in (("a list", ["docs/**"]), ("unknown key", {"deny": []}), ("a string list entry that is a number", {"allow": [1]}), ("an absolute glob", {"allow": ["/etc/**"]}), ("a .. glob", {"allow": ["../x"]}), ("a bare string", {"allow": "docs/**"}), ("an empty glob", {"never": [""]})):
    check("invalid docs_lane fails closed: " + name, policy({"docs_lane": v}) is None)

# the three users share the module
src = lambda f: open(os.path.join(HERE, f)).read()
check("the judge uses the shared function", "lane.docs_only(" in src("sdlc-judge.py") and "(md|mdx|rst)" not in src("sdlc-judge.py"))
check("the judge needs no qa record in the docs lane", "def _stages(f)" in src("sdlc-judge.py") and "qa_stale\": lambda f: \"qa\" in _stages(f)" in src("sdlc-judge.py"))
check("guard-merge and stage-record use the shared function", "lane.pr_is_docs(" in src("guard-merge.py") and "lane.pr_is_docs(" in src("stage-record.py"))

# no workflow may skip a required job by path
def workflows():
    for f in glob.glob(os.path.join(ROOT, ".github", "workflows", "*.y*ml")): yield f
wf = list(workflows())
check("no workflow uses paths-ignore or paths filters (required jobs must always report)", not any(re.search(r"^\s*paths(-ignore)?\s*:", open(f).read(), re.M) for f in wf))

# guard-merge end to end: a fake gh serves the PR and its file list; the checkout is the temp repo
d = tempfile.mkdtemp()
fake = os.path.join(d, "gh")
open(fake, "w").write('#!/bin/sh\n[ "$1 $2" = "pr view" ] && { cat "$FAKE_PR"; exit 0; }\n[ "$1" = "api" ] && { [ -n "$FAKE_FILES" ] && cat "$FAKE_FILES"; exit $FAKE_API_RC; }\nexit 1\n')
os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
os.makedirs(os.path.join(d, "model-guard"))
def merge(files, rec, api_rc=0, extra=None):
    json.dump({"Other#" + SHA: rec}, open(os.path.join(d, "model-guard", "stage-records.json"), "w"))
    json.dump({"headRefOid": SHA, "isDraft": False, "baseRefName": "master", "headRefName": "feat/x", "state": "OPEN", "statusCheckRollup": [{"name": "ci", "conclusion": "SUCCESS"}], "url": "https://github.com/example-org/Other/pull/5"}, open(os.path.join(d, "pr.json"), "w"))
    open(os.path.join(d, "files.txt"), "w").write("".join(json.dumps(f if isinstance(f, dict) else {"filename": f, "status": "modified"}) + "\n" for f in files))
    env = dict({k: v for k, v in os.environ.items() if k != "CLAUDECODE"}, PATH=d + os.pathsep + os.environ["PATH"], XDG_STATE_HOME=d, FAKE_PR=os.path.join(d, "pr.json"), FAKE_FILES=os.path.join(d, "files.txt"), FAKE_API_RC=str(api_rc))
    return subprocess.run([sys.executable, os.path.join(HERE, "guard-merge.py")], input=json.dumps({"tool_input": {"command": "gh pr merge 5 --squash --match-head-commit " + SHA}}), capture_output=True, text=True, env=env, cwd=repo).returncode
REV = {"review": {"by": "gemini", "writer": ["codex"]}}
check("guard-merge: docs-only PR merges with review but no qa record", merge(["docs/baseline.md"], REV) == 0)
check("guard-merge: mixed PR still needs the qa record", merge(["docs/baseline.md", "src/app.py"], REV) == 2)
check("guard-merge: a docs PR still needs the review record", merge(["docs/baseline.md"], {}) == 2)
check("guard-merge: a rename out of skills/ needs qa", merge([{"filename": "docs/baseline.md", "previous_filename": "skills/s/SKILL.md", "status": "renamed"}], REV) == 2)
check("guard-merge: a referenced doc needs qa", merge(["docs/ref.md"], REV) == 2)
check("guard-merge: README.md needs qa here", merge(["README.md"], REV) == 2)
check("guard-merge: a failing file list keeps qa required", merge(["docs/baseline.md"], REV, api_rc=1) == 2)
check("guard-merge: a hand-written 'not required' record does not skip qa", merge(["docs/baseline.md", "src/app.py"], dict(REV, lane="docs", qa_not_required=True, not_required=["qa"])) == 2)
check("guard-merge: with the qa record a mixed PR merges", merge(["src/app.py"], dict(REV, qa={"by": "codex"})) == 0)
def status(files):
    merge(files, REV)
    env = dict({k: v for k, v in os.environ.items() if k != "CLAUDECODE"}, PATH=d + os.pathsep + os.environ["PATH"], XDG_STATE_HOME=d, FAKE_PR=os.path.join(d, "pr.json"), FAKE_FILES=os.path.join(d, "files.txt"), FAKE_API_RC="0")
    p = subprocess.run([sys.executable, os.path.join(HERE, "stage-record.py"), "status", "5"], capture_output=True, text=True, env=env, cwd=repo)
    return p.returncode, p.stdout
rc, out = status(["docs/baseline.md"])
check("stage-record status shows the docs lane and no qa line", rc == 0 and "lane docs" in out and "qa " not in out)
rc, out = status(["src/app.py"])
check("stage-record status shows the normal lane and qa MISSING", rc == 2 and "lane normal" in out and "qa MISSING" in out)
sys.exit(1 if bad else 0)
