import { existsSync, statSync } from "node:fs";
import { mkdir, readdir, realpath } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import type { CommandRunner } from "./types.js";

function stripTrailingSlash(path: string): string {
  return path.length > 1 ? path.replace(/\/+$/, "") : path;
}

// A real repo has .git/HEAD; a worktree or submodule has a .git file.
export function hasGit(dir: string): boolean {
  try {
    const git = join(dir, ".git");
    return statSync(git).isFile() || existsSync(join(git, "HEAD"));
  } catch {
    return false;
  }
}

export function findGitRoot(start: string, home: string): string | undefined {
  let current = resolve(start);
  const resolvedHome = resolve(home);

  while (true) {
    if (hasGit(current)) {
      if (current === resolvedHome || current === "/") {
        return undefined;
      }
      return current;
    }
    const parent = dirname(current);
    if (parent === current) {
      break;
    }
    current = parent;
  }

  return undefined;
}

export function defaultBaselineDir(cwd: string, home: string): string {
  return findGitRoot(cwd, home) ?? join(home, "dev");
}

async function readDirEntries(dir: string): Promise<string[] | undefined> {
  try {
    return await readdir(dir);
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") {
      return undefined;
    }

    throw error;
  }
}

export async function isGitRoot(
  dir: string,
  run: CommandRunner
): Promise<boolean> {
  try {
    const res = await run("git", ["-C", dir, "rev-parse", "--show-toplevel"]);
    if (res.exitCode !== 0) {
      return false;
    }
    const stdoutTrimmed = res.stdout.trim();
    if (!stdoutTrimmed) {
      return false;
    }
    const [realTop, realDir] = await Promise.all([
      realpath(stdoutTrimmed),
      realpath(dir),
    ]);
    return stripTrailingSlash(realTop) === stripTrailingSlash(realDir);
  } catch {
    return false;
  }
}

export async function ensureBaseline(
  opts: { dir: string; repo?: string },
  run: CommandRunner
): Promise<string> {
  if (opts.repo?.startsWith("-")) {
    throw new Error(`Invalid git URL: ${opts.repo}`);
  }

  const entries = await readDirEntries(opts.dir);

  if (!entries || entries.length === 0) {
    await mkdir(opts.dir, { recursive: true });
    const resolved = stripTrailingSlash(await realpath(opts.dir));

    if (opts.repo) {
      const clone = await run("git", ["clone", "--", opts.repo, resolved]);
      if (clone.exitCode !== 0) {
        throw new Error(
          clone.stderr.trim() || clone.stdout.trim() || "git clone failed"
        );
      }
      return resolved;
    }

    const init = await run("git", ["-C", resolved, "init"]);
    if (init.exitCode !== 0) {
      throw new Error(
        init.stderr.trim() || init.stdout.trim() || "git init failed"
      );
    }
    return resolved;
  }

  const resolved = stripTrailingSlash(await realpath(opts.dir));
  if (!(await isGitRoot(resolved, run))) {
    throw new Error(
      `${resolved} is not empty and not a git repository. Pick an empty folder or a git repo (--dir DIR).`
    );
  }

  if (opts.repo) {
    const origin = await run("git", [
      "-C",
      resolved,
      "remote",
      "get-url",
      "origin",
    ]);

    if (origin.exitCode !== 0) {
      const add = await run("git", [
        "-C",
        resolved,
        "remote",
        "add",
        "origin",
        opts.repo,
      ]);
      if (add.exitCode !== 0) {
        throw new Error(
          add.stderr.trim() ||
            add.stdout.trim() ||
            "git remote add origin failed"
        );
      }
    }
  }

  return resolved;
}
