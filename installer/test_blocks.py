#!/usr/bin/env python3
"""Tests for installer/blocks.py, the instruction templates and the standing-orders path fix."""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
BLOCKS = HERE / "blocks.py"
TEMPLATES = HERE / "templates"
MASTERS = {"claude": "station/claude/CLAUDE.md", "codex": "station/codex/AGENTS.md", "gemini": "station/gemini/GEMINI.md"}


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(BLOCKS), *args], capture_output=True, text=True, check=False)


class BlocksTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.tpl = self.root / "t.md"
        self.tpl.write_text("alpha {{DS}}/x\nbeta\n", encoding="utf-8")
        self.f = self.root / "CLAUDE.md"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def apply(self, ds: str = "/opt/ds", dry: bool = False) -> subprocess.CompletedProcess:
        a = ["apply", "--file", str(self.f), "--template", str(self.tpl), "--ds", ds]
        return run(*a, *(["--dry-run"] if dry else []))

    def test_creates_missing_file_with_block(self) -> None:
        self.assertEqual(self.apply().returncode, 0)
        text = self.f.read_text(encoding="utf-8")
        self.assertIn("alpha /opt/ds/x\nbeta\n", text)
        self.assertTrue(text.startswith("<!-- dev-skills:begin") and text.endswith("<!-- dev-skills:end -->\n"))

    def test_appends_after_user_text_and_leaves_it_byte_identical(self) -> None:
        user = "# mine\n\nkeep this  \n\ttabbed\n"
        self.f.write_text(user, encoding="utf-8")
        self.apply()
        self.assertTrue(self.f.read_text(encoding="utf-8").startswith(user))

    def test_rerun_replaces_the_block_in_place(self) -> None:
        self.f.write_text("top\n", encoding="utf-8")
        self.apply("/opt/one")
        self.f.write_text(self.f.read_text(encoding="utf-8") + "tail after\n", encoding="utf-8")
        self.apply("/opt/two")
        new = self.f.read_text(encoding="utf-8")
        self.assertEqual(new.count("dev-skills:begin"), 1)
        self.assertIn("/opt/two/x", new)
        self.assertNotIn("/opt/one", new)
        self.assertTrue(new.startswith("top\n<!-- dev-skills:begin"))
        self.assertTrue(new.endswith("<!-- dev-skills:end -->\ntail after\n"))

    def test_same_render_is_a_no_op(self) -> None:
        self.apply()
        before = self.f.read_bytes()
        mtime = self.f.stat().st_mtime_ns
        self.apply()
        self.assertEqual(self.f.read_bytes(), before)
        self.assertEqual(self.f.stat().st_mtime_ns, mtime)

    def test_remove_restores_the_original_bytes(self) -> None:
        for original in ("", "a\n", "a\n\nb\n", "a\n\n", "no newline at end", "a\r\nb\r\n"):
            self.f.write_bytes(original.encode())
            self.apply()
            self.assertEqual(run("remove", "--file", str(self.f)).returncode, 0)
            expect = original if original.endswith("\n") or not original else original + "\n"
            self.assertEqual(self.f.read_bytes(), expect.encode(), msg=repr(original))

    def test_dry_run_writes_nothing_and_shows_a_diff(self) -> None:
        self.f.write_text("a\n", encoding="utf-8")
        proc = self.apply(dry=True)
        self.assertEqual(self.f.read_text(encoding="utf-8"), "a\n")
        self.assertIn("+beta", proc.stdout)

    def test_damaged_markers_are_refused_and_nothing_changes(self) -> None:
        for bad in ("<!-- dev-skills:begin x -->\nno end\n", "<!-- dev-skills:end -->\nx\n<!-- dev-skills:begin x -->\n"):
            self.f.write_text(bad, encoding="utf-8")
            proc = self.apply()
            self.assertEqual(proc.returncode, 1)
            self.assertIn("damaged", proc.stderr)
            self.assertEqual(self.f.read_text(encoding="utf-8"), bad)

    def test_trailing_text_on_the_end_line_and_a_half_edited_begin_are_refused(self) -> None:
        for bad in ("<!-- dev-skills:begin x -->\nbody\n<!-- dev-skills:end --> mine\n", "<!-- dev-skills:begin\nbody\n<!-- dev-skills:end -->\n"):
            self.f.write_text(bad, encoding="utf-8")
            if bad.endswith("mine\n"):
                self.assertEqual(self.apply().returncode, 1)
            self.assertEqual(self.f.read_text(encoding="utf-8"), bad)

    def test_a_symlinked_instruction_file_keeps_its_link(self) -> None:
        target = self.root / "real.md"
        target.write_text("mine\n", encoding="utf-8")
        self.f.symlink_to(target)
        self.apply()
        self.assertTrue(self.f.is_symlink())
        self.assertIn("dev-skills:begin", target.read_text(encoding="utf-8"))
        run("remove", "--file", str(self.f))
        self.assertEqual(target.read_text(encoding="utf-8"), "mine\n")

    def test_mode_of_an_existing_file_is_kept(self) -> None:
        self.f.write_text("a\n", encoding="utf-8")
        self.f.chmod(0o600)
        self.apply()
        self.assertEqual(self.f.stat().st_mode & 0o777, 0o600)


class TemplatesTest(unittest.TestCase):
    def test_no_home_paths(self) -> None:
        for name in MASTERS:
            text = (TEMPLATES / f"{name}.md").read_text(encoding="utf-8")
            self.assertNotIn("/home/", text, msg=name)
            self.assertNotIn("Fullstack", text, msg=name)
            self.assertIn("{{DS}}", text, msg=name)
            self.assertNotIn("dev-skills:begin", text, msg=name)

    def test_standing_orders_paths_follow_the_install_root(self) -> None:
        self.assertNotIn("/home/", (REPO / "hooks" / "standing-orders.md").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as d:
            hooks = Path(d) / "in&st" / "hooks"
            hooks.mkdir(parents=True)
            for f in ("post-compact.sh", "standing-orders.md"):
                (hooks / f).write_bytes((REPO / "hooks" / f).read_bytes())
            out = subprocess.run(["bash", str(hooks / "post-compact.sh")], input="", capture_output=True, text=True, check=True).stdout
            self.assertNotIn("{{DS}}", out)
            self.assertIn(f"{Path(d) / 'in&st'}/skills/delegation/models.md", out)
            self.assertNotIn("~/Fullstack", out)


if __name__ == "__main__":
    unittest.main()
