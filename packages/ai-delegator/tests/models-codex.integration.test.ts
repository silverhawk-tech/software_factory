import { expect, it } from "vitest";
import { listAiModels } from "../src/models.js";

it("returns Codex models through the generic model API", async () => {
  const models = await listAiModels(
    "codex",
    "/work/ai-delegator"
  );

  expect(models.some(
    (m) =>
      m.model === "gpt-5.6-terra" &&
      m.reasoning.includes("medium")
  )).toBe(true);
}, 15000);
