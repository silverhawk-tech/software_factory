import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Client, InMemoryTransport } from "@modelcontextprotocol/client";
import { expect, it } from "vitest";
import { createServer } from "../src/server.js";

it("registers get_ai_status as an MCP tool", async () => {
  const server = createServer();
  const client = new Client({ name: "test-client", version: "1.0.0" });

  const [clientTransport, serverTransport] =
    InMemoryTransport.createLinkedPair();

  await Promise.all([
    client.connect(clientTransport),
    server.connect(serverTransport),
  ]);

  const result = await client.listTools();

  expect(result.tools.map((tool) => tool.name))
    .toContain("get_ai_status");

  await client.close();
  await server.close();
});

it("returns Claude cached usage through get_ai_status", async () => {
  const home = mkdtempSync(join(tmpdir(), "ai-delegator-"));
  const previousHome = process.env.HOME;
  const previousUserProfile = process.env.USERPROFILE;

  writeFileSync(
    join(home, ".claude.json"),
    JSON.stringify({
      cachedUsageUtilization: {
        fetchedAtMs: 123456,
        utilization: {
          five_hour: {
            utilization: 8,
            resets_at: "2026-08-22T09:10:00Z",
          },
        },
      },
    })
  );

  process.env.HOME = home;
  process.env.USERPROFILE = home;

  const server = createServer();
  const client = new Client({ name: "test-client", version: "1.0.0" });

  try {
    const [clientTransport, serverTransport] =
      InMemoryTransport.createLinkedPair();

    await Promise.all([
      client.connect(clientTransport),
      server.connect(serverTransport),
    ]);

    const result = await client.callTool({
      name: "get_ai_status",
      arguments: {
        provider: "claude",
        cwd: process.cwd(),
      },
    });

    expect(result.content).toEqual([
      {
        type: "text",
        text: JSON.stringify(
          {
            provider: "claude",
            available: true,
            data: {
              source: "cache",
              fetchedAtMs: 123456,
              utilization: {
                five_hour: {
                  utilization: 8,
                  resets_at: "2026-08-22T09:10:00Z",
                },
              },
            },
          },
          null,
          2
        ),
      },
    ]);
  } finally {
    await client.close();
    await server.close();
    if (previousHome === undefined) {
      delete process.env.HOME;
    } else {
      process.env.HOME = previousHome;
    }
    if (previousUserProfile === undefined) {
      delete process.env.USERPROFILE;
    } else {
      process.env.USERPROFILE = previousUserProfile;
    }
    rmSync(home, { recursive: true, force: true });
  }
});
