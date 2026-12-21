import { readFile } from "node:fs/promises";
import { homedir } from "node:os";
import { join } from "node:path";

export async function readClaudeCachedUsage(
  home = homedir()
) {
  const raw = await readFile(join(home, ".claude.json"), "utf8");
  const config = JSON.parse(raw);
  const cache = config.cachedUsageUtilization;

  if (!cache?.utilization) {
    throw new Error("Claude cached usage is unavailable");
  }

  return {
    source: "cache",
    fetchedAtMs: cache.fetchedAtMs,
    utilization: cache.utilization,
  };
}
