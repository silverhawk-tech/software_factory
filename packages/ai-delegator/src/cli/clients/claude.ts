import { homedir } from "node:os";
import { join } from "node:path";
import {
  isJsonObject,
  mergeStringRules,
  readJsoncObject,
  readStringArray,
  setJsoncValue,
  writeJsonc,
} from "../jsonc.js";
import type {
  ClientAdapter,
  ClientInspection,
  CommandRunner,
} from "../types.js";

export const CLAUDE_MCP_PERMISSION = "mcp__ai-delegator__*";

type ClaudeSettings = {
  permissions?: {
    allow?: unknown;
    [key: string]: unknown;
  };
  [key: string]: unknown;
};

export function createClaudeAdapter(
  runner: CommandRunner,
  launchCommand: string[],
  settingsPath = join(homedir(), ".claude", "settings.json")
): ClientAdapter {
  async function inspectRegistration(): Promise<ClientInspection> {
    const result = await runner("claude", ["mcp", "get", "ai-delegator"]);

    if (result.notFound || result.exitCode !== 0) {
      return {
        configured: false,
        current: false,
        detail: "ai-delegator MCP missing",
      };
    }

    const isUserScope = /Scope:\s*User\b/i.test(result.stdout);
    const currentCommand = launchCommand.every((token) =>
      result.stdout.includes(token)
    );
    const current = isUserScope && currentCommand;

    return {
      configured: true,
      current,
      detail: current
        ? "user MCP configured"
        : "ai-delegator MCP registration is stale or not user-scoped",
    };
  }

  async function readSettings() {
    const document = await readJsoncObject<ClaudeSettings>(
      settingsPath,
      "Claude settings"
    );
    const permissions = document.parsed.permissions;

    if (permissions !== undefined && !isJsonObject(permissions)) {
      throw new Error("Claude settings permissions must be an object");
    }

    const allow = readStringArray(
      permissions?.allow,
      "Claude settings permissions.allow"
    );

    return { ...document, allow };
  }

  async function inspectPermission(): Promise<ClientInspection> {
    try {
      const { allow } = await readSettings();
      const current = allow.includes(CLAUDE_MCP_PERMISSION);

      return {
        configured: current,
        current,
        detail: current
          ? "ai-delegator MCP permission configured"
          : `missing Claude permission: ${CLAUDE_MCP_PERMISSION}`,
      };
    } catch (error) {
      return {
        configured: false,
        current: false,
        detail: error instanceof Error ? error.message : String(error),
      };
    }
  }

  async function inspect(): Promise<ClientInspection> {
    const registration = await inspectRegistration();
    const permission = await inspectPermission();
    const current = registration.current && permission.current;

    return {
      configured: registration.configured && permission.configured,
      current,
      detail: current
        ? "MCP + permission configured"
        : [registration.detail, permission.detail]
            .filter((item) => item && !item.includes("configured"))
            .join("; ") || "Claude configuration is incomplete",
      details: current
        ? [
            "scope: user",
            `permission: ${CLAUDE_MCP_PERMISSION}`,
          ]
        : undefined,
    };
  }

  async function configure() {
    // Validate the settings file before mutating Claude's MCP registry.
    const settings = await readSettings();
    const registration = await inspectRegistration();

    if (!registration.current) {
      // Remove only ai-delegator entries that this installer owns or that
      // came from the previous README's default local-scope instructions.
      // Project-scope entries are intentionally left untouched.
      await runner("claude", [
        "mcp",
        "remove",
        "--scope",
        "local",
        "ai-delegator",
      ]);
      await runner("claude", [
        "mcp",
        "remove",
        "--scope",
        "user",
        "ai-delegator",
      ]);

      const result = await runner("claude", [
        "mcp",
        "add",
        "--scope",
        "user",
        "ai-delegator",
        "--",
        ...launchCommand,
      ]);

      if (result.exitCode !== 0) {
        throw new Error(
          result.stderr.trim() ||
            result.stdout.trim() ||
            "Claude Code MCP registration failed"
        );
      }
    }

    const nextAllow = mergeStringRules(settings.allow, [
      CLAUDE_MCP_PERMISSION,
    ]);

    if (JSON.stringify(nextAllow) !== JSON.stringify(settings.allow)) {
      const nextRaw = setJsoncValue(
        settings.raw,
        ["permissions", "allow"],
        nextAllow
      );
      await writeJsonc(settingsPath, nextRaw);
    }
  }

  return {
    id: "claude",
    label: "Claude Code",
    detect: async () => {
      const result = await runner("claude", ["--version"]);
      return !result.notFound && result.exitCode === 0;
    },
    inspect,
    configure,
  };
}
