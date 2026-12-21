#!/usr/bin/env python3
"""Self-check for guard-live-branch. Run: python3 hooks/test_guard_live_branch.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys, tempfile

G = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard-live-branch.py")
T = tempfile.mkdtemp(prefix="guard-live-branch-")
LIVE = os.path.join(T, "dev-skills")
WT = os.path.join(T, "dev-skills-fixes")
OTHER = os.path.join(T, "other")

def git(*a, cwd=T):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()

for repo in (LIVE, OTHER):
    os.makedirs(repo)
    git("init", "-q", "-b", "main", cwd=repo)
    for k, v in (("user.email", "t@t"), ("user.name", "t"), ("commit.gpgsign", "false")):
        git("config", k, v, cwd=repo)
    open(os.path.join(repo, "a.txt"), "w").write("1\n")
    git("add", ".", cwd=repo)
    git("commit", "-qm", "init", cwd=repo)

git("worktree", "add", "-q", "-b", "feat/wt", WT, "main", cwd=LIVE)
SUB = os.path.join(LIVE, "sub")
os.makedirs(SUB)
ENV = dict(os.environ, DEV_SKILLS_LIVE=LIVE)

CASES = [
    # blocked in live checkout
    ("git checkout -b feat/x", LIVE, False, 2),
    ("git checkout -B feat/x", LIVE, False, 2),
    ("git checkout -qb feat/x", LIVE, False, 2),
    ("git switch -c feat/x", LIVE, False, 2),
    ("git switch -C feat/x", LIVE, False, 2),
    ("git switch --create feat/x", LIVE, False, 2),
    ("git switch --force-create feat/x", LIVE, False, 2),
    ("git checkout -b feat/x", SUB, False, 2),
    ("git checkout -b feat/x", LIVE, True, 2),  # top-level cwd in hook JSON
    ("git -C %s checkout -b feat/x" % LIVE, OTHER, False, 2),
    ("git -C '%s' -c user.name=t switch -c feat/x" % LIVE, OTHER, False, 2),
    ("cd %s && git checkout -b feat/x" % LIVE, OTHER, False, 2),
    # allowed
    ("git checkout -b feat/y", WT, False, 0),
    ("git switch -c feat/y", WT, False, 0),
    ("git checkout main", LIVE, False, 0),
    ("git switch main", LIVE, False, 0),
    ("git checkout -b feat/z", OTHER, False, 0),
    ('echo "git checkout -b feat/x"', LIVE, False, 0),
    ("git commit -m 'git switch -c feat/x'", LIVE, False, 0),
    ("# git checkout -b feat/x\ngit status", LIVE, False, 0),
    ("cat > s.sh <<'EOF'\ngit checkout -b feat/x\nEOF", LIVE, False, 0),
    ("git checkout -bnew", LIVE, False, 2),                        # attached branch name
    ("(cd %s && git switch -c new)" % LIVE, "/tmp", False, 2),     # subshell cd
]

bad = 0
for cmd, cwd, top_cwd, want in CASES:
    payload = {"cwd": cwd, "tool_input": {"command": cmd}} if top_cwd else {"tool_input": {"command": cmd, "cwd": cwd}}
    r = subprocess.run([sys.executable, G], input=json.dumps(payload), capture_output=True, text=True, env=ENV)
    if r.returncode != want or (want == 2 and "git worktree add" not in r.stderr) or (want == 0 and r.stderr):
        bad += 1
        print("FAIL", want, r.returncode, cwd, repr(cmd), r.stderr.strip())

for raw in ("not json", "{}", '{"tool_input": null}', '{"tool_input": {"command": 5}}'):
    if subprocess.run([sys.executable, G], input=raw, capture_output=True, text=True, env=ENV).returncode != 0:
        bad += 1
        print("FAIL fail-open", raw)

# config live_checkout honoured when DEV_SKILLS_LIVE is not set
CFG_DIR = tempfile.mkdtemp(prefix="guard-live-branch-cfg-")
CFG_PATH = os.path.join(CFG_DIR, "config.json")
with open(CFG_PATH, "w", encoding="utf-8") as _f:
    json.dump({"live_checkout": LIVE}, _f)
CFG_ENV = {k: v for k, v in os.environ.items() if k != "DEV_SKILLS_LIVE"}
CFG_ENV["DEV_SKILLS_CONFIG"] = CFG_PATH; CFG_ENV["DEV_SKILLS_TEST_MODE"] = "1"
for cmd, cwd, want in (
    ("git checkout -b feat/cfg", LIVE, 2),
    ("git checkout -b feat/cfg", WT, 0),
    ("git checkout -b feat/cfg", OTHER, 0),
):
    payload = {"tool_input": {"command": cmd, "cwd": cwd}}
    r = subprocess.run([sys.executable, G], input=json.dumps(payload), capture_output=True, text=True, env=CFG_ENV)
    if r.returncode != want or (want == 2 and "git worktree add" not in r.stderr) or (want == 0 and r.stderr):
        bad += 1
        print("FAIL config live_checkout", want, r.returncode, cwd, repr(cmd), r.stderr.strip())

total = len(CASES) + 3
print("guard-live-branch: %d/%d ok" % (total - bad, total))
sys.exit(1 if bad else 0)
