#!/usr/bin/env python3
"""Unit tests for installer/tools.py (stdlib only, no external network)."""

from __future__ import annotations

import contextlib
import hashlib
import http.server
import io
import json
import os
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest import mock
from pathlib import Path
from typing import Dict, List, Optional, Tuple


INSTALLER_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(INSTALLER_DIR))
import tools  # noqa: E402


class _Result:
    def __init__(self, returncode: int, stdout: str, stderr: str) -> None:
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr
TOOLS_PY = INSTALLER_DIR / "tools.py"
REPO_PINS = INSTALLER_DIR / "tools.json"


def _make_tar_bytes(
    compression: str,
    entries: List[Tuple[str, bytes, int]],
    symlinks: Optional[List[Tuple[str, str]]] = None,
) -> bytes:
    buf = io.BytesIO()
    mode = f"w:{compression}" if compression else "w"
    with tarfile.open(fileobj=buf, mode=mode) as tf:
        for name, content, perm in entries:
            info = tarfile.TarInfo(name=name)
            info.size = len(content)
            info.mode = perm
            tf.addfile(info, io.BytesIO(content))
        for link_name, target in symlinks or []:
            info = tarfile.TarInfo(name=link_name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tf.addfile(info)
    return buf.getvalue()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha512(data: bytes) -> str:
    return hashlib.sha512(data).hexdigest()


class _FixtureServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, files: Dict[str, bytes]) -> None:
        self.files = files
        self.request_count = 0
        self.requested_paths: List[str] = []
        super().__init__(("127.0.0.1", 0), _FixtureHandler)


class _FixtureHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        server = self.server
        assert isinstance(server, _FixtureServer)
        server.request_count += 1
        server.requested_paths.append(self.path)
        payload = server.files.get(self.path)
        if payload is None:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class ToolsInstallerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.node_archive = _make_tar_bytes(
            "xz",
            [
                ("node-v22.24.0-linux-x64/bin/node", b"#!/bin/sh\necho node\n", 0o755),
                ("node-v22.24.0-linux-x64/bin/npm", b"#!/bin/sh\necho npm\n", 0o755),
                ("node-v22.24.0-linux-x64/bin/npx", b"#!/bin/sh\necho npx\n", 0o755),
            ],
        )
        cls.claude_bin = b"#!/bin/sh\necho claude\n"
        cls.codex_archive = _make_tar_bytes(
            "gz",
            [
                ("bin/codex", b"#!/bin/sh\necho codex\n", 0o755),
            ],
        )
        cls.agy_archive = _make_tar_bytes(
            "gz",
            [
                ("antigravity", b"#!/bin/sh\necho agy\n", 0o755),
            ],
        )
        cls.evil_traversal_archive = _make_tar_bytes(
            "gz",
            [
                ("../escape.txt", b"bad", 0o644),
                ("bin/codex", b"#!/bin/sh\necho codex\n", 0o755),
            ],
        )
        cls.evil_absolute_archive = _make_tar_bytes(
            "gz",
            [
                ("/tmp/evil_abs.txt", b"bad", 0o644),
                ("bin/codex", b"#!/bin/sh\necho codex\n", 0o755),
            ],
        )

        files = {
            "/node.tar.xz": cls.node_archive,
            "/claude": cls.claude_bin,
            "/codex.tar.gz": cls.codex_archive,
            "/agy.tar.gz": cls.agy_archive,
            "/evil_traversal.tar.gz": cls.evil_traversal_archive,
            "/evil_absolute.tar.gz": cls.evil_absolute_archive,
        }
        cls.server = _FixtureServer(files)
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self) -> None:
        self.server.request_count = 0
        self.server.requested_paths.clear()

    def _base_pins(self) -> Dict[str, object]:
        return {
            "node": {
                "version": "22.24.0",
                "kind": "node",
                "platforms": {
                    "linux-x64": {
                        "url": f"{self.base_url}/node.tar.xz",
                        "sha256": _sha256(self.node_archive),
                    }
                },
            },
            "claude": {
                "version": "2.1.340",
                "kind": "claude-cli",
                "platforms": {
                    "linux-x64": {
                        "url": f"{self.base_url}/claude",
                        "sha256": _sha256(self.claude_bin),
                    }
                },
            },
            "codex": {
                "version": "0.169.0",
                "kind": "codex-cli",
                "platforms": {
                    "linux-x64": {
                        "url": f"{self.base_url}/codex.tar.gz",
                        "sha256": _sha256(self.codex_archive),
                    }
                },
            },
            "agy": {
                "version": "1.5.28",
                "kind": "agy-cli",
                "platforms": {
                    "linux-x64": {
                        "url": f"{self.base_url}/agy.tar.gz",
                        "sha512": _sha512(self.agy_archive),
                    }
                },
            },
            "apps": {
                "claude": {
                    "name": "Claude Desktop",
                    "skip": {"linux": "apt beta only"},
                },
                "codex": {
                    "name": "Codex app",
                    "skip": {"linux": "no Linux build exists"},
                },
                "agy": {
                    "name": "Antigravity app",
                    "skip": {"linux": "no published checksum"},
                },
            },
        }

    def _run_cli(
        self,
        cli_args: List[str],
        home: Path,
        pins_file: Path,
        path_env: str = "",
        platform_override: Optional[str] = "linux-x64",
        tmpdir: Optional[Path] = None,
        extra_env: Optional[Dict[str, str]] = None,
    ) -> "_Result":
        env: Dict[str, str] = {
            "HOME": str(home),
            "PATH": path_env,
            "XDG_DATA_DIRS": str(home / "no-xdg"),
        }
        if tmpdir is not None:
            env["TMPDIR"] = str(tmpdir)
        env.update(extra_env or {})
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(tools, "_TEST_PINS_PATH", pins_file), \
                mock.patch.object(tools, "_TEST_PLATFORM", platform_override), \
                mock.patch.object(tools, "_TEST_ALLOW_HTTP", True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if tmpdir is not None:
                tempfile.tempdir = str(tmpdir)
            try:
                rc = tools.main(cli_args)
            finally:
                tempfile.tempdir = None
        return _Result(rc, out.getvalue(), err.getvalue())

    def test_install_all_missing(self) -> None:
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            home.mkdir()
            pins_file = root / "pins.json"
            pins_file.write_text(json.dumps(self._base_pins()), encoding="utf-8")

            proc = self._run_cli(
                ["install", "--agents", "claude,codex,gemini"],
                home=home,
                pins_file=pins_file,
                path_env="",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertEqual(self.server.request_count, 4)

            local_bin = home / ".local" / "bin"
            for name in ("node", "npm", "npx", "claude", "codex"):
                link = local_bin / name
                self.assertTrue(link.is_symlink(), msg=f"{name} should be a symlink")
                self.assertTrue(os.access(str(link), os.X_OK), msg=f"{name} should be executable")

            self.assertEqual(
                (local_bin / "node").resolve(),
                (home / ".local" / "share" / "dev-skills-tools" / "node" / "v22.24.0" / "bin" / "node").resolve(),
            )
            self.assertEqual(
                (local_bin / "claude").resolve(),
                (home / ".local" / "share" / "claude" / "versions" / "2.1.340").resolve(),
            )
            self.assertEqual(
                (local_bin / "codex").resolve(),
                (
                    home
                    / ".codex"
                    / "packages"
                    / "standalone"
                    / "releases"
                    / "0.169.0-x86_64-unknown-linux-musl"
                    / "bin"
                    / "codex"
                ).resolve(),
            )

            agy_bin = local_bin / "agy"
            self.assertTrue(agy_bin.is_file() and not agy_bin.is_symlink())
            self.assertTrue(os.access(str(agy_bin), os.X_OK))
            self.assertEqual(stat.S_IMODE(agy_bin.stat().st_mode), 0o755)

            self.assertIn("skipped: Claude Desktop: apt beta only", proc.stdout)
            self.assertIn("skipped: Codex app: no Linux build exists", proc.stdout)
            self.assertIn("skipped: Antigravity app: no published checksum", proc.stdout)
            self.assertIn("login: claude auth login", proc.stdout)
            self.assertIn("login: codex login", proc.stdout)
            self.assertIn("login: agy", proc.stdout)
            self.assertIn("PATH note:", proc.stdout)
            self.assertIn('export PATH="$HOME/.local/bin:$PATH"', proc.stdout)

            # Verify no auth/token/env files were written.
            all_names = [p.name.lower() for p in home.rglob("*") if p.is_file()]
            for forbidden in (".env", "credentials.json", "auth.json", "token"):
                self.assertNotIn(forbidden, all_names)

    def test_foreign_npm_kept_and_custom_bin_name_not_installed(self) -> None:
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            (home / ".local" / "bin").mkdir(parents=True)
            mine = home / ".local" / "bin" / "npm"
            mine.write_text("mine\n", encoding="utf-8")
            pins_file = root / "pins.json"
            pins_file.write_text(json.dumps(self._base_pins()), encoding="utf-8")
            proc = self._run_cli(["install", "--agents", "claude"], home=home, pins_file=pins_file, path_env="")
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertEqual(mine.read_text(encoding="utf-8"), "mine\n")
            self.assertFalse(mine.is_symlink())
            self.assertIn("left your existing", proc.stdout)
            env_proc = self._run_cli(["install", "--agents", "codex"], home=root / "h2", pins_file=pins_file, path_env="",
                                     extra_env={"CODEX_BIN": "mycodex"})
            self.assertEqual(env_proc.returncode, 0, msg=env_proc.stderr)
            self.assertIn("skipped: codex: CODEX_BIN names a command", env_proc.stdout)
            self.assertFalse((root / "h2" / ".local" / "bin" / "codex").exists())

    def _app_pins(self, deb_bytes: bytes, tgz_bytes: bytes, bad_deb_hash: bool = False) -> Dict[str, object]:
        self.server.files["/app.deb"] = deb_bytes
        self.server.files["/app.tar.gz"] = tgz_bytes
        return {
            "apps": {
                "claude": {
                    "name": "Claude Desktop", "version": "1.0", "kind": "deb",
                    "detect": {"commands": ["claude-desktop"], "desktop": ["com.anthropic.Claude.desktop"], "dpkg": []},
                    "platforms": {"linux-x64": {"url": f"{self.base_url}/app.deb",
                                                "sha256": "0" * 64 if bad_deb_hash else _sha256(deb_bytes)}},
                },
                "agy": {
                    "name": "Antigravity app", "version": "2.0", "kind": "tarball",
                    "detect": {"commands": ["antigravity", "antigravity-app"], "desktop": ["antigravity.desktop"]},
                    "platforms": {"linux-x64": {"url": f"{self.base_url}/app.tar.gz", "sha256": _sha256(tgz_bytes)}},
                },
            }
        }

    def _fake_bin(self, root: Path) -> Path:
        b = root / "fakebin"
        b.mkdir()
        (b / "apt-get").write_text(f'#!/bin/sh\necho "$@" >> "{root}/apt.log"\n', encoding="utf-8")
        (b / "sudo").write_text('#!/bin/sh\n[ "$1" = "-v" ] && exit 0\nexec "$@"\n', encoding="utf-8")
        for n in ("apt-get", "sudo"):
            os.chmod(str(b / n), 0o755)
        return b

    def test_apps_installed_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            home.mkdir()
            tgz = _make_tar_bytes("gz", [("Antigravity-x64/antigravity", b"#!/bin/sh\n", 0o755)])
            pins_file = root / "pins.json"
            pins_file.write_text(json.dumps(self._app_pins(b"deb-bytes", tgz)), encoding="utf-8")
            fake = self._fake_bin(root)
            proc = self._run_cli(["install", "--agents", "claude,gemini"], home=home, pins_file=pins_file, path_env=str(fake))
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            self.assertIn("installed: Claude Desktop 1.0", proc.stdout)
            self.assertIn("installed: Antigravity app 2.0", proc.stdout)
            log = (root / "apt.log").read_text(encoding="utf-8")
            self.assertIn("install -y", log)
            self.assertTrue((home / ".local" / "bin" / "antigravity-app").is_symlink())
            again = self._run_cli(["install", "--agents", "gemini"], home=home, pins_file=pins_file, path_env=str(fake))
            self.assertIn("ok, already installed: Antigravity app", again.stdout)
            self.assertNotIn("installed: Antigravity app 2.0", again.stdout)

    def test_apps_already_installed_are_skipped_without_download(self) -> None:
        # The owner's machine has all three apps: they must be detected and left alone (no download, no apt-get).
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            apps = home / ".local" / "share" / "applications"
            apps.mkdir(parents=True)
            (apps / "com.anthropic.Claude.desktop").write_text("[Desktop Entry]\n", encoding="utf-8")
            (apps / "antigravity.desktop").write_text("[Desktop Entry]\n", encoding="utf-8")
            pins_file = root / "pins.json"
            pins_file.write_text(json.dumps(self._app_pins(b"deb-bytes", b"tgz")), encoding="utf-8")
            fake = self._fake_bin(root)
            proc = self._run_cli(["install", "--agents", "claude,gemini"], home=home, pins_file=pins_file, path_env=str(fake))
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertIn("ok, already installed: Claude Desktop", proc.stdout)
            self.assertIn("ok, already installed: Antigravity app", proc.stdout)
            self.assertNotIn("would install", proc.stdout)
            self.assertNotIn("installed: Claude", proc.stdout.replace("ok, already installed: Claude", ""))
            self.assertNotIn("/app.deb", self.server.requested_paths)
            self.assertNotIn("/app.tar.gz", self.server.requested_paths)
            self.assertFalse((root / "apt.log").exists())

    def test_app_with_wrong_checksum_refused_before_apt(self) -> None:
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            home.mkdir()
            pins_file = root / "pins.json"
            pins_file.write_text(json.dumps(self._app_pins(b"deb-bytes", b"tgz", bad_deb_hash=True)), encoding="utf-8")
            fake = self._fake_bin(root)
            proc = self._run_cli(["install", "--agents", "claude"], home=home, pins_file=pins_file, path_env=str(fake))
            self.assertEqual(proc.returncode, 1)
            self.assertIn("refused: Claude Desktop: checksum mismatch", proc.stderr)
            self.assertFalse((root / "apt.log").exists())

    def test_deb_app_skipped_without_apt(self) -> None:
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            home.mkdir()
            pins_file = root / "pins.json"
            pins_file.write_text(json.dumps(self._app_pins(b"deb-bytes", b"tgz")), encoding="utf-8")
            (root / "empty").mkdir()
            proc = self._run_cli(["install", "--agents", "claude"], home=home, pins_file=pins_file, path_env=str(root / "empty"))
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertIn("skipped: Claude Desktop: installs on Debian/Ubuntu", proc.stdout)
            self.assertNotIn("/app.deb", self.server.requested_paths)

    def test_present_tools_skipped_without_download(self) -> None:
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            home.mkdir()
            fake_path_bin = root / "bin"
            fake_path_bin.mkdir()
            for name in ("node", "claude", "codex", "agy"):
                stub = fake_path_bin / name
                stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                os.chmod(str(stub), 0o755)

            pins_file = root / "pins.json"
            pins_file.write_text(json.dumps(self._base_pins()), encoding="utf-8")

            proc = self._run_cli(
                ["install", "--agents", "claude,codex,gemini"],
                home=home,
                pins_file=pins_file,
                path_env=str(fake_path_bin),
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertEqual(self.server.request_count, 0)
            lines = proc.stdout.splitlines()
            self.assertIn("ok, already installed: node", lines)
            self.assertIn("ok, already installed: claude", lines)
            self.assertIn("ok, already installed: codex", lines)
            self.assertIn("ok, already installed: agy", lines)

    def test_tampered_checksum_refused_and_no_leftovers(self) -> None:
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            home.mkdir()
            scratch_tmp = root / "tmp"
            scratch_tmp.mkdir()
            pins = self._base_pins()
            pins["node"]["platforms"]["linux-x64"]["sha256"] = "0" * 64  # type: ignore[index]
            pins_file = root / "pins.json"
            pins_file.write_text(json.dumps(pins), encoding="utf-8")

            proc = self._run_cli(
                ["install", "--agents", "claude"],
                home=home,
                pins_file=pins_file,
                path_env="",
                tmpdir=scratch_tmp,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("refused: node: checksum mismatch", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(list(home.rglob("*")), [])
            self.assertEqual(list(scratch_tmp.iterdir()), [])

    def test_tar_traversal_member_refused(self) -> None:
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            home.mkdir()
            fake_path_bin = root / "bin"
            fake_path_bin.mkdir()
            node_stub = fake_path_bin / "node"
            node_stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            os.chmod(str(node_stub), 0o755)

            pins = self._base_pins()
            pins["codex"]["platforms"]["linux-x64"] = {  # type: ignore[index]
                "url": f"{self.base_url}/evil_traversal.tar.gz",
                "sha256": _sha256(self.evil_traversal_archive),
            }
            pins_file = root / "pins.json"
            pins_file.write_text(json.dumps(pins), encoding="utf-8")

            proc = self._run_cli(
                ["install", "--agents", "codex"],
                home=home,
                pins_file=pins_file,
                path_env=str(fake_path_bin),
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("refused: codex:", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(list(home.rglob("*")), [])

    def test_tar_absolute_path_member_refused(self) -> None:
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            home.mkdir()
            fake_path_bin = root / "bin"
            fake_path_bin.mkdir()
            node_stub = fake_path_bin / "node"
            node_stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            os.chmod(str(node_stub), 0o755)

            pins = self._base_pins()
            pins["codex"]["platforms"]["linux-x64"] = {  # type: ignore[index]
                "url": f"{self.base_url}/evil_absolute.tar.gz",
                "sha256": _sha256(self.evil_absolute_archive),
            }
            pins_file = root / "pins.json"
            pins_file.write_text(json.dumps(pins), encoding="utf-8")

            proc = self._run_cli(
                ["install", "--agents", "codex"],
                home=home,
                pins_file=pins_file,
                path_env=str(fake_path_bin),
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("refused: codex:", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(list(home.rglob("*")), [])

    def test_unsupported_platform_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            home.mkdir()
            pins_file = root / "pins.json"
            pins_file.write_text(json.dumps(self._base_pins()), encoding="utf-8")

            proc = self._run_cli(
                ["install", "--agents", "claude,codex,gemini"],
                home=home,
                pins_file=pins_file,
                path_env="",
                platform_override="darwin-arm64",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertEqual(self.server.request_count, 0)
            for tool in ("node", "claude", "codex", "agy"):
                self.assertIn(
                    f"skipped: {tool}: no pinned build for darwin (install it yourself)",
                    proc.stdout,
                )

    def test_dry_run_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            home.mkdir()
            pins_file = root / "pins.json"
            pins_file.write_text(json.dumps(self._base_pins()), encoding="utf-8")

            proc = self._run_cli(
                ["install", "--agents", "claude,codex,gemini", "--dry-run"],
                home=home,
                pins_file=pins_file,
                path_env="",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertEqual(self.server.request_count, 0)
            self.assertEqual(list(home.rglob("*")), [])
            self.assertIn("would install: node 22.24.0", proc.stdout)
            self.assertIn("would install: claude 2.1.340", proc.stdout)
            self.assertIn("would install: codex 0.169.0", proc.stdout)
            self.assertIn("would install: agy 1.5.28", proc.stdout)

    def test_normal_run_ignores_test_env_vars(self) -> None:
        # A real run must not take pins, platform or http from the environment (DS_TEST_MODE and friends).
        with tempfile.TemporaryDirectory() as root_str:
            root = Path(root_str)
            home = root / "home"
            home.mkdir()
            bad = root / "bad.json"
            bad.write_text("{}", encoding="utf-8")
            env = {"HOME": str(home), "PATH": "", "DS_TEST_MODE": "1", "DS_TOOLS_PINS": str(bad),
                   "DS_TOOLS_PLATFORM": "darwin-arm64", "XDG_DATA_DIRS": str(home / "no-xdg")}
            proc = subprocess.run([sys.executable, str(TOOLS_PY), "install", "--agents", "claude", "--dry-run"],
                                  env=env, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertIn("would install: node", proc.stdout)  # the repo pins were used, on this platform
            self.assertNotIn("darwin", proc.stdout)
            with mock.patch.dict(os.environ, {"DS_TEST_MODE": "1"}):
                with self.assertRaises(tools.RefusedError):
                    tools._validate_url("http://example.com/x", test_mode=tools._is_test_mode())

    def test_repo_pins_file_valid(self) -> None:
        data = json.loads(REPO_PINS.read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)
        for tool in ("node", "claude", "codex", "agy"):
            self.assertIn(tool, data)
            entry = data[tool]
            self.assertTrue(entry.get("version"))
            self.assertTrue(entry.get("kind"))
            platforms = entry.get("platforms")
            self.assertIsInstance(platforms, dict)
            self.assertGreater(len(platforms), 0)
            for plat_key, plat_cfg in platforms.items():
                url = plat_cfg.get("url", "")
                self.assertTrue(
                    url.startswith("https://"),
                    msg=f"{tool}.{plat_key} url must be https: {url}",
                )
                sha256 = plat_cfg.get("sha256")
                sha512 = plat_cfg.get("sha512")
                valid_256 = isinstance(sha256, str) and bool(re.fullmatch(r"[0-9a-f]{64}", sha256))
                valid_512 = isinstance(sha512, str) and bool(re.fullmatch(r"[0-9a-f]{128}", sha512))
                self.assertTrue(
                    valid_256 or valid_512,
                    msg=f"{tool}.{plat_key} must have 64-hex sha256 or 128-hex sha512",
                )

    def test_https_enforced_outside_test_mode(self) -> None:
        sys.path.insert(0, str(INSTALLER_DIR))
        try:
            import tools as tools_mod
        finally:
            if sys.path and sys.path[0] == str(INSTALLER_DIR):
                sys.path.pop(0)

        with self.assertRaises(tools_mod.RefusedError):
            tools_mod._validate_url("http://127.0.0.1/file", test_mode=False)
        tools_mod._validate_url("http://127.0.0.1/file", test_mode=True)
        tools_mod._validate_url("https://example.com/file", test_mode=False)


if __name__ == "__main__":
    unittest.main()
