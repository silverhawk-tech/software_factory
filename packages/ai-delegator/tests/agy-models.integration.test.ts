import { expect, it } from "vitest";
import { listAgyModels } from "../src/providers/agy-models.js";

it("discovers installed AGY models", async () => {
  const models = await listAgyModels(process.cwd());

  expect(models.length).toBeGreaterThan(0);
  expect(models.some((m) => m.model === "gemini-3.7-flash")).toBe(true);
});
