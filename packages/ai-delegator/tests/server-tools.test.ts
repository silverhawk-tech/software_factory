import { Client, InMemoryTransport } from "@modelcontextprotocol/client";
import { expect, it } from "vitest";
import { createServer } from "../src/server.js";

it("registers list_ai_models as an MCP tool", async () => {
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
    .toContain("list_ai_models");

  const claudeTool = result.tools.find((tool) => tool.name === "delegate_claude");
  const agyTool = result.tools.find((tool) => tool.name === "delegate_agy");
  expect(claudeTool?.description).toContain("use command-required even when the task also edits files");
  expect(agyTool?.description).toContain("use command-required even when the task also edits files");
  for (const name of ["delegate_codex", "delegate_claude", "delegate_agy"]) {
    const schema = result.tools.find((tool) => tool.name === name)?.inputSchema;
    expect(schema?.properties).toHaveProperty("taskType");
    expect(schema?.required ?? []).not.toContain("taskType");
  }

  for (const name of ["list_ai_models", "get_ai_status"]) {
    expect(result.tools.find((tool) => tool.name === name)?.annotations?.readOnlyHint)
      .toBe(true);
  }
  for (const name of ["delegate_codex", "delegate_claude", "delegate_agy"]) {
    expect(result.tools.find((tool) => tool.name === name)?.annotations?.readOnlyHint)
      .not.toBe(true);
  }

  await client.close();
  await server.close();
});

it("returns delegation guardrail failures as structured MCP tool errors", async () => {
  const previousProvider = process.env.AI_DELEGATOR_PROVIDER;
  process.env.AI_DELEGATOR_PROVIDER = "claude";

  const server = createServer();
  const client = new Client({ name: "test-client", version: "1.0.0" });
  const [clientTransport, serverTransport] =
    InMemoryTransport.createLinkedPair();

  try {
    await Promise.all([
      client.connect(clientTransport),
      server.connect(serverTransport),
    ]);

    const result = await client.callTool({
      name: "delegate_agy",
      arguments: {
        task: "test",
        model: "gemini",
        reasoning: "native",
        cwd: process.cwd(),
        taskType: "read-only",
      },
    });

    expect(result).toMatchObject({
      isError: true,
      content: [{
        type: "text",
        text: "Cross-provider delegation blocked",
      }],
    });
  } finally {
    await client.close();
    await server.close();

    if (previousProvider === undefined) {
      delete process.env.AI_DELEGATOR_PROVIDER;
    } else {
      process.env.AI_DELEGATOR_PROVIDER = previousProvider;
    }
  }
});
