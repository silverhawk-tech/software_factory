#!/usr/bin/env python3
"""The public README and installer reference: structure, diagram, flags that exist, no private words.
Private tree: they are export/overlay/README.md and export/overlay/docs/installer.md. Exported public tree: README.md and docs/installer.md."""

import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OVERLAY = ROOT / "export" / "overlay"
README = (OVERLAY / "README.md") if (OVERLAY / "README.md").is_file() else ROOT / "README.md"
DOC = (OVERLAY / "docs" / "installer.md") if (OVERLAY / "docs" / "installer.md").is_file() else ROOT / "docs" / "installer.md"
REPO = "silverhawk-tech/software_factory"  # the public repo's own path; the export keeps exactly this string
CREDITS = {f"https://github.com/{r}" for r in (  # the shout-out in the README; exact links only
    "mattpocock/skills", "obra/superpowers", "DietrichGebert/ponytail", "pbakaus/impeccable", "johnz4021/illuminate",
    "cathrynlavery/diagram-design", "alibaba/open-code-review", "NVIDIA/SkillSpector")}
CI_PAGE = f"https://github.com/{REPO}/actions/workflows/ci.yml"  # the badge links here
CI_BADGE = f"{CI_PAGE}/badge.svg?branch=main"
RUN_RE = re.compile(r'(\bbash\s+)?("?[\w$~./{}-]*install\.sh"?)\s+--')
FLAG_RE = re.compile(r"(?<![\w-])--[a-z][a-z-]*")
NODE = r'[A-Za-z]\w*(?:\[[^\[\]"]*\])?'
EDGE = re.compile(rf"^\s*{NODE}(?:\s*-->(?:\|[^|]*\|)?\s*{NODE})*\s*$")


def mermaid_lines(text):
    m = re.search(r"```mermaid\n(.*?)\n```", text, re.S)
    return m.group(1).splitlines() if m else None


def check_mermaid(lines):
    """Return a list of problems; empty means the diagram passes the simple structural check."""
    body = [l for l in lines if l.strip()]
    if not body:
        return ["empty diagram"]
    errs = []
    if not re.match(r"^(flowchart|graph)\s+(TD|TB|LR|RL|BT)\s*$", body[0]):
        errs.append(f"bad header: {body[0]!r}")
    for l in body[1:]:
        for a, b in ("[]", "()", "{}"):
            if l.count(a) != l.count(b):
                errs.append(f"unbalanced {a}{b}: {l!r}")
        if not EDGE.match(l):
            errs.append(f"not a node or edge line: {l!r}")
    return errs


def cmd(*args):
    return subprocess.run(["bash", str(ROOT / "install.sh"), *args], capture_output=True, text=True, check=True).stdout


class ReadmePublicTest(unittest.TestCase):
    text = README.read_text(encoding="utf-8")
    doc = DOC.read_text(encoding="utf-8")

    def test_both_sections_exist_once_in_order(self):
        heads = re.findall(r"^## (.+)$", self.text, re.M)
        self.assertEqual(heads, ["For people", "For AI agents"])

    def test_mermaid_diagram_passes_the_structural_check(self):
        lines = mermaid_lines(self.text)
        self.assertIsNotNone(lines, "no ```mermaid fence")
        self.assertEqual(check_mermaid(lines), [])
        self.assertGreaterEqual(len([l for l in lines if "-->" in l]), 10)

    def test_the_structural_check_rejects_broken_diagrams(self):
        good = ["flowchart TD", "    A[One] --> B[Two]"]
        self.assertEqual(check_mermaid(good), [])
        self.assertTrue(check_mermaid(["flow TD", "A[One]"]))
        self.assertTrue(check_mermaid(["flowchart TD", "A[One --> B[Two]"]))
        self.assertTrue(check_mermaid(["flowchart TD", "A[One] -> B[Two]"]))

    def test_every_flag_named_exists_in_install_sh_or_get_sh(self):
        known = set(FLAG_RE.findall(cmd("--help"))) | set(FLAG_RE.findall((ROOT / "get.sh").read_text(encoding="utf-8")))
        for name, text in (("README", self.text), ("installer doc", self.doc)):
            for flag in sorted(set(FLAG_RE.findall(text))):
                self.assertIn(flag, known, f"{name} names {flag}, which neither install.sh --help nor get.sh has")

    def test_download_urls_point_at_the_public_repo(self):
        urls = re.findall(r'https://github\.com/[^\s)"]+', self.text + self.doc)
        self.assertTrue(urls)
        for u in set(urls) - CREDITS - {CI_PAGE, CI_BADGE}:
            self.assertTrue(u.startswith(f"https://github.com/{REPO}/releases/latest/download/get.sh"), u)

    def test_ci_badge_names_a_workflow_that_runs_on_main(self):
        self.assertIn(f'<a href="{CI_PAGE}"><img alt="CI" src="{CI_BADGE}"></a>', self.text)
        workflow = README.parent / ".github" / "workflows" / CI_PAGE.rsplit("/", 1)[1]
        self.assertRegex(workflow.read_text(encoding="utf-8"), r"(?m)^on:\n(  .*\n)*?  push:\n    branches: \[main\]$")

    def test_get_sh_default_base_is_the_public_repo(self):
        self.assertIn(f"https://github.com/{REPO}/releases/download/$tag", (ROOT / "get.sh").read_text(encoding="utf-8"))

    def test_prereqs_block_matches_the_public_profile(self):
        names = [l.split("\t")[0] for l in cmd("--prereqs", "--profile", "public").splitlines() if l.strip()]
        block = self.text.split("<!-- prereqs:start -->")[1].split("<!-- prereqs:end -->")[0]
        self.assertEqual(re.findall(r"^- `([^`]+)`", block, re.M), names)
        self.assertNotIn("gh", names)
        out = cmd("--prereqs", "--profile", "public")
        for line in out.splitlines():
            name, _, req = line.partition("\t")
            bullet = next(l for l in block.splitlines() if l.startswith(f"- `{name}`"))
            for v in re.findall(r"\d+(?:\.\d+)+", req):
                self.assertIn(v, bullet, f"README {name} line must state version {v}")

    def test_installed_commands_use_the_installed_copy(self):
        # get.sh leaves no ./install.sh in the reader's folder; the docs run the installed tree through $SF
        for name, text in (("README", self.text), ("installer doc", self.doc)):
            for line in text.splitlines():
                for m in RUN_RE.finditer(line):  # any `install.sh --flag`, wherever it sits in the line, must run through bash
                    self.assertIsNotNone(m.group(1), f"{name}: install.sh run without bash (use bash install.sh or bash \"$SF/install.sh\"): {line!r}")
                if "aidlc_watch.py" in line and "services/aidlc-watch/aidlc_watch.py" in line:
                    self.assertRegex(line, r"\$SF/services/aidlc-watch/aidlc_watch\.py", f"{name}: {line!r}")
                if re.search(r"(?<![/\w-])aidlc_watch\.py", line):
                    self.fail(f"{name}: bare aidlc_watch.py command: {line!r}")
            if "$SF" in text:
                self.assertIn("SF=~/.local/share/dev-skills/current", text, f"{name} uses $SF without defining it")

    def test_release_marker_equals_plugin_json(self):
        m = re.search(r"<!-- release:start -->(v[0-9.]+)<!-- release:end -->", self.text)
        self.assertIsNotNone(m)
        version = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
        self.assertEqual(m.group(1), "v" + version)


if __name__ == "__main__":
    unittest.main()
