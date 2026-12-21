import { mkdir, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { readJsoncObject } from "../src/cli/jsonc.js";
import { removeMcpRegistrations } from "../src/cli/mcp-remove.js";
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

describe("removeMcpRegistrations", () => {
  it("removes ai-delegator key and preserves other servers and comments in AGY config", async () => {
    const home = await mkdtemp(join(tmpdir(), "mcp-remove-"));
    const configDir = join(home, ".gemini", "config");
    await mkdir(configDir, { recursive: true });
    const configPath = join(configDir, "mcp_config.json");
    const initialContent = `{\n  // Top-level MCP configuration comment\n  "mcpServers": {\n    // Other server comment\n    "github": {\n      "command": "gh",\n      "args": ["mcp"]\n    },\n    // ai-delegator comment\n    "ai-delegator": {\n      "command": "ai-delegator",\n      "args": ["serve"]\n    }\n  }\n}\n`;
    await writeFile(configPath, initialContent, "utf8");

    const calls: string[] = [];
    const run = fakeRunner({}, calls);
    const results = await removeMcpRegistrations(run, home, ["agy"]);

    expect(results).toEqual([{ id: "agy", removed: true }]);
    expect(calls).toEqual([]);

    const rawUpdated = await readFile(configPath, "utf8");
    expect(rawUpdated).toContain("// Top-level MCP configuration comment");
    expect(rawUpdated).toContain("// Other server comment");
    expect(rawUpdated).toContain('"github"');
    expect(rawUpdated).not.toContain('"ai-delegator"');

    const doc = await readJsoncObject<{
      mcpServers?: Record<string, unknown>;
    }>(configPath, "Antigravity MCP config");
    expect(doc.parsed.mcpServers?.["ai-delegator"]).toBeUndefined();
    expect(doc.parsed.mcpServers?.github).toEqual({
      command: "gh",
      args: ["mcp"],
    });
  });

  it("returns removed false when AGY config file is missing without creating it", async () => {
    const home = await mkdtemp(join(tmpdir(), "mcp-remove-"));
    const calls: string[] = [];
    const run = fakeRunner({}, calls);
    const results = await removeMcpRegistrations(run, home, ["agy"]);

    expect(results).toEqual([{ id: "agy", removed: false }]);
    expect(calls).toEqual([]);

    const configPath = join(home, ".gemini", "config", "mcp_config.json");
    await expect(readFile(configPath, "utf8")).rejects.toMatchObject({
      code: "ENOENT",
    });
  });

  it("returns removed false when ai-delegator key is missing in AGY config", async () => {
    const home = await mkdtemp(join(tmpdir(), "mcp-remove-"));
    const configDir = join(home, ".gemini", "config");
    await mkdir(configDir, { recursive: true });
    const configPath = join(configDir, "mcp_config.json");
    const initialContent = `{\n  "mcpServers": {\n    "github": {\n      "command": "gh"\n    }\n  }\n}\n`;
    await writeFile(configPath, initialContent, "utf8");

    const calls: string[] = [];
    const run = fakeRunner({}, calls);
    const results = await removeMcpRegistrations(run, home, ["agy"]);

    expect(results).toEqual([{ id: "agy", removed: false }]);
    expect(calls).toEqual([]);

    const content = await readFile(configPath, "utf8");
    expect(content).toBe(initialContent);
  });

  it("calls both user and local scopes for claude and returns removed true if either exits 0", async () => {
    const calls: string[] = [];
    const run = fakeRunner(
      {
        "claude mcp remove --scope user ai-delegator": {
          exitCode: 0,
          stdout: "",
          stderr: "",
        },
        "claude mcp remove --scope local ai-delegator": {
          exitCode: 1,
          stdout: "",
          stderr: "Not found",
        },
      },
      calls
    );

    const results = await removeMcpRegistrations(run, "/fake/home", ["claude"]);

    expect(results).toEqual([{ id: "claude", removed: true }]);
    expect(calls).toEqual([
      "claude mcp remove --scope user ai-delegator",
      "claude mcp remove --scope local ai-delegator",
    ]);
  });

  it("calls both scopes for claude when user scope fails and local scope succeeds", async () => {
    const calls: string[] = [];
    const run = fakeRunner(
      {
        "claude mcp remove --scope user ai-delegator": {
          exitCode: 1,
          stdout: "",
          stderr: "Not found",
        },
        "claude mcp remove --scope local ai-delegator": {
          exitCode: 0,
          stdout: "",
          stderr: "",
        },
      },
      calls
    );

    const results = await removeMcpRegistrations(run, "/fake/home", ["claude"]);

    expect(results).toEqual([{ id: "claude", removed: true }]);
    expect(calls).toEqual([
      "claude mcp remove --scope user ai-delegator",
      "claude mcp remove --scope local ai-delegator",
    ]);
  });

  it("returns removed false for claude when both scopes fail", async () => {
    const calls: string[] = [];
    const run = fakeRunner(
      {
        "claude mcp remove --scope user ai-delegator": {
          exitCode: 1,
          stdout: "",
          stderr: "Not found",
        },
        "claude mcp remove --scope local ai-delegator": {
          exitCode: 1,
          stdout: "",
          stderr: "Not found",
        },
      },
      calls
    );

    const results = await removeMcpRegistrations(run, "/fake/home", ["claude"]);

    expect(results).toEqual([{ id: "claude", removed: false }]);
    expect(calls).toEqual([
      "claude mcp remove --scope user ai-delegator",
      "claude mcp remove --scope local ai-delegator",
    ]);
  });

  it("returns removed false when codex command fails", async () => {
    const calls: string[] = [];
    const run = fakeRunner(
      {
        "codex mcp remove ai-delegator": {
          exitCode: 1,
          stdout: "",
          stderr: "Failed",
        },
      },
      calls
    );

    const results = await removeMcpRegistrations(run, "/fake/home", ["codex"]);

    expect(results).toEqual([{ id: "codex", removed: false }]);
    expect(calls).toEqual(["codex mcp remove ai-delegator"]);
  });

  it("returns removed true when codex command exits 0", async () => {
    const calls: string[] = [];
    const run = fakeRunner(
      {
        "codex mcp remove ai-delegator": {
          exitCode: 0,
          stdout: "",
          stderr: "",
        },
      },
      calls
    );

    const results = await removeMcpRegistrations(run, "/fake/home", ["codex"]);

    expect(results).toEqual([{ id: "codex", removed: true }]);
    expect(calls).toEqual(["codex mcp remove ai-delegator"]);
  });

  it("preserves results in order of ids and handles notFound/runner errors without throwing", async () => {
    const home = await mkdtemp(join(tmpdir(), "mcp-remove-"));
    const calls: string[] = [];
    const run: CommandRunner = async (cmd, args) => {
      calls.push([cmd, ...args].join(" "));
      if (cmd === "codex") {
        return { exitCode: 127, stdout: "", stderr: "", notFound: true };
      }
      if (cmd === "claude") {
        throw new Error("runner exploded");
      }
      return { exitCode: 0, stdout: "", stderr: "" };
    };

    const results = await removeMcpRegistrations(run, home, [
      "codex",
      "agy",
      "claude",
    ]);

    expect(results).toEqual([
      { id: "codex", removed: false },
      { id: "agy", removed: false },
      { id: "claude", removed: false },
    ]);
    expect(calls).toEqual([
      "codex mcp remove ai-delegator",
      "claude mcp remove --scope user ai-delegator",
      "claude mcp remove --scope local ai-delegator",
    ]);
  });

  it("never touches AGY settings or permissions files", async () => {
    const home = await mkdtemp(join(tmpdir(), "mcp-remove-"));
    const configDir = join(home, ".gemini", "config");
    const settingsDir = join(home, ".gemini", "antigravity-cli");
    await mkdir(configDir, { recursive: true });
    await mkdir(settingsDir, { recursive: true });

    const configPath = join(configDir, "mcp_config.json");
    const settingsPath = join(settingsDir, "settings.json");

    await writeFile(
      configPath,
      JSON.stringify({
        mcpServers: {
          "ai-delegator": { command: "test" },
        },
      }),
      "utf8"
    );
    const settingsContent = JSON.stringify({
      permissions: {
        allow: ["mcp(ai-delegator/*)"],
      },
    });
    await writeFile(settingsPath, settingsContent, "utf8");

    const run = fakeRunner();
    const results = await removeMcpRegistrations(run, home, ["agy"]);

    expect(results).toEqual([{ id: "agy", removed: true }]);
    const finalSettings = await readFile(settingsPath, "utf8");
    expect(finalSettings).toBe(settingsContent);
  });
});
