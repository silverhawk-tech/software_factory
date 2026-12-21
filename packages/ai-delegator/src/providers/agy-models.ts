import { runCommand } from "../runner.js";

export type AiModel = {
  model: string;
  reasoning: string[];
};

const REASONING_ORDER = ["low", "medium", "high"];

export function parseAgyModels(output: string): AiModel[] {
  const ids = output
    .split("\n")
    .map((line) => line.trim().split(/\s+/)[0])
    .filter(Boolean);

  const variants = new Map<string, Set<string>>();

  for (const id of ids) {
    const match = id.match(/^(.*)-(low|medium|high)$/);
    if (!match) continue;

    const [, base, reasoning] = match;

    if (!variants.has(base)) {
      variants.set(base, new Set());
    }

    variants.get(base)!.add(reasoning);
  }

  const grouped = new Set(
    [...variants.entries()]
      .filter(([, levels]) => levels.size > 1)
      .map(([base]) => base)
  );

  const result: AiModel[] = [];
  const emitted = new Set<string>();

  for (const id of ids) {
    const match = id.match(/^(.*)-(low|medium|high)$/);

    if (match && grouped.has(match[1])) {
      const base = match[1];

      if (emitted.has(base)) continue;

      result.push({
        model: base,
        reasoning: REASONING_ORDER.filter((level) =>
          variants.get(base)!.has(level)
        ),
      });

      emitted.add(base);
    } else {
      result.push({
        model: id,
        reasoning: ["native"],
      });
    }
  }

  return result;
}

export async function listAgyModels(cwd: string): Promise<AiModel[]> {
  const result = await runCommand(["agy", "models"], cwd);

  if (result.exitCode !== 0) {
    throw new Error(`AGY model discovery failed: ${result.stderr}`);
  }

  return parseAgyModels(result.stdout);
}
