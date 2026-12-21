import { join } from "node:path";
import {
  isJsonObject,
  readJsoncObject,
  setJsoncValue,
  writeJsonc,
} from "./jsonc.js";
import type { ClientId, CommandRunner } from "./types.js";

type AgyMcpConfig = {
  mcpServers?: Record<string, unknown>;
  [key: string]: unknown;
};

async function removeClaude(run: CommandRunner): Promise<boolean> {
  let userOk = false;
  let localOk = false;

  try {
    const user = await run("claude", [
      "mcp",
      "remove",
      "--scope",
      "user",
      "ai-delegator",
    ]);
    userOk = !user.notFound && user.exitCode === 0;
  } catch {
    userOk = false;
  }

  try {
    const local = await run("claude", [
      "mcp",
      "remove",
      "--scope",
      "local",
      "ai-delegator",
    ]);
    localOk = !local.notFound && local.exitCode === 0;
  } catch {
    localOk = false;
  }

  return userOk || localOk;
}

async function removeCodex(run: CommandRunner): Promise<boolean> {
  try {
    const result = await run("codex", [
      "mcp",
      "remove",
      "ai-delegator",
    ]);
    return !result.notFound && result.exitCode === 0;
  } catch {
    return false;
  }
}

async function removeAgy(home: string): Promise<boolean> {
  const configPath = join(home, ".gemini", "config", "mcp_config.json");

  try {
    const document = await readJsoncObject<AgyMcpConfig>(
      configPath,
      "Antigravity MCP config"
    );

    const mcpServers = document.parsed.mcpServers;
    if (
      !isJsonObject(mcpServers) ||
      mcpServers["ai-delegator"] === undefined
    ) {
      return false;
    }

    const nextRaw = setJsoncValue(
      document.raw,
      ["mcpServers", "ai-delegator"],
      undefined
    );

    await writeJsonc(configPath, nextRaw);
    return true;
  } catch {
    return false;
  }
}

export async function removeMcpRegistrations(
  run: CommandRunner,
  home: string,
  ids: ClientId[]
): Promise<{ id: ClientId; removed: boolean }[]> {
  const results: { id: ClientId; removed: boolean }[] = [];

  for (const id of ids) {
    let removed = false;
    if (id === "claude") {
      removed = await removeClaude(run);
    } else if (id === "codex") {
      removed = await removeCodex(run);
    } else if (id === "agy") {
      removed = await removeAgy(home);
    }
    results.push({ id, removed });
  }

  return results;
}
