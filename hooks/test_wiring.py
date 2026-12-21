#!/usr/bin/env python3
"""Tests for hooks/wiring.json structure, script paths, codex parity, and private names."""

import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WIRING_PATH = REPO_ROOT / "hooks" / "wiring.json"
CODEX_HOOKS_PATH = REPO_ROOT / "hooks" / "codex-hooks.json"

PRIVATE_NAMES = (
    "silver" + "hawk",
    "Learning" + "With",
    "/home/" + "dev",
)


def _iter_commands(section: dict) -> list[str]:
    commands: list[str] = []
    for groups in section.values():
        for group in groups:
            for hook in group.get("hooks", []):
                cmd = hook.get("command")
                if isinstance(cmd, str):
                    commands.append(cmd)
    return commands


class TestWiring(unittest.TestCase):
    def setUp(self) -> None:
        self.wiring = json.loads(WIRING_PATH.read_text(encoding="utf-8"))

    def test_wiring_parses_and_has_expected_sections(self) -> None:
        self.assertIsInstance(self.wiring, dict)
        self.assertIn("claude", self.wiring)
        self.assertIn("codex", self.wiring)

    def test_hook_command_counts(self) -> None:
        claude_cmds = _iter_commands(self.wiring["claude"])
        codex_cmds = _iter_commands(self.wiring["codex"])
        self.assertEqual(len(claude_cmds), 20)
        self.assertEqual(len(codex_cmds), 3)

    def test_all_script_paths_exist_in_repo(self) -> None:
        for section_name in ("claude", "codex"):
            for cmd in _iter_commands(self.wiring[section_name]):
                matches = re.findall(r"\{\{DS\}\}/(\S+)", cmd)
                self.assertTrue(
                    matches,
                    f"Command in {section_name} missing '{{{{DS}}}}/<path>': {cmd!r}",
                )
                for rel_path in matches:
                    target = REPO_ROOT / rel_path
                    self.assertTrue(
                        target.is_file(),
                        f"Missing script referenced by {section_name}: {rel_path}",
                    )

    def test_codex_section_matches_codex_hooks_json(self) -> None:
        codex_hooks = json.loads(CODEX_HOOKS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(self.wiring["codex"], codex_hooks["hooks"])

    def test_codex_hooks_json_has_no_absolute_path(self) -> None:
        self.assertNotIn("/home/", CODEX_HOOKS_PATH.read_text(encoding="utf-8"))

    def test_codex_render_has_plain_commands(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "installer"))
        import merge

        out = merge.render_template(self.wiring, "codex", "/opt/ds")
        cmds = _iter_commands(out)
        self.assertEqual(
            cmds,
            [
                "python3 /opt/ds/hooks/guard-merge.py",
                "python3 /opt/ds/hooks/guard-secrets.py",
                "python3 /opt/ds/hooks/guard-config.py",
            ],
        )

    def test_no_private_names(self) -> None:
        required_files = [WIRING_PATH]
        optional_files = [
            REPO_ROOT / "installer" / "merge.py",
            REPO_ROOT / "install.sh",
        ]
        for path in required_files:
            self.assertTrue(path.is_file(), f"Required file missing: {path}")
            text = path.read_text(encoding="utf-8").lower()
            for name in PRIVATE_NAMES:
                self.assertNotIn(
                    name.lower(),
                    text,
                    f"Private name {name!r} found in {path.relative_to(REPO_ROOT)}",
                )
        for path in optional_files:
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8").lower()
            for name in PRIVATE_NAMES:
                self.assertNotIn(
                    name.lower(),
                    text,
                    f"Private name {name!r} found in {path.relative_to(REPO_ROOT)}",
                )


if __name__ == "__main__":
    unittest.main()
