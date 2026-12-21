import { isAbsolute, relative, resolve } from "node:path";
import { buildAgyCommand } from "./providers/agy.js";
import { buildClaudeCommand } from "./providers/claude.js";
import { buildCodexCommand } from "./providers/codex.js";
import { runCommand } from "./runner.js";

export type Provider = "codex" | "claude" | "agy";

// Shared across every provider: read-only never allows a write, file-edit
// allows file changes without shell commands, and command-required also
// allows the shell commands each provider's own permission policy permits.
export type TaskType = "read-only" | "file-edit" | "command-required";

export type DelegationInput = {
  provider: Provider;
  task: string;
  model: string;
  reasoning: string;
  cwd: string;
  taskType?: TaskType;
};

export function buildDelegationCommand(input: DelegationInput): string[] {
  const boundary = process.env.AI_DELEGATOR_PROVIDER as Provider | undefined;
  const depth = Number(process.env.AI_DELEGATOR_DEPTH ?? "0");

  if (!Number.isInteger(depth) || depth < 0) {
    throw new Error("Invalid delegation depth");
  }

  if (depth >= 3) {
    throw new Error("Delegation depth limit reached");
  }

  if (boundary && boundary !== input.provider) {
    throw new Error("Cross-provider delegation blocked");
  }

  // Every provider defaults to the most restrictive mode, so a caller that
  // omits taskType never silently gains file-edit or shell capability.
  const taskType = input.taskType ?? "read-only";

  switch (input.provider) {
    case "codex":
      return buildCodexCommand({ ...input, taskType });
    case "claude":
      return buildClaudeCommand({ ...input, taskType });
    case "agy":
      return buildAgyCommand({ ...input, taskType });
  }
}

export type AgyDeniedAction = { action: string; display_name?: string };
export type ClaudePermissionDenial = {
  tool_name: string;
  tool_input?: unknown;
};

export type DelegationResult = Awaited<ReturnType<typeof runCommand>> & {
  blocked?: {
    reason: "action-not-allowed" | "read-only-violation";
    provider: "agy" | "claude";
    deniedActions: AgyDeniedAction[] | ClaudePermissionDenial[];
    // The exact denied operation(s) when the provider reports them.
    detail: string;
    guidance: string;
    // The provider's own final answer, so a blocker never hides it.
    response?: string;
  };
};

type CommandResult = Awaited<ReturnType<typeof runCommand>>;

type AgyResult = { response?: string; denied_actions?: AgyDeniedAction[] };
type AgyToolStep = {
  step_type?: string;
  state?: string;
  tool_name?: string;
  tool_info?: {
    parameters?: Record<string, unknown>;
    error?: { message?: string };
  };
};
type AgyEvent = { event?: string; result?: AgyResult; step_update?: AgyToolStep };

// stream-json prints one event per line and ends with a `result` event that
// carries the same object `--output-format json` prints; that single-object
// form is still accepted.
function parseAgyOutput(stdout: string): {
  result?: AgyResult;
  toolSteps: AgyToolStep[];
} {
  try {
    const whole = JSON.parse(stdout);
    if (whole && typeof whole === "object" && !whole.event) {
      return { result: whole, toolSteps: [] };
    }
  } catch {
    // Not a single JSON document: parse it as stream-json lines.
  }

  const events = stdout.split(/\r?\n/).flatMap((line): AgyEvent[] => {
    try {
      const value = JSON.parse(line);
      return value && typeof value === "object" ? [value] : [];
    } catch {
      return [];
    }
  });
  const result = events.find((event) => event.event === "result")?.result;
  const toolSteps = events
    .map((event) => event.step_update)
    .filter(
      (step): step is AgyToolStep =>
        step?.step_type === "tool" && step.state !== "ACTIVE"
    );

  return { result, toolSteps };
}

// Keeps the MCP response identical to the former `--output-format json` text.
export function agyResultText(stdout: string): string {
  const { result } = parseAgyOutput(stdout);
  return result ? JSON.stringify(result) : stdout;
}

const AGY_POLICY_ERROR =
  /permission check failed|user denied permission|Matches user-configured deny rule/i;

function describeAgyStep(step: AgyToolStep): string {
  const parameters = step.tool_info?.parameters ?? {};
  const target =
    typeof parameters.CommandLine === "string"
      ? parameters.CommandLine
      : JSON.stringify(parameters);
  const error = step.tool_info?.error?.message?.split("\n")[0];

  return `${step.tool_name ?? "tool"}: ${target}${error ? ` (${error})` : ""}`;
}

const AGY_WRITE_TOOLS = new Set([
  "write_to_file",
  "replace_file_content",
  "multi_replace_file_content",
  "sed_file",
  "notebook_edit",
]);

function isInside(dir: string, path: string): boolean {
  const rel = relative(resolve(dir), resolve(dir, path));
  return rel.split(/[\\/]/)[0] !== ".." && !isAbsolute(rel);
}

// Files under cwd that native AGY tools changed, read from the tools' path
// parameters (TargetFile, ...) rather than their content. AGY's own plan
// artifacts are written outside the workspace and are ignored.
function agyWorkspaceWrites(steps: AgyToolStep[], cwd: string): string[] {
  return steps.flatMap((step) =>
    step.state === "DONE" && AGY_WRITE_TOOLS.has(step.tool_name ?? "")
      ? Object.entries(step.tool_info?.parameters ?? {})
          .filter(
            (entry): entry is [string, string] =>
              /(file|path)$/i.test(entry[0]) &&
              typeof entry[1] === "string" &&
              isInside(cwd, entry[1])
          )
          .map(([, path]) => `${step.tool_name}: ${path}`)
      : []
  );
}

// Both AGY and Claude Code can exit 0 with what looks like a normal result
// while a tool call inside the run was refused, so the response may be
// incomplete even though nothing "failed". This is checked for every taskType,
// since even read-only plan mode can have a tool call denied.
function detectAgyBlocker(
  input: DelegationInput,
  result: CommandResult
): DelegationResult["blocked"] {
  const { result: final, toolSteps } = parseAgyOutput(result.stdout);
  const responseText = final?.response ?? "";

  const writes =
    (input.taskType ?? "read-only") === "read-only"
      ? agyWorkspaceWrites(toolSteps, input.cwd)
      : [];
  if (writes.length > 0) {
    return {
      reason: "read-only-violation",
      provider: "agy",
      deniedActions: [],
      detail: writes.join("\n"),
      guidance:
        "AGY changed workspace files during a read-only task: AGY 1.3 does not " +
        "enforce --mode plan for its native file tools in headless runs. Review " +
        "the listed files (git status / git diff) and revert anything unintended. " +
        "Use taskType file-edit when edits are intended; for work that must not " +
        "modify files, delegate to Claude or Codex with taskType read-only.",
      response: responseText || undefined,
    };
  }
  let deniedActions = final?.denied_actions ?? [];

  // An explicit deny rule fails only the tool call (state ERROR) and lets the
  // run finish as SUCCESS without denied_actions; a command with no matching
  // rule ends the run with denied_actions set on the final result.
  const policyErrors = toolSteps.filter(
    (step) =>
      step.state === "ERROR" &&
      AGY_POLICY_ERROR.test(step.tool_info?.error?.message ?? "")
  );
  // The last tool step is the one a run-ending denial stopped at.
  const lastStep = deniedActions.length > 0 ? toolSteps.slice(-1) : [];
  const deniedSteps = [
    ...policyErrors,
    ...lastStep.filter((step) => !policyErrors.includes(step)),
  ];

  const userDenyRuleMatched =
    policyErrors.some((step) =>
      /Matches user-configured deny rule/i.test(
        step.tool_info?.error?.message ?? ""
      )
    ) ||
    /Permission denied[\s\S]*Matches user-configured deny rule/i.test(
      responseText
    );
  const approvalRequired =
    /requires user confirmation|please confirm if you want to proceed/i.test(
      responseText
    );

  if (deniedActions.length === 0 && policyErrors.length > 0) {
    deniedActions = policyErrors.map((step) =>
      step.tool_name === "run_command"
        ? { action: "command", display_name: "RunCommand" }
        : { action: step.tool_name ?? "unknown" }
    );
  } else if (deniedActions.length === 0 && userDenyRuleMatched) {
    deniedActions = [{ action: "command", display_name: "RunCommand" }];
  } else if (deniedActions.length === 0 && approvalRequired) {
    deniedActions = [{
      action: "approval_required",
      display_name: "UserConfirmation",
    }];
  }

  if (deniedActions.length === 0) {
    return undefined;
  }

  const sandboxElevationDenied = deniedActions.some(
    (denied) => denied.action === "escalate_admin"
  );
  const fileWriteDenied = deniedActions.some(
    (denied) => denied.action === "write_file"
  );
  const shellCommandDenied = deniedActions.some(
    (denied) => denied.action === "command"
  );

  let guidance: string;

  if (userDenyRuleMatched) {
    guidance =
      "AGY blocked the shell command because it matches an explicit user deny " +
      "rule. Do not add an allow-rule to bypass it. Change or remove the deny " +
      "rule only if the user intentionally wants to change that security policy. " +
      "ai-delegator will not override the deny rule or fall back to another provider.";
  } else if (approvalRequired) {
    guidance =
      "AGY requires interactive user confirmation before it can continue. " +
      "Headless execution cannot provide that confirmation, so ai-delegator " +
      "reports a blocker instead of treating the task as successful. Do not " +
      "auto-approve or bypass the prompt; the user must explicitly decide whether " +
      "to allow the operation or change the underlying policy.";
  } else if (sandboxElevationDenied) {
    guidance =
      "AGY's terminal sandbox requested elevation outside the sandbox. " +
      "Headless mode cannot prompt for that approval. Use taskType " +
      "command-required for shell work; ai-delegator runs that mode without " +
      "--sandbox and still relies on AGY permissions.allow/deny. For " +
      "file-edit tasks, keep shell execution out of scope. ai-delegator will " +
      "not auto-approve the denied action or fall back to another provider.";
  } else if (fileWriteDenied) {
    guidance =
      "AGY denied a file write. If the task is intentionally allowed to edit " +
      "files, re-run it with taskType file-edit. read-only tasks remain in " +
      "--mode plan and cannot write files. ai-delegator will not auto-approve " +
      "the denied action or fall back to another provider.";
  } else if (shellCommandDenied) {
    guidance =
      "AGY denied the shell command shown in detail; it checks every part of a " +
      "chained or piped command and ends the run at the first denial. Ask for " +
      "each command to be run on its own. If the command is a normal, safe " +
      "development command, add a narrow allow-rule for its exact prefix " +
      "(e.g. command(npm run e2e), never a wildcard rule) to the global AGY " +
      "settings.json (~/.gemini/antigravity-cli/settings.json) and re-run with " +
      "taskType command-required. ai-delegator will not auto-approve the " +
      "denied action or fall back to another provider.";
  } else {
    guidance =
      "AGY denied a required action. Grant only the specific permission needed " +
      "for that action in ~/.gemini/antigravity-cli/settings.json, then re-run " +
      "with the appropriate taskType. ai-delegator will not auto-approve the " +
      "denied action or fall back to another provider.";
  }

  return {
    reason: "action-not-allowed",
    provider: "agy",
    deniedActions,
    detail: [
      ...deniedSteps.map(describeAgyStep),
      result.stderr.trim() || responseText.trim(),
    ]
      .filter(Boolean)
      .join("\n"),
    guidance,
    response: responseText || undefined,
  };
}

function describeClaudeDenial(denial: ClaudePermissionDenial): string {
  const input = denial.tool_input as Record<string, unknown> | undefined;
  const target =
    typeof input?.command === "string"
      ? input.command
      : typeof input?.file_path === "string"
        ? input.file_path
        : JSON.stringify(denial.tool_input ?? {});

  return `${denial.tool_name}: ${target}`;
}

function detectClaudeBlocker(
  result: CommandResult
): DelegationResult["blocked"] {
  let parsed: { result?: unknown; permission_denials?: ClaudePermissionDenial[] } | undefined;
  try {
    parsed = JSON.parse(result.stdout);
  } catch {
    // stdout is not JSON (e.g. the command failed before producing output).
  }

  const deniedActions = parsed?.permission_denials ?? [];

  if (deniedActions.length === 0) {
    return undefined;
  }

  return {
    reason: "action-not-allowed",
    provider: "claude",
    deniedActions,
    detail: [...deniedActions.map(describeClaudeDenial), result.stderr.trim()]
      .filter(Boolean)
      .join("\n"),
    guidance:
      "Claude Code denied the action shown in detail. command-required runs " +
      "pre-approve only npm test, npm run test/lint/typecheck/build, git add, " +
      "and git commit (Bash and PowerShell). Claude splits chained or piped " +
      "commands (&&, ||, ;, |) and every part must be allowed, so ask for " +
      "verification commands to be run separately, without appending echo $? " +
      "or pipes. If another command is genuinely needed, add a narrow rule such " +
      "as Bash(npm test) to permissions.allow in ~/.claude/settings.json (all " +
      "projects) or the project's .claude/settings.json, never a broad " +
      "wildcard. File edits need taskType file-edit or command-required. Deny " +
      "rules always take precedence. ai-delegator will not auto-approve the " +
      "denied action or fall back to another provider.",
    response: typeof parsed?.result === "string" ? parsed.result : undefined,
  };
}

export function detectDelegationBlocker(
  input: DelegationInput,
  result: CommandResult
): DelegationResult["blocked"] {
  if (input.provider === "agy") return detectAgyBlocker(input, result);
  if (input.provider === "claude") return detectClaudeBlocker(result);
  return undefined;
}

export async function executeDelegation(
  input: DelegationInput
): Promise<DelegationResult> {
  const command = buildDelegationCommand(input);
  const result = await runCommand(command, input.cwd, {
    ...process.env,
    AI_DELEGATOR_PROVIDER: input.provider,
    AI_DELEGATOR_DEPTH: String(Number(process.env.AI_DELEGATOR_DEPTH ?? "0") + 1),
  });

  const blocked = detectDelegationBlocker(input, result);
  const output =
    input.provider === "agy"
      ? { ...result, stdout: agyResultText(result.stdout) }
      : result;

  return blocked ? { ...output, blocked } : output;
}
