import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { copySkill } from "../src/cli/skill-copy.js";

const SAMPLE_SKILL_MD = `---
name: ai-delegator
description: Delegate tasks to Codex, Claude Code, or Antigravity CLI.
---

# ai-delegator

Run:
\`\`\`bash
{{AI_DELEGATOR}} delegate codex --model o3-mini --reasoning low --cwd /path --out /tmp/out.txt "task"
\`\`\`
`;

describe("copySkill", () => {
  let tempDir: string;
  let sourceDir: string;
  let homeDir: string;

  beforeEach(async () => {
    tempDir = await mkdtemp(join(tmpdir(), "skill-copy-test-"));
    sourceDir = join(tempDir, "skill");
    homeDir = join(tempDir, "home");

    await mkdir(sourceDir, { recursive: true });
    await mkdir(homeDir, { recursive: true });
    await writeFile(join(sourceDir, "SKILL.md"), SAMPLE_SKILL_MD, "utf8");
  });

  afterEach(async () => {
    await rm(tempDir, { recursive: true, force: true });
  });

  it("copies skill to claude, codex, and agy skill dirs, replacing {{AI_DELEGATOR}} with launchPrefix", async () => {
    const launchPrefix = "/usr/bin/node /opt/ai-delegator/dist/cli/index.js";

    const results = await copySkill(sourceDir, homeDir, launchPrefix);

    expect(results).toHaveLength(3);
    const resultIds = results.map((r) => r.id);
    expect(resultIds).toContain("claude");
    expect(resultIds).toContain("codex");
    expect(resultIds).toContain("agy");

    const expectedPaths = {
      claude: join(homeDir, ".claude", "skills", "ai-delegator", "SKILL.md"),
      codex: join(homeDir, ".codex", "skills", "ai-delegator", "SKILL.md"),
      agy: join(homeDir, ".gemini", "skills", "ai-delegator", "SKILL.md"),
    };

    for (const [id, filePath] of Object.entries(expectedPaths)) {
      const content = await readFile(filePath, "utf8");
      expect(content).not.toContain("{{AI_DELEGATOR}}");
      expect(content).toContain(launchPrefix);
      expect(content).toContain(`${launchPrefix} delegate codex`);
    }
  });

  it("is idempotent: subsequent calls overwrite cleanly", async () => {
    const prefix1 = "node /path/v1/index.js";
    const prefix2 = "node /path/v2/index.js";

    await copySkill(sourceDir, homeDir, prefix1);
    const results = await copySkill(sourceDir, homeDir, prefix2);

    expect(results).toHaveLength(3);
    const claudeSkill = join(homeDir, ".claude", "skills", "ai-delegator", "SKILL.md");
    const content = await readFile(claudeSkill, "utf8");
    expect(content).not.toContain(prefix1);
    expect(content).toContain(prefix2);
  });

  it("throws when launchPrefix is empty or whitespace only", async () => {
    await expect(copySkill(sourceDir, homeDir, "")).rejects.toThrow(/launchPrefix/i);
    await expect(copySkill(sourceDir, homeDir, "   ")).rejects.toThrow(/launchPrefix/i);
  });

  it("throws when placeholder {{AI_DELEGATOR}} is absent from source SKILL.md", async () => {
    const placeholderLessSkill = `---
name: ai-delegator
description: Missing placeholder.
---
# Test
`;
    await writeFile(join(sourceDir, "SKILL.md"), placeholderLessSkill, "utf8");

    await expect(
      copySkill(sourceDir, homeDir, "/usr/bin/node dist/cli/index.js")
    ).rejects.toThrow(/placeholder/i);
  });

  it("throws when source directory or SKILL.md does not exist", async () => {
    const nonexistent = join(tempDir, "does-not-exist");
    await expect(
      copySkill(nonexistent, homeDir, "/usr/bin/node dist/cli/index.js")
    ).rejects.toThrow();
  });

  it("copies extra files from sourceDir alongside SKILL.md", async () => {
    await writeFile(join(sourceDir, "helper.txt"), "helper content", "utf8");
    const launchPrefix = "node dist/cli/index.js";

    await copySkill(sourceDir, homeDir, launchPrefix);

    for (const sub of [".claude", ".codex", ".gemini"]) {
      const helperPath = join(homeDir, sub, "skills", "ai-delegator", "helper.txt");
      const content = await readFile(helperPath, "utf8");
      expect(content).toBe("helper content");
    }
  });

  it("copies skill only for specified client ids when ids is provided", async () => {
    const launchPrefix = "node dist/cli/index.js";

    const results = await copySkill(sourceDir, homeDir, launchPrefix, ["claude"]);

    expect(results).toHaveLength(1);
    expect(results[0]).toEqual({
      id: "claude",
      path: join(homeDir, ".claude", "skills", "ai-delegator"),
    });

    const claudeContent = await readFile(
      join(homeDir, ".claude", "skills", "ai-delegator", "SKILL.md"),
      "utf8"
    );
    expect(claudeContent).toContain(launchPrefix);

    await expect(
      readFile(join(homeDir, ".codex", "skills", "ai-delegator", "SKILL.md"), "utf8")
    ).rejects.toThrow();
    await expect(
      readFile(join(homeDir, ".gemini", "skills", "ai-delegator", "SKILL.md"), "utf8")
    ).rejects.toThrow();
  });

  it("copies skill for multiple specified client ids in provided order", async () => {
    const launchPrefix = "node dist/cli/index.js";

    const results = await copySkill(sourceDir, homeDir, launchPrefix, ["codex", "agy"]);

    expect(results).toHaveLength(2);
    expect(results.map((r) => r.id)).toEqual(["codex", "agy"]);

    await expect(
      readFile(join(homeDir, ".codex", "skills", "ai-delegator", "SKILL.md"), "utf8")
    ).resolves.toBeDefined();
    await expect(
      readFile(join(homeDir, ".gemini", "skills", "ai-delegator", "SKILL.md"), "utf8")
    ).resolves.toBeDefined();
    await expect(
      readFile(join(homeDir, ".claude", "skills", "ai-delegator", "SKILL.md"), "utf8")
    ).rejects.toThrow();
  });
});
