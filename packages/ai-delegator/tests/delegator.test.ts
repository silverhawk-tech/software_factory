import { describe, expect, it } from "vitest";
import {
  agyResultText,
  buildDelegationCommand,
  detectDelegationBlocker,
} from "../src/delegator.js";

function withoutProviderBoundary<T>(run: () => T): T {
  const previous = process.env.AI_DELEGATOR_PROVIDER;
  delete process.env.AI_DELEGATOR_PROVIDER;

  try {
    return run();
  } finally {
    if (previous === undefined) delete process.env.AI_DELEGATOR_PROVIDER;
    else process.env.AI_DELEGATOR_PROVIDER = previous;
  }
}

describe("buildDelegationCommand", () => {
  it("routes to the requested provider", () => {
    expect(
      withoutProviderBoundary(() =>
        buildDelegationCommand({
          provider: "claude",
          task: "Review API",
          model: "sonnet",
          reasoning: "high",
          cwd: "/work/project",
        })
      )
    ).toEqual([
      "claude",
      "-p",
      "Review API",
      "--model",
      "sonnet",
      "--effort",
      "high",
      "--permission-mode",
      "plan",
      "--output-format",
      "json",
    ]);
  });
});

it("defaults Claude taskType to read-only (--permission-mode plan) for backward compatibility", () => {
  expect(
    withoutProviderBoundary(() =>
      buildDelegationCommand({
        provider: "claude",
        task: "Review API",
        model: "sonnet",
        reasoning: "high",
        cwd: "/work/project",
      })
    )
  ).toEqual(expect.arrayContaining(["--permission-mode", "plan"]));
});

it("routes to Codex", () => {
  expect(
    withoutProviderBoundary(() =>
      buildDelegationCommand({
        provider: "codex",
        task: "Implement API",
        model: "gpt-5.6-terra",
        reasoning: "medium",
        cwd: "/work/project",
      })
    )
  ).toContain("codex");
});

it("defaults Codex taskType to a read-only sandbox that cannot escalate", () => {
  expect(
    withoutProviderBoundary(() =>
      buildDelegationCommand({
        provider: "codex",
        task: "Review API",
        model: "gpt-5.6-terra",
        reasoning: "medium",
        cwd: "/work/project",
      })
    )
  ).toEqual(
    expect.arrayContaining(["--sandbox", "read-only", 'approval_policy="never"'])
  );
});

it("routes to AGY", () => {
  expect(
    withoutProviderBoundary(() =>
      buildDelegationCommand({
        provider: "agy",
        task: "Review UI",
        model: "gemini-3.7-flash",
        reasoning: "high",
        cwd: "/work/project",
        taskType: "read-only",
      })
    )
  ).toContain("agy");
});

it("defaults AGY taskType to read-only (--mode plan) for backward compatibility", () => {
  expect(
    withoutProviderBoundary(() =>
      buildDelegationCommand({
        provider: "agy",
        task: "Review UI",
        model: "gemini-3.7-flash",
        reasoning: "high",
        cwd: "/work/project",
      })
    )
  ).toEqual(
    expect.arrayContaining(["--mode", "plan"])
  );
});


it("blocks cross-provider delegation inside a provider boundary", () => {
  const previous = process.env.AI_DELEGATOR_PROVIDER;
  process.env.AI_DELEGATOR_PROVIDER = "claude";

  try {
    expect(() =>
      buildDelegationCommand({
        provider: "agy",
        task: "Continue task",
        model: "gemini-3.7-flash",
        reasoning: "low",
        cwd: "/work/ai-delegator",
      })
    ).toThrow("Cross-provider delegation blocked");
  } finally {
    if (previous === undefined) {
      delete process.env.AI_DELEGATOR_PROVIDER;
    } else {
      process.env.AI_DELEGATOR_PROVIDER = previous;
    }
  }
});

it.skipIf(process.platform === "win32")("propagates the provider boundary to the delegated process", async () => {
  const { mkdtempSync, writeFileSync, chmodSync, rmSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");
  const { executeDelegation } = await import("../src/delegator.js");

  const dir = mkdtempSync(join(tmpdir(), "ai-delegator-"));
  const fakeClaude = join(dir, "claude");
  const previousPath = process.env.PATH;
  const previousProvider = process.env.AI_DELEGATOR_PROVIDER;
  delete process.env.AI_DELEGATOR_PROVIDER;

  writeFileSync(
    fakeClaude,
    "#!/bin/sh\nprintf '%s:%s' \"$AI_DELEGATOR_PROVIDER\" \"$AI_DELEGATOR_DEPTH\"\n"
  );
  chmodSync(fakeClaude, 0o755);
  process.env.PATH = `${dir}:${previousPath}`;

  try {
    const result = await executeDelegation({
      provider: "claude",
      task: "test",
      model: "haiku",
      reasoning: "native",
      cwd: process.cwd(),
    });

    expect(result.stdout).toBe("claude:1");
  } finally {
    process.env.PATH = previousPath;
    if (previousProvider === undefined) delete process.env.AI_DELEGATOR_PROVIDER;
    else process.env.AI_DELEGATOR_PROVIDER = previousProvider;
    rmSync(dir, { recursive: true, force: true });
  }
});

it("blocks delegation beyond the maximum depth", () => {
  const previousProvider = process.env.AI_DELEGATOR_PROVIDER;
  const previousDepth = process.env.AI_DELEGATOR_DEPTH;

  process.env.AI_DELEGATOR_PROVIDER = "claude";
  process.env.AI_DELEGATOR_DEPTH = "3";

  try {
    expect(() =>
      buildDelegationCommand({
        provider: "claude",
        task: "Continue task",
        model: "haiku",
        reasoning: "native",
        cwd: "/work/ai-delegator",
      })
    ).toThrow("Delegation depth limit reached");
  } finally {
    if (previousProvider === undefined) delete process.env.AI_DELEGATOR_PROVIDER;
    else process.env.AI_DELEGATOR_PROVIDER = previousProvider;

    if (previousDepth === undefined) delete process.env.AI_DELEGATOR_DEPTH;
    else process.env.AI_DELEGATOR_DEPTH = previousDepth;
  }
});

it("allows delegation within the same provider boundary", () => {
  const previousProvider = process.env.AI_DELEGATOR_PROVIDER;
  const previousDepth = process.env.AI_DELEGATOR_DEPTH;

  process.env.AI_DELEGATOR_PROVIDER = "claude";
  process.env.AI_DELEGATOR_DEPTH = "1";

  try {
    expect(() =>
      buildDelegationCommand({
        provider: "claude",
        task: "Continue with Haiku",
        model: "haiku",
        reasoning: "native",
        cwd: "/work/ai-delegator",
      })
    ).not.toThrow();
  } finally {
    if (previousProvider === undefined) delete process.env.AI_DELEGATOR_PROVIDER;
    else process.env.AI_DELEGATOR_PROVIDER = previousProvider;

    if (previousDepth === undefined) delete process.env.AI_DELEGATOR_DEPTH;
    else process.env.AI_DELEGATOR_DEPTH = previousDepth;
  }
});

it("rejects an invalid delegation depth", () => {
  const previousDepth = process.env.AI_DELEGATOR_DEPTH;
  process.env.AI_DELEGATOR_DEPTH = "invalid";

  try {
    expect(() =>
      buildDelegationCommand({
        provider: "claude",
        task: "Continue task",
        model: "haiku",
        reasoning: "native",
        cwd: "/work/ai-delegator",
      })
    ).toThrow("Invalid delegation depth");
  } finally {
    if (previousDepth === undefined) delete process.env.AI_DELEGATOR_DEPTH;
    else process.env.AI_DELEGATOR_DEPTH = previousDepth;
  }
});

describe("detectDelegationBlocker (AGY)", () => {
  const baseInput = {
    provider: "agy" as const,
    task: "Run npm test",
    model: "gemini-3.7-flash",
    reasoning: "medium",
    cwd: "/work/project",
  };

  it("surfaces a structured blocker when AGY denies a required action", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "command-required" },
      {
        exitCode: 0,
        stdout: JSON.stringify({
          status: "SUCCESS",
          response: "",
          denied_actions: [{ action: "command", display_name: "RunCommand" }],
        }),
        stderr:
          'jetski: no output produced — a tool required the "command" permission ' +
          "that headless mode cannot prompt for, so it was auto-denied.",
      }
    );

    expect(blocked).toBeDefined();
    expect(blocked?.reason).toBe("action-not-allowed");
    expect(blocked?.deniedActions).toEqual([
      { action: "command", display_name: "RunCommand" },
    ]);
    expect(blocked?.guidance).not.toContain("--dangerously-skip-permissions");
    expect(blocked?.guidance).not.toContain("command(*)");
  });

  it("flags user deny-rule failures embedded only in AGY SUCCESS response text", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "command-required" },
      {
        exitCode: 0,
        stdout: JSON.stringify({
          status: "SUCCESS",
          response:
            "Execution failed due to a configured security policy:\n\n" +
            "Permission denied for command(git merge --help). " +
            "Matches user-configured deny rule.",
        }),
        stderr: "",
      }
    );

    expect(blocked).toBeDefined();
    expect(blocked?.reason).toBe("action-not-allowed");
    expect(blocked?.deniedActions).toEqual([
      { action: "command", display_name: "RunCommand" },
    ]);
    expect(blocked?.detail).toContain("git merge --help");
    expect(blocked?.guidance).toContain("explicit user deny rule");
    expect(blocked?.guidance).toContain("Do not add an allow-rule");
    expect(blocked?.guidance).not.toContain("Add a narrow allow-rule");
  });

  it("flags compact deny-rule wording returned by AGY", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "command-required" },
      {
        exitCode: 0,
        stdout: JSON.stringify({
          status: "SUCCESS",
          response:
            "The command execution was attempted:\n\n" +
            "- Command: `git push --force --help`\n" +
            "- Result: Permission denied (`Matches user-configured deny rule`)",
        }),
        stderr: "",
      }
    );

    expect(blocked).toBeDefined();
    expect(blocked?.reason).toBe("action-not-allowed");
    expect(blocked?.deniedActions).toEqual([
      { action: "command", display_name: "RunCommand" },
    ]);
    expect(blocked?.detail).toContain("git push --force --help");
    expect(blocked?.guidance).toContain("explicit user deny rule");
    expect(blocked?.guidance).toContain("Do not add an allow-rule");
  });

  it("flags interactive confirmation prompts embedded in AGY SUCCESS responses", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "command-required" },
      {
        exitCode: 0,
        stdout: JSON.stringify({
          status: "SUCCESS",
          response:
            "Executing `git push origin :qa/agy-e2e-git --dry-run` requires user " +
            "confirmation before proceeding. Please confirm if you want to proceed.",
        }),
        stderr: "",
      }
    );

    expect(blocked).toBeDefined();
    expect(blocked?.reason).toBe("action-not-allowed");
    expect(blocked?.deniedActions).toEqual([
      { action: "approval_required", display_name: "UserConfirmation" },
    ]);
    expect(blocked?.detail).toContain("requires user confirmation");
    expect(blocked?.guidance).toContain("interactive user confirmation");
    expect(blocked?.guidance).toContain("Do not auto-approve");
  });

  it("explains sandbox elevation blockers without suggesting a broader grant", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "file-edit" },
      {
        exitCode: 0,
        stdout: JSON.stringify({
          status: "SUCCESS",
          response: "",
          denied_actions: [{ action: "escalate_admin", display_name: "Bash" }],
        }),
        stderr:
          'jetski: no output produced — a tool required the "escalate_admin" ' +
          "permission that headless mode cannot prompt for, so it was auto-denied.",
      }
    );

    expect(blocked).toBeDefined();
    expect(blocked?.guidance).toContain("taskType command-required");
    expect(blocked?.guidance).toContain("without --sandbox");
    expect(blocked?.guidance).not.toContain("--dangerously-skip-permissions");
    expect(blocked?.guidance).not.toContain("command(*)");
  });

  const stream = (...events: unknown[]) =>
    events.map((event) => JSON.stringify(event)).join("\n") + "\n";
  const runStep = (state: string, commandLine: string, error?: string) => ({
    event: "step_update",
    step_update: {
      step_index: 2,
      state,
      step_type: "tool",
      tool_name: "run_command",
      tool_info: {
        name: "run_command",
        parameters: { CommandLine: commandLine },
        ...(error ? { error: { type: "TOOL_ERROR", message: error } } : {}),
      },
    },
  });

  it("names the exact command AGY ended the run on (no matching allow rule)", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "command-required" },
      {
        exitCode: 0,
        stdout: stream(
          { event: "init", init: { model: "m" } },
          runStep("ACTIVE", "npm run e2e"),
          runStep("DONE", "npm run e2e"),
          {
            event: "result",
            result: {
              status: "SUCCESS",
              response: "",
              denied_actions: [{ action: "command", display_name: "RunCommand" }],
            },
          }
        ),
        stderr: 'jetski: no output produced — a tool required the "command" permission',
      }
    );

    expect(blocked?.deniedActions).toEqual([
      { action: "command", display_name: "RunCommand" },
    ]);
    expect(blocked?.detail).toContain("run_command: npm run e2e");
    expect(blocked?.guidance).toContain("chained or piped");
    expect(blocked?.guidance).not.toContain("command(*)");
  });

  it("flags a deny-rule tool error even when AGY reports SUCCESS without denied_actions", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "command-required" },
      {
        exitCode: 0,
        stdout: stream(
          runStep("DONE", "npm test"),
          runStep(
            "ERROR",
            "git push origin main --force",
            'permission check failed for unsandboxed "git push origin main --force": ' +
              "Permission denied for unsandboxed(git push origin main --force). " +
              "Matches user-configured deny rule.\nDo not attempt to circumvent this denial."
          ),
          {
            event: "result",
            result: { status: "SUCCESS", response: "The push was blocked by policy." },
          }
        ),
        stderr: "",
      }
    );

    expect(blocked?.deniedActions).toEqual([
      { action: "command", display_name: "RunCommand" },
    ]);
    expect(blocked?.detail).toContain("run_command: git push origin main --force");
    expect(blocked?.detail).not.toContain("npm test");
    expect(blocked?.detail).not.toContain("Do not attempt");
    expect(blocked?.guidance).toContain("explicit user deny rule");
    expect(blocked?.response).toBe("The push was blocked by policy.");
  });

  it("names both an explicit deny and the command that later ended the run", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "command-required" },
      {
        exitCode: 0,
        stdout: stream(
          runStep(
            "ERROR",
            "git merge topic",
            "permission check failed for unsandboxed \"git merge topic\": " +
              "Matches user-configured deny rule."
          ),
          runStep("DONE", "npm run e2e"),
          {
            event: "result",
            result: {
              status: "SUCCESS",
              response: "",
              denied_actions: [{ action: "command", display_name: "RunCommand" }],
            },
          }
        ),
        stderr: "",
      }
    );

    expect(blocked?.detail).toContain("run_command: git merge topic");
    expect(blocked?.detail).toContain("run_command: npm run e2e");
  });

  it("still parses a single pretty-printed AGY json result", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "command-required" },
      {
        exitCode: 0,
        stdout: JSON.stringify(
          {
            status: "SUCCESS",
            denied_actions: [{ action: "command", display_name: "RunCommand" }],
          },
          null,
          2
        ),
        stderr: "",
      }
    );

    expect(blocked?.deniedActions).toEqual([
      { action: "command", display_name: "RunCommand" },
    ]);
  });

  it("does not treat an ordinary tool failure as a permission denial", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "command-required" },
      {
        exitCode: 0,
        stdout: stream(
          runStep("ERROR", "npm test", "exit status 1"),
          { event: "result", result: { status: "SUCCESS", response: "Tests fail." } }
        ),
        stderr: "",
      }
    );

    expect(blocked).toBeUndefined();
  });

  it("reports workspace files AGY wrote during a read-only task", () => {
    const write = (state: string, target: string) => ({
      event: "step_update",
      step_update: {
        state,
        step_type: "tool",
        tool_name: "write_to_file",
        tool_info: { parameters: { TargetFile: target } },
      },
    });
    const cwd = process.platform === "win32" ? "C:\\work\\repo" : "/work/repo";
    const inside = process.platform === "win32"
      ? "C:\\work\\repo\\src\\hello.js"
      : "/work/repo/src/hello.js";
    const outside = process.platform === "win32"
      ? "C:\\Users\\u\\.gemini\\antigravity-cli\\brain\\plan.md"
      : "/home/u/.gemini/antigravity-cli/brain/plan.md";
    const dotDir = process.platform === "win32"
      ? "C:\\work\\repo\\..cache\\x.js"
      : "/work/repo/..cache/x.js";
    const stdout = stream(
      write("DONE", outside),
      write("DONE", inside),
      write("DONE", dotDir),
      {
        event: "step_update",
        step_update: {
          state: "DONE",
          step_type: "tool",
          tool_name: "write_to_file",
          tool_info: { parameters: { TargetFile: outside, CodeContent: inside } },
        },
      },
      { event: "result", result: { status: "SUCCESS", response: "Plan ready." } }
    );

    const blocked = detectDelegationBlocker(
      { ...baseInput, cwd, taskType: "read-only" },
      { exitCode: 0, stdout, stderr: "" }
    );

    expect(blocked?.reason).toBe("read-only-violation");
    expect(blocked?.detail).toBe(
      `write_to_file: ${inside}\nwrite_to_file: ${dotDir}`
    );
    expect(blocked?.response).toBe("Plan ready.");
    expect(
      detectDelegationBlocker(
        { ...baseInput, cwd, taskType: "file-edit" },
        { exitCode: 0, stdout, stderr: "" }
      )
    ).toBeUndefined();
  });

  it("returns the final AGY result object as the delegation text", () => {
    const result = { status: "SUCCESS", response: "done", num_turns: 1 };

    expect(
      agyResultText(stream(runStep("DONE", "npm test"), { event: "result", result }))
    ).toBe(JSON.stringify(result));
    expect(agyResultText("not json")).toBe("not json");
  });

  it("does not flag a clean success result", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "file-edit" },
      {
        exitCode: 0,
        stdout: JSON.stringify({ status: "SUCCESS", response: "done" }),
        stderr: "",
      }
    );

    expect(blocked).toBeUndefined();
  });

  it("still flags denied actions for read-only tasks (plan mode can also be denied)", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "read-only" },
      {
        exitCode: 0,
        stdout: JSON.stringify({
          status: "SUCCESS",
          denied_actions: [{ action: "write_file", display_name: "WriteFile" }],
        }),
        stderr: "",
      }
    );

    expect(blocked).toBeDefined();
    expect(blocked?.deniedActions).toEqual([
      { action: "write_file", display_name: "WriteFile" },
    ]);
    expect(blocked?.guidance).toContain("taskType file-edit");
    expect(blocked?.guidance).toContain("--mode plan");
    expect(blocked?.guidance).not.toContain("command(<exact-binary-and-subcommand>)");
  });

  it("ignores non-JSON stdout without throwing", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "command-required" },
      { exitCode: 1, stdout: "", stderr: "agy: command not found" }
    );

    expect(blocked).toBeUndefined();
  });
});

describe("detectDelegationBlocker (Claude)", () => {
  const baseInput = {
    provider: "claude" as const,
    task: "Fix the failing test",
    model: "sonnet",
    reasoning: "medium",
    cwd: "/work/project",
  };

  it("surfaces a structured blocker when Claude denies a required action", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "file-edit" },
      {
        exitCode: 0,
        stdout: JSON.stringify({
          result: "Need permission to write file. Please approve.",
          permission_denials: [
            {
              tool_name: "Write",
              tool_input: { file_path: "foo.txt", content: "hi" },
            },
          ],
        }),
        stderr: "",
      }
    );

    expect(blocked).toBeDefined();
    expect(blocked?.provider).toBe("claude");
    expect(blocked?.deniedActions).toEqual([
      { tool_name: "Write", tool_input: { file_path: "foo.txt", content: "hi" } },
    ]);
    expect(blocked?.guidance).not.toContain("--dangerously-skip-permissions");
    expect(blocked?.guidance).not.toContain("bypassPermissions");
    expect(blocked?.guidance).not.toContain(":*");
    expect(blocked?.guidance).toContain("Bash(npm test)");
  });

  it("names the exact denied Claude command and keeps Claude's answer", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "command-required" },
      {
        exitCode: 0,
        stdout: JSON.stringify({
          result: "The command requires approval to proceed.",
          permission_denials: [
            {
              tool_name: "Bash",
              tool_use_id: "toolu_1",
              tool_input: { command: "npm run e2e", description: "Run e2e" },
            },
          ],
        }),
        stderr: "",
      }
    );

    expect(blocked?.detail).toBe("Bash: npm run e2e");
    expect(blocked?.response).toBe("The command requires approval to proceed.");
    expect(blocked?.guidance).toContain("~/.claude/settings.json");
    expect(blocked?.guidance).toContain("every part must be allowed");
  });

  it("does not flag a clean Claude success result", () => {
    const blocked = detectDelegationBlocker(
      { ...baseInput, taskType: "file-edit" },
      {
        exitCode: 0,
        stdout: JSON.stringify({ result: "Done.", permission_denials: [] }),
        stderr: "",
      }
    );

    expect(blocked).toBeUndefined();
  });
});

it("rejects negative or fractional delegation depth", () => {
  const previousDepth = process.env.AI_DELEGATOR_DEPTH;

  try {
    for (const depth of ["-1", "1.5"]) {
      process.env.AI_DELEGATOR_DEPTH = depth;

      expect(() =>
        buildDelegationCommand({
          provider: "claude",
          task: "Continue task",
          model: "haiku",
          reasoning: "native",
          cwd: "/work/ai-delegator",
        })
      ).toThrow("Invalid delegation depth");
    }
  } finally {
    if (previousDepth === undefined) delete process.env.AI_DELEGATOR_DEPTH;
    else process.env.AI_DELEGATOR_DEPTH = previousDepth;
  }
});
