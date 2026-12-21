#!/usr/bin/env python3
"""Unit tests for installer/manage.py."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Optional

MANAGE_PY = Path(__file__).resolve().parent / "manage.py"


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(MANAGE_PY), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def write_text(path: Path, content: str, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    os.chmod(path, 0o755 if executable else 0o644)


def make_version_dir(
    ds_home: Path,
    version: str,
    files: Optional[Dict[str, str]] = None,
    commit: Optional[str] = None,
    write_tree: bool = False,
) -> Path:
    vdir = ds_home / version
    vdir.mkdir(parents=True, exist_ok=True)
    for rel, content in (files or {"README.md": f"release {version}\n"}).items():
        write_text(vdir / rel, content)
    if commit is not None:
        write_text(vdir / ".ds-commit", commit + "\n")
    if write_tree:
        res = run_cli("treehash", "write", str(vdir))
        assert res.returncode == 0, res.stderr
    return vdir


def write_install_json(
    ds_home: Path,
    version: str,
    profile: str = "full",
    time_str: str = "2026-01-01T00:00:00Z",
    agents: Optional[List[str]] = None,
) -> Path:
    payload = {
        "version": version,
        "time": time_str,
        "profile": profile,
        "agents": agents if agents is not None else ["claude", "codex"],
        "source": "github",
        "claude": {},
        "codex": {},
        "gemini": {},
    }
    p = ds_home / "install.json"
    p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return p


class TestTreehash(unittest.TestCase):
    def test_write_and_verify_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_text(root / "a.txt", "hello\n")
            write_text(root / "bin" / "run.sh", "#!/bin/sh\necho hi\n", executable=True)

            w = run_cli("treehash", "write", str(root))
            self.assertEqual(w.returncode, 0, w.stderr)
            digest = w.stdout.strip()
            self.assertEqual(len(digest), 64)

            data = json.loads((root / ".ds-tree").read_text(encoding="utf-8"))
            self.assertEqual(data["sha256"], digest)
            self.assertIn("a.txt", data["files"])
            self.assertIn("bin/run.sh", data["files"])

            v = run_cli("treehash", "verify", str(root))
            self.assertEqual(v.returncode, 0, v.stderr)
            self.assertEqual(v.stdout.strip(), "ok")

    def test_modify_add_remove_counts_and_first_five(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_text(root / "keep.txt", "same\n")
            write_text(root / "edit.txt", "before\n")
            write_text(root / "drop.txt", "gone\n")
            self.assertEqual(run_cli("treehash", "write", str(root)).returncode, 0)

            write_text(root / "edit.txt", "after\n")
            v1 = run_cli("treehash", "verify", str(root))
            self.assertEqual(v1.returncode, 1)
            self.assertIn("MODIFIED:", v1.stdout)
            self.assertIn("1 changed, 0 added, 0 removed", v1.stdout)
            self.assertIn("edit.txt", v1.stdout)

            write_text(root / "extra.txt", "new\n")
            v2 = run_cli("treehash", "verify", str(root))
            self.assertEqual(v2.returncode, 1)
            self.assertIn("1 changed, 1 added, 0 removed", v2.stdout)

            (root / "drop.txt").unlink()
            v3 = run_cli("treehash", "verify", str(root))
            self.assertEqual(v3.returncode, 1)
            self.assertIn("1 changed, 1 added, 1 removed", v3.stdout)
            self.assertIn("3 file(s) differ", v3.stdout)

            for i in range(6):
                write_text(root / f"z{i}.txt", f"v{i}\n")
            v4 = run_cli("treehash", "verify", str(root))
            self.assertEqual(v4.returncode, 1)
            self.assertIn("(+4 more)", v4.stdout)

    def test_absent_ds_tree_unverified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_text(root / "a.txt", "hello\n")
            v = run_cli("treehash", "verify", str(root))
            self.assertEqual(v.returncode, 2)
            self.assertEqual(v.stdout.strip(), "unverified")

    def test_exec_bit_change_detected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "tool.sh"
            write_text(script, "#!/bin/sh\n", executable=False)
            self.assertEqual(run_cli("treehash", "write", str(root)).returncode, 0)

            os.chmod(script, 0o755)
            v = run_cli("treehash", "verify", str(root))
            self.assertEqual(v.returncode, 1)
            self.assertIn("MODIFIED:", v.stdout)
            self.assertIn("tool.sh", v.stdout)

    def test_pycache_and_ds_commit_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_text(root / "mod.py", "x = 1\n")
            self.assertEqual(run_cli("treehash", "write", str(root)).returncode, 0)

            write_text(root / "__pycache__" / "mod.cpython-39.pyc", "bytecode")
            write_text(root / ".ds-commit", "a" * 40 + "\n")
            v = run_cli("treehash", "verify", str(root))
            self.assertEqual(v.returncode, 0, v.stdout)
            self.assertEqual(v.stdout.strip(), "ok")

    def test_symlink_hashed_by_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            os.symlink("target-a", root / "link")
            self.assertEqual(run_cli("treehash", "write", str(root)).returncode, 0)
            self.assertEqual(run_cli("treehash", "verify", str(root)).returncode, 0)

            (root / "link").unlink()
            os.symlink("target-b", root / "link")
            v = run_cli("treehash", "verify", str(root))
            self.assertEqual(v.returncode, 1)
            self.assertIn("link", v.stdout)


class TestDiffstat(unittest.TestCase):
    def test_diffstat_counts_and_exclusions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_dir = Path(tmp) / "old"
            new_dir = Path(tmp) / "new"
            write_text(old_dir / "same.txt", "1\n")
            write_text(old_dir / "mod.txt", "old\n")
            write_text(old_dir / "del.txt", "gone\n")
            write_text(old_dir / ".git" / "HEAD", "ref: refs/heads/main\n")
            write_text(old_dir / ".aidlc" / "x.md", "ignored\n")
            write_text(old_dir / ".claude" / "settings.json", "{}\n")
            write_text(old_dir / "__pycache__" / "a.pyc", "old")
            write_text(old_dir / ".ds-commit", "1" * 40)

            write_text(new_dir / "same.txt", "1\n")
            write_text(new_dir / "mod.txt", "new\n")
            write_text(new_dir / "add.txt", "added\n")
            write_text(new_dir / ".git" / "HEAD", "ref: refs/heads/dev\n")
            write_text(new_dir / ".ds-tree", "{}")

            res = run_cli("diffstat", str(old_dir), str(new_dir))
            self.assertEqual(res.returncode, 0, res.stderr)
            lines = res.stdout.strip().splitlines()
            self.assertEqual(lines[0], "1 file(s) added, 1 changed, 1 removed")
            self.assertEqual(lines[1:], ["A add.txt", "D del.txt", "M mod.txt"])

    def test_diffstat_truncation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_dir = Path(tmp) / "old"
            new_dir = Path(tmp) / "new"
            old_dir.mkdir()
            new_dir.mkdir()
            for i in range(25):
                write_text(new_dir / f"file_{i:02d}.txt", f"{i}\n")

            res = run_cli("diffstat", str(old_dir), str(new_dir))
            self.assertEqual(res.returncode, 0, res.stderr)
            lines = res.stdout.strip().splitlines()
            self.assertEqual(lines[0], "25 file(s) added, 0 changed, 0 removed")
            self.assertEqual(len(lines), 22)  # header + 20 entries + "... and 5 more"
            self.assertEqual(lines[-1], "... and 5 more")


class TestStatus(unittest.TestCase):
    def test_status_healthy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            make_version_dir(ds_home, "v1.0.9")
            make_version_dir(
                ds_home,
                "v1.0.10",
                commit="abcdef1234567890abcdef1234567890abcdef12",
                write_tree=True,
            )
            os.symlink("v1.0.10", ds_home / "current")
            write_install_json(
                ds_home,
                version="1.0.10",
                profile="full",
                time_str="2026-04-01T10:00:00Z",
                agents=["claude", "codex"],
            )

            res = run_cli("status", str(ds_home))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            out = res.stdout
            self.assertIn(
                "installed: v1.0.10 (profile full, 2026-04-01T10:00:00Z)", out
            )
            self.assertIn("current: v1.0.10", out)
            self.assertIn("versions: v1.0.9, v1.0.10 (current)", out)
            self.assertIn("agents: claude, codex", out)
            self.assertIn("commit: abcdef123456", out)
            self.assertIn("tree: ok", out)
            self.assertIn("install: complete", out)
            self.assertIn("drift: none", out)

    def test_status_unverified_tree_exit_0(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            make_version_dir(ds_home, "v1.0.17", write_tree=False)
            os.symlink("v1.0.17", ds_home / "current")
            write_install_json(ds_home, version="1.0.17")

            res = run_cli("status", str(ds_home))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("tree: unverified (installed before tree hashes)", res.stdout)
            self.assertIn("drift: none", res.stdout)

    def test_status_modified_tree_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            vdir = make_version_dir(ds_home, "v1.0.17", write_tree=True)
            os.symlink("v1.0.17", ds_home / "current")
            write_install_json(ds_home, version="1.0.17")
            write_text(vdir / "README.md", "tampered\n")

            res = run_cli("status", str(ds_home))
            self.assertEqual(res.returncode, 1)
            self.assertIn("tree: MODIFIED (", res.stdout)
            self.assertIn("drift:", res.stdout)

    def test_status_drift_version_mismatch_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            make_version_dir(ds_home, "v1.0.16", write_tree=True)
            make_version_dir(ds_home, "v1.0.17", write_tree=True)
            os.symlink("v1.0.17", ds_home / "current")
            write_install_json(ds_home, version="1.0.16")

            res = run_cli("status", str(ds_home))
            self.assertEqual(res.returncode, 1)
            self.assertIn(
                "drift: install.json says v1.0.16, current points at v1.0.17",
                res.stdout,
            )

    def test_status_dangling_current_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            make_version_dir(ds_home, "v1.0.17", write_tree=True)
            os.symlink("v9.9.9", ds_home / "current")
            write_install_json(ds_home, version="1.0.17")

            res = run_cli("status", str(ds_home))
            self.assertEqual(res.returncode, 1)
            self.assertIn("current: dangling", res.stdout)
            self.assertIn("drift:", res.stdout)

    def test_status_missing_install_json_with_version_dir_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            make_version_dir(ds_home, "v1.0.17", write_tree=True)

            res = run_cli("status", str(ds_home))
            self.assertEqual(res.returncode, 1)
            self.assertIn("installed: none", res.stdout)
            self.assertIn(
                "install: incomplete (no install.json; an install was interrupted; rerun the installer to recover)",
                res.stdout,
            )

    def test_status_nothing_installed_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            res = run_cli("status", str(ds_home))
            self.assertEqual(res.returncode, 2)
            self.assertEqual(res.stdout.strip(), "installed: none")

            missing = ds_home / "does-not-exist"
            res2 = run_cli("status", str(missing))
            self.assertEqual(res2.returncode, 2)
            self.assertEqual(res2.stdout.strip(), "installed: none")


class TestPrune(unittest.TestCase):
    def test_prune_default_keeps_current_and_previous_semver_sort(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            for ver in ("v1.0.8", "v1.0.9", "v1.0.10", "v1.0.11"):
                make_version_dir(ds_home, ver)
            os.symlink("v1.0.11", ds_home / "current")
            write_install_json(ds_home, version="1.0.11")

            res = run_cli("prune", str(ds_home))
            self.assertEqual(res.returncode, 0, res.stderr)
            lines = res.stdout.strip().splitlines()
            self.assertEqual(
                lines,
                [
                    "removed: v1.0.8",
                    "removed: v1.0.9",
                    "kept: v1.0.10, v1.0.11",
                ],
            )
            self.assertFalse((ds_home / "v1.0.8").exists())
            self.assertFalse((ds_home / "v1.0.9").exists())
            self.assertTrue((ds_home / "v1.0.10").is_dir())
            self.assertTrue((ds_home / "v1.0.11").is_dir())

    def test_prune_keep_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            for ver in ("v1.0.9", "v1.0.10", "v1.0.11"):
                make_version_dir(ds_home, ver)
            os.symlink("v1.0.11", ds_home / "current")
            write_install_json(ds_home, version="1.0.11")

            res = run_cli("prune", str(ds_home), "--keep", "0")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertFalse((ds_home / "v1.0.9").exists())
            self.assertFalse((ds_home / "v1.0.10").exists())
            self.assertTrue((ds_home / "v1.0.11").is_dir())
            self.assertIn("kept: v1.0.11", res.stdout)

    def test_prune_dry_run_removes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            for ver in ("v1.0.8", "v1.0.9", "v1.0.10"):
                make_version_dir(ds_home, ver)
            os.symlink("v1.0.10", ds_home / "current")
            write_install_json(ds_home, version="1.0.10")

            res = run_cli("prune", str(ds_home), "--dry-run")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("would remove: v1.0.8", res.stdout)
            self.assertIn("kept: v1.0.9, v1.0.10", res.stdout)
            self.assertTrue((ds_home / "v1.0.8").is_dir())

    def test_prune_refusal_cases_remove_nothing(self) -> None:
        # 1. Missing install.json
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            for ver in ("v1.0.1", "v1.0.2", "v1.0.3"):
                make_version_dir(ds_home, ver)
            os.symlink("v1.0.3", ds_home / "current")
            res = run_cli("prune", str(ds_home))
            self.assertEqual(res.returncode, 1)
            self.assertTrue((ds_home / "v1.0.1").is_dir())

        # 2. Unparseable install.json
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            for ver in ("v1.0.1", "v1.0.2", "v1.0.3"):
                make_version_dir(ds_home, ver)
            os.symlink("v1.0.3", ds_home / "current")
            (ds_home / "install.json").write_text("{not json", encoding="utf-8")
            res = run_cli("prune", str(ds_home))
            self.assertEqual(res.returncode, 1)
            self.assertTrue((ds_home / "v1.0.1").is_dir())

        # 3. Missing current
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            for ver in ("v1.0.1", "v1.0.2", "v1.0.3"):
                make_version_dir(ds_home, ver)
            write_install_json(ds_home, version="1.0.3")
            res = run_cli("prune", str(ds_home))
            self.assertEqual(res.returncode, 1)
            self.assertTrue((ds_home / "v1.0.1").is_dir())

        # 4. Dangling current
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            for ver in ("v1.0.1", "v1.0.2", "v1.0.3"):
                make_version_dir(ds_home, ver)
            os.symlink("v9.9.9", ds_home / "current")
            write_install_json(ds_home, version="1.0.3")
            res = run_cli("prune", str(ds_home))
            self.assertEqual(res.returncode, 1)
            self.assertTrue((ds_home / "v1.0.1").is_dir())

        # 5. Version drift between install.json and current
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            for ver in ("v1.0.1", "v1.0.2", "v1.0.3"):
                make_version_dir(ds_home, ver)
            os.symlink("v1.0.3", ds_home / "current")
            write_install_json(ds_home, version="1.0.2")
            res = run_cli("prune", str(ds_home))
            self.assertEqual(res.returncode, 1)
            self.assertTrue((ds_home / "v1.0.1").is_dir())

    def test_prune_ignores_backups_and_symlink_v1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_home = Path(tmp)
            for ver in ("v1.0.1", "v1.0.2", "v1.0.3"):
                make_version_dir(ds_home, ver)
            os.symlink("v1.0.3", ds_home / "current")
            write_install_json(ds_home, version="1.0.3")

            backups = ds_home / "backups"
            write_text(backups / "saved.txt", "keep me\n")
            os.symlink(str(backups), ds_home / "v1")

            res = run_cli("prune", str(ds_home), "--keep", "0")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertFalse((ds_home / "v1.0.1").exists())
            self.assertFalse((ds_home / "v1.0.2").exists())
            self.assertTrue((ds_home / "v1.0.3").is_dir())
            self.assertTrue(backups.is_dir())
            self.assertTrue((backups / "saved.txt").is_file())
            self.assertTrue((ds_home / "v1").is_symlink())



class SymlinkHashTest(unittest.TestCase):
    def test_symlink_differs_from_file_with_same_text(self) -> None:
        import subprocess, sys, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "t").write_text("x", encoding="utf-8")
            (root / "a").write_text("t", encoding="utf-8")
            here = Path(__file__).resolve().parent / "manage.py"
            subprocess.run([sys.executable, str(here), "treehash", "write", d], check=True, capture_output=True)
            (root / "a").unlink()
            (root / "a").symlink_to("t")
            res = subprocess.run([sys.executable, str(here), "treehash", "verify", d], capture_output=True, text=True)
            self.assertEqual(res.returncode, 1, msg=res.stdout)
            self.assertIn("MODIFIED", res.stdout)


if __name__ == "__main__":
    unittest.main()
