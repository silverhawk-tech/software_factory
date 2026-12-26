#!/usr/bin/env python3
"""Tests for pre-change backups and backup permissions in install.sh."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL_SH = REPO_ROOT / "install.sh"


def _write_exe(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _ignore_repo_junk(_dir: str, names: list[str]) -> set[str]:
    return {n for n in names if n in {".git", ".aidlc", ".claude", "__pycache__"}}


class TestBackups(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="ds-backups-"))
        self.home = self.tmp / "home"
        self.ds_home = self.tmp / "ds"
        self.claude_dir = self.tmp / "claude"
        self.codex_dir = self.tmp / "codex"
        self.gemini_dir = self.home / ".gemini"
        self.agy_dir = self.gemini_dir / "antigravity-cli"
        self.bin_dir = self.tmp / "bin"
        for d in (self.home, self.claude_dir, self.codex_dir, self.agy_dir, self.bin_dir):
            d.mkdir(parents=True)

        self.agy_state = self.tmp / "agy_installed"
        self.ver = json.loads((REPO_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]

        self.claude_bin = self.bin_dir / "claude"
        _write_exe(
            self.claude_bin,
            """#!/usr/bin/env python3
import json, os, sys
cfg = os.environ.get("CLAUDE_CONFIG_DIR", os.path.expanduser("~/.claude"))
settings_path = os.path.join(cfg, "settings.json")
args = sys.argv[1:]

def load():
    if os.path.isfile(settings_path):
        with open(settings_path, encoding="utf-8") as f:
            return json.load(f)
    return {}

def save(data):
    os.makedirs(cfg, exist_ok=True)
    with open(settings_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\\n")

if args[:3] == ["plugin", "marketplace", "add"] and len(args) >= 4:
    d = load()
    d.setdefault("extraKnownMarketplaces", {})["dev-skills"] = {"source": {"source": "directory", "path": args[3]}}
    save(d)
elif args[:3] == ["plugin", "marketplace", "remove"]:
    d = load()
    d.get("extraKnownMarketplaces", {}).pop("dev-skills", None)
    save(d)
elif args[:2] == ["plugin", "install"] and len(args) >= 3:
    d = load()
    d.setdefault("enabledPlugins", {})[args[2]] = True
    save(d)
elif args[:2] == ["plugin", "uninstall"] and len(args) >= 3:
    d = load()
    d.get("enabledPlugins", {}).pop(args[2], None)
    save(d)
elif args[:2] == ["plugin", "list"]:
    d = load()
    if d.get("enabledPlugins", {}).get("dev-skills@dev-skills"):
        print("dev-skills@dev-skills")
sys.exit(0)
""",
        )

        self.codex_bin = self.bin_dir / "codex"
        _write_exe(
            self.codex_bin,
            """#!/usr/bin/env python3
import os, sys
cfg = os.environ.get("CODEX_HOME", os.path.expanduser("~/.codex"))
toml_path = os.path.join(cfg, "config.toml")
args = sys.argv[1:]

def read_text():
    if os.path.isfile(toml_path):
        with open(toml_path, encoding="utf-8") as f:
            return f.read()
    return ""

def write_text(txt):
    os.makedirs(cfg, exist_ok=True)
    with open(toml_path, "w", encoding="utf-8") as f:
        f.write(txt)

if args[:3] == ["plugin", "marketplace", "add"] and len(args) >= 4:
    txt = read_text()
    marker = "# dev-skills-marketplace"
    entry = f'{marker}\\n[marketplaces.dev-skills]\\nsource = "{args[3]}"\\n'
    if marker in txt:
        head = txt.split(marker)[0]
        write_text(head + entry)
    else:
        write_text(txt + ("\\n" if txt and not txt.endswith("\\n") else "") + entry)
elif args[:3] == ["plugin", "marketplace", "remove"]:
    txt = read_text()
    marker = "# dev-skills-marketplace"
    if marker in txt:
        write_text(txt.split(marker)[0])
elif args[:2] == ["plugin", "add"] and len(args) >= 3:
    txt = read_text()
    block = f'[plugins."{args[2]}"]\\nenabled = true\\n'
    if block not in txt:
        write_text(txt + ("\\n" if txt and not txt.endswith("\\n") else "") + block)
elif args[:2] == ["plugin", "remove"] and len(args) >= 3:
    txt = read_text()
    block = f'[plugins."{args[2]}"]\\nenabled = true\\n'
    write_text(txt.replace(block, ""))
elif args[:2] == ["plugin", "list"]:
    txt = read_text()
    if 'plugins."dev-skills@dev-skills"' in txt:
        print("dev-skills@dev-skills")
sys.exit(0)
""",
        )

        self.agy_bin = self.bin_dir / "agy"
        _write_exe(
            self.agy_bin,
            f"""#!/usr/bin/env bash
case "$1 $2" in
  "plugin validate") echo "Validation passed"; exit 0 ;;
  "plugin install") touch "{self.agy_state}"; exit 0 ;;
  "plugin uninstall") rm -f "{self.agy_state}"; exit 0 ;;
  "plugin list")
    if [ -e "{self.agy_state}" ]; then
      echo '[{{"name":"dev-skills","enabled":true,"version":"{self.ver}"}}]'
    else
      echo '[]'
    fi
    exit 0
    ;;
esac
exit 0
""",
        )

        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "DS_HOME": str(self.ds_home),
            "CLAUDE_CONFIG_DIR": str(self.claude_dir),
            "CODEX_HOME": str(self.codex_dir),
            "CLAUDE_BIN": str(self.claude_bin),
            "CODEX_BIN": str(self.codex_bin),
            "AGY_BIN": str(self.agy_bin),
            "DS_REPO": str(REPO_ROOT),
            "DS_AGENT_SESSION": "0",
            "CLAUDECODE": "",
            "CLAUDE_CODE_ENTRYPOINT": "",
            "CODEX_THREAD_ID": "",
            "CODEX_SANDBOX": "",
            "GEMINI_CLI": "",
            "XDG_CONFIG_HOME": str(self.tmp / "xdg-config"),
            "XDG_STATE_HOME": str(self.tmp / "xdg-state"),
        }

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed_claude_codex(self) -> list[Path]:
        claude_md = self.claude_dir / "CLAUDE.md"
        claude_md.write_text("# User Claude instructions\n", encoding="utf-8")
        claude_md.chmod(0o644)

        settings = self.claude_dir / "settings.json"
        settings.write_text(json.dumps({"userSetting": True}, indent=2) + "\n", encoding="utf-8")
        settings.chmod(0o644)

        agents_md = self.codex_dir / "AGENTS.md"
        agents_md.write_text("# User Codex instructions\n", encoding="utf-8")
        agents_md.chmod(0o644)

        hooks = self.codex_dir / "hooks.json"
        hooks.write_text(json.dumps({"hooks": {}}, indent=2) + "\n", encoding="utf-8")
        hooks.chmod(0o644)

        config = self.codex_dir / "config.toml"
        config.write_text('model = "example"\n', encoding="utf-8")
        config.chmod(0o644)

        return [claude_md, settings, agents_md, hooks, config]

    def _run_install(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(INSTALL_SH), *args],
            env=env or self.env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def _snapshot(self, paths: list[Path]) -> dict[Path, bytes | None]:
        return {p: (p.read_bytes() if p.exists() else None) for p in paths}

    def _backup_files(self) -> dict[Path, bytes]:
        broot = self.ds_home / "backups"
        if not broot.is_dir():
            return {}
        return {p: p.read_bytes() for p in broot.rglob("*") if p.is_file()}

    def _assert_backup_modes(self) -> None:
        broot = self.ds_home / "backups"
        if not broot.exists():
            return
        self.assertEqual(stat.S_IMODE(broot.stat().st_mode), 0o700, f"{broot} mode != 0700")
        for p in broot.rglob("*"):
            mode = stat.S_IMODE(p.stat().st_mode)
            if p.is_dir():
                self.assertEqual(mode, 0o700, f"dir {p} mode {oct(mode)} != 0700")
            elif p.is_file():
                self.assertEqual(mode, 0o600, f"file {p} mode {oct(mode)} != 0600")

    def _run_and_verify_backups(
        self,
        paths: list[Path],
        *args: str,
        env: dict[str, str] | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], dict[Path, bytes]]:
        before = self._snapshot(paths)
        backups_before = set(self._backup_files().keys())
        res = self._run_install(*args, env=env)
        self.assertEqual(res.returncode, 0, f"{args}: stdout={res.stdout}\nstderr={res.stderr}")
        after = self._snapshot(paths)
        backups_after = self._backup_files()
        new_backups = {p: b for p, b in backups_after.items() if p not in backups_before}
        new_contents = set(new_backups.values())

        for p in paths:
            if before[p] is not None and before[p] != after[p]:
                self.assertIn(
                    before[p],
                    new_contents,
                    f"{p} changed/removed during {args} without a byte-identical copy in new backups {list(new_backups)}",
                )
        self._assert_backup_modes()
        return res, new_backups

    def _make_newer_source(self, version: str = "99.0.0") -> Path:
        newer = self.tmp / f"src-{version}"
        shutil.copytree(REPO_ROOT, newer, ignore=_ignore_repo_junk)
        pjson = newer / ".claude-plugin" / "plugin.json"
        data = json.loads(pjson.read_text(encoding="utf-8"))
        data["version"] = version
        pjson.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return newer

    def test_install_reinstall_upgrade_uninstall_and_modes(self) -> None:
        paths = self._seed_claude_codex()
        settings = self.claude_dir / "settings.json"
        agents_md = self.codex_dir / "AGENTS.md"
        claude_md = self.claude_dir / "CLAUDE.md"

        # 1. Install
        self._run_and_verify_backups(paths, "--yes", "--agents", "claude,codex", "--instructions")

        # 2. Second identical install adds no new copy of any instruction file
        _, identical_new = self._run_and_verify_backups(paths, "--yes", "--agents", "claude,codex", "--instructions")
        for p in identical_new:
            self.assertNotIn(p.name, {"CLAUDE.md", "AGENTS.md", "GEMINI.md"}, f"unexpected backup {p}")

        # 3. Reinstall with a line added inside the managed block
        orig_text = agents_md.read_text(encoding="utf-8")
        marker = "dev-skills:begin"
        idx = orig_text.find(marker)
        self.assertNotEqual(idx, -1)
        nl = orig_text.find("\n", idx)
        agents_md.write_text(orig_text[: nl + 1] + "extra line inside block\n" + orig_text[nl + 1 :], encoding="utf-8")
        self._run_and_verify_backups(paths, "--yes", "--agents", "claude,codex", "--instructions")

        # 4. Upgrade from a newer-version source tree
        newer_src = self._make_newer_source("99.0.0")
        upgrade_env = {**self.env, "DS_REPO": str(newer_src)}
        self._run_and_verify_backups(
            paths, "--yes", "--upgrade", "--agents", "claude,codex", "--instructions", env=upgrade_env
        )

        # 5. Uninstall
        self._run_and_verify_backups(paths, "--yes", "--uninstall")

        # 0644 settings.json is still 0644 after install + uninstall
        self.assertTrue(settings.exists())
        self.assertEqual(stat.S_IMODE(settings.stat().st_mode), 0o644)
        self.assertTrue(claude_md.exists())
        self.assertTrue(agents_md.exists())

    def test_dry_run_creates_nothing_under_ds_home(self) -> None:
        self._seed_claude_codex()
        res = self._run_install("--yes", "--agents", "claude,codex", "--instructions", "--dry-run")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(self.ds_home.exists())

    def test_backup_failure_aborts_install_and_uninstall(self) -> None:
        paths = self._seed_claude_codex()
        self.ds_home.mkdir(parents=True, exist_ok=True)
        blocker = self.ds_home / "backups"
        blocker.write_text("not a directory\n", encoding="utf-8")

        before = self._snapshot(paths)
        res = self._run_install("--yes", "--agents", "claude,codex", "--instructions")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("backup", res.stderr.lower())
        self.assertEqual(self._snapshot(paths), before)

        # Remove blocker, install cleanly, then put blocker back for uninstall
        blocker.unlink()
        res_ok = self._run_install("--yes", "--agents", "claude,codex", "--instructions")
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr)

        shutil.rmtree(self.ds_home / "backups", ignore_errors=True)
        blocker.write_text("not a directory\n", encoding="utf-8")
        before_un = self._snapshot(paths)
        res_un = self._run_install("--yes", "--uninstall")
        self.assertNotEqual(res_un.returncode, 0)
        self.assertIn("backup", res_un.stderr.lower())
        self.assertEqual(self._snapshot(paths), before_un)

    def test_symlinked_claude_md_backed_up_by_content(self) -> None:
        paths = self._seed_claude_codex()
        target = self.tmp / "real-claude.md"
        target.write_text("# Real symlinked Claude instructions\n", encoding="utf-8")
        claude_md = self.claude_dir / "CLAUDE.md"
        claude_md.unlink()
        claude_md.symlink_to(target)

        _, new_backups = self._run_and_verify_backups(paths, "--yes", "--agents", "claude,codex", "--instructions")
        matching = [p for p, b in new_backups.items() if p.name == "CLAUDE.md" and b == b"# Real symlinked Claude instructions\n"]
        self.assertTrue(matching, "symlinked CLAUDE.md was not backed up by content")
        self.assertFalse(matching[0].is_symlink())

    def test_gemini_md_backed_up(self) -> None:
        gemini_md = self.gemini_dir / "GEMINI.md"
        gemini_md.write_text("# User Gemini instructions\n", encoding="utf-8")
        gemini_md.chmod(0o644)
        gemini_settings = self.agy_dir / "settings.json"
        gemini_settings.write_text('{"theme":"dark"}\n', encoding="utf-8")
        gemini_settings.chmod(0o644)

        paths = [gemini_md, gemini_settings]
        self._run_and_verify_backups(paths, "--yes", "--agents", "gemini", "--instructions")
        self._run_and_verify_backups(paths, "--yes", "--uninstall")

    def test_symlinked_backups_dir_modes_tightened(self) -> None:
        paths = self._seed_claude_codex()
        real_backups = self.tmp / "real-backups"
        real_backups.mkdir(mode=0o755)
        old_dir = real_backups / "old-run"
        old_dir.mkdir(mode=0o755)
        old_file = old_dir / "old.txt"
        old_file.write_text("older backup\n", encoding="utf-8")
        old_file.chmod(0o644)

        self.ds_home.mkdir(parents=True, exist_ok=True)
        (self.ds_home / "backups").symlink_to(real_backups)

        self._run_and_verify_backups(paths, "--yes", "--agents", "claude,codex", "--instructions")
        self.assertEqual(stat.S_IMODE(real_backups.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(old_dir.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(old_file.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
