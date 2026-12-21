import { mkdir, mkdtemp, readFile, stat, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";
import {
  runInstallFull,
  type InstallFullDeps,
  type InstallFullOptions,
} from "../src/cli/install-full.js";
import type { TargetUser } from "../src/cli/privilege.js";
import type { ClientId, CommandResult } from "../src/cli/types.js";
import type { McpAction } from "../src/cli/prompts.js";

async function createSkillSource(): Promise<string> {
  const dir = await mkdtemp(join(tmpdir(), "test-skill-source-"));
  await writeFile(
    join(dir, "SKILL.md"),
    "# ai-delegator\nRun: {{AI_DELEGATOR}} delegate",
    "utf8"
  );
  return dir;
}

type TestContext = {
  home: string;
  baselineDir: string;
  skillSource: string;
  user: TargetUser;
  opts: InstallFullOptions;
  deps: InstallFullDeps;
  logged: string[];
  calls: string[];
};

async function setupContext(): Promise<TestContext> {
  const home = await mkdtemp(join(tmpdir(), "install-full-home-"));
  const baselineDir = await mkdtemp(join(tmpdir(), "install-full-baseline-"));
  const skillSource = await createSkillSource();
  const logged: string[] = [];
  const calls: string[] = [];

  const user: TargetUser = {
    name: "testuser",
    uid: 1000,
    gid: 1000,
    home,
  };

  const opts: InstallFullOptions = {
    dir: baselineDir,
    yes: true,
    mcp: true,
  };

  const deps: InstallFullDeps = {
    platform: "linux",
    env: {
      SUDO_USER: "testuser",
      PATH: "/usr/bin:/bin",
    },
    getuid: () => 0,
    lookup: (name: string) => (name === "testuser" ? user : undefined),
    run: vi.fn(async (cmd: string, args: string[]): Promise<CommandResult> => {
      calls.push(`${cmd} ${args.join(" ")}`);
      if (cmd === "which") {
        return { exitCode: 0, stdout: `/usr/bin/${args[0]}`, stderr: "" };
      }
      if (cmd === "git") {
        return { exitCode: 0, stdout: "", stderr: "" };
      }
      return { exitCode: 0, stdout: "", stderr: "" };
    }),
    confirm: vi.fn(async () => true),
    makeTmpDir: vi.fn(async () => {
      calls.push("makeTmpDir");
      return await mkdtemp(join(tmpdir(), "install-full-tmp-"));
    }),
    skillSource,
    launchPrefix: "/usr/bin/node /dist/cli/index.js",
    runMcpInstall: vi.fn(async (_ids: ClientId[]) => {
      calls.push("runMcpInstall");
      return true;
    }),
    drop: vi.fn((_u: TargetUser) => {
      calls.push("drop");
    }),
    log: (line: string) => {
      logged.push(line);
    },
  };

  return { home, baselineDir, skillSource, user, opts, deps, logged, calls };
};

describe("runInstallFull", () => {
  it("non-linux returns false and calls nothing", async () => {
    const ctx = await setupContext();
    ctx.deps.platform = "darwin";
    const getuidSpy = vi.fn(ctx.deps.getuid);
    ctx.deps.getuid = getuidSpy;

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(false);
    expect(getuidSpy).not.toHaveBeenCalled();
    expect(ctx.deps.run).not.toHaveBeenCalled();
    expect(ctx.deps.confirm).not.toHaveBeenCalled();
    expect(ctx.deps.makeTmpDir).not.toHaveBeenCalled();
    expect(ctx.deps.drop).not.toHaveBeenCalled();
    expect(ctx.deps.runMcpInstall).not.toHaveBeenCalled();
    expect(ctx.logged.length).toBe(1);
    expect(ctx.logged[0]).toContain("Linux");
  });

  it("non-root uid returns false and calls no other dep", async () => {
    const ctx = await setupContext();
    ctx.deps.getuid = () => 1000;
    const lookupSpy = vi.fn(ctx.deps.lookup);
    ctx.deps.lookup = lookupSpy;

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(false);
    expect(lookupSpy).not.toHaveBeenCalled();
    expect(ctx.deps.run).not.toHaveBeenCalled();
    expect(ctx.deps.confirm).not.toHaveBeenCalled();
    expect(ctx.deps.makeTmpDir).not.toHaveBeenCalled();
    expect(ctx.deps.drop).not.toHaveBeenCalled();
    expect(ctx.deps.runMcpInstall).not.toHaveBeenCalled();
    expect(ctx.logged.length).toBe(1);
    expect(ctx.logged[0]).toContain("root via sudo");
  });

  it("order of calls is ensureSystemTools (via run recording 'which curl') before drop before makeTmpDir", async () => {
    const ctx = await setupContext();

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(true);
    const whichCurlIdx = ctx.calls.findIndex((c) => c.startsWith("which curl"));
    const dropIdx = ctx.calls.indexOf("drop");
    const makeTmpDirIdx = ctx.calls.indexOf("makeTmpDir");

    expect(whichCurlIdx).toBeGreaterThanOrEqual(0);
    expect(dropIdx).toBeGreaterThan(whichCurlIdx);
    expect(makeTmpDirIdx).toBeGreaterThan(dropIdx);
  });

  it("makeTmpDir is called only after drop", async () => {
    const ctx = await setupContext();
    let dropCalled = false;

    ctx.deps.drop = vi.fn(() => {
      dropCalled = true;
    });

    ctx.deps.makeTmpDir = vi.fn(async () => {
      if (!dropCalled) {
        throw new Error("makeTmpDir called before drop");
      }
      return await mkdtemp(join(tmpdir(), "install-full-tmp-"));
    });

    const result = await runInstallFull(ctx.opts, ctx.deps);
    expect(result).toBe(true);
    expect(dropCalled).toBe(true);
    expect(ctx.deps.makeTmpDir).toHaveBeenCalled();
  });

  it("a failed CLI install makes the result false but trust/skill still run", async () => {
    const ctx = await setupContext();

    ctx.deps.run = vi.fn(async (cmd: string, args: string[]): Promise<CommandResult> => {
      ctx.calls.push(`${cmd} ${args.join(" ")}`);
      if (cmd === "which") {
        if (["claude", "curl", "git"].includes(args[0])) {
          return { exitCode: 0, stdout: `/usr/bin/${args[0]}`, stderr: "" };
        }
        return { exitCode: 1, stdout: "", stderr: "" };
      }
      if (cmd === "curl") {
        return { exitCode: 1, stdout: "", stderr: "curl: (7) Failed to connect" };
      }
      if (cmd === "git") {
        return { exitCode: 0, stdout: "", stderr: "" };
      }
      return { exitCode: 0, stdout: "", stderr: "" };
    });

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(false);

    // claude was present, so trustFolder must have run for claude
    const claudeJsonPath = join(ctx.home, ".claude.json");
    const claudeJson = JSON.parse(await readFile(claudeJsonPath, "utf8"));
    expect(claudeJson.projects[ctx.baselineDir].hasTrustDialogAccepted).toBe(true);

    // skill copy must have run
    const skillPath = join(ctx.home, ".claude", "skills", "ai-delegator", "SKILL.md");
    const skillContent = await readFile(skillPath, "utf8");
    expect(skillContent).toContain(ctx.deps.launchPrefix);
  });

  it("opts.mcp false never calls runMcpInstall", async () => {
    const ctx = await setupContext();
    ctx.opts.mcp = false;

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(true);
    expect(ctx.deps.runMcpInstall).not.toHaveBeenCalled();
  });

  it("baseline throw returns false and trustFolder is not reached", async () => {
    const ctx = await setupContext();

    ctx.deps.run = vi.fn(async (cmd: string, args: string[]): Promise<CommandResult> => {
      ctx.calls.push(`${cmd} ${args.join(" ")}`);
      if (cmd === "which") {
        return { exitCode: 0, stdout: `/usr/bin/${args[0]}`, stderr: "" };
      }
      if (cmd === "git") {
        return { exitCode: 1, stdout: "", stderr: "fatal: git init failed" };
      }
      return { exitCode: 0, stdout: "", stderr: "" };
    });

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(false);

    // trustFolder should not have written any configs
    await expect(readFile(join(ctx.home, ".claude.json"), "utf8")).rejects.toThrow();
    await expect(readFile(join(ctx.home, ".codex", "config.toml"), "utf8")).rejects.toThrow();
    await expect(
      readFile(join(ctx.home, ".gemini", "antigravity-cli", "settings.json"), "utf8")
    ).rejects.toThrow();

    expect(ctx.logged.some((l) => l.includes("git init failed"))).toBe(true);
  });

  it("happy path logs pathHint if ~/.local/bin is missing from PATH, and prints Next instructions", async () => {
    const ctx = await setupContext();
    ctx.deps.env.PATH = "/usr/bin:/bin";

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(true);
    expect(
      ctx.logged.some((l) => l.includes('export PATH="$HOME/.local/bin:$PATH"'))
    ).toBe(true);
    expect(
      ctx.logged.some((l) =>
        l.includes(
          `Next: run each CLI once to log in (claude, codex login, agy), then start them from ${ctx.baselineDir}`
        )
      )
    ).toBe(true);
  });

  it("does not log pathHint if ~/.local/bin is already on PATH", async () => {
    const ctx = await setupContext();
    ctx.deps.env.PATH = `${ctx.home}/.local/bin:/usr/bin:/bin`;

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(true);
    expect(
      ctx.logged.some((l) => l.includes('export PATH="$HOME/.local/bin:$PATH"'))
    ).toBe(false);
  });

  it("ensureSystemTools failure logs and returns false without dropping privileges", async () => {
    const ctx = await setupContext();
    ctx.deps.run = vi.fn(async (cmd: string, args: string[]): Promise<CommandResult> => {
      if (cmd === "which") {
        return { exitCode: 1, stdout: "", stderr: "" }; // missing curl
      }
      return { exitCode: 1, stdout: "", stderr: "" };
    });

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(false);
    expect(ctx.deps.drop).not.toHaveBeenCalled();
    expect(ctx.logged.some((l) => l.includes("no supported package manager"))).toBe(true);
  });

  it("canRead returning false returns false, skips makeTmpDir and CLI install, and writes no trust or skill", async () => {
    const ctx = await setupContext();
    ctx.deps.canRead = vi.fn(async () => false);

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(false);
    expect(ctx.deps.canRead).toHaveBeenCalledWith(
      join(ctx.skillSource, "SKILL.md")
    );
    expect(ctx.deps.makeTmpDir).not.toHaveBeenCalled();

    const cliCalls = ctx.calls.filter(
      (c) =>
        c.startsWith("which claude") ||
        c.startsWith("which codex") ||
        c.startsWith("which agy")
    );
    expect(cliCalls).toHaveLength(0);

    await expect(readFile(join(ctx.home, ".claude.json"), "utf8")).rejects.toThrow();
    await expect(readFile(join(ctx.home, ".codex", "config.toml"), "utf8")).rejects.toThrow();
    await expect(
      readFile(join(ctx.home, ".gemini", "antigravity-cli", "settings.json"), "utf8")
    ).rejects.toThrow();

    await expect(
      readFile(
        join(ctx.home, ".claude", "skills", "ai-delegator", "SKILL.md"),
        "utf8"
      )
    ).rejects.toThrow();

    expect(ctx.logged).toContain(
      `The ai-delegator package is not readable by ${ctx.user.name}. Install it globally first: sudo npm i -g @maximus_shogun/ai-delegator@^1, then run: sudo ai-delegator install`
    );
  });

  it("fake drop that mutates PATH to prepend ~/.local/bin still results in path hint logged when pathBefore lacks it", async () => {
    const ctx = await setupContext();
    ctx.deps.env.PATH = "/usr/bin:/bin";
    ctx.deps.drop = vi.fn((u: TargetUser) => {
      ctx.deps.env.PATH = `${u.home}/.local/bin:${ctx.deps.env.PATH ?? ""}`;
    });

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(true);
    expect(
      ctx.logged.some((l) => l.includes('export PATH="$HOME/.local/bin:$PATH"'))
    ).toBe(true);
  });

  it("runDoctor returning false results in false and logs running doctor after MCP", async () => {
    const ctx = await setupContext();
    ctx.deps.runDoctor = vi.fn(async () => {
      ctx.calls.push("runDoctor");
      return false;
    });

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(false);
    expect(ctx.deps.runDoctor).toHaveBeenCalledTimes(1);
    expect(ctx.deps.runDoctor).toHaveBeenCalledWith(ctx.baselineDir, {
      agents: ["claude", "codex", "agy"],
      mcp: true,
    });
    expect(ctx.logged).toContain("Running doctor...");
    const mcpIdx = ctx.calls.indexOf("runMcpInstall");
    const doctorIdx = ctx.calls.indexOf("runDoctor");
    expect(doctorIdx).toBeGreaterThan(mcpIdx);
  });

  it("runDoctor omitted preserves unchanged behaviour", async () => {
    const ctx = await setupContext();
    expect(ctx.deps.runDoctor).toBeUndefined();

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(true);
    expect(ctx.logged.includes("Running doctor...")).toBe(false);
  });

  it("malformed ~/.claude.json causes trustFolder to throw, returns false without throwing, and tmpDir is removed", async () => {
    const ctx = await setupContext();
    await writeFile(join(ctx.home, ".claude.json"), "{ not json", "utf8");

    let createdTmpDir: string | undefined;
    const originalMakeTmpDir = ctx.deps.makeTmpDir;
    ctx.deps.makeTmpDir = vi.fn(async () => {
      const dir = await originalMakeTmpDir();
      createdTmpDir = dir;
      return dir;
    });

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(false);
    expect(createdTmpDir).toBeDefined();
    await expect(stat(createdTmpDir!)).rejects.toThrow();
    expect(ctx.logged.length).toBeGreaterThan(0);
  });

  it("prompt answers override opts (dir/agents reach the fakes)", async () => {
    const ctx = await setupContext();
    const promptBaseline = await mkdtemp(
      join(tmpdir(), "install-full-prompt-baseline-")
    );

    ctx.deps.prompt = vi.fn(async () => ({
      agents: ["codex" as ClientId],
      dir: promptBaseline,
      mcp: "skip" as McpAction,
    }));

    ctx.deps.runDoctor = vi.fn(
      async (
        _dir: string,
        _opts: { agents: ClientId[]; mcp: boolean }
      ) => true
    );

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(true);
    expect(ctx.deps.prompt).toHaveBeenCalledTimes(1);

    // dir reaches runDoctor
    expect(ctx.deps.runDoctor).toHaveBeenCalledWith(promptBaseline, {
      agents: ["codex"],
      mcp: false,
    });

    // dir reaches ensureBaseline
    const promptGitCalls = ctx.calls.filter((c) => c.includes(promptBaseline));
    expect(promptGitCalls.length).toBeGreaterThan(0);
    const origDirCalls = ctx.calls.filter((c) => c.includes(ctx.baselineDir));
    expect(origDirCalls).toHaveLength(0);

    // agents reaches CLI install: only codex checked, not claude or agy
    const whichClaude = ctx.calls.filter((c) => c.startsWith("which claude"));
    const whichAgy = ctx.calls.filter((c) => c.startsWith("which agy"));
    const whichCodex = ctx.calls.filter((c) => c.startsWith("which codex"));
    expect(whichClaude).toHaveLength(0);
    expect(whichAgy).toHaveLength(0);
    expect(whichCodex.length).toBeGreaterThan(0);

    // agents reaches copySkill: only codex skill copied
    const codexSkill = join(
      ctx.home,
      ".codex",
      "skills",
      "ai-delegator",
      "SKILL.md"
    );
    const claudeSkill = join(
      ctx.home,
      ".claude",
      "skills",
      "ai-delegator",
      "SKILL.md"
    );
    const agySkill = join(
      ctx.home,
      ".gemini",
      "skills",
      "ai-delegator",
      "SKILL.md"
    );
    await expect(readFile(codexSkill, "utf8")).resolves.toBeDefined();
    await expect(readFile(claudeSkill, "utf8")).rejects.toThrow();
    await expect(readFile(agySkill, "utf8")).rejects.toThrow();
  });

  it("prompt returning undefined returns false and calls neither makeTmpDir nor installOfficialClis' downloads", async () => {
    const ctx = await setupContext();
    ctx.deps.prompt = vi.fn(async () => undefined);

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(false);
    expect(ctx.deps.prompt).toHaveBeenCalledTimes(1);
    expect(ctx.logged).toContain("Cancelled.");
    expect(ctx.deps.makeTmpDir).not.toHaveBeenCalled();

    const whichOrCurlCalls = ctx.calls.filter(
      (c) =>
        c.startsWith("which claude") ||
        c.startsWith("which codex") ||
        c.startsWith("which agy") ||
        c.startsWith("curl")
    );
    expect(whichOrCurlCalls).toHaveLength(0);
  });

  it("agents: ['codex'] means which claude/which agy are never run", async () => {
    const ctx = await setupContext();
    ctx.opts.agents = ["codex"];

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(true);

    const whichClaude = ctx.calls.filter((c) => c.startsWith("which claude"));
    const whichAgy = ctx.calls.filter((c) => c.startsWith("which agy"));
    const whichCodex = ctx.calls.filter((c) => c.startsWith("which codex"));

    expect(whichClaude).toHaveLength(0);
    expect(whichAgy).toHaveLength(0);
    expect(whichCodex.length).toBeGreaterThan(0);
  });

  it("mcp 'remove' calls runMcpRemove with the agents and not runMcpInstall", async () => {
    const ctx = await setupContext();
    ctx.deps.runMcpRemove = vi.fn(async (_ids: ClientId[]) => {});

    ctx.deps.prompt = vi.fn(async () => ({
      agents: ["claude", "codex"] as ClientId[],
      dir: ctx.baselineDir,
      mcp: "remove" as McpAction,
    }));

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(true);
    expect(ctx.deps.runMcpRemove).toHaveBeenCalledWith(["claude", "codex"]);
    expect(ctx.deps.runMcpInstall).not.toHaveBeenCalled();
    expect(ctx.logged).toContain(
      "MCP registration removed from selected agents."
    );
  });

  it("mcp 'keep' and 'skip' call neither runMcpInstall nor runMcpRemove", async () => {
    const ctxKeep = await setupContext();
    ctxKeep.deps.runMcpRemove = vi.fn(async () => {});
    ctxKeep.deps.prompt = vi.fn(async () => ({
      agents: ["codex"] as ClientId[],
      dir: ctxKeep.baselineDir,
      mcp: "keep" as McpAction,
    }));

    const resultKeep = await runInstallFull(ctxKeep.opts, ctxKeep.deps);
    expect(resultKeep).toBe(true);
    expect(ctxKeep.deps.runMcpInstall).not.toHaveBeenCalled();
    expect(ctxKeep.deps.runMcpRemove).not.toHaveBeenCalled();

    const ctxSkip = await setupContext();
    ctxSkip.deps.runMcpRemove = vi.fn(async () => {});
    ctxSkip.deps.prompt = vi.fn(async () => ({
      agents: ["codex"] as ClientId[],
      dir: ctxSkip.baselineDir,
      mcp: "skip" as McpAction,
    }));

    const resultSkip = await runInstallFull(ctxSkip.opts, ctxSkip.deps);
    expect(resultSkip).toBe(true);
    expect(ctxSkip.deps.runMcpInstall).not.toHaveBeenCalled();
    expect(ctxSkip.deps.runMcpRemove).not.toHaveBeenCalled();
  });

  it("runDoctor receives the effective dir", async () => {
    const ctx = await setupContext();
    const effectiveDir = await mkdtemp(
      join(tmpdir(), "install-full-doctor-dir-")
    );

    ctx.deps.prompt = vi.fn(async () => ({
      agents: ["claude", "codex", "agy"] as ClientId[],
      dir: effectiveDir,
      mcp: "skip" as McpAction,
    }));

    ctx.deps.runDoctor = vi.fn(
      async (
        _dir: string,
        _opts: { agents: ClientId[]; mcp: boolean }
      ) => true
    );

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(true);
    expect(ctx.deps.runDoctor).toHaveBeenCalledWith(effectiveDir, {
      agents: ["claude", "codex", "agy"],
      mcp: false,
    });
  });

  it.each([
    { action: "install" as McpAction, expectedMcp: true },
    { action: "keep" as McpAction, expectedMcp: true },
    { action: "skip" as McpAction, expectedMcp: false },
    { action: "remove" as McpAction, expectedMcp: false },
  ])(
    "runDoctor receives {agents, mcp} for mcpAction $action -> $expectedMcp",
    async ({ action, expectedMcp }) => {
      const ctx = await setupContext();
      ctx.deps.prompt = vi.fn(async () => ({
        agents: ["codex" as ClientId],
        dir: ctx.baselineDir,
        mcp: action,
      }));
      ctx.deps.runDoctor = vi.fn(async () => true);

      const result = await runInstallFull(ctx.opts, ctx.deps);

      expect(result).toBe(true);
      expect(ctx.deps.runDoctor).toHaveBeenCalledWith(ctx.baselineDir, {
        agents: ["codex"],
        mcp: expectedMcp,
      });
    }
  );

  it("runDoctor receives {agents, mcp: false} when opts.mcp is false by default without prompt", async () => {
    const ctx = await setupContext();
    ctx.opts.mcp = false;
    ctx.deps.runDoctor = vi.fn(async () => true);

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(true);
    expect(ctx.deps.runDoctor).toHaveBeenCalledWith(ctx.baselineDir, {
      agents: ["claude", "codex", "agy"],
      mcp: false,
    });
  });

  it("runMcpInstall receives the selected agents", async () => {
    const ctx = await setupContext();
    ctx.opts.agents = ["codex", "agy"];

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(true);
    expect(ctx.deps.runMcpInstall).toHaveBeenCalledWith(["codex", "agy"]);
  });

  it("a prompt that rejects makes runInstallFull return false and log the message", async () => {
    const ctx = await setupContext();
    ctx.deps.prompt = vi.fn(async () => {
      throw new Error("Input closed before setup finished.");
    });

    const result = await runInstallFull(ctx.opts, ctx.deps);

    expect(result).toBe(false);
    expect(ctx.logged).toContain("Input closed before setup finished.");
    expect(ctx.deps.makeTmpDir).not.toHaveBeenCalled();
  });
});
