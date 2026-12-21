import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, it } from "vitest";
import { readClaudeCachedUsage } from "../src/providers/claude-status.js";

it("reads Claude cached usage from an explicit home directory", async () => {
  const home = mkdtempSync(join(tmpdir(), "ai-delegator-"));
  writeFileSync(
    join(home, ".claude.json"),
    JSON.stringify({
      cachedUsageUtilization: {
        fetchedAtMs: 123456,
        utilization: {
          five_hour: {
            utilization: 8,
            resets_at: "2026-08-22T09:10:00Z",
          },
        },
      },
    })
  );

  try {
    await expect(readClaudeCachedUsage(home)).resolves.toEqual({
      source: "cache",
      fetchedAtMs: 123456,
      utilization: {
        five_hour: {
          utilization: 8,
          resets_at: "2026-08-22T09:10:00Z",
        },
      },
    });
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});
