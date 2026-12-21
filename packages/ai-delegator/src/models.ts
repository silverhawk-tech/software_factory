import { listAgyModels, type AiModel } from "./providers/agy-models.js";
import { listCodexModels } from "./providers/codex-models.js";
import { listClaudeModels } from "./providers/claude-models.js";
import type { Provider } from "./delegator.js";

export async function listAiModels(
  provider: Provider,
  cwd: string
): Promise<AiModel[]> {
  switch (provider) {
    case "agy":
      return listAgyModels(cwd);

    case "codex":
      return listCodexModels(cwd);

    case "claude":
      return listClaudeModels();
  }
}
