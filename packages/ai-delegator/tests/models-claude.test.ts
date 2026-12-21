import { describe, expect, it } from "vitest";
import { listAiModels } from "../src/models.js";

describe("listAiModels Claude", () => {
  it("returns Claude aliases with supported reasoning levels", async () => {
    await expect(
      listAiModels("claude", process.cwd())
    ).resolves.toEqual([
      {
        model: "sonnet",
        reasoning: ["low", "medium", "high"],
      },
      {
        model: "opus",
        reasoning: ["low", "medium", "high", "xhigh", "max"],
      },
      {
        model: "haiku",
        reasoning: ["native"],
      },
    ]);
  });
});
