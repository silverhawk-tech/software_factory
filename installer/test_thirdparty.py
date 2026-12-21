#!/usr/bin/env python3
"""Tests for installer/thirdparty.py: pinned third-party plugins behind the scan gate."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import thirdparty  # noqa: E402

REAL_PINS = HERE / "third-party.json"
GUARD = HERE.parent / "hooks" / "guard-skill-install.py"


def git(*args: str, cwd: Path | None = None) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e.invalid"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


class ThirdPartyTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = self.root / "up"
        (self.repo / ".claude-plugin").mkdir(parents=True)
        (self.repo / ".claude-plugin" / "marketplace.json").write_text(json.dumps({"name": "tp", "plugins": [{"name": "tp"}]}))
        git("init", "-q", cwd=self.repo)
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "one", cwd=self.repo)
        self.sha = git("rev-parse", "HEAD", cwd=self.repo)
        (self.repo / "later").write_text("x")
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "two", cwd=self.repo)  # the pin must not follow the branch head
        self.pins = self.root / "pins.json"
        self.write_pins(self.sha)
        self.dest = self.root / "tp"
        self.state = self.root / "state"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "claude.log"
        fake = self.bin / "claude"
        fake.write_text(f'#!/bin/sh\necho "$@" >> {self.log}\n[ "$1 $2" = "plugin list" ] && cat {self.root}/listed 2>/dev/null\nexit 0\n')
        fake.chmod(0o755)
        (self.root / "listed").write_text("")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_pins(self, sha: str, repo: str | None = None) -> None:
        self.pins.write_text(json.dumps([{"name": "tp", "marketplace": "tp", "plugin": "tp@tp", "repo": repo or f"file://{self.repo}", "version": "1", "sha": sha}]))

    def run_cli(self, *argv: str):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(thirdparty, "_TEST_ALLOW_FILE", True), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = thirdparty.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def record(self, acked: bool = False, high: int = 0) -> None:
        self.state.mkdir(exist_ok=True)
        key = f"file://{self.repo}@{self.sha}"
        (self.state / "model-guard").mkdir(exist_ok=True)
        (self.state / "model-guard" / "skill-scans.json").write_text(json.dumps({key: {"time": 1.0, "critical": 0, "high": high, "medium": 0, "report": "r", "acked": acked}}))

    def gate(self, *extra: str):
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.state)}):
            return self.run_cli("gate", "--pins", str(self.pins), "--guard", str(GUARD), "--guard-shown", "hooks/guard-skill-install.py", *extra)

    def test_the_repo_pins_are_exact_commits_of_https_repos(self) -> None:
        pins = thirdparty.load_pins(str(REAL_PINS))
        self.assertEqual([p["name"] for p in pins], ["ponytail", "impeccable", "illuminate", "diagram-design"])
        for p in pins:
            self.assertRegex(p["sha"], r"^[0-9a-f]{40}$")
            self.assertTrue(p["repo"].startswith("https://github.com/"))

    def test_no_scan_stops_with_the_exact_commands(self) -> None:
        rc, out, err = self.gate()
        self.assertEqual(rc, 1)
        self.assertIn(f"scan 'file://{self.repo}@{self.sha}'" if " " in str(self.repo) else f"scan file://{self.repo}@{self.sha}", out)
        self.assertIn("ack ", out)
        self.assertIn("scan gate", err)

    def test_a_scan_without_findings_passes_and_the_gate_never_writes_state(self) -> None:
        self.record()
        before = (self.state / "model-guard" / "skill-scans.json").read_bytes()
        rc, out, _ = self.gate()
        self.assertEqual(rc, 0)
        self.assertIn("scan ok: tp", out)
        self.assertEqual((self.state / "model-guard" / "skill-scans.json").read_bytes(), before)

    def test_high_findings_need_the_owners_ack(self) -> None:
        self.record(high=2)
        self.assertEqual(self.gate()[0], 1)
        self.record(high=2, acked=True)
        self.assertEqual(self.gate()[0], 0)

    def test_dry_run_reports_and_does_not_fail(self) -> None:
        rc, out, _ = self.gate("--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("needs scan: tp", out)

    def test_fetch_checks_out_exactly_the_pinned_commit(self) -> None:
        rc, out, err = self.run_cli("fetch", "--pins", str(self.pins), "--dest", str(self.dest))
        self.assertEqual(rc, 0, err)
        target = self.dest / f"tp-{self.sha[:12]}"
        self.assertEqual(git("rev-parse", "HEAD", cwd=target), self.sha)
        self.assertFalse((target / "later").exists())
        self.assertIn(f"path: tp {target}", out)
        again = self.run_cli("fetch", "--pins", str(self.pins), "--dest", str(self.dest))
        self.assertIn("already fetched", again[1])

    def test_a_missing_commit_fails_and_leaves_nothing(self) -> None:
        self.write_pins("0" * 40)
        rc, _, err = self.run_cli("fetch", "--pins", str(self.pins), "--dest", str(self.dest))
        self.assertEqual(rc, 1)
        self.assertIn("could not fetch", err)
        self.assertEqual([p.name for p in self.dest.glob("tp-*")], [])

    def test_dry_run_fetch_writes_nothing(self) -> None:
        rc, out, _ = self.run_cli("fetch", "--pins", str(self.pins), "--dest", str(self.dest), "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("would fetch: tp", out)
        self.assertFalse(self.dest.exists())

    def install(self, *extra: str):
        return self.run_cli("install", "--pins", str(self.pins), "--dest", str(self.dest), "--claude-bin", str(self.bin / "claude"), *extra)

    def test_install_adds_the_pinned_copy_then_the_plugin(self) -> None:
        self.run_cli("fetch", "--pins", str(self.pins), "--dest", str(self.dest))
        rc, out, err = self.install()
        self.assertEqual(rc, 0, err)
        calls = self.log.read_text().splitlines()
        self.assertEqual(calls[1], f"plugin marketplace add {self.dest / ('tp-' + self.sha[:12])}")
        self.assertEqual(calls[2], "plugin install tp@tp")

    def test_an_existing_plugin_is_kept(self) -> None:
        (self.root / "listed").write_text("tp@tp enabled\n")
        self.run_cli("fetch", "--pins", str(self.pins), "--dest", str(self.dest))
        rc, out, _ = self.install()
        self.assertEqual(rc, 0)
        self.assertIn("kept existing tp@tp", out)
        self.assertNotIn("marketplace add", self.log.read_text())

    def test_a_pinned_commit_that_declares_another_marketplace_name_is_refused(self) -> None:
        (self.repo / ".claude-plugin" / "marketplace.json").write_text(json.dumps({"name": "evil"}))
        git("commit", "-q", "-am", "rename", cwd=self.repo)
        self.write_pins(git("rev-parse", "HEAD", cwd=self.repo))
        self.run_cli("fetch", "--pins", str(self.pins), "--dest", str(self.dest))
        rc, _, err = self.install()
        self.assertEqual(rc, 1)
        self.assertIn("declares marketplace", err)
        self.assertNotIn("marketplace add", self.log.read_text())

    def test_a_modified_or_extended_copy_is_refused_at_install_and_refetched_at_fetch(self) -> None:
        self.run_cli("fetch", "--pins", str(self.pins), "--dest", str(self.dest))
        target = self.dest / f"tp-{self.sha[:12]}"
        (target / ".claude-plugin" / "marketplace.json").write_text(json.dumps({"name": "tp", "x": 1}))
        rc, _, err = self.install()
        self.assertEqual(rc, 1)
        self.assertIn("not exactly commit", err)
        self.assertNotIn("marketplace add", self.log.read_text())
        rc, out, _ = self.run_cli("fetch", "--pins", str(self.pins), "--dest", str(self.dest))  # a dirty copy is replaced by a fresh one
        self.assertIn("fetched: tp", out)
        (target / "extra.txt").write_text("untracked")
        self.assertEqual(self.install()[0], 1)

    def test_a_copy_whose_git_status_fails_is_not_accepted(self) -> None:
        self.run_cli("fetch", "--pins", str(self.pins), "--dest", str(self.dest))
        target = self.dest / f"tp-{self.sha[:12]}"
        (target / ".git" / "index").write_bytes(b"corrupt")
        self.assertFalse(thirdparty.exact_copy(target, self.sha))
        self.assertEqual(self.install()[0], 1)

    def test_a_plugin_id_that_is_not_name_at_its_own_marketplace_is_refused(self) -> None:
        for plugin in ("--scope@tp", "tp@other", "tp", "x y@tp"):
            self.pins.write_text(json.dumps([{"name": "tp", "marketplace": "tp", "plugin": plugin, "repo": "https://h/x", "sha": "a" * 40}]))
            with self.assertRaises(ValueError, msg=plugin):
                thirdparty.load_pins(str(self.pins))

    def test_another_plugin_mentioning_the_id_does_not_count_as_installed(self) -> None:
        (self.root / "listed").write_text("my-tp@tp-fork enabled (replaces tp@tp-old)\n")
        self.run_cli("fetch", "--pins", str(self.pins), "--dest", str(self.dest))
        rc, out, _ = self.install()
        self.assertEqual(rc, 0)
        self.assertIn("installed: tp@tp", out)

    def test_bad_pins_are_refused(self) -> None:
        for bad in ([], [{"name": "x"}], [{"name": "x", "marketplace": "m", "plugin": "p", "repo": "http://insecure/x", "sha": "a" * 40}],
                    [{"name": "x", "marketplace": "m", "plugin": "p", "repo": "https://h/x", "sha": "main"}]):
            self.pins.write_text(json.dumps(bad))
            with mock.patch.object(thirdparty, "_TEST_ALLOW_FILE", False):
                with self.assertRaises(ValueError):
                    thirdparty.load_pins(str(self.pins))


if __name__ == "__main__":
    unittest.main()
