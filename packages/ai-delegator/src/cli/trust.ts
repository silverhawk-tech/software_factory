import { mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import {
  isJsonObject,
  readJsoncObject,
  readStringArray,
  setJsoncValue,
  writeJsonc,
} from "./jsonc.js";
import type { ClientId } from "./types.js";

function normaliseFolder(folder: string): string {
  return folder.replace(/\/+$/, "") || "/";
}

export async function trustFolder(
  id: ClientId,
  folder: string,
  home: string
): Promise<"added" | "already"> {
  if (/[\x00-\x1f]/.test(folder)) {
    throw new Error(
      `Folder contains control characters: ${JSON.stringify(folder)}`
    );
  }
  const norm = normaliseFolder(folder);

  switch (id) {
    case "claude": {
      const filePath = join(home, ".claude.json");
      const doc = await readJsoncObject(filePath, "Claude config");
      const projects = doc.parsed.projects;
      if (projects !== undefined && !isJsonObject(projects)) {
        throw new Error("Claude config projects must be an object");
      }
      const existing = projects?.[norm];
      if (existing !== undefined && !isJsonObject(existing)) {
        throw new Error(`Claude config projects["${norm}"] must be an object`);
      }
      if (existing?.hasTrustDialogAccepted === true) {
        return "already";
      }
      const nextRaw = setJsoncValue(
        doc.raw,
        ["projects", norm, "hasTrustDialogAccepted"],
        true
      );
      await writeJsonc(filePath, nextRaw);
      return "added";
    }

    case "codex": {
      const filePath = join(home, ".codex", "config.toml");
      let raw = "";
      try {
        raw = await readFile(filePath, "utf8");
      } catch (error) {
        if ((error as NodeJS.ErrnoException).code !== "ENOENT") {
          throw error;
        }
      }
      const header = `[projects.${JSON.stringify(norm)}]`;
      const lines = raw.split(/\r?\n/);
      const headerIdx = lines.findIndex((l) => l.trim() === header);
      if (headerIdx !== -1) {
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
          return "already";
        }
        throw new Error(
          `${header} already exists in ${filePath} with a different trust_level; edit it manually`
        );
      }
      const nextRaw = `${raw}\n${header}\ntrust_level = "trusted"\n`;
      await mkdir(dirname(filePath), { recursive: true });
      await writeFile(filePath, nextRaw, "utf8");
      return "added";
    }

    case "agy": {
      const filePath = join(
        home,
        ".gemini",
        "antigravity-cli",
        "settings.json"
      );
      const doc = await readJsoncObject(filePath, "Antigravity CLI settings");
      const trusted = readStringArray(
        doc.parsed.trustedWorkspaces,
        "Antigravity trustedWorkspaces"
      );
      if (trusted.includes(norm)) {
        return "already";
      }
      const nextRaw = setJsoncValue(
        doc.raw,
        ["trustedWorkspaces"],
        [...trusted, norm]
      );
      await writeJsonc(filePath, nextRaw);
      return "added";
    }
  }
}
