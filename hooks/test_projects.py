#!/usr/bin/env python3
"""Self-check for per-project policy in reference/projects.json (isolated temp copy). Run: python3 hooks/test_projects.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import glob, json, os, shutil, stat, subprocess, sys, tempfile, time

SRC_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHA = "a" * 40
failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print("PASS" if ok else "FAIL", name, "expected", want, "got", got)


def make_sandbox(policy_content):
    tmp = tempfile.mkdtemp()
    hdir = os.path.join(tmp, "hooks")
    rdir = os.path.join(tmp, "reference")
    sdir = os.path.join(tmp, "state")
    os.makedirs(hdir)
    shutil.copytree(os.path.join(SRC_ROOT, "reference"), rdir)
    for f in glob.glob(os.path.join(SRC_ROOT, "hooks", "*.py")):
        shutil.copy2(f, hdir)
    os.makedirs(os.path.join(sdir, "model-guard"))
    pfile = os.path.join(rdir, "projects.json")
    if policy_content is None:
        if os.path.exists(pfile):
            os.remove(pfile)
    elif isinstance(policy_content, str):
        with open(pfile, "w") as f:
            f.write(policy_content)
    else:
        with open(pfile, "w") as f:
            json.dump(policy_content, f)
    fake_gh = os.path.join(tmp, "gh")
    with open(fake_gh, "w") as f:
        f.write('#!/bin/sh\n[ "$1 $2" = "pr view" ] && { [ -n "$FAKE_PR" ] && cat "$FAKE_PR"; exit 0; }\nexit 1\n')
    os.chmod(fake_gh, os.stat(fake_gh).st_mode | stat.S_IEXEC)
    return tmp, hdir, sdir


def make_pr(repo, base="dev", checks=None, state="OPEN", sha=SHA):
    return {
        "headRefOid": sha,
        "isDraft": False,
        "baseRefName": base,
        "state": state,
        "statusCheckRollup": [{"name": "ci", "conclusion": "SUCCESS"}] if checks is None else checks,
        "url": "https://github.com/example-org/%s/pull/5" % repo,
        "headRefName": "feat/x",
        "title": "Feat X",
    }


def run_merge(tmp, hdir, sdir, cmd, pr_data):
    pj = os.path.join(tmp, "pr.json")
    with open(pj, "w") as f:
        json.dump(pr_data, f)
    env = dict(TMPDIR=os.environ["TMPDIR"], PATH=tmp + os.pathsep + os.environ["PATH"], FAKE_PR=pj, XDG_STATE_HOME=sdir)
    p = subprocess.run([sys.executable, os.path.join(hdir, "guard-merge.py")], input=json.dumps({"tool_input": {"command": cmd}}), capture_output=True, text=True, env=env)
    return p.returncode, p.stderr


def run_stage(tmp, hdir, sdir, args, pr_data):
    pj = os.path.join(tmp, "pr.json")
    with open(pj, "w") as f:
        json.dump(pr_data, f)
    env = dict(TMPDIR=os.environ["TMPDIR"], PATH=tmp + os.pathsep + os.environ["PATH"], FAKE_PR=pj, XDG_STATE_HOME=sdir)
    p = subprocess.run([sys.executable, os.path.join(hdir, "stage-record.py"), *args], capture_output=True, text=True, env=env, cwd=tmp)
    return p.returncode, p.stdout + p.stderr


def run_prod(tmp, hdir, sdir, cmd, fresh_go=False):
    go_file = os.path.join(sdir, "model-guard", "prod-go.json")
    if fresh_go:
        with open(go_file, "w") as f:
            json.dump({"time": time.time(), "approved": "test"}, f)
    elif os.path.exists(go_file):
        os.remove(go_file)
    env = dict(TMPDIR=os.environ["TMPDIR"], PATH=os.environ["PATH"], XDG_STATE_HOME=sdir)
    p = subprocess.run([sys.executable, os.path.join(hdir, "guard-prod.py")], input=json.dumps({"tool_input": {"command": cmd}}), capture_output=True, text=True, env=env)
    return p.returncode, p.stderr


# (a) Fixture repo "Throwaway"
FIXTURE = {
    "Throwaway": {
        "required": ["build"],
        "release_base": "live",
        "stages": ["review"],
        "deploy": ["staging"],
        "prod_services": ["throwaway-prod-app"],
    },
    # a separate entry: Throwaway above stays as it was; this one carries a qa block with a doppler key
    "ThrowawayQa": {
        "required": ["build"],
        "stages": ["review"],
        "qa": {"level": 0, "guidelines": "docs/QA_GUIDELINES.md", "surfaces": "qa-surfaces.json", "smoke_script": "smoke/run.mjs", "envs": ["dev"], "real_env_required": ["web", "api"], "doppler": {"project": "throwaway", "configs": {"dev": "dev"}}},
    },
}
tmp, hdir, sdir = make_sandbox(FIXTURE)
ev = os.path.join(tmp, "ev.txt")
with open(ev, "w") as f:
    f.write("LGTM\nPASS\n")

# Record review via stage-record.py
rc, _ = run_stage(tmp, hdir, sdir, ["record", "review", "5", "--sha", SHA, "--writer", "gemini", "--by", "codex", "--evidence", ev], make_pr("Throwaway", base="dev", checks=[{"name": "build", "conclusion": "SUCCESS"}]))
check("Throwaway review recorded", rc, 0)

rc, _ = run_merge(tmp, hdir, sdir, "gh pr merge 5 --squash --match-head-commit aaaaaaa", make_pr("Throwaway", base="dev", checks=[{"name": "other", "conclusion": "SUCCESS"}]))
check("Throwaway missing required 'build' blocked", rc, 2)

rc, _ = run_merge(tmp, hdir, sdir, "gh pr merge 5 --squash --match-head-commit aaaaaaa", make_pr("Throwaway", base="dev", checks=[{"name": "build", "conclusion": "SUCCESS"}]))
check("Throwaway with build green + review + base != live allowed", rc, 0)

rc, _ = run_merge(tmp, hdir, sdir, "gh pr merge 5 --merge --match-head-commit aaaaaaa", make_pr("Throwaway", base="live", checks=[{"name": "build", "conclusion": "SUCCESS"}]))
check("Throwaway base live without owner record blocked", rc, 2)

rc, out = run_stage(tmp, hdir, sdir, ["status", "5"], make_pr("Throwaway", base="staging", state="MERGED", checks=[{"name": "build", "conclusion": "SUCCESS"}]))
check("Throwaway merged into staging shows smoke MISSING", "smoke MISSING" in out, True)

rc, _ = run_prod(tmp, hdir, sdir, "fly deploy throwaway-prod-app", fresh_go=False)
check("Throwaway guard-prod blocks throwaway-prod-app without go", rc, 2)

rc, _ = run_prod(tmp, hdir, sdir, "fly deploy throwaway-prod-app", fresh_go=True)
check("Throwaway guard-prod allows throwaway-prod-app with fresh go", rc, 0)

rc, _ = run_stage(tmp, hdir, sdir, ["status", "5"], make_pr("ThrowawayQa", base="dev"))
check("ThrowawayQa with a qa block loads (status runs, not a policy error)", rc in (0, 2) and "policy" not in _, True)
rc, _ = run_stage(tmp, hdir, sdir, ["status", "5"], make_pr("Throwaway", base="dev"))
# the shipped example-app entry (with its qa block) loads under the same validation
with open(os.path.join(tmp, "reference", "projects.json"), "w") as f:
    json.dump({"example-app": {"required": ["gates", "ci-required"], "release_base": "main", "stages": ["review", "qa"], "deploy": ["develop"], "prod_services": ["example-app-prod-api"], "qa": {"level": 0, "guidelines": "docs/QA_GUIDELINES.md", "surfaces": "qa-surfaces.json", "smoke_script": "smoke/smoke.mjs", "parts": ["api"], "envs": ["dev"], "real_env_required": ["api"]}}}, f)
rc, _ = run_stage(tmp, hdir, sdir, ["status", "5"], make_pr("example-app", base="develop"))
check("shipped example-app qa block loads", rc == 2 and "review MISSING" in _ and "policy file unreadable" not in _, True)
with open(os.path.join(tmp, "reference", "projects.json"), "w") as f:
    json.dump({"Old": {"required": ["build"]}}, f)
rc, _ = run_stage(tmp, hdir, sdir, ["status", "5"], make_pr("Old", base="dev"))
check("an entry with no qa block keeps working", "policy file unreadable" in _, False)

# (b) Unlisted repo gets generic rule: needs review AND qa, all checks green
db_path = os.path.join(sdir, "model-guard", "stage-records.json")
with open(db_path, "w") as f:
    json.dump({"Unlisted#" + SHA: {"review": {"by": "codex", "writer": ["codex"]}}}, f)
rc, _ = run_merge(tmp, hdir, sdir, "gh pr merge 5 --squash --match-head-commit aaaaaaa", make_pr("Unlisted", base="main"))
check("Unlisted with review only (missing qa) blocked", rc, 2)

with open(db_path, "w") as f:
    json.dump({"Unlisted#" + SHA: {"review": {"by": "codex", "writer": ["codex"]}, "qa": {"by": "codex"}}}, f)
rc, _ = run_merge(tmp, hdir, sdir, "gh pr merge 5 --squash --match-head-commit aaaaaaa", make_pr("Unlisted", base="main", checks=[{"name": "ci", "conclusion": "FAILURE"}]))
check("Unlisted with failing check blocked", rc, 2)

rc, _ = run_merge(tmp, hdir, sdir, "gh pr merge 5 --squash --match-head-commit aaaaaaa", make_pr("Unlisted", base="main"))
check("Unlisted with review + qa + green check allowed", rc, 0)

# (c) Missing, malformed JSON, and wrong-typed entry each fail closed
BAD_POLICIES = [
    ("missing", None),
    ("malformed JSON", "{not valid json"),
    ("wrong-typed entry", {"Unlisted": {"required": "not-a-list"}}),
    ("unknown key", {"Unlisted": {"prod_service": ["x-prod-y"]}}),
    ("duplicate key", '{"Unlisted": {"stages": ["review"], "stages": ["review"]}}'),
    ("empty stages", {"Unlisted": {"stages": []}}),
    ("qa not an object", {"Unlisted": {"qa": "level0"}}),
    ("qa unknown key", {"Unlisted": {"qa": {"lvl": 0}}}),
    ("qa level 3", {"Unlisted": {"qa": {"level": 3}}}),
    ("qa path escaping the repo", {"Unlisted": {"qa": {"surfaces": "../x.json"}}}),
    ("qa absolute path", {"Unlisted": {"qa": {"smoke_script": "/etc/x"}}}),
    ("qa unknown surface", {"Unlisted": {"qa": {"real_env_required": ["tv"]}}}),
    ("qa envs not a list", {"Unlisted": {"qa": {"envs": "dev"}}}),
    ("qa doppler prd config", {"Unlisted": {"qa": {"doppler": {"project": "p", "configs": {"dev": "prd"}}}}}),
    ("qa doppler prod env key", {"Unlisted": {"qa": {"doppler": {"project": "p", "configs": {"prod": "x"}}}}}),
    ("qa doppler env key outside dev/stg/preview", {"Unlisted": {"qa": {"doppler": {"project": "p", "configs": {"customer": "dev"}}}}}),
    ("qa doppler extra key", {"Unlisted": {"qa": {"doppler": {"project": "p", "configs": {"dev": "dev"}, "token": "x"}}}}),
    ("qa doppler not an object", {"Unlisted": {"qa": {"doppler": "dev"}}}),
    ("service name ending in a symbol", {"Unlisted": {"prod_services": ["x-prod-"]}}),
]
for label, pol in BAD_POLICIES:
    btmp, bhdir, bsdir = make_sandbox(pol)
    with open(os.path.join(bsdir, "model-guard", "stage-records.json"), "w") as f:
        json.dump({"Unlisted#" + SHA: {"review": {"by": "codex", "writer": ["codex"]}, "qa": {"by": "codex"}}}, f)
    rc, _ = run_merge(btmp, bhdir, bsdir, "gh pr merge 5 --squash --match-head-commit aaaaaaa", make_pr("Unlisted", base="main"))
    check("guard-merge fails closed on " + label, rc, 2)
    rc, _ = run_stage(btmp, bhdir, bsdir, ["status", "5"], make_pr("Unlisted", base="main"))
    check("stage-record fails closed on " + label, rc, 2)
    rc, _ = run_prod(btmp, bhdir, bsdir, "fly deploy x-prod-y", fresh_go=False)
    check("guard-prod blocks x-prod-y write on " + label, rc, 2)
    rc, _ = run_prod(btmp, bhdir, bsdir, "ls", fresh_go=False)
    check("guard-prod allows ls on " + label, rc, 0)
    rc, _ = run_prod(btmp, bhdir, bsdir, "render deploy x-prod-api", fresh_go=True)
    check("guard-prod blocks any prod-named command even with a go on " + label, rc, 2)
    rc, _ = run_prod(btmp, bhdir, bsdir, "git status", fresh_go=False)
    check("guard-prod lets git pass on " + label, rc, 0)

# qa.doppler refuses a config the dev-skills config lists under prod.doppler_configs even when its name has no prd/prod/live in it
sys.path.insert(0, os.path.join(SRC_ROOT, "hooks"))
import dsconfig, projects
_get = dsconfig.get
dsconfig.get = lambda k, d=None: ["customer"] if k == "prod.doppler_configs" else _get(k, d)
def _refused(cfg):
    try: projects._qa("X", {"doppler": {"project": "p", "configs": {"dev": cfg}}}); return False
    except ValueError: return True
check("qa.doppler refuses a configured production config name", _refused("customer"), True)
check("qa.doppler accepts an ordinary dev config under the same patched list", _refused("dev"), False)
dsconfig.get = _get
# "only when secrets": a qa block without a doppler key is valid (a public-pages-only smoke needs no Doppler)
def _valid(q):
    try: projects._qa("X", q); return True
    except ValueError: return False
check("qa block without doppler validates", _valid({"level": 0, "guidelines": "docs/QA_GUIDELINES.md", "surfaces": "qa-surfaces.json", "smoke_script": "smoke/smoke.mjs", "parts": ["web"], "envs": ["dev"], "real_env_required": ["web"]}), True)

# release_head (ai-dlc has no develop: a release PR is release/* into main, everything else into main is a development PR)
import tempfile
def _load_with(entry):
    f = os.path.join(tempfile.mkdtemp(), "p.json"); json.dump({"R": entry}, open(f, "w"))
    old = projects._policy_path; projects._policy_path = lambda: f
    try: return projects.load()["R"]
    except ValueError: return None
    finally: projects._policy_path = old
check("release_head with release_base loads", _load_with({"release_base": "main", "release_head": "release/"}) is not None, True)
check("release_head without release_base is refused", _load_with({"release_head": "release/"}), None)
check("empty release_head is refused", _load_with({"release_base": "main", "release_head": ""}), None)
check("non-string release_head is refused", _load_with({"release_base": "main", "release_head": ["release/"]}), None)
LW = {"release_base": "main"}; HR = {"release_base": "main", "release_head": "release/"}
check("is_release: release_base alone, any head", projects.is_release(LW, "main", "feat/x"), True)
check("is_release: release_base alone, other base", projects.is_release(LW, "develop", "feat/x"), False)
check("is_release: release_head, release/ head", projects.is_release(HR, "main", "release/v1.2.0"), True)
check("is_release: release_head, everyday head", projects.is_release(HR, "main", "feat/x"), False)
check("is_release: release_head, prefix only at the start", projects.is_release(HR, "main", "feature/release/x"), False)
check("is_release: release_head, missing head name fails closed (a release)", projects.is_release(HR, "main", None), True)
check("is_release: release_head, empty head fails closed (a release)", projects.is_release(HR, "main", ""), True)
check("is_release: release_head, non-string head fails closed (a release)", projects.is_release(HR, "main", 5), True)
check("is_release: release_head, unknown head into another base is no release", projects.is_release(HR, "develop", ""), False)
check("release_head with whitespace is refused", _load_with({"release_base": "main", "release_head": " release/"}), None)
check("release_base with whitespace is refused", _load_with({"release_base": "ma in"}), None)
check("empty release_base is refused", _load_with({"release_base": ""}), None)
check("non-string release_base is refused", _load_with({"release_base": 3}), None)
check("is_release: no policy for the repo", projects.is_release({}, "main", "release/v1.2.0"), False)

sys.exit(1 if failed else 0)
