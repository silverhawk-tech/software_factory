#!/usr/bin/env python3
"""Tests for the ai-delegator npm range install in installer/tools.py (install-delegator)."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import http.server
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tools  # noqa: E402

REPO_PINS = HERE / "tools.json"
FAKE_NPM = """#!/bin/sh
# fake npm: records its arguments and lays out the package under --prefix like npm would
echo "$@" >> "$FAKE_NPM_LOG"
prefix=""
while [ $# -gt 0 ]; do
  if [ "$1" = "--prefix" ]; then prefix="$2"; fi
  shift
done
[ -n "$FAKE_NPM_FAIL" ] && { echo "npm ERR! boom" >&2; exit 1; }
d="$prefix/node_modules/$PKG_NAME"
mkdir -p "$d/dist/cli"
echo '{"name":"x","version":"1.10.0"}' > "$d/package.json"
echo '//' > "$d/dist/cli/index.js"
"""


SPEC = json.loads(REPO_PINS.read_text())["ai-delegator"]["spec"]
NAME = SPEC.rpartition("@")[0]
VERSIONS = ["1.0.0", "1.3.0", "1.10.0", "1.11.0-beta.1", "2.0.0"]  # the newest stable 1.x is 1.10.0


class _Server(http.server.ThreadingHTTPServer):
    payload = b"fake tarball"
    integrity = ""  # what the registry claims for the tarball
    mode = "ok"


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        srv = self.server
        mode = srv.mode  # type: ignore[attr-defined]
        base = f"http://127.0.0.1:{srv.server_port}"
        if self.path.endswith(".tgz"):
            if mode == "redirect_tarball" and self.path == "/pkg.tgz":
                self.send_response(302)
                self.send_header("Location", base + "/real.tgz")
                self.end_headers()
                return
            body = srv.payload  # type: ignore[attr-defined]
        elif self.path == "/" + NAME.replace("/", "%2f"):
            if mode in ("redirect_registry", "redirect_broken", "redirect_file"):
                self.send_response(302)
                self.send_header("Location", {"redirect_broken": "http://[broken", "redirect_file": "file:///etc/hostname"}.get(mode, base + "/elsewhere"))
                self.end_headers()
                return
            tarball = {"foreign": "https://evil.example/pkg.tgz", "non_ascii": base + "/pkg\u00e9.tgz", "broken_tarball": "https://[broken"}.get(mode, base + "/pkg.tgz")
            dist = {"tarball": tarball, "integrity": srv.integrity}  # type: ignore[attr-defined]
            doc = {"versions": {v: {"dist": dist} for v in VERSIONS}}
            odd = {"versions": {"1.\u0662.\u0660": {"dist": dist}, "1.01.0": {"dist": dist}}}
            bad = {"versions_null": {"versions": None}, "versions_list": {"versions": ["1.2.0"]},
                   "version_null": {"versions": {"1.2.0": None}}, "dist_str": {"versions": {"1.2.0": {"dist": "x"}}},
                   "fields_int": {"versions": {"1.2.0": {"dist": {"tarball": 1, "integrity": 2}}}}, "odd": odd}
            body = json.dumps(bad.get(mode, doc)).encode()
            if mode == "truncated":
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[:-10])
                return
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


def _integrity(data: bytes) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()


class DelegatorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = _Server(("127.0.0.1", 0), _Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        npm = self.bin / "npm"
        npm.write_text(FAKE_NPM)
        npm.chmod(0o755)
        self.log = self.root / "npm.log"
        self.dest = self.root / "tools"
        self.pins = self.root / "pins.json"
        _Server.mode = "ok"
        self.set_pin(integrity=_integrity(_Server.payload))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def set_pin(self, integrity: str) -> None:
        _Server.integrity = integrity
        reg = f"http://127.0.0.1:{self.server.server_port}"
        self.pins.write_text(json.dumps({"ai-delegator": {"kind": "npm-package", "spec": SPEC, "registry": reg}}))

    def run_cli(self, *extra: str, path: str | None = None, env: dict | None = None):
        home = self.root / "home"
        home.mkdir(exist_ok=True)
        e = {"HOME": str(home), "PATH": path if path is not None else f"{self.bin}:/usr/bin:/bin", "FAKE_NPM_LOG": str(self.log), "PKG_NAME": NAME, **(env or {})}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, e, clear=True), mock.patch.object(tools, "_TEST_PINS_PATH", self.pins), \
                mock.patch.object(tools, "_TEST_ALLOW_HTTP", True), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = tools.main(["install-delegator", "--dest", str(self.dest), *extra])
        return rc, out.getvalue(), err.getvalue()

    def test_repo_pin_is_the_agreed_one(self) -> None:
        pin = json.loads(REPO_PINS.read_text())["ai-delegator"]
        self.assertEqual(pin["kind"], "npm-package")
        self.assertEqual(SPEC.rpartition("@")[2], "^1")
        self.assertTrue(NAME.endswith("/ai-delegator"))
        self.assertNotIn("url", pin)  # no exact pin: the version is resolved at install time
        self.assertEqual(tools._split_spec(SPEC), (NAME, 1))

    def test_installs_after_the_integrity_check_with_scripts_off(self) -> None:
        rc, out, err = self.run_cli()
        self.assertEqual(rc, 0, err)
        self.assertIn("installed: ai-delegator 1.10.0", out)
        pkg = self.dest / "ai-delegator-1.10.0" / "node_modules" / NAME
        self.assertIn(f"path: {pkg}", out)
        self.assertTrue((pkg / "dist" / "cli" / "index.js").is_file())
        args = self.log.read_text()
        self.assertIn("--ignore-scripts", args)
        self.assertIn("--omit=dev", args)

    def test_links_the_cli_onto_path_and_keeps_a_foreign_one(self) -> None:
        self.run_cli()
        link = self.root / "home" / ".local" / "bin" / "ai-delegator"
        pkg = self.dest / "ai-delegator-1.10.0" / "node_modules" / NAME
        self.assertEqual(link.resolve(), (pkg / "dist" / "cli" / "index.js").resolve())
        self.assertTrue(os.access(link, os.X_OK))
        link.unlink()
        link.write_text("mine")
        rc, out, _ = self.run_cli()
        self.assertIn("left your existing", out)
        self.assertEqual(link.read_text(), "mine")

    def test_a_second_run_is_a_no_op(self) -> None:
        self.run_cli()
        self.log.unlink()
        rc, out, _ = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertIn("ok, already installed: ai-delegator 1.10.0", out)
        self.assertFalse(self.log.exists())

    def test_a_wrong_integrity_is_refused_and_nothing_is_installed(self) -> None:
        self.set_pin(_integrity(b"something else"))
        rc, _, err = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertIn("checksum mismatch", err)
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.log.exists())

    def test_dry_run_downloads_and_writes_nothing(self) -> None:
        rc, out, _ = self.run_cli("--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("would install: ai-delegator, latest ^1", out)
        self.assertFalse(self.dest.exists())

    def test_no_npm_and_a_failing_npm_leave_nothing_behind(self) -> None:
        rc, _, err = self.run_cli(path=str(self.root / "empty"))
        self.assertEqual(rc, 1)
        self.assertIn("npm not found", err)
        rc, _, err = self.run_cli(env={"FAKE_NPM_FAIL": "1"})
        self.assertEqual(rc, 1)
        self.assertIn("npm install failed", err)
        self.assertFalse((self.dest / "ai-delegator-1.10.0").exists())

    def test_a_tarball_outside_the_registry_is_refused(self) -> None:
        _Server.mode = "foreign"
        rc, _, err = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertIn("not served by the registry", err)
        self.assertFalse(self.log.exists())

    def test_only_the_caret_major_form_is_accepted(self) -> None:
        for bad in ("pkg", "pkg@1.4.0", "pkg@^1.4", "pkg@latest"):
            with self.assertRaises(tools.RefusedError, msg=bad):
                tools._split_spec(bad)

    def test_redirects_are_refused_for_the_registry_and_the_tarball(self) -> None:
        for mode in ("redirect_registry", "redirect_tarball", "redirect_broken", "redirect_file"):
            _Server.mode = mode
            rc, _, err = self.run_cli()
            self.assertEqual(rc, 1, mode)
            self.assertIn("redirect", err)
            self.assertNotIn("Traceback", err)
            self.assertFalse(self.log.exists())

    def test_an_unparsable_tarball_url_is_refused(self) -> None:
        _Server.mode = "broken_tarball"
        rc, _, err = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertIn("refused: ai-delegator", err)
        self.assertNotIn("Traceback", err)

    def _install_ok(self) -> Path:
        rc, _, err = self.run_cli()
        self.assertEqual(rc, 0, err)
        return self.dest / "ai-delegator-1.10.0" / "node_modules" / NAME

    def test_an_installed_copy_with_a_missing_or_directory_entry_is_repaired_or_fails_cleanly(self) -> None:
        pkg = self._install_ok()
        entry = pkg / "dist" / "cli" / "index.js"
        entry.unlink()
        rc, out, err = self.run_cli()  # have == version, entry gone: reinstall
        self.assertEqual((rc, "installed:" in out), (0, True), err)
        entry.unlink()
        entry.mkdir()
        rc, out, err = self.run_cli()
        self.assertNotIn("Traceback", err)
        self.assertTrue(entry.is_file())

    def test_a_symlinked_package_dir_outside_dest_is_refused(self) -> None:
        pkg = self._install_ok()
        outside = self.root / "outside"
        (outside / "dist" / "cli").mkdir(parents=True)
        (outside / "dist" / "cli" / "index.js").write_text("//")
        (outside / "dist" / "cli" / "index.js").chmod(0o600)
        (outside / "package.json").write_text('{"version":"1.10.0"}')
        import shutil
        shutil.rmtree(pkg)
        pkg.symlink_to(outside)
        rc, _, err = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertIn("outside the tools dir", err)
        self.assertEqual((outside / "dist" / "cli" / "index.js").stat().st_mode & 0o777, 0o600)

    def test_an_unmanaged_link_does_not_skip_entry_validation(self) -> None:
        link = self.root / "home" / ".local" / "bin" / "ai-delegator"
        link.parent.mkdir(parents=True)
        link.write_text("mine")
        outside = self.root / "outside.txt"
        outside.write_text("x")
        npm = self.bin / "npm"
        npm.write_text(FAKE_NPM.replace("echo '//' > \"$d/dist/cli/index.js\"", "ln -s \"$LINK_TARGET\" \"$d/dist/cli/index.js\""))
        rc, _, err = self.run_cli(env={"LINK_TARGET": str(outside)})
        self.assertEqual(rc, 1)
        self.assertIn("not a plain file", err)
        self.assertEqual(link.read_text(), "mine")

    def test_malformed_registry_answers_fail_cleanly(self) -> None:
        for mode in ("versions_null", "versions_list", "version_null", "dist_str", "fields_int", "truncated", "odd"):
            _Server.mode = mode
            rc, _, err = self.run_cli()
            self.assertEqual(rc, 1, mode)
            self.assertIn("failed: ai-delegator", err, mode)
            self.assertNotIn("Traceback", err)
            self.assertFalse(self.log.exists())

    def test_names_and_digits_are_checked_strictly(self) -> None:
        bad = ("pkg@^1", "@s/p@^1.2", "@s/../x@^1", "@s/..@^1", "@s/.@^1", "@s/p?x=1@^1", "@s/p#f@^1", "@s/p/q@^1",
               "@s/p@^\u00b2", "@s/p@^\u0661", "@s/p@^01", "@S/p@^1", "@s/p@^1 ")
        for spec in bad:
            with self.assertRaises(tools.RefusedError, msg=spec):
                tools._split_spec(spec)
        self.assertEqual(tools._split_spec("@s/p@^0"), ("@s/p", 0))

    def test_a_trailing_slash_registry_works(self) -> None:
        doc = json.loads(self.pins.read_text())
        doc["ai-delegator"]["registry"] += "/"
        self.pins.write_text(json.dumps(doc))
        rc, out, err = self.run_cli()
        self.assertEqual(rc, 0, err)
        self.assertIn("installed: ai-delegator 1.10.0", out)

    def test_the_registry_field_is_ignored_outside_test_mode(self) -> None:
        seen = []

        def fake(spec, test_mode, registry=tools.NPM_REGISTRY):
            seen.append((test_mode, registry))
            raise tools.InstallFailedError("stop")

        home = self.root / "home"
        home.mkdir(exist_ok=True)
        with mock.patch.dict(os.environ, {"HOME": str(home), "PATH": "/usr/bin:/bin"}, clear=True), \
                mock.patch.object(tools, "_TEST_PINS_PATH", self.pins), mock.patch.object(tools, "_TEST_ALLOW_HTTP", False), \
                mock.patch.object(tools, "_resolve_npm", fake), contextlib.redirect_stderr(io.StringIO()):
            tools.main(["install-delegator", "--dest", str(self.dest)])
        self.assertEqual(seen, [(False, tools.NPM_REGISTRY)])

    def test_a_foreign_symlink_is_kept_even_if_its_path_looks_ours(self) -> None:
        link = self.root / "home" / ".local" / "bin" / "ai-delegator"
        link.parent.mkdir(parents=True)
        foreign = self.root / "other" / "ai-delegator-9.9.9" / "cli.js"
        foreign.parent.mkdir(parents=True)
        foreign.write_text("//")
        link.symlink_to(foreign)
        rc, out, _ = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertIn("left your existing", out)
        self.assertEqual(os.readlink(link), str(foreign))

    def test_a_managed_link_to_an_older_version_is_upgraded(self) -> None:
        link = self.root / "home" / ".local" / "bin" / "ai-delegator"
        link.parent.mkdir(parents=True)
        old = self.dest / "ai-delegator-1.3.0" / "node_modules" / NAME / "dist" / "cli" / "index.js"
        old.parent.mkdir(parents=True)
        old.write_text("//")
        link.symlink_to(old)
        rc, out, err = self.run_cli()
        self.assertEqual(rc, 0, err)
        self.assertIn("ai-delegator-1.10.0", os.readlink(link))

    def test_a_symlinked_entry_is_not_chmodded_or_linked(self) -> None:
        outside = self.root / "outside.txt"
        outside.write_text("x")
        outside.chmod(0o600)
        npm = self.bin / "npm"
        npm.write_text(FAKE_NPM.replace("echo '//' > \"$d/dist/cli/index.js\"", "ln -s \"$LINK_TARGET\" \"$d/dist/cli/index.js\""))
        rc, _, err = self.run_cli(env={"LINK_TARGET": str(outside)})
        self.assertEqual(rc, 1)
        self.assertIn("not a plain file", err)
        self.assertEqual(outside.stat().st_mode & 0o777, 0o600)

    def test_a_non_ascii_tarball_url_is_refused(self) -> None:
        _Server.mode = "non_ascii"
        rc, _, err = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertIn("refused: ai-delegator", err)
        self.assertNotIn("Traceback", err)

    def test_a_package_json_that_is_not_an_object_means_repair(self) -> None:
        pkg = self._install_ok()
        for text in ("null", "[]", '"1.10.0"'):
            (pkg / "package.json").write_text(text)
            rc, out, err = self.run_cli()
            self.assertEqual(rc, 0, (text, err))
            self.assertIn("installed: ai-delegator 1.10.0", out)

    def test_os_errors_become_a_clean_failure(self) -> None:
        self.dest.write_text("a file, not a directory")
        rc, _, err = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertIn("failed: ai-delegator", err)
        self.assertNotIn("Traceback", err)
        self.dest.unlink()
        (self.bin / "npm").write_text("#!/nonexistent/interpreter\n")  # executable, but exec fails with an OSError
        rc, _, err = self.run_cli(path=f"{self.bin}")
        self.assertEqual(rc, 1)
        self.assertIn("failed: ai-delegator", err)
        self.assertNotIn("Traceback", err)

    def test_a_relative_dest_gives_an_absolute_managed_link(self) -> None:
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            self.dest = Path("reltools")
            rc, _, err = self.run_cli()
        finally:
            os.chdir(cwd)
        self.assertEqual(rc, 0, err)
        link = self.root / "home" / ".local" / "bin" / "ai-delegator"
        target = Path(os.readlink(link))
        self.assertTrue(target.is_absolute())
        self.assertTrue(str(target).startswith(str((self.root / "reltools").resolve())))
        self.dest = self.root / "reltools"
        rc, out, err = self.run_cli()
        self.assertEqual(rc, 0, err)
        self.assertNotIn("left your existing", out)

    def test_bad_pins_files_fail_cleanly(self) -> None:
        for raw in (b"null", b"[]", b"\xff\xfe", b"{"):
            self.pins.write_bytes(raw)
            rc, _, err = self.run_cli()
            self.assertEqual(rc, 1, raw)
            self.assertIn("failed: pins", err)
            self.assertNotIn("Traceback", err)

    def test_non_utf8_npm_output_does_not_crash(self) -> None:
        (self.bin / "npm").write_text("#!/bin/sh\nprintf '\\377\\376' >&2\nexit 1\n")
        rc, _, err = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertIn("npm install failed", err)

    def test_a_malformed_integrity_is_refused(self) -> None:
        for bad in ("md5-abcd", "sha512-", "sha512-%%%"):
            with self.assertRaises(tools.RefusedError, msg=bad):
                tools._extract_checksum({"integrity": bad})


if __name__ == "__main__":
    unittest.main()
