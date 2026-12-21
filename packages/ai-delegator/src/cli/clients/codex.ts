import { homedir } from "node:os";
import { join } from "node:path";
import {
  configureCodexToolPolicy,
  readCodexToolPolicy,
} from "../codex-policy.js";
import { createNativeClientAdapter } from "./shared.js";
import type { CommandRunner } from "../types.js";

export function createCodexAdapter(
  runner: CommandRunner,
  launchCommand: string[],
  configPath = join(homedir(), ".codex", "config.toml")
) {
  const native = createNativeClientAdapter({
    id: "codex",
    label: "Codex",
    executable: "codex",
    runner,
    launchCommand,
    inspectArgs: ["mcp", "get", "ai-delegator"],
    removeArgs: ["mcp", "remove", "ai-delegator"],
    addArgs: (command) => [
      "mcp",
      "add",
      "ai-delegator",
      "--",
      ...command,
    ],
  });

  return {
    ...native,
    inspect: async () => {
      const registration = await native.inspect();
      const policy = await readCodexToolPolicy(configPath);
      const current = registration.current && policy.current;

      return {
        ...registration,
        current,
        detail: registration.current
          ? policy.current
            ? "MCP + tool exposure + read-only approvals configured"
            : `MCP configured; missing Codex ${policy.missing.join(", ")}`
          : registration.detail,
        details: [
          ...(registration.details ?? []),
          `tool exposure: ${policy.missing.includes("direct tool exposure") ? "missing" : "configured"}`,
          `read-only approvals: ${policy.missing.some((item) => item.startsWith("read-only approval:")) ? "missing" : "configured"}`,
        ],
      };
    },
    configure: async () => {
      // A current MCP entry needs policy repair only; do not remove/re-add it.
      await native.configure();
      await configureCodexToolPolicy(configPath);
    },
  };
}
