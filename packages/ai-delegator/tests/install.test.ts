import { describe, expect, it, vi } from "vitest";
import { runInstall } from "../src/cli/install.js";
import type { ClientAdapter } from "../src/cli/types.js";

function adapter(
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

describe("installer", () => {
  it("skips agents that are not installed", async () => {
    const configure = vi.fn(async () => {});
    const result = await runInstall(
      [
        adapter({
          id: "codex",
          label: "Codex",
          detect: async () => false,
          configure,
        }),
      ],
      () => {}
    );

    expect(result.ok).toBe(true);
    expect(result.results[0]?.status).toBe("skipped");
    expect(configure).not.toHaveBeenCalled();
  });

  it("does not mutate an already-current registration", async () => {
    const configure = vi.fn(async () => {});
    const result = await runInstall(
      [adapter({ id: "claude", label: "Claude Code", configure })],
      () => {}
    );

    expect(result.ok).toBe(true);
    expect(result.results[0]?.status).toBe("ready");
    expect(configure).not.toHaveBeenCalled();
  });

  it("reuses the pre-configuration inspection", async () => {
    let configured = false;
    const inspect = vi.fn(async () => ({
      configured,
      current: configured,
    }));
    const configure = vi.fn(async () => {
      configured = true;
    });

    const result = await runInstall(
      [
        adapter({
          id: "codex",
          label: "Codex",
          inspect,
          configure,
        }),
      ],
      () => {}
    );

    expect(result.ok).toBe(true);
    expect(configure).toHaveBeenCalledWith({
      configured: false,
      current: false,
    });
    expect(inspect).toHaveBeenCalledTimes(2);
  });

  it("configures a missing registration and verifies it", async () => {
    let configured = false;
    const result = await runInstall(
      [
        adapter({
          id: "agy",
          label: "Antigravity",
          inspect: async () => ({
            configured,
            current: configured,
          }),
          configure: async () => {
            configured = true;
          },
        }),
      ],
      () => {}
    );

    expect(result.ok).toBe(true);
    expect(result.results[0]?.status).toBe("configured");
  });

  it("surfaces post-configuration verification detail", async () => {
    const result = await runInstall(
      [
        adapter({
          id: "agy",
          label: "Antigravity",
          inspect: async () => ({
            configured: true,
            current: false,
            detail: "GitHub MCP PAT missing",
          }),
          configure: async () => {},
        }),
      ],
      () => {}
    );

    expect(result.ok).toBe(false);
    expect(result.results[0]).toMatchObject({
      status: "failed",
      message: "GitHub MCP PAT missing",
    });
  });

  it("continues after one adapter fails", async () => {
    const second = vi.fn(async () => {});
    const result = await runInstall(
      [
        adapter({
          id: "codex",
          label: "Codex",
          inspect: async () => ({ configured: false, current: false }),
          configure: async () => {
            throw new Error("boom");
          },
        }),
        adapter({
          id: "claude",
          label: "Claude Code",
          configure: second,
        }),
      ],
      () => {}
    );

    expect(result.ok).toBe(false);
    expect(result.results.map((item) => item.status)).toEqual([
      "failed",
      "ready",
    ]);
  });
});
