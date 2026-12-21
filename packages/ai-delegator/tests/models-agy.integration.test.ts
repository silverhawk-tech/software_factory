import { describe, expect, it } from "vitest";
import { listAiModels } from "../src/models.js";

describe("listAiModels", () => {
  it("returns AGY models with supported reasoning levels", async () => {
    const models = await listAiModels(
      "agy",
      process.cwd()
    );

    expect(models.some(
      (m) =>
        m.model === "gemini-3.7-flash" &&
        m.reasoning.includes("medium")
    )).toBe(true);
  });
});
