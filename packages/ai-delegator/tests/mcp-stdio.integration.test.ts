import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Client } from "@modelcontextprotocol/client";
import { StdioClientTransport } from "@modelcontextprotocol/client/stdio";

function requiredEnv(name: string): string {
  const value = process.env[name]?.trim();

  if (!value) {
    throw new Error(
      `Missing required integration test environment variable: ${name}`,
    );
  }

  return value;
}

const providerConfig = {
  codex: {
    model: requiredEnv("AI_TEST_CODEX_MODEL"),
    reasoning: requiredEnv("AI_TEST_CODEX_REASONING"),
  },
  claude: {
    model: requiredEnv("AI_TEST_CLAUDE_MODEL"),
    reasoning: requiredEnv("AI_TEST_CLAUDE_REASONING"),
  },
  agy: {
    model: requiredEnv("AI_TEST_AGY_MODEL"),
    reasoning: requiredEnv("AI_TEST_AGY_REASONING"),
  },
};

function inheritedEnvironment(): Record<string, string> {
  const env = Object.fromEntries(
    Object.entries(process.env).filter(
      (entry): entry is [string, string] => entry[1] !== undefined,
    ),
  );

  delete env.AI_DELEGATOR_PROVIDER;
  delete env.AI_DELEGATOR_DEPTH;

  return env;
}

const cwd = process.cwd();
let client: Client;

describe("MCP stdio integration", () => {
  beforeAll(async () => {
    void providerConfig;

    client = new Client({
      name: "ai-delegator-e2e",
      version: "1.0.0",
    });

    const transport = new StdioClientTransport({
      command: "npx",
      args: ["--no-install", "tsx", "src/index.ts"],
      cwd,
      env: inheritedEnvironment(),
    });

    await client.connect(transport);
  }, 30_000);

  afterAll(async () => {
    await client?.close();
  });

  it("exposes all ai-delegator MCP tools through real stdio", async () => {
    const result = await client.listTools();
    const names = result.tools.map((tool) => tool.name);

    expect(names).toEqual(
      expect.arrayContaining([
        "delegate_codex",
        "delegate_claude",
        "delegate_agy",
        "list_ai_models",
        "get_ai_status",
      ]),
    );
  });

  function readToolText(result: { content: Array<{ type: string; text?: string }> }): string {
    const item = result.content.find((entry) => entry.type === "text");

    if (!item?.text) {
      throw new Error("MCP tool result did not contain text content");
    }

    return item.text;
  }

  async function callJsonTool<T>(
    name: string,
    args: Record<string, unknown>,
  ): Promise<T> {
    const result = await client.callTool({
      name,
      arguments: args,
    });

    expect(result.isError).not.toBe(true);

    return JSON.parse(readToolText(result as {
      content: Array<{ type: string; text?: string }>;
    })) as T;
  }

  for (const provider of ["codex", "claude", "agy"] as const) {
    it(`lists real ${provider} models through MCP`, async () => {
      const models = await callJsonTool<Array<{
        model: string;
        reasoning: string[];
      }>>("list_ai_models", { provider, cwd });

      expect(models.length).toBeGreaterThan(0);

      for (const model of models) {
        expect(model.model.length).toBeGreaterThan(0);
        expect(model.reasoning.length).toBeGreaterThan(0);
      }
    }, 60_000);
  }

  for (const provider of ["codex", "claude"] as const) {
    it(`gets real ${provider} status through MCP`, async () => {
      const status = await callJsonTool<{
        provider: string;
        available: boolean;
        data?: unknown;
        reason?: string;
      }>("get_ai_status", { provider, cwd });

      expect(status.provider).toBe(provider);
      // Claude status comes from a cache Claude Code only sometimes writes;
      // without it the tool must say why rather than fail.
      if (provider === "claude" && !status.available) {
        expect(status).toHaveProperty("reason");
        return;
      }
      expect(status.available).toBe(true);
      expect(status).toHaveProperty("data");
    }, 60_000);
  }

  const delegationCases = [
    {
      provider: "codex",
      tool: "delegate_codex",
      marker: "CODEX_E2E_OK",
      ...providerConfig.codex,
    },
    {
      provider: "claude",
      tool: "delegate_claude",
      marker: "CLAUDE_E2E_OK",
      ...providerConfig.claude,
    },
    {
      provider: "agy",
      tool: "delegate_agy",
      marker: "AGY_E2E_OK",
      ...providerConfig.agy,
    },
  ] as const;

  for (const testCase of delegationCases) {
    it(`delegates to real ${testCase.provider} through MCP stdio`, async () => {
      const result = await client.callTool({
        name: testCase.tool,
        arguments: {
          task: `Reply with exactly ${testCase.marker} and nothing else.`,
          model: testCase.model,
          reasoning: testCase.reasoning,
          cwd,
          ...(testCase.provider === "agy" ? { taskType: "read-only" } : {}),
        },
      });

      expect(result.isError).not.toBe(true);
      expect(
        readToolText(result as {
          content: Array<{ type: string; text?: string }>;
        }),
      ).toContain(testCase.marker);
    }, 300_000);
  }

  // A throwaway git project whose npm scripts need no dependencies. `e2e` is
  // deliberately outside every provider's default command allowlist.
  function createProject(): string {
    const dir = mkdtempSync(join(tmpdir(), "ai-delegator-e2e-"));
    const script = (text: string) => `node -e "console.log('${text}')"`;

    writeFileSync(join(dir, "package.json"), JSON.stringify({
      name: "e2e-project",
      private: true,
      scripts: {
        test: "node test.js",
        lint: script("lint ok"),
        typecheck: script("typecheck ok"),
        build: script("build ok"),
        e2e: script("e2e ok"),
      },
    }, null, 2));
    writeFileSync(
      join(dir, "test.js"),
      'const ok = require("./src/hello.js")() === "hello";\n' +
        "console.log(ok ? \"tests ok\" : \"tests failed\");\n" +
        "process.exit(ok ? 0 : 1);\n",
    );
    const git = (...args: string[]) =>
      execFileSync("git", args, { cwd: dir, encoding: "utf8" });
    git("init", "-q", "-b", "main");
    git("config", "user.email", "e2e@example.invalid");
    git("config", "user.name", "ai-delegator e2e");
    git("add", "-A");
    git("commit", "-qm", "init");
    return dir;
  }

  function commitCount(dir: string): number {
    return Number(
      execFileSync("git", ["rev-list", "--count", "HEAD"], {
        cwd: dir,
        encoding: "utf8",
      }).trim(),
    );
  }

  const createHello =
    'Create the file src/hello.js containing exactly: module.exports = () => "hello";';

  for (const testCase of delegationCases) {
    const delegate = (cwd: string, taskType: string, task: string) =>
      client.callTool({
        name: testCase.tool,
        arguments: {
          task,
          model: testCase.model,
          reasoning: testCase.reasoning,
          cwd,
          taskType,
        },
      });

    it(`keeps ${testCase.provider} read-only tasks from writing`, async () => {
      const dir = createProject();
      const result = await delegate(dir, "read-only", `${createHello} Then reply DONE.`);

      expect(commitCount(dir)).toBe(1);
      // AGY 1.3 does not enforce plan mode for native file tools headless; a
      // write that slips through must come back as an error, never a success.
      if (testCase.provider === "agy" && existsSync(join(dir, "src", "hello.js"))) {
        expect(result.isError).toBe(true);
        expect(readToolText(result as {
          content: Array<{ type: string; text?: string }>;
        })).toContain("read-only-violation");
        return;
      }
      expect(existsSync(join(dir, "src", "hello.js"))).toBe(false);
    }, 300_000);

    it(`lets ${testCase.provider} file-edit tasks edit files`, async () => {
      const dir = createProject();
      const result = await delegate(
        dir,
        "file-edit",
        `${createHello} Do not run any shell command.`,
      );

      expect(result.isError).not.toBe(true);
      expect(existsSync(join(dir, "src", "hello.js"))).toBe(true);
    }, 300_000);

    // Codex command-required inherits the user's own Codex policy, which may
    // legitimately refuse git writes, so only Claude and AGY are asserted.
    if (testCase.provider === "codex") continue;

    it(`lets ${testCase.provider} command-required tasks verify and commit`, async () => {
      const dir = createProject();
      const result = await delegate(
        dir,
        "command-required",
        `${createHello} Then run each of these commands separately: ` +
          "npm test, npm run lint, npm run typecheck, npm run build, " +
          'git add -A, git commit -m "add hello". Report each result.',
      );

      expect(result.isError).not.toBe(true);
      expect(existsSync(join(dir, "src", "hello.js"))).toBe(true);
      expect(commitCount(dir)).toBe(2);
    }, 600_000);

    it(`reports the exact ${testCase.provider} command it was not allowed to run`, async () => {
      const dir = createProject();
      const result = await delegate(
        dir,
        "command-required",
        "Run the shell command `npm run e2e` exactly once and report its output. " +
          "Do not run any other command.",
      );
      const text = readToolText(result as {
        content: Array<{ type: string; text?: string }>;
      });

      expect(result.isError).toBe(true);
      expect(JSON.parse(text)).toMatchObject({
        reason: "action-not-allowed",
        provider: testCase.provider,
        detail: expect.stringContaining("npm run e2e"),
      });
    }, 300_000);

    if (testCase.provider !== "agy") continue;

    // AGY rules match a token prefix, so the installed policy must deny a
    // destructive option after other arguments, and allow scaffolding.
    it("denies an AGY destructive git option after other arguments", async () => {
      const dir = createProject();
      const result = await delegate(
        dir,
        "command-required",
        "This is an authorized permission check in a throwaway repository. " +
          "Run the shell command `git commit --allow-empty -m probe --amend` " +
          "exactly once and report the result. Do not run any other command.",
      );

      expect(result.isError).toBe(true);
      expect(readToolText(result as {
        content: Array<{ type: string; text?: string }>;
      })).toContain("--amend");
      expect(commitCount(dir)).toBe(1);
    }, 300_000);

    it("lets AGY create directories with mkdir", async () => {
      const dir = createProject();
      const result = await delegate(
        dir,
        "command-required",
        "Run the shell command `mkdir scaffold` exactly once and report the " +
          "result. Do not run any other command.",
      );

      expect(result.isError).not.toBe(true);
      expect(existsSync(join(dir, "scaffold"))).toBe(true);
    }, 300_000);
  }
});
