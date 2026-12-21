import { Client, InMemoryTransport } from "@modelcontextprotocol/client";
import { createRequire } from "node:module";
import { describe, expect, it } from "vitest";
import { createServer, TOOL_NAMES } from "../src/server.js";

const packageJson = createRequire(import.meta.url)("../package.json") as {
  version: string;
};

describe("MCP server", () => {
  it("exposes the approved tool set", () => {
    expect(TOOL_NAMES).toEqual([
      "delegate_codex",
      "delegate_claude",
      "delegate_agy",
      "list_ai_models",
      "get_ai_status",
    ]);
  });

  it("reports its package metadata during initialization", async () => {
    const server = createServer();
    const client = new Client({ name: "test-client", version: "1.0.0" });
    const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();

    await Promise.all([
      client.connect(clientTransport),
      server.connect(serverTransport),
    ]);

    expect(client.getServerVersion()).toEqual({
      name: "ai-delegator",
      title: "AI Delegator",
      version: packageJson.version,
    });

    await client.close();
    await server.close();
  });
});
