#!/usr/bin/env python3
"""Unit tests for installer/merge.py."""

import json
import shlex
import stat
import subprocess
import sys
import shutil
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MERGE_PY = REPO_ROOT / "installer" / "merge.py"
WIRING_JSON = REPO_ROOT / "hooks" / "wiring.json"


def run_merge(
    target: Path,
    prefix: str,
    section: str = "claude",
    template: Path = WIRING_JSON,
    dry_run: bool = False,
    backup_dir: Path | None = None,
    remove: bool = False,
) -> subprocess.CompletedProcess[str]:
    cmd = [
        sys.executable,
        str(MERGE_PY),
        "--target",
        str(target),
        "--template",
        str(template),
        "--section",
        section,
        "--prefix",
        prefix,
    ]
    if dry_run:
        cmd.append("--dry-run")
    if backup_dir is not None:
        cmd.extend(["--backup-dir", str(backup_dir)])
    if remove:
        cmd.append("--remove")
    return subprocess.run(cmd, capture_output=True, text=True)


class TestMerge(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="test_merge_")
        self.tmp_dir = Path(self._tmp.name)
        self.prefix = str(self.tmp_dir / "ds" / "current")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_missing_file_creates_with_0600_and_hooks(self) -> None:
        target = self.tmp_dir / "nested" / "settings.json"
        res = run_merge(target, self.prefix)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(target.exists())
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertIn("guard-secrets.py", res.stdout)

        data = json.loads(target.read_text(encoding="utf-8"))
        self.assertIn("hooks", data)
        self.assertIn("PreToolUse", data["hooks"])
        commands = [
            h["command"]
            for group in data["hooks"].values()
            for entry in group
            for h in entry.get("hooks", [])
        ]
        self.assertEqual(len(commands), 20)
        for cmd in commands:
            self.assertIn(self.prefix + "/", cmd)
            self.assertNotIn("{{DS}}", cmd)

    def test_empty_file_treated_as_empty_object(self) -> None:
        target = self.tmp_dir / "settings.json"
        target.write_text("   \n", encoding="utf-8")
        res = run_merge(target, self.prefix)
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(target.read_text(encoding="utf-8"))
        self.assertIn("hooks", data)
        self.assertIn("PreToolUse", data["hooks"])

    def test_unrelated_hooks_and_other_keys_kept(self) -> None:
        target = self.tmp_dir / "settings.json"
        initial = {
            "model": "sonnet",
            "permissions": {"deny": ["Bash(rm -rf /)"]},
            "hooks": {
                "Notification": [
                    {
                        "matcher": "*",
                        "hooks": [{"type": "command", "command": "echo notify"}],
                    }
                ]
            },
        }
        target.write_text(json.dumps(initial, indent=2) + "\n", encoding="utf-8")

        res = run_merge(target, self.prefix)
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(data["model"], "sonnet")
        self.assertEqual(data["permissions"], {"deny": ["Bash(rm -rf /)"]})
        self.assertEqual(
            data["hooks"]["Notification"],
            initial["hooks"]["Notification"],
        )
        self.assertIn("PreToolUse", data["hooks"])

    def test_user_hooks_on_same_event_kept_in_place(self) -> None:
        target = self.tmp_dir / "settings.json"
        user_group_before = {
            "matcher": "Bash",
            "hooks": [{"type": "command", "command": "echo user-before"}],
        }
        user_group_after = {
            "matcher": "Edit",
            "hooks": [{"type": "command", "command": "echo user-after"}],
        }
        stale_managed_group = {
            "matcher": "Bash",
            "hooks": [
                {"type": "command", "command": f"python3 {self.prefix}/hooks/old.py"}
            ],
        }
        initial = {
            "hooks": {
                "PreToolUse": [
                    user_group_before,
                    stale_managed_group,
                    user_group_after,
                ]
            }
        }
        target.write_text(json.dumps(initial, indent=2) + "\n", encoding="utf-8")

        res = run_merge(target, self.prefix)
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(target.read_text(encoding="utf-8"))
        pre_groups = data["hooks"]["PreToolUse"]

        self.assertEqual(pre_groups[0], user_group_before)
        self.assertEqual(pre_groups[-1], user_group_after)
        all_cmds = [h["command"] for g in pre_groups for h in g["hooks"]]
        self.assertNotIn(f"python3 {self.prefix}/hooks/old.py", all_cmds)
        self.assertIn(f"python3 {self.prefix}/hooks/guard-secrets.py", all_cmds)

    def test_second_run_empty_diff_and_identical_bytes(self) -> None:
        target = self.tmp_dir / "settings.json"
        res1 = run_merge(target, self.prefix)
        self.assertEqual(res1.returncode, 0, res1.stderr)
        self.assertNotEqual(res1.stdout, "")
        bytes_after_first = target.read_bytes()

        res2 = run_merge(target, self.prefix)
        self.assertEqual(res2.returncode, 0, res2.stderr)
        self.assertEqual(res2.stdout, "")
        self.assertEqual(target.read_bytes(), bytes_after_first)

    def test_backup_made_before_write_and_not_overwritten_on_rerun(self) -> None:
        target = self.tmp_dir / "settings.json"
        backup_dir = self.tmp_dir / "backups"
        original_bytes = b'{"model": "original"}\n'
        target.write_bytes(original_bytes)

        res1 = run_merge(target, self.prefix, backup_dir=backup_dir)
        self.assertEqual(res1.returncode, 0, res1.stderr)
        backup_file = backup_dir / "settings.json"
        self.assertTrue(backup_file.exists())
        self.assertEqual(backup_file.read_bytes(), original_bytes)

        # Modify target again and rerun with the same backup_dir
        modified_data = json.loads(target.read_text(encoding="utf-8"))
        modified_data["hooks"]["PreToolUse"] = []
        target.write_text(json.dumps(modified_data, indent=2) + "\n", encoding="utf-8")

        res2 = run_merge(target, self.prefix, backup_dir=backup_dir)
        self.assertEqual(res2.returncode, 0, res2.stderr)
        self.assertEqual(backup_file.read_bytes(), original_bytes)

    def test_dry_run_writes_nothing(self) -> None:
        # Case 1: missing target
        missing_target = self.tmp_dir / "nonexistent_dir" / "settings.json"
        backup_dir = self.tmp_dir / "backups_missing"
        res1 = run_merge(
            missing_target, self.prefix, dry_run=True, backup_dir=backup_dir
        )
        self.assertEqual(res1.returncode, 0, res1.stderr)
        self.assertIn("guard-secrets.py", res1.stdout)
        self.assertFalse(missing_target.parent.exists())
        self.assertFalse(backup_dir.exists())

        # Case 2: existing target
        existing_target = self.tmp_dir / "settings.json"
        original_bytes = b'{"model": "keep-me"}\n'
        existing_target.write_bytes(original_bytes)
        backup_dir2 = self.tmp_dir / "backups_existing"

        res2 = run_merge(
            existing_target, self.prefix, dry_run=True, backup_dir=backup_dir2
        )
        self.assertEqual(res2.returncode, 0, res2.stderr)
        self.assertIn("guard-secrets.py", res2.stdout)
        self.assertEqual(existing_target.read_bytes(), original_bytes)
        self.assertFalse(backup_dir2.exists())

    def test_malformed_json_exits_2_and_leaves_file_unchanged(self) -> None:
        target = self.tmp_dir / "settings.json"
        bad_bytes = b"{not valid json\n"
        target.write_bytes(bad_bytes)

        res = run_merge(target, self.prefix)
        self.assertEqual(res.returncode, 2)
        self.assertNotEqual(res.stderr.strip(), "")
        self.assertEqual(target.read_bytes(), bad_bytes)

    def test_redaction_in_diff_only_preserves_written_value(self) -> None:
        target = self.tmp_dir / "settings.json"
        initial = {
            "apiKey": "abc123",
            "authToken": "tok999",
            "password": "pw1",
            "mySecret": "sec1",
        }
        target.write_text(json.dumps(initial, indent=2) + "\n", encoding="utf-8")

        res = run_merge(target, self.prefix)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn('"apiKey": "***"', res.stdout)
        self.assertNotIn("abc123", res.stdout)
        self.assertNotIn("tok999", res.stdout)
        self.assertNotIn("pw1", res.stdout)
        self.assertNotIn("sec1", res.stdout)

        written = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(written["apiKey"], "abc123")
        self.assertEqual(written["authToken"], "tok999")
        self.assertEqual(written["password"], "pw1")
        self.assertEqual(written["mySecret"], "sec1")

    def test_codex_section_renders(self) -> None:
        target = self.tmp_dir / "codex-hooks.json"
        res = run_merge(target, self.prefix, section="codex")
        self.assertEqual(res.returncode, 0, res.stderr)

        data = json.loads(target.read_text(encoding="utf-8"))
        self.assertIn("hooks", data)
        pre = data["hooks"]["PreToolUse"]
        cmds = [h["command"] for g in pre for h in g["hooks"]]
        self.assertEqual(
            cmds,
            [
                f"python3 {self.prefix}/hooks/guard-merge.py",
                f"python3 {self.prefix}/hooks/guard-secrets.py",
                f"python3 {self.prefix}/hooks/guard-config.py",
            ],
        )

    def test_compact_secret_never_leaks_and_nested_secret_values_redacted(self) -> None:
        target = self.tmp_dir / "settings.json"
        target.write_text('{"apiKey":"s3cr3tvalue","x":1}\n', encoding="utf-8")

        res = run_merge(target, self.prefix)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("s3cr3tvalue", res.stdout)
        self.assertIn('"apiKey": "***"', res.stdout)

        written = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(written["apiKey"], "s3cr3tvalue")
        self.assertEqual(written["x"], 1)

        target_nested = self.tmp_dir / "settings_nested.json"
        nested_initial = {
            "authConfig": {"nested": "top-secret"},
            "tokens": ["tok-a", "tok-b"],
        }
        target_nested.write_text(
            json.dumps(nested_initial, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )

        res_nested = run_merge(target_nested, self.prefix)
        self.assertEqual(res_nested.returncode, 0, res_nested.stderr)
        self.assertNotIn("top-secret", res_nested.stdout)
        self.assertNotIn("tok-a", res_nested.stdout)
        self.assertNotIn("tok-b", res_nested.stdout)
        self.assertIn('"authConfig": "***"', res_nested.stdout)
        self.assertIn('"tokens": "***"', res_nested.stdout)

        written_nested = json.loads(target_nested.read_text(encoding="utf-8"))
        self.assertEqual(written_nested["authConfig"], {"nested": "top-secret"})
        self.assertEqual(written_nested["tokens"], ["tok-a", "tok-b"])

    def test_prefix_with_space_quotes_safely_and_is_idempotent(self) -> None:
        spaced_prefix = str(self.tmp_dir / "dir with space" / "current")
        target = self.tmp_dir / "settings.json"

        res1 = run_merge(target, spaced_prefix)
        self.assertEqual(res1.returncode, 0, res1.stderr)
        data = json.loads(target.read_text(encoding="utf-8"))
        cmds = [
            h["command"]
            for group in data["hooks"].values()
            for entry in group
            for h in entry.get("hooks", [])
        ]
        self.assertEqual(len(cmds), 20)
        for cmd in cmds:
            tokens = shlex.split(cmd)
            self.assertGreaterEqual(len(tokens), 2)
            self.assertIn(tokens[0], ("python3", "bash"))
            self.assertTrue(tokens[1].startswith(spaced_prefix + "/"))

        bytes_after_first = target.read_bytes()
        res2 = run_merge(target, spaced_prefix)
        self.assertEqual(res2.returncode, 0, res2.stderr)
        self.assertEqual(res2.stdout, "")
        self.assertEqual(target.read_bytes(), bytes_after_first)

    def test_user_hooks_referencing_prefix_as_arg_or_echo_are_kept(self) -> None:
        target = self.tmp_dir / "settings.json"
        arg_hook = {
            "matcher": "Bash",
            "hooks": [
                {
                    "type": "command",
                    "command": f"python3 /somewhere/else.py {self.prefix}/x",
                }
            ],
        }
        echo_hook = {
            "matcher": "Edit",
            "hooks": [
                {
                    "type": "command",
                    "command": f"echo {self.prefix}/hooks/a.py",
                }
            ],
        }
        initial = {"hooks": {"PreToolUse": [arg_hook, echo_hook]}}
        target.write_text(json.dumps(initial, indent=2) + "\n", encoding="utf-8")

        res = run_merge(target, self.prefix)
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(target.read_text(encoding="utf-8"))
        pre_cmds = [
            h["command"] for g in data["hooks"]["PreToolUse"] for h in g["hooks"]
        ]
        self.assertIn(f"python3 /somewhere/else.py {self.prefix}/x", pre_cmds)
        self.assertIn(f"echo {self.prefix}/hooks/a.py", pre_cmds)

    def test_symlinked_target_writes_through_and_preserves_symlink(self) -> None:
        real_dir = self.tmp_dir / "real_dir"
        real_dir.mkdir()
        real_file = real_dir / "real-settings.json"
        real_file.write_text('{"model": "sonnet"}\n', encoding="utf-8")

        link_dir = self.tmp_dir / "link_dir"
        link_dir.mkdir()
        symlink_target = link_dir / "settings.json"
        symlink_target.symlink_to(real_file)

        backup_dir = self.tmp_dir / "backups"
        res = run_merge(symlink_target, self.prefix, backup_dir=backup_dir)
        self.assertEqual(res.returncode, 0, res.stderr)

        self.assertTrue(symlink_target.is_symlink())
        self.assertEqual(symlink_target.resolve(), real_file.resolve())

        data = json.loads(real_file.read_text(encoding="utf-8"))
        self.assertEqual(data["model"], "sonnet")
        self.assertIn("hooks", data)
        self.assertIn("PreToolUse", data["hooks"])
        self.assertTrue((backup_dir / "real-settings.json").exists())


class EmptyGroupKept(unittest.TestCase):
    def test_user_empty_group_is_kept(self) -> None:
        import tempfile, json, subprocess, sys
        from pathlib import Path
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        target = d / "settings.json"
        target.write_text(json.dumps({"hooks": {"Stop": [{"matcher": "x", "hooks": []}]}}), encoding="utf-8")
        here = Path(__file__).resolve().parent
        subprocess.run([sys.executable, str(here / "merge.py"), "--target", str(target), "--template", str(here.parent / "hooks" / "wiring.json"), "--section", "claude", "--prefix", str(d / "current")], check=True, capture_output=True)
        groups = json.loads(target.read_text(encoding="utf-8"))["hooks"]["Stop"]
        self.assertIn({"matcher": "x", "hooks": []}, groups)


class TestLegacyMigrationRemoveAndRedaction(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="test_merge_t2a_")
        self.tmp_dir = Path(self._tmp.name)
        self.prefix = str(self.tmp_dir / "ds" / "current")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_retired_context_watch_removed_from_old_install(self) -> None:
        checkout = self.tmp_dir / "old-checkout"
        (checkout / ".claude-plugin").mkdir(parents=True)
        (checkout / ".claude-plugin" / "plugin.json").write_text('{"name": "dev-skills"}', encoding="utf-8")
        old = {"hooks": {"UserPromptSubmit": [{"hooks": [
            {"type": "command", "command": f"python3 {checkout}/hooks/context-watch.py"},
            {"type": "command", "command": "python3 /somewhere/else/hooks/mine.py"},
        ]}]}}
        target = self.tmp_dir / "settings.json"
        target.write_text(json.dumps(old) + "\n", encoding="utf-8")
        res = run_merge(target, self.prefix)
        self.assertEqual(res.returncode, 0, res.stderr)
        cmds = [h["command"] for gs in json.loads(target.read_text(encoding="utf-8"))["hooks"].values() for g in gs for h in g.get("hooks", [])]
        self.assertFalse(any("context-watch" in c for c in cmds))
        self.assertIn("python3 /somewhere/else/hooks/mine.py", cmds)

    def test_users_own_context_watch_kept(self) -> None:
        for own in ("python3 /home/alice/my-project/hooks/context-watch.py", "python3 /home/alice/dev-skills/hooks/context-watch.py"):
            self._own_kept(own)

    def _own_kept(self, own: str) -> None:
        target = self.tmp_dir / "settings.json"
        target.write_text(json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": own}]}]}}) + "\n", encoding="utf-8")
        for remove in (False, True):
            self.assertEqual(run_merge(target, self.prefix, remove=remove).returncode, 0)
            cmds = [h["command"] for gs in json.loads(target.read_text(encoding="utf-8"))["hooks"].values() for g in gs for h in g.get("hooks", [])]
            self.assertIn(own, cmds)

    def test_legacy_all_17_entries_migrated_and_user_hook_kept(self) -> None:
        legacy_dir = "/opt/old-checkout/dev-skills"
        raw_wiring = WIRING_JSON.read_text(encoding="utf-8")
        legacy_wiring = json.loads(raw_wiring.replace("{{DS}}", legacy_dir))
        user_group = {
            "matcher": "Bash",
            "hooks": [
                {
                    "type": "command",
                    "command": "python3 /somewhere/else/hooks/other.py",
                }
            ],
        }
        initial = {"model": "sonnet", "hooks": legacy_wiring["claude"]}
        initial["hooks"]["PreToolUse"].insert(0, user_group)

        target = self.tmp_dir / "settings.json"
        target.write_text(json.dumps(initial, indent=2) + "\n", encoding="utf-8")

        res1 = run_merge(target, self.prefix)
        self.assertEqual(res1.returncode, 0, res1.stderr)
        data = json.loads(target.read_text(encoding="utf-8"))
        all_cmds = [
            h["command"]
            for groups in data["hooks"].values()
            for g in groups
            for h in g.get("hooks", [])
        ]
        managed_cmds = [c for c in all_cmds if self.prefix + "/" in c]
        legacy_cmds = [c for c in all_cmds if legacy_dir in c]

        self.assertEqual(len(managed_cmds), 20)
        self.assertEqual(len(legacy_cmds), 0)
        self.assertIn("python3 /somewhere/else/hooks/other.py", all_cmds)
        self.assertEqual(len(all_cmds), 21)

        bytes_after_first = target.read_bytes()
        res2 = run_merge(target, self.prefix)
        self.assertEqual(res2.returncode, 0, res2.stderr)
        self.assertEqual(res2.stdout, "")
        self.assertEqual(target.read_bytes(), bytes_after_first)

    def test_legacy_other_script_kept_and_matching_rel_migrated(self) -> None:
        target = self.tmp_dir / "settings.json"
        initial = {
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "Bash",
                        "hooks": [
                            {
                                "type": "command",
                                "command": "python3 /somewhere/else/hooks/other.py",
                            },
                            {
                                "type": "command",
                                "command": "python3 /x/hooks/guard-secrets.py",
                            },
                        ],
                    }
                ]
            }
        }
        target.write_text(json.dumps(initial, indent=2) + "\n", encoding="utf-8")

        res = run_merge(target, self.prefix)
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(target.read_text(encoding="utf-8"))
        pre_cmds = [
            h["command"]
            for g in data["hooks"]["PreToolUse"]
            for h in g.get("hooks", [])
        ]
        self.assertIn("python3 /somewhere/else/hooks/other.py", pre_cmds)
        self.assertNotIn("python3 /x/hooks/guard-secrets.py", pre_cmds)
        self.assertIn(f"python3 {self.prefix}/hooks/guard-secrets.py", pre_cmds)

    def test_remove_leaves_user_hooks_and_keys_and_drops_empty_hooks(self) -> None:
        # Case 1: user has other hooks and keys
        target = self.tmp_dir / "settings.json"
        initial = {
            "model": "sonnet",
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "Bash",
                        "hooks": [{"type": "command", "command": "echo user-hook"}],
                    }
                ],
                "Stop": [{"matcher": "x", "hooks": []}],
            },
        }
        original_text = json.dumps(initial, indent=2) + "\n"
        target.write_text(original_text, encoding="utf-8")

        res_install = run_merge(target, self.prefix)
        self.assertEqual(res_install.returncode, 0, res_install.stderr)

        backup_dir = self.tmp_dir / "backups"
        res_remove = run_merge(
            target, self.prefix, backup_dir=backup_dir, remove=True
        )
        self.assertEqual(res_remove.returncode, 0, res_remove.stderr)
        self.assertNotEqual(res_remove.stdout, "")
        self.assertTrue((backup_dir / "settings.json").exists())
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), initial)

        # Case 2: user has only non-hook keys -> top-level "hooks" key dropped
        target_no_hooks = self.tmp_dir / "settings_no_hooks.json"
        initial_no_hooks = {"model": "sonnet"}
        target_no_hooks.write_text(
            json.dumps(initial_no_hooks, indent=2) + "\n", encoding="utf-8"
        )
        res_ins2 = run_merge(target_no_hooks, self.prefix)
        self.assertEqual(res_ins2.returncode, 0, res_ins2.stderr)
        res_rem2 = run_merge(target_no_hooks, self.prefix, remove=True)
        self.assertEqual(res_rem2.returncode, 0, res_rem2.stderr)
        self.assertEqual(
            json.loads(target_no_hooks.read_text(encoding="utf-8")),
            initial_no_hooks,
        )

    def test_remove_without_managed_hooks_changes_nothing(self) -> None:
        target = self.tmp_dir / "settings.json"
        original_bytes = b'{"model":"sonnet","hooks":{"Notification":[{"matcher":"*","hooks":[{"type":"command","command":"echo hi"}]}]}}\n'
        target.write_bytes(original_bytes)

        res = run_merge(target, self.prefix, remove=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertEqual(target.read_bytes(), original_bytes)

    def test_remove_dry_run_writes_nothing(self) -> None:
        target = self.tmp_dir / "settings.json"
        res_install = run_merge(target, self.prefix)
        self.assertEqual(res_install.returncode, 0, res_install.stderr)
        installed_bytes = target.read_bytes()
        backup_dir = self.tmp_dir / "backups_dry"

        res_dry = run_merge(
            target, self.prefix, dry_run=True, backup_dir=backup_dir, remove=True
        )
        self.assertEqual(res_dry.returncode, 0, res_dry.stderr)
        self.assertIn("guard-secrets.py", res_dry.stdout)
        self.assertEqual(target.read_bytes(), installed_bytes)
        self.assertFalse(backup_dir.exists())

    def test_inline_secret_redaction_in_diff_only(self) -> None:
        target = self.tmp_dir / "settings.json"
        api_secret = "abc123" + "supersecret"
        gh_token = "ghp_" + "a" * 20
        cmd_arg = f"python3 x.py --api-key {api_secret}"
        cmd_tok = f"python3 y.py {gh_token}"
        initial = {
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "Bash",
                        "hooks": [
                            {"type": "command", "command": cmd_arg},
                            {"type": "command", "command": cmd_tok},
                        ],
                    }
                ]
            }
        }
        target.write_text(json.dumps(initial, indent=2) + "\n", encoding="utf-8")

        res = run_merge(target, self.prefix)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn(api_secret, res.stdout)
        self.assertNotIn(gh_token, res.stdout)
        self.assertIn("guard-secrets.py", res.stdout)

        written = json.loads(target.read_text(encoding="utf-8"))
        pre_cmds = [
            h["command"]
            for g in written["hooks"]["PreToolUse"]
            for h in g.get("hooks", [])
        ]
        self.assertIn(cmd_arg, pre_cmds)
        self.assertIn(cmd_tok, pre_cmds)


class QuotedSecretRedaction(unittest.TestCase):
    def test_quoted_value_with_spaces_fully_redacted(self) -> None:
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import merge
        out = merge._redact_str('python3 x.py --token="alpha beta" --keep 1')
        self.assertNotIn("alpha", out)
        self.assertNotIn("beta", out)
        self.assertIn("--keep 1", out)


if __name__ == "__main__":
    unittest.main()
