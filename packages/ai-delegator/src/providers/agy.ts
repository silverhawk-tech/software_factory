export type AgyTaskType = "read-only" | "file-edit" | "command-required";

export type AgyCommandInput = {
  task: string;
  model: string;
  reasoning: string;
  cwd: string;
  taskType: AgyTaskType;
};

// AGY 1.3 does not stop native file tools in headless --mode plan runs, so
// read-only also relies on this instruction, and ai-delegator reports any
// write that still happens.
const READ_ONLY_GUIDANCE =
  "This is a read-only task. Do not create, modify, move, or delete any file, " +
  "and do not run commands that change files, Git state, or anything else. " +
  "If changes are needed, describe them instead of making them.";

const FILE_EDIT_GUIDANCE =
  "Use only AGY native file-editing tools for file changes. Do not invoke " +
  "run_command, shell, terminal, Bash, PowerShell, cmd, or any command tool.";

// AGY checks every part of a chained or piped command against its rules and
// ends the whole headless run at the first denied command, so one habitual
// `&& echo done` or `mkdir` can abort an otherwise permitted task. The text
// avoids cmd.exe metacharacters, which a .cmd shim launch would refuse.
const COMMAND_GUIDANCE =
  "Run each shell command as its own run_command call: do not chain commands " +
  "together, pipe or redirect their output, or wrap them in another shell. " +
  "Create and edit files with native file-editing tools rather than shell " +
  "commands.";

export function buildAgyCommand(input: AgyCommandInput): string[] {
  const guidance = {
    "read-only": READ_ONLY_GUIDANCE,
    "file-edit": FILE_EDIT_GUIDANCE,
    "command-required": COMMAND_GUIDANCE,
  }[input.taskType];

  const command = [
    "agy",
    "-p",
    `${guidance}\n\n${input.task}`,
    "--model",
    input.model,
  ];

  if (input.reasoning !== "native") {
    command.push("--effort", input.reasoning);
  }

  if (input.taskType === "read-only") {
    command.push("--mode", "plan");
  } else if (input.taskType === "file-edit") {
    command.push("--mode", "accept-edits", "--sandbox");
  } else {
    // Shell-capable headless work relies on AGY's fine-grained
    // permissions.allow/deny rules. On Windows, forcing --sandbox here can
    // turn an otherwise pre-approved command into an unpromptable
    // escalate_admin request.
    command.push("--mode", "accept-edits");
  }

  // stream-json, unlike json, reports each tool call with its arguments, which
  // is the only place AGY exposes the exact command it denied.
  command.push("--output-format", "stream-json");

  return command;
}
