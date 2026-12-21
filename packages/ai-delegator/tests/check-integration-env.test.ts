import { spawnSync } from "node:child_process";
import { describe, expect, it } from "vitest";

describe("integration environment preflight", () => {
  it("fails before Vitest when required integration config is missing", () => {
    const env = { ...process.env };

    delete env.AI_TEST_CODEX_MODEL;
    delete env.AI_TEST_CODEX_REASONING;
    delete env.AI_TEST_CLAUDE_MODEL;
    delete env.AI_TEST_CLAUDE_REASONING;
    delete env.AI_TEST_AGY_MODEL;
    delete env.AI_TEST_AGY_REASONING;

    const result = spawnSync(
      process.execPath,
      ["scripts/check-integration-env.mjs"],
      { env, encoding: "utf8" },
    );

    expect(result.status).toBe(1);
    expect(result.stderr).toContain(
      "Missing required integration test environment variable: AI_TEST_CODEX_MODEL",
    );
  });
});
