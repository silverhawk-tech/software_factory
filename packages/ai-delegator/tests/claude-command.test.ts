import { describe, expect, it } from "vitest";
import {
  buildClaudeCommand,
  CLAUDE_COMMAND_ALLOWED_TOOLS,
} from "../src/providers/claude.js";

describe("buildClaudeCommand", () => {
  it("builds Claude headless command with model, reasoning, and read-only plan mode", () => {
    expect(
      buildClaudeCommand({
        task: "Review the backend",
        model: "sonnet",
        reasoning: "high",
        cwd: "/work/project",
        taskType: "read-only",
      })
    ).toEqual([
      "claude",
      "-p",
      "Review the backend",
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

  it("uses acceptEdits for file-edit tasks", () => {
    expect(
      buildClaudeCommand({
        task: "Fix the failing test",
        model: "sonnet",
        reasoning: "high",
        cwd: "/work/project",
        taskType: "file-edit",
      })
    ).toContain("--permission-mode");
    expect(
      buildClaudeCommand({
        task: "Fix the failing test",
        model: "sonnet",
        reasoning: "high",
        cwd: "/work/project",
        taskType: "file-edit",
      })
    ).toEqual(expect.arrayContaining(["acceptEdits"]));
  });

  it("pre-approves the narrow development baseline only for command-required tasks", () => {
    const base = {
      task: "Run the test suite",
      model: "sonnet",
      reasoning: "high",
      cwd: "/work/project",
    };
    const command = buildClaudeCommand({ ...base, taskType: "command-required" });
    const allowed = command[command.indexOf("--allowedTools") + 1].split(",");

    expect(allowed).toEqual(CLAUDE_COMMAND_ALLOWED_TOOLS);
    expect(allowed).toEqual(expect.arrayContaining([
      "Bash(npm test *)",
      "Bash(npm run typecheck *)",
      "Bash(git commit *)",
      "PowerShell(npm run build *)",
    ]));
    for (const rule of allowed) {
      expect(rule).toMatch(/^(Bash|PowerShell)\((npm (test|run (test|lint|typecheck|build))|git (add|commit)) \*\)$/);
    }
    for (const taskType of ["read-only", "file-edit"] as const) {
      expect(buildClaudeCommand({ ...base, taskType })).not.toContain("--allowedTools");
    }
  });

  it("uses acceptEdits for command-required tasks", () => {
    expect(
      buildClaudeCommand({
        task: "Run the test suite",
        model: "sonnet",
        reasoning: "high",
        cwd: "/work/project",
        taskType: "command-required",
      })
    ).toEqual(expect.arrayContaining(["--permission-mode", "acceptEdits"]));
  });
});

it("omits --effort when Claude reasoning is native", () => {
  expect(
    buildClaudeCommand({
      task: "Review the backend",
      model: "haiku",
      reasoning: "native",
      cwd: "/work/project",
      taskType: "read-only",
    })
  ).toEqual([
    "claude",
    "-p",
    "Review the backend",
    "--model",
    "haiku",
    "--permission-mode",
    "plan",
    "--output-format",
    "json",
  ]);
});
