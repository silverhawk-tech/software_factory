import type { Provider } from "./delegator.js";
import { readClaudeCachedUsage } from "./providers/claude-status.js";
import { readCodexRateLimits } from "./providers/codex-status.js";

export type AiStatus =
  | {
      provider: Provider;
      available: true;
      data: unknown;
    }
  | {
      provider: Provider;
      available: false;
      reason: string;
    };

export async function getAiStatus(
  provider: Provider,
  cwd: string
): Promise<AiStatus> {
  switch (provider) {
    case "claude":
      try {
        return {
          provider,
          available: true,
          data: await readClaudeCachedUsage(),
        };
      } catch (error) {
        return {
          provider,
          available: false,
          reason: error instanceof Error ? error.message : String(error),
        };
      }

    case "agy":
      return {
        provider,
        available: false,
        reason:
          "AGY does not provide a confirmed reliable headless usage/status interface",
      };

    case "codex":
      try {
        return {
          provider,
          available: true,
          data: await readCodexRateLimits(cwd),
        };
      } catch (error) {
        return {
          provider,
          available: false,
          reason: error instanceof Error ? error.message : String(error),
        };
      }
  }
}
