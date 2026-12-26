#!/usr/bin/env python3
"""Self-check for the station repo registry (issue 179): validation, reload, the `dsconfig.py repos` command and its guard. Run: python3 hooks/test_stationrepos.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stationrepos as sr

fails = 0
def check(name, got, want):
    global fails
    ok = got == want; fails += not ok
    print("PASS" if ok else "FAIL", name, "" if ok else f"want {want!r} got {got!r}")

home = tempfile.mkdtemp(prefix="sr-")
cfgdir = os.path.join(home, "xdg")
reg = os.path.join(cfgdir, "dev-skills", "station-repos.json")
ENV = dict(os.environ, XDG_CONFIG_HOME=cfgdir, HOME=home)
ENV.pop("DEV_SKILLS_CONFIG", None)
os.environ["XDG_CONFIG_HOME"] = cfgdir

def checkout(name, origin):
    d = os.path.join(home, name)
    subprocess.run(["git", "init", "-q", d], check=True)
    subprocess.run(["git", "-C", d, "remote", "add", "origin", f"https://github.com/{origin}.git"], check=True)
    return d
a, b = checkout("a", "example-org/alpha"), checkout("b", "example-org/beta")
def cli(*args):
    p = subprocess.run([sys.executable, os.path.join(HERE, "dsconfig.py"), "repos", *args], capture_output=True, text=True, env=ENV)
    return p.returncode, p.stdout + p.stderr

OWN = ["example-org"]
# the command reads trusted_owners from config: set it here, the public copy's default does not hold this owner
os.makedirs(os.path.dirname(reg))
with open(os.path.join(cfgdir, "dev-skills", "config.json"), "w") as fh:
    json.dump({"trusted_owners": OWN}, fh)
def E(**kw):
    e = {"name": "alpha", "github": "example-org/alpha", "station_path": a, "delegation_base": "main", "label": "repo:alpha"}
    e.update(kw); return e
def why(e, **kw): return sr.validate_entry(e, OWN, **kw)[1]

# validation
check("good entry", why(E()), None)
check("bad name", bool(why(E(name="a b"))), True)
check("bad github", bool(why(E(github="nope"))), True)
check("untrusted owner", "trusted_owners" in why(E(github="evil/alpha")), True)
check("bad label", bool(why(E(label="alpha"))), True)
check("bad base", bool(why(E(delegation_base="../x"))), True)
check("unknown field", "unknown" in why(E(extra=1)), True)
check("path not a checkout", "not a git checkout" in why(E(station_path=home)), True)
check("origin mismatch", "origin" in why(E(github="example-org/beta")), True)
check("null label is fine", why(E(label=None)), None)
check("relative station_path refused", "absolute" in why(E(station_path="a")), True)
ok, errs = sr.validate_all([E(), E(name="Alpha", label="repo:other")], OWN)
check("names differing only in case disable both", (ok, len(errs)), ([], 1))
for url, want in [("https://github.com/example-org/alpha.git", "example-org/alpha"), ("git@github.com:example-org/alpha.git", "example-org/alpha"),
                  ("https://evil.com/github.com/example-org/alpha.git", None), ("https://evilgithub.com/example-org/alpha", None),
                  ("https://github.com.evil.com/example-org/alpha", None)]:
    subprocess.run(["git", "-C", a, "remote", "set-url", "origin", url], check=True)
    check("origin " + url, sr.git_origin(a), want)
subprocess.run(["git", "-C", a, "remote", "set-url", "origin", "https://github.com/example-org/alpha.git"], check=True)
ok, errs = sr.validate_all([E(), E(), E(name="beta", station_path=b, github="example-org/beta", label="repo:alpha")], OWN)
check("duplicate name and label disable all involved", (ok, len(errs)), ([], 2))
ok, errs = sr.validate_all([E(label=None), E(name="beta", station_path=b, github="example-org/beta", label=None)], OWN)
check("two default targets disable both", (ok, len(errs)), ([], 1))
ok, errs = sr.validate_all([E(), E(name="beta", station_path="/nope", github="example-org/beta", label="repo:beta")], OWN)
check("one bad entry disables only itself", ([x["name"] for x in ok], len(errs)), (["alpha"], 1))

# no file: today's two repos
r = sr.Registry(path=reg, trusted_owners=OWN)
r.refresh()
check("no file keeps the two built-in repos", sorted(r.names()), sorted(["example-app", "ai-dlc"]))
check("built-in example-app label", r.labels(), {"repo:example-app"})

# owner command
rc, out = cli("add", "alpha", "--github", "example-org/alpha", "--path", a, "--base", "main")
check("add works with no code change", (rc, "alpha" in out), (0, True))
check("file written", [e["name"] for e in json.load(open(reg))["repos"]], ["ai-dlc", "example-app", "alpha"])
rc, out = cli("add", "beta", "--github", "example-org/beta", "--path", b, "--base", "develop", "--label", "repo:alpha")
check("add refuses a duplicate label", rc, 1)
rc, out = cli("add", "evil", "--github", "evil/x", "--path", a, "--base", "main")
check("add refuses an untrusted owner", rc, 1)
rc, out = cli("add", "alpha", "--github", "example-org/alpha", "--path", a, "--base", "develop")
check("add the same name replaces it", (rc, [e["delegation_base"] for e in json.load(open(reg))["repos"] if e["name"] == "alpha"]), (0, ["develop"]))
rc, out = cli("check")
check("check lists what the listener accepts", ("accepted: alpha" in out), True)
rc, out = cli("remove", "alpha")
check("remove works", (rc, "alpha" in [e["name"] for e in json.load(open(reg))["repos"]]), (0, False))
check("remove unknown fails", cli("remove", "ghost")[0], 1)
check("list works", cli("list")[0], 0)
check("no leftover temp files", [f for f in os.listdir(os.path.dirname(reg)) if f.startswith(".station-repos")], [])

# reload: add and drop with no restart, a bad edit keeps the last valid copy
sr.write_file([E()], reg)
r = sr.Registry(path=reg, trusted_owners=OWN)
check("first read", (r.refresh() != [], sorted(r.names())), (True, ["alpha"]))
sr.write_file([E(), E(name="beta", github="example-org/beta", station_path=b, label="repo:beta")], reg)
r.refresh()
check("repo added without a restart", sorted(r.names()), ["alpha", "beta"])
open(reg, "w").write("{not json")
msgs = r.refresh()
check("bad edit keeps the last valid copy", sorted(r.names()), ["alpha", "beta"])
check("bad edit is logged once", (len(msgs), r.refresh()), (1, []))
sr.write_file([E()], reg)
r.refresh()
check("repo dropped without a restart", sorted(r.names()), ["alpha"])
os.unlink(reg)
r.refresh()
check("file removed: built-ins again", sorted(r.names()), sorted(["example-app", "ai-dlc"]))
open(reg, "w").write("{not json")
r2 = sr.Registry(path=reg, trusted_owners=OWN)
r2.refresh()
check("unreadable file and no last copy: no repos", r2.names(), set())
open(reg, "w").write('{"repos": [], "repos": []}')
check("duplicate JSON keys make the file unreadable", sr.read_file(reg)[0], "unreadable")
open(reg, "w").write(json.dumps({"repos": [E()], "_note": "ignored", "_pending": [{"name": "x"}]}))
r2.refresh()
check("keys starting with _ are ignored", sorted(r2.names()), ["alpha"])

# limits: defaults, invalid values, typo keys, preservation across add/remove, check output
check("limits default on missing doc", sr.limits({}), ({"max_jobs": 1, "max_jobs_per_repo": 1}, []))
check("limits valid 2/1", sr.limits({"repos": [], "max_jobs": 2, "max_jobs_per_repo": 1}), ({"max_jobs": 2, "max_jobs_per_repo": 1}, []))
check("limits max_jobs 0 pauses", sr.limits({"repos": [], "max_jobs": 0}), ({"max_jobs": 0, "max_jobs_per_repo": 1}, []))
check("limits absent key resets to 1 even with last", sr.limits({"repos": []}, last={"max_jobs": 3, "max_jobs_per_repo": 2}), ({"max_jobs": 1, "max_jobs_per_repo": 1}, []))
check("limits unreadable keeps last", sr.limits(None, last={"max_jobs": 2, "max_jobs_per_repo": 2}), ({"max_jobs": 2, "max_jobs_per_repo": 2}, []))
check("limits unreadable with garbage last falls back to 1", sr.limits(None, last={"max_jobs": 99, "max_jobs_per_repo": True}), ({"max_jobs": 1, "max_jobs_per_repo": 1}, []))
check("limits unreadable with non-dict last falls back to 1", sr.limits(None, last="bad"), ({"max_jobs": 1, "max_jobs_per_repo": 1}, []))
for bad in ("2", -1, 5, 500, 2.5, True, None, []):
    lim0, errs0 = sr.limits({"repos": [], "max_jobs": bad})
    check(f"limits invalid max_jobs={bad!r} first read", (lim0["max_jobs"], len(errs0)), (1, 1))
    lim1, errs1 = sr.limits({"repos": [], "max_jobs": bad}, last={"max_jobs": 2, "max_jobs_per_repo": 1})
    check(f"limits invalid max_jobs={bad!r} keeps last", (lim1["max_jobs"], len(errs1)), (2, 1))
lim_pr0, errs_pr0 = sr.limits({"repos": [], "max_jobs_per_repo": 0}, last={"max_jobs": 2, "max_jobs_per_repo": 2})
check("limits max_jobs_per_repo=0 rejected and keeps last", (lim_pr0, len(errs_pr0)), ({"max_jobs": 1, "max_jobs_per_repo": 2}, 1))
lim_typo, errs_typo = sr.limits({"repos": [], "max_job": 2, "_note": "ok"})
check("limits typo key rejected, _note ignored", (lim_typo, len(errs_typo)), ({"max_jobs": 1, "max_jobs_per_repo": 1}, 1))

# place survives add and remove; check prints limits and rejects bad limits/typo
open(reg, "w").write(json.dumps({"repos": [E()], "max_jobs": 2, "max_jobs_per_repo": 1, "_note": "keep me"}))
rc, out = cli("add", "beta", "--github", "example-org/beta", "--path", b, "--base", "develop")
saved = json.load(open(reg))
check("add preserves max_jobs and _note", (rc, saved.get("max_jobs"), saved.get("max_jobs_per_repo"), saved.get("_note")), (0, 2, 1, "keep me"))
rc, out = cli("remove", "beta")
saved = json.load(open(reg))
check("remove preserves max_jobs and _note", (rc, saved.get("max_jobs"), saved.get("max_jobs_per_repo"), saved.get("_note")), (0, 2, 1, "keep me"))
rc, out = cli("check")
check("check prints valid limits and returns 0", (rc, "limits: max_jobs=2 max_jobs_per_repo=1" in out), (0, True))
open(reg, "w").write(json.dumps({"repos": [E()], "max_jobs": 5, "max_job": 2}))
rc, out = cli("check")
check("check rejects invalid limits and typo key", (rc, "rejected:" in out, "limits: max_jobs=1 max_jobs_per_repo=1" in out), (1, True, True))
r_doc = sr.Registry(path=reg, trusted_owners=OWN)
r_doc.refresh()
check("Registry.doc holds parsed dict", isinstance(r_doc.doc, dict) and r_doc.doc.get("max_jobs") == 5, True)
open(reg, "w").write("{broken")
r_doc.refresh()
check("Registry.doc is None when unreadable", r_doc.doc, None)
os.unlink(reg)
r_doc.refresh()
check("Registry.doc is {} when missing", r_doc.doc, {})

# the guard: agents may list and check, never add, remove or edit the file
G = os.path.join(HERE, "guard-config.py")
def gate(cmd, tool="Bash", **ti):
    p = subprocess.run([sys.executable, G], input=json.dumps({"tool_name": tool, "tool_input": dict({"command": cmd}, **ti)}), capture_output=True, text=True, env=ENV)
    return p.returncode
for c in ["python3 hooks/dsconfig.py repos add x --github o/r --path /p --base main", "python3 hooks/dsconfig.py repos remove x", "python3 hooks/dsconfig.py repos manager x on",
          "echo '{}' > ~/.config/dev-skills/station-repos.json", "sed -i s/a/b/ ~/.config/dev-skills/station-repos.json", "cp /tmp/x ~/.config/dev-skills/station-repos.json",
          "rm ~/.config/dev-skills/station-repos.json", "python3 hooks/stationrepos.py add x --github o/r", "python3 hooks/stationrepos.py remove x", "python3 hooks/stationrepos.py manager x off",
          "cd hooks && python3 -c 'import stationrepos; stationrepos.write_file([])'", f"echo x > {reg}", f"tee {reg} < /tmp/x", "python3 -c \"open('/home/u/.config/dev-skills/station-repos.json','w').write('x')\""]:
    check("guard blocks " + c[:50], gate(c), 2)
for c in ["python3 hooks/dsconfig.py repos list", "python3 hooks/dsconfig.py repos check", "cat ~/.config/dev-skills/station-repos.json", "jq .repos ~/.config/dev-skills/station-repos.json"]:
    check("guard allows " + c[:50], gate(c), 0)
check("guard blocks Write to the file", gate("", tool="Write", file_path="/home/u/.config/dev-skills/station-repos.json"), 2)
check("guard blocks Edit via XDG path", gate("", tool="Edit", file_path=reg), 2)

# manager flag (issue 197): on/off, off removes key, add keeps flag, non-boolean disables entry, dot in managed name rejected
check("manager true accepted", why(E(manager=True)), None)
for bad_m in (False, "true", 1, 0, None, [], {}):
    check(f"manager {bad_m!r} rejected", bool(why(E(manager=bad_m))), True)
check("dot in managed name rejected", bool(why(E(name="a.b", manager=True))), True)
check("dot in unmanaged name still allowed", why(E(name="a.b")), None)
sr.write_file([E()], reg)
rc, out = cli("manager", "alpha", "on")
check("repos manager on sets true", (rc, json.load(open(reg))["repos"][0].get("manager")), (0, True))
rc, out = cli("add", "alpha", "--github", "example-org/alpha", "--path", a, "--base", "develop")
alpha_entry = [e for e in json.load(open(reg))["repos"] if e["name"] == "alpha"][0]
check("repos add keeps manager flag", (rc, alpha_entry.get("manager"), alpha_entry.get("delegation_base")), (0, True, "develop"))
rc, out = cli("manager", "alpha", "off")
alpha_entry = [e for e in json.load(open(reg))["repos"] if e["name"] == "alpha"][0]
check("repos manager off removes key", (rc, "manager" in alpha_entry), (0, False))
sr.write_file([E(name="a.b")], reg)
rc, out = cli("manager", "a.b", "on")
check("repos manager on rejects dotted name", rc, 1)

# allowed source apps list (issue 276): missing, empty, valid, broken, unreadable, keeps last, preserved across add/remove, checked by check
check("apps missing returns None", sr.apps({}), (None, []))
check("apps empty returns []", sr.apps({"repos": [], "apps": []}), ([], []))
check("apps valid normalizes and dedups", sr.apps({"repos": [], "apps": ["Claude", "meta-muse-ai", "claude"]}), (["claude", "meta-muse-ai"], []))
check("apps absent resets to None even with last", sr.apps({"repos": []}, last=["claude"]), (None, []))
check("apps unreadable keeps last list", sr.apps(None, last=["claude"]), (["claude"], []))
check("apps unreadable keeps last empty list", sr.apps(None, last=[]), ([], []))
check("apps unreadable with garbage last falls back to None", sr.apps(None, last="bad"), (None, []))
for bad_apps in ("claude", None, 123, True, {}, [""], [123], ["bad app!"], [True]):
    a0, e0 = sr.apps({"repos": [], "apps": bad_apps})
    check(f"apps invalid {bad_apps!r} first read", (a0, len(e0)), (None, 1))
    a1, e1 = sr.apps({"repos": [], "apps": bad_apps}, last=["claude"])
    check(f"apps invalid {bad_apps!r} keeps last", (a1, len(e1)), (["claude"], 1))
    a2, e2 = sr.apps({"repos": [], "apps": bad_apps}, last=[])
    check(f"apps invalid {bad_apps!r} keeps empty last", (a2, len(e2)), ([], 1))
check("limits does not reject apps top-level key", sr.limits({"repos": [], "apps": ["claude"]}), ({"max_jobs": 1, "max_jobs_per_repo": 1}, []))
open(reg, "w").write(json.dumps({"repos": [E()], "apps": ["claude", "chatgpt-codex-connector"]}))
rc, out = cli("add", "beta", "--github", "example-org/beta", "--path", b, "--base", "develop")
check("add preserves apps", (rc, json.load(open(reg)).get("apps")), (0, ["claude", "chatgpt-codex-connector"]))
rc, out = cli("remove", "beta")
check("remove preserves apps", (rc, json.load(open(reg)).get("apps")), (0, ["claude", "chatgpt-codex-connector"]))
rc, out = cli("check")
check("check accepts valid apps", (rc, "apps: claude, chatgpt-codex-connector" in out), (0, True))
open(reg, "w").write(json.dumps({"repos": [E()], "apps": "claude"}))
rc, out = cli("check")
check("check rejects broken apps", (rc, "rejected:" in out), (1, True))

print("FAILED" if fails else "OK", fails)
sys.exit(1 if fails else 0)
