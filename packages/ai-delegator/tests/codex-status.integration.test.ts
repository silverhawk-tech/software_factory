import { expect, it } from "vitest";
import { readCodexRateLimits } from "../src/providers/codex-status.js";

it("reads live Codex rate limits", async () => {
  const result = await readCodexRateLimits(
    "/work/ai-delegator"
  );

  expect(result.rateLimits.limitId).toBe("codex");
  expect(result.rateLimits.primary?.usedPercent)
    .toBeTypeOf("number");
}, 15000);
