#!/usr/bin/env python3
"""Shared configuration loader and CLI for dev-skills."""
import copy
import json
import os
import re
import sys
import tempfile

DEFAULTS = {
    "agents": ["claude", "codex", "gemini"],
    "roles": {"manager": "claude", "implementer": "gemini", "reviewer": "codex"},
    "models": None,
    "live_checkout": "~/dev-skills",
    "resources_file": "~/.config/dev-skills/dev-resources.md",
    "projects_file": None,
    "prod": {
        "services": [],
        "doppler_configs": ["prd"],
        "command_patterns": [r"Promote\s+PROD", "promote-prod"],
    },
    "trusted_owners": ["anthropics"],
    "tracker": None,
    "retro": "ask",
}

_PATH_KEYS = ("live_checkout", "resources_file", "models", "projects_file")
_ROLE_KEYS = ("manager", "implementer", "reviewer")
_SERVICE_RE = re.compile(r"[\w.-]*\w")
_OWNER_RE = re.compile(r"[\w-]+")


def _test_override(env_path):
    """DEV_SKILLS_CONFIG is honoured only in tests: the config holds trusted_owners and live_checkout, which gate approvals, so a stray env var must not redirect it.
    Needs DEV_SKILLS_TEST_MODE=1 and a file under the system temp dir. Hooks inherit the harness env, which an agent's Bash `export` cannot change."""
    if os.environ.get("DEV_SKILLS_TEST_MODE") != "1":
        return False
    tmp = os.path.realpath(tempfile.gettempdir())
    return os.path.realpath(os.path.expanduser(env_path)).startswith(tmp + os.sep)


def config_path():
    """Return the resolved path to the dev-skills config.json file."""
    env_path = os.environ.get("DEV_SKILLS_CONFIG")
    if env_path and _test_override(env_path):
        return os.path.abspath(os.path.expanduser(env_path))
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        base = os.path.abspath(os.path.expanduser(xdg))
    else:
        base = os.path.abspath(os.path.expanduser(os.path.join("~", ".config")))
    return os.path.join(base, "dev-skills", "config.json")


def prefix():
    """Return the expanded current install prefix (~/.local/share/dev-skills/current or $DS_HOME/current)."""
    ds_home = os.environ.get("DS_HOME") or os.path.join("~", ".local", "share", "dev-skills")
    return os.path.join(os.path.abspath(os.path.expanduser(ds_home)), "current")


def _pairs(items):
    d = {}
    for k, v in items:
        if k in d:
            raise ValueError("duplicate key %r" % (k,))
        d[k] = v
    return d


def _merge_unique(user_items, default_items):
    out = []
    seen = set()
    for item in list(user_items) + list(default_items):
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _valid_regex(pattern):
    if not isinstance(pattern, str) or not pattern:
        return False
    try:
        re.compile(pattern)
        return True
    except re.error:
        return False


def derive_roles(agents):
    """Roles from the agents present. All three give DEFAULTS["roles"]; one agent fills every role (single-provider review)."""
    if not agents:
        return dict(DEFAULTS["roles"])
    first = lambda order: next((a for a in order if a in agents), agents[0])
    impl = first(("gemini", "codex", "claude"))
    others = [a for a in agents if a != impl]
    # shortcut: a lone gemini also manages (Gemini never manages by rule), nothing better exists, owner can set roles
    rev = next((a for a in ("codex", "claude", "gemini") if a in others), others[0] if others else impl)
    return {"manager": first(("claude", "codex", "gemini")), "implementer": impl, "reviewer": rev}


def review_plan(cfg=None):
    """How review runs: cross-provider (reviewer differs from the writer) or single-provider (same provider, a different and higher model)."""
    r = (cfg or load())["roles"]
    single = r["reviewer"] == r["implementer"]
    return {"mode": "single-provider" if single else "cross-provider", "writer": r["implementer"], "reviewer": r["reviewer"], "weaker": single}


def load():
    """Load config.json overlaid on DEFAULTS. Never raises."""
    cfg = copy.deepcopy(DEFAULTS)
    try:
        with open(config_path(), encoding="utf-8") as f:
            data = json.load(f, object_pairs_hook=_pairs)
    except Exception:
        return cfg

    if not isinstance(data, dict):
        return cfg

    try:
        if data.get("retro") == "auto":
            cfg["retro"] = "auto"

        if "agents" in data:
            v = data["agents"]
            if isinstance(v, list) and v and all(isinstance(x, str) and x.strip() for x in v):
                cfg["agents"] = _merge_unique([x.strip() for x in v], [])

        # same-provider review exists only when exactly one agent is configured
        single = len(cfg["agents"]) == 1
        cfg["roles"] = derive_roles(cfg["agents"])

        if "roles" in data:
            v = data["roles"]
            if isinstance(v, dict):
                cand = dict(cfg["roles"])
                ok = True
                for rk in _ROLE_KEYS:
                    if rk in v:
                        if isinstance(v[rk], str) and v[rk]:
                            cand[rk] = v[rk]
                        else:
                            ok = False
                            break
                if (
                    ok
                    and (single or cand["reviewer"] != cand["implementer"])
                    and all(rv in cfg["agents"] for rv in cand.values())
                ):
                    cfg["roles"] = cand

        for k in ("models", "projects_file", "tracker"):
            if k in data:
                v = data[k]
                if v is None or (isinstance(v, str) and v):
                    cfg[k] = v

        for k in ("live_checkout", "resources_file"):
            if k in data:
                v = data[k]
                if isinstance(v, str) and v:
                    cfg[k] = v

        if "trusted_owners" in data and isinstance(data["trusted_owners"], list):
            valid = [
                x
                for x in data["trusted_owners"]
                if isinstance(x, str) and _OWNER_RE.fullmatch(x)
            ]
            cfg["trusted_owners"] = _merge_unique(valid, DEFAULTS["trusted_owners"])

        if "prod" in data and isinstance(data["prod"], dict):
            p = data["prod"]
            if "services" in p and isinstance(p["services"], list):
                valid = [
                    x
                    for x in p["services"]
                    if isinstance(x, str) and _SERVICE_RE.fullmatch(x)
                ]
                cfg["prod"]["services"] = _merge_unique(valid, DEFAULTS["prod"]["services"])
            if "doppler_configs" in p and isinstance(p["doppler_configs"], list):
                valid = [
                    x
                    for x in p["doppler_configs"]
                    if isinstance(x, str) and _SERVICE_RE.fullmatch(x)
                ]
                cfg["prod"]["doppler_configs"] = _merge_unique(
                    valid, DEFAULTS["prod"]["doppler_configs"]
                )
            if "command_patterns" in p and isinstance(p["command_patterns"], list):
                valid = [x for x in p["command_patterns"] if _valid_regex(x)]
                cfg["prod"]["command_patterns"] = _merge_unique(
                    valid, DEFAULTS["prod"]["command_patterns"]
                )
    except Exception:
        return copy.deepcopy(DEFAULTS)

    return cfg


def _lookup(cfg, key):
    if key in cfg:
        return True, cfg[key]
    if "." in key:
        cur = cfg
        for part in key.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                return False, None
        return True, cur
    return False, None


def get(key, default=None):
    """Return the effective value for key (supports dotted subkeys)."""
    found, val = _lookup(load(), key)
    return val if found else default


def path(key):
    """Return the expanded absolute path for a path key, or None."""
    if key not in _PATH_KEYS:
        return None
    val = load().get(key)
    if not isinstance(val, str) or not val:
        return None
    return os.path.abspath(os.path.expanduser(val))


def _diff_from_defaults(cfg):
    out = {}
    for k, default_val in DEFAULTS.items():
        if k == "prod":
            prod_diff = {}
            for sk in ("services", "doppler_configs", "command_patterns"):
                extras = [x for x in cfg["prod"][sk] if x not in default_val[sk]]
                if extras:
                    prod_diff[sk] = extras
            if prod_diff:
                out["prod"] = prod_diff
        elif k == "trusted_owners":
            extras = [x for x in cfg["trusted_owners"] if x not in default_val]
            if extras:
                out["trusted_owners"] = extras
        else:
            if cfg[k] != default_val:
                out[k] = cfg[k]
    return out


def _write_atomic(target_path, data):
    parent = os.path.dirname(os.path.abspath(target_path))
    if os.path.islink(parent):
        raise SystemExit("error: refusing to write through a symlinked config directory: %s" % parent)
    os.makedirs(parent, mode=0o700, exist_ok=True)
    os.chmod(parent, 0o700)
    fd, tmp_path = tempfile.mkstemp(prefix=".config.", suffix=".tmp", dir=parent)
    try:
        os.chmod(tmp_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target_path)
        os.chmod(target_path, 0o600)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _prompt(label, default_str):
    try:
        raw = input("%s [%s]: " % (label, default_str))
    except EOFError:
        return ""
    return raw.strip()


def _parse_csv(raw):
    return [x.strip() for x in raw.split(",") if x.strip()]


def _cmd_configure(yes=False, dry_run=False):
    target = config_path()
    cur = load()

    if yes:
        if os.path.exists(target):
            print("config already exists: %s (left unchanged)" % target)
            return 0
        diff = _diff_from_defaults(cur)
        if dry_run:
            print(json.dumps(diff, indent=2))
            return 0
        _write_atomic(target, diff)
        print("wrote %s" % target)
        return 0

    new_cfg = copy.deepcopy(cur)

    raw = _prompt("agents (comma list)", ",".join(cur["agents"]))
    if raw:
        items = _merge_unique(_parse_csv(raw), [])
        if not items:
            sys.stderr.write("error: agents must not be empty\n")
            return 1
        new_cfg["agents"] = items

    roles = dict(cur["roles"])
    for rk in _ROLE_KEYS:
        raw = _prompt("roles.%s" % rk, roles[rk])
        if raw:
            roles[rk] = raw
    if roles["reviewer"] == roles["implementer"] and len(new_cfg["agents"]) > 1:
        sys.stderr.write("error: roles.reviewer must differ from roles.implementer\n")
        return 1
    for rk, rv in roles.items():
        if rv not in new_cfg["agents"]:
            sys.stderr.write("error: roles.%s (%s) must be in agents\n" % (rk, rv))
            return 1
    new_cfg["roles"] = roles

    for k in ("models", "projects_file", "tracker"):
        cur_str = "" if cur[k] is None else str(cur[k])
        raw = _prompt("%s (empty or 'none' for null)" % k, cur_str or "none")
        if raw:
            new_cfg[k] = None if raw.lower() == "none" else raw

    for k in ("live_checkout", "resources_file"):
        raw = _prompt(k, cur[k])
        if raw:
            new_cfg[k] = raw

    raw = _prompt("prod.services (comma list)", ",".join(cur["prod"]["services"]))
    if raw:
        items = _parse_csv(raw)
        bad = [x for x in items if not _SERVICE_RE.fullmatch(x)]
        if bad:
            sys.stderr.write("error: invalid prod.services: %s\n" % ", ".join(bad))
            return 1
        new_cfg["prod"]["services"] = _merge_unique(items, DEFAULTS["prod"]["services"])

    raw = _prompt("prod.doppler_configs (comma list)", ",".join(cur["prod"]["doppler_configs"]))
    if raw:
        items = _parse_csv(raw)
        new_cfg["prod"]["doppler_configs"] = _merge_unique(
            items, DEFAULTS["prod"]["doppler_configs"]
        )

    raw = _prompt("prod.command_patterns (comma list)", ",".join(cur["prod"]["command_patterns"]))
    if raw:
        items = _parse_csv(raw)
        bad = [x for x in items if not _valid_regex(x)]
        if bad:
            sys.stderr.write("error: invalid regex in prod.command_patterns: %s\n" % ", ".join(bad))
            return 1
        new_cfg["prod"]["command_patterns"] = _merge_unique(
            items, DEFAULTS["prod"]["command_patterns"]
        )

    raw = _prompt("trusted_owners (comma list)", ",".join(cur["trusted_owners"]))
    if raw:
        items = _parse_csv(raw)
        bad = [x for x in items if not _OWNER_RE.fullmatch(x)]
        if bad:
            sys.stderr.write("error: invalid trusted_owners: %s\n" % ", ".join(bad))
            return 1
        new_cfg["trusted_owners"] = _merge_unique(items, DEFAULTS["trusted_owners"])

    diff = _diff_from_defaults(new_cfg)
    if dry_run:
        print(json.dumps(diff, indent=2))
        return 0
    _write_atomic(target, diff)
    print("wrote %s" % target)
    return 0


def _usage():
    sys.stderr.write(
        "Usage:\n"
        "  python3 hooks/dsconfig.py get <key>\n"
        "  python3 hooks/dsconfig.py show\n"
        "  python3 hooks/dsconfig.py review      (prints the review plan as JSON)\n"
        "  python3 hooks/dsconfig.py configure [--yes] [--dry-run]\n"
        "  python3 hooks/dsconfig.py repos list|check|add <name> --github o/r --path <dir> --base <branch>|remove <name>|manager <name> on|off\n"
    )


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if not args:
        _usage()
        return 2
    cmd = args[0]
    if cmd == "show":
        if len(args) != 1:
            _usage()
            return 2
        print(json.dumps(load(), indent=2))
        return 0
    if cmd == "review":
        print(json.dumps(review_plan()))
        return 0
    if cmd == "get":
        if len(args) != 2:
            _usage()
            return 2
        key = args[1]
        if key in _PATH_KEYS:
            val = path(key)
            if val is not None:
                print(val)
            return 0
        found, val = _lookup(load(), key)
        if not found:
            sys.stderr.write("error: unknown key: %s\n" % key)
            return 1
        if isinstance(val, (list, dict)):
            print(json.dumps(val))
        elif val is not None:
            print(val)
        return 0
    if cmd == "repos":  # station listener repo registry (issue 179); add/remove/manager are owner-only (guard-config.py)
        import stationrepos
        return stationrepos.main(args[1:])
    if cmd == "configure":
        yes = False
        dry_run = False
        for flag in args[1:]:
            if flag == "--yes":
                yes = True
            elif flag == "--dry-run":
                dry_run = True
            else:
                sys.stderr.write("error: unknown flag: %s\n" % flag)
                return 2
        return _cmd_configure(yes=yes, dry_run=dry_run)
    _usage()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
