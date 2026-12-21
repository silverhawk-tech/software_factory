import { cp, mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import type { ClientId } from "./types.js";

export function getSkillDir(id: ClientId, home: string): string {
  switch (id) {
    case "claude":
      return join(home, ".claude", "skills", "ai-delegator");
    case "codex":
      return join(home, ".codex", "skills", "ai-delegator");
    case "agy":
      return join(home, ".gemini", "skills", "ai-delegator");
  }
}

export const SKILL_CLIENT_IDS: ClientId[] = ["claude", "codex", "agy"];

export async function copySkill(
  sourceDir: string,
  home: string,
  launchPrefix: string,
  ids: ClientId[] = SKILL_CLIENT_IDS
): Promise<{ id: ClientId; path: string }[]> {
  if (!launchPrefix || launchPrefix.trim() === "") {
    throw new Error("launchPrefix cannot be empty");
  }

  const sourceSkillPath = join(sourceDir, "SKILL.md");
  const rawContent = await readFile(sourceSkillPath, "utf8");

  if (!rawContent.includes("{{AI_DELEGATOR}}")) {
    throw new Error("Placeholder {{AI_DELEGATOR}} absent from source SKILL.md");
  }

  const transformedContent = rawContent.replaceAll(
    "{{AI_DELEGATOR}}",
    launchPrefix
  );

  const results: { id: ClientId; path: string }[] = [];

  for (const id of ids) {
    const destDir = getSkillDir(id, home);
    await mkdir(destDir, { recursive: true });
    await cp(sourceDir, destDir, { recursive: true, force: true });
    await writeFile(join(destDir, "SKILL.md"), transformedContent, "utf8");
    results.push({ id, path: destDir });
  }

  return results;
}
