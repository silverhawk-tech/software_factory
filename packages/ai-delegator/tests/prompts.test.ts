import { describe, expect, it } from "vitest";
import {
  runSetupPrompts,
  type FolderState,
  type PromptDeps,
  type SetupPreset,
} from "../src/cli/prompts.js";
import type { ClientId } from "../src/cli/types.js";

function createScriptedDeps(
  answers: string[],
  options?: {
    defaultDir?: string;
    folderStates?: Record<string, FolderState> | FolderState;
    registeredMcp?: ClientId[];
    home?: string;
  }
) {
  const answerQueue = [...answers];
  const questions: string[] = [];
  const logs: string[] = [];

  const ask = async (q: string): Promise<string> => {
    questions.push(q);
    const next = answerQueue.shift();
    if (next === undefined) {
      throw new Error(`Unexpected ask: "${q}", queue is empty`);
    }
    return next;
  };

  const log = (l: string) => {
    logs.push(l);
  };

  const folderState = async (dir: string): Promise<FolderState> => {
    if (typeof options?.folderStates === "string") {
      return options.folderStates;
    }
    return options?.folderStates?.[dir] ?? "empty";
  };

  const deps: PromptDeps = {
    ask,
    log,
    defaultDir: options?.defaultDir ?? "/home/user/dev",
    folderState,
    registeredMcp: options?.registeredMcp ?? [],
    home: options?.home,
  };

  return { deps, questions, logs, remainingAnswers: answerQueue };
}

describe("runSetupPrompts", () => {
  it("covers all defaults", async () => {
    const { deps, questions, logs } = createScriptedDeps(["", "", "", "", ""]);
    const result = await runSetupPrompts(deps, {});

    expect(result).toEqual({
      agents: ["claude", "codex", "agy"],
      dir: "/home/user/dev",
      mcp: "skip",
    });
    expect(questions).toEqual([
      "Install which? e.g. 1,3 [Enter = all]: ",
      "Baseline folder [/home/user/dev]: ",
      "Git URL to clone into it (Enter = git init): ",
      "Also register the MCP server? [y/N]: ",
      "Proceed? [Y/n]: ",
    ]);
    expect(logs[0]).toBe("1) Claude Code  2) Codex  3) Antigravity (AGY)");
    expect(logs.some((l) => l.includes("git init"))).toBe(true);
  });

  it("covers '1,3' selection", async () => {
    const { deps, questions } = createScriptedDeps([
      "1,3",
      "",
      "https://example.com/repo.git",
      "y",
      "y",
    ]);
    const result = await runSetupPrompts(deps, {});

    expect(result).toEqual({
      agents: ["claude", "agy"],
      dir: "/home/user/dev",
      repo: "https://example.com/repo.git",
      mcp: "install",
    });
    expect(questions[0]).toBe("Install which? e.g. 1,3 [Enter = all]: ");
  });

  it("handles invalid then valid agents", async () => {
    const { deps, questions, logs } = createScriptedDeps([
      "invalid_agent",
      "1,2",
      "",
      "",
      "",
      "y",
    ]);
    const result = await runSetupPrompts(deps, {});

    expect(result?.agents).toEqual(["claude", "codex"]);
    expect(questions[0]).toBe("Install which? e.g. 1,3 [Enter = all]: ");
    expect(questions[1]).toBe("Install which? e.g. 1,3 [Enter = all]: ");
    expect(logs.some((l) => l.includes("Invalid selection"))).toBe(true);
  });

  it("rejects 'other' folder then accepts valid folder on retry", async () => {
    const { deps, questions, logs } = createScriptedDeps(
      ["", "", "/home/user/valid-dir", "", "", "y"],
      {
        defaultDir: "/home/user/invalid-dir",
        folderStates: {
          "/home/user/invalid-dir": "other",
          "/home/user/valid-dir": "empty",
        },
      }
    );
    const result = await runSetupPrompts(deps, {});

    expect(result?.dir).toBe("/home/user/valid-dir");
    expect(
      logs.some((l) =>
        l.includes("/home/user/invalid-dir is not empty and not a git repository.")
      )
    ).toBe(true);
    expect(questions[1]).toBe("Baseline folder [/home/user/invalid-dir]: ");
    expect(questions[2]).toBe("Baseline folder [/home/user/invalid-dir]: ");
  });

  it("expands ~/dev with home set", async () => {
    const { deps } = createScriptedDeps(["", "~/dev", "", "", "y"], {
      home: "/home/testuser",
    });
    const result = await runSetupPrompts(deps, {});

    expect(result?.dir).toBe("/home/testuser/dev");
  });

  describe("clone URL asked only for empty/missing", () => {
    it("skips clone URL when folderState is git", async () => {
      const { deps, questions, logs } = createScriptedDeps(["", "", "", "y"], {
        folderStates: "git",
      });
      const result = await runSetupPrompts(deps, {});

      expect(result?.repo).toBeUndefined();
      expect(
        questions.some((q) => q.includes("Git URL to clone into it"))
      ).toBe(false);
      expect(logs.some((l) => l.includes("existing repo"))).toBe(true);
      expect(questions).toEqual([
        "Install which? e.g. 1,3 [Enter = all]: ",
        "Baseline folder [/home/user/dev]: ",
        "Also register the MCP server? [y/N]: ",
        "Proceed? [Y/n]: ",
      ]);
    });

    it("asks clone URL when folderState is empty", async () => {
      const { deps, questions } = createScriptedDeps(
        ["", "", "https://example.com/app.git", "", "y"],
        {
          folderStates: "empty",
        }
      );
      const result = await runSetupPrompts(deps, {});

      expect(result?.repo).toBe("https://example.com/app.git");
      expect(
        questions.some((q) => q.includes("Git URL to clone into it"))
      ).toBe(true);
    });

    it("asks clone URL when folderState is missing", async () => {
      const { deps, questions } = createScriptedDeps(
        ["", "", "", "", "y"],
        {
          folderStates: "missing",
        }
      );
      const result = await runSetupPrompts(deps, {});

      expect(result?.repo).toBeUndefined();
      expect(
        questions.some((q) => q.includes("Git URL to clone into it"))
      ).toBe(true);
    });

    it("re-asks when git URL starts with a dash and accepts a valid one", async () => {
      const { deps, questions, logs } = createScriptedDeps([
        "",
        "",
        "--invalid-flag",
        "https://example.com/valid.git",
        "",
        "y",
      ]);
      const result = await runSetupPrompts(deps, {});

      expect(result?.repo).toBe("https://example.com/valid.git");
      expect(logs.some((l) => l.includes("Invalid git URL."))).toBe(true);
      expect(questions[2]).toBe("Git URL to clone into it (Enter = git init): ");
      expect(questions[3]).toBe("Git URL to clone into it (Enter = git init): ");
    });
  });

  it("skips questions answered by preset", async () => {
    const { deps, questions } = createScriptedDeps(["y", "y"]);
    const preset: SetupPreset = {
      agents: ["codex"],
      dir: "/preset/dir",
      repo: "https://example.com/preset.git",
    };
    const result = await runSetupPrompts(deps, preset);

    expect(result).toEqual({
      agents: ["codex"],
      dir: "/preset/dir",
      repo: "https://example.com/preset.git",
      mcp: "install",
    });
    expect(questions).toEqual([
      "Also register the MCP server? [y/N]: ",
      "Proceed? [Y/n]: ",
    ]);
  });

  it("returns undefined when preset dir is 'other'", async () => {
    const { deps, logs, questions } = createScriptedDeps([], {
      folderStates: { "/invalid/dir": "other" },
    });
    const result = await runSetupPrompts(deps, {
      agents: ["claude"],
      dir: "/invalid/dir",
    });

    expect(result).toBeUndefined();
    expect(
      logs.some((l) =>
        l.includes("/invalid/dir is not empty and not a git repository.")
      )
    ).toBe(true);
    expect(logs.some((l) => l.includes("Summary:"))).toBe(false);
    expect(questions).toHaveLength(0);
  });

  it("skips MCP questions when --no-mcp (preset.mcp === false)", async () => {
    const { deps, questions } = createScriptedDeps(["", "", "", "y"]);
    const result = await runSetupPrompts(deps, { mcp: false });

    expect(result?.mcp).toBe("skip");
    expect(questions.some((q) => q.includes("MCP"))).toBe(false);
    expect(questions).toEqual([
      "Install which? e.g. 1,3 [Enter = all]: ",
      "Baseline folder [/home/user/dev]: ",
      "Git URL to clone into it (Enter = git init): ",
      "Proceed? [Y/n]: ",
    ]);
  });

  describe("existing MCP keep/remove", () => {
    it("asks keep or remove and keeps by default on enter", async () => {
      const { deps, questions } = createScriptedDeps(
        ["", "", "", "", "y"],
        { registeredMcp: ["claude", "codex"] }
      );
      const result = await runSetupPrompts(deps, {});

      expect(result?.mcp).toBe("keep");
      expect(questions[3]).toBe(
        "ai-delegator MCP is registered in claude, codex. keep or remove? [keep]: "
      );
    });

    it("removes MCP when user enters 'remove' or 'r'", async () => {
      const { deps: deps1 } = createScriptedDeps(
        ["", "", "", "remove", "y"],
        { registeredMcp: ["claude"] }
      );
      const result1 = await runSetupPrompts(deps1, {});
      expect(result1?.mcp).toBe("remove");

      const { deps: deps2 } = createScriptedDeps(
        ["", "", "", "r", "y"],
        { registeredMcp: ["claude"] }
      );
      const result2 = await runSetupPrompts(deps2, {});
      expect(result2?.mcp).toBe("remove");
    });

    it("asks standard MCP prompt when registered MCP is for an unselected agent", async () => {
      const { deps, questions } = createScriptedDeps(
        ["1", "", "", "y", "y"], // selected: claude (1)
        { registeredMcp: ["agy"] } // agy is not selected
      );
      const result = await runSetupPrompts(deps, {});

      expect(result?.mcp).toBe("install");
      expect(questions[3]).toBe("Also register the MCP server? [y/N]: ");
    });
  });

  it("returns undefined when declining the final confirm", async () => {
    const { deps: deps1 } = createScriptedDeps(["", "", "", "", "n"]);
    const result1 = await runSetupPrompts(deps1, {});
    expect(result1).toBeUndefined();

    const { deps: deps2 } = createScriptedDeps(["", "", "", "", "no"]);
    const result2 = await runSetupPrompts(deps2, {});
    expect(result2).toBeUndefined();
  });

  describe("three bad tries return undefined", () => {
    it("returns undefined after 3 invalid agent inputs", async () => {
      const { deps, questions, logs } = createScriptedDeps([
        "bad1",
        "bad2",
        "bad3",
      ]);
      const result = await runSetupPrompts(deps, {});

      expect(result).toBeUndefined();
      expect(questions).toHaveLength(3);
      expect(questions.every((q) => q.includes("Install which?"))).toBe(true);
      expect(logs.filter((l) => l.includes("Invalid selection"))).toHaveLength(3);
    });

    it("returns undefined after 3 'other' folder inputs", async () => {
      const { deps, questions, logs } = createScriptedDeps(
        ["", "/bad1", "/bad2", "/bad3"],
        { folderStates: "other" }
      );
      const result = await runSetupPrompts(deps, {});

      expect(result).toBeUndefined();
      expect(questions).toHaveLength(4); // 1 agents + 3 folder
      expect(
        logs.filter((l) =>
          l.includes("is not empty and not a git repository.")
        )
      ).toHaveLength(3);
    });

    it("returns undefined after 3 bad git URLs", async () => {
      const { deps, questions, logs } = createScriptedDeps([
        "",
        "",
        "-bad1",
        "-bad2",
        "-bad3",
      ]);
      const result = await runSetupPrompts(deps, {});

      expect(result).toBeUndefined();
      expect(questions).toHaveLength(5);
      expect(logs.filter((l) => l.includes("Invalid git URL."))).toHaveLength(3);
    });
  });
});
