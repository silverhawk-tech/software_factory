#!/usr/bin/env python3
"""Manage dev-skills installations (treehash, diffstat, status, prune)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

VERSION_DIR_RE = re.compile(r"^v[0-9][0-9A-Za-z._+-]*$")

TREEHASH_EXCLUDE_DIRS: Set[str] = {"__pycache__"}
TREEHASH_EXCLUDE_FILES: Set[str] = {".ds-tree", ".ds-commit"}

DIFFSTAT_EXCLUDE_DIRS: Set[str] = {"__pycache__", ".git", ".aidlc", ".claude"}
DIFFSTAT_EXCLUDE_FILES: Set[str] = {".ds-tree", ".ds-commit"}


class OneLineArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that emits a single-line error message to stderr."""

    def error(self, message: str) -> None:
        sys.stderr.write(f"error: {message}\n")
        sys.exit(2)


def norm_ver(ver: str) -> str:
    s = str(ver).strip()
    return s[1:] if s.startswith("v") else s


def v_name(ver: str) -> str:
    return f"v{norm_ver(ver)}"


def version_sort_key(name: str) -> Tuple[Tuple[Tuple[int, int, str], ...], str]:
    raw = name[1:] if name.startswith("v") else name
    parts: List[Tuple[int, int, str]] = []
    for part in raw.split("."):
        if part.isdigit():
            parts.append((0, int(part), ""))
        else:
            parts.append((1, 0, part))
    return (tuple(parts), name)


def scan_tree(
    root: Path,
    exclude_dirs: Set[str],
    exclude_files: Set[str],
) -> Dict[str, Tuple[str, str]]:
    """Scan root and return {posix_relpath: (mode_str, content_sha256)}."""
    entries: Dict[str, Tuple[str, str]] = {}

    def _walk(cur: Path, rel_prefix: str) -> None:
        with os.scandir(cur) as it:
            for entry in it:
                name = entry.name
                rel = f"{rel_prefix}/{name}" if rel_prefix else name
                if entry.is_symlink():
                    if name in exclude_files or name in exclude_dirs:
                        continue
                    target = os.readlink(entry.path)
                    digest = hashlib.sha256(
                        target.encode("utf-8", errors="surrogateescape")
                    ).hexdigest()
                    entries[rel] = ("link", digest)
                elif entry.is_dir(follow_symlinks=False):
                    if name in exclude_dirs:
                        continue
                    _walk(Path(entry.path), rel)
                elif entry.is_file(follow_symlinks=False):
                    if name in exclude_files:
                        continue
                    st = entry.stat(follow_symlinks=False)
                    mode = "755" if (st.st_mode & 0o111) else "644"
                    h = hashlib.sha256()
                    with open(entry.path, "rb") as f:
                        while True:
                            chunk = f.read(65536)
                            if not chunk:
                                break
                            h.update(chunk)
                    entries[rel] = (mode, h.hexdigest())

    _walk(root, "")
    return entries


def compute_tree_sha256(entries: Dict[str, Tuple[str, str]]) -> str:
    h = hashlib.sha256()
    for rel in sorted(entries):
        mode, digest = entries[rel]
        line = f"{rel}\0{mode}\0{digest}\n".encode("utf-8", errors="surrogateescape")
        h.update(line)
    return h.hexdigest()


def verify_tree(root: Path) -> Tuple[int, str, str]:
    """Verify <root>/.ds-tree.

    Returns (code, cli_message, status_detail):
      code 0 -> ok
      code 1 -> modified / invalid .ds-tree
      code 2 -> unverified (.ds-tree absent)
    """
    tree_file = root / ".ds-tree"
    if not tree_file.exists() and not tree_file.is_symlink():
        return (2, "unverified", "unverified (installed before tree hashes)")

    try:
        raw = tree_file.read_text(encoding="utf-8")
        stored = json.loads(raw)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return (1, "MODIFIED: invalid .ds-tree", "invalid .ds-tree")

    if (
        not isinstance(stored, dict)
        or not isinstance(stored.get("sha256"), str)
        or not isinstance(stored.get("files"), dict)
    ):
        return (1, "MODIFIED: invalid .ds-tree", "invalid .ds-tree")

    stored_sha: str = stored["sha256"]
    stored_files: Dict[str, Any] = stored["files"]
    stored_modes: Optional[Dict[str, Any]] = (
        stored.get("modes") if isinstance(stored.get("modes"), dict) else None
    )

    fresh = scan_tree(root, TREEHASH_EXCLUDE_DIRS, TREEHASH_EXCLUDE_FILES)
    fresh_sha = compute_tree_sha256(fresh)

    fresh_keys = set(fresh.keys())
    stored_keys = set(stored_files.keys())

    added = sorted(fresh_keys - stored_keys)
    removed = sorted(stored_keys - fresh_keys)
    changed: List[str] = []
    for rel in sorted(fresh_keys & stored_keys):
        mode, digest = fresh[rel]
        if digest != stored_files[rel]:
            changed.append(rel)
        elif stored_modes is not None and mode != stored_modes.get(rel):
            changed.append(rel)

    if fresh_sha == stored_sha and not added and not removed and not changed:
        return (0, "ok", "ok")

    total = len(added) + len(removed) + len(changed)
    all_paths = sorted(set(added) | set(removed) | set(changed))
    if total == 0:
        detail = "tree hash mismatch"
        return (1, f"MODIFIED: {detail}", detail)

    shown = ", ".join(all_paths[:5])
    more = f", ... (+{len(all_paths) - 5} more)" if len(all_paths) > 5 else ""
    detail = (
        f"{total} file(s) differ "
        f"({len(changed)} changed, {len(added)} added, {len(removed)} removed): "
        f"{shown}{more}"
    )
    return (1, f"MODIFIED: {detail}", detail)


def cmd_treehash(args: argparse.Namespace) -> int:
    target = Path(args.dir)
    if not target.is_dir():
        sys.stderr.write(f"error: directory not found: {target}\n")
        return 1

    if args.action == "write":
        entries = scan_tree(target, TREEHASH_EXCLUDE_DIRS, TREEHASH_EXCLUDE_FILES)
        overall = compute_tree_sha256(entries)
        payload = {
            "sha256": overall,
            "files": {rel: entries[rel][1] for rel in sorted(entries)},
            "modes": {rel: entries[rel][0] for rel in sorted(entries)},
        }
        tree_file = target / ".ds-tree"
        try:
            tree_file.write_text(
                json.dumps(payload, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            sys.stderr.write(f"error: failed to write {tree_file}: {exc}\n")
            return 1
        print(overall)
        return 0

    if args.action == "verify":
        code, msg, _ = verify_tree(target)
        print(msg)
        return code

    sys.stderr.write(f"error: unknown treehash action: {args.action}\n")
    return 2


def cmd_diffstat(args: argparse.Namespace) -> int:
    old_dir = Path(args.old_dir)
    new_dir = Path(args.new_dir)
    if not old_dir.is_dir():
        sys.stderr.write(f"error: directory not found: {old_dir}\n")
        return 1
    if not new_dir.is_dir():
        sys.stderr.write(f"error: directory not found: {new_dir}\n")
        return 1

    old_entries = scan_tree(old_dir, DIFFSTAT_EXCLUDE_DIRS, DIFFSTAT_EXCLUDE_FILES)
    new_entries = scan_tree(new_dir, DIFFSTAT_EXCLUDE_DIRS, DIFFSTAT_EXCLUDE_FILES)

    old_keys = set(old_entries.keys())
    new_keys = set(new_entries.keys())

    added = sorted(new_keys - old_keys)
    removed = sorted(old_keys - new_keys)
    changed = sorted(
        rel for rel in (old_keys & new_keys) if old_entries[rel] != new_entries[rel]
    )

    print(
        f"{len(added)} file(s) added, {len(changed)} changed, {len(removed)} removed"
    )

    records: List[Tuple[str, str]] = (
        [(p, "A") for p in added]
        + [(p, "M") for p in changed]
        + [(p, "D") for p in removed]
    )
    records.sort(key=lambda item: (item[0], item[1]))

    limit = 20
    for path, code in records[:limit]:
        print(f"{code} {path}")
    if len(records) > limit:
        print(f"... and {len(records) - limit} more")

    return 0


def list_version_dirs(ds_home: Path) -> List[str]:
    found: List[str] = []
    with os.scandir(ds_home) as it:
        for entry in it:
            if (
                VERSION_DIR_RE.match(entry.name)
                and not entry.is_symlink()
                and entry.is_dir(follow_symlinks=False)
            ):
                found.append(entry.name)
    found.sort(key=version_sort_key)
    return found


def inspect_current(
    ds_home: Path,
) -> Tuple[str, Optional[str], Optional[Path]]:
    """Inspect <ds_home>/current.

    Returns (status_label, version_dir_name_or_none, resolved_dir_or_none).
    status_label is one of: 'v<X>', 'missing', 'dangling', 'not a version dir'.
    """
    current_path = ds_home / "current"
    if not current_path.exists() and not current_path.is_symlink():
        return ("missing", None, None)

    if not current_path.is_symlink():
        return ("not a version dir", None, None)

    if not current_path.exists():
        return ("dangling", None, None)

    try:
        resolved = current_path.resolve(strict=True)
        home_resolved = ds_home.resolve(strict=True)
    except OSError:
        return ("dangling", None, None)

    if (
        resolved.is_dir()
        and resolved.parent == home_resolved
        and VERSION_DIR_RE.match(resolved.name)
    ):
        return (resolved.name, resolved.name, resolved)

    return ("not a version dir", None, None)


def read_install_json(
    ds_home: Path,
) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
    """Read <ds_home>/install.json.

    Returns (exists, data_or_none, error_reason_or_none).
    """
    path = ds_home / "install.json"
    if not path.exists() and not path.is_symlink():
        return (False, None, None)

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return (True, None, "install.json is unparseable")

    if not isinstance(data, dict):
        return (True, None, "install.json is unparseable")

    return (True, data, None)


def cmd_status(args: argparse.Namespace) -> int:
    ds_home = Path(args.ds_home)
    if not ds_home.exists():
        print("installed: none")
        return 2
    if not ds_home.is_dir():
        sys.stderr.write(f"error: not a directory: {ds_home}\n")
        return 1

    has_install_json, install_data, install_err = read_install_json(ds_home)
    version_dirs = list_version_dirs(ds_home)
    current_label, current_ver, current_dir = inspect_current(ds_home)
    has_current = current_label != "missing"

    if not has_install_json and not version_dirs and not has_current:
        print("installed: none")
        return 2

    incomplete_reasons: List[str] = []
    drift_reasons: List[str] = []

    inst_ver_dir: Optional[str] = None
    profile = "unknown"
    inst_time = "unknown"
    agents: List[str] = []

    if not has_install_json:
        incomplete_reasons.append(
            "no install.json; an install was interrupted; rerun the installer to recover"
        )
    elif install_err is not None:
        incomplete_reasons.append(install_err)
    elif install_data is not None:
        raw_ver = install_data.get("version")
        if isinstance(raw_ver, str) and raw_ver.strip():
            inst_ver_dir = v_name(raw_ver)
        else:
            incomplete_reasons.append("install.json missing version")
        raw_profile = install_data.get("profile")
        if isinstance(raw_profile, str) and raw_profile.strip():
            profile = raw_profile.strip()
        raw_time = install_data.get("time")
        if isinstance(raw_time, str) and raw_time.strip():
            inst_time = raw_time.strip()
        raw_agents = install_data.get("agents")
        if isinstance(raw_agents, list):
            agents = [str(a) for a in raw_agents if str(a).strip()]

    if current_label == "dangling":
        drift_reasons.append("current symlink is dangling")
    elif current_label == "not a version dir":
        drift_reasons.append("current is not a version dir")
    elif current_label == "missing" and has_install_json:
        drift_reasons.append("current symlink is missing")

    if inst_ver_dir is not None:
        if inst_ver_dir not in version_dirs:
            drift_reasons.append(f"version dir {inst_ver_dir} from install.json is missing")
        if current_ver is not None and inst_ver_dir != current_ver:
            drift_reasons.append(
                f"install.json says {inst_ver_dir}, current points at {current_ver}"
            )

    commit_val = "none"
    tree_val = "unverified (installed before tree hashes)"
    if current_dir is not None:
        commit_path = current_dir / ".ds-commit"
        if commit_path.is_file():
            try:
                text = commit_path.read_text(encoding="utf-8").strip()
                if text:
                    commit_val = text[:12]
            except OSError:
                pass
        t_code, _, t_detail = verify_tree(current_dir)
        if t_code == 0:
            tree_val = "ok"
        elif t_code == 2:
            tree_val = "unverified (installed before tree hashes)"
        else:
            tree_val = f"MODIFIED ({t_detail})"
            drift_reasons.append(f"tree modified in {current_ver}")
    else:
        tree_val = "unverified (no current version dir)"

    if inst_ver_dir is not None:
        print(f"installed: {inst_ver_dir} (profile {profile}, {inst_time})")
    else:
        print("installed: none")

    print(f"current: {current_label}")

    if version_dirs:
        v_list = [
            f"{v} (current)" if v == current_ver else v for v in version_dirs
        ]
        print(f"versions: {', '.join(v_list)}")
    else:
        print("versions: none")

    if agents:
        print(f"agents: {', '.join(agents)}")
    else:
        print("agents: none")

    print(f"commit: {commit_val}")
    print(f"tree: {tree_val}")

    if incomplete_reasons:
        print(f"install: incomplete ({'; '.join(incomplete_reasons)})")
    else:
        print("install: complete")

    if drift_reasons:
        for reason in drift_reasons:
            print(f"drift: {reason}")
    else:
        print("drift: none")

    return 1 if (incomplete_reasons or drift_reasons) else 0


def cmd_prune(args: argparse.Namespace) -> int:
    ds_home = Path(args.ds_home)
    keep: int = args.keep
    dry_run: bool = args.dry_run

    if keep < 0:
        sys.stderr.write("error: --keep must be >= 0\n")
        return 1
    if not ds_home.is_dir():
        sys.stderr.write(f"error: directory not found: {ds_home}\n")
        return 1

    has_install_json, install_data, install_err = read_install_json(ds_home)
    if not has_install_json:
        sys.stderr.write("refusing to prune: install.json is missing\n")
        return 1
    if install_err is not None or install_data is None:
        sys.stderr.write("refusing to prune: install.json is unparseable\n")
        return 1

    raw_ver = install_data.get("version")
    if not isinstance(raw_ver, str) or not raw_ver.strip():
        sys.stderr.write("refusing to prune: install.json missing version\n")
        return 1
    inst_ver_dir = v_name(raw_ver)

    current_label, current_ver, _ = inspect_current(ds_home)
    if current_label == "missing":
        sys.stderr.write("refusing to prune: current symlink is missing\n")
        return 1
    if current_label == "dangling":
        sys.stderr.write("refusing to prune: current symlink is dangling\n")
        return 1
    if current_ver is None:
        sys.stderr.write("refusing to prune: current is not a version dir\n")
        return 1
    if inst_ver_dir != current_ver:
        sys.stderr.write(
            f"refusing to prune: install.json says {inst_ver_dir}, current points at {current_ver}\n"
        )
        return 1

    version_dirs = list_version_dirs(ds_home)
    protected = {current_ver, inst_ver_dir}
    others = [v for v in version_dirs if v not in protected]

    if keep == 0:
        to_remove = others
    else:
        to_remove = others[:-keep]

    to_remove_set = set(to_remove)
    kept = [v for v in version_dirs if v not in to_remove_set]

    for v in to_remove:
        if dry_run:
            print(f"would remove: {v}")
        else:
            try:
                shutil.rmtree(ds_home / v)
            except OSError as exc:
                sys.stderr.write(f"error: failed to remove {v}: {exc}\n")
                return 1
            print(f"removed: {v}")

    if kept:
        print(f"kept: {', '.join(kept)}")
    else:
        print("kept: none")

    return 0


def build_parser() -> OneLineArgumentParser:
    parser = OneLineArgumentParser(
        prog="manage.py",
        description="Manage dev-skills installations.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_th = sub.add_parser("treehash", help="Write or verify .ds-tree hash.")
    p_th.add_argument("action", choices=["write", "verify"])
    p_th.add_argument("dir")
    p_th.set_defaults(func=cmd_treehash)

    p_diff = sub.add_parser("diffstat", help="Show file diff summary between two dirs.")
    p_diff.add_argument("old_dir")
    p_diff.add_argument("new_dir")
    p_diff.set_defaults(func=cmd_diffstat)

    p_status = sub.add_parser("status", help="Inspect installation status.")
    p_status.add_argument("ds_home")
    p_status.set_defaults(func=cmd_status)

    p_prune = sub.add_parser("prune", help="Remove old version directories.")
    p_prune.add_argument("ds_home")
    p_prune.add_argument("--keep", type=int, default=1)
    p_prune.add_argument("--dry-run", action="store_true")
    p_prune.set_defaults(func=cmd_prune)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except OSError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
