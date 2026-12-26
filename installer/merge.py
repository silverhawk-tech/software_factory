#!/usr/bin/env python3
"""Idempotent JSON hook merger for dev-skills installer."""

from __future__ import annotations

import argparse
import copy
import difflib
import json
import os
import re
import shlex
import shutil
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

_SECRET_KEY_RE = re.compile(r"token|key|secret|password|auth", re.IGNORECASE)
_SECRET_PREFIX_RE = re.compile(
    r"(sk-|ghp_|gho_|ghs_|github_pat_|xox[abp]-|AKIA|AIza|glpat-)[A-Za-z0-9_\-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY"
)
_SECRET_ARG_RE = re.compile(
    r"(?<![\w./-])--?[\w-]*(token|secret|passw|api[_-]?key|auth|credential)[\w-]*[\"']?(?:\s*[=:]\s*|\s*,\s*[\"']|\s+)[\"']?(?!-)[^\s\"',\]]+",
    re.I,
)

# a credential flag with a quoted value (the quoted text may hold spaces): redact the whole argument
_SECRET_QUOTED_ARG_RE = re.compile(
    r"(?<![\w./-])--?[\w-]*(token|secret|passw|api[_-]?key|auth|credential)[\w-]*(?:\s*=\s*|\s+)([\"'])(?:\\.|(?!\2).)*\2",
    re.I,
)


class MergeError(Exception):
    """Raised on invalid template or target JSON."""


def _normalize_prefix(prefix: str) -> str:
    return prefix.rstrip("/") or "/"


def _replace_placeholder(value: Any, prefix: str) -> Any:
    if isinstance(value, str):
        return value.replace("{{DS}}", prefix)
    if isinstance(value, list):
        return [_replace_placeholder(item, prefix) for item in value]
    if isinstance(value, dict):
        return {k: _replace_placeholder(v, prefix) for k, v in value.items()}
    return value


def render_template(template_data: dict[str, Any], section: str, prefix: str) -> dict[str, Any]:
    """Extract and render the named section by replacing {{DS}} with prefix."""
    if not isinstance(template_data, dict):
        raise MergeError("Template JSON root must be an object")
    if section not in template_data or not isinstance(template_data[section], dict):
        raise MergeError(f"Template missing object section {section!r}")
    quoted_prefix = shlex.quote(_normalize_prefix(prefix))
    return _replace_placeholder(copy.deepcopy(template_data[section]), quoted_prefix)


# hooks dev-skills once wired and later removed: an old install's entry is still ours to clean up
RETIRED_RELS = frozenset({"hooks/context-watch.py"})


def _collect_managed_rels(
    rendered_section: dict[str, Any], managed_marker: str
) -> frozenset[str]:
    rels: set[str] = set()
    for event, template_groups in rendered_section.items():
        if not isinstance(template_groups, list):
            raise MergeError(f"Template event {event!r} must be a list")
        for group in template_groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                continue
            for hook in group["hooks"]:
                if not isinstance(hook, dict) or not isinstance(hook.get("command"), str):
                    continue
                try:
                    tokens = shlex.split(hook["command"])
                except ValueError:
                    continue
                if (
                    len(tokens) >= 2
                    and tokens[0] in ("python3", "bash")
                    and tokens[1].startswith(managed_marker)
                ):
                    rel = tokens[1][len(managed_marker):].lstrip("/")
                    if rel:
                        rels.add(rel)
    return frozenset(rels)


def _is_managed_hook(
    hook: Any,
    managed_marker: str,
    managed_rels: frozenset[str] = frozenset(),
) -> bool:
    if not isinstance(hook, dict) or not isinstance(hook.get("command"), str):
        return False
    try:
        tokens = shlex.split(hook["command"])
    except ValueError:
        return False
    if len(tokens) < 2 or tokens[0] not in ("python3", "bash"):
        return False
    script = tokens[1]
    if script.startswith(managed_marker):
        return True
    if os.path.isabs(script) and any(
        script.endswith("/" + rel) for rel in managed_rels
    ):
        return True
    return _is_retired_ours(script)


def _is_retired_ours(script: str) -> bool:
    """A retired dev-skills hook, only when its checkout's plugin.json names dev-skills (a user's same-named script stays)."""
    for rel in RETIRED_RELS:
        if os.path.isabs(script) and script.endswith("/" + rel):
            root = script[: -len(rel) - 1]
            try:
                with open(os.path.join(root, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
                    return json.load(fh).get("name") == "dev-skills"
            except (OSError, ValueError, AttributeError):
                return False
    return False


def merge_hooks(
    target_data: dict[str, Any],
    rendered_section: dict[str, Any],
    prefix: str,
    prune_other_events: bool = False,
) -> dict[str, Any]:
    """Merge rendered_section into target_data['hooks'], preserving unrelated data."""
    if not isinstance(target_data, dict):
        raise MergeError("Target JSON root must be an object")

    norm_prefix = _normalize_prefix(prefix)
    managed_marker = "/" if norm_prefix == "/" else norm_prefix + "/"
    managed_rels = _collect_managed_rels(rendered_section, managed_marker)

    merged = copy.deepcopy(target_data)
    if "hooks" not in merged:
        merged["hooks"] = {}
    elif not isinstance(merged["hooks"], dict):
        raise MergeError("Target 'hooks' field must be an object")

    target_hooks: dict[str, Any] = merged["hooks"]

    for event, template_groups in rendered_section.items():
        if not isinstance(template_groups, list):
            raise MergeError(f"Template event {event!r} must be a list")

        existing_groups = target_hooks.get(event, [])
        if not isinstance(existing_groups, list):
            raise MergeError(f"Target hooks.{event} must be a list")

        insert_idx: int | None = None
        cleaned_groups: list[Any] = []

        for idx, group in enumerate(existing_groups):
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                cleaned_groups.append(copy.deepcopy(group))
                continue

            hooks_list = group["hooks"]
            kept_hooks = [
                h
                for h in hooks_list
                if not _is_managed_hook(h, managed_marker, managed_rels)
            ]
            if len(kept_hooks) != len(hooks_list) and insert_idx is None:
                insert_idx = idx
            if kept_hooks or not hooks_list:  # a user's own empty group stays
                new_group = copy.deepcopy(group)
                new_group["hooks"] = kept_hooks
                cleaned_groups.append(new_group)

        to_insert = copy.deepcopy(template_groups)
        if insert_idx is None:
            cleaned_groups.extend(to_insert)
        else:
            pos = min(insert_idx, len(cleaned_groups))
            cleaned_groups[pos:pos] = to_insert

        target_hooks[event] = cleaned_groups

    if prune_other_events:
        other_hooks = {
            event: groups
            for event, groups in target_hooks.items()
            if event not in rendered_section
        }
        if other_hooks:
            cleaned_other, _ = remove_hooks({"hooks": other_hooks}, rendered_section, prefix)
            new_other = cleaned_other.get("hooks", {})
            for event in other_hooks:
                if event in new_other:
                    target_hooks[event] = new_other[event]
                else:
                    del target_hooks[event]

    return merged


def remove_hooks(
    target_data: dict[str, Any],
    rendered_section: dict[str, Any],
    prefix: str,
) -> tuple[dict[str, Any], bool]:
    """Remove managed hooks from target_data['hooks']. Returns (new_data, changed)."""
    if not isinstance(target_data, dict):
        raise MergeError("Target JSON root must be an object")

    norm_prefix = _normalize_prefix(prefix)
    managed_marker = "/" if norm_prefix == "/" else norm_prefix + "/"
    managed_rels = _collect_managed_rels(rendered_section, managed_marker)

    if "hooks" not in target_data:
        return copy.deepcopy(target_data), False
    if not isinstance(target_data["hooks"], dict):
        raise MergeError("Target 'hooks' field must be an object")

    result = copy.deepcopy(target_data)
    target_hooks: dict[str, Any] = result["hooks"]
    any_removed = False

    for event, existing_groups in list(target_hooks.items()):
        if not isinstance(existing_groups, list):
            continue

        cleaned_groups: list[Any] = []
        event_changed = False

        for group in existing_groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                cleaned_groups.append(group)
                continue

            hooks_list = group["hooks"]
            kept_hooks = [
                h
                for h in hooks_list
                if not _is_managed_hook(h, managed_marker, managed_rels)
            ]
            removed_in_group = len(kept_hooks) != len(hooks_list)
            if removed_in_group:
                event_changed = True
                any_removed = True
            if kept_hooks or not removed_in_group:
                group["hooks"] = kept_hooks
                cleaned_groups.append(group)

        if event_changed:
            if cleaned_groups:
                target_hooks[event] = cleaned_groups
            else:
                del target_hooks[event]

    if any_removed and not target_hooks:
        del result["hooks"]

    return result, any_removed


def _redact_str(value: str) -> str:
    value = _SECRET_PREFIX_RE.sub("***", value)
    value = _SECRET_QUOTED_ARG_RE.sub("***", value)
    value = _SECRET_ARG_RE.sub("***", value)
    return value


def redact(obj: Any) -> Any:
    """Recursively redact secret-named dict keys and inline secret strings."""
    if isinstance(obj, dict):
        return {
            k: ("***" if isinstance(k, str) and _SECRET_KEY_RE.search(k) else redact(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [redact(item) for item in obj]
    if isinstance(obj, str):
        return _redact_str(obj)
    return obj


def unified_diff_redacted(old_data: Any, new_data: Any, label: str) -> str:
    """Return a unified diff of redacted old_data vs new_data."""
    old_text = json.dumps(redact(old_data), indent=2, ensure_ascii=False) + "\n"
    new_text = json.dumps(redact(new_data), indent=2, ensure_ascii=False) + "\n"
    if old_text == new_text:
        return ""
    diff_lines = list(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/{label}",
            tofile=f"b/{label}",
        )
    )
    return "".join(diff_lines)


def _atomic_write(target: Path, content: str, mode: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=target.parent,
        prefix=f".{target.name}.",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, target)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def merge_file(
    target: Path,
    template: Path,
    section: str,
    prefix: str,
    dry_run: bool = False,
    backup_dir: Path | None = None,
    remove: bool = False,
) -> tuple[bool, str]:
    """Merge or remove template section in target JSON file. Returns (changed, diff_text)."""
    target = Path(os.path.realpath(target))
    try:
        template_raw = template.read_text(encoding="utf-8")
    except OSError as exc:
        raise MergeError(f"Cannot read template {template}: {exc}") from exc

    try:
        template_data = json.loads(template_raw)
    except json.JSONDecodeError as exc:
        raise MergeError(f"Malformed template JSON {template}: {exc}") from exc

    rendered_section = render_template(template_data, section, prefix)

    if target.exists():
        try:
            old_text = target.read_text(encoding="utf-8")
        except OSError as exc:
            raise MergeError(f"Cannot read target {target}: {exc}") from exc
    else:
        old_text = ""

    if old_text.strip() == "":
        target_data: dict[str, Any] = {}
    else:
        try:
            target_data = json.loads(old_text)
        except json.JSONDecodeError as exc:
            raise MergeError(f"Malformed JSON in {target}: {exc}") from exc

    if remove:
        merged_data, removed = remove_hooks(target_data, rendered_section, prefix)
        if not removed:
            return False, ""
    else:
        merged_data = merge_hooks(
            target_data,
            rendered_section,
            prefix,
            prune_other_events=section.endswith("-minimal"),
        )

    new_text = json.dumps(merged_data, indent=2, ensure_ascii=False) + "\n"

    if old_text == new_text:
        return False, ""

    diff_text = unified_diff_redacted(target_data, merged_data, target.name)

    if not dry_run:
        if backup_dir is not None and target.exists():
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup_path = backup_dir / target.name
            if not backup_path.exists():
                shutil.copy2(target, backup_path)

        mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else 0o600
        _atomic_write(target, new_text, mode)

    return True, diff_text


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Merge dev-skills hooks into agent JSON config.")
    parser.add_argument("--target", required=True, type=Path, help="Target JSON file")
    parser.add_argument("--template", required=True, type=Path, help="Template wiring JSON")
    parser.add_argument(
        "--section",
        required=True,
        choices=("claude", "codex", "claude-minimal", "codex-minimal"),
        help="Section key in template",
    )
    parser.add_argument("--prefix", required=True, help="Installed current directory prefix")
    parser.add_argument("--dry-run", action="store_true", help="Print diff without writing")
    parser.add_argument("--backup-dir", type=Path, default=None, help="Backup directory")
    parser.add_argument(
        "--remove",
        action="store_true",
        help="Remove managed hooks instead of merging them",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        _, diff_text = merge_file(
            target=args.target,
            template=args.template,
            section=args.section,
            prefix=args.prefix,
            dry_run=args.dry_run,
            backup_dir=args.backup_dir,
            remove=args.remove,
        )
    except MergeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if diff_text:
        sys.stdout.write(diff_text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
