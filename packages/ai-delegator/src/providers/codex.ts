import type { TaskType } from "../delegator.js";

export type CodexCommandInput = {
  task: string;
  model: string;
  reasoning: string;
  cwd: string;
  taskType: TaskType;
};

// approval_policy=never matters as much as the sandbox: under the common
// on-request policy Codex can ask to escalate out of a read-only sandbox, and
// an automatic approvals reviewer may grant it. command-required inherits the
// user's own Codex sandbox/approval configuration unchanged.
const TASK_TYPE_ARGS: Record<TaskType, string[]> = {
  "read-only": ["--sandbox", "read-only", "-c", 'approval_policy="never"'],
  "file-edit": ["--sandbox", "workspace-write", "-c", 'approval_policy="never"'],
  "command-required": [],
};

export function buildCodexCommand(input: CodexCommandInput): string[] {
  return [
    "codex",
    "exec",
    "--json",
    "--model",
    input.model,
    "-c",
    `model_reasoning_effort="${input.reasoning}"`,
    ...TASK_TYPE_ARGS[input.taskType],
    input.task,
  ];
}
