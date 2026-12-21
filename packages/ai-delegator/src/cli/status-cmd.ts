import type { Provider } from "../delegator.js";
import { getAiStatus } from "../status.js";

export const STATUS_USAGE =
  "Usage: ai-delegator status <codex|claude|agy> --cwd DIR";

const VALID_PROVIDERS: Provider[] = ["codex", "claude", "agy"];

export async function runStatus(
  argv: string[],
  status: typeof getAiStatus = getAiStatus,
  log: (line: string) => void = console.log,
  errorLog: (line: string) => void = console.error
): Promise<number> {
  const args = argv[0] === "status" ? argv.slice(1) : [...argv];

  if (args.includes("--help") || args.includes("-h")) {
    log(STATUS_USAGE);
    return 0;
  }

  let provider: Provider | undefined;
  let cwd: string | undefined;

  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (arg === "--cwd" && i + 1 < args.length && !args[i + 1].startsWith("-")) {
      cwd = args[++i];
    } else if (arg === "--cwd") {
      errorLog(STATUS_USAGE);
      return 2;
    } else if (arg.startsWith("--cwd=")) {
      cwd = arg.slice("--cwd=".length);
    } else if (arg.startsWith("-")) {
      errorLog(`Unknown flag: ${arg}\n${STATUS_USAGE}`);
      return 2;
    } else if (!provider && (VALID_PROVIDERS as string[]).includes(arg)) {
      provider = arg as Provider;
    } else {
      errorLog(STATUS_USAGE);
      return 2;
    }
  }

  if (!provider || !cwd) {
    errorLog(STATUS_USAGE);
    return 2;
  }

  try {
    log(JSON.stringify(await status(provider, cwd), null, 2));
    return 0;
  } catch (error) {
    errorLog(error instanceof Error ? error.message : String(error));
    return 1;
  }
}
