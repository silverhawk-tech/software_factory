import { createAgyAdapter } from "./agy.js";
import { createClaudeAdapter } from "./claude.js";
import { createCodexAdapter } from "./codex.js";
import type { ClientAdapter, CommandRunner } from "../types.js";

export function createClientAdapters(
  runner: CommandRunner,
  launchCommand: string[]
): ClientAdapter[] {
  return [
    createCodexAdapter(runner, launchCommand),
    createClaudeAdapter(runner, launchCommand),
    createAgyAdapter(runner, launchCommand),
  ];
}
