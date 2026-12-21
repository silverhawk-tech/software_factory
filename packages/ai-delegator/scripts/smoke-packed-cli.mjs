import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { Client } from "@modelcontextprotocol/client";
import { StdioClientTransport } from "@modelcontextprotocol/client/stdio";

const npmCli = process.env.npm_execpath;

function runNpm(args, options) {
  if (npmCli) {
    return execFileSync(process.execPath, [npmCli, ...args], options);
  }

  if (process.platform === "win32") {
    return execFileSync(
      process.env.ComSpec ?? "cmd.exe",
      ["/d", "/s", "/c", "npm", ...args],
      options,
    );
  }

  return execFileSync("npm", args, options);
}
const root = process.cwd();
const temp = mkdtempSync(join(tmpdir(), "ai-delegator-packed-"));
let tarball;
let client;

function withTimeout(promise, label, ms = 20_000) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => {
      timer = setTimeout(
        () => reject(new Error(`${label} timed out after ${ms}ms`)),
        ms,
      );
    }),
  ]).finally(() => clearTimeout(timer));
}

try {
  const packOutput = runNpm(
    ["pack", "--json", "--silent"],
    { cwd: root, encoding: "utf8" },
  );
  const packed = JSON.parse(packOutput);
  const filename = packed?.[0]?.filename;

  if (!filename) {
    throw new Error("npm pack did not return a package filename");
  }

  tarball = resolve(root, filename);

  runNpm(
    [
      "install",
      "--ignore-scripts",
      "--no-audit",
      "--no-fund",
      tarball,
    ],
    { cwd: temp, stdio: "inherit" },
  );

  client = new Client({
    name: "ai-delegator-packed-smoke",
    version: "1.0.0",
  });

  const transport =
    process.platform === "win32"
      ? new StdioClientTransport({
          command: "cmd",
          args: ["/c", "npx", "--no-install", "ai-delegator", "serve"],
          cwd: temp,
        })
      : new StdioClientTransport({
          command: "npx",
          args: ["--no-install", "ai-delegator", "serve"],
          cwd: temp,
        });

  await withTimeout(
    client.connect(transport),
    "packed ai-delegator MCP initialization",
  );

  const result = await withTimeout(
    client.listTools(),
    "packed ai-delegator listTools",
  );
  const names = result.tools.map((tool) => tool.name);

  for (const required of [
    "delegate_codex",
    "delegate_claude",
    "delegate_agy",
    "list_ai_models",
    "get_ai_status",
  ]) {
    if (!names.includes(required)) {
      throw new Error(`packed MCP server is missing tool: ${required}`);
    }
  }

  console.log(
    `Packed CLI MCP smoke passed on ${process.platform}: ${names.join(", ")}`,
  );
} finally {
  await client?.close().catch(() => {});
  rmSync(temp, { recursive: true, force: true });
  if (tarball) {
    rmSync(tarball, { force: true });
  }
}
