#!/usr/bin/env python3
"""Issue 184: `codex plugin list` now prints several MB. `printf big | grep -q dev-skills` under `set -o pipefail`
dies of SIGPIPE (exit 141) when grep stops at the first match, so install.sh reported a false
"codex plugin list does not show dev-skills". install.sh now checks with list_mentions_dev_skills (no pipe)."""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

INSTALL = (Path(__file__).resolve().parents[1] / "install.sh").read_text(encoding="utf-8")


def helper_source():
    ms = [re.search(r"^" + name + r"\(\) \{\n.*?^\}\n", INSTALL, re.S | re.M) for name in ("list_mentions", "list_mentions_dev_skills")]
    return "".join(m.group(0) for m in ms) if all(ms) else None


class PluginListCheck(unittest.TestCase):
    def run_check(self, listing_lines, tail=""):
        """Run the installer's own helper under the installer's shell options, fed by a stub CLI that prints a big listing."""
        src = helper_source()
        self.assertIsNotNone(src, "list_mentions_dev_skills is missing from install.sh")
        with tempfile.TemporaryDirectory() as d:
            stub = Path(d) / "codex"
            stub.write_text(f"#!/bin/sh\nprintf '{listing_lines}'\nyes 'openai-curated-remote plugin-entry installed, enabled 1.0.0 some long description of a plugin' | head -n 60000\nprintf '{tail}'\n")
            stub.chmod(0o755)
            script = f"set -euo pipefail\n{src}\nout=\"$({stub} plugin list </dev/null || true)\"\nif list_mentions_dev_skills \"$out\"; then echo SHOWN; else echo NOT-SHOWN; fi\nprintf '%s' \"${{#out}}\" >&2\n"
            r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertGreater(int(r.stderr.strip()), 4_000_000, "the stub listing must be megabytes, like the real one")
        return r.stdout.strip()

    def test_big_listing_with_dev_skills_near_the_top_is_found(self):
        self.assertEqual(self.run_check("dev-skills@dev-skills  installed, enabled  1.1.0\\n"), "SHOWN")

    def test_big_listing_with_dev_skills_at_the_end_is_found(self):
        self.assertEqual(self.run_check("", "dev-skills@dev-skills  installed, enabled  1.1.0\\n"), "SHOWN")

    def test_big_listing_without_dev_skills_is_still_reported_missing(self):
        self.assertEqual(self.run_check(""), "NOT-SHOWN")

    def test_old_pipe_pattern_fails_on_the_same_input(self):
        # the bug itself, so the test above is known to be able to fail
        with tempfile.TemporaryDirectory() as d:
            stub = Path(d) / "codex"
            stub.write_text("#!/bin/sh\nprintf 'dev-skills@dev-skills installed\\n'\nyes 'openai-curated-remote plugin-entry installed, enabled 1.0.0 some long description of a plugin' | head -n 60000\n")
            stub.chmod(0o755)
            script = f"set -euo pipefail\nout=\"$({stub} plugin list </dev/null)\"\nif ! printf '%s\\n' \"$out\" | grep -q dev-skills; then echo FALSE-NEGATIVE; else echo ok; fi\n"
            r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "FALSE-NEGATIVE")

    def call_site(self, which, stub_body):
        """Run the installer's own check block (the real lines from install.sh) with a stub CLI; returns (exit code, stderr)."""
        var = which.upper() + "_BIN"
        m = re.search(r"^( +)" + which + r"_list_rc=0\n.*?^\1fi\n", INSTALL, re.S | re.M)
        self.assertIsNotNone(m, f"{which} check block not found")
        with tempfile.TemporaryDirectory() as d:
            stub = Path(d) / which
            stub.write_text("#!/bin/sh\n" + stub_body)
            stub.chmod(0o755)
            script = f"set -euo pipefail\n{helper_source()}\nerr() {{ printf 'error: %s\\n' \"$1\" >&2; }}\n{var}='{stub}'\n{m.group(0)}\n"
            r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stderr

    def test_call_sites_keep_the_cli_exit_status(self):
        big = "yes 'openai-curated-remote plugin-entry installed' | head -n 60000\n"
        for which in ("codex", "claude"):
            self.assertEqual(self.call_site(which, "printf 'dev-skills@dev-skills installed\\n'\n" + big)[0], 0, which)  # big listing, found
            rc, err = self.call_site(which, "printf 'dev-skills@dev-skills installed\\n'\nexit 3\n")  # fails after printing the name
            self.assertEqual(rc, 1, which)
            self.assertIn(f"{which} plugin list does not show dev-skills", err)
            rc, err = self.call_site(which, "exit 0\n")  # empty listing
            self.assertEqual(rc, 1, which)
            self.assertEqual(self.call_site(which, "printf 'dev-skill dev_skills DEV-SKILLS\\n'\n")[0], 1, which)  # near misses

    def mw_block(self, listing, manager_watch, registered):
        """Run the installer's own marketplace/manager-watch block with a stub claude; returns the stub's logged calls."""
        m = re.search(r"^( +)mw_was_installed=0\n.*?^\1fi\n\s*if \[\[ \"\$MANAGER_WATCH\".*?^\1fi\n", INSTALL, re.S | re.M)
        self.assertIsNotNone(m, "manager-watch block not found in install.sh")
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "calls"
            stub = Path(d) / "claude"
            stub.write_text(f"#!/bin/sh\necho \"$*\" >> {log}\nif [ \"$1 $2\" = \"plugin list\" ]; then printf '%s\\n' '{listing}'; fi\nexit 0\n")
            stub.chmod(0o755)
            script = (f"set -euo pipefail\n{helper_source()}\nCLAUDE_BIN='{stub}'\nVER=1.1.1\nVER_DIR=/nonexistent\nMANAGER_WATCH={manager_watch}\n"
                      f"plugin_registered() {{ return {0 if registered else 1}; }}\n{m.group(0)}\n")
            r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            return log.read_text().splitlines() if log.exists() else []

    def test_update_puts_manager_watch_back_whatever_the_profile(self):
        had = "dev-skills@dev-skills installed 1.0.18\\nmanager-watch@dev-skills installed 1.0.18"
        none = "dev-skills@dev-skills installed 1.0.18"
        install_mw = "plugin install manager-watch@dev-skills"
        # core profile (MANAGER_WATCH=0) update: it was installed before, so it is installed again after the marketplace swap
        calls = self.mw_block(had, 0, False)
        self.assertIn(install_mw, calls)
        self.assertLess(calls.index("plugin marketplace remove dev-skills"), calls.index(install_mw))
        # core profile, never installed: not added
        self.assertNotIn(install_mw, self.mw_block(none, 0, False))
        # standard profile: always installed
        self.assertIn(install_mw, self.mw_block(none, 1, False))
        # already registered at this version: no marketplace swap, nothing reinstalled for a core profile
        calls = self.mw_block(had, 0, True)
        self.assertNotIn("plugin marketplace remove dev-skills", calls)
        self.assertNotIn(install_mw, calls)

    def test_install_sh_has_no_piped_plugin_list_check(self):
        self.assertIsNone(re.search(r"plugin list[^\n]*\|\s*grep", INSTALL))
        self.assertIsNone(re.search(r"_list_out\"?\s*\|\s*grep", INSTALL))
        self.assertGreaterEqual(INSTALL.count('list_mentions_dev_skills "$'), 2)  # claude and codex


if __name__ == "__main__":
    unittest.main()
