import type { AiModel } from "./agy-models.js";

export function listClaudeModels(): AiModel[] {
  return [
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
  ];
}
