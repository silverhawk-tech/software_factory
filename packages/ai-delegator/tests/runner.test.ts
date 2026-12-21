import { describe, expect, it } from "vitest";
import { tmpdir } from "node:os";
import { runCommand } from "../src/runner.js";

describe("runCommand", () => {
  it("runs a command in the requested cwd", async () => {
    const result = await runCommand(
      ["node", "-e", "console.log(process.cwd())"],
      tmpdir()
    );

    expect(result.exitCode).toBe(0);
    expect(result.stdout.trim()).toBe(tmpdir());
    expect(result.stderr).toBe("");
  });

  it("passes arguments with spaces and special characters through unmodified", async () => {
    const result = await runCommand(
      ["node", "-e", "console.log(process.argv[1])", "hello world & <special> | chars"],
      process.cwd()
    );

    expect(result.exitCode).toBe(0);
    expect(result.stdout.trim()).toBe("hello world & <special> | chars");
  });

  it.runIf(process.platform === "win32")(
    "resolves an npm .cmd shim on Windows",
    async () => {
      const result = await runCommand(["npm", "--version"], process.cwd());

      expect(result.exitCode).toBe(0);
      expect(result.stdout.trim()).toMatch(/^\d+\.\d+\.\d+/);
    }
  );
});

it("terminates a command when the configured timeout is reached", async () => {
  const result = await runCommand(
    ["node", "-e", "setTimeout(() => {}, 1000)"],
    process.cwd(),
    {
      ...process.env,
      AI_DELEGATOR_TIMEOUT_MS: "50",
    }
  );

  expect(result.exitCode).toBe(-1);
  expect(result.stderr).toContain("Command timed out after 50ms");
});

it("rejects an invalid command timeout", async () => {
  await expect(
    runCommand(
      [process.execPath, "-e", "console.log('ok')"],
      process.cwd(),
      {
        ...process.env,
        AI_DELEGATOR_TIMEOUT_MS: "invalid",
      }
    )
  ).rejects.toThrow("Invalid command timeout");
});

it("force kills a command that ignores SIGTERM", async () => {
  const { existsSync, mkdtempSync, rmSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");

  const dir = mkdtempSync(join(tmpdir(), "ai-delegator-timeout-"));
  const marker = join(dir, "natural-exit");

  try {
    await runCommand(
      [
        "node",
        "-e",
        `const fs=require("fs");
         process.on("SIGTERM",()=>{});
         setTimeout(()=>{
           fs.writeFileSync(${JSON.stringify(marker)},"natural-exit");
           process.exit(0);
         },1500);`,
      ],
      process.cwd(),
      {
        ...process.env,
        AI_DELEGATOR_TIMEOUT_MS: "50",
      }
    );

    expect(existsSync(marker)).toBe(false);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
