import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { describe, expect, it, vi } from "vitest";
import {
  isDirectCliInvocation,
  main,
  parseDoctorArgs,
  parseInstallArgs,
  type DoctorArgs,
  type InstallArgs,
} from "../src/cli/index.js";

describe("parseInstallArgs", () => {
  it.each([
    {
      description: "defaults when no flags passed",
      args: [],
      expected: { yes: false, mcp: true },
    },
    {
      description: "all flags with space separation",
      args: ["--dir", "/x", "--repo", "u", "--yes", "--no-mcp"],
      expected: { dir: "/x", repo: "u", yes: true, mcp: false },
    },
    {
      description: "all flags with = separation",
      args: ["--dir=/x", "--repo=u", "--yes", "--no-mcp"],
      expected: { dir: "/x", repo: "u", yes: true, mcp: false },
    },
    {
      description: "--yes flag",
      args: ["--yes"],
      expected: { yes: true, mcp: true },
    },
    {
      description: "--no-mcp flag",
      args: ["--no-mcp"],
      expected: { yes: false, mcp: false },
    },
    {
      description: "--dir flag only",
      args: ["--dir", "/custom/dir"],
      expected: { dir: "/custom/dir", yes: false, mcp: true },
    },
    {
      description: "--repo flag only",
      args: ["--repo", "https://github.com/org/repo"],
      expected: { repo: "https://github.com/org/repo", yes: false, mcp: true },
    },
    {
      description: "--agents flag only with space separation",
      args: ["--agents", "claude,codex"],
      expected: { yes: false, mcp: true, agents: ["claude", "codex"] },
    },
    {
      description: "--agents flag only with = separation",
      args: ["--agents=agy"],
      expected: { yes: false, mcp: true, agents: ["agy"] },
    },
    {
      description: "--agents deduplicated while keeping order",
      args: ["--agents", "codex,claude,codex,agy,claude"],
      expected: { yes: false, mcp: true, agents: ["codex", "claude", "agy"] },
    },
    {
      description: "all flags with space separation including --agents",
      args: ["--dir", "/x", "--repo", "u", "--agents", "agy,claude", "--yes", "--no-mcp"],
      expected: { dir: "/x", repo: "u", yes: true, mcp: false, agents: ["agy", "claude"] },
    },
    {
      description: "all flags with = separation including --agents=",
      args: ["--dir=/x", "--repo=u", "--agents=agy,claude", "--yes", "--no-mcp"],
      expected: { dir: "/x", repo: "u", yes: true, mcp: false, agents: ["agy", "claude"] },
    },
  ])("$description", ({ args, expected }) => {
    expect(parseInstallArgs(args)).toEqual(expected);
  });

  it.each([
    { description: "unknown flag", args: ["--bogus"] },
    { description: "unknown flag with value", args: ["--unknown=val"] },
    { description: "missing value for --dir at end", args: ["--dir"] },
    { description: "missing value for --dir before another flag", args: ["--dir", "--yes"] },
    { description: "missing value for --dir=", args: ["--dir="] },
    { description: "missing value for --repo at end", args: ["--repo"] },
    { description: "missing value for --repo before another flag", args: ["--repo", "--no-mcp"] },
    { description: "missing value for --repo=", args: ["--repo="] },
    { description: "missing value for --agents at end", args: ["--agents"] },
    { description: "missing value for --agents before another flag", args: ["--agents", "--yes"] },
    { description: "missing value for --agents=", args: ["--agents="] },
    { description: "unknown agent for --agents", args: ["--agents", "unknown"] },
    { description: "unknown agent in list for --agents=", args: ["--agents=claude,bad,agy"] },
  ])("returns error for $description ($args)", ({ args }) => {
    const result = parseInstallArgs(args);
    expect("error" in result).toBe(true);
    if ("error" in result) {
      expect(typeof result.error).toBe("string");
      expect(result.error.length).toBeGreaterThan(0);
    }
  });

  it("returns specific error for missing value for --agents", () => {
    expect(parseInstallArgs(["--agents"])).toEqual({
      error: "Missing value for --agents",
    });
    expect(parseInstallArgs(["--agents", "--yes"])).toEqual({
      error: "Missing value for --agents",
    });
    expect(parseInstallArgs(["--agents="])).toEqual({
      error: "Missing value for --agents",
    });
  });

  it("returns specific error for unknown agent", () => {
    expect(parseInstallArgs(["--agents", "foo"])).toEqual({
      error: "Unknown agent: foo (use claude, codex, agy)",
    });
    expect(parseInstallArgs(["--agents=claude,bar,agy"])).toEqual({
      error: "Unknown agent: bar (use claude, codex, agy)",
    });
  });
});

describe("parseDoctorArgs", () => {
  it.each([
    {
      description: "defaults when no flags passed",
      args: [],
      expected: {},
    },
    {
      description: "--no-mcp flag only",
      args: ["--no-mcp"],
      expected: { mcp: false },
    },
    {
      description: "--dir flag with space separation",
      args: ["--dir", "/custom/dir"],
      expected: { dir: "/custom/dir" },
    },
    {
      description: "--dir flag with = separation",
      args: ["--dir=/custom/dir"],
      expected: { dir: "/custom/dir" },
    },
    {
      description: "both --dir and --no-mcp with space separation",
      args: ["--dir", "/custom/dir", "--no-mcp"],
      expected: { dir: "/custom/dir", mcp: false },
    },
    {
      description: "both --no-mcp and --dir= separation",
      args: ["--no-mcp", "--dir=/custom/dir"],
      expected: { dir: "/custom/dir", mcp: false },
    },
  ])("$description", ({ args, expected }) => {
    expect(parseDoctorArgs(args)).toEqual(expected);
  });

  it.each([
    { description: "unknown flag", args: ["--bogus"] },
    { description: "missing value for --dir at end", args: ["--dir"] },
    { description: "missing value for --dir before another flag", args: ["--dir", "--no-mcp"] },
    { description: "missing value for --dir=", args: ["--dir="] },
  ])("returns error for $description ($args)", ({ args }) => {
    const result = parseDoctorArgs(args);
    expect("error" in result).toBe(true);
    if ("error" in result) {
      expect(typeof result.error).toBe("string");
      expect(result.error.length).toBeGreaterThan(0);
    }
  });
});

describe("CLI", () => {
  it("dispatches install", async () => {
    const install = vi.fn(async () => true);
    const doctor = vi.fn(async () => true);

    await expect(main(["install"], { install, doctor }, () => {})).resolves.toBe(0);
    expect(install).toHaveBeenCalledOnce();
    expect(doctor).not.toHaveBeenCalled();
  });

  it("passes parsed install arguments to the install handler", async () => {
    const install = vi.fn(async (_args: InstallArgs) => true);
    const doctor = vi.fn(async () => true);

    const exitCode = await main(
      ["install", "--dir", "/x", "--repo", "u", "--yes", "--no-mcp"],
      { install, doctor },
      () => {}
    );

    expect(exitCode).toBe(0);
    expect(install).toHaveBeenCalledWith({
      dir: "/x",
      repo: "u",
      yes: true,
      mcp: false,
    });
  });

  it("passes parsed install arguments including agents to the install handler", async () => {
    const install = vi.fn(async (_args: InstallArgs) => true);
    const doctor = vi.fn(async () => true);

    const exitCode = await main(
      ["install", "--agents", "claude,codex"],
      { install, doctor },
      () => {}
    );

    expect(exitCode).toBe(0);
    expect(install).toHaveBeenCalledWith({
      yes: false,
      mcp: true,
      agents: ["claude", "codex"],
    });
  });

  it("returns 2 and never calls the handler for unknown agent in --agents", async () => {
    const install = vi.fn(async () => true);
    const doctor = vi.fn(async () => true);

    const exitCode = await main(
      ["install", "--agents", "wat"],
      { install, doctor },
      () => {}
    );

    expect(exitCode).toBe(2);
    expect(install).not.toHaveBeenCalled();
    expect(doctor).not.toHaveBeenCalled();
  });

  it("returns 2 and never calls the handler for unknown install flag", async () => {
    const install = vi.fn(async () => true);
    const doctor = vi.fn(async () => true);

    const exitCode = await main(["install", "--bogus"], { install, doctor }, () => {});

    expect(exitCode).toBe(2);
    expect(install).not.toHaveBeenCalled();
    expect(doctor).not.toHaveBeenCalled();
  });

  it("dispatches doctor and propagates unhealthy exit code", async () => {
    const install = vi.fn(async () => true);
    const doctor = vi.fn(async () => false);

    await expect(main(["doctor"], { install, doctor }, () => {})).resolves.toBe(1);
    expect(doctor).toHaveBeenCalledOnce();
  });

  it("passes parsed doctor arguments to the doctor handler", async () => {
    const install = vi.fn(async () => true);
    const doctor = vi.fn(async (_args: DoctorArgs) => true);

    const exitCode = await main(["doctor", "--dir", "/x"], { install, doctor }, () => {});

    expect(exitCode).toBe(0);
    expect(doctor).toHaveBeenCalledWith({ dir: "/x" });
  });

  it("passes parsed doctor arguments including --no-mcp to the doctor handler", async () => {
    const install = vi.fn(async () => true);
    const doctor = vi.fn(async (_args: DoctorArgs) => true);

    const exitCode = await main(
      ["doctor", "--dir", "/x", "--no-mcp"],
      { install, doctor },
      () => {}
    );

    expect(exitCode).toBe(0);
    expect(doctor).toHaveBeenCalledWith({ dir: "/x", mcp: false });
  });

  it("prints help without invoking handlers", async () => {
    const install = vi.fn(async () => true);
    const doctor = vi.fn(async () => true);
    const lines: string[] = [];

    await expect(main(["--help"], { install, doctor }, (line) => lines.push(line))).resolves.toBe(0);
    expect(lines.join("\n")).toContain("ai-delegator install");
    expect(install).not.toHaveBeenCalled();
    expect(doctor).not.toHaveBeenCalled();
  });

  it("prints help mentioning --agents and interactive terminal mode", async () => {
    const install = vi.fn(async () => true);
    const doctor = vi.fn(async () => true);
    const lines: string[] = [];

    await expect(
      main(["--help"], { install, doctor }, (line) => lines.push(line))
    ).resolves.toBe(0);
    const text = lines.join("\n");
    expect(text).toContain("--agents claude,codex,agy");
    expect(text).toContain("doctor [--dir DIR] [--no-mcp]");
    expect(text).toContain("terminal without --yes");
    expect(install).not.toHaveBeenCalled();
    expect(doctor).not.toHaveBeenCalled();
  });

  it("prints version 1.4.0 with --version", async () => {
    const lines: string[] = [];
    await expect(
      main(["--version"], undefined, (line) => lines.push(line))
    ).resolves.toBe(0);
    expect(lines[0]).toBe("1.4.0");
  });


  it.skipIf(process.platform === "win32")("treats an npm-style symlinked bin as direct invocation", () => {
    const dir = mkdtempSync(join(tmpdir(), "ai-delegator-cli-"));
    const target = join(dir, "dist", "cli", "index.js");
    const binDir = join(dir, "node_modules", ".bin");
    const link = join(binDir, "ai-delegator");

    try {
      mkdirSync(join(dir, "dist", "cli"), { recursive: true });
      mkdirSync(binDir, { recursive: true });
      writeFileSync(target, "// target\n");
      symlinkSync(target, link);

      expect(
        isDirectCliInvocation(pathToFileURL(target).href, link)
      ).toBe(true);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });

  it("returns 2 for an unknown command", async () => {
    const handlers = {
      install: vi.fn(async () => true),
      doctor: vi.fn(async () => true),
    };

    await expect(main(["wat"], handlers, () => {})).resolves.toBe(2);
  });
});
