import { describe, expect, it, vi } from "vitest";
import { runDoctor } from "../src/cli/doctor.js";
import type { ClientAdapter } from "../src/cli/types.js";

function makeAdapter(
  overrides: Partial<ClientAdapter> & Pick<ClientAdapter, "id" | "label">
): ClientAdapter {
  return {
    id: overrides.id,
    label: overrides.label,
    detect: overrides.detect ?? (async () => true),
    inspect:
      overrides.inspect ??
      (async () => ({ configured: true, current: true })),
    configure: overrides.configure ?? (async () => {}),
  };
}

describe("doctor", () => {
  it("is healthy when server and detected clients are healthy", async () => {
    const configure = vi.fn(async () => {});
    const summary = await runDoctor(
      [makeAdapter({ id: "codex", label: "Codex", configure })],
      async () => ({ ok: true, message: "ok" }),
      () => {}
    );

    expect(summary.ok).toBe(true);
    expect(configure).not.toHaveBeenCalled();
  });

  it("skips clients that are not installed", async () => {
    const summary = await runDoctor(
      [
        makeAdapter({
          id: "claude",
          label: "Claude Code",
          detect: async () => false,
        }),
      ],
      async () => ({ ok: true, message: "ok" }),
      () => {}
    );

    expect(summary.ok).toBe(true);
    expect(summary.results.at(-1)?.status).toBe("skipped");
  });

  it("prints structured client detail lines consistently", async () => {
    const lines: string[] = [];
    const summary = await runDoctor(
      [
        makeAdapter({
          id: "claude",
          label: "Claude Code",
          inspect: async () => ({
            configured: true,
            current: true,
            detail: "MCP + permission configured",
            details: [
              "scope: user",
              "permission: mcp__ai-delegator__*",
            ],
          }),
        }),
      ],
      async () => ({ ok: true, message: "ok" }),
      (line) => lines.push(line)
    );

    expect(summary.ok).toBe(true);
    expect(summary.results.at(-1)?.details).toEqual([
      "scope: user",
      "permission: mcp__ai-delegator__*",
    ]);
    expect(lines).toContain("  scope: user");
    expect(lines).toContain(
      "  permission: mcp__ai-delegator__*"
    );
  });

  it("fails for a detected but stale MCP registration", async () => {
    const summary = await runDoctor(
      [
        makeAdapter({
          id: "agy",
          label: "Antigravity",
          inspect: async () => ({ configured: true, current: false }),
        }),
      ],
      async () => ({ ok: true, message: "ok" }),
      () => {}
    );

    expect(summary.ok).toBe(false);
  });

  it("reports adapter inspection details for unhealthy configuration", async () => {
    const summary = await runDoctor(
      [
        makeAdapter({
          id: "claude",
          label: "Claude Code",
          inspect: async () => ({
            configured: true,
            current: false,
            detail: "missing Claude permission: mcp__ai-delegator__*",
          }),
        }),
      ],
      async () => ({ ok: true, message: "ok" }),
      () => {}
    );

    expect(summary.ok).toBe(false);
    expect(summary.results.at(-1)).toMatchObject({
      status: "unhealthy",
      message: "missing Claude permission: mcp__ai-delegator__*",
    });
  });

  it("fails when packaged server cannot start", async () => {
    const summary = await runDoctor(
      [],
      async () => ({ ok: false, message: "missing" }),
      () => {}
    );

    expect(summary.ok).toBe(false);
  });
});
