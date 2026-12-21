import { existsSync } from "node:fs";
import { mkdir, mkdtemp, realpath, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  defaultBaselineDir,
  ensureBaseline,
  findGitRoot,
  isGitRoot,
} from "../src/cli/baseline.js";
import type { CommandResult, CommandRunner } from "../src/cli/types.js";

function fakeRunner(
  responses: Record<string, CommandResult> = {},
  calls: string[] = []
): CommandRunner {
  return async (command, args) => {
    const key = [command, ...args].join(" ");
    calls.push(key);
    return (
      responses[key] ?? {
        exitCode: 0,
        stdout: "",
        stderr: "",
      }
    );
  };
}

describe("ensureBaseline", () => {
  it("clones repo when dir is missing and repo is given", async () => {
    const root = await mkdtemp(join(tmpdir(), "baseline-test-"));
    const dir = join(root, "dev");
    const repo = "https://example.com/baseline.git";
    const calls: string[] = [];
    const run = fakeRunner({}, calls);

    const result = await ensureBaseline({ dir, repo }, run);

    expect(result).toBe(await realpath(dir));
    expect(calls).toEqual([`git clone -- ${repo} ${result}`]);
  });

  it("leading-dash repo rejected with no git call and no directory created", async () => {
    const root = await mkdtemp(join(tmpdir(), "baseline-test-"));
    const dir = join(root, "dev");
    const repo = "--upload-pack=touch /tmp/pwned";
    const calls: string[] = [];
    const run = fakeRunner({}, calls);

    await expect(ensureBaseline({ dir, repo }, run)).rejects.toThrow(
      `Invalid git URL: ${repo}`
    );
    expect(calls).toEqual([]);
    expect(existsSync(dir)).toBe(false);
  });

  it("clone call includes --", async () => {
    const root = await mkdtemp(join(tmpdir(), "baseline-test-"));
    const dir = join(root, "dev");
    const repo = "https://example.com/baseline.git";
    const calls: string[] = [];
    const run = fakeRunner({}, calls);

    const result = await ensureBaseline({ dir, repo }, run);

    expect(result).toBe(await realpath(dir));
    expect(calls).toEqual([`git clone -- ${repo} ${result}`]);
  });

  it("creates dir and runs git init when dir is missing/empty and no repo is given", async () => {
    const root = await mkdtemp(join(tmpdir(), "baseline-test-"));
    const dir = join(root, "nested", "dev");
    const calls: string[] = [];
    const run = fakeRunner({}, calls);

    const result = await ensureBaseline({ dir }, run);

    expect(result).toBe(await realpath(dir));
    expect(calls).toEqual([`git -C ${result} init`]);
  });

  it("adds origin remote when dir is a git repo without origin and repo is given", async () => {
    const root = await mkdtemp(join(tmpdir(), "baseline-test-"));
    const dir = join(root, "dev");
    await mkdir(dir, { recursive: true });
    await writeFile(join(dir, "README.md"), "# dev\n", "utf8");
    const canonical = await realpath(dir);
    const repo = "https://example.com/baseline.git";
    const calls: string[] = [];
    const run = fakeRunner(
      {
        [`git -C ${canonical} rev-parse --show-toplevel`]: {
          exitCode: 0,
          stdout: `${canonical}\n`,
          stderr: "",
        },
        [`git -C ${canonical} remote get-url origin`]: {
          exitCode: 2,
          stdout: "",
          stderr: "error: No such remote 'origin'",
        },
      },
      calls
    );

    const result = await ensureBaseline({ dir, repo }, run);

    expect(result).toBe(canonical);
    expect(calls).toEqual([
      `git -C ${canonical} rev-parse --show-toplevel`,
      `git -C ${canonical} remote get-url origin`,
      `git -C ${canonical} remote add origin ${repo}`,
    ]);
  });

  it("leaves existing git repo unchanged when origin already exists or no repo is given", async () => {
    const root = await mkdtemp(join(tmpdir(), "baseline-test-"));
    const dir = join(root, "dev");
    await mkdir(dir, { recursive: true });
    await writeFile(join(dir, "README.md"), "# dev\n", "utf8");
    const symlinkDir = join(root, "dev-link");
    await symlink(dir, symlinkDir);
    const canonical = await realpath(dir);
    const calls: string[] = [];
    const run = fakeRunner(
      {
        [`git -C ${canonical} rev-parse --show-toplevel`]: {
          exitCode: 0,
          stdout: `${canonical}\n`,
          stderr: "",
        },
        [`git -C ${canonical} remote get-url origin`]: {
          exitCode: 0,
          stdout: "https://example.com/existing.git\n",
          stderr: "",
        },
      },
      calls
    );

    const withRepo = await ensureBaseline(
      { dir: `${symlinkDir}/`, repo: "https://example.com/new.git" },
      run
    );
    const withoutRepo = await ensureBaseline({ dir: `${symlinkDir}/` }, run);

    expect(withRepo).toBe(canonical);
    expect(withoutRepo).toBe(canonical);
    expect(calls).toEqual([
      `git -C ${canonical} rev-parse --show-toplevel`,
      `git -C ${canonical} remote get-url origin`,
      `git -C ${canonical} rev-parse --show-toplevel`,
    ]);
  });

  it("throws when dir is non-empty and not a git repo, making no git calls other than rev-parse", async () => {
    const root = await mkdtemp(join(tmpdir(), "baseline-test-"));
    const dir = join(root, "dev");
    await mkdir(dir, { recursive: true });
    await writeFile(join(dir, "notes.txt"), "hello\n", "utf8");
    const canonical = await realpath(dir);
    const calls: string[] = [];
    const run = fakeRunner(
      {
        [`git -C ${canonical} rev-parse --show-toplevel`]: {
          exitCode: 128,
          stdout: "",
          stderr: "fatal: not a git repository",
        },
      },
      calls
    );

    await expect(
      ensureBaseline({ dir, repo: "https://example.com/baseline.git" }, run)
    ).rejects.toThrow(
      `${canonical} is not empty and not a git repository. Pick an empty folder or a git repo (--dir DIR).`
    );

    expect(calls).toEqual([
      `git -C ${canonical} rev-parse --show-toplevel`,
    ]);
  });

  it("throws when show-toplevel returns parent path for non-empty dir and makes no remote add call", async () => {
    const root = await mkdtemp(join(tmpdir(), "baseline-test-"));
    const dir = join(root, "subdir");
    await mkdir(dir, { recursive: true });
    await writeFile(join(dir, "file.txt"), "content\n", "utf8");
    const canonical = await realpath(dir);
    const parent = await realpath(root);
    const calls: string[] = [];
    const run = fakeRunner(
      {
        [`git -C ${canonical} rev-parse --show-toplevel`]: {
          exitCode: 0,
          stdout: `${parent}\n`,
          stderr: "",
        },
      },
      calls
    );

    await expect(
      ensureBaseline({ dir, repo: "https://example.com/baseline.git" }, run)
    ).rejects.toThrow(
      `${canonical} is not empty and not a git repository. Pick an empty folder or a git repo (--dir DIR).`
    );

    expect(calls).toEqual([
      `git -C ${canonical} rev-parse --show-toplevel`,
    ]);
  });
});

describe("isGitRoot", () => {
  it("returns true when git rev-parse exits 0 and stdout matches dir", async () => {
    const root = await mkdtemp(join(tmpdir(), "gitroot-test-"));
    const dir = join(root, "repo");
    await mkdir(dir, { recursive: true });
    const canonical = await realpath(dir);
    const run = fakeRunner({
      [`git -C ${canonical} rev-parse --show-toplevel`]: {
        exitCode: 0,
        stdout: `${canonical}\n`,
        stderr: "",
      },
    });

    expect(await isGitRoot(canonical, run)).toBe(true);
  });

  it("returns false when git rev-parse exits non-zero", async () => {
    const root = await mkdtemp(join(tmpdir(), "gitroot-test-"));
    const dir = join(root, "repo");
    await mkdir(dir, { recursive: true });
    const canonical = await realpath(dir);
    const run = fakeRunner({
      [`git -C ${canonical} rev-parse --show-toplevel`]: {
        exitCode: 128,
        stdout: "",
        stderr: "fatal: not a git repository",
      },
    });

    expect(await isGitRoot(canonical, run)).toBe(false);
  });

  it("returns false when stdout is parent directory", async () => {
    const root = await mkdtemp(join(tmpdir(), "gitroot-test-"));
    const dir = join(root, "repo");
    await mkdir(dir, { recursive: true });
    const canonical = await realpath(dir);
    const parent = await realpath(root);
    const run = fakeRunner({
      [`git -C ${canonical} rev-parse --show-toplevel`]: {
        exitCode: 0,
        stdout: `${parent}\n`,
        stderr: "",
      },
    });

    expect(await isGitRoot(canonical, run)).toBe(false);
  });

  it("returns false when realpath fails", async () => {
    const run = fakeRunner({
      "git -C /nonexistent/dir rev-parse --show-toplevel": {
        exitCode: 0,
        stdout: "/nonexistent/top\n",
        stderr: "",
      },
    });

    expect(await isGitRoot("/nonexistent/dir", run)).toBe(false);
  });
});

describe("findGitRoot", () => {
  it("finds the root from a nested subfolder", async () => {
    const root = await realpath(await mkdtemp(join(tmpdir(), "findgitroot-test-")));
    const home = join(root, "home");
    const repo = join(root, "repo");
    const nested = join(repo, "a", "b", "c");
    await mkdir(join(repo, ".git"), { recursive: true });
    await writeFile(join(repo, ".git", "HEAD"), "ref: refs/heads/main\n");
    await mkdir(nested, { recursive: true });
    await mkdir(home, { recursive: true });

    expect(findGitRoot(nested, home)).toBe(repo);
  });

  it("returns undefined when the only .git is in home", async () => {
    const root = await realpath(await mkdtemp(join(tmpdir(), "findgitroot-test-")));
    const home = join(root, "home");
    const nested = join(home, "dev", "project");
    await mkdir(join(home, ".git"), { recursive: true });
    await writeFile(join(home, ".git", "HEAD"), "ref: refs/heads/main\n");
    await mkdir(nested, { recursive: true });

    expect(findGitRoot(nested, home)).toBeUndefined();
    expect(findGitRoot(home, home)).toBeUndefined();
  });

  it("returns undefined when there is no .git", async () => {
    const root = await realpath(await mkdtemp(join(tmpdir(), "findgitroot-test-")));
    const home = join(root, "home");
    const dir = join(root, "plain", "subfolder");
    await mkdir(dir, { recursive: true });
    await mkdir(home, { recursive: true });

    expect(findGitRoot(dir, home)).toBeUndefined();
  });
});

describe("defaultBaselineDir", () => {
  it("returns the git root from a subfolder and join(home, 'dev') otherwise", async () => {
    const root = await realpath(await mkdtemp(join(tmpdir(), "defaultbaseline-test-")));
    const home = join(root, "home");
    const repo = join(root, "repo");
    const nested = join(repo, "src", "cli");
    const other = join(root, "other", "folder");
    await mkdir(join(repo, ".git"), { recursive: true });
    await writeFile(join(repo, ".git", "HEAD"), "ref: refs/heads/main\n");
    await mkdir(nested, { recursive: true });
    await mkdir(other, { recursive: true });
    await mkdir(home, { recursive: true });

    expect(defaultBaselineDir(nested, home)).toBe(repo);
    expect(defaultBaselineDir(other, home)).toBe(join(home, "dev"));
  });
});
