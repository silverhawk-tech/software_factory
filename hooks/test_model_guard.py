#!/usr/bin/env python3
"""Self-check for the stdin rule of model-guard (skills/delegation/model-guard.py). Run: python3 hooks/test_model_guard.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys, tempfile, time
guard = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "delegation", "model-guard.py")
state = tempfile.mkdtemp()
os.makedirs(os.path.join(state, "model-guard"))
json.dump({"time": time.time(), "new": []}, open(os.path.join(state, "model-guard", "stamp.json"), "w"))
env = dict(TMPDIR=os.environ["TMPDIR"], PATH=os.environ["PATH"], XDG_STATE_HOME=state)
def run(cmd):
    p = subprocess.run([sys.executable, guard], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}), capture_output=True, text=True, env=env)
    return p.returncode, p.stderr
M = "-m gpt-6.1-terra"
cases = [
    (f'codex exec {M} -o /tmp/o "task"', 2, "close stdin"),
    (f'codex exec {M} -o /tmp/o "task" </dev/null', 0, ""),
    (f'codex exec {M} \\\n  -o /tmp/o "a; b" </dev/null', 0, ""),
    (f'cat brief | codex exec {M} -', 0, ""),
    (f'codex exec {M} - < brief.md', 0, ""),
    (f'echo go; codex exec {M} -o /tmp/o "task" </dev/null', 0, ""),
    (f'codex exec {M} -o /tmp/o "a < b"', 2, "close stdin"),
    (f'codex exec {M} -o /tmp/o "task" && cat < f', 2, "close stdin"),
    (f'codex exec {M} -o /tmp/o "x; y" </dev/null 2>&1', 0, ""),
    ('ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o "t"', 0, ""),
    ('ai-delegator delegate agy --model=gemini-4-hydrogen-medium --out /tmp/o "t"', 0, ""),
    ('ai-delegator delegate agy --model gemini-helium-low --out /tmp/o "t"', 0, ""),
    ('ai-delegator delegate agy --model gemini-helium-medium --out /tmp/o "t"', 0, ""),
    ('ai-delegator delegate agy --model gemini-helium-high --out /tmp/o "t"', 0, ""),
    ('ai-delegator delegate agy --model gemini-helium-xhigh --out /tmp/o "t"', 2, "owner"),
    ('ai-delegator delegate codex --out /tmp/o "t"', 2, "explicit model"),
    ('ai-delegator delegate codex --model gpt-6.1-sol --out /tmp/o "t"', 2, "owner"),
    ('ai-delegator delegate codex --model gpt-6.3-astra --out /tmp/o "t"', 2, "owner"),
    ('ai-delegator delegate agy --model not-a-model --out /tmp/o "t"', 2, "not a pinned agy model"),
    ('timeout 25m ai-delegator delegate codex --model gpt-6.1-sol --out /tmp/o "t"', 2, "owner"),
    ('timeout 25m ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o "t"', 0, ""),
    ('ai-delegator delegate codex --model gpt-6.1-terra --model gpt-6.1-sol --out /tmp/o "t"', 2, "owner"),
    ('agy models; ai-delegator delegate codex --model gpt-6.1-sol --out /tmp/o "t"', 2, "owner"),
    ('ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o "review; notes" --model gpt-6.1-sol', 2, "owner"),
    ('ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o t --model="gpt-6.1-sol"', 2, "owner"),
    ('ai-delegator delegate --model gpt-6.1-sol --out /tmp/o codex t', 2, "owner"),
    ('ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o "Review use of --model gpt-6.1-sol"', 0, ""),
    ('echo a && ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o t && git commit -m msg', 0, ""),
    ('ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o ";" --model gpt-6.1-sol', 2, "owner"),
    ('ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o t\n# c\nai-delegator delegate codex --model gpt-6.1-sol --out /tmp/o t', 2, "owner"),
    ('ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o t; ai-delegator delegate agy --model gemini-4-hydrogen-medium --out /tmp/p t', 0, ""),
    ('ai-delegator models codex --cwd /x', 0, ""),
    ('ai-delegator status codex --cwd /x', 0, ""),
]
bad = 0
for cmd, code, text in cases:
    rc, err = run(cmd)
    ok = rc == code and text in err
    bad += not ok
    print("ok  " if ok else "FAIL", repr(cmd), rc, err.strip()[:80])

# dsconfig models key: configured pins file used; unreadable configured file falls back to pins.json beside the hook
cfg_dir = tempfile.mkdtemp(prefix="model-guard-cfg-")
custom_pins = os.path.join(cfg_dir, "custom-pins.json")
json.dump({
    "stamp_max_age_hours": 12,
    "allowed": {"codex": ["custom-codex-model"], "agy": [], "claude": []},
    "ask_owner_first": [],
    "banned": ["banned-custom"],
    "known_not_adopted": [],
}, open(custom_pins, "w"))
cfg_ok = os.path.join(cfg_dir, "ok.json")
json.dump({"models": custom_pins}, open(cfg_ok, "w"))
null_pins = os.path.join(cfg_dir, "null-pins.json")
json.dump({"allowed": {"codex": ["gpt-6.1-sol"]}, "banned": None, "ask_owner_first": []}, open(null_pins, "w"))  # wrong types: must fall back, not crash
cfg_null = os.path.join(cfg_dir, "null.json")
json.dump({"models": null_pins}, open(cfg_null, "w"))
cfg_bad = os.path.join(cfg_dir, "bad.json")
json.dump({"models": os.path.join(cfg_dir, "missing-pins.json")}, open(cfg_bad, "w"))

cfg_cases = [
    (cfg_ok, 'ai-delegator delegate codex --model custom-codex-model --out /tmp/o "t"', 0, ""),
    (cfg_ok, 'ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o "t"', 2, "not a pinned codex model"),
    (cfg_ok, 'ai-delegator delegate codex --model banned-custom --out /tmp/o "t"', 2, "BANNED"),
    (cfg_null, 'ai-delegator delegate codex --model gpt-6.1-sol --out /tmp/o "t"', 2, "owner"),
    (cfg_bad, 'ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o "t"', 0, ""),
    (cfg_bad, 'ai-delegator delegate codex --model gpt-6.1-sol --out /tmp/o "t"', 2, "owner"),
]
for cfg_file, cmd, code, text in cfg_cases:
    e = dict(env, DEV_SKILLS_CONFIG=cfg_file, DEV_SKILLS_TEST_MODE="1")
    p = subprocess.run([sys.executable, guard], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}), capture_output=True, text=True, env=e)
    ok = p.returncode == code and text in p.stderr
    bad += not ok
    print("ok  " if ok else "FAIL", "cfg", os.path.basename(cfg_file), repr(cmd), p.returncode, p.stderr.strip()[:80])

# issue 142: families.<mid>.current is enforced; older version of a mid family refused, frontier/weaker/no-current untouched
fam = {"gpt-terra": {"match": r"gpt-(?P<v>\d+(?:[.-]\d+)*)-terra", "tier": "mid", "current": "gpt-6.2-terra"},
       "gpt-luna": {"match": r"gpt-(?P<v>\d+(?:[.-]\d+)*)-luna", "tier": "weaker", "current": "gpt-6.1-luna"},
       "gpt-zed": {"match": r"gpt-(?P<v>\d+(?:[.-]\d+)*)-zed", "tier": "mid"}}
def pins_with(families):
    d = {"stamp_max_age_hours": 12, "allowed": {"codex": ["gpt-6.1-terra", "gpt-6.2-terra", "gpt-6-luna", "gpt-6.1-luna", "gpt-6-zed", "gpt-6.1-zed"], "agy": [], "claude": []},
         "ask_owner_first": [], "banned": [], "known_not_adopted": []}
    if families is not None: d["families"] = families
    f = os.path.join(cfg_dir, "fam%d.json" % len(os.listdir(cfg_dir))); json.dump(d, open(f, "w"))
    c = f + ".cfg"; json.dump({"models": f}, open(c, "w")); return c
cfg_cur, cfg_none, cfg_junk = pins_with(fam), pins_with(None), pins_with({"x": {"match": "(", "tier": "mid", "current": "gpt-6.2-terra"}})
def dl(m): return "ai-delegator delegate codex --model %s --out /tmp/o t" % m
for cfg_file, cmd, code, text in [
    (cfg_cur, dl("gpt-6.1-terra"), 2, "gpt-6.2-terra"),   # older mid version: refused, names current
    (cfg_cur, dl("gpt-6.2-terra"), 0, ""),                 # current passes
    (cfg_cur, dl("gpt-6-luna"), 0, ""),                    # weaker family keeps both versions
    (cfg_cur, dl("gpt-6.1-luna"), 0, ""),
    (cfg_cur, dl("gpt-6-zed"), 0, ""),                     # mid family without current: today's behavior
    (cfg_none, dl("gpt-6.1-terra"), 0, ""),                # no families at all: today's behavior
    (cfg_junk, dl("gpt-6.1-terra"), 0, ""),                # broken family entry never crashes the guard
]:
    e = dict(env, DEV_SKILLS_CONFIG=cfg_file, DEV_SKILLS_TEST_MODE="1")
    p = subprocess.run([sys.executable, guard], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}), capture_output=True, text=True, env=e)
    ok = p.returncode == code and text in p.stderr
    bad += not ok
    print("ok  " if ok else "FAIL", "current", os.path.basename(cfg_file), repr(cmd[:60]), p.returncode, p.stderr.strip()[:80])

# drift: the machine-read defaults line in models.md must equal each mid family's `current` in pins.json (repo copy and export overlay)
import re
for d in ("skills/delegation", "export/overlay/skills/delegation"):
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", d)
    if d.startswith("export/") and not os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "export")): continue  # skip only in the exported public tree (no export/ dir at all); in the source repo a missing overlay must fail
    pj = json.load(open(os.path.join(base, "pins.json")))
    line = re.search(r"(?m)^Current by family [^\n]*?\): (.*)$", open(os.path.join(base, "models.md"), encoding="utf-8").read())
    md = dict(x.split("=", 1) for x in line.group(1).split()) if line else None
    want = {k: f["current"] for k, f in pj["families"].items() if f["tier"] == "mid" and f.get("current")}
    ok = md == want and bool(want)
    bad += not ok
    print("ok  " if ok else "FAIL", "defaults line equals families.current in", d, "" if ok else "models.md=%s pins.json=%s" % (md, want))
sys.exit(1 if bad else 0)
