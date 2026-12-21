import { describe, expect, it } from "vitest";
import { buildCodexCommand } from "../src/providers/codex.js";

const input = {
  task: "Implement the backend",
  model: "gpt-5.6-terra",
  reasoning: "medium",
  cwd: "/work/project",
};

describe("buildCodexCommand", () => {
  it("locks read-only tasks to a read-only sandbox that cannot escalate", () => {
    expect(buildCodexCommand({ ...input, taskType: "read-only" })).toEqual([
      "codex",
      "exec",
      "--json",
      "--model",
      "gpt-5.6-terra",
      "-c",
      'model_reasoning_effort="medium"',
      "--sandbox",
      "read-only",
      "-c",
      'approval_policy="never"',
      "Implement the backend",
    ]);
  });

  it("limits file-edit tasks to the workspace without escalation", () => {
    expect(buildCodexCommand({ ...input, taskType: "file-edit" })).toEqual(
      expect.arrayContaining([
        "--sandbox",
        "workspace-write",
        'approval_policy="never"',
      ])
    );
  });

  it("leaves command-required tasks to the user's Codex policy", () => {
    const command = buildCodexCommand({ ...input, taskType: "command-required" });

    expect(command).not.toContain("--sandbox");
    expect(command.join(" ")).not.toContain("approval_policy");
    expect(command.at(-1)).toBe("Implement the backend");
  });
});
