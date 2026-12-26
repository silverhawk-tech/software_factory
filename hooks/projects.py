"""Central per-project policy loader (fail-closed)."""
import json
import os
import re
import sys

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "reference", "projects.json")
_LIST_KEYS = ("required", "stages", "deploy", "prod_services")
_KEYS = set(_LIST_KEYS) | {"release_base", "release_head", "qa", "docs_lane"}
SURFACES = ("web", "api", "worker", "mail", "job", "cli")
_QA_KEYS = {"level", "guidelines", "surfaces", "smoke_script", "envs", "real_env_required", "parts", "doppler"}


def _policy_path():
    try:
        _dir = os.path.dirname(os.path.abspath(__file__))
        if _dir not in sys.path:
            sys.path.insert(0, _dir)
        import dsconfig
        p = dsconfig.path("projects_file")
        if p:
            return p
    except Exception:
        pass
    return _PATH


def _pairs(items):  # a duplicate key could silently replace an earlier, stricter value
    d = {}
    for k, v in items:
        if k in d:
            raise ValueError("duplicate key %r" % (k,))
        d[k] = v
    return d


def _qa(repo, q):  # the optional QA kit block (skills/qa-setup); paths are repo-relative, read from the PR head by stage-record
    if not isinstance(q, dict) or set(q) - _QA_KEYS:
        raise ValueError("%s.qa must be an object with keys from %s" % (repo, sorted(_QA_KEYS)))
    if q.get("level", 0) not in (0, 1, 2) or isinstance(q.get("level"), bool):
        raise ValueError("%s.qa.level must be 0, 1 or 2" % (repo,))
    for k in ("guidelines", "surfaces", "smoke_script"):
        v = q.get(k)
        if k in q and not (isinstance(v, str) and v and not v.startswith(("/", "-")) and ".." not in v.split("/") and "\0" not in v):
            raise ValueError("%s.qa.%s must be a repo-relative path" % (repo, k))
    for k in ("envs", "real_env_required", "parts"):
        if k in q and not (isinstance(q[k], list) and all(isinstance(x, str) and x for x in q[k])):
            raise ValueError("%s.qa.%s must be a list of strings" % (repo, k))
    if "doppler" in q:  # where QA/smoke credentials live: only through `doppler run`, never a production config (owner rule 2026-12-13)
        d = q["doppler"]
        ok = isinstance(d, dict) and set(d) == {"project", "configs"} and isinstance(d["project"], str) and d["project"] and isinstance(d["configs"], dict) and d["configs"]
        ok = ok and all(isinstance(k, str) and k and isinstance(v, str) and v for k, v in d["configs"].items())
        if not ok:
            raise ValueError("%s.qa.doppler must be {project: str, configs: {env: config name}}" % (repo,))
        if any(re.search(r"prd|prod|live", s, re.I) for s in list(d["configs"]) + list(d["configs"].values())):
            raise ValueError("%s.qa.doppler: a production env or config is never allowed for QA" % (repo,))
        if set(d["configs"]) - {"dev", "stg", "preview"}:  # an allow-list for the env keys: anything else could be production under another name
            raise ValueError("%s.qa.doppler.configs: env keys must be from dev, stg, preview" % (repo,))
        try:
            import dsconfig
            prod_cfgs = {str(x).lower() for x in (dsconfig.get("prod.doppler_configs") or [])}
        except Exception:
            prod_cfgs = {"prd"}
        if prod_cfgs & {v.lower() for v in d["configs"].values()}:
            raise ValueError("%s.qa.doppler: a config listed in prod.doppler_configs is never allowed for QA" % (repo,))
    if not set(q.get("real_env_required", ())) <= set(SURFACES):
        raise ValueError("%s.qa.real_env_required: surfaces must be from %s" % (repo, list(SURFACES)))
    return dict(q, level=q.get("level", 0), envs=tuple(q.get("envs", ())), parts=tuple(q.get("parts", ())), real_env_required=tuple(q.get("real_env_required", ())))


def _docs_lane(repo, v):  # extra allow/never globs for the docs lane (hooks/lane.py); it can only add, so a built-in never-docs entry stays
    if not isinstance(v, dict) or set(v) - {"allow", "never"}:
        raise ValueError("%s.docs_lane must be an object with keys allow, never" % (repo,))
    for k, g in v.items():
        if not (isinstance(g, list) and all(isinstance(x, str) and x and not x.startswith(("/", "-")) and ".." not in x.split("/") and "\0" not in x for x in g)):
            raise ValueError("%s.docs_lane.%s must be a list of repo-relative globs" % (repo, k))
    return {k: tuple(g) for k, g in v.items()}


def load():
    """Load and validate reference/projects.json (or configured projects_file), returning repo -> normalized entry."""
    try:
        with open(_policy_path(), encoding="utf-8") as f:
            data = json.load(f, object_pairs_hook=_pairs)
    except (OSError, ValueError) as e:
        raise ValueError(str(e)) from e
    if not isinstance(data, dict):
        raise ValueError("projects.json top level must be an object")
    out = {}
    for repo, entry in data.items():
        if not isinstance(repo, str) or not isinstance(entry, dict):
            raise ValueError("entry for %r must be an object" % (repo,))
        if set(entry) - _KEYS:
            raise ValueError("%s: unknown key(s) %s" % (repo, sorted(set(entry) - _KEYS)))
        norm = dict(entry)
        for k in _LIST_KEYS:
            if k in norm:
                v = norm[k]
                if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                    raise ValueError("%s.%s must be a list of strings" % (repo, k))
                norm[k] = tuple(v)
        if "stages" in norm and not norm["stages"]:
            raise ValueError("%s.stages must not be empty" % (repo,))
        if not all(re.fullmatch(r"[\w.-]*\w", x) for x in norm.get("prod_services", ())):
            raise ValueError("%s.prod_services: names must be letters, digits, _ . - and end in a letter or digit" % (repo,))
        for k in ("release_base", "release_head"):  # a branch name never holds whitespace: such a value could match nothing and silently turn every release off
            if k in norm and (not isinstance(norm[k], str) or not norm[k] or any(c.isspace() for c in norm[k])):
                raise ValueError("%s.%s must be a non-empty string without whitespace" % (repo, k))
        if "release_head" in norm and "release_base" not in norm:
            raise ValueError("%s.release_head needs release_base (a head-branch prefix that makes a PR into release_base a release PR)" % (repo,))
        if "qa" in norm:
            norm["qa"] = _qa(repo, norm["qa"])
        if "docs_lane" in norm:
            norm["docs_lane"] = _docs_lane(repo, norm["docs_lane"])
        out[repo] = norm
    return out


def is_release(pol, base, head):
    """A release PR needs the owner's typed approval. With only release_base, every PR into that base is one (example-app: develop -> main).
    With release_head too, only a PR into that base whose head branch starts with it (ai-dlc has no develop: version bumps are release/vX, everyday PRs go to main)."""
    if "release_base" not in pol or base != pol["release_base"]: return False
    if "release_head" not in pol: return True
    return not (isinstance(head, str) and head) or head.startswith(pol["release_head"])  # an unknown head fails closed: it counts as a release
