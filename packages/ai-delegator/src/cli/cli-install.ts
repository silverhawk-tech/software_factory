import { existsSync, statSync } from "node:fs";
import { join } from "node:path";
import type { ClientId, CommandRunner } from "./types.js";

export type CliInstallSpec = {
  id: ClientId;
  binary: string;
  url: string;
  shell: "bash" | "sh";
};

export const CLI_INSTALLS: CliInstallSpec[] = [
  {
    id: "claude",
    binary: "claude",
    url: "https://claude.ai/install.sh",
    shell: "bash",
  },
  {
    id: "codex",
    binary: "codex",
    url: "https://chatgpt.com/codex/install.sh",
    shell: "sh",
  },
  {
    id: "agy",
    binary: "agy",
    url: "https://antigravity.google/cli/install.sh",
    shell: "bash",
  },
];

export type CliInstallDeps = {
  run: CommandRunner;
  download?: (url: string, dest: string) => Promise<void>;
  confirm: (question: string) => Promise<boolean>;
  yes: boolean;
  tmpDir: string;
  log: (l: string) => void;
  only?: ClientId[];
};

export type CliInstallResult = {
  id: ClientId;
  status: "present" | "installed" | "declined" | "failed";
  message?: string;
};

export function defaultDownload(
  run: CommandRunner
): (url: string, dest: string) => Promise<void> {
  return async (url: string, dest: string): Promise<void> => {
    const res = await run("curl", ["-fsSL", "-o", dest, url]);
    if (res.exitCode !== 0) {
      throw new Error(
        res.stderr.trim() || `curl failed with exit code ${res.exitCode}`
      );
    }
  };
}

export async function installOfficialClis(
  deps: CliInstallDeps
): Promise<CliInstallResult[]> {
  const download = deps.download ?? defaultDownload(deps.run);
  const results: CliInstallResult[] = [];

  for (const spec of CLI_INSTALLS) {
    if (deps.only && !deps.only.includes(spec.id)) {
      continue;
    }

    const check = await deps.run("which", [spec.binary]);
    if (check.exitCode === 0) {
      results.push({ id: spec.id, status: "present" });
      continue;
    }

    const dest = join(deps.tmpDir, `${spec.id}-install.sh`);
    try {
      await download(spec.url, dest);
      if (existsSync(dest) && statSync(dest).size === 0) {
        throw new Error(`Downloaded installer for ${spec.id} is empty`);
      }
    } catch (error) {
      results.push({
        id: spec.id,
        status: "failed",
        message: error instanceof Error ? error.message : String(error),
      });
      continue;
    }

    deps.log(`Install script for ${spec.id}: ${spec.url} (${dest})`);

    if (!deps.yes) {
      const accepted = await deps.confirm(
        `Run official ${spec.id} installer from ${spec.url}?`
      );
      if (!accepted) {
        results.push({ id: spec.id, status: "declined" });
        continue;
      }
    }

    const installRes = await deps.run(spec.shell, [dest]);
    if (installRes.exitCode !== 0) {
      results.push({
        id: spec.id,
        status: "failed",
        message:
          installRes.stderr.trim() ||
          `Installer exited with code ${installRes.exitCode}`,
      });
      continue;
    }

    results.push({ id: spec.id, status: "installed" });
  }

  return results;
}

export function pathHint(pathEnv: string, home: string): string | undefined {
  const target = `${home.replace(/\/+$/, "")}/.local/bin`;
  const entries = pathEnv
    .split(":")
    .map((entry) => entry.replace(/\/+$/, ""))
    .filter(Boolean);

  if (entries.includes(target)) {
    return undefined;
  }

  return 'export PATH="$HOME/.local/bin:$PATH"';
}
