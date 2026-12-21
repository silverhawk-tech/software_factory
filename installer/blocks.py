#!/usr/bin/env python3
"""Managed instruction blocks (stdlib only): add, refresh in place, or remove one marked block in a text file.

Text outside the block is never touched. Commands:
  apply  --file F --template T --ds DIR [--dry-run]   render T ({{DS}} -> DIR) and put it between the markers
  remove --file F [--dry-run]                          take the block out again
"""
from __future__ import annotations

import argparse
import difflib
import os
import sys
import tempfile
from pathlib import Path

BEGIN = "<!-- dev-skills:begin (managed block: the installer refreshes it; uninstall removes it) -->\n"
END = "<!-- dev-skills:end -->\n"
BEGIN_KEY = "<!-- dev-skills:begin"
END_KEY = "<!-- dev-skills:end -->"


def _find(text: str):
    """Return (start, end) offsets of the one block, None when absent; raise ValueError when malformed."""
    begins, ends, pos = [], [], 0
    for line in text.splitlines(True):
        body = line.rstrip("\r\n")
        if body.startswith(BEGIN_KEY):
            begins.append(pos)  # any line that starts like a begin marker counts, so a half-edited one is refused
        if body == END_KEY:
            ends.append(pos)
        pos += len(line)
    if not begins and not ends:
        return None
    if len(begins) != 1 or len(ends) != 1 or ends[0] < begins[0]:
        raise ValueError("the dev-skills block markers are damaged (expected one begin line and one end line); fix the file by hand")
    end = text.find("\n", ends[0])
    return begins[0], (len(text) if end == -1 else end + 1)


def render(template: Path, ds: str) -> str:
    body = template.read_text(encoding="utf-8").replace("{{DS}}", ds.rstrip("/"))
    if not body.endswith("\n"):
        body += "\n"
    return BEGIN + body + END


def apply_block(text: str, block: str) -> str:
    span = _find(text)
    if span:
        return text[: span[0]] + block + text[span[1]:]
    if not text:
        return block
    return text + ("" if text.endswith("\n") else "\n") + block


def remove_block(text: str) -> str:
    span = _find(text)
    if not span:
        return text
    return text[: span[0]] + text[span[1]:]


def _write(path: Path, data: str) -> None:
    path = Path(os.path.realpath(path))  # an instruction file that is a symlink keeps its link
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(data)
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


def _read(path: Path) -> str:
    if not path.exists():
        return ""
    with open(path, encoding="utf-8", newline="") as handle:  # Path.read_text(newline=) needs Python 3.13
        return handle.read()


def _show(old: str, new: str, path: Path) -> None:
    if old == new:
        print(f"no change: {path}")
        return
    sys.stdout.writelines(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"{path} (before)", f"{path} (after)"))


def cmd_apply(a: argparse.Namespace) -> int:
    path = Path(a.file)
    old = _read(path)
    new = apply_block(old, render(Path(a.template), a.ds))
    if a.dry_run:
        _show(old, new, path)
    elif old != new:
        _write(path, new)
    return 0


def cmd_remove(a: argparse.Namespace) -> int:
    path = Path(a.file)
    if not path.exists():
        return 0
    old = _read(path)
    new = remove_block(old)
    if a.dry_run:
        _show(old, new, path)
    elif old != new:
        _write(path, new)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("apply")
    s.add_argument("--file", required=True)
    s.add_argument("--template", required=True)
    s.add_argument("--ds", required=True)
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_apply)
    s = sub.add_parser("remove")
    s.add_argument("--file", required=True)
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_remove)
    args = p.parse_args(argv)
    try:
        return int(args.fn(args))
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
