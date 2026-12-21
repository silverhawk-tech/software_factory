import { codexAppServerRequest } from "./codex-app-server.js";

export type CodexModelListResponse = {
  data: Array<{
    model: string;
    supportedReasoningEfforts?: Array<{
      reasoningEffort: string;
    }>;
  }>;
};

export type CodexAiModel = {
  model: string;
  reasoning: string[];
};

export function parseCodexModels(
  response: CodexModelListResponse
): CodexAiModel[] {
  return response.data.map((entry) => ({
    model: entry.model,
    reasoning: (entry.supportedReasoningEfforts ?? []).map(
      (effort) => effort.reasoningEffort
    ),
  }));
}

export async function listCodexModels(
  cwd: string
): Promise<CodexAiModel[]> {
  const response =
    await codexAppServerRequest<CodexModelListResponse>(
      cwd,
      "model/list",
      {
        limit: 100,
        cursor: null,
        includeHidden: false,
      }
    );

  return parseCodexModels(response);
}
