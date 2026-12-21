#!/usr/bin/env python3
"""Third-party Claude plugins from pinned commits, behind the scan gate (stdlib only).

  gate    --pins P --guard G --guard-shown S [--dry-run]   every pin must have a scan (and an ack for HIGH/CRITICAL) first
  fetch   --pins P --dest D [--dry-run]                    clone each pin at its exact commit, verify the commit, print its path
  install --pins P --dest D --claude-bin B [--dry-run]     add the pinned copy as a marketplace and install the plugin
Nothing here scans, acks or edits the scan state; it only reads it through `guard-skill-install.py check`.
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_TEST_ALLOW_FILE = False  # set only by the unit tests, in-process
SHA = re.compile(r"[0-9a-f]{40}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def load_pins(path: str) -> list[dict]:
    pins = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(pins, list) or not pins:
        raise ValueError(f"{path}: expected a non-empty list of pins")
    for p in pins:
        ok = all(isinstance(p.get(k), str) for k in ("name", "marketplace", "plugin", "repo", "sha"))
        if not ok or not NAME.fullmatch(p["name"]) or not NAME.fullmatch(p["marketplace"]) or not SHA.fullmatch(p["sha"]):
            raise ValueError(f"{path}: bad pin {p!r} (name, marketplace, plugin, repo and a 40-hex sha are required)")
        plugin_name, _, mk = p["plugin"].partition("@")
        if not NAME.fullmatch(plugin_name) or mk != p["marketplace"]:
            raise ValueError(f"{path}: {p['name']}: plugin must be <name>@{p['marketplace']}")
        if not (p["repo"].startswith("https://") or (_TEST_ALLOW_FILE and p["repo"].startswith("file://"))):
            raise ValueError(f"{path}: {p['name']}: repo must be an https URL")
    return pins


def source(p: dict) -> str:
    return f"{p['repo']}@{p['sha']}"


def folder(dest: str, p: dict) -> Path:
    return Path(dest) / f"{p['name']}-{p['sha'][:12]}"


def exact_copy(target: Path, sha: str) -> bool:
    """The copy is the pinned commit with nothing modified, added or ignored on top of it."""
    if not (target / ".git").is_dir():
        return False
    head = _git("-C", str(target), "rev-parse", "HEAD")
    status = _git("-C", str(target), "status", "--porcelain", "--ignored")
    return head.returncode == 0 and status.returncode == 0 and head.stdout.strip() == sha and status.stdout.strip() == ""  # a failing git never counts as clean


def cmd_gate(a: argparse.Namespace) -> int:
    missing = []
    for p in load_pins(a.pins):
        done = subprocess.run([sys.executable, a.guard, "check", source(p)], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)
        ok = done.stdout.strip() == "scan-ok"
        print(f"{'scan ok' if ok else 'needs scan'}: {p['name']} {p['sha'][:12]}")
        if not ok:
            missing.append(p)
    if not missing:
        return 0
    for p in missing:
        print(f"run: python3 {shlex.quote(a.guard_shown)} scan {shlex.quote(source(p))}")
        print(f"read the report and tell the owner; only after the owner says go in chat run: python3 {shlex.quote(a.guard_shown)} ack {shlex.quote(source(p))}")
    print("then rerun this install")
    if a.dry_run:
        print("note: a real install stops here until every pin has a scan and, for HIGH/CRITICAL, an owner ack")
        return 0
    print("error: stopped at the scan gate for the third-party plugins above", file=sys.stderr)
    return 1


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)


def cmd_fetch(a: argparse.Namespace) -> int:
    for p in load_pins(a.pins):
        target = folder(a.dest, p)
        if exact_copy(target, p["sha"]):
            print(f"ok, already fetched: {p['name']} {p['sha'][:12]}")
        elif a.dry_run:
            print(f"would fetch: {p['name']} {p['sha'][:12]} from {p['repo']}")
        else:
            Path(a.dest).mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".fetch.", dir=a.dest) as tmp:
                work = Path(tmp) / "src"
                steps = [("init", "-q", str(work)), ("-C", str(work), "fetch", "-q", "--depth", "1", p["repo"], p["sha"]), ("-C", str(work), "checkout", "-q", "FETCH_HEAD")]
                for step in steps:
                    done = _git(*step)
                    if done.returncode:
                        print(f"error: could not fetch {source(p)}: {done.stderr.strip()[-200:]}", file=sys.stderr)
                        return 1
                if _git("-C", str(work), "rev-parse", "HEAD").stdout.strip() != p["sha"]:
                    print(f"error: {p['name']}: fetched commit is not {p['sha']}", file=sys.stderr)
                    return 1
                if target.exists():
                    shutil.rmtree(target)
                shutil.move(str(work), str(target))
            print(f"fetched: {p['name']} {p['sha'][:12]}")
        print(f"path: {p['name']} {target}")
    return 0


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)


def cmd_install(a: argparse.Namespace) -> int:
    if not shutil.which(a.claude_bin):
        if a.dry_run:
            print(f"note: {a.claude_bin} not found; the third-party plugins would be skipped")
            return 0
        print(f"error: {a.claude_bin} not found", file=sys.stderr)
        return 1
    for p in load_pins(a.pins):
        have = _run([a.claude_bin, "plugin", "list"])
        if have.returncode != 0:
            print(f"error: {a.claude_bin} plugin list failed", file=sys.stderr)
            return 1
        if any(p["plugin"] == tok for line in have.stdout.splitlines() for tok in line.split()):
            print(f"kept existing {p['plugin']} (not replaced)")
            continue
        target = folder(a.dest, p)
        if a.dry_run:
            print(f"would: {a.claude_bin} plugin marketplace add {target} ; plugin install {p['plugin']}")
            continue
        if not exact_copy(target, p["sha"]):
            print(f"error: {p['name']}: the copy in {target} is not exactly commit {p['sha'][:12]} (modified, extra files, or another commit); remove it and rerun", file=sys.stderr)
            return 1
        try:
            name = json.loads((target / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8")).get("name")
        except (OSError, ValueError):
            name = None
        if name != p["marketplace"]:
            print(f"error: {p['name']}: the pinned copy declares marketplace {name!r}, expected {p['marketplace']!r}", file=sys.stderr)
            return 1
        for cmd in ([a.claude_bin, "plugin", "marketplace", "add", str(target)], [a.claude_bin, "plugin", "install", p["plugin"]]):
            done = _run(cmd)
            if done.returncode:
                print(f"error: {' '.join(cmd[:4])} failed for {p['name']}: {(done.stderr or done.stdout).strip()[-200:]}", file=sys.stderr)
                return 1
        print(f"installed: {p['plugin']} at {p['sha'][:12]}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gate")
    g.add_argument("--pins", required=True)
    g.add_argument("--guard", required=True)
    g.add_argument("--guard-shown", dest="guard_shown", required=True)
    g.add_argument("--dry-run", action="store_true")
    g.set_defaults(fn=cmd_gate)
    f = sub.add_parser("fetch")
    f.add_argument("--pins", required=True)
    f.add_argument("--dest", required=True)
    f.add_argument("--dry-run", action="store_true")
    f.set_defaults(fn=cmd_fetch)
    i = sub.add_parser("install")
    i.add_argument("--pins", required=True)
    i.add_argument("--dest", required=True)
    i.add_argument("--claude-bin", dest="claude_bin", required=True)
    i.add_argument("--dry-run", action="store_true")
    i.set_defaults(fn=cmd_install)
    a = p.parse_args(argv)
    try:
        return int(a.fn(a))
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
