import { mkdir, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import {
  executeDelegation,
  type DelegationInput,
  type Provider,
  type TaskType,
} from "../delegator.js";

export const DELEGATE_USAGE =
  'Usage: ai-delegator delegate <codex|claude|agy> --model M --reasoning R --cwd DIR [--task-type read-only|file-edit|command-required] --out FILE "<task>"';

const VALID_PROVIDERS: Provider[] = ["codex", "claude", "agy"];
const VALID_TASK_TYPES: TaskType[] = [
  "read-only",
  "file-edit",
  "command-required",
];

export async function runDelegate(
  argv: string[],
  exec: typeof executeDelegation = executeDelegation,
  log: (line: string) => void = console.log,
  errorLog: (line: string) => void = console.error
): Promise<number> {
  const args = argv[0] === "delegate" ? argv.slice(1) : [...argv];

  if (args.includes("--help") || args.includes("-h")) {
    log(DELEGATE_USAGE);
    return 0;
  }

  let provider: Provider | undefined;
  let model: string | undefined;
  let reasoning: string | undefined;
  let cwd: string | undefined;
  let out: string | undefined;
  let taskType: TaskType | undefined;
  const positionals: string[] = [];

  for (let i = 0; i < args.length; i++) {
    const arg = args[i];

    if (arg === "--model" && i + 1 < args.length) {
      model = args[++i];
    } else if (arg.startsWith("--model=")) {
      model = arg.slice("--model=".length);
    } else if (arg === "--reasoning" && i + 1 < args.length) {
      reasoning = args[++i];
    } else if (arg.startsWith("--reasoning=")) {
      reasoning = arg.slice("--reasoning=".length);
    } else if (arg === "--cwd" && i + 1 < args.length) {
      cwd = args[++i];
    } else if (arg.startsWith("--cwd=")) {
      cwd = arg.slice("--cwd=".length);
    } else if (arg === "--out" && i + 1 < args.length) {
      out = args[++i];
    } else if (arg.startsWith("--out=")) {
      out = arg.slice("--out=".length);
    } else if (
      (arg === "--task-type" || arg === "--taskType") &&
      i + 1 < args.length
    ) {
      taskType = args[++i] as TaskType;
    } else if (arg.startsWith("--task-type=")) {
      taskType = arg.slice("--task-type=".length) as TaskType;
    } else if (arg.startsWith("--taskType=")) {
      taskType = arg.slice("--taskType=".length) as TaskType;
    } else if (arg.startsWith("-")) {
      errorLog(`Unknown flag: ${arg}\n${DELEGATE_USAGE}`);
      return 2;
    } else {
      if (!provider && (VALID_PROVIDERS as string[]).includes(arg)) {
        provider = arg as Provider;
      } else {
        positionals.push(arg);
      }
    }
  }

  const task = positionals.join(" ").trim();

  if (!provider || !model || !reasoning || !cwd || !out || !task) {
    errorLog(DELEGATE_USAGE);
    return 2;
  }

  if (taskType && !VALID_TASK_TYPES.includes(taskType)) {
    errorLog(
      `Invalid --task-type "${taskType}". Allowed values: ${VALID_TASK_TYPES.join(", ")}\n${DELEGATE_USAGE}`
    );
    return 2;
  }

  const input: DelegationInput = {
    provider,
    model,
    reasoning,
    cwd,
    task,
    taskType,
  };

  let result;
  try {
    result = await exec(input);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    await mkdir(dirname(resolve(out)), { recursive: true });
    await writeFile(out, message, "utf8");
    const bytes = Buffer.byteLength(message, "utf8");
    log(`failed ${out} ${bytes}`);
    return 1;
  }

  await mkdir(dirname(resolve(out)), { recursive: true });

  if (result.blocked) {
    const content = JSON.stringify(result.blocked, null, 2);
    await writeFile(out, content, "utf8");
    const bytes = Buffer.byteLength(content, "utf8");
    log(`blocked ${out} ${bytes}`);
    return 1;
  }

  if (result.exitCode !== 0) {
    const content = result.stderr;
    await writeFile(out, content, "utf8");
    const bytes = Buffer.byteLength(content, "utf8");
    log(`failed ${out} ${bytes}`);
    return 1;
  }

  const content = result.stdout;
  await writeFile(out, content, "utf8");
  const bytes = Buffer.byteLength(content, "utf8");
  log(`ok ${out} ${bytes}`);
  return 0;
}
