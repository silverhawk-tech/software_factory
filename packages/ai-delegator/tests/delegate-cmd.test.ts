import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DELEGATE_USAGE, runDelegate } from "../src/cli/delegate.js";
import { main } from "../src/cli/index.js";
import type { DelegationResult } from "../src/delegator.js";

describe("runDelegate", () => {
  let tempDir: string;

  beforeEach(async () => {
    tempDir = await mkdtemp(join(tmpdir(), "delegate-cmd-test-"));
  });

  afterEach(async () => {
    await rm(tempDir, { recursive: true, force: true });
  });

  it("writes stdout to the out file and logs one line starting with 'ok ' on success", async () => {
    const outFile = join(tempDir, "output.txt");
    const fakeExec = vi.fn(async () => ({
      exitCode: 0,
      stdout: "Delegation finished successfully\nwith details.",
      stderr: "",
    } as DelegationResult));
    const lines: string[] = [];

    const exitCode = await runDelegate(
      [
        "codex",
        "--model",
        "o3-mini",
        "--reasoning",
        "low",
        "--cwd",
        "/tmp/work",
        "--out",
        outFile,
        "write unit tests",
      ],
      fakeExec,
      (line) => lines.push(line)
    );

    expect(exitCode).toBe(0);
    expect(fakeExec).toHaveBeenCalledOnce();
    expect(fakeExec).toHaveBeenCalledWith({
      provider: "codex",
      model: "o3-mini",
      reasoning: "low",
      cwd: "/tmp/work",
      task: "write unit tests",
      taskType: undefined,
    });

    const written = await readFile(outFile, "utf8");
    expect(written).toBe("Delegation finished successfully\nwith details.");

    expect(lines).toHaveLength(1);
    expect(lines[0]).toBe(`ok ${outFile} ${Buffer.byteLength(written, "utf8")}`);
    expect(lines[0].startsWith("ok ")).toBe(true);
  });

  it("writes stderr to the out file, logs one line starting with 'failed ', and returns exit 1 on non-zero exit", async () => {
    const outFile = join(tempDir, "err.txt");
    const fakeExec = vi.fn(async () => ({
      exitCode: 1,
      stdout: "",
      stderr: "Fatal error: process terminated unexpectedly",
    } as DelegationResult));
    const lines: string[] = [];

    const exitCode = await runDelegate(
      [
        "claude",
        "--model",
        "claude-3-7-sonnet",
        "--reasoning",
        "high",
        "--cwd",
        "/tmp/work",
        "--out",
        outFile,
        "refactor module",
      ],
      fakeExec,
      (line) => lines.push(line)
    );

    expect(exitCode).toBe(1);
    const written = await readFile(outFile, "utf8");
    expect(written).toBe("Fatal error: process terminated unexpectedly");

    expect(lines).toHaveLength(1);
    expect(lines[0]).toBe(`failed ${outFile} ${Buffer.byteLength(written, "utf8")}`);
    expect(lines[0].startsWith("failed ")).toBe(true);
  });

  it("writes error message to the out file, logs one line starting with 'failed ', and returns exit 1 when exec throws", async () => {
    const outFile = join(tempDir, "err.txt");
    const fakeExec = vi.fn(async () => {
      throw new Error("Delegation depth limit reached");
    });
    const lines: string[] = [];

    const exitCode = await runDelegate(
      [
        "claude",
        "--model",
        "claude-3-7-sonnet",
        "--reasoning",
        "high",
        "--cwd",
        "/tmp/work",
        "--out",
        outFile,
        "nested task",
      ],
      fakeExec,
      (line) => lines.push(line)
    );

    expect(exitCode).toBe(1);
    const written = await readFile(outFile, "utf8");
    expect(written).toBe("Delegation depth limit reached");

    expect(lines).toHaveLength(1);
    expect(lines[0]).toBe(`failed ${outFile} ${Buffer.byteLength(written, "utf8")}`);
    expect(lines[0].startsWith("failed ")).toBe(true);
  });

  it("writes JSON of blocked to the out file, logs one line starting with 'blocked ', and returns exit 1 when blocked", async () => {
    const outFile = join(tempDir, "blocked.json");
    const blockedPayload: DelegationResult["blocked"] = {
      reason: "action-not-allowed",
      provider: "agy",
      deniedActions: [{ action: "edit_file" }],
      detail: "denied action: edit_file",
      guidance: "AGY denied a required action.",
    };
    const fakeExec = vi.fn(async () => ({
      exitCode: 1,
      stdout: "",
      stderr: "",
      blocked: blockedPayload,
    } as DelegationResult));
    const lines: string[] = [];

    const exitCode = await runDelegate(
      [
        "agy",
        "--model",
        "gemini-2.5-pro",
        "--reasoning",
        "default",
        "--cwd",
        "/tmp/work",
        "--out",
        outFile,
        "fix bug in code",
      ],
      fakeExec,
      (line) => lines.push(line)
    );

    expect(exitCode).toBe(1);
    const written = await readFile(outFile, "utf8");
    expect(JSON.parse(written)).toEqual(blockedPayload);

    expect(lines).toHaveLength(1);
    expect(lines[0]).toBe(`blocked ${outFile} ${Buffer.byteLength(written, "utf8")}`);
    expect(lines[0].startsWith("blocked ")).toBe(true);
  });

  it("creates parent directories of out file if they do not exist", async () => {
    const nestedOut = join(tempDir, "sub", "dir", "output.txt");
    const fakeExec = vi.fn(async () => ({
      exitCode: 0,
      stdout: "nested content",
      stderr: "",
    } as DelegationResult));

    const exitCode = await runDelegate(
      [
        "codex",
        "--model",
        "m",
        "--reasoning",
        "r",
        "--cwd",
        "/tmp",
        "--out",
        nestedOut,
        "task",
      ],
      fakeExec,
      () => {}
    );

    expect(exitCode).toBe(0);
    expect(await readFile(nestedOut, "utf8")).toBe("nested content");
  });

  it("passes taskType to exec when provided", async () => {
    const outFile = join(tempDir, "output.txt");
    const fakeExec = vi.fn(async () => ({
      exitCode: 0,
      stdout: "done",
      stderr: "",
    } as DelegationResult));

    const exitCode = await runDelegate(
      [
        "codex",
        "--model",
        "m",
        "--reasoning",
        "r",
        "--cwd",
        "/tmp",
        "--task-type",
        "command-required",
        "--out",
        outFile,
        "run tests",
      ],
      fakeExec,
      () => {}
    );

    expect(exitCode).toBe(0);
    expect(fakeExec).toHaveBeenCalledWith(
      expect.objectContaining({ taskType: "command-required" })
    );
  });

  it("handles argv with or without leading 'delegate' subcommand name", async () => {
    const outFile = join(tempDir, "output.txt");
    const fakeExec = vi.fn(async () => ({
      exitCode: 0,
      stdout: "done",
      stderr: "",
    } as DelegationResult));

    const exitCode = await runDelegate(
      [
        "delegate",
        "codex",
        "--model",
        "m",
        "--reasoning",
        "r",
        "--cwd",
        "/tmp",
        "--out",
        outFile,
        "some task",
      ],
      fakeExec,
      () => {}
    );

    expect(exitCode).toBe(0);
    expect(fakeExec).toHaveBeenCalledOnce();
  });

  it("returns exit 2 and prints usage when --out is missing", async () => {
    const fakeExec = vi.fn();
    const errLines: string[] = [];

    const exitCode = await runDelegate(
      [
        "codex",
        "--model",
        "m",
        "--reasoning",
        "r",
        "--cwd",
        "/tmp",
        "my task",
      ],
      fakeExec,
      () => {},
      (err) => errLines.push(err)
    );

    expect(exitCode).toBe(2);
    expect(fakeExec).not.toHaveBeenCalled();
    expect(errLines.join("\n")).toContain(DELEGATE_USAGE);
  });

  it("returns exit 2 when required flags (--model, --reasoning, --cwd) are missing", async () => {
    const fakeExec = vi.fn();

    expect(
      await runDelegate(["codex", "--reasoning", "r", "--cwd", "/tmp", "--out", "o", "t"], fakeExec)
    ).toBe(2);

    expect(
      await runDelegate(["codex", "--model", "m", "--cwd", "/tmp", "--out", "o", "t"], fakeExec)
    ).toBe(2);

    expect(
      await runDelegate(["codex", "--model", "m", "--reasoning", "r", "--out", "o", "t"], fakeExec)
    ).toBe(2);

    expect(fakeExec).not.toHaveBeenCalled();
  });

  it("returns exit 2 when provider is missing or invalid", async () => {
    const fakeExec = vi.fn();

    expect(
      await runDelegate(["--model", "m", "--reasoning", "r", "--cwd", "/tmp", "--out", "o", "t"], fakeExec)
    ).toBe(2);

    expect(
      await runDelegate(["unknown", "--model", "m", "--reasoning", "r", "--cwd", "/tmp", "--out", "o", "t"], fakeExec)
    ).toBe(2);

    expect(fakeExec).not.toHaveBeenCalled();
  });

  it("returns exit 2 when task is missing", async () => {
    const fakeExec = vi.fn();

    expect(
      await runDelegate(["codex", "--model", "m", "--reasoning", "r", "--cwd", "/tmp", "--out", "o"], fakeExec)
    ).toBe(2);

    expect(fakeExec).not.toHaveBeenCalled();
  });

  it("returns exit 2 when taskType is invalid", async () => {
    const fakeExec = vi.fn();

    expect(
      await runDelegate(
        [
          "codex",
          "--model",
          "m",
          "--reasoning",
          "r",
          "--cwd",
          "/tmp",
          "--task-type",
          "invalid-type",
          "--out",
          "o",
          "t",
        ],
        fakeExec
      )
    ).toBe(2);

    expect(fakeExec).not.toHaveBeenCalled();
  });

  it("prints usage and returns 0 when --help is passed", async () => {
    const fakeExec = vi.fn();
    const lines: string[] = [];

    const exitCode = await runDelegate(["--help"], fakeExec, (l) => lines.push(l));
    expect(exitCode).toBe(0);
    expect(lines.join("\n")).toContain(DELEGATE_USAGE);
    expect(fakeExec).not.toHaveBeenCalled();
  });
});

describe("main wiring for delegate", () => {
  it("dispatches to injected handlers.delegate", async () => {
    const install = vi.fn(async () => true);
    const doctor = vi.fn(async () => true);
    const delegate = vi.fn(async () => 0);

    const exitCode = await main(
      ["delegate", "codex", "--model", "m", "--reasoning", "r", "--cwd", "/tmp", "--out", "/tmp/out", "task"],
      { install, doctor, delegate },
      () => {}
    );

    expect(exitCode).toBe(0);
    expect(delegate).toHaveBeenCalledOnce();
    expect(delegate).toHaveBeenCalledWith(
      ["codex", "--model", "m", "--reasoning", "r", "--cwd", "/tmp", "--out", "/tmp/out", "task"],
      expect.any(Function)
    );
  });

  it("includes delegate command in help text", async () => {
    const lines: string[] = [];
    const exitCode = await main(["--help"], { install: vi.fn(), doctor: vi.fn() }, (l) => lines.push(l));

    expect(exitCode).toBe(0);
    expect(lines.join("\n")).toContain("ai-delegator delegate");
  });
});
