import { describe, expect, it } from "vitest";
import { parseAgyModels } from "../src/providers/agy-models.js";

describe("parseAgyModels", () => {
  it("groups selectable reasoning variants and keeps native models intact", () => {
    const output = `
gemini-3.7-flash-high     Gemini 3.7 Flash (High)
gemini-3.7-flash-medium   Gemini 3.7 Flash (Medium)
gemini-3.7-flash-low      Gemini 3.7 Flash (Low)
claude-sonnet-4-6         Claude Sonnet 4.6 (Thinking)
gpt-oss-120b-medium       GPT-OSS 120B (Medium)
`;

    expect(parseAgyModels(output)).toEqual([
      {
        model: "gemini-3.7-flash",
        reasoning: ["low", "medium", "high"],
      },
      {
        model: "claude-sonnet-4-6",
        reasoning: ["native"],
      },
      {
        model: "gpt-oss-120b-medium",
        reasoning: ["native"],
      },
    ]);
  });
});
