"""lane: is this PR docs-only? Shared by guard-merge, stage-record and sdlc-judge.
The gate computes it from the PR's file list (never an agent, never a stored record) and a docs-only PR skips the qa stage. Full CI and one cross-provider review still apply.
Rule: EVERY changed path (a rename counts both its new and old path, a deletion counts) must match ALLOW and no NEVER, and no file outside the docs may mention it by its full repo-relative path. Anything doubtful means the normal path.
A project adds globs through reference/projects.json `docs_lane: {allow: [...], never: [...]}`; it can add to either list, never remove a built-in NEVER.
shortcut: the reference scan is a text grep for the full path, so a path built in pieces (ROOT / "docs" / "x.md") or read through a directory glob is not seen; keep such files out of the allowlist.
"""
import json, re, subprocess

ALLOW = ("**/README", "**/README.md", "**/README.mdx", "**/README.rst", "**/README.txt", "**/CHANGELOG", "**/CHANGELOG.md", "**/CHANGELOG.mdx", "**/CHANGELOG.rst", "**/CHANGELOG.txt", "SOURCES.md") + tuple("docs/**/*." + x for x in ("md", "mdx", "rst", "txt", "png", "jpg", "jpeg", "gif", "webp", "svg", "pdf"))  # docs/ holds docs and media only, never scripts or config
NEVER = ("**/SKILL.md", "**/CLAUDE.md", "**/AGENTS.md", "**/GEMINI.md", "installer/templates/**", "station/**", "hooks/**", "skills/**", "patches/**", ".github/**")
MAX_FILES = 3000  # the GitHub files API stops here: a list this long may be cut, so it is never docs

def _rx(g, flags=0):
    out, i = "", 0
    while i < len(g):
        if g.startswith("**/", i): out += "(?:.*/)?"; i += 3
        elif g.startswith("**", i): out += ".*"; i += 2
        elif g[i] == "*": out += "[^/]*"; i += 1
        elif g[i] == "?": out += "[^/]"; i += 1
        else: out += re.escape(g[i]); i += 1
    return re.compile(out + r"\Z", flags)

def allowed(path, extra=None):
    extra = extra or {}
    never = [_rx(g, re.I) for g in NEVER + tuple(extra.get("never", ()))]  # case-insensitive: skill.md is a SKILL.md on some file systems
    ok = [_rx(g, re.I) for g in ALLOW + tuple(extra.get("allow", ()))]
    return isinstance(path, str) and bool(path) and any(r.match(path) for r in ok) and not any(r.match(path) for r in never)

def git_scan(sha, extra=None, cwd=None):
    """path -> True when a file of the tree at sha that is not itself docs mentions the path in full. A root file such as README.md is matched only when no path character comes before it (docs/README.md is another file). Raises when git cannot search."""
    def scan(p):
        e = "".join("\\" + c if c in ".+*?()[]{}|^$\\" else c for c in p)
        pat = e if "/" in p else r"(^|[^A-Za-z0-9_./-]|\.\./|\./)" + e
        r = subprocess.run(["git", "grep", "-z", "-l", "--full-name", "-E", "-e", pat, sha, "--", ":/"], capture_output=True, text=True, timeout=60, cwd=cwd)  # :/ = the whole tree even when the hook runs in a subfolder
        if r.returncode > 1: raise RuntimeError("git grep failed: " + r.stderr.strip()[:80])
        hits = {h[len(sha) + 1:] for h in r.stdout.split("\0") if h.startswith(sha + ":")}
        return any(not allowed(h, extra) for h in hits)
    return scan

def docs_only(files, scan, extra=None):
    """files: dicts with filename, optional previous_filename (gh api pulls/<n>/files). scan: path -> bool (see git_scan). Any doubt or error: False."""
    try:
        files = list(files); paths = []
        if len(files) >= MAX_FILES: return False
        for f in files:
            paths += [f["filename"]] + ([f["previous_filename"]] if f.get("previous_filename") else [])
        return bool(paths) and all(allowed(p, extra) for p in paths) and not any(scan(p) for p in paths)
    except Exception:
        return False

def pr_files(slug, n):
    r = subprocess.run(["gh", "api", "--paginate", "repos/%s/pulls/%s/files" % (slug, n), "--jq", ".[]|tojson"], capture_output=True, text=True, timeout=120)
    if r.returncode: raise RuntimeError("cannot list the files of PR %s" % n)
    return [json.loads(l) for l in r.stdout.splitlines() if l.strip()]

def pr_is_docs(slug, n, sha, extra=None, cwd=None):
    """The live file list of the PR plus a scan of the checkout at its head sha. Not docs when either is unavailable."""
    try:
        files = pr_files(slug, n)
        return docs_only(files, git_scan(sha, extra, cwd), extra)
    except Exception:
        return False
