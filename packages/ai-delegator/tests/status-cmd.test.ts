import { describe, expect, it, vi } from "vitest";
import { STATUS_USAGE, runStatus } from "../src/cli/status-cmd.js";
import { main } from "../src/cli/index.js";
import type { AiStatus } from "../src/status.js";

const fake: AiStatus = { provider: "codex", available: true, data: { used: 1 } };

describe("runStatus", () => {
  it("prints the get_ai_status JSON and returns 0", async () => {
    const status = vi.fn(async () => fake);
    const logs: string[] = [];
    const code = await runStatus(["codex", "--cwd", "/tmp/p"], status, (l) => logs.push(l));
    expect(code).toBe(0);
    expect(status).toHaveBeenCalledWith("codex", "/tmp/p");
    expect(logs).toEqual([JSON.stringify(fake, null, 2)]);
  });

  it("accepts leading 'status' and --cwd=DIR", async () => {
    const status = vi.fn(async () => fake);
    expect(await runStatus(["status", "agy", "--cwd=/x"], status, () => {})).toBe(0);
    expect(status).toHaveBeenCalledWith("agy", "/x");
  });

  it("returns 2 with usage for missing provider/cwd, bad provider or unknown flag", async () => {
    for (const argv of [["codex"], ["--cwd", "/x"], ["nope", "--cwd", "/x"], ["codex", "--bad"], ["agy", "--cwd", "--bad"]]) {
      const errs: string[] = [];
      const status = vi.fn(async () => fake);
      expect(await runStatus(argv, status, () => {}, (l) => errs.push(l))).toBe(2);
      expect(errs.join("\n")).toContain(STATUS_USAGE);
      expect(status).not.toHaveBeenCalled();
    }
  });

  it("returns 1 when status throws", async () => {
    const errs: string[] = [];
    const code = await runStatus(["codex", "--cwd", "/x"], async () => { throw new Error("boom"); }, () => {}, (l) => errs.push(l));
    expect(code).toBe(1);
    expect(errs).toEqual(["boom"]);
  });

  it("main dispatches 'status' to the handler", async () => {
    const status = vi.fn(async () => 0);
    const code = await main(["status", "codex", "--cwd", "/x"], { install: vi.fn(), doctor: vi.fn(), status } as never, () => {}, () => {});
    expect(code).toBe(0);
    expect(status).toHaveBeenCalledOnce();
  });

  it("main prints the real unavailable JSON for agy and exits 0", async () => {
    const logs: string[] = [];
    const code = await main(["status", "agy", "--cwd", "/tmp"], undefined, (l) => logs.push(l), () => {});
    expect(code).toBe(0);
    expect(JSON.parse(logs[0])).toMatchObject({ provider: "agy", available: false });
  });
});
