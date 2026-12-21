import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text()
PUBLIC_README = not (ROOT / "export").is_dir()  # the exported public tree (no export/ folder) carries the friend README
INSTALLER_DOC = (ROOT / "docs/installer.md").read_text()
INSTALL_SH = (ROOT / "install.sh").read_text()
UNIT = ROOT / "services/aidlc-watch/aidlc-watch.service"
HELPER = ROOT / "installer/aidlcwatch.py"


class DocsTest(unittest.TestCase):
    def test_readme_release_pin_equals_plugin_json(self):
        m = re.search(r"<!-- release:start -->(v[0-9.]+)<!-- release:end -->", README)
        self.assertIsNotNone(m, "README needs the release markers")
        version = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())["version"]
        self.assertEqual(m.group(1), "v" + version)
        if PUBLIC_README:
            return  # the public README has no quick start; installer/test_readme_public.py checks it
        # the quick start uses the same tag everywhere
        start = README[README.index("### Quick start"):README.index("Profiles:")]
        self.assertEqual(set(re.findall(r"v\d+\.\d+\.\d+", start)), {m.group(1)})

    def test_every_flag_the_docs_name_exists_in_install_sh(self):
        readme_part = "" if PUBLIC_README else README[README.index("### Quick start"):README.index("- Claude: `claude plugin marketplace add")]
        for text in (readme_part, INSTALLER_DOC):  # the Codex/agy lines in between name those CLIs' own flags
            for flag in set(re.findall(r"`(--[a-z][a-z-]+)", text)):
                if flag in ("--tag", "--sha", "--install-tools", "--repo"):
                    continue  # bootstrap.sh flags
                self.assertIn(flag, INSTALL_SH, flag)

    def test_every_profile_and_with_item_the_docs_name_is_accepted(self):
        for p in ("core", "standard", "full"):
            self.assertIn(f'"$PROFILE" != "{p}"', INSTALL_SH)
        for item in re.findall(r"`((?:mcp:[a-z-]+)|permissions-deny|third-party|aidlc-watch)`", INSTALLER_DOC):
            self.assertIn(item, INSTALL_SH, item)

    @unittest.skipIf(PUBLIC_README, "the public README has no quick start")
    def test_the_quick_start_commands_are_the_documented_ones(self):
        start = README[README.index("### Quick start"):README.index("Profiles:")]
        self.assertIn("gh auth login", start)
        self.assertIn("sha256sum -c SHA256SUMS", start)
        self.assertIn("bootstrap.sh --tag", start)
        bootstrap = (ROOT / "bootstrap.sh").read_text()
        for flag in ("--tag", "--sha", "--install-tools"):
            self.assertIn(flag, bootstrap)


class AidlcWatchUnitTest(unittest.TestCase):
    def run_helper(self, dest, *extra, script="/home/u/.local/share/dev-skills/current/services/aidlc-watch/aidlc_watch.py"):
        return subprocess.run([sys.executable, str(HELPER), "install", "--unit", str(UNIT), "--script", script, "--dest-dir", str(dest),
                               "--backup-dir", str(Path(dest).parent / "bk"), *extra], capture_output=True, text=True)

    def test_unit_points_at_the_installed_tree_and_holds_no_token(self):
        with tempfile.TemporaryDirectory() as t:
            r = self.run_helper(Path(t) / "u")
            self.assertEqual(r.returncode, 0, r.stderr)
            text = (Path(t) / "u" / "aidlc-watch.service").read_text()
            self.assertIn("ExecStart=/usr/bin/python3 /home/u/.local/share/dev-skills/current/services/aidlc-watch/aidlc_watch.py serve", text)
            self.assertNotIn("Environment", text)
            self.assertNotRegex(text.lower(), r"token\s*=")
            self.assertIn("set-token", r.stdout)  # the owner's steps are printed, not run

    def test_second_run_is_the_same_a_changed_unit_is_backed_up_and_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "u"
            self.assertIn("would write", self.run_helper(d, "--dry-run").stdout)
            self.assertFalse(d.exists())
            self.run_helper(d)
            self.assertIn("same:", self.run_helper(d).stdout)
            (d / "aidlc-watch.service").write_text("mine\n")
            self.run_helper(d)
            self.assertEqual((Path(t) / "bk" / "aidlc-watch.service").read_text(), "mine\n")

    def test_a_symlinked_unit_is_not_written_through(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "u"
            d.mkdir()
            target = Path(t) / "mine.service"
            target.write_text("mine\n")
            (d / "aidlc-watch.service").symlink_to(target)
            r = self.run_helper(d)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(target.read_text(), "mine\n")

    def test_an_unsafe_installed_path_is_refused(self):
        with tempfile.TemporaryDirectory() as t:
            for bad in ("/home/u/a b/x.py", "/home/u/%h/x.py", "/home/u/x;rm.py", "relative/x.py"):
                r = self.run_helper(Path(t) / "u", script=bad)
                self.assertEqual(r.returncode, 1, bad)
            self.assertFalse((Path(t) / "u").exists())


if __name__ == "__main__":
    unittest.main()
