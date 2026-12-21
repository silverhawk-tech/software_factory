import { expect, it } from "vitest";
import { getAiStatus } from "../src/status.js";

it("returns live Codex status through the generic status API", async () => {
  const status = await getAiStatus("codex", process.cwd());

  expect(status.available).toBe(true);

  if (status.available) {
    expect(
      (status.data as { rateLimits?: unknown }).rateLimits
    ).toBeTruthy();
  }
}, 15000);
