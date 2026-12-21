import { expect, it } from "vitest";
import * as codexModels from "../src/providers/codex-models.js";

it("discovers installed Codex models", async () => {
  const listCodexModels = (
    codexModels as typeof codexModels & {
      listCodexModels?: (cwd: string) => Promise<
        Array<{ model: string; reasoning: string[] }>
      >;
    }
  ).listCodexModels;

  expect(listCodexModels).toBeTypeOf("function");

  const models = await listCodexModels!(
    "/work/ai-delegator"
  );

  expect(models.some(
    (m) =>
      m.model === "gpt-5.6-terra" &&
      m.reasoning.includes("medium")
  )).toBe(true);
}, 15000);
