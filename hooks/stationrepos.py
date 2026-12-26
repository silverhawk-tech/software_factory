#!/usr/bin/env python3
"""stationrepos: the owner-edited registry of repos the station listener delegates to (issue 179).

File: ~/.config/dev-skills/station-repos.json (honours XDG_CONFIG_HOME), next to config.json:
  {"repos": [{"name": "example-app", "github": "example-org/example-app", "station_path": "~/Fullstack/example-app",
              "delegation_base": "develop", "label": "repo:example-app"}, ...]}
`label` is null for the one default target (an issue with no repo label), as ai-dlc is today.
Stdlib only: the listener service and `dsconfig.py repos` both import it. No file means BUILTIN.
"""
import json, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dsconfig

NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
LABEL_RE = re.compile(r"repo:[a-z0-9-]{1,50}")
GITHUB_RE = re.compile(r"([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100})")
BASE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}")
KEYS = ("name", "github", "station_path", "delegation_base", "label", "manager")
LIMITS = {"max_jobs": (0, 4), "max_jobs_per_repo": (1, 4)}
APP_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
TOP_KEYS = frozenset({"repos", "apps", *LIMITS})

# What the listener used before the registry (station_listener.py, launcher.py): nothing changes until the owner makes a file.
BUILTIN = [
    {"name": "ai-dlc", "github": "example-org/ai-dlc", "station_path": None, "delegation_base": "main", "label": None},
    {"name": "example-app", "github": "example-org/example-app", "station_path": "~/Fullstack/example-app",
     "delegation_base": "develop", "label": "repo:example-app"},
]


def registry_path():
    base = os.environ.get("XDG_CONFIG_HOME")
    base = os.path.abspath(os.path.expanduser(base)) if base else os.path.abspath(os.path.expanduser("~/.config"))
    return os.path.join(base, "dev-skills", "station-repos.json")


def git_origin(path):
    """'owner/repo' of the checkout's origin remote, or None."""
    try:
        p = subprocess.run(["git", "-C", path, "remote", "get-url", "origin"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.fullmatch(r"(?:https://(?:[^@/\s]+@)?github\.com/|ssh://git@github\.com/|git@github\.com:)([^/\s]+)/([^/\s]+?)(?:\.git)?/?", p.stdout.strip()) if p.returncode == 0 else None
    return f"{m.group(1)}/{m.group(2)}" if m else None


def validate_entry(e, trusted_owners, check_fs=True, origin=git_origin):
    """-> (clean entry, None) or (None, reason). Every field is checked; station_path must be a git checkout whose origin is `github`."""
    if not isinstance(e, dict):
        return None, "entry is not an object"
    extra = set(e) - set(KEYS)
    if extra:
        return None, f"unknown field(s): {', '.join(sorted(map(str, extra)))}"
    name, gh, path, base, label, manager = (e.get(k) for k in KEYS)
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        return None, "name must be letters, digits, . _ - (max 64)"
    if "manager" in e and manager is not True:
        return None, "manager must be true when set (omit to turn off)"
    if manager is True and "." in name:
        return None, "managed repo name must not contain ."
    if not isinstance(gh, str) or not GITHUB_RE.fullmatch(gh):
        return None, "github must be owner/repo"
    if gh.split("/")[0].lower() not in {str(o).lower() for o in trusted_owners}:
        return None, f"github owner {gh.split('/')[0]!r} is not in trusted_owners"
    if not isinstance(base, str) or not BASE_RE.fullmatch(base) or ".." in base or base.endswith(("/", ".lock")):
        return None, "delegation_base is not a valid branch name"
    if label is not None and (not isinstance(label, str) or not LABEL_RE.fullmatch(label)):
        return None, "label must be repo:<a-z0-9-> or null"
    if path is not None and not isinstance(path, str):
        return None, "station_path must be a string"
    if path and not path.startswith(("/", "~")):
        return None, "station_path must be absolute (or start with ~)"  # a relative path would resolve against the service's directory
    if check_fs:
        if not path:
            return None, "station_path is missing"
        full = os.path.abspath(os.path.expanduser(path))
        if not os.path.isdir(full) or not os.path.exists(os.path.join(full, ".git")):
            return None, f"station_path is not a git checkout: {path}"
        o = origin(full)
        if o is None or o.lower() != gh.lower():
            return None, f"origin of {path} is {o or 'unknown'}, not {gh}"
    clean = {"name": name, "github": gh, "station_path": path, "delegation_base": base, "label": label}
    if manager is True:
        clean["manager"] = True
    return clean, None


def validate_all(entries, trusted_owners, check_fs=True, origin=git_origin):
    """-> (valid entries, [error strings]). Fail closed per entry; a duplicate name or label disables both, more than one null label disables all of them."""
    ok, errs = [], []
    for i, e in enumerate(entries if isinstance(entries, list) else []):
        c, why = validate_entry(e, trusted_owners, check_fs, origin)
        if why:
            errs.append(f"entry {i + 1} ({e.get('name') if isinstance(e, dict) else '?'}): {why}")
        else:
            ok.append(c)
    bad = set()
    for k in ("name", "label"):
        seen = {}
        for c in ok:
            v = c[k].lower() if isinstance(c[k], str) and k == "name" else c[k]
            if v is None:
                continue
            seen.setdefault(v, []).append(c["name"])
        for v, names in seen.items():
            if len(names) > 1:
                errs.append(f"duplicate {k} {v!r}: {', '.join(names)} disabled")
                bad.update(names)
    nulls = [c["name"] for c in ok if c["label"] is None]
    if len(nulls) > 1:
        errs.append(f"more than one default target (label null): {', '.join(nulls)} disabled")
        bad.update(nulls)
    return [c for c in ok if c["name"] not in bad], errs


def _no_dupes(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f"duplicate key {k!r}")
        d[k] = v
    return d


def _valid_limit(key, val):
    lo, hi = LIMITS[key]
    return type(val) is int and lo <= val <= hi


def limits(doc, last=None):
    """-> ({"max_jobs": int, "max_jobs_per_repo": int}, [error strings]).
    doc: file's top-level dict; {} = no file; None = unreadable.
    """
    prev = last if isinstance(last, dict) else {}
    fallbacks = {k: prev[k] if _valid_limit(k, prev.get(k)) else 1 for k in LIMITS}
    if not isinstance(doc, dict):
        return fallbacks, []
    out, errs = {}, []
    for k, (lo, hi) in LIMITS.items():
        if k not in doc:
            out[k] = 1
        elif _valid_limit(k, doc[k]):
            out[k] = doc[k]
        else:
            out[k] = fallbacks[k]
            errs.append(f"{k} must be an integer {lo}..{hi} (got {doc[k]!r})")
    for k in sorted(doc):
        if k not in TOP_KEYS and not (isinstance(k, str) and k.startswith("_")):
            errs.append(f"unknown top-level key {k!r}")
    return out, errs


def _valid_apps(val):
    return isinstance(val, list) and all(isinstance(x, str) and APP_RE.fullmatch(x) for x in val)


def apps(doc, last=None):
    """-> (list[str] | None, [error strings]).
    None means no app restriction (any app may start a job); [] means no app may start a job (no-app jobs stay allowed).
    doc: file's top-level dict; {} = no file; None = unreadable.
    """
    fallback = list(dict.fromkeys(x.lower() for x in last)) if _valid_apps(last) else None
    if not isinstance(doc, dict):
        return fallback, []
    if "apps" not in doc:
        return None, []
    val = doc["apps"]
    if _valid_apps(val):
        return list(dict.fromkeys(x.lower() for x in val)), []
    return fallback, [f"apps must be a list of app slugs (got {val!r})"]


def read_doc(path=None):
    """-> ('missing', None) | ('unreadable', reason) | ('ok', doc dict)."""
    path = path or registry_path()
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh, object_pairs_hook=_no_dupes)
    except FileNotFoundError:
        return "missing", None
    except (OSError, ValueError) as exc:
        return "unreadable", str(exc)[:200]
    if not isinstance(data, dict) or not isinstance(data.get("repos"), list):
        return "unreadable", 'expected {"repos": [...]}'
    return "ok", data


def read_file(path=None):
    """-> ('missing', None) | ('unreadable', reason) | ('ok', entries list)."""
    status, data = read_doc(path)
    return (status, data["repos"]) if status == "ok" else (status, data)


def write_file(entries, path=None):
    path = path or registry_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    status, data = read_doc(path)
    doc = dict(data) if status == "ok" else {}
    doc["repos"] = entries
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".station-repos.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(doc, indent=2) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


class Registry:
    """What the listener holds: the entries in force. refresh() is called every poll; a bad edit keeps the last valid copy."""

    def __init__(self, path=None, trusted_owners=None, builtin_paths=None, check_fs=True, origin=git_origin):
        self.path = path or registry_path()
        self.trusted = trusted_owners
        self.builtin_paths = builtin_paths or {}
        self.check_fs = check_fs
        self.origin = origin
        self.entries = None   # None until the first refresh
        self.doc = {}
        self.last_error = None

    def _owners(self):
        return self.trusted if self.trusted is not None else dsconfig.load()["trusted_owners"]

    def _builtin(self):
        out = []
        for b in BUILTIN:
            e = dict(b)
            e["station_path"] = self.builtin_paths.get(e["name"]) or e["station_path"]
            out.append(e)
        return out

    def refresh(self):
        """-> list of log lines for what changed (errors, a changed list)."""
        status, data = read_doc(self.path)
        msgs = []
        if status == "missing":
            self.doc = {}
            new, _ = validate_all(self._builtin(), self._owners(), False)  # no file: today's two repos; a missing checkout is just not available, as before
            errs = []
        elif status == "unreadable":
            self.doc = None
            new, errs = self.entries, [f"station-repos.json unreadable ({data}); " + ("keeping the last valid list" if self.entries else "no delegation until it is fixed")]
            if new is None:
                new = []
        else:
            self.doc = data
            new, errs = validate_all(data["repos"], self._owners(), self.check_fs, self.origin)
        err_txt = "; ".join(errs) if errs else None
        if err_txt and err_txt != self.last_error:
            msgs.append("station-repos: " + err_txt)
        self.last_error = err_txt
        if new != self.entries:
            msgs.append("station-repos: in force: " + (", ".join(e["name"] for e in new) or "none"))
            self.entries = new
        return msgs

    # lookups (entries must have been refreshed)
    def names(self):
        return {e["name"] for e in self.entries or []}

    def labels(self):
        return {e["label"] for e in self.entries or [] if e["label"]}

    def default(self):
        return next((e for e in self.entries or [] if e["label"] is None), None)

    def by_label(self, label):
        return next((e for e in self.entries or [] if e["label"] == label), None)

    def by_name(self, name):
        return next((e for e in self.entries or [] if e["name"] == name), None)


def main(argv):
    """dsconfig.py repos list|add|remove|manager|check -> exit code. Agents may run list and check only (hooks/guard-config.py)."""
    cmd = argv[0] if argv else ""
    path = registry_path()
    owners = dsconfig.load()["trusted_owners"]
    status, data = read_doc(path)
    if status == "unreadable" and cmd in ("add", "remove", "manager"):
        print(f"error: {path} is unreadable ({data}); fix it first", file=sys.stderr)
        return 1
    current = data["repos"] if status == "ok" else [dict(b, station_path=b["station_path"] or dsconfig.path("live_checkout")) for b in BUILTIN]  # the first add seeds the file with today's two repos
    if cmd == "list" and len(argv) == 1:
        print(f"# {path if status == 'ok' else 'built-in defaults (no file yet: ' + path + ')'}")
        for e in current if isinstance(current, list) else []:
            print(json.dumps(e))
        return 0 if status != "unreadable" else 1
    if cmd == "check" and len(argv) == 1:
        if status == "unreadable":
            print(f"unreadable: {data}")
            return 1
        reg = Registry(path=path, trusted_owners=owners)
        reg.refresh()
        _, errs = validate_all(current, owners)
        lim, lerrs = limits(data if status == "ok" else {})
        app_list, aerrs = apps(data if status == "ok" else {})
        errs = errs + lerrs + aerrs
        for e in reg.entries:
            print("accepted:", e["name"], e["github"], e["station_path"], e["delegation_base"], e["label"] or "(default target)")
        print(f"limits: max_jobs={lim['max_jobs']} max_jobs_per_repo={lim['max_jobs_per_repo']}")
        if app_list is not None:
            print("apps:", ", ".join(app_list) if app_list else "(none)")
        for er in errs:
            print("rejected:", er)
        return 1 if errs else 0
    if cmd == "add" and len(argv) >= 2:
        opts = {}
        it = iter(argv[2:])
        for flag in it:
            key = {"--github": "github", "--path": "station_path", "--base": "delegation_base", "--label": "label"}.get(flag)
            val = next(it, None)
            if key is None or val is None:
                print(f"error: bad option {flag}", file=sys.stderr)
                return 2
            opts[key] = val
        e = {"name": argv[1], "github": opts.get("github"), "station_path": opts.get("station_path"),
             "delegation_base": opts.get("delegation_base"), "label": opts.get("label", "repo:" + re.sub(r"[^a-z0-9-]", "-", argv[1].lower()))}
        if e["label"] == "null":
            e["label"] = None
        if any(isinstance(x, dict) and str(x.get("name", "")).lower() == argv[1].lower() and x.get("manager") is True for x in current):
            e["manager"] = True
        clean, why = validate_entry(e, owners)
        if why:
            print(f"error: {why}", file=sys.stderr)
            return 1
        rest = [x for x in current if not (isinstance(x, dict) and str(x.get("name", "")).lower() == clean["name"].lower())]
        _, errs = validate_all(rest + [clean], owners, check_fs=False)
        if errs:
            print("error: " + "; ".join(errs), file=sys.stderr)
            return 1
        write_file(rest + [clean], path)
        print(f"added {clean['name']}; now:")
        return main(["list"])
    if cmd == "remove" and len(argv) == 2:
        rest = [x for x in current if not (isinstance(x, dict) and str(x.get("name", "")).lower() == argv[1].lower())]
        if len(rest) == len(current):
            print(f"error: no repo named {argv[1]}", file=sys.stderr)
            return 1
        write_file(rest, path)
        print(f"removed {argv[1]}; now:")
        return main(["list"])
    if cmd == "manager" and len(argv) == 3 and argv[2] in ("on", "off"):
        name, want = argv[1], argv[2] == "on"
        idx = next((i for i, x in enumerate(current) if isinstance(x, dict) and str(x.get("name", "")).lower() == name.lower()), None)
        if idx is None:
            print(f"error: no repo named {name}", file=sys.stderr)
            return 1
        e = dict(current[idx])
        if want:
            e["manager"] = True
            clean, why = validate_entry(e, owners, check_fs=False)
            if why:
                print(f"error: {why}", file=sys.stderr)
                return 1
            updated = clean
        else:
            e.pop("manager", None)
            updated = e
        new_list = list(current)
        new_list[idx] = updated
        write_file(new_list, path)
        print(f"manager {argv[2]} for {updated.get('name', name)}; now:")
        return main(["list"])
    sys.stderr.write("Usage: dsconfig.py repos list | check | add <name> --github o/r --path <dir> --base <branch> [--label repo:x|null] | remove <name> | manager <name> on|off\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
