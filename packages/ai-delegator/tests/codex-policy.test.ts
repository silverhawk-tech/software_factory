import { mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  CODEX_DIRECT_NAMESPACE,
  configureCodexToolPolicy,
  inspectCodexToolPolicy,
  mergeCodexToolPolicy,
  readCodexToolPolicy,
} from "../src/cli/codex-policy.js";

describe("Codex tool exposure and approvals", () => {
  it("adds all five tools' namespace but approves only the two read-only tools", () => {
    const updated = mergeCodexToolPolicy("");
    expect(updated).toContain(`direct_only_tool_namespaces = ["${CODEX_DIRECT_NAMESPACE}"]`);
    expect(updated).toContain("[mcp_servers.ai-delegator.tools.list_ai_models]");
    expect(updated).toContain("[mcp_servers.ai-delegator.tools.get_ai_status]");
    expect(updated.match(/approval_mode = "approve"/g)).toHaveLength(2);
    for (const tool of ["delegate_codex", "delegate_claude", "delegate_agy"]) {
      expect(updated).not.toContain(`tools.${tool}`);
    }
    expect(updated).not.toContain("default_tools_approval_mode");
    expect(inspectCodexToolPolicy(updated)).toEqual({ current: true, missing: [] });
  });

  it("preserves unrelated namespaces, TOML comments, sections, and tool settings", () => {
    const original = `# user comment
model = "gpt-6"
[features.code_mode]
direct_only_tool_namespaces = ["mcp__other"] # preserve me
[projects."/work"]
trust_level = "trusted"
[mcp_servers.ai-delegator]
command = "npx"
args = ["-y", "example-delegator@1.1.7", "serve"]
[mcp_servers.ai-delegator.tools.list_ai_models]
approval_mode = "prompt" # old manual approval
enabled = true
[mcp_servers.other]
command = "other"
`;
    const updated = mergeCodexToolPolicy(original);
    expect(updated).toContain('"mcp__other","mcp__ai_delegator"');
    expect(updated).toContain("# preserve me");
    expect(updated).toContain("# user comment");
    expect(updated).toContain('model = "gpt-6"');
    expect(updated).toContain('[projects."/work"]');
    expect(updated).toContain('trust_level = "trusted"');
    expect(updated).toContain('command = "other"');
    expect(updated).toContain('enabled = true');
    expect(updated).toContain('approval_mode = "approve" # old manual approval');
    expect(mergeCodexToolPolicy(updated)).toBe(updated);
  });

  it("recognizes quoted ai-delegator table paths without duplicating them", () => {
    const original = `[mcp_servers."ai-delegator".tools.list_ai_models]
approval_mode = "approve"
`;
    const updated = mergeCodexToolPolicy(original);
    expect(updated).toContain('[mcp_servers."ai-delegator".tools.list_ai_models]');
    expect(updated).not.toContain('[mcp_servers.ai-delegator.tools.list_ai_models]');
    expect(inspectCodexToolPolicy(updated).current).toBe(true);
  });

  it.each([
    "[features]\ncode_mode = true\n",
    "[features]\ncode_mode.direct_only_tool_namespaces = [\"x\"]\n",
    "features.code_mode.direct_only_tool_namespaces = [\"x\"]\n",
    "[mcp_servers.'ai-delegator'.tools.list_ai_models]\napproval_mode = \"prompt\"\n",
    "[mcp_servers.ai-delegator]\ntools = { list_ai_models = { approval_mode = \"prompt\" } }\n",
    "[mcp_servers.ai-delegator.tools]\nlist_ai_models = { approval_mode = \"prompt\" }\n",
  ])("refuses aliased TOML it could duplicate: %j", (raw) => {
    expect(() => mergeCodexToolPolicy(raw)).toThrow(/cannot edit safely/);
  });

  it("refuses to overwrite an unsupported namespace array", () => {
    const original = `[features.code_mode]
direct_only_tool_namespaces = ['mcp__other']
`;
    expect(() => mergeCodexToolPolicy(original)).toThrow(
      "inline array of strings"
    );
  });

  it("refuses ambiguous duplicate relevant sections", () => {
    const original = `[features.code_mode]
direct_only_tool_namespaces = []
[features.code_mode]
direct_only_tool_namespaces = []
`;
    expect(() => mergeCodexToolPolicy(original)).toThrow(
      "Duplicate Codex config section"
    );
  });

  it("is idempotent and leaves existing files byte-identical on repeated installs", async () => {
    const dir = await mkdtemp(join(tmpdir(), "codex-policy-"));
    const path = join(dir, ".codex", "config.toml");

    await configureCodexToolPolicy(path);
    const first = await readFile(path, "utf8");
    await configureCodexToolPolicy(path);
    expect(await readFile(path, "utf8")).toBe(first);
    expect((await readCodexToolPolicy(path)).current).toBe(true);
  });

  it("reports missing exposure and approvals to doctor inspection", () => {
    expect(inspectCodexToolPolicy("")).toEqual({
      current: false,
      missing: [
        "direct tool exposure",
        "read-only approval: list_ai_models",
        "read-only approval: get_ai_status",
      ],
    });
  });

  it("preserves CRLF style and inline comments", () => {
    const original = '[features.code_mode]\r\ndirect_only_tool_namespaces = [] # note\r\n';
    const updated = mergeCodexToolPolicy(original);
    expect(updated).toContain('["mcp__ai_delegator"] # note\r\n');
    expect(updated).not.toMatch(/(?<!\r)\n/);
  });
});
