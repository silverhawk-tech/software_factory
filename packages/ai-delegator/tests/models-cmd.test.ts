import { describe, expect, it, vi } from "vitest";
import { MODELS_USAGE, runModels } from "../src/cli/models-cmd.js";
import { main } from "../src/cli/index.js";
import type { AiModel } from "../src/providers/agy-models.js";

describe("runModels", () => {
  it("prints JSON.stringify(models, null, 2) to log and returns exit 0 on success", async () => {
    const fakeModels: AiModel[] = [
      { model: "gemini-2.5-pro", reasoning: ["low", "medium", "high"] },
      { model: "gemini-2.5-flash", reasoning: ["native"] },
    ];
    const fakeList = vi.fn(async () => fakeModels);
    const logs: string[] = [];

    const exitCode = await runModels(
      ["agy", "--cwd", "/tmp/project"],
      fakeList,
      (line) => logs.push(line)
    );

    expect(exitCode).toBe(0);
    expect(fakeList).toHaveBeenCalledOnce();
    expect(fakeList).toHaveBeenCalledWith("agy", "/tmp/project");
    expect(logs).toHaveLength(1);
    expect(logs[0]).toBe(JSON.stringify(fakeModels, null, 2));
  });

  it("handles leading 'models' in argv", async () => {
    const fakeModels: AiModel[] = [{ model: "o3-mini", reasoning: ["low", "high"] }];
    const fakeList = vi.fn(async () => fakeModels);
    const logs: string[] = [];

    const exitCode = await runModels(
      ["models", "codex", "--cwd", "/tmp/project"],
      fakeList,
      (line) => logs.push(line)
    );

    expect(exitCode).toBe(0);
    expect(fakeList).toHaveBeenCalledWith("codex", "/tmp/project");
    expect(logs[0]).toBe(JSON.stringify(fakeModels, null, 2));
  });

  it("supports --cwd=DIR syntax", async () => {
    const fakeModels: AiModel[] = [{ model: "sonnet", reasoning: ["low", "medium", "high"] }];
    const fakeList = vi.fn(async () => fakeModels);

    const exitCode = await runModels(
      ["claude", "--cwd=/tmp/project"],
      fakeList,
      () => {}
    );

    expect(exitCode).toBe(0);
    expect(fakeList).toHaveBeenCalledWith("claude", "/tmp/project");
  });

  it("returns exit 2 and prints usage to errorLog when provider is missing", async () => {
    const fakeList = vi.fn();
    const errorLogs: string[] = [];

    const exitCode = await runModels(
      ["--cwd", "/tmp/project"],
      fakeList,
      () => {},
      (err) => errorLogs.push(err)
    );

    expect(exitCode).toBe(2);
    expect(fakeList).not.toHaveBeenCalled();
    expect(errorLogs.join("\n")).toContain(MODELS_USAGE);
  });

  it("returns exit 2 and prints usage to errorLog when --cwd is missing", async () => {
    const fakeList = vi.fn();
    const errorLogs: string[] = [];

    const exitCode = await runModels(
      ["codex"],
      fakeList,
      () => {},
      (err) => errorLogs.push(err)
    );

    expect(exitCode).toBe(2);
    expect(fakeList).not.toHaveBeenCalled();
    expect(errorLogs.join("\n")).toContain(MODELS_USAGE);
  });

  it("returns exit 2 and prints usage to errorLog when provider is invalid", async () => {
    const fakeList = vi.fn();
    const errorLogs: string[] = [];

    const exitCode = await runModels(
      ["unknown", "--cwd", "/tmp/project"],
      fakeList,
      () => {},
      (err) => errorLogs.push(err)
    );

    expect(exitCode).toBe(2);
    expect(fakeList).not.toHaveBeenCalled();
    expect(errorLogs.join("\n")).toContain(MODELS_USAGE);
  });

  it("returns exit 1 and prints error message to errorLog when list throws", async () => {
    const fakeList = vi.fn(async () => {
      throw new Error("Codex app server connection refused");
    });
    const errorLogs: string[] = [];
    const logs: string[] = [];

    const exitCode = await runModels(
      ["codex", "--cwd", "/tmp/project"],
      fakeList,
      (line) => logs.push(line),
      (err) => errorLogs.push(err)
    );

    expect(exitCode).toBe(1);
    expect(logs).toHaveLength(0);
    expect(errorLogs).toHaveLength(1);
    expect(errorLogs[0]).toBe("Codex app server connection refused");
  });

  it("prints usage and returns 0 when --help or -h is passed", async () => {
    const fakeList = vi.fn();
    const logs: string[] = [];

    const exitCode = await runModels(["--help"], fakeList, (l) => logs.push(l));
    expect(exitCode).toBe(0);
    expect(logs.join("\n")).toContain(MODELS_USAGE);
    expect(fakeList).not.toHaveBeenCalled();

    const exitCodeShort = await runModels(["-h"], fakeList, () => {});
    expect(exitCodeShort).toBe(0);
  });
});

describe("main wiring for models", () => {
  it("dispatches to injected handlers.models", async () => {
    const install = vi.fn(async () => true);
    const doctor = vi.fn(async () => true);
    const models = vi.fn(async () => 0);

    const exitCode = await main(
      ["models", "codex", "--cwd", "/tmp/work"],
      { install, doctor, models },
      () => {}
    );

    expect(exitCode).toBe(0);
    expect(models).toHaveBeenCalledOnce();
    expect(models).toHaveBeenCalledWith(
      ["codex", "--cwd", "/tmp/work"],
      expect.any(Function),
      expect.any(Function)
    );
  });

  it("includes models command in help text", async () => {
    const lines: string[] = [];
    const exitCode = await main(
      ["--help"],
      { install: vi.fn(), doctor: vi.fn() },
      (l) => lines.push(l)
    );

    expect(exitCode).toBe(0);
    expect(lines.join("\n")).toContain("ai-delegator models");
  });
});
