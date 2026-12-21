#!/usr/bin/env python3
"""Tests for installer/mcp.py: MCP wiring and deny permissions."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
MCP = HERE / "mcp.py"
DENY = HERE / "templates" / "permissions-deny.json"
sys.path.insert(0, str(HERE))
import merge  # noqa: E402


class McpTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        mk = self.bin / "markitdown-mcp"
        mk.write_text("#!/bin/sh\nexit 0\n")
        mk.chmod(0o755)
        node = self.bin / "node"
        node.write_text("#!/bin/sh\nexit 0\n")
        node.chmod(0o755)
        self.deleg = self.root / "deleg"
        (self.deleg / "dist" / "cli").mkdir(parents=True)
        (self.deleg / "dist" / "cli" / "index.js").write_text("//\n")
        self.f = self.root / "claude.json"
        self.env = {**os.environ, "PATH": f"{self.bin}{os.pathsep}/usr/bin{os.pathsep}/bin"}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_mcp(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(MCP), *args], capture_output=True, text=True, env=self.env, check=False)

    def wire(self, agent: str, with_list: str, *extra: str) -> subprocess.CompletedProcess:
        return self.run_mcp("wire", "--agent", agent, "--file", str(self.f), "--with", with_list, *extra)

    def test_adds_missing_servers_and_keeps_everything_else(self) -> None:
        self.f.write_text(json.dumps({"theme": "dark", "mcpServers": {"mine": {"command": "x"}}}))
        self.assertEqual(self.wire("claude", "mcp:markitdown,mcp:firecrawl").returncode, 0)
        d = json.loads(self.f.read_text())
        self.assertEqual(d["theme"], "dark")
        self.assertEqual(d["mcpServers"]["mine"], {"command": "x"})
        self.assertEqual(d["mcpServers"]["markitdown"]["command"], str(self.bin / "markitdown-mcp"))
        self.assertEqual(d["mcpServers"]["firecrawl"], {"type": "http", "url": "https://mcp.firecrawl.dev/v2/mcp"})

    def test_an_existing_server_of_the_same_name_is_not_overwritten(self) -> None:
        self.f.write_text(json.dumps({"mcpServers": {"firecrawl": {"type": "http", "url": "https://mine.example/mcp"}}}))
        proc = self.wire("claude", "mcp:firecrawl")
        self.assertIn("kept existing firecrawl", proc.stdout)
        self.assertEqual(json.loads(self.f.read_text())["mcpServers"]["firecrawl"]["url"], "https://mine.example/mcp")

    def test_rerun_changes_nothing(self) -> None:
        self.wire("claude", "mcp:markitdown,mcp:firecrawl")
        before = self.f.read_bytes()
        self.wire("claude", "mcp:markitdown,mcp:firecrawl")
        self.assertEqual(self.f.read_bytes(), before)

    def test_dry_run_writes_nothing_and_prints_a_diff(self) -> None:
        proc = self.wire("claude", "mcp:firecrawl", "--dry-run")
        self.assertFalse(self.f.exists())
        self.assertIn("+", proc.stdout)

    def test_no_key_is_written_and_a_secret_in_the_file_is_redacted_in_the_diff(self) -> None:
        key = "sk-" + "a" * 24
        self.f.write_text(json.dumps({"mcpServers": {"x": {"env": {"K": key}}}}))
        proc = self.wire("claude", "mcp:firecrawl", "--dry-run")
        self.assertNotIn(key, proc.stdout)
        self.wire("claude", "mcp:markitdown,mcp:firecrawl,mcp:ai-delegator", "--delegator-path", str(self.deleg))
        added = json.loads(self.f.read_text())["mcpServers"]
        for name in ("markitdown", "firecrawl", "ai-delegator"):
            self.assertEqual(merge.redact(added[name]), added[name], msg=name)

    def test_delegator_needs_a_built_checkout_and_ci_master_needs_a_path(self) -> None:
        proc = self.wire("claude", "mcp:ai-delegator")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("--delegator-path", proc.stdout)
        self.assertFalse(self.f.exists())
        ok = self.wire("claude", "mcp:ai-delegator", "--delegator-path", str(self.deleg))
        self.assertEqual(ok.returncode, 0)
        entry = json.loads(self.f.read_text())["mcpServers"]["ai-delegator"]
        self.assertEqual(entry["args"], [str(self.deleg / "dist" / "cli" / "index.js"), "serve"])

    def test_gemini_shape_and_a_symlinked_file_keeps_its_link(self) -> None:
        real = self.root / "real.json"
        real.write_text("{}")
        self.f.symlink_to(real)
        self.wire("gemini", "mcp:markitdown,mcp:firecrawl")
        self.assertTrue(self.f.is_symlink())
        d = json.loads(real.read_text())["mcpServers"]
        self.assertEqual(d["firecrawl"], {"serverUrl": "https://mcp.firecrawl.dev/v2/mcp"})
        self.assertNotIn("type", d["markitdown"])

    def test_a_broken_json_file_is_refused_and_left_alone(self) -> None:
        self.f.write_text("{not json")
        proc = self.wire("claude", "mcp:firecrawl")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.f.read_text(), "{not json")

    def test_file_mode_is_kept_and_a_new_file_is_private(self) -> None:
        self.f.write_text("{}")
        self.f.chmod(0o640)
        self.wire("claude", "mcp:firecrawl")
        self.assertEqual(stat.S_IMODE(self.f.stat().st_mode), 0o640)
        new = self.root / "new.json"
        self.run_mcp("wire", "--agent", "claude", "--file", str(new), "--with", "mcp:firecrawl")
        self.assertEqual(stat.S_IMODE(new.stat().st_mode), 0o600)

    def test_deny_only_adds_and_never_touches_mode_or_model(self) -> None:
        self.f.write_text(json.dumps({"model": "m", "permissions": {"defaultMode": "auto", "allow": ["A"], "deny": ["Mine", "Bash(sudo*)"]}}))
        self.assertEqual(self.run_mcp("deny", "--file", str(self.f), "--template", str(DENY)).returncode, 0)
        d = json.loads(self.f.read_text())
        self.assertEqual(d["model"], "m")
        self.assertEqual(d["permissions"]["defaultMode"], "auto")
        self.assertEqual(d["permissions"]["allow"], ["A"])
        self.assertEqual(d["permissions"]["deny"][:2], ["Mine", "Bash(sudo*)"])
        self.assertEqual(sorted(d["permissions"]["deny"]), sorted(set(["Mine"] + json.loads(DENY.read_text()))))
        before = self.f.read_bytes()
        self.run_mcp("deny", "--file", str(self.f), "--template", str(DENY))
        self.assertEqual(self.f.read_bytes(), before)

    def test_deny_on_a_missing_file_creates_only_permissions(self) -> None:
        self.run_mcp("deny", "--file", str(self.f), "--template", str(DENY))
        self.assertEqual(list(json.loads(self.f.read_text())), ["permissions"])

    def test_relative_paths_are_stored_absolute(self) -> None:
        proc = subprocess.run([sys.executable, str(MCP), "wire", "--agent", "claude", "--file", str(self.f), "--with", "mcp:ai-delegator", "--delegator-path", "deleg"],
                              capture_output=True, text=True, env=self.env, cwd=self.root, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        args = json.loads(self.f.read_text())["mcpServers"]["ai-delegator"]["args"]
        self.assertEqual(args[0], str(self.deleg.resolve() / "dist" / "cli" / "index.js"))

    def test_a_failing_codex_list_adds_nothing(self) -> None:
        log = self.root / "codex.log"
        fake = self.bin / "codex"
        fake.write_text(f'#!/bin/sh\necho "$@" >> {log}\n[ "$1 $2" = "mcp list" ] && exit 3\nexit 0\n')
        fake.chmod(0o755)
        proc = self.run_mcp("wire", "--agent", "codex", "--with", "mcp:firecrawl")
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("mcp add", log.read_text())

    def test_a_file_changed_during_the_merge_is_not_overwritten(self) -> None:
        self.f.write_text("{}")
        old = {}
        new = {"mcpServers": {"x": {}}}
        self.f.write_text('{"user": "edit"}')
        with self.assertRaises(ValueError):
            sys.path.insert(0, str(HERE))
            import mcp
            mcp._commit(self.f, old, new, "", False)
        self.assertEqual(self.f.read_text(), '{"user": "edit"}')

    def test_codex_uses_its_own_cli(self) -> None:
        log = self.root / "codex.log"
        fake = self.bin / "codex"
        fake.write_text(f'#!/bin/sh\necho "$@" >> {log}\nexit 0\n')
        fake.chmod(0o755)
        proc = self.run_mcp("wire", "--agent", "codex", "--with", "mcp:firecrawl,mcp:markitdown")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        calls = log.read_text()
        self.assertIn("mcp add firecrawl --url https://mcp.firecrawl.dev/v2/mcp", calls)
        self.assertIn(f"mcp add markitdown -- {self.bin / 'markitdown-mcp'}", calls)


if __name__ == "__main__":
    unittest.main()
