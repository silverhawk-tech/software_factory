#!/usr/bin/env python3
"""Verify README.md prerequisite list matches install.sh --prereqs."""

import re
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL_SH = REPO_ROOT / "install.sh"
README_MD = REPO_ROOT / "README.md"

# the private README lists the default prerequisites; the exported public README (no export/ folder) lists the public profile's
PROFILE_ARGS = [] if (REPO_ROOT / "export").is_dir() else ["--profile", "public"]

START_MARKER = "<!-- prereqs:start -->"
END_MARKER = "<!-- prereqs:end -->"
BULLET_RE = re.compile(r"^-\s+`([^`]+)`")


class TestReadmePrereqs(unittest.TestCase):
    def _parse_install_prereqs(self) -> list[str]:
        res = subprocess.run(
            ["bash", str(INSTALL_SH), "--prereqs", *PROFILE_ARGS],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, f"install.sh --prereqs failed: {res.stderr}")
        names: list[str] = []
        for raw_line in res.stdout.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            parts = raw_line.split("\t", 1)
            self.assertEqual(
                len(parts),
                2,
                f"expected '<name>\\t<requirement>' line from install.sh --prereqs, got: {raw_line!r}",
            )
            name, req = parts[0].strip(), parts[1].strip()
            self.assertTrue(name, f"empty prerequisite name in line: {raw_line!r}")
            self.assertTrue(req, f"empty prerequisite requirement in line: {raw_line!r}")
            names.append(name)
        self.assertTrue(names, "install.sh --prereqs returned no prerequisites")
        return names

    def _parse_readme_prereqs(self) -> list[str]:
        text = README_MD.read_text(encoding="utf-8")
        self.assertEqual(
            text.count(START_MARKER),
            1,
            f"expected exactly one {START_MARKER!r} marker in README.md",
        )
        self.assertEqual(
            text.count(END_MARKER),
            1,
            f"expected exactly one {END_MARKER!r} marker in README.md",
        )
        start_idx = text.index(START_MARKER) + len(START_MARKER)
        end_idx = text.index(END_MARKER)
        self.assertLess(start_idx, end_idx, "prereqs:start must appear before prereqs:end")

        block = text[start_idx:end_idx]
        names: list[str] = []
        for raw_line in block.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            match = BULLET_RE.match(line)
            self.assertIsNotNone(
                match,
                f"line inside README prereqs block must start with '- `name`': {raw_line!r}",
            )
            names.append(match.group(1))
        self.assertTrue(names, "README prereqs block is empty")
        return names

    def test_readme_matches_install_prereqs(self) -> None:
        install_names = self._parse_install_prereqs()
        readme_names = self._parse_readme_prereqs()

        self.assertEqual(
            len(install_names),
            len(set(install_names)),
            f"duplicate names in install.sh --prereqs: {install_names!r}",
        )
        self.assertEqual(
            len(readme_names),
            len(set(readme_names)),
            f"duplicate names in README.md prereqs block: {readme_names!r}",
        )
        self.assertEqual(
            readme_names,
            install_names,
            f"README prereqs {readme_names!r} != install.sh --prereqs {install_names!r}",
        )

    def test_version_requirements_agree(self) -> None:
        out = subprocess.run(
            ["bash", str(REPO_ROOT / "install.sh"), "--prereqs", *PROFILE_ARGS],
            capture_output=True, text=True, check=True,
        ).stdout
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        for line in out.splitlines():
            name, _, req = line.partition("\t")
            versions = re.findall(r"\d+(?:\.\d+)+", req)
            if not versions:
                continue
            bullet = next(l for l in readme.splitlines() if l.startswith(f"- `{name}`"))
            for v in versions:
                self.assertIn(v, bullet, f"README {name} line must state version {v}")


if __name__ == "__main__":
    unittest.main()
