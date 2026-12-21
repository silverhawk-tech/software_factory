import type { Provider } from "../delegator.js";
import { listAiModels } from "../models.js";

export const MODELS_USAGE =
  "Usage: ai-delegator models <codex|claude|agy> --cwd DIR";

const VALID_PROVIDERS: Provider[] = ["codex", "claude", "agy"];

export async function runModels(
  argv: string[],
  list: typeof listAiModels = listAiModels,
  log: (line: string) => void = console.log,
  errorLog: (line: string) => void = console.error
): Promise<number> {
  const args = argv[0] === "models" ? argv.slice(1) : [...argv];

  if (args.includes("--help") || args.includes("-h")) {
    log(MODELS_USAGE);
    return 0;
  }

  let provider: Provider | undefined;
  let cwd: string | undefined;

  for (let i = 0; i < args.length; i++) {
    const arg = args[i];

    if (arg === "--cwd" && i + 1 < args.length) {
      cwd = args[++i];
    } else if (arg.startsWith("--cwd=")) {
      cwd = arg.slice("--cwd=".length);
    } else if (arg.startsWith("-")) {
      errorLog(`Unknown flag: ${arg}\n${MODELS_USAGE}`);
      return 2;
    } else {
      if (!provider && (VALID_PROVIDERS as string[]).includes(arg)) {
        provider = arg as Provider;
      } else {
        errorLog(MODELS_USAGE);
        return 2;
      }
    }
  }

  if (!provider || !cwd) {
    errorLog(MODELS_USAGE);
    return 2;
  }

  try {
    const models = await list(provider, cwd);
    log(JSON.stringify(models, null, 2));
    return 0;
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    errorLog(message);
    return 1;
  }
}
