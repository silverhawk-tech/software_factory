import { describe, expect, it } from "vitest";
import { buildAgyCommand } from "../src/providers/agy.js";

const READ_ONLY_GUIDANCE =
  "This is a read-only task. Do not create, modify, move, or delete any file, " +
  "and do not run commands that change files, Git state, or anything else. " +
  "If changes are needed, describe them instead of making them.";

const COMMAND_GUIDANCE =
  "Run each shell command as its own run_command call: do not chain commands " +
  "together, pipe or redirect their output, or wrap them in another shell. " +
  "Create and edit files with native file-editing tools rather than shell " +
  "commands.";

describe("buildAgyCommand", () => {
  it("builds AGY headless command with model, reasoning, and read-only plan mode", () => {
    expect(
      buildAgyCommand({
        task: "Review the frontend",
        model: "gemini-3.7-flash",
        reasoning: "medium",
        cwd: "/work/project",
        taskType: "read-only",
      })
    ).toEqual([
      "agy",
      "-p",
      `${READ_ONLY_GUIDANCE}\n\nReview the frontend`,
      "--model",
      "gemini-3.7-flash",
      "--effort",
      "medium",
      "--mode",
      "plan",
      "--output-format",
      "stream-json",
    ]);
  });

  it("uses native edit guidance plus accept-edits and sandbox for file-edit tasks", () => {
    expect(
      buildAgyCommand({
        task: "Fix the failing test",
        model: "gemini-3.7-flash",
        reasoning: "medium",
        cwd: "/work/project",
        taskType: "file-edit",
      })
    ).toEqual([
      "agy",
      "-p",
      "Use only AGY native file-editing tools for file changes. Do not invoke " +
        "run_command, shell, terminal, Bash, PowerShell, cmd, or any command tool.\n\n" +
        "Fix the failing test",
      "--model",
      "gemini-3.7-flash",
      "--effort",
      "medium",
      "--mode",
      "accept-edits",
      "--sandbox",
      "--output-format",
      "stream-json",
    ]);
  });

  it("uses accept-edits without sandbox for command-required tasks", () => {
    expect(
      buildAgyCommand({
        task: "Run the test suite",
        model: "gemini-3.7-flash",
        reasoning: "medium",
        cwd: "/work/project",
        taskType: "command-required",
      })
    ).toEqual([
      "agy",
      "-p",
      `${COMMAND_GUIDANCE}\n\nRun the test suite`,
      "--model",
      "gemini-3.7-flash",
      "--effort",
      "medium",
      "--mode",
      "accept-edits",
      "--output-format",
      "stream-json",
    ]);
  });

  it("asks command-required tasks for one plain command per call, not file-edit guidance", () => {
    const command = buildAgyCommand({
      task: "Run npm test",
      model: "gemini-3.7-flash",
      reasoning: "medium",
      cwd: "/work/project",
      taskType: "command-required",
    });

    expect(command[2]).toBe(`${COMMAND_GUIDANCE}\n\nRun npm test`);
    expect(command.join(" ")).not.toContain("Use only AGY native file-editing tools");
  });

  it("keeps injected guidance free of cmd.exe metacharacters", () => {
    for (const taskType of ["read-only", "file-edit", "command-required"] as const) {
      const prompt = buildAgyCommand({
        task: "",
        model: "m",
        reasoning: "native",
        cwd: ".",
        taskType,
      })[2];

      expect(prompt).not.toMatch(/[%&|<>^"]/);
    }
  });

  it("never emits --dangerously-skip-permissions or a command(*) suggestion", () => {
    for (const taskType of ["read-only", "file-edit", "command-required"] as const) {
      const command = buildAgyCommand({
        task: "Do the thing",
        model: "gemini-3.7-flash",
        reasoning: "native",
        cwd: "/work/project",
        taskType,
      });

      expect(command).not.toContain("--dangerously-skip-permissions");
      expect(command.join(" ")).not.toContain("command(*)");
    }
  });
});

it("omits --effort when reasoning is native", () => {
  expect(
    buildAgyCommand({
      task: "Review architecture",
      model: "claude-sonnet-4-6",
      reasoning: "native",
      cwd: "/work/project",
      taskType: "read-only",
    })
  ).toEqual([
    "agy",
    "-p",
    `${READ_ONLY_GUIDANCE}\n\nReview architecture`,
    "--model",
    "claude-sonnet-4-6",
    "--mode",
    "plan",
    "--output-format",
    "stream-json",
  ]);
});
