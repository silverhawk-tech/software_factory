import { McpServer } from "@modelcontextprotocol/server";
import { createRequire } from "node:module";
import * as z from "zod/v4";
import { executeDelegation, type Provider } from "./delegator.js";
import { listAiModels } from "./models.js";
import { getAiStatus } from "./status.js";

const { version } = createRequire(import.meta.url)("../package.json") as {
  version: string;
};

export const TOOL_NAMES = [
  "delegate_codex",
  "delegate_claude",
  "delegate_agy",
  "list_ai_models",
  "get_ai_status",
] as const;

// taskType is optional and defaults to the most restrictive mode so that a
// caller written against the pre-taskType schema keeps working rather than
// failing validation on a newly-required field.
const delegationSchema = z.object({
  task: z.string().min(1),
  model: z.string().min(1),
  reasoning: z.string().min(1),
  cwd: z.string().min(1),
  taskType: z.enum(["read-only", "file-edit", "command-required"]).optional(),
});

const TASK_TYPE_GUIDANCE =
  "Use file-edit only when the delegated task can be completed with " +
  "file-editing operations and requires no shell command. If the task " +
  "requires any test, build, lint, typecheck, package manager command, " +
  "git/gh operation, commit, push, or other shell command, use " +
  "command-required even when the task also edits files.";

function registerDelegationTool(
  server: McpServer,
  name: "delegate_codex" | "delegate_claude" | "delegate_agy",
  provider: Provider,
  description: string
) {
  server.registerTool(
    name,
    { description, inputSchema: delegationSchema },
    async (input) => {
      const result = await executeDelegation({ provider, ...input });

      if (result.blocked) {
        return {
          content: [{
            type: "text",
            text: JSON.stringify(result.blocked, null, 2),
          }],
          isError: true,
        };
      }

      return {
        content: [{
          type: "text",
          text: result.exitCode === 0 ? result.stdout : result.stderr,
        }],
        isError: result.exitCode !== 0,
      };
    }
  );
}

export function createServer(): McpServer {
  const server = new McpServer({
    name: "ai-delegator",
    title: "AI Delegator",
    version,
  });

  registerDelegationTool(
    server,
    "delegate_codex",
    "codex",
    "Delegate a task to Codex. Model and reasoning must be explicitly " +
      "provided. taskType selects the sandbox: read-only (default) uses " +
      "--sandbox read-only and file-edit uses --sandbox workspace-write, both " +
      "with approval_policy=never so the run cannot escalate; command-required " +
      "inherits the user's own Codex sandbox/approval configuration, which " +
      "governs shell commands and writes such as git commits. " +
      TASK_TYPE_GUIDANCE
  );
  registerDelegationTool(
    server,
    "delegate_claude",
    "claude",
    "Delegate a task to Claude Code. Model and reasoning must be explicitly " +
      "provided. taskType selects the permission mode: read-only (default) " +
      "uses --permission-mode plan; file-edit and command-required use " +
      "--permission-mode acceptEdits. command-required also pre-approves, for " +
      "that run only, npm test, npm run test/lint/typecheck/build, git add, and " +
      "git commit; other commands need a narrow rule in the user's " +
      "~/.claude/settings.json or the project's .claude/settings.json, and deny " +
      "rules always win. Run commands separately rather than chaining or " +
      "piping them, since every part of a compound command must be allowed. " +
      TASK_TYPE_GUIDANCE +
      " Any action Claude denies is reported as a structured blocker naming " +
      "the exact denied command, never auto-approved or retried elsewhere."
  );
  registerDelegationTool(
    server,
    "delegate_agy",
    "agy",
    "Delegate a task to AGY (Antigravity CLI). Model and reasoning must be " +
      "explicitly provided. taskType selects the AGY execution mode: read-only " +
      "(default) uses --mode plan; file-edit uses --mode accept-edits --sandbox and " +
      "is instructed to use native file-editing tools only. AGY read-only is " +
      "advisory: AGY does not enforce plan mode for its file tools headless, so " +
      "a write cannot be prevented, only reported as a read-only-violation " +
      "error. When work must be guaranteed not to modify files, use " +
      "delegate_claude or delegate_codex with taskType read-only instead. " +
      TASK_TYPE_GUIDANCE +
      " command-required uses --mode accept-edits without forcing terminal sandboxing " +
      "so pre-approved shell commands can run headless, and instructs AGY to run " +
      "each command on its own. AGY's own fine-grained " +
      "permissions.allow/deny remain authoritative, and ai-delegator never passes " +
      "--dangerously-skip-permissions. Any denied action is returned as a structured " +
      "blocker naming the exact denied command, and is never auto-approved or " +
      "retried with elevated permissions. Shell commands, MCP calls, and other " +
      "sensitive actions must already be allowed in " +
      "~/.gemini/antigravity-cli/settings.json."
  );

  server.registerTool(
    "list_ai_models",
    {
      description: "List models and supported reasoning levels for an AI provider.",
      annotations: { readOnlyHint: true },
      inputSchema: z.object({
        provider: z.enum(["codex", "claude", "agy"]),
        cwd: z.string().min(1),
      }),
    },
    async ({ provider, cwd }) => {
      const models = await listAiModels(provider, cwd);

      return {
        content: [{
          type: "text",
          text: JSON.stringify(models, null, 2),
        }],
      };
    }
  );

  server.registerTool(
    "get_ai_status",
    {
      description: "Get usage/status information for an AI provider.",
      annotations: { readOnlyHint: true },
      inputSchema: z.object({
        provider: z.enum(["codex", "claude", "agy"]),
        cwd: z.string().min(1),
      }),
    },
    async ({ provider, cwd }) => {
      const status = await getAiStatus(provider, cwd);

      return {
        content: [{
          type: "text",
          text: JSON.stringify(status, null, 2),
        }],
      };
    }
  );

  return server;
}
