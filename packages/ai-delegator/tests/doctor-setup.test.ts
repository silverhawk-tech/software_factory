import { mkdir, mkdtemp, readFile, realpath, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { describe, expect, it } from "vitest";
import { checkUserSetup } from "../src/cli/doctor-setup.js";
import { getSkillDir } from "../src/cli/skill-copy.js";
import { trustFolder } from "../src/cli/trust.js";
import type { ClientId, CommandResult, CommandRunner } from "../src/cli/types.js";

function makeFakeRun(exitCode: number = 0): {
  run: CommandRunner;
  calls: { command: string; args: string[] }[];
} {
  const calls: { command: string; args: string[] }[] = [];
  const run: CommandRunner = async (
    command: string,
    args: string[]
  ): Promise<CommandResult> => {
    calls.push({ command, args });
    const dir = args[0] === "-C" ? args[1] : "";
    return {
      exitCode,
      stdout: exitCode === 0 ? `${dir}\n` : "",
      stderr: exitCode === 0 ? "" : "fatal: not a git repository",
    };
  };
  return { run, calls };
}

describe("checkUserSetup", () => {
  describe("baseline", () => {
    it("reports healthy when git rev-parse exits 0", async () => {
      const home = await mkdtemp(join(tmpdir(), "setup-home-"));
      const repo = await realpath(await mkdtemp(join(tmpdir(), "setup-repo-")));
      const fake = makeFakeRun(0);
      const results = await checkUserSetup({
        baseline: repo,
        home,
        present: [],
        run: fake.run,
      });

      expect(fake.calls).toEqual([
        {
          command: "git",
          args: ["-C", repo, "rev-parse", "--show-toplevel"],
        },
      ]);
      const baseline = results.find((r) => r.label === "Baseline");
      expect(baseline).toEqual({
        label: "Baseline",
        status: "healthy",
        message: `${repo} is a git repository`,
      });
    });

    it("reports unhealthy when git rev-parse exits non-zero", async () => {
      const home = await mkdtemp(join(tmpdir(), "setup-home-"));
      const fake = makeFakeRun(128);
      const results = await checkUserSetup({
        baseline: "/home/user/not-a-repo",
        home,
        present: [],
        run: fake.run,
      });

      const baseline = results.find((r) => r.label === "Baseline");
      expect(baseline).toEqual({
        label: "Baseline",
        status: "unhealthy",
        message: "/home/user/not-a-repo is not a git repository",
      });
    });

    it("checks healthy when baseline is a symlink to a trusted temp dir", async () => {
      const root = await mkdtemp(join(tmpdir(), "setup-symlink-"));
      const realDir = join(root, "real-repo");
      await mkdir(realDir, { recursive: true });
      const symlinkDir = join(root, "symlink-repo");
      await symlink(realDir, symlinkDir);

      const home = await mkdtemp(join(tmpdir(), "setup-home-"));
      await trustFolder("codex", realDir, home);

      const fake = makeFakeRun(0);
      const results = await checkUserSetup({
        baseline: symlinkDir,
        home,
        present: ["codex"],
        run: fake.run,
      });

      const canonical = await realpath(realDir);
      const baseline = results.find((r) => r.label === "Baseline");
      expect(baseline).toEqual({
        label: "Baseline",
        status: "healthy",
        message: `${canonical} is a git repository`,
      });

      const trust = results.find((r) => r.label === "codex trust");
      expect(trust).toEqual({
        label: "codex trust",
        status: "healthy",
        message: `${canonical} is trusted`,
      });
    });
  });

  describe("trust formats", () => {
    describe("claude (~/.claude.json)", () => {
      it("reports healthy when project is trusted", async () => {
        const home = await mkdtemp(join(tmpdir(), "setup-home-"));
        const configFile = join(home, ".claude.json");
        await writeFile(
          configFile,
          JSON.stringify({
            projects: {
              "/home/user/repo": {
                hasTrustDialogAccepted: true,
              },
            },
          }),
          "utf8"
        );

        const fake = makeFakeRun(0);
        const results = await checkUserSetup({
          baseline: "/home/user/repo",
          home,
          present: ["claude"],
          run: fake.run,
        });

        const trust = results.find((r) => r.label === "claude trust");
        expect(trust?.status).toBe("healthy");
      });

      it("reports unhealthy when config file is missing", async () => {
        const home = await mkdtemp(join(tmpdir(), "setup-home-"));
        const fake = makeFakeRun(0);
        const results = await checkUserSetup({
          baseline: "/home/user/repo",
          home,
          present: ["claude"],
          run: fake.run,
        });

        const trust = results.find((r) => r.label === "claude trust");
        expect(trust?.status).toBe("unhealthy");
      });

      it("reports unhealthy when folder is not listed or not accepted", async () => {
        const home = await mkdtemp(join(tmpdir(), "setup-home-"));
        const configFile = join(home, ".claude.json");
        await writeFile(
          configFile,
          JSON.stringify({
            projects: {
              "/other/repo": {
                hasTrustDialogAccepted: true,
              },
              "/home/user/repo": {
                hasTrustDialogAccepted: false,
              },
            },
          }),
          "utf8"
        );

        const fake = makeFakeRun(0);
        const results = await checkUserSetup({
          baseline: "/home/user/repo",
          home,
          present: ["claude"],
          run: fake.run,
        });

        const trust = results.find((r) => r.label === "claude trust");
        expect(trust?.status).toBe("unhealthy");
      });
    });

    describe("codex (~/.codex/config.toml)", () => {
      it("reports healthy when folder is trusted", async () => {
        const home = await mkdtemp(join(tmpdir(), "setup-home-"));
        const configFile = join(home, ".codex", "config.toml");
        await mkdir(dirname(configFile), { recursive: true });
        await writeFile(
          configFile,
          `model = "o3"\n\n[projects."/home/user/repo"]\ntrust_level = "trusted"\n`,
          "utf8"
        );

        const fake = makeFakeRun(0);
        const results = await checkUserSetup({
          baseline: "/home/user/repo",
          home,
          present: ["codex"],
          run: fake.run,
        });

        const trust = results.find((r) => r.label === "codex trust");
        expect(trust?.status).toBe("healthy");
      });

      it("reports unhealthy when config file is missing", async () => {
        const home = await mkdtemp(join(tmpdir(), "setup-home-"));
        const fake = makeFakeRun(0);
        const results = await checkUserSetup({
          baseline: "/home/user/repo",
          home,
          present: ["codex"],
          run: fake.run,
        });

        const trust = results.find((r) => r.label === "codex trust");
        expect(trust?.status).toBe("unhealthy");
      });

      it("reports unhealthy when folder is not listed or not trusted", async () => {
        const home = await mkdtemp(join(tmpdir(), "setup-home-"));
        const configFile = join(home, ".codex", "config.toml");
        await mkdir(dirname(configFile), { recursive: true });
        await writeFile(
          configFile,
          `[projects."/other/folder"]\ntrust_level = "trusted"\n\n[projects."/home/user/repo"]\ntrust_level = "untrusted"\n`,
          "utf8"
        );

        const fake = makeFakeRun(0);
        const results = await checkUserSetup({
          baseline: "/home/user/repo",
          home,
          present: ["codex"],
          run: fake.run,
        });

        const trust = results.find((r) => r.label === "codex trust");
        expect(trust?.status).toBe("unhealthy");
      });

      it("path with a double quote is written escaped and round-trips as healthy in checkUserSetup", async () => {
        const home = await mkdtemp(join(tmpdir(), "setup-home-"));
        const baseDir = await mkdtemp(join(tmpdir(), "setup-quote-"));
        const folderWithQuote = join(baseDir, 'repo"quote');
        await mkdir(folderWithQuote, { recursive: true });

        await trustFolder("codex", folderWithQuote, home);

        const configFile = join(home, ".codex", "config.toml");
        const text = await readFile(configFile, "utf8");
        expect(text).toContain(`[projects.${JSON.stringify(folderWithQuote)}]`);

        const fake = makeFakeRun(0);
        const results = await checkUserSetup({
          baseline: folderWithQuote,
          home,
          present: ["codex"],
          run: fake.run,
        });

        const trust = results.find((r) => r.label === "codex trust");
        expect(trust).toEqual({
          label: "codex trust",
          status: "healthy",
          message: `${folderWithQuote} is trusted`,
        });
      });
    });

    describe("agy (~/.gemini/antigravity-cli/settings.json)", () => {
      it("reports healthy when folder is listed in trustedWorkspaces", async () => {
        const home = await mkdtemp(join(tmpdir(), "setup-home-"));
        const configFile = join(
          home,
          ".gemini",
          "antigravity-cli",
          "settings.json"
        );
        await mkdir(dirname(configFile), { recursive: true });
        await writeFile(
          configFile,
          `{\n  // agy comment\n  "trustedWorkspaces": ["/home/user/repo"]\n}\n`,
          "utf8"
        );

        const fake = makeFakeRun(0);
        const results = await checkUserSetup({
          baseline: "/home/user/repo",
          home,
          present: ["agy"],
          run: fake.run,
        });

        const trust = results.find((r) => r.label === "agy trust");
        expect(trust?.status).toBe("healthy");
      });

      it("reports unhealthy when config file is missing", async () => {
        const home = await mkdtemp(join(tmpdir(), "setup-home-"));
        const fake = makeFakeRun(0);
        const results = await checkUserSetup({
          baseline: "/home/user/repo",
          home,
          present: ["agy"],
          run: fake.run,
        });

        const trust = results.find((r) => r.label === "agy trust");
        expect(trust?.status).toBe("unhealthy");
      });

      it("reports unhealthy when folder is not in trustedWorkspaces", async () => {
        const home = await mkdtemp(join(tmpdir(), "setup-home-"));
        const configFile = join(
          home,
          ".gemini",
          "antigravity-cli",
          "settings.json"
        );
        await mkdir(dirname(configFile), { recursive: true });
        await writeFile(
          configFile,
          JSON.stringify({
            trustedWorkspaces: ["/other/path"],
          }),
          "utf8"
        );

        const fake = makeFakeRun(0);
        const results = await checkUserSetup({
          baseline: "/home/user/repo",
          home,
          present: ["agy"],
          run: fake.run,
        });

        const trust = results.find((r) => r.label === "agy trust");
        expect(trust?.status).toBe("unhealthy");
      });
    });

    it("strips trailing slashes when checking trust", async () => {
      const home = await mkdtemp(join(tmpdir(), "setup-home-"));
      const claudeFile = join(home, ".claude.json");
      await writeFile(
        claudeFile,
        JSON.stringify({
          projects: {
            "/home/user/repo": {
              hasTrustDialogAccepted: true,
            },
          },
        }),
        "utf8"
      );

      const fake = makeFakeRun(0);
      const results = await checkUserSetup({
        baseline: "/home/user/repo///",
        home,
        present: ["claude"],
        run: fake.run,
      });

      const trust = results.find((r) => r.label === "claude trust");
      expect(trust?.status).toBe("healthy");
    });
  });

  describe("skill", () => {
    const clients: ClientId[] = ["claude", "codex", "agy"];

    for (const id of clients) {
      describe(id, () => {
        it("reports healthy when SKILL.md exists without placeholder", async () => {
          const home = await mkdtemp(join(tmpdir(), `setup-home-${id}-`));
          const skillDir = getSkillDir(id, home);
          await mkdir(skillDir, { recursive: true });
          await writeFile(
            join(skillDir, "SKILL.md"),
            "# ai-delegator\nRun node /path/to/dist/cli/index.js\n",
            "utf8"
          );

          const fake = makeFakeRun(0);
          const results = await checkUserSetup({
            baseline: "/home/user/repo",
            home,
            present: [id],
            run: fake.run,
          });

          const skill = results.find((r) => r.label === `${id} skill`);
          expect(skill?.status).toBe("healthy");
        });

        it("reports unhealthy when SKILL.md is missing", async () => {
          const home = await mkdtemp(join(tmpdir(), `setup-home-${id}-`));
          const fake = makeFakeRun(0);
          const results = await checkUserSetup({
            baseline: "/home/user/repo",
            home,
            present: [id],
            run: fake.run,
          });

          const skill = results.find((r) => r.label === `${id} skill`);
          expect(skill?.status).toBe("unhealthy");
          expect(skill?.message?.toLowerCase()).toContain("missing");
        });

        it("reports unhealthy when SKILL.md contains unreplaced placeholder", async () => {
          const home = await mkdtemp(join(tmpdir(), `setup-home-${id}-`));
          const skillDir = getSkillDir(id, home);
          await mkdir(skillDir, { recursive: true });
          await writeFile(
            join(skillDir, "SKILL.md"),
            "# ai-delegator\nRun {{AI_DELEGATOR}} delegate\n",
            "utf8"
          );

          const fake = makeFakeRun(0);
          const results = await checkUserSetup({
            baseline: "/home/user/repo",
            home,
            present: [id],
            run: fake.run,
          });

          const skill = results.find((r) => r.label === `${id} skill`);
          expect(skill?.status).toBe("unhealthy");
          expect(skill?.message?.toLowerCase()).toContain("unreplaced placeholder");
        });
      });
    }
  });

  describe("multiple present clients", () => {
    it("returns results for baseline, trust, and skill for all present clients", async () => {
      const home = await mkdtemp(join(tmpdir(), "setup-home-multi-"));
      const fake = makeFakeRun(0);
      const results = await checkUserSetup({
        baseline: "/home/user/repo",
        home,
        present: ["claude", "codex", "agy"],
        run: fake.run,
      });

      expect(results.map((r) => r.label)).toEqual([
        "Baseline",
        "claude trust",
        "codex trust",
        "agy trust",
        "claude skill",
        "codex skill",
        "agy skill",
      ]);
    });
  });
});
