import { describe, expect, it } from "vitest";
import { parseCodexModels } from "../src/providers/codex-models.js";

describe("parseCodexModels", () => {
  it("extracts models and their supported reasoning levels", () => {
    const response = {
      data: [
        {
          model: "gpt-5.6-terra",
          supportedReasoningEfforts: [
            { reasoningEffort: "low" },
            { reasoningEffort: "medium" },
            { reasoningEffort: "high" },
            { reasoningEffort: "xhigh" },
            { reasoningEffort: "max" },
            { reasoningEffort: "ultra" }
          ]
        },
        {
          model: "gpt-5.6-luna",
          supportedReasoningEfforts: [
            { reasoningEffort: "low" },
            { reasoningEffort: "medium" },
            { reasoningEffort: "high" },
            { reasoningEffort: "xhigh" },
            { reasoningEffort: "max" }
          ]
        }
      ]
    };

    expect(parseCodexModels(response)).toEqual([
      {
        model: "gpt-5.6-terra",
        reasoning: ["low", "medium", "high", "xhigh", "max", "ultra"]
      },
      {
        model: "gpt-5.6-luna",
        reasoning: ["low", "medium", "high", "xhigh", "max"]
      }
    ]);
  });
});
