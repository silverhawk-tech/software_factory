#!/usr/bin/env python3
"""Self-check for guard-prod in a throwaway state folder (no real approval marker). Run: python3 hooks/test_guard_prod.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys, tempfile, time
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import testcfg; CFG = testcfg.use_fixture_policy()

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "guard-prod.py")
PROMOTE = "Promote " + "PROD"

CASES = [  # (command, owner go on file?, expected exit)
    ("doppler run -c prd -- node x.js --apply", False, 2),                    # PROD write, no go: blocked
    ("doppler run -c prd -- node x.js --apply", True, 0),                     # same with a fresh go: allowed
    ("doppler run -c prd -- node x.js --dry-run", False, 0),                  # PROD read: only logged
    ('doppler run -c prd -- psql -c "ALTER TABLE t ADD COLUMN x int"', False, 2),   # DDL counts as a write
    ("doppler run -c prd -- psql -f migration.sql", False, 2),
    ("doppler secrets set A=1 -c prd", False, 2),                             # PROD secret change
    ('gh workflow run "%s" -f commit=abc1234' % PROMOTE, False, 2),
    ('gh workflow run --ref main "%s"' % PROMOTE, False, 2),                  # flag before the name
    ("gh workflow run promote-prod.yml", False, 2),                           # workflow file name
    ("ls -la", False, 0),
    (None, False, 0),                                                         # no command: no crash
    # found by the Gemini Neon re-review (2026-11-23)
    ("doppler run -cprd -- node x.js --apply", False, 2),                     # attached -cprd
    ('doppler run -c "prd" -- node x.js --apply', False, 2),                  # quoted
    ("DOPPLER_CONFIG=prd doppler run -- node x.js --apply", False, 2),        # config from the environment
    ("doppler secrets -c prd set A=1", False, 2),                             # flag before set
    ("doppler run -c prd -- psql < migration.sql", False, 2),                 # SQL from stdin
    ("doppler run -c prd -- psql -fmigration.sql", False, 2),                 # attached -f
    ("doppler run -c prd -- node check-update.js --dry-run", False, 0),       # the word update in a file name is not SQL
    ('git commit -m "update example-app-prod-api notes"', False, 0),         # words in a message
    ("doppler run -c prd -- node x.js --apply", None, 2),                     # prod-go.json holds null: no go, no crash
    ("doppler run -c prd -- node x.js --apply", {"time": None}, 2),           # malformed go: no go, no crash
    ("doppler run -c prd -- node x.js --apply", {"time": 1}, 2),              # a go from 1970 is expired
    # found by the Gemini Neon round 3 (2026-11-23)
    ("export DOPPLER_CONFIG=prd\ndoppler run -- node x.js --apply", False, 2),  # config exported on an earlier line
    ("cat migration.sql | doppler run -c prd -- psql", False, 2),             # SQL from a pipe
    ("doppler run -c prd -- psql<migration.sql", False, 2),                   # unspaced stdin redirect
    ("doppler run -c prd -- psql -c '\\ir m.sql'", False, 2),                  # \ir runs a file
    ('doppler run -c prd -- psql -c "SELECT count(*) FROM users WHERE id < 100"', False, 0),  # < inside SQL is a comparison
    ('git commit -m "fix example-app-prod-api deploy"', False, 0),           # the word deploy in a message
    ("fly deploy -a example-app-prod-api", False, 2),
]
BAD = (123, ["x"])  # a command that is not text, a tool_input that is not an object

failed = 0
for cmd, go, want in CASES:
    d = tempfile.mkdtemp(); st = os.path.join(d, "model-guard"); os.makedirs(st)
    if go is not False: json.dump({"time": time.time(), "approved": "test"} if go is True else go, open(os.path.join(st, "prod-go.json"), "w"))  # True = fresh go; None/dict = malformed file
    p = subprocess.run([sys.executable, GUARD], input=json.dumps({"tool_input": {"command": cmd}}), capture_output=True, text=True, env=dict(TMPDIR=os.environ["TMPDIR"], PATH=os.environ["PATH"], XDG_STATE_HOME=d, DEV_SKILLS_CONFIG=CFG, DEV_SKILLS_TEST_MODE="1"))
    ok = p.returncode == want
    failed += not ok
    print(("PASS" if ok else "FAIL"), "expected", want, "got", p.returncode, "::", ("go " if go else "no-go ") + (cmd or repr(cmd))[:55])
for bad in BAD:  # odd input must never crash (exit 1 would let the command through)
    p = subprocess.run([sys.executable, GUARD], input=json.dumps({"tool_input": {"command": bad} if bad == 123 else bad}), capture_output=True, text=True, env=dict(TMPDIR=os.environ["TMPDIR"], PATH=os.environ["PATH"], XDG_STATE_HOME=tempfile.mkdtemp()))
    failed += p.returncode != 0
    print(("PASS" if p.returncode == 0 else "FAIL"), "odd input", repr(bad), "exit", p.returncode)

# dsconfig integration: additive services/doppler_configs/command_patterns; missing/unreadable/garbage config never weakens
cfg_dir = tempfile.mkdtemp(prefix="guard-prod-cfg-")
cfg_add = os.path.join(cfg_dir, "add.json")
with open(cfg_add, "w", encoding="utf-8") as _f:
    json.dump({"prod": {"services": ["custom-prod-svc"], "doppler_configs": ["prod_eu"], "command_patterns": ["custom-release"]}}, _f)
cfg_empty_prd = os.path.join(cfg_dir, "no-prd.json")
with open(cfg_empty_prd, "w", encoding="utf-8") as _f:
    json.dump({"prod": {"doppler_configs": []}}, _f)
cfg_garbage = os.path.join(cfg_dir, "garbage.json")
with open(cfg_garbage, "w", encoding="utf-8") as _f:
    _f.write("{not valid json")
cfg_flag = os.path.join(cfg_dir, "flag.json")
with open(cfg_flag, "w", encoding="utf-8") as _f:
    json.dump({"prod": {"command_patterns": ["(?i)ship-it", "(?P<x>aaa)", "(?P<x>bbb)", "(?<=run )lookbehind", "^never-matches-here$", "workflow"]}}, _f)  # inline flag and a repeated group name: each pattern runs alone
cfg_missing = os.path.join(cfg_dir, "does-not-exist.json")
cfg_unreadable = os.path.join(cfg_dir, "unreadable-dir.json")
os.makedirs(cfg_unreadable)

CFG_CASES = [
    ("config service blocks without go", cfg_add, "fly deploy -a custom-prod-svc", False, 2),
    ("config service allowed with go", cfg_add, "fly deploy -a custom-prod-svc", True, 0),
    ("config doppler_configs blocks prod_eu", cfg_add, "doppler run -c prod_eu -- node x.js --apply", False, 2),
    ("config command_patterns blocks custom-release", cfg_add, "gh workflow run custom-release.yml", False, 2),
    ("config cannot remove prd (other config)", cfg_add, "doppler run -c prd -- node x.js --apply", False, 2),
    ("config cannot remove prd (empty list)", cfg_empty_prd, "doppler run -c prd -- node x.js --apply", False, 2),
    ("missing config keeps prd blocked", cfg_missing, "doppler run -c prd -- node x.js --apply", False, 2),
    ("unreadable config keeps prd blocked", cfg_unreadable, "doppler run -c prd -- node x.js --apply", False, 2),
    ("inline-flag pattern from config blocks a workflow run", cfg_flag, "gh workflow run SHIP-IT.yml", False, 2),
    ("a lookbehind pattern still sees the text before it", cfg_flag, "gh workflow run lookbehind.yml", False, 2),
    ("a pattern is searched after workflow run, not in it", cfg_flag, "gh workflow run other.yml", False, 0),
    ("a pattern does not match on the next line", cfg_flag, "gh workflow run other.yml\necho bbb", False, 0),
    ("repeated group names in config do not crash", cfg_flag, "gh workflow run bbb.yml", False, 2),
    ("inline-flag pattern in config does not crash: prd still blocked", cfg_flag, "doppler run -c prd -- node x.js --apply", False, 2),
    ("inline-flag pattern in config does not crash: Promote PROD still blocked", cfg_flag, 'gh workflow run "%s" -f commit=abc1234' % PROMOTE, False, 2),
    ("garbage config keeps prd blocked", cfg_garbage, "doppler run -c prd -- node x.js --apply", False, 2),
    ("garbage config keeps Promote PROD blocked", cfg_garbage, 'gh workflow run "%s" -f commit=abc1234' % PROMOTE, False, 2),
] + ([("garbage config keeps built-in service blocked", cfg_garbage, "fly deploy -a example-app-prod-api", False, 2)]
     if "example-app-prod-api" in open(os.path.join(HERE, "..", "reference", "projects.json")).read() else [])  # the built-in policy names the service only in the owner copy
for label, cfg_file, cmd, go, want in CFG_CASES:
    d = tempfile.mkdtemp(); st = os.path.join(d, "model-guard"); os.makedirs(st)
    if go:
        json.dump({"time": time.time(), "approved": "test"}, open(os.path.join(st, "prod-go.json"), "w"))
    p = subprocess.run(
        [sys.executable, GUARD],
        input=json.dumps({"tool_input": {"command": cmd}}),
        capture_output=True,
        text=True,
        env=dict(TMPDIR=os.environ["TMPDIR"], PATH=os.environ["PATH"], XDG_STATE_HOME=d, DEV_SKILLS_CONFIG=cfg_file, DEV_SKILLS_TEST_MODE="1"),
    )
    ok = p.returncode == want
    failed += not ok
    print(("PASS" if ok else "FAIL"), label, "expected", want, "got", p.returncode)
sys.exit(1 if failed else 0)
