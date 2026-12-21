#!/usr/bin/env python3
"""Tests for hooks/codex-hooks.json wiring with guard-merge and guard-secrets."""

import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json
import shlex
import subprocess
import sys
from pathlib import Path

PLACEHOLDER = "{{DS}}/hooks/"


def run_hook(cmd: str, shell_command: str) -> subprocess.CompletedProcess[str]:
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "cwd": "/tmp",
        "tool_input": {"command": shell_command},
    }
    return subprocess.run(
        shlex.split(cmd),
        input=json.dumps(payload),
        text=True,
        capture_output=True,
    )


def main() -> int:
    hooks_dir = Path(__file__).resolve().parent
    config_path = hooks_dir / "codex-hooks.json"
    data = json.loads(config_path.read_text(encoding="utf-8"))

    pre_tool_use = data.get("hooks", {}).get("PreToolUse", [])
    bash_commands: list[str] = []
    for entry in pre_tool_use:
        if entry.get("matcher") == "Bash":
            for hook in entry.get("hooks", []):
                if hook.get("type") == "command" and isinstance(hook.get("command"), str):
                    bash_commands.append(hook["command"])

    failures = 0

    has_merge = any("guard-merge.py" in cmd for cmd in bash_commands)
    has_secrets = any("guard-secrets.py" in cmd for cmd in bash_commands)
    if has_merge and has_secrets:
        print("PASS: codex-hooks.json contains guard-merge.py and guard-secrets.py under PreToolUse Bash")
    else:
        print(
            f"FAIL: codex-hooks.json missing expected hooks under PreToolUse Bash "
            f"(guard-merge={has_merge}, guard-secrets={has_secrets})"
        )
        failures += 1

    local_prefix = str(hooks_dir) + "/"
    for cmd in bash_commands:
        local_cmd = cmd.replace(PLACEHOLDER, local_prefix)
        if "guard-secrets.py" in local_cmd:
            cases = [
                ("guard-secrets blocks printenv", "printenv", 2, True),
                ("guard-secrets allows ls -la", "ls -la", 0, False),
            ]
        elif "guard-merge.py" in local_cmd:
            cases = [
                ("guard-merge blocks gh pr merge 1 --admin", "gh pr merge 1 --admin", 2, False),
                ("guard-merge allows ls -la", "ls -la", 0, False),
            ]
        else:
            continue

        for name, shell_command, expected_rc, need_stderr in cases:
            res = run_hook(local_cmd, shell_command)
            ok = res.returncode == expected_rc and (not need_stderr or bool(res.stderr.strip()))
            if ok:
                print(f"PASS: {name}")
            else:
                print(
                    f"FAIL: {name} (expected exit {expected_rc}, got {res.returncode}, "
                    f"stderr={res.stderr.strip()!r})"
                )
                failures += 1

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
