#!/usr/bin/env python3
"""Tests for the minimal profile across wiring, merge, guard-merge, stage-record and install.sh."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WIRING_PATH = REPO_ROOT / "hooks" / "wiring.json"
INSTALL_SH = REPO_ROOT / "install.sh"
GUARD_MERGE = REPO_ROOT / "hooks" / "guard-merge.py"
STAGE_RECORD = REPO_ROOT / "hooks" / "stage-record.py"
SHA = "a" * 40


def _iter_entries(section: dict) -> list[tuple[str, str | None, str]]:
    out: list[tuple[str, str | None, str]] = []
    for event, groups in section.items():
        for group in groups:
            matcher = group.get("matcher")
            for hook in group.get("hooks", []):
                out.append((event, matcher, hook["command"]))
    return out


def _managed_entries(data: dict, prefix: str) -> list[tuple[str, str | None, str]]:
    out: list[tuple[str, str | None, str]] = []
    for event, groups in data.get("hooks", {}).items():
        for group in groups:
            matcher = group.get("matcher")
            for hook in group.get("hooks", []):
                cmd = hook.get("command", "")
                if prefix in cmd:
                    out.append((event, matcher, cmd.replace(prefix, "{{DS}}")))
    return out


def _write_exe(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class TestWiringMinimal(unittest.TestCase):
    def setUp(self) -> None:
        self.wiring = json.loads(WIRING_PATH.read_text(encoding="utf-8"))

    def test_existing_full_sections_unchanged(self) -> None:
        expected_claude = [
            ("PreToolUse", "Bash|mcp__ai-delegator__.*", "python3 {{DS}}/skills/delegation/model-guard.py"),
            ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-secrets.py"),
            ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-prod.py"),
            ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-merge.py"),
            ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-skill-install.py"),
            ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-detach.py"),
            ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-ci-poll.py"),
            ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-live-branch.py"),
            ("PreToolUse", "Bash", "python3 {{DS}}/hooks/writer.py"),
            ("PreToolUse", "Write|Edit|MultiEdit|NotebookEdit|Bash", "python3 {{DS}}/hooks/guard-config.py"),
            ("PreToolUse", "mcp__ai-delegator__delegate_.*|Bash", "python3 {{DS}}/hooks/delegation-log.py pre"),
            ("UserPromptSubmit", None, "python3 {{DS}}/hooks/owner-approve.py"),
            ("SessionStart", "compact", "bash {{DS}}/hooks/post-compact.sh"),
            ("SessionStart", "startup", "python3 {{DS}}/hooks/version-drift.py"),
            ("SessionStart", None, "python3 {{DS}}/hooks/session-tmp.py"),
            ("SessionEnd", None, "python3 {{DS}}/hooks/session-tmp.py"),
            ("PostToolUse", "Bash", "python3 {{DS}}/hooks/retro-reminder.py"),
            ("PostToolUse", "AskUserQuestion", "python3 {{DS}}/hooks/owner-approve.py"),
            ("PostToolUse", "mcp__ai-delegator__delegate_.*|Bash", "python3 {{DS}}/hooks/delegation-log.py"),
            ("PostToolUseFailure", "Bash", "python3 {{DS}}/hooks/delegation-log.py"),
            ("Stop", None, "python3 {{DS}}/hooks/sdlc-judge.py"),
        ]
        expected_codex = [
            ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-merge.py"),
            ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-secrets.py"),
            ("PreToolUse", "Bash|apply_patch|Edit|Write", "python3 {{DS}}/hooks/guard-config.py"),
        ]
        self.assertEqual(_iter_entries(self.wiring["claude"]), expected_claude)
        self.assertEqual(_iter_entries(self.wiring["codex"]), expected_codex)

    def test_minimal_sections_exact_hooks_and_status_messages(self) -> None:
        self.assertEqual(
            _iter_entries(self.wiring["claude-minimal"]),
            [
                ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-merge.py --minimal"),
                ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-secrets.py"),
                ("PreToolUse", "Write|Edit|MultiEdit|NotebookEdit|Bash", "python3 {{DS}}/hooks/guard-config.py"),
            ],
        )
        self.assertEqual(
            _iter_entries(self.wiring["codex-minimal"]),
            [
                ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-merge.py --minimal"),
                ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-secrets.py"),
                ("PreToolUse", "Bash|apply_patch|Edit|Write", "python3 {{DS}}/hooks/guard-config.py"),
            ],
        )
        full_msgs = {
            h["command"]: h.get("statusMessage")
            for gs in self.wiring["claude"].values()
            for g in gs
            for h in g["hooks"]
        }
        for group in self.wiring["claude-minimal"]["PreToolUse"]:
            for h in group["hooks"]:
                base = h["command"].replace(" --minimal", "")
                self.assertEqual(h.get("statusMessage"), full_msgs[base])


class TestInstallMinimal(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="ds-minimal-"))
        self.home = self.tmp / "home"
        self.ds_home = self.tmp / "ds"
        self.claude_dir = self.tmp / "claude"
        self.codex_dir = self.tmp / "codex"
        self.bin_dir = self.tmp / "bin"
        for d in (self.home, self.claude_dir, self.codex_dir, self.bin_dir):
            d.mkdir(parents=True)
        self.mw_state = self.tmp / "mw_installed"
        self.claude_log = self.tmp / "claude_calls.log"
        self.claude_bin = self.bin_dir / "claude"
        _write_exe(
            self.claude_bin,
            f"""#!/usr/bin/env bash
echo "$*" >> "{self.claude_log}"
case "$1 $2 $3" in
  "plugin install manager-watch@dev-skills") touch "{self.mw_state}"; exit 0 ;;
  "plugin uninstall manager-watch@dev-skills") rm -f "{self.mw_state}"; exit 0 ;;
  "plugin list"*)
    echo "dev-skills@dev-skills"
    [ -f "{self.mw_state}" ] && echo "manager-watch@dev-skills"
    exit 0
    ;;
esac
exit 0
""",
        )
        self.codex_bin = self.bin_dir / "codex"
        _write_exe(
            self.codex_bin,
            """#!/usr/bin/env bash
case "$1 $2" in
  "plugin list") echo "dev-skills@dev-skills"; exit 0 ;;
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
            "AGY_BIN": str(self.bin_dir / "nonexistent-agy"),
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

    def run_install(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(INSTALL_SH), *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_prereqs_minimal_omits_gh(self) -> None:
        r = self.run_install("--prereqs", "--profile", "minimal")
        self.assertEqual(r.returncode, 0, r.stderr)
        names = [line.split("\t")[0] for line in r.stdout.splitlines() if line.strip()]
        self.assertNotIn("gh", names)
        self.assertIn("python3", names)

    def test_rejected_flag_combinations(self) -> None:
        for extra in (
            ("--with", "mcp:firecrawl"),
            ("--instructions",),
            ("--delegator-path", str(self.tmp)),
            ("--ci-master-path", str(self.tmp)),
        ):
            r = self.run_install("--yes", "--profile", "minimal", "--dry-run", *extra)
            self.assertEqual(r.returncode, 2, f"{extra}: {r.stdout} {r.stderr}")
            self.assertIn("minimal", r.stderr)

    def test_dry_run_writes_nothing_and_warns_single_provider(self) -> None:
        r = self.run_install("--yes", "--profile", "minimal", "--agents", "claude", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("guard-merge.py --minimal", r.stdout)
        self.assertIn(
            "note: one provider selected: review is single-provider (weaker), not cross-provider; see install.sh --configure",
            r.stdout,
        )
        self.assertFalse(self.ds_home.exists())
        self.assertFalse((self.claude_dir / "settings.json").exists())

    def test_install_minimal_rerun_upgrade_status_and_uninstall(self) -> None:
        r = self.run_install("--yes", "--profile", "minimal", "--agents", "claude,codex")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("single-provider", r.stdout)
        prefix = str(self.ds_home / "current")
        settings = json.loads((self.claude_dir / "settings.json").read_text(encoding="utf-8"))
        hooks = json.loads((self.codex_dir / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(
            _managed_entries(settings, prefix),
            [
                ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-merge.py --minimal"),
                ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-secrets.py"),
                ("PreToolUse", "Write|Edit|MultiEdit|NotebookEdit|Bash", "python3 {{DS}}/hooks/guard-config.py"),
            ],
        )
        self.assertEqual(
            _managed_entries(hooks, prefix),
            [
                ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-merge.py --minimal"),
                ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-secrets.py"),
                ("PreToolUse", "Bash|apply_patch|Edit|Write", "python3 {{DS}}/hooks/guard-config.py"),
            ],
        )
        # First install of minimal does not touch manager-watch or instruction files
        self.assertFalse((self.claude_dir / "CLAUDE.md").exists())
        self.assertFalse((self.codex_dir / "AGENTS.md").exists())
        log_text = self.claude_log.read_text(encoding="utf-8") if self.claude_log.exists() else ""
        self.assertNotIn("manager-watch", log_text)

        # Plain rerun without --profile stays minimal
        r2 = self.run_install("--yes", "--agents", "claude,codex")
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(json.loads((self.ds_home / "install.json").read_text())["profile"], "minimal")
        settings2 = json.loads((self.claude_dir / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(len(_managed_entries(settings2, prefix)), 3)

        # --upgrade without --profile stays minimal (already up to date)
        r3 = self.run_install("--yes", "--upgrade")
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertIn("already up to date", r3.stdout)
        self.assertEqual(json.loads((self.ds_home / "install.json").read_text())["profile"], "minimal")

        # --status shows profile minimal
        rs = self.run_install("--status")
        self.assertEqual(rs.returncode, 0, rs.stderr)
        self.assertIn("profile minimal", rs.stdout)

        # --uninstall removes managed hooks and install.json
        ru = self.run_install("--yes", "--uninstall")
        self.assertEqual(ru.returncode, 0, ru.stderr)
        self.assertFalse((self.ds_home / "install.json").exists())
        self.assertFalse((self.claude_dir / "settings.json").exists())
        self.assertFalse((self.codex_dir / "hooks.json").exists())

    def test_switch_public_to_minimal_and_back(self) -> None:
        # Install public with user's own hooks in PreToolUse and Stop
        user_pre = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo user-pre"}]}
        user_stop = {"hooks": [{"type": "command", "command": "echo user-stop"}]}
        (self.claude_dir / "settings.json").write_text(
            json.dumps({"hooks": {"PreToolUse": [user_pre], "Stop": [user_stop]}}),
            encoding="utf-8",
        )
        r = self.run_install("--yes", "--profile", "public", "--agents", "claude,codex")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.mw_state.exists())
        self.assertIn("dev-skills:begin", (self.claude_dir / "CLAUDE.md").read_text(encoding="utf-8"))
        self.assertIn("dev-skills:begin", (self.codex_dir / "AGENTS.md").read_text(encoding="utf-8"))

        # Switching without a previously installed agent must fail naming it
        r_omit = self.run_install("--yes", "--profile", "minimal", "--agents", "claude")
        self.assertEqual(r_omit.returncode, 2)
        self.assertIn("codex", r_omit.stderr)

        # Dry-run switch prints would: lines for manager-watch and blocks
        r_dry = self.run_install("--yes", "--profile", "minimal", "--dry-run")
        self.assertEqual(r_dry.returncode, 0, r_dry.stderr)
        self.assertIn("would: uninstall manager-watch@dev-skills", r_dry.stdout)
        self.assertIn(f"--- {self.claude_dir / 'CLAUDE.md'} (before)", r_dry.stdout)
        self.assertIn(f"--- {self.codex_dir / 'AGENTS.md'} (before)", r_dry.stdout)
        # Dry-run did not remove manager-watch
        self.assertTrue(self.mw_state.exists())

        # Inside an agent session, switching public -> minimal is refused before the scan gate
        settings_before = (self.claude_dir / "settings.json").read_text(encoding="utf-8")
        agent_env = {**self.env, "DS_AGENT_SESSION": "1"}
        r_agent_dry = subprocess.run(
            ["bash", str(INSTALL_SH), "--yes", "--profile", "minimal", "--dry-run"],
            env=agent_env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(r_agent_dry.returncode, 0, r_agent_dry.stderr)
        self.assertIn("note: inside an agent session a real run would stop here", r_agent_dry.stdout)
        self.assertIn("removes guards", r_agent_dry.stdout)
        for extra in (("--profile", "minimal"), ("--upgrade", "--profile", "minimal")):
            r_agent = subprocess.run(
                ["bash", str(INSTALL_SH), "--yes", *extra],
                env=agent_env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(r_agent.returncode, 1, f"{extra}: {r_agent.stdout} {r_agent.stderr}")
            self.assertIn("removes guards", r_agent.stderr)
            self.assertIn("plain terminal", r_agent.stderr)
            self.assertNotIn("scan gate", r_agent.stderr)
            self.assertEqual((self.claude_dir / "settings.json").read_text(encoding="utf-8"), settings_before)
            self.assertEqual(json.loads((self.ds_home / "install.json").read_text())["profile"], "public")
            self.assertTrue(self.mw_state.exists())

        # Switch using --upgrade with same version and explicit --profile minimal
        r_min = self.run_install("--yes", "--upgrade", "--profile", "minimal")
        self.assertEqual(r_min.returncode, 0, r_min.stderr)
        self.assertFalse(self.mw_state.exists())
        self.assertNotIn("dev-skills:begin", (self.claude_dir / "CLAUDE.md").read_text(encoding="utf-8"))
        self.assertNotIn("dev-skills:begin", (self.codex_dir / "AGENTS.md").read_text(encoding="utf-8"))

        prefix = str(self.ds_home / "current")
        s_min = json.loads((self.claude_dir / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(
            _managed_entries(s_min, prefix),
            [
                ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-merge.py --minimal"),
                ("PreToolUse", "Bash", "python3 {{DS}}/hooks/guard-secrets.py"),
                ("PreToolUse", "Write|Edit|MultiEdit|NotebookEdit|Bash", "python3 {{DS}}/hooks/guard-config.py"),
            ],
        )
        # User's own hooks stay untouched
        self.assertIn(user_pre, s_min["hooks"]["PreToolUse"])
        self.assertEqual(s_min["hooks"]["Stop"], [user_stop])

        # Switch back minimal -> public via --upgrade with explicit --profile
        r_pub = self.run_install("--yes", "--upgrade", "--profile", "public")
        self.assertEqual(r_pub.returncode, 0, r_pub.stderr)
        self.assertEqual(json.loads((self.ds_home / "install.json").read_text())["profile"], "public")
        s_pub = json.loads((self.claude_dir / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(len(_managed_entries(s_pub, prefix)), 21)
        h_pub = json.loads((self.codex_dir / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(len(_managed_entries(h_pub, prefix)), 3)
        self.assertTrue(all("--minimal" not in cmd for _, _, cmd in _managed_entries(h_pub, prefix)))
        self.assertTrue(self.mw_state.exists())


class TestGuardMergeMinimal(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="ds-gm-min-"))
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self.state_home = self.tmp / "state"
        self.records_path = self.state_home / "model-guard" / "stage-records.json"
        self.records_path.parent.mkdir(parents=True)
        self.cfg_dir = self.tmp / "cfg"
        self.cfg_dir.mkdir()
        self.proj_file = self.tmp / "projects.json"
        self.proj_file.write_text(
            json.dumps({"relrepo": {"release_base": "main"}}),
            encoding="utf-8",
        )
        self.cfg_file = self.cfg_dir / "config.json"
        self.cfg_file.write_text(
            json.dumps({"projects_file": str(self.proj_file)}),
            encoding="utf-8",
        )
        self.pr_json = self.tmp / "pr.json"
        self.fake_gh = self.bin_dir / "gh"
        _write_exe(
            self.fake_gh,
            f"""#!/usr/bin/env python3
import sys
if sys.argv[1:3] == ["pr", "view"]:
    print(open({str(self.pr_json)!r}).read())
    sys.exit(0)
sys.exit(1)
""",
        )
        self.env = {
            **os.environ,
            "PATH": f"{self.bin_dir}:{os.environ['PATH']}",
            "XDG_STATE_HOME": str(self.state_home),
            "DEV_SKILLS_TEST_MODE": "1",
            "DEV_SKILLS_CONFIG": str(self.cfg_file),
        }

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _set_pr(self, repo: str = "demo", base: str = "main", head: str = "feat/x") -> None:
        self.pr_json.write_text(
            json.dumps(
                {
                    "url": f"https://github.com/org/{repo}/pull/7",
                    "state": "OPEN",
                    "isDraft": False,
                    "baseRefName": base,
                    "headRefName": head,
                    "headRefOid": SHA,
                    "statusCheckRollup": [{"name": "ci", "conclusion": "SUCCESS"}],
                    "additions": 10,
                    "deletions": 2,
                }
            ),
            encoding="utf-8",
        )

    def _run_guard(self, *flags: str) -> subprocess.CompletedProcess[str]:
        payload = json.dumps({"tool_input": {"command": f"gh pr merge 7 --squash --match-head-commit {SHA}"}})
        return subprocess.run(
            [sys.executable, str(GUARD_MERGE), *flags],
            input=payload,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_minimal_blocks_without_review_passes_with_review(self) -> None:
        self._set_pr()
        self.records_path.write_text("{}", encoding="utf-8")
        r = self._run_guard("--minimal")
        self.assertEqual(r.returncode, 2)
        self.assertIn("review", r.stderr)

        self.records_path.write_text(
            json.dumps({f"demo#{SHA}": {"review": {"by": "codex", "writer": ["claude"]}}}),
            encoding="utf-8",
        )
        r_ok = self._run_guard("--minimal")
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr)

        # Without --minimal, QA is still required
        r_full = self._run_guard()
        self.assertEqual(r_full.returncode, 2)
        self.assertIn("qa", r_full.stderr)

    def test_minimal_refuses_waived_review_and_release_pr(self) -> None:
        self._set_pr()
        self.records_path.write_text(
            json.dumps({f"demo#{SHA}": {"review": {"waived": True}}}),
            encoding="utf-8",
        )
        r_waived = self._run_guard("--minimal")
        self.assertEqual(r_waived.returncode, 2)
        self.assertIn("minimal cannot record owner approval", r_waived.stderr)

        self._set_pr(repo="relrepo", base="main", head="develop")
        self.records_path.write_text(
            json.dumps({f"relrepo#{SHA}": {"review": {"by": "codex", "writer": ["claude"]}}}),
            encoding="utf-8",
        )
        r_rel = self._run_guard("--minimal")
        self.assertEqual(r_rel.returncode, 2)
        self.assertIn("minimal cannot record owner approval", r_rel.stderr)


class TestStageRecordMinimal(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="ds-sr-min-"))
        self.ds_home = self.tmp / "ds"
        self.hooks_dir = self.ds_home / "v1.0.0" / "hooks"
        self.hooks_dir.mkdir(parents=True)
        for p in (REPO_ROOT / "hooks").glob("*.py"):
            shutil.copy2(p, self.hooks_dir / p.name)
        ref_dir = self.ds_home / "v1.0.0" / "reference"
        ref_dir.mkdir(parents=True)
        shutil.copy2(REPO_ROOT / "reference" / "projects.json", ref_dir / "projects.json")
        self.state_home = self.tmp / "state"
        self.state_home.mkdir()
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self.pr_json = self.tmp / "pr.json"
        self.pr_json.write_text(
            json.dumps(
                {
                    "url": "https://github.com/org/demo/pull/9",
                    "state": "OPEN",
                    "isDraft": False,
                    "baseRefName": "main",
                    "headRefName": "feat/m",
                    "headRefOid": SHA,
                    "title": "Test",
                    "mergeCommit": None,
                    "statusCheckRollup": [{"name": "ci", "conclusion": "SUCCESS"}],
                    "additions": 5,
                    "deletions": 1,
                }
            ),
            encoding="utf-8",
        )
        _write_exe(
            self.bin_dir / "gh",
            f"""#!/usr/bin/env python3
import sys
if sys.argv[1:3] == ["pr", "view"]:
    print(open({str(self.pr_json)!r}).read())
    sys.exit(0)
sys.exit(1)
""",
        )
        self.ev = self.tmp / "ev.txt"
        self.ev.write_text("all good\nPASS\n", encoding="utf-8")
        self.env = {
            **os.environ,
            "PATH": f"{self.bin_dir}:{os.environ['PATH']}",
            "XDG_STATE_HOME": str(self.state_home),
            "DEV_SKILLS_TEST_MODE": "1",
            "DEV_SKILLS_CONFIG": str(self.tmp / "cfg.json"),
        }

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_sr(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.hooks_dir / "stage-record.py"), *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_minimal_install_json_skips_qa_and_writer_proof(self) -> None:
        (self.ds_home / "install.json").write_text(
            json.dumps({"profile": "minimal"}),
            encoding="utf-8",
        )
        r = self._run_sr("record", "review", "9", "--sha", SHA, "--writer", "claude", "--by", "codex", "--evidence", str(self.ev))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rs = self._run_sr("status", "9")
        self.assertEqual(rs.returncode, 0, rs.stdout + rs.stderr)
        self.assertIn("review recorded", rs.stdout)
        self.assertNotIn("qa", rs.stdout.lower().split("lane")[1])

    def test_non_minimal_install_json_keeps_qa_and_writer_proof(self) -> None:
        (self.ds_home / "install.json").write_text(
            json.dumps({"profile": "core"}),
            encoding="utf-8",
        )
        r = self._run_sr("record", "review", "9", "--sha", SHA, "--writer", "claude", "--by", "codex", "--evidence", str(self.ev))
        # Without minimal, writer.merge_check runs and requires a writer reason for claude
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
