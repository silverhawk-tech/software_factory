import hashlib
import io
import os
import re
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "installer" / "build-release.sh"
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e.invalid"}


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=ENV, capture_output=True, text=True, check=True).stdout.strip()


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.repo = Path(self._t.name) / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        (self.repo / "a.txt").write_text("one\n")
        (self.repo / "dir").mkdir()
        (self.repo / "dir" / "b.sh").write_text("#!/bin/sh\n")
        (self.repo / "dir" / "b.sh").chmod(0o755)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "one")
        git(self.repo, "tag", "-a", "v9.9.9", "-m", "v9.9.9")
        (self.repo / "later.txt").write_text("after the tag\n")  # untracked, and committed after the tag below
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "two")
        (self.repo / "untracked.txt").write_text("never\n")
        self.out = Path(self._t.name) / "out"

    def tearDown(self):
        self._t.cleanup()

    def build(self, *args):
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=self.repo, env=ENV, capture_output=True, text=True)

    def test_the_tag_gets_a_tarball_and_checksums(self):
        r = self.build("v9.9.9", str(self.out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["SHA256SUMS", "dev-skills-v9.9.9.tar.gz"])
        data = (self.out / "dev-skills-v9.9.9.tar.gz").read_bytes()
        line = (self.out / "SHA256SUMS").read_text().split()
        self.assertEqual(line, [hashlib.sha256(data).hexdigest(), "dev-skills-v9.9.9.tar.gz"])
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            names = sorted(m.name for m in t.getmembers() if m.isfile())
            self.assertEqual(names, ["dev-skills-v9.9.9/a.txt", "dev-skills-v9.9.9/dir/b.sh"])  # the tag's files, not later commits or untracked files
            self.assertTrue(t.getmember("dev-skills-v9.9.9/dir/b.sh").mode & 0o111)

    def test_the_same_tag_gives_the_same_bytes(self):
        self.build("v9.9.9", str(self.out))
        first = (self.out / "dev-skills-v9.9.9.tar.gz").read_bytes()
        self.build("v9.9.9", str(self.out / "again"))
        self.assertEqual(first, (self.out / "again" / "dev-skills-v9.9.9.tar.gz").read_bytes())

    def test_bad_or_missing_tags_are_refused_and_write_nothing(self):
        for tag in ("main", "v1", "../v1.0.0", "v1.0.0; rm -rf x", ""):
            r = self.build(tag, str(self.out))
            self.assertEqual(r.returncode, 2, tag)
        r = self.build("v1.2.3", str(self.out))
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not exist", r.stderr)
        self.assertFalse(self.out.exists())

    def test_a_branch_named_like_a_tag_is_not_a_tag(self):
        git(self.repo, "branch", "v3.3.3")
        self.assertEqual(self.build("v3.3.3", str(self.out)).returncode, 1)


if __name__ == "__main__":
    unittest.main()
