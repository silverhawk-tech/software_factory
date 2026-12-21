import { codexAppServerRequest } from "./codex-app-server.js";

export type CodexRateLimitsResponse = {
  rateLimits: {
    limitId: string;
    primary: {
      usedPercent: number;
      windowDurationMins: number;
      resetsAt: number;
    } | null;
    [key: string]: unknown;
  };
  [key: string]: unknown;
};

export function readCodexRateLimits(
  cwd: string
): Promise<CodexRateLimitsResponse> {
  return codexAppServerRequest<CodexRateLimitsResponse>(
    cwd,
    "account/rateLimits/read"
  );
}
