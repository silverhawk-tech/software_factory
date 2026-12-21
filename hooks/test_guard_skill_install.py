#!/usr/bin/env python3
"""Self-check for guard-skill-install in a throwaway state folder with a fake scanner. Run: python3 hooks/test_guard_skill_install.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys, tempfile, time

GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard-skill-install.py")
d = tempfile.mkdtemp()
fake = os.path.join(d, "fake-scanner")  # writes a report with one HIGH issue and one MEDIUM issue
open(fake, "w").write('#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = "--output" ] && out="$2"; shift; done\necho \'{"issues":[{"severity":"HIGH"},{"severity":"MEDIUM"}]}\' > "$out"\n')
os.chmod(fake, 0o755)
import testcfg; _CFG = testcfg.use_fixture_policy({"trusted_owners": ["example-org"]})  # the public copy has no built-in org
env = dict(TMPDIR=os.environ["TMPDIR"], PATH=os.environ["PATH"], XDG_STATE_HOME=d, SKILLSPECTOR=fake, DEV_SKILLS_CONFIG=_CFG, DEV_SKILLS_TEST_MODE="1")
failed = 0

def run(args=(), cmd=None):
    inp = json.dumps({"tool_input": {"command": cmd}}) if cmd is not None else ""
    return subprocess.run([sys.executable, GUARD, *args], input=inp, capture_output=True, text=True, env=env).returncode

def check(name, got, want):
    global failed
    failed += got != want
    print("PASS" if got == want else "FAIL", name, "expected", want, "got", got)

ADD = "claude plugin marketplace add acme/skills"
check("new source, never scanned: blocked", run(cmd=ADD), 2)
check("scan runs", run(("scan", "acme/skills")), 0)
sd = tempfile.mkdtemp(); _rep = json.load(open(os.path.join(d, "model-guard", "skill-scans.json")))["https://github.com/acme/skills"]["report"]
check("scan leaves nothing in the temp dir, keeps its report in the state dir", (subprocess.run([sys.executable, GUARD, "scan", "acme/skills"], capture_output=True, text=True, env=dict(env, TMPDIR=sd)).returncode, os.listdir(sd), os.path.dirname(_rep), os.path.isfile(_rep)), (0, [], os.path.join(d, "model-guard", "skill-scan-reports"), True))
check("HIGH found, not accepted: blocked", run(cmd=ADD), 2)
check("ack", run(("ack", "acme/skills")), 0)
check("accepted: allowed", run(cmd=ADD), 0)
check("other ref of a scanned repo: blocked", run(cmd="claude plugin marketplace add acme/skills@evil"), 2)
check("npx --yes flag: blocked", run(cmd="npx --yes skills add evil/repo"), 2)
check("second source unscanned: blocked", run(cmd="npx skills add acme/skills evil/repo"), 2)
check("inside $(...): blocked", run(cmd="x=$(claude plugin install evil/repo)"), 2)
check("same repo by URL: allowed", run(cmd="codex plugin marketplace add https://github.com/acme/skills"), 0)
check("npx skills add, other repo: blocked", run(cmd="npx skills add other/repo"), 2)
check("agy install from a path: blocked", run(cmd="agy plugin install ./some-dir"), 2)
check("claude plugin install with flag, other repo: blocked", run(cmd="claude plugin install --scope user other/repo"), 2)
check("name@marketplace is not gated", run(cmd="claude plugin install dev-skills@dev-skills"), 0)
check("unrelated command", run(cmd="ls -la"), 0)
check("no command: no crash", run(cmd=None), 0)
check("ack without scan", run(("ack", "never/scanned")), 2)
check("check (install.sh gate): unscanned source stops", run(("check", "never/scanned")), 2)
check("check (install.sh gate): acked source passes", run(("check", "acme/skills")), 0)
pc = subprocess.run([sys.executable, GUARD, "check", "acme/skills"], capture_output=True, text=True, env=env)
check("check prints scan-ok only on success", pc.stdout.strip(), "scan-ok")
db = os.path.join(d, "model-guard", "skill-scans.json"); j = json.load(open(db))
j["https://github.com/acme/skills"]["time"] = time.time() - 25 * 3600; json.dump(j, open(db, "w"))
check("scan older than 24 h: blocked", run(cmd=ADD), 2)
db0 = os.path.join(d, "model-guard", "skill-scans.json")
for junk in ("[]", '{"https://github.com/acme/skills": {"acked": true}}', "not json"):
    open(db0, "w").write(junk); check("odd state file %s: blocked, no crash" % junk[:12], run(cmd=ADD), 2)
# the scan line shows code findings apart from docs/ prose (owner, 2026-12-04: 21 of 53 HIGH were docs/ text)
fake2 = os.path.join(d, "fake-scanner-docs")
open(fake2, "w").write('#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = "--output" ] && out="$2"; shift; done\necho \'{"issues":[{"severity":"HIGH","location":{"file":"docs/STATE.md"}},{"severity":"HIGH","location":{"file":"hooks/x.py"}},{"severity":"MEDIUM","location":{"file":"docs/a.md"}}]}\' > "$out"\n')
os.chmod(fake2, 0o755)
p = subprocess.run([sys.executable, GUARD, "scan", "docs/split"], capture_output=True, text=True, env=dict(env, SKILLSPECTOR=fake2))
check("scan line splits docs/ from code", "HIGH 2 (1 in docs/), MEDIUM 1 (1 in docs/)" in p.stdout, True)
check("docs/ findings still count for the gate", run(cmd="claude plugin marketplace add docs/split"), 2)
P = tempfile.mkdtemp()
json.dump({"acme": {"source": {"source": "github", "repo": "acme/skills"}}, "dev-skills": {"source": {"source": "github", "repo": "example-org/ai-dlc", "ref": "v1"}}, "dots": {"source": {"source": "git", "url": "https://github.com/anthropics/../evil/repo.git"}}, "odd": {"source": {"source": "url", "url": "https://evil.example/m.json"}}}, open(os.path.join(P, "known_marketplaces.json"), "w"))
json.dump({"plugins": {"tool@acme": [{}]}}, open(os.path.join(P, "installed_plugins.json"), "w"))
env["CLAUDE_PLUGINS_DIR"] = P; env["GUARD_FAKE_HEAD"] = "a" * 40
check("marketplace update acme, unscanned: blocked", run(cmd="claude plugin marketplace update acme"), 2)
check("plugin update tool, unscanned: blocked", run(cmd="claude plugin update tool"), 2)
check("plugin update tool@acme, unscanned: blocked", run(cmd="claude plugin update tool@acme"), 2)
check("marketplace update all, unscanned: blocked", run(cmd="claude plugin marketplace update"), 2)
check("marketplace update nosuch: blocked", run(cmd="claude plugin marketplace update nosuch"), 2)
check("marketplace update exempt dev-skills: allowed", run(cmd="claude plugin marketplace update dev-skills"), 0)
j = json.load(open(db))
j["https://github.com/acme/skills@" + "a" * 40] = {"time": 0, "critical": 0, "high": 0, "medium": 0, "report": "x", "acked": True}
json.dump(j, open(db, "w"))
check("marketplace update acme, scanned SHA (time 0): allowed", run(cmd="claude plugin marketplace update acme"), 0)
check("plugin update tool, scanned SHA: allowed", run(cmd="claude plugin update tool"), 0)
env["GUARD_FAKE_HEAD"] = "b" * 40
check("marketplace update acme, new upstream SHA: blocked", run(cmd="claude plugin marketplace update acme"), 2)
check("exempt prefix with dot segments: blocked", run(cmd="claude plugin marketplace update dots"), 2)
check("unsupported source kind: blocked", run(cmd="claude plugin marketplace update odd"), 2)
check("update with 2>&1: redirect is not a plugin name", run(cmd="claude plugin marketplace update dev-skills 2>&1 | tail -1"), 0)
check("update with > /dev/null: allowed for exempt", run(cmd="claude plugin marketplace update dev-skills > /dev/null"), 0)
check("redirect does not hide an unscanned update", run(cmd="claude plugin marketplace update acme 2>&1"), 2)
check("quoted redirect-like name is kept and checked", run(cmd="claude plugin marketplace update '2>' acme"), 2)
check("install: quoted >path still needs a scan", run(cmd="npx skills add '>evil/repo'"), 2)
check("escaped redirect-like name is kept and checked", run(cmd="claude plugin marketplace update dev-skills \\> acme"), 2)
check("process substitution is kept and checked", run(cmd="claude plugin marketplace update dev-skills <(true)"), 2)
check("install wrapped in timeout: still gated", run(cmd="x && timeout 5m agy plugin install ./evil"), 2)
check("install wrapped in nice -n 10 and env: still gated", run(cmd="nice -n 10 env A=1 npx skills add evil/repo"), 2)
check("install via /usr/bin/timeout -k 5 10m: still gated", run(cmd="/usr/bin/timeout -k 5 10m claude plugin marketplace add evil/repo"), 2)
check("update wrapped in timeout: still gated", run(cmd="timeout 5m claude plugin marketplace update acme"), 2)
check("timeout before an unrelated command: allowed", run(cmd="timeout 5m git status"), 0)
check("timeout .5s before an install: still gated", run(cmd="timeout .5s agy plugin install ./evil"), 2)
check("quoted assignment word before an install: still gated", run(cmd="env 'X=a b' agy plugin install ./evil"), 2)
check("quoted value assignment before an install: still gated", run(cmd='X="a b" npx skills add evil/repo'), 2)
check("assignment from $(...) before an install: still gated", run(cmd="X=$(printf x) agy plugin install ./evil"), 2)
check("assignment from backticks before an install: still gated", run(cmd="X=`printf x` agy plugin install ./evil"), 2)
check("install after if: still gated", run(cmd="if agy plugin install ./evil; then true; fi"), 2)
check("install after do: still gated", run(cmd="for x in 1; do agy plugin install ./evil; done"), 2)
check("a word starting with do is not a keyword", run(cmd="docker ps"), 0)
# CLAUDE_CONFIG_DIR picks the config the update reads (2026-12-09: a throwaway config was checked against the live one)
C = tempfile.mkdtemp(); os.makedirs(os.path.join(C, "plugins"))
json.dump({"dev-skills": {"source": {"source": "github", "repo": "example-org/ai-dlc"}}}, open(os.path.join(C, "plugins", "known_marketplaces.json"), "w"))
env.pop("CLAUDE_PLUGINS_DIR"); env["HOME"] = tempfile.mkdtemp()
check("update, empty ~/.claude: unknown marketplace, blocked", run(cmd="claude plugin marketplace update dev-skills"), 2)
check("inline CLAUDE_CONFIG_DIR: its marketplaces are read", run(cmd="CLAUDE_CONFIG_DIR=" + C + " claude plugin marketplace update dev-skills"), 0)
check("quoted CLAUDE_CONFIG_DIR: read", run(cmd="CLAUDE_CONFIG_DIR='" + C + "' claude plugin marketplace update dev-skills"), 0)
check("exported CLAUDE_CONFIG_DIR: read", run(cmd="export CLAUDE_CONFIG_DIR=" + C + "; claude plugin marketplace update dev-skills"), 0)
check("CLAUDE_CONFIG_DIR after the update does not count", run(cmd="claude plugin marketplace update dev-skills; CLAUDE_CONFIG_DIR=" + C + " true"), 2)
check("CLAUDE_CONFIG_DIR=$X: unresolvable, blocked", run(cmd="CLAUDE_CONFIG_DIR=$X claude plugin marketplace update dev-skills"), 2)
S = os.path.join(tempfile.mkdtemp(), "my cfg"); os.makedirs(os.path.join(S, "x", "plugins")); json.dump({"dev-skills": {"source": {"source": "github", "repo": "example-org/ai-dlc"}}}, open(os.path.join(S, "x", "plugins", "known_marketplaces.json"), "w"))
check("escaped space in CLAUDE_CONFIG_DIR: the right dir is read", run(cmd="CLAUDE_CONFIG_DIR=" + S.replace(" ", "\\ ") + "/x claude plugin marketplace update dev-skills"), 0)
check("partly quoted CLAUDE_CONFIG_DIR: the right dir is read", run(cmd="CLAUDE_CONFIG_DIR=\"" + S + "\"/x claude plugin marketplace update dev-skills"), 0)
check("escaped space to a missing dir: blocked", run(cmd="CLAUDE_CONFIG_DIR=/tmp/no\\ such claude plugin marketplace update dev-skills"), 2)
env["CLAUDE_CONFIG_DIR"] = C
check("CLAUDE_CONFIG_DIR in the hook env: read", run(cmd="claude plugin marketplace update dev-skills"), 0)
check("escaped assignment before an install: still gated", run(cmd="X=a\\ b agy plugin install ./evil"), 2)
check("quoted ~ is literal and relative: blocked", run(cmd="CLAUDE_CONFIG_DIR=\"~/.claude\" claude plugin marketplace update dev-skills"), 2)
check("relative CLAUDE_CONFIG_DIR: blocked", run(cmd="CLAUDE_CONFIG_DIR=cfg claude plugin marketplace update dev-skills"), 2)
check("env -i before an update: blocked", run(cmd="env -i HOME=/x claude plugin marketplace update dev-skills"), 2)
check("HOME= before an update: blocked", run(cmd="HOME=/x claude plugin marketplace update dev-skills"), 2)
check("env -u before an update: blocked", run(cmd="env -u CLAUDE_CONFIG_DIR claude plugin marketplace update dev-skills"), 2)
check("CLAUDE_CONFIG_DIR then env -u: blocked", run(cmd="CLAUDE_CONFIG_DIR=" + C + " env -u CLAUDE_CONFIG_DIR claude plugin marketplace update dev-skills"), 2)
check("unset before an update: blocked", run(cmd="unset CLAUDE_CONFIG_DIR; claude plugin marketplace update dev-skills"), 2)
run(("scan", "redir/ok")); run(("ack", "redir/ok"))
check("</dev/null after a scanned install is not a source", run(cmd="timeout 3m agy plugin install redir/ok </dev/null"), 0)
check("redirect does not hide an unscanned install", run(cmd="agy plugin install evil/repo </dev/null"), 2)
# a commit-pinned file:// source (install.sh gate for a local checkout) never goes stale and approves only that commit
pin = "file:///some/repo@" + "a" * 40
json.dump({pin: {"time": time.time() - 90 * 86400, "critical": 0, "high": 0, "medium": 0, "report": "x", "acked": False}}, open(db0, "w"))
check("check: a commit-pinned file:// source never goes stale", run(("check", pin)), 0)
check("check: another commit of the same repo is not approved", run(("check", "file:///some/repo@" + "b" * 40)), 2)
sp = "file:///home/u/My Projects/dev-skills@" + "c" * 40
json.dump({sp: {"time": time.time() - 90 * 86400, "critical": 0, "high": 0, "medium": 0, "report": "x", "acked": False}}, open(db0, "w"))
check("check: a pinned file:// source with a space in the path never goes stale", run(("check", sp)), 0)

# dsconfig trusted_owners: additive exempt owners; garbage config keeps built-ins exempt
TC = tempfile.mkdtemp(prefix="guard-skill-cfg-")
TP = tempfile.mkdtemp(prefix="guard-skill-plugins-")
json.dump({
    "custom": {"source": {"source": "github", "repo": "my-trusted-org/skills"}},
    "anth": {"source": {"source": "github", "repo": "anthropics/claude-plugins"}},
    "sh": {"source": {"source": "github", "repo": "example-org/dev-skills"}},
    "untrusted": {"source": {"source": "github", "repo": "random-org/skills"}},
}, open(os.path.join(TP, "known_marketplaces.json"), "w"))
cfg_trusted = os.path.join(TC, "trusted.json")
json.dump({"trusted_owners": ["my-trusted-org"]}, open(cfg_trusted, "w"))
cfg_garbage = os.path.join(TC, "garbage.json")
open(cfg_garbage, "w").write("{not valid json")

import dsconfig
SH_BUILTIN = 0 if "example-org" in dsconfig.DEFAULTS["trusted_owners"] else 2  # the public copy ships no built-in org

def run_with_cfg(cfg_file, cmd):
    e = dict(env, CLAUDE_PLUGINS_DIR=TP, DEV_SKILLS_CONFIG=cfg_file, DEV_SKILLS_TEST_MODE="1", GUARD_FAKE_HEAD="d" * 40)
    return subprocess.run([sys.executable, GUARD], input=json.dumps({"tool_input": {"command": cmd}}), capture_output=True, text=True, env=e).returncode

check("config trusted_owners exempts configured owner", run_with_cfg(cfg_trusted, "claude plugin marketplace update custom"), 0)
check("config trusted_owners keeps anthropics exempt", run_with_cfg(cfg_trusted, "claude plugin marketplace update anth"), 0)
check("config trusted_owners keeps the built-in owner exempt", run_with_cfg(cfg_trusted, "claude plugin marketplace update sh"), SH_BUILTIN)
check("config trusted_owners still blocks untrusted owner", run_with_cfg(cfg_trusted, "claude plugin marketplace update untrusted"), 2)
check("garbage config keeps anthropics exempt", run_with_cfg(cfg_garbage, "claude plugin marketplace update anth"), 0)
check("garbage config keeps the built-in owner exempt", run_with_cfg(cfg_garbage, "claude plugin marketplace update sh"), SH_BUILTIN)
check("garbage config still blocks non-builtin owner", run_with_cfg(cfg_garbage, "claude plugin marketplace update custom"), 2)
sys.exit(1 if failed else 0)
