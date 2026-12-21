import type { TaskType } from "../delegator.js";

export type ClaudeCommandInput = {
  task: string;
  model: string;
  reasoning: string;
  cwd: string;
  taskType: TaskType;
};

// Pre-approved only for command-required runs, through --allowedTools, so the
// grant is scoped to that one delegated process and never added to the user's
// own settings. Deny rules from any settings file still take precedence.
// Read-only Git and simple filesystem commands are already allowed natively by
// acceptEdits, so they are not listed.
export const CLAUDE_COMMAND_ALLOWED_TOOLS = [
  "npm test",
  "npm run test",
  "npm run lint",
  "npm run typecheck",
  "npm run build",
  "git add",
  "git commit",
].flatMap((command) => [`Bash(${command} *)`, `PowerShell(${command} *)`]);

export function buildClaudeCommand(input: ClaudeCommandInput): string[] {
  const command = [
    "claude",
    "-p",
    input.task,
    "--model",
    input.model,
  ];

  if (input.reasoning !== "native") {
    command.push("--effort", input.reasoning);
  }

  command.push(
    "--permission-mode",
    input.taskType === "read-only" ? "plan" : "acceptEdits"
  );

  if (input.taskType === "command-required") {
    command.push("--allowedTools", CLAUDE_COMMAND_ALLOWED_TOOLS.join(","));
  }

  command.push("--output-format", "json");

  return command;
}
