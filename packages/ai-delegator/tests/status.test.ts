import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { getAiStatus } from "../src/status.js";

describe("getAiStatus", () => {
  it("returns Claude cached usage", async () => {
    const home = mkdtempSync(join(tmpdir(), "ai-delegator-"));
    const previousHome = process.env.HOME;
    const previousUserProfile = process.env.USERPROFILE;

    writeFileSync(
      join(home, ".claude.json"),
      JSON.stringify({
        cachedUsageUtilization: {
          fetchedAtMs: 123456,
          accountUuid: "ignored",
          utilization: {
            five_hour: {
              utilization: 8,
              resets_at: "2026-08-22T09:10:00Z",
            },
            seven_day: {
              utilization: 1,
              resets_at: "2026-08-28T22:00:00Z",
            },
          },
        },
      })
    );

    process.env.HOME = home;
    process.env.USERPROFILE = home;

    try {
      await expect(getAiStatus("claude", process.cwd())).resolves.toEqual({
        provider: "claude",
        available: true,
        data: {
          source: "cache",
          fetchedAtMs: 123456,
          utilization: {
            five_hour: {
              utilization: 8,
              resets_at: "2026-08-22T09:10:00Z",
            },
            seven_day: {
              utilization: 1,
              resets_at: "2026-08-28T22:00:00Z",
            },
          },
        },
      });
    } finally {
      if (previousHome === undefined) {
        delete process.env.HOME;
      } else {
        process.env.HOME = previousHome;
      }
      if (previousUserProfile === undefined) {
        delete process.env.USERPROFILE;
      } else {
        process.env.USERPROFILE = previousUserProfile;
      }
      rmSync(home, { recursive: true, force: true });
    }
  });

  it("reports AGY status as unavailable", async () => {
    await expect(getAiStatus("agy", process.cwd())).resolves.toEqual({
      provider: "agy",
      available: false,
      reason:
        "AGY does not provide a confirmed reliable headless usage/status interface",
    });
  });
});

it("reports Codex status as unavailable when the status request fails", async () => {
  const status = await getAiStatus(
    "codex",
    "/definitely/missing/ai-delegator-cwd"
  );

  expect(status.provider).toBe("codex");
  expect(status.available).toBe(false);

  if (!status.available) {
    expect(status.reason).toBeTruthy();
  }
});
