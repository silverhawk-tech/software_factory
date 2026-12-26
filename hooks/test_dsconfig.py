#!/usr/bin/env python3
"""Self-check for hooks/dsconfig.py and install.sh --configure. Run: python3 hooks/test_dsconfig.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile

HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HOOKS_DIR)
sys.path.insert(0, HOOKS_DIR)
import dsconfig  # noqa: E402

failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print("PASS" if ok else "FAIL", name, "expected", repr(want), "got", repr(got))


def run_cli(args, cfg_path, extra_env=None, stdin_text=""):
    env = dict(os.environ)
    env["DEV_SKILLS_CONFIG"] = cfg_path
    env["DEV_SKILLS_TEST_MODE"] = "1"
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, os.path.join(HOOKS_DIR, "dsconfig.py"), *args],
        input=stdin_text,
        capture_output=True,
        text=True,
        env=env,
    )


tmp = tempfile.mkdtemp(prefix="test-dsconfig-")
os.environ["DEV_SKILLS_TEST_MODE"] = "1"
orig_cfg_env = os.environ.get("DEV_SKILLS_CONFIG")
orig_ds_home = os.environ.get("DS_HOME")
unreadable_file = None

try:
    # 1. Missing file equals DEFAULTS, and load() returns a new dict
    missing = os.path.join(tmp, "does-not-exist", "config.json")
    os.environ["DEV_SKILLS_CONFIG"] = missing
    got = dsconfig.load()
    check("config-missing-falls-back-without-weakening", got, dsconfig.DEFAULTS)
    got["agents"].append("mutated")
    check("load() returns a fresh copy", dsconfig.load(), dsconfig.DEFAULTS)

    for value, expected in (("auto", "auto"), ("ask", "ask"), ("invalid", "ask"), (None, "ask")):
        config = os.path.join(tmp, "retro.json")
        with open(config, "w") as f:
            json.dump({"retro": value}, f)
        check("retro CLI " + str(value), run_cli(["get", "retro"], config).stdout.strip(), expected)

    # 2a. Unreadable: directory in place of file
    dir_as_file = os.path.join(tmp, "dir-config.json")
    os.makedirs(dir_as_file)
    os.environ["DEV_SKILLS_CONFIG"] = dir_as_file
    check("directory in place of file equals DEFAULTS", dsconfig.load(), dsconfig.DEFAULTS)

    # 2b. Unreadable: chmod 000
    unreadable_file = os.path.join(tmp, "chmod000.json")
    with open(unreadable_file, "w", encoding="utf-8") as f:
        json.dump({"tracker": "jira"}, f)
    os.chmod(unreadable_file, 0)
    os.environ["DEV_SKILLS_CONFIG"] = unreadable_file
    if os.geteuid() != 0:
        check("chmod 000 file equals DEFAULTS", dsconfig.load(), dsconfig.DEFAULTS)

    # 3. Bad JSON
    bad_json = os.path.join(tmp, "bad.json")
    with open(bad_json, "w", encoding="utf-8") as f:
        f.write("{not valid json")
    os.environ["DEV_SKILLS_CONFIG"] = bad_json
    check("bad JSON equals DEFAULTS", dsconfig.load(), dsconfig.DEFAULTS)

    # 3b. Non-object top level
    non_obj = os.path.join(tmp, "list.json")
    with open(non_obj, "w", encoding="utf-8") as f:
        json.dump(["a", "b"], f)
    os.environ["DEV_SKILLS_CONFIG"] = non_obj
    check("non-object top level equals DEFAULTS", dsconfig.load(), dsconfig.DEFAULTS)

    # 4. Wrong-typed key falls back (valid sibling keys still apply)
    wrong_type = os.path.join(tmp, "wrong-type.json")
    with open(wrong_type, "w", encoding="utf-8") as f:
        json.dump(
            {
                "agents": "claude",
                "live_checkout": 123,
                "prod": "not-a-dict",
                "trusted_owners": "not-a-list",
                "tracker": "github",
            },
            f,
        )
    os.environ["DEV_SKILLS_CONFIG"] = wrong_type
    cfg = dsconfig.load()
    check("wrong-typed agents falls back", cfg["agents"], dsconfig.DEFAULTS["agents"])
    check("wrong-typed live_checkout falls back", cfg["live_checkout"], dsconfig.DEFAULTS["live_checkout"])
    check("wrong-typed prod falls back", cfg["prod"], dsconfig.DEFAULTS["prod"])
    check("wrong-typed trusted_owners falls back", cfg["trusted_owners"], dsconfig.DEFAULTS["trusted_owners"])
    check("valid tracker still applied", cfg["tracker"], "github")

    # 5. Unknown key ignored
    unknown_key = os.path.join(tmp, "unknown.json")
    with open(unknown_key, "w", encoding="utf-8") as f:
        json.dump({"unknown_field": "x", "tracker": "linear"}, f)
    os.environ["DEV_SKILLS_CONFIG"] = unknown_key
    cfg = dsconfig.load()
    check("unknown key not in loaded config", "unknown_field" in cfg, False)
    check("known key preserved alongside unknown key", cfg["tracker"], "linear")

    # 6. Duplicate key gives defaults
    dup_key = os.path.join(tmp, "dup.json")
    with open(dup_key, "w", encoding="utf-8") as f:
        f.write('{"tracker": "github", "tracker": "jira"}')
    os.environ["DEV_SKILLS_CONFIG"] = dup_key
    check("duplicate key gives DEFAULTS", dsconfig.load(), dsconfig.DEFAULTS)

    # 7. prod and trusted_owners additive (user entry added, defaults still present, invalid entries dropped)
    additive = os.path.join(tmp, "additive.json")
    with open(additive, "w", encoding="utf-8") as f:
        json.dump(
            {
                "prod": {
                    "services": ["my-prod-app", "bad-service-"],
                    "doppler_configs": ["prod_eu"],
                    "command_patterns": ["my-deploy", "[invalid-regex"],
                },
                "trusted_owners": ["my-org", "bad owner!"],
            },
            f,
        )
    os.environ["DEV_SKILLS_CONFIG"] = additive
    cfg = dsconfig.load()
    check("prod.services keeps valid and drops invalid", cfg["prod"]["services"], ["my-prod-app"])
    check("prod.doppler_configs has user entry", "prod_eu" in cfg["prod"]["doppler_configs"], True)
    check("prod.doppler_configs keeps default", "prd" in cfg["prod"]["doppler_configs"], True)
    check("prod.command_patterns has valid user regex", "my-deploy" in cfg["prod"]["command_patterns"], True)
    check("prod.command_patterns drops invalid regex", "[invalid-regex" in cfg["prod"]["command_patterns"], False)
    check(
        "prod.command_patterns keeps defaults",
        all(p in cfg["prod"]["command_patterns"] for p in dsconfig.DEFAULTS["prod"]["command_patterns"]),
        True,
    )
    check("trusted_owners has valid user entry", "my-org" in cfg["trusted_owners"], True)
    check("trusted_owners drops invalid entry", "bad owner!" in cfg["trusted_owners"], False)
    check(
        "trusted_owners keeps defaults",
        all(o in cfg["trusted_owners"] for o in dsconfig.DEFAULTS["trusted_owners"]),
        True,
    )

    # 8. roles with reviewer == implementer (or value not in agents) gives default
    bad_roles = os.path.join(tmp, "bad-roles.json")
    with open(bad_roles, "w", encoding="utf-8") as f:
        json.dump({"roles": {"manager": "claude", "implementer": "codex", "reviewer": "codex"}}, f)
    os.environ["DEV_SKILLS_CONFIG"] = bad_roles
    check("roles reviewer == implementer gives default", dsconfig.load()["roles"], dsconfig.DEFAULTS["roles"])

    bad_roles_agent = os.path.join(tmp, "bad-roles-agent.json")
    with open(bad_roles_agent, "w", encoding="utf-8") as f:
        json.dump(
            {
                "agents": ["claude", "codex"],
                "roles": {"manager": "claude", "implementer": "gemini", "reviewer": "codex"},
            },
            f,
        )
    os.environ["DEV_SKILLS_CONFIG"] = bad_roles_agent
    check("roles value not in agents falls back to the derived roles", dsconfig.load()["roles"], dsconfig.derive_roles(["claude", "codex"]))

    # 9. configure --yes --dry-run writes nothing
    dry_cfg = os.path.join(tmp, "dry-dir", "config.json")
    p = run_cli(["configure", "--yes", "--dry-run"], dry_cfg)
    check("configure --yes --dry-run exits 0", p.returncode, 0)
    check("configure --yes --dry-run writes no file", os.path.exists(dry_cfg), False)
    check("configure --yes --dry-run creates no dir", os.path.exists(os.path.dirname(dry_cfg)), False)

    # 10. configure --yes creates a 0600 file in a 0700 dir, and second run leaves it alone
    real_dir = os.path.join(tmp, "real-dir")
    real_cfg = os.path.join(real_dir, "config.json")
    p = run_cli(["configure", "--yes"], real_cfg)
    check("configure --yes exits 0", p.returncode, 0)
    check("configure --yes creates file", os.path.isfile(real_cfg), True)
    dir_mode = stat.S_IMODE(os.stat(real_dir).st_mode)
    file_mode = stat.S_IMODE(os.stat(real_cfg).st_mode)
    check("configure --yes dir mode 0700", oct(dir_mode), oct(0o700))
    check("configure --yes file mode 0600", oct(file_mode), oct(0o600))
    with open(real_cfg, "w", encoding="utf-8") as f:
        json.dump({"tracker": "github"}, f)
    p2 = run_cli(["configure", "--yes"], real_cfg)
    check("configure --yes existing file exits 0", p2.returncode, 0)
    with open(real_cfg, encoding="utf-8") as f:
        check("configure --yes leaves existing file alone", json.load(f), {"tracker": "github"})

    # 11. get live_checkout expands ~
    p = run_cli(["get", "live_checkout"], missing)
    check("get live_checkout exits 0", p.returncode, 0)
    expected_live = os.path.abspath(os.path.expanduser(dsconfig.DEFAULTS["live_checkout"]))
    check("get live_checkout expands ~", p.stdout.strip(), expected_live)
    check("get live_checkout has no ~", "~" in p.stdout.strip(), False)

    # 11b. prefix() respects DS_HOME
    os.environ["DS_HOME"] = os.path.join(tmp, "ds-home")
    check("prefix() respects DS_HOME", dsconfig.prefix(), os.path.join(tmp, "ds-home", "current"))

    # 12. install.sh --configure --dry-run exits 0 with DEV_SKILLS_CONFIG pointing at a temp file and writes nothing
    inst_cfg = os.path.join(tmp, "install-cfg-dir", "config.json")
    env = dict(os.environ)
    env["DEV_SKILLS_CONFIG"] = inst_cfg
    env["DEV_SKILLS_TEST_MODE"] = "1"
    p = subprocess.run(
        ["bash", os.path.join(REPO_ROOT, "install.sh"), "--configure", "--dry-run"],
        input="",
        capture_output=True,
        text=True,
        env=env,
    )
    check("install.sh --configure --dry-run exits 0", p.returncode, 0)
    check("install.sh --configure --dry-run writes nothing", os.path.exists(inst_cfg), False)

    # 13. review plan: owner setup (three providers) is unchanged; one provider reviews itself on another model; explicit override
    def with_cfg(name, data):
        fp = os.path.join(tmp, name)
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.environ["DEV_SKILLS_CONFIG"] = fp
        return dsconfig.load()

    os.environ["DEV_SKILLS_CONFIG"] = os.path.join(tmp, "missing-review.json")
    check("owner setup (no config): roles are the defaults", dsconfig.load()["roles"], dsconfig.DEFAULTS["roles"])
    check("owner setup: cross-provider, codex reviews gemini", dsconfig.review_plan(), {"mode": "cross-provider", "writer": "gemini", "reviewer": "codex", "weaker": False})
    c = with_cfg("owner-explicit.json", {"agents": ["claude", "codex", "gemini"], "roles": dsconfig.DEFAULTS["roles"]})
    check("owner setup (explicit config): same plan", (c["roles"], dsconfig.review_plan(c)["mode"]), (dsconfig.DEFAULTS["roles"], "cross-provider"))
    c = with_cfg("owner-reviewer-same.json", {"roles": {"implementer": "codex", "reviewer": "codex"}})
    check("owner setup: reviewer == implementer still refused", c["roles"], dsconfig.DEFAULTS["roles"])
    for a in ("claude", "codex", "gemini"):
        c = with_cfg("one-%s.json" % a, {"agents": [a]})
        check("one provider (%s): every role is it, single-provider" % a, (set(c["roles"].values()), dsconfig.review_plan(c)["mode"], dsconfig.review_plan(c)["weaker"]), ({a}, "single-provider", True))
    c = with_cfg("one-bad-roles.json", {"agents": ["codex"], "roles": {"reviewer": "gemini"}})
    check("one provider with roles naming an absent agent: derived", set(c["roles"].values()), {"codex"})
    c = with_cfg("two.json", {"agents": ["claude", "codex"]})
    check("two providers: cross-provider, reviewer differs", (dsconfig.review_plan(c)["mode"], c["roles"]["reviewer"] != c["roles"]["implementer"]), ("cross-provider", True))
    c = with_cfg("override-single.json", {"review_mode": "single"})
    check("three agents + review_mode single: still cross-provider, roles unchanged", (dsconfig.review_plan(c)["mode"], c["roles"]), ("cross-provider", dsconfig.DEFAULTS["roles"]))
    c = with_cfg("two-single.json", {"agents": ["claude", "codex"], "review_mode": "single"})
    check("two agents + review_mode single: still cross-provider", dsconfig.review_plan(c)["mode"], "cross-provider")
    check("derive_roles: non-builtin agent reviews, never single", dsconfig.derive_roles(["foo", "claude"]), {"manager": "claude", "implementer": "claude", "reviewer": "foo"})
    check("derive_roles: empty list does not raise", dsconfig.derive_roles([]), dsconfig.DEFAULTS["roles"])
    c = with_cfg("partial-roles.json", {"agents": ["claude", "codex"], "roles": {"implementer": "gemini"}})
    check("roles naming an absent agent: derived, every role present", (c["roles"], all(r in c["agents"] for r in c["roles"].values())), (dsconfig.derive_roles(["claude", "codex"]), True))
    c = with_cfg("owner-bytes.json", {"agents": ["claude", "codex", "gemini"], "review_mode": "single"})
    check("owner three-provider config is byte-identical to DEFAULTS", json.dumps(c, sort_keys=True), json.dumps(dsconfig.DEFAULTS, sort_keys=True))
    os.environ["DEV_SKILLS_CONFIG"] = os.path.join(tmp, "missing-bytes.json")
    check("no config is byte-identical to DEFAULTS", json.dumps(dsconfig.load(), sort_keys=True), json.dumps(dsconfig.DEFAULTS, sort_keys=True))
    # tiers: every model id the models.md single-provider table names is pinned (allowed or ask-first), none invented
    import re
    md = open(os.path.join(REPO_ROOT, "skills", "delegation", "models.md"), encoding="utf-8").read()
    sec = md.split("## Single-provider review tiers", 1)[1].split("\n## ", 1)[0]
    rows = [l.split("|")[2:4] for l in sec.splitlines() if re.match(r"\| (Claude|Codex|Gemini)", l)]
    ids = set(re.findall(r"`([a-z0-9][a-z0-9.-]*)`", " ".join(c for r in rows for c in r)))
    pins = json.load(open(os.path.join(REPO_ROOT, "skills", "delegation", "pins.json")))
    pinned = {m for v in pins["allowed"].values() for m in v} | set(pins["ask_owner_first"])
    check("single-provider tier table names only pinned ids", sorted(ids - pinned), [])
    check("single-provider tier table names ids for all three providers", len(ids) >= 6, True)

finally:
    if unreadable_file and os.path.exists(unreadable_file):
        os.chmod(unreadable_file, 0o600)
    if orig_cfg_env is None:
        os.environ.pop("DEV_SKILLS_CONFIG", None)
    else:
        os.environ["DEV_SKILLS_CONFIG"] = orig_cfg_env
    if orig_ds_home is None:
        os.environ.pop("DS_HOME", None)
    else:
        os.environ["DS_HOME"] = orig_ds_home
    shutil.rmtree(tmp, ignore_errors=True)

sys.exit(1 if failed else 0)
