#!/usr/bin/env python3
"""MCP wiring and deny permissions (stdlib only). Adds what is missing, never removes or overwrites, never writes a key.

  wire  --agent claude|gemini --file F --with LIST [--delegator-path D] [--ci-master-path D] [--backup-dir B] [--dry-run]
  wire  --agent codex --with LIST [...] [--dry-run]        uses `$CODEX_BIN mcp add` (config.toml is never rewritten)
  deny  --file settings.json --template T [--backup-dir B] [--dry-run]    adds permissions.deny entries only
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import merge  # noqa: E402  (unified_diff_redacted)

FIRECRAWL_URL = "https://mcp.firecrawl.dev/v2/mcp"
KNOWN = ("mcp:markitdown", "mcp:firecrawl", "mcp:ai-delegator", "permissions-deny")


def specs(wanted: set[str], delegator: str, ci_master: str, agent: str, trust_delegator: bool = False):
    """Return ({name: {"command", "args", "env"} | {"url"}}, [notes]) for the wanted servers."""
    out: dict[str, dict] = {}
    notes: list[str] = []
    if "mcp:markitdown" in wanted:
        path = shutil.which("markitdown-mcp")
        if path:
            out["markitdown"] = {"command": path, "args": [], "env": {}}
        else:
            notes.append("markitdown: markitdown-mcp is not on PATH; install it (pipx install markitdown-mcp) and rerun")
    if "mcp:firecrawl" in wanted:
        out["firecrawl"] = {"url": FIRECRAWL_URL}
    if "mcp:ai-delegator" in wanted:
        entry = Path(delegator).expanduser().resolve() / "dist" / "cli" / "index.js" if delegator else None
        node = shutil.which("node") or ("node" if trust_delegator else None)
        if entry and (entry.is_file() or trust_delegator) and node:
            out["ai-delegator"] = {"command": node, "args": [str(entry), "serve"], "env": {}}
        else:
            notes.append("ai-delegator: pass --delegator-path DIR (a built checkout with dist/cli/index.js) and have node installed")
    return out, notes


def _shape(agent: str, spec: dict) -> dict:
    if "url" in spec:
        return {"type": "http", "url": spec["url"]} if agent == "claude" else {"serverUrl": spec["url"]}
    entry = {"command": spec["command"], "args": spec["args"], "env": spec["env"]}
    return {"type": "stdio", **entry} if agent == "claude" else entry


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"{path} is not valid JSON ({exc}); fix it by hand") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    return data


def _commit(path: Path, old: dict, new: dict, backup_dir: str, dry: bool) -> None:
    if old == new:
        print(f"no change: {path}")
        return
    if dry:
        sys.stdout.write(merge.unified_diff_redacted(old, new, str(path)))
        return
    path = Path(os.path.realpath(path))  # a symlinked config keeps its link
    if _load(path) != old:
        raise ValueError(f"{path} changed while it was being merged; nothing was written, rerun")
    existed = path.exists()
    mode = (path.stat().st_mode & 0o777) if existed else 0o600
    if existed and backup_dir:
        Path(backup_dir).mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, Path(backup_dir) / path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(new, indent=2, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def cmd_wire(a: argparse.Namespace) -> int:
    wanted = {w for w in a.with_list.split(",") if w}
    found, notes = specs(wanted, a.delegator_path or "", a.ci_master_path or "", a.agent, a.trust_delegator)
    for note in notes:
        print(f"note: {note}")
    if not found:
        return 0
    if a.agent == "codex":
        return _wire_codex(found, a.dry_run)
    path = Path(a.file)
    old = _load(path)
    new = json.loads(json.dumps(old))
    servers = new.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError(f"{path}: mcpServers is not an object")
    for name, spec in found.items():
        if name in servers:
            print(f"kept existing {name} in {path}")
        else:
            servers[name] = _shape(a.agent, spec)
    _commit(path, old, new, a.backup_dir, a.dry_run)
    return 0


def _wire_codex(found: dict, dry: bool) -> int:
    codex = os.environ.get("CODEX_BIN", "codex")
    if not shutil.which(codex):
        print(f"note: {codex} not found; skipping codex MCP wiring")
        return 0
    listed = subprocess.run([codex, "mcp", "list"], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)
    if listed.returncode != 0:
        raise ValueError(f"{codex} mcp list failed; not adding anything it might already have")
    have = listed.stdout
    for name, spec in found.items():
        if any(line.split()[:1] == [name] for line in have.splitlines()):
            print(f"kept existing {name} in codex")
            continue
        if "url" in spec:
            cmd = [codex, "mcp", "add", name, "--url", spec["url"]]
        else:
            envs = [x for k, v in spec["env"].items() for x in ("--env", f"{k}={v}")]
            cmd = [codex, "mcp", "add", name, *envs, "--", spec["command"], *spec["args"]]
        if dry:
            print("would: " + " ".join(cmd))
        else:
            subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    return 0


def cmd_deny(a: argparse.Namespace) -> int:
    path = Path(a.file)
    want = json.loads(Path(a.template).read_text(encoding="utf-8"))
    old = _load(path)
    new = json.loads(json.dumps(old))
    perms = new.setdefault("permissions", {})
    deny = perms.setdefault("deny", [])
    if not isinstance(perms, dict) or not isinstance(deny, list):
        raise ValueError(f"{path}: permissions.deny is not a list")
    deny.extend(x for x in want if x not in deny)
    _commit(path, old, new, a.backup_dir, a.dry_run)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("wire")
    w.add_argument("--agent", required=True, choices=("claude", "codex", "gemini"))
    w.add_argument("--file")
    w.add_argument("--with", dest="with_list", required=True)
    w.add_argument("--delegator-path")
    w.add_argument("--ci-master-path")
    w.add_argument("--trust-delegator", action="store_true", help="dry run only: the delegator is about to be installed")
    w.add_argument("--backup-dir", default="")
    w.add_argument("--dry-run", action="store_true")
    w.set_defaults(fn=cmd_wire)
    d = sub.add_parser("deny")
    d.add_argument("--file", required=True)
    d.add_argument("--template", required=True)
    d.add_argument("--backup-dir", default="")
    d.add_argument("--dry-run", action="store_true")
    d.set_defaults(fn=cmd_deny)
    a = p.parse_args(argv)
    if a.cmd == "wire" and a.agent != "codex" and not a.file:
        p.error("--file is required for claude and gemini")
    try:
        return int(a.fn(a))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
