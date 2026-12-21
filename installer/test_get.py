import hashlib
import io
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import http.server
import functools
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GET = ROOT / "get.sh"
STAMP = ROOT / "installer" / "stamp-get.sh"
TAG = "v1.2.3"
NAME = f"software-factory-{TAG}.tar.gz"
STUB = '#!/usr/bin/env bash\nprintf "%s\\n" "$@" >"$(dirname "$0")/../ran.args"\nprintf "%s|%s\\n" "$DS_REPO" "$DS_SOURCE" >"$(dirname "$0")/../ran.env"\nexit "${STUB_EXIT:-0}"\n'


def run(*cmd, env=None):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, env=env)


class GetTest(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.tmp = Path(self._t.name)
        self.web = self.tmp / "web"
        self.web.mkdir()
        self.srv = None
        self.addCleanup(self._stop)

    def _stop(self):
        if self.srv:
            self.srv.terminate()
            self.srv.wait()
        self._t.cleanup()

    def tarball(self, extra=None):
        path = self.web / NAME
        with tarfile.open(path, "w:gz") as tf:
            data = STUB.replace('"$(dirname "$0")/../ran.', f'"{self.tmp}/ran.').encode()
            ti = tarfile.TarInfo(f"sf-{TAG}/install.sh")
            ti.size, ti.mode = len(data), 0o755
            tf.addfile(ti, io.BytesIO(data))
            for name in extra or []:
                if isinstance(name, tarfile.TarInfo):
                    tf.addfile(name)
                    continue
                ti = tarfile.TarInfo(name)
                ti.size = 1
                tf.addfile(ti, io.BytesIO(b"x"))
        return path

    def release(self, extra=None, sums=None):
        tb = self.tarball(extra)
        out = self.tmp / "get-stamped.sh"
        r = run(STAMP, GET, tb, TAG, out)
        self.assertEqual(r.returncode, 0, r.stderr)
        sha = hashlib.sha256(tb.read_bytes()).hexdigest()
        if sums is not False:
            (self.web / "SHA256SUMS").write_text(f"{sums or sha}  {NAME}\n")
        return out, sha

    def serve(self):
        if self.srv:
            return self.port
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = self.port = s.getsockname()[1]
        s.close()
        self.srv = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(self.web)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                return port
            except OSError:
                time.sleep(0.1)
        self.fail("web server did not start")

    def get(self, script, *args, base=None, path=None, extra_env=None):
        env = {**os.environ, "TMPDIR": str(self.tmp / "tmpdir"), **(extra_env or {})}
        (self.tmp / "tmpdir").mkdir(exist_ok=True)
        if base is None:
            base = f"http://127.0.0.1:{self.serve()}"
        env["SF_BASE_URL"] = base
        if path is not None:
            env["PATH"] = path
        return run("/bin/bash", script, *args, env=env)

    def never_ran(self):
        self.assertFalse((self.tmp / "ran.args").exists(), "install.sh must not have run")

    def test_good_path(self):
        script, _ = self.release()
        r = self.get(script, "--profile", "x", "-y", extra_env={"STUB_EXIT": "7"})
        self.assertEqual(r.returncode, 7, r.stderr)
        self.assertEqual((self.tmp / "ran.args").read_text().split(), ["--profile", "x", "-y"])
        repo, source = (self.tmp / "ran.env").read_text().strip().split("|")
        self.assertTrue(repo.endswith(f"sf-{TAG}"))
        self.assertEqual(source, f"get:{TAG}")
        self.assertEqual(list((self.tmp / "tmpdir").iterdir()), [])

    def test_keep_flag_keeps_work_dir(self):
        script, _ = self.release()
        self.assertEqual(self.get(script, extra_env={"DS_GET_KEEP": "1"}).returncode, 0)
        self.assertEqual(len(list((self.tmp / "tmpdir").iterdir())), 1)

    def test_tampered_tarball(self):
        script, _ = self.release()
        with open(self.web / NAME, "ab") as f:
            f.write(b"tamper")
        r = self.get(script)
        self.assertEqual(r.returncode, 1)
        self.assertIn("check 1 failed", r.stderr)
        self.never_ran()

    def test_sums_differ(self):
        script, _ = self.release(sums="0" * 64)
        r = self.get(script)
        self.assertEqual(r.returncode, 1)
        self.assertIn("check 2 failed", r.stderr)
        self.never_ran()

    def test_sums_missing(self):
        script, _ = self.release(sums=False)
        r = self.get(script)
        self.assertNotEqual(r.returncode, 0)
        self.never_ran()

    def test_unsafe_members(self):
        for bad in ("/etc/evil", f"sf-{TAG}/../../evil"):
            with self.subTest(bad=bad):
                script, _ = self.release(extra=[bad])
                (self.web / "SHA256SUMS").write_text(f"{hashlib.sha256((self.web / NAME).read_bytes()).hexdigest()}  {NAME}\n")
                r = self.get(script)
                self.assertEqual(r.returncode, 1)
                self.assertIn("unsafe member", r.stderr)
                self.never_ran()

    def test_link_members_refused(self):
        for kind, target in ((tarfile.SYMTYPE, "/etc/passwd"), (tarfile.SYMTYPE, "../../x"), (tarfile.LNKTYPE, f"sf-{TAG}/install.sh")):
            with self.subTest(kind=kind, target=target):
                ti = tarfile.TarInfo(f"sf-{TAG}/link")
                ti.type, ti.linkname = kind, target
                script, sha = self.release(extra=[ti])
                r = self.get(script)
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertIn("unsafe member", r.stderr)
                self.never_ran()

    def test_two_top_dirs_refused(self):
        script, _ = self.release(extra=["other/file"])
        r = self.get(script)
        self.assertEqual(r.returncode, 1)
        self.assertIn("unsafe member or layout", r.stderr)
        self.never_ran()

    def redirect_server(self, location_for, host="127.0.0.1", nospace=False):
        """Serves self.web; a path in location_for answers 302 with that Location (a callable of the port)."""
        class H(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                loc = location_for.get(self.path)
                if loc:
                    target = loc(self.server.server_port)
                    if nospace:
                        self.wfile.write(f"HTTP/1.1 302 Found\r\nLocation:{target}\r\nContent-Length: 0\r\n\r\n".encode())
                        return
                    self.send_response(302)
                    self.send_header("Location", target)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                else:
                    super().do_GET()

        srv = http.server.ThreadingHTTPServer((host, 0), functools.partial(H, directory=str(self.web)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv.server_port

    def test_redirect_followed_on_loopback(self):
        script, _ = self.release()
        shutil.copy(self.web / NAME, self.web / "real.tgz")
        shutil.copy(self.web / "SHA256SUMS", self.web / "real.sums")
        port = self.redirect_server({
            f"/{NAME}": lambda p: f"http://127.0.0.1:{p}/real.tgz",  # absolute
            "/SHA256SUMS": lambda p: "/real.sums",  # relative
        })
        r = self.get(script, base=f"http://127.0.0.1:{port}")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.tmp / "ran.args").exists())

    def _real_copies(self):
        script, _ = self.release()
        shutil.copy(self.web / NAME, self.web / "real.tgz")
        shutil.copy(self.web / "SHA256SUMS", self.web / "real.sums")
        return script

    def test_redirect_to_foreign_http_not_followed(self):
        # 127.0.0.2 is reachable and serves the valid tarball, so only the guard stops the install
        script = self._real_copies()
        other = self.redirect_server({}, host="127.0.0.2")
        for loc in (f"http://127.0.0.2:{other}/real.tgz", f"//127.0.0.2:{other}/real.tgz", f"http://127.0.0.2:{other}/real.tgz?@127.0.0.1:1/"):
            with self.subTest(loc=loc):
                port = self.redirect_server({f"/{NAME}": lambda p, loc=loc: loc})
                r = self.get(script, base=f"http://127.0.0.1:{port}")
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("cannot download", r.stderr)
                self.never_ran()

    def test_redirect_with_userinfo_trick_refused(self):
        # http://127.0.0.1:P@127.0.0.2:Q/ matches the loopback case pattern but connects to 127.0.0.2
        script = self._real_copies()
        other = self.redirect_server({}, host="127.0.0.2")
        port = self.redirect_server({f"/{NAME}": lambda p: f"http://127.0.0.1:{p}@127.0.0.2:{other}/real.tgz"})
        r = self.get(script, base=f"http://127.0.0.1:{port}")
        self.assertNotEqual(r.returncode, 0)
        self.never_ran()

    def test_redirect_forms_resolve(self):
        script = self._real_copies()
        cases = {
            "protocol-relative": ({f"/{NAME}": lambda p: f"//127.0.0.1:{p}/real.tgz", "/SHA256SUMS": lambda p: f"//127.0.0.1:{p}/real.sums?x=1"}, False),
            "no space after colon": ({f"/{NAME}": lambda p: f"http://127.0.0.1:{p}/real.tgz", "/SHA256SUMS": lambda p: "/real.sums"}, True),
            "at sign in query": ({f"/{NAME}": lambda p: "/real.tgz?u=a@b", "/SHA256SUMS": lambda p: f"http://127.0.0.1:{p}/real.sums?u=a@b"}, False),
            "query-only (SHA256SUMS?x=1)": ({f"/{NAME}": lambda p: "/real.tgz", "/SHA256SUMS": lambda p: "?x=1"}, False),
        }
        for name, (locs, nospace) in cases.items():
            with self.subTest(name):
                port = self.redirect_server(locs, nospace=nospace)
                r = self.get(script, base=f"http://127.0.0.1:{port}")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue((self.tmp / "ran.args").exists())
                (self.tmp / "ran.args").unlink()

    def test_at_sign_in_authority_refused(self):
        script, _ = self.release()
        r = self.get(script, base="http://127.0.0.1:80@evil.test/x")
        self.assertEqual(r.returncode, 2)
        r = self.get(script, base="http://127.0.0.1:1/x?a@b", path=os.environ["PATH"])
        self.assertNotEqual(r.returncode, 2, r.stderr)  # '@' in a query is allowed (the download then just fails)

    def test_unstamped_template(self):
        r = run("/bin/bash", GET)
        self.assertEqual(r.returncode, 2)
        self.assertIn("unstamped", r.stderr)

    def test_non_loopback_http_refused(self):
        script, _ = self.release()
        for base in ("http://example.com/x", "https://example.com/x", "http://127.0.0.1.evil.test/x", "http://127.0.0.1:80@evil.test/x"):
            r = self.get(script, base=base)
            self.assertEqual(r.returncode, 2, base)
            self.assertIn("refusing download base", r.stderr, base)

    def test_missing_tool(self):
        script, _ = self.release()
        empty = self.tmp / "emptybin"
        empty.mkdir()
        r = self.get(script, base="http://127.0.0.1:1", path=str(empty))
        self.assertEqual(r.returncode, 2)
        self.assertIn("missing prerequisite: curl", r.stderr)

    def test_help(self):
        r = run("/bin/bash", GET, "-h")
        self.assertEqual(r.returncode, 0)
        self.assertIn("Usage:", r.stdout)


class StampTest(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.tmp = Path(self._t.name)
        self.tb = self.tmp / NAME
        self.tb.write_bytes(b"payload")

    def test_stamps_and_leaves_input(self):
        before = GET.read_bytes()
        out = self.tmp / "out.sh"
        r = run(STAMP, GET, self.tb, TAG, out)
        self.assertEqual(r.returncode, 0, r.stderr)
        text = out.read_text()
        self.assertIn(f'tag="{TAG}"', text)
        self.assertIn(f'tarball="{NAME}"', text)
        self.assertIn(f'want_sha="{hashlib.sha256(b"payload").hexdigest()}"', text)
        self.assertNotIn("__SF_TAG__", text)
        self.assertTrue(os.access(out, os.X_OK))
        self.assertEqual(GET.read_bytes(), before)

    def test_refuses_bad_template_and_args(self):
        bad = self.tmp / "bad.sh"
        bad.write_text('tag="__SF_TAG__"\ntarball="x"\n')
        out = self.tmp / "out.sh"
        self.assertEqual(run(STAMP, bad, self.tb, TAG, out).returncode, 2)
        self.assertFalse(out.exists())
        self.assertEqual(run(STAMP, GET, self.tb, "latest", out).returncode, 2)
        self.assertEqual(run(STAMP, GET, self.tb, TAG, GET).returncode, 2)
        self.assertEqual(run(STAMP, GET, self.tmp / "nope.tgz", TAG, out).returncode, 2)


if __name__ == "__main__":
    unittest.main()
