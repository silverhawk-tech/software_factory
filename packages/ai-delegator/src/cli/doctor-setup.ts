import { readFile, realpath, stat } from "node:fs/promises";
import { join, resolve } from "node:path";
import { isGitRoot } from "./baseline.js";
import type { DoctorResult } from "./doctor.js";
import { readJsoncObject } from "./jsonc.js";
import { getSkillDir } from "./skill-copy.js";
import type { ClientId, CommandRunner } from "./types.js";

function normaliseFolder(folder: string): string {
  return folder.replace(/\/+$/, "") || "/";
}

async function fileExists(filePath: string): Promise<boolean> {
  try {
    const s = await stat(filePath);
    return s.isFile();
  } catch {
    return false;
  }
}

async function checkTrust(
  id: ClientId,
  normFolder: string,
  home: string
): Promise<DoctorResult> {
  const label = `${id} trust`;
  try {
    switch (id) {
      case "claude": {
        const filePath = join(home, ".claude.json");
        if (!(await fileExists(filePath))) {
          return {
            label,
            status: "unhealthy",
            message: `config file missing: ${filePath}`,
          };
        }
        const doc = await readJsoncObject<{
          projects?: Record<string, { hasTrustDialogAccepted?: boolean }>;
        }>(filePath, "Claude config");
        const projects = doc.parsed.projects;
        const entry =
          projects && typeof projects === "object"
            ? projects[normFolder]
            : undefined;
        if (
          entry &&
          typeof entry === "object" &&
          entry.hasTrustDialogAccepted === true
        ) {
          return {
            label,
            status: "healthy",
            message: `${normFolder} is trusted`,
          };
        }
        return {
          label,
          status: "unhealthy",
          message: `${normFolder} is not trusted in ${filePath}`,
        };
      }

      case "codex": {
        const filePath = join(home, ".codex", "config.toml");
        if (!(await fileExists(filePath))) {
          return {
            label,
            status: "unhealthy",
            message: `config file missing: ${filePath}`,
          };
        }
        const raw = await readFile(filePath, "utf8");
        const lines = raw.split(/\r?\n/);
        const targetHeader = `[projects.${JSON.stringify(normFolder)}]`;
        const headerIdx = lines.findIndex((l) => l.trim() === targetHeader);
        if (headerIdx === -1) {
          return {
            label,
            status: "unhealthy",
            message: `${normFolder} is not trusted in ${filePath}`,
          };
        }
        let isTrusted = false;
        for (let i = headerIdx + 1; i < lines.length; i++) {
          const trimmed = lines[i].trim();
          if (trimmed.startsWith("[")) {
            break;
          }
          if (
            trimmed === 'trust_level = "trusted"' ||
            trimmed.replace(/\s*=\s*/, " = ") === 'trust_level = "trusted"'
          ) {
            isTrusted = true;
            break;
          }
        }
        if (isTrusted) {
          return {
            label,
            status: "healthy",
            message: `${normFolder} is trusted`,
          };
        }
        return {
          label,
          status: "unhealthy",
          message: `${normFolder} is not trusted in ${filePath}`,
        };
      }

      case "agy": {
        const filePath = join(
          home,
          ".gemini",
          "antigravity-cli",
          "settings.json"
        );
        if (!(await fileExists(filePath))) {
          return {
            label,
            status: "unhealthy",
            message: `config file missing: ${filePath}`,
          };
        }
        const doc = await readJsoncObject<{
          trustedWorkspaces?: unknown;
        }>(filePath, "Antigravity CLI settings");
        const trusted = doc.parsed.trustedWorkspaces;
        if (Array.isArray(trusted) && trusted.includes(normFolder)) {
          return {
            label,
            status: "healthy",
            message: `${normFolder} is trusted`,
          };
        }
        return {
          label,
          status: "unhealthy",
          message: `${normFolder} is not trusted in ${filePath}`,
        };
      }
    }
  } catch (error) {
    return {
      label,
      status: "unhealthy",
      message: error instanceof Error ? error.message : String(error),
    };
  }
}

async function checkSkill(id: ClientId, home: string): Promise<DoctorResult> {
  const label = `${id} skill`;
  const skillPath = join(getSkillDir(id, home), "SKILL.md");
  try {
    const content = await readFile(skillPath, "utf8");
    if (content.includes("{{AI_DELEGATOR}}")) {
      return {
        label,
        status: "unhealthy",
        message: `SKILL.md contains unreplaced placeholder {{AI_DELEGATOR}}: ${skillPath}`,
      };
    }
    return {
      label,
      status: "healthy",
      message: `${skillPath} is installed`,
    };
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") {
      return {
        label,
        status: "unhealthy",
        message: `SKILL.md is missing: ${skillPath}`,
      };
    }
    return {
      label,
      status: "unhealthy",
      message: error instanceof Error ? error.message : String(error),
    };
  }
}

export async function checkUserSetup(opts: {
  baseline: string;
  home: string;
  present: ClientId[];
  run: CommandRunner;
}): Promise<DoctorResult[]> {
  const results: DoctorResult[] = [];

  let resolvedBaseline: string;
  try {
    resolvedBaseline = await realpath(opts.baseline);
  } catch {
    resolvedBaseline = resolve(opts.baseline);
  }

  const isGit = await isGitRoot(resolvedBaseline, opts.run);

  if (isGit) {
    results.push({
      label: "Baseline",
      status: "healthy",
      message: `${resolvedBaseline} is a git repository`,
    });
  } else {
    results.push({
      label: "Baseline",
      status: "unhealthy",
      message: `${resolvedBaseline} is not a git repository`,
    });
  }

  const normBaseline = normaliseFolder(resolvedBaseline);

  for (const id of opts.present) {
    results.push(await checkTrust(id, normBaseline, opts.home));
  }

  for (const id of opts.present) {
    results.push(await checkSkill(id, opts.home));
  }

  return results;
}
