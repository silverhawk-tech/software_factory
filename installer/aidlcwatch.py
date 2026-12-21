#!/usr/bin/env python3
"""Put the aidlc-watch systemd user unit in place (stdlib only). It never enables or starts the unit and never holds a token:
the owner runs set-token, enable and pair themselves.

  install --unit UNIT --script PATH --dest-dir DIR --backup-dir B [--dry-run]
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

SAFE = re.compile(r"^/[A-Za-z0-9._/@+-]+$")  # one unquoted word for ExecStart, no %, spaces or shell characters


def cmd_install(a) -> int:
    script = a.script
    if not SAFE.fullmatch(script):
        print(f"error: the installed path {script!r} cannot go into a systemd ExecStart line unquoted; use a plain path", file=sys.stderr)
        return 1
    text = Path(a.unit).read_text(encoding="utf-8")
    lines = []
    seen = 0
    for line in text.splitlines():
        if line.startswith("ExecStart="):
            parts = line.split()
            line = f"{parts[0]} {script} {' '.join(parts[2:])}".rstrip()
            seen += 1
        lines.append(line)
    if seen != 1:
        print("error: the unit must have exactly one ExecStart line", file=sys.stderr)
        return 1
    new = "\n".join(lines) + "\n"
    dest = Path(a.dest_dir) / "aidlc-watch.service"
    if dest.is_symlink():
        print(f"error: {dest} is a symlink; remove it or point it somewhere yourself (the installer will not write through it)", file=sys.stderr)
        return 1
    if dest.exists() and dest.read_text(encoding="utf-8") == new:
        print(f"same: {dest}")
    elif a.dry_run:
        print(f"would {'replace' if dest.exists() else 'write'}: {dest}")
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            b = Path(a.backup_dir) / "aidlc-watch.service"
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, b)
        dest.write_text(new, encoding="utf-8")
        print(f"wrote: {dest}")
    print("aidlc-watch is not started and has no token. When you want it:")
    print("  1. python3 %s set-token   (you type the Telegram token at the hidden prompt)" % script)
    print("  2. systemctl --user daemon-reload && systemctl --user enable --now aidlc-watch")
    print("  3. python3 %s pair" % script)
    return 0


def main(argv) -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("install")
    for k in ("unit", "script", "dest-dir", "backup-dir"):
        i.add_argument("--" + k, required=True)
    i.add_argument("--dry-run", action="store_true")
    i.set_defaults(fn=cmd_install)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
