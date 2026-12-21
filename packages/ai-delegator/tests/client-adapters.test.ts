import { mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { createCodexAdapter } from "../src/cli/clients/codex.js";
import { configureCodexToolPolicy } from "../src/cli/codex-policy.js";
import {
  CLAUDE_MCP_PERMISSION,
  createClaudeAdapter,
} from "../src/cli/clients/claude.js";
import {
  AGY_DEPRECATED_ALLOW_RULES,
  AGY_DEPRECATED_DENY_RULES,
  AGY_GITHUB_MCP_TOOLS,
  AGY_GITHUB_MCP_URL,
  AGY_REQUIRED_ALLOW_RULES,
  AGY_REQUIRED_DENY_RULES,
  createAgyAdapter,
} from "../src/cli/clients/agy.js";
import type { CommandResult, CommandRunner } from "../src/cli/types.js";

const launchCommand = [
  "npx",
  "-y",
  "example-delegator@1.1.1",
  "serve",
];

function fakeRunner(
  responses: Record<string, CommandResult>,
  calls: string[] = []
): CommandRunner {
  return async (command, args) => {
    const key = [command, ...args].join(" ");
    calls.push(key);
    return (
      responses[key] ?? {
        exitCode: 1,
        stdout: "",
        stderr: `unexpected command: ${key}`,
      }
    );
  };
}

function currentClaudeRegistration(): CommandResult {
  return {
    exitCode: 0,
    stdout:
      "Scope: User\nai-delegator\ncommand: npx\nargs: -y example-delegator@1.1.1 serve",
    stderr: "",
  };
}

describe("client adapters", () => {
  it("detects a missing executable", async () => {
    const runner = fakeRunner({
      "codex --version": {
        exitCode: 127,
        stdout: "",
        stderr: "",
        notFound: true,
      },
    });
    const adapter = createCodexAdapter(runner, launchCommand);

    await expect(adapter.detect()).resolves.toBe(false);
  });

  it("leaves a current Codex registration unchanged", async () => {
    const calls: string[] = [];
    const runner = fakeRunner(
      {
        "codex mcp get ai-delegator": {
          exitCode: 0,
          stdout:
            "ai-delegator\ncommand: npx\nargs: -y example-delegator@1.1.1 serve",
          stderr: "",
        },
      },
      calls
    );
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-codex-"));
    const configPath = join(dir, "config.toml");
    const adapter = createCodexAdapter(runner, launchCommand, configPath);

    await adapter.configure();

    expect(calls).toEqual(["codex mcp get ai-delegator"]);
    expect(await readFile(configPath, "utf8")).toContain(
      'direct_only_tool_namespaces = ["mcp__ai_delegator"]'
    );
  });

  it("summarizes Codex MCP details without exposing environment values", async () => {
    const runner = fakeRunner({
      "codex mcp get ai-delegator": {
        exitCode: 0,
        stdout:
          "ai-delegator\nenabled: true\ntransport: stdio\ncommand: npx\nargs: -y example-delegator@1.1.1 serve\ncwd: -\nenv: SECRET_TOKEN=hidden\nremove: codex mcp remove ai-delegator",
        stderr: "",
      },
    });
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-codex-"));
    const configPath = join(dir, "config.toml");
    await configureCodexToolPolicy(configPath);
    const adapter = createCodexAdapter(runner, launchCommand, configPath);

    await expect(adapter.inspect()).resolves.toEqual({
      configured: true,
      current: true,
      detail: "MCP + tool exposure + read-only approvals configured",
      details: [
        "enabled: true",
        "transport: stdio",
        "command: npx",
        "tool exposure: configured",
        "read-only approvals: configured",
      ],
    });
  });

  it("keeps stale Codex diagnostics actionable without exposing args", async () => {
    const runner = fakeRunner({
      "codex mcp get ai-delegator": {
        exitCode: 0,
        stdout:
          "ai-delegator\nenabled: true\ntransport: stdio\ncommand: npx\nargs: -y example-delegator@1.0.0 serve\nenv: SECRET_TOKEN=hidden",
        stderr: "",
      },
    });
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-codex-"));
    const configPath = join(dir, "config.toml");
    await configureCodexToolPolicy(configPath);
    const adapter = createCodexAdapter(runner, launchCommand, configPath);

    await expect(adapter.inspect()).resolves.toEqual({
      configured: true,
      current: false,
      detail: "MCP registration is stale",
      details: [
        "enabled: true",
        "transport: stdio",
        "command: npx",
        "expected command: npx",
        "tool exposure: configured",
        "read-only approvals: configured",
      ],
    });
  });

  it("replaces a stale Claude user MCP and merges the required permission", async () => {
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-"));
    const settingsPath = join(dir, "settings.json");
    const calls: string[] = [];

    await writeFile(
      settingsPath,
      JSON.stringify({
        model: "sonnet",
        permissions: {
          allow: ["Bash(npm test)"],
          deny: ["Bash(rm -rf *)"],
        },
      })
    );

    const runner: CommandRunner = async (command, args) => {
      const key = [command, ...args].join(" ");
      calls.push(key);

      if (key === "claude mcp get ai-delegator") {
        return {
          exitCode: 0,
          stdout:
            "Scope: User\nai-delegator\ncommand: npx\nargs: -y example-delegator@1.0.0 serve",
          stderr: "",
        };
      }

      if (
        key === "claude mcp remove --scope local ai-delegator" ||
        key === "claude mcp remove --scope user ai-delegator"
      ) {
        return { exitCode: 0, stdout: "", stderr: "" };
      }

      if (
        key ===
        "claude mcp add --scope user ai-delegator -- npx -y example-delegator@1.1.1 serve"
      ) {
        return { exitCode: 0, stdout: "Added", stderr: "" };
      }

      return { exitCode: 1, stdout: "", stderr: key };
    };

    const adapter = createClaudeAdapter(
      runner,
      launchCommand,
      settingsPath
    );
    await adapter.configure();

    expect(calls).toContain("claude mcp remove --scope local ai-delegator");
    expect(calls).toContain("claude mcp remove --scope user ai-delegator");
    expect(calls).toContain(
      "claude mcp add --scope user ai-delegator -- npx -y example-delegator@1.1.1 serve"
    );

    const settings = JSON.parse(await readFile(settingsPath, "utf8"));
    expect(settings.model).toBe("sonnet");
    expect(settings.permissions.deny).toEqual(["Bash(rm -rf *)"]);
    expect(settings.permissions.allow).toEqual([
      "Bash(npm test)",
      CLAUDE_MCP_PERMISSION,
    ]);
  });

  it("adds a missing Claude MCP permission without re-registering a current MCP", async () => {
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-"));
    const settingsPath = join(dir, "settings.json");
    const calls: string[] = [];
    await writeFile(
      settingsPath,
      JSON.stringify({ permissions: { allow: ["Bash(npm test)"] } })
    );

    const runner = fakeRunner(
      {
        "claude mcp get ai-delegator": currentClaudeRegistration(),
      },
      calls
    );
    const adapter = createClaudeAdapter(
      runner,
      launchCommand,
      settingsPath
    );

    await expect(adapter.inspect()).resolves.toMatchObject({
      configured: false,
      current: false,
    });
    await adapter.configure();
    await expect(adapter.inspect()).resolves.toMatchObject({
      configured: true,
      current: true,
    });

    expect(calls.every((call) => !call.includes("mcp remove"))).toBe(true);
    expect(calls.every((call) => !call.includes("mcp add"))).toBe(true);
  });

  it("fails safely on malformed Claude settings before changing MCP registration", async () => {
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-"));
    const settingsPath = join(dir, "settings.json");
    const calls: string[] = [];
    await writeFile(settingsPath, "{ malformed");

    const adapter = createClaudeAdapter(
      fakeRunner({}, calls),
      launchCommand,
      settingsPath
    );

    await expect(adapter.configure()).rejects.toThrow(
      "Claude settings is not valid JSONC"
    );
    expect(calls).toEqual([]);
    expect(await readFile(settingsPath, "utf8")).toBe("{ malformed");
  });

  it("writes AGY MCP, policy, and GitHub MCP while preserving unrelated config", async () => {
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-"));
    const configPath = join(dir, "mcp_config.json");
    const settingsPath = join(dir, "settings.json");
    const calls: string[] = [];

    await writeFile(
      configPath,
      JSON.stringify({
        mcpServers: {
          markitdown: {
            command: "markitdown-mcp",
            args: [],
          },
          github: {
            serverUrl: "https://old.example.invalid/",
            disabled: true,
            headers: {
              Authorization: "Bearer test-token",
              "X-MCP-Toolsets": "all",
              "X-Custom": "keep",
            },
          },
        },
        customTopLevel: true,
      })
    );
    await writeFile(
      settingsPath,
      JSON.stringify({
        allowNonWorkspaceAccess: true,
        enableTelemetry: false,
        permissions: {
          allow: [
            "custom-allow",
            "unsandboxed(npm test)",
            "command(regex:git .*)",
            "command(regex:npm run (build|lint|test|typecheck))",
            "command(regex:git (status|diff|log|show|add|commit|fetch|checkout|switch|restore|rev-parse)( .*)?)",
            "command(regex:git branch( .*)?)",
            "command(regex:git push( .*)?)",
            "command(git push)",
            "command(git pull --ff-only)",
            "command(git fetch)",
            "command(New-Item -ItemType Directory)",
            "command(git switch)",
          ],
          deny: [
            "custom-deny",
            "command(git commit --amend)",
            "command(regex:git push .*-f( |$).*)",
          ],
          ask: ["custom-ask"],
        },
        trustedWorkspaces: ["C:\\work"],
      })
    );

    const runner = fakeRunner(
      {
        "agy --version": { exitCode: 0, stdout: "1.2.12", stderr: "" },
      },
      calls
    );

    const adapter = createAgyAdapter(
      runner,
      launchCommand,
      configPath,
      settingsPath
    );

    await expect(adapter.detect()).resolves.toBe(true);
    await adapter.configure();
    await expect(adapter.inspect()).resolves.toMatchObject({
      configured: true,
      current: true,
    });

    const config = JSON.parse(await readFile(configPath, "utf8"));
    const settings = JSON.parse(await readFile(settingsPath, "utf8"));

    expect(config.customTopLevel).toBe(true);
    expect(config.mcpServers.markitdown).toEqual({
      command: "markitdown-mcp",
      args: [],
    });
    expect(config.mcpServers["ai-delegator"]).toEqual({
      command: "npx",
      args: [
        "-y",
        "example-delegator@1.1.1",
        "serve",
      ],
    });
    expect(config.mcpServers.github.serverUrl).toBe(
      AGY_GITHUB_MCP_URL
    );
    expect(config.mcpServers.github.disabled).toBe(false);
    expect(config.mcpServers.github.headers.Authorization).toBe(
      "Bearer test-token"
    );
    expect(config.mcpServers.github.headers["X-MCP-Tools"]).toBe(
      AGY_GITHUB_MCP_TOOLS
    );
    expect(config.mcpServers.github.headers["X-MCP-Toolsets"]).toBeUndefined();
    expect(config.mcpServers.github.headers["X-Custom"]).toBe("keep");

    expect(settings.allowNonWorkspaceAccess).toBe(true);
    expect(settings.enableTelemetry).toBe(false);
    expect(settings.trustedWorkspaces).toEqual(["C:\\work"]);
    expect(settings.permissions.ask).toEqual(["custom-ask"]);
    expect(settings.permissions.allow).toContain("custom-allow");
    expect(settings.permissions.deny).toContain("custom-deny");
    for (const rule of AGY_REQUIRED_ALLOW_RULES) {
      expect(settings.permissions.allow).toContain(rule);
    }
    expect(settings.permissions.allow).toContain("command(npm test)");
    expect(settings.permissions.allow).not.toContain("command(git checkout)");
    expect(settings.permissions.allow).not.toContain("command(git pull --ff-only)");
    expect(settings.permissions.allow).not.toContain("command(git push)");
    expect(settings.permissions.allow).toContain("command(gh pr create)");
    expect(settings.permissions.deny).toContain("command(git rebase)");
    expect(settings.permissions.deny).toContain("command(git checkout .)");
    expect(settings.permissions.deny).toContain(
      "command(regex:git checkout .* -- .*)"
    );
    expect(settings.permissions.deny).toEqual(expect.arrayContaining([
      "command(regex:git commit (--am.*))",
      "command(regex:git commit .* .* (--am.*))",
    ]));
    for (const rule of AGY_REQUIRED_DENY_RULES) {
      expect(settings.permissions.deny).toContain(rule);
    }
    for (const rule of AGY_DEPRECATED_ALLOW_RULES) {
      expect(settings.permissions.allow).not.toContain(rule);
    }
    for (const rule of AGY_DEPRECATED_DENY_RULES) {
      expect(settings.permissions.deny).not.toContain(rule);
    }
    expect(settings.permissions.allow).toContain("command(mkdir)");
    expect(settings.permissions.allow).not.toContain("command(Get-Content)");
    expect(settings.permissions.allow).not.toContain("command(New-Item)");
    expect(settings.permissions.allow).not.toContain("command(npm install)");
    expect(settings.permissions.allow).not.toContain("command(npx)");
    expect(
      settings.permissions.allow.some((rule: string) =>
        rule.includes("npm --prefix")
      )
    ).toBe(false);
    expect(settings.permissions.allow).not.toContain("command(npm ci)");
    expect(calls).toEqual(["agy --version"]);
  });

  it("preserves user-owned broad AGY rules but reports them unsafe", async () => {
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-"));
    const configPath = join(dir, "mcp_config.json");
    const settingsPath = join(dir, "settings.json");

    await writeFile(
      configPath,
      JSON.stringify({
        mcpServers: {
          github: {
            headers: {
              Authorization: "Bearer test-token",
            },
          },
        },
      })
    );
    await writeFile(
      settingsPath,
      JSON.stringify({
        permissions: {
          allow: [
            "command(git)",
            "command(gh)",
            "command(rm)",
            "command(regex:.*)",
            "command(regex:git push.*)",
            "command(regex:git (push|reset).+)",
            "custom-allow",
          ],
        },
      })
    );

    const adapter = createAgyAdapter(
      fakeRunner({}),
      launchCommand,
      configPath,
      settingsPath
    );

    await adapter.configure();

    const settings = JSON.parse(await readFile(settingsPath, "utf8"));
    expect(settings.permissions.allow).toContain("command(git)");
    expect(settings.permissions.allow).toContain("command(gh)");
    expect(settings.permissions.allow).toContain("command(rm)");
    expect(settings.permissions.allow).toContain("command(regex:.*)");
    expect(settings.permissions.allow).toContain(
      "command(regex:git push.*)"
    );
    expect(settings.permissions.allow).toContain(
      "command(regex:git (push|reset).+)"
    );
    expect(settings.permissions.allow).toContain("custom-allow");

    const inspection = await adapter.inspect();
    expect(inspection.current).toBe(false);
    expect(inspection.detail).toContain("unsafe broad AGY allow rule present");
    expect(inspection.detail).toContain("command(git)");
    expect(inspection.detail).toContain("command(gh)");
    expect(inspection.detail).toContain("command(rm)");
    expect(inspection.detail).toContain("command(regex:.*)");
    expect(inspection.detail).toContain("command(regex:git push.*)");
    expect(inspection.detail).toContain(
      "command(regex:git (push|reset).+)"
    );
  });

  it("reports AGY policy stale while deprecated broad Git allow remains", async () => {
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-"));
    const configPath = join(dir, "mcp_config.json");
    const settingsPath = join(dir, "settings.json");

    await writeFile(
      configPath,
      JSON.stringify({
        mcpServers: {
          "ai-delegator": {
            command: "npx",
            args: [
              "-y",
              "example-delegator@1.1.1",
              "serve",
            ],
          },
          github: {
            disabled: false,
            serverUrl: AGY_GITHUB_MCP_URL,
            headers: {
              Authorization: "Bearer test-token",
              "X-MCP-Tools": AGY_GITHUB_MCP_TOOLS,
            },
          },
        },
      })
    );
    await writeFile(
      settingsPath,
      JSON.stringify({
        permissions: {
          allow: [
            ...AGY_REQUIRED_ALLOW_RULES,
            "command(regex:git .*)",
          ],
          deny: [...AGY_REQUIRED_DENY_RULES],
        },
      })
    );

    const adapter = createAgyAdapter(
      fakeRunner({}),
      launchCommand,
      configPath,
      settingsPath
    );

    await expect(adapter.inspect()).resolves.toMatchObject({
      current: false,
      detail: expect.stringContaining("AGY allow/deny policy missing or stale"),
    });
  });

  it("accepts AGY JSONC comments and trailing commas while preserving comments", async () => {
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-"));
    const configPath = join(dir, "mcp_config.json");
    const settingsPath = join(dir, "settings.json");

    const original = `{
  // keep this comment
  "mcpServers": {
    "markitdown": {
      "command": "markitdown-mcp",
      "args": [],
    },
    "github": {
      "serverUrl": "https://old.example/",
      "headers": {
        "Authorization": "Bearer test-token",
      },
    },
  },
}
`;

    await writeFile(configPath, original);
    await writeFile(settingsPath, "{}\n");

    const adapter = createAgyAdapter(
      fakeRunner({}),
      launchCommand,
      configPath,
      settingsPath
    );

    await adapter.configure();

    const updated = await readFile(configPath, "utf8");

    expect(updated).toContain("// keep this comment");
    expect(updated).toContain('"markitdown"');
    expect(updated).toContain('"ai-delegator"');
    await expect(adapter.inspect()).resolves.toMatchObject({
      configured: true,
      current: true,
    });
  });

  it("creates AGY config and policy files when they do not exist", async () => {
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-"));
    const configPath = join(dir, "nested", "mcp_config.json");
    const settingsPath = join(dir, "other", "settings.json");
    const adapter = createAgyAdapter(
      fakeRunner({}),
      launchCommand,
      configPath,
      settingsPath
    );

    await adapter.configure();

    const config = JSON.parse(await readFile(configPath, "utf8"));
    const settings = JSON.parse(await readFile(settingsPath, "utf8"));

    expect(config.mcpServers["ai-delegator"]).toEqual({
      command: "npx",
      args: [
        "-y",
        "example-delegator@1.1.1",
        "serve",
      ],
    });
    expect(config.mcpServers.github.serverUrl).toBe(AGY_GITHUB_MCP_URL);
    expect(config.mcpServers.github.headers["X-MCP-Tools"]).toBe(
      AGY_GITHUB_MCP_TOOLS
    );
    expect(config.mcpServers.github.headers.Authorization).toBeUndefined();
    expect(settings.permissions.allow).toEqual(
      expect.arrayContaining([...AGY_REQUIRED_ALLOW_RULES])
    );
    expect(settings.permissions.deny).toEqual(
      expect.arrayContaining([...AGY_REQUIRED_DENY_RULES])
    );
  });

  it("reports AGY unhealthy when the GitHub MCP PAT is missing", async () => {
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-"));
    const configPath = join(dir, "mcp_config.json");
    const settingsPath = join(dir, "settings.json");
    const adapter = createAgyAdapter(
      fakeRunner({}),
      launchCommand,
      configPath,
      settingsPath
    );

    await adapter.configure();

    await expect(adapter.inspect()).resolves.toMatchObject({
      current: false,
      detail: expect.stringContaining("GitHub MCP PAT missing"),
    });
  });

  it("is idempotent after AGY configuration is current", async () => {
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-"));
    const configPath = join(dir, "mcp_config.json");
    const settingsPath = join(dir, "settings.json");

    await writeFile(
      configPath,
      JSON.stringify({
        mcpServers: {
          github: {
            headers: {
              Authorization: "Bearer test-token",
            },
          },
        },
      })
    );
    await writeFile(settingsPath, "{}\n");

    const adapter = createAgyAdapter(
      fakeRunner({}),
      launchCommand,
      configPath,
      settingsPath
    );

    await adapter.configure();
    const firstConfig = await readFile(configPath, "utf8");
    const firstSettings = await readFile(settingsPath, "utf8");

    await adapter.configure();

    expect(await readFile(configPath, "utf8")).toBe(firstConfig);
    expect(await readFile(settingsPath, "utf8")).toBe(firstSettings);
  });

  it("fails safely on malformed AGY GitHub headers before writing files", async () => {
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-"));
    const configPath = join(dir, "mcp_config.json");
    const settingsPath = join(dir, "settings.json");

    await writeFile(
      configPath,
      JSON.stringify({
        mcpServers: {
          github: {
            headers: "not-an-object",
          },
        },
      })
    );
    await writeFile(settingsPath, "{}\n");

    const adapter = createAgyAdapter(
      fakeRunner({}),
      launchCommand,
      configPath,
      settingsPath
    );

    const beforeConfig = await readFile(configPath, "utf8");
    const beforeSettings = await readFile(settingsPath, "utf8");

    await expect(adapter.configure()).rejects.toThrow(
      "Antigravity GitHub MCP headers must be an object"
    );
    expect(await readFile(configPath, "utf8")).toBe(beforeConfig);
    expect(await readFile(settingsPath, "utf8")).toBe(beforeSettings);
  });

  it("fails safely on malformed AGY settings before writing MCP config", async () => {
    const dir = await mkdtemp(join(tmpdir(), "ai-delegator-"));
    const configPath = join(dir, "mcp_config.json");
    const settingsPath = join(dir, "settings.json");
    await writeFile(
      configPath,
      JSON.stringify({
        mcpServers: {
          keep: { command: "keep", args: [] },
        },
      })
    );
    await writeFile(settingsPath, "{ malformed");

    const adapter = createAgyAdapter(
      fakeRunner({}),
      launchCommand,
      configPath,
      settingsPath
    );

    const before = await readFile(configPath, "utf8");
    await expect(adapter.configure()).rejects.toThrow(
      "Antigravity CLI settings is not valid JSONC"
    );
    expect(await readFile(configPath, "utf8")).toBe(before);
    expect(await readFile(settingsPath, "utf8")).toBe("{ malformed");
  });
});
