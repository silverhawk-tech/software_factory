import { describe, expect, it } from "vitest";
import { ensureSystemTools } from "../src/cli/sysdeps.js";
import type { CommandResult, CommandRunner } from "../src/cli/types.js";

const ok: CommandResult = { exitCode: 0, stdout: "/usr/bin/x\n", stderr: "" };
const fail: CommandResult = { exitCode: 1, stdout: "", stderr: "not found" };

describe("ensureSystemTools", () => {
  it("makes no install calls when both curl and git are present", async () => {
    const calls: [string, string[]][] = [];
    const run: CommandRunner = async (cmd, args) => {
      calls.push([cmd, args]);
      return ok;
    };

    await ensureSystemTools(run, () => {});

    expect(calls).toEqual([
      ["which", ["curl"]],
      ["which", ["git"]],
    ]);
  });

  it("installs missing curl via apt-get and re-checks which", async () => {
    const calls: [string, string[]][] = [];
    let curlInstalled = false;
    const run: CommandRunner = async (cmd, args) => {
      calls.push([cmd, args]);
      if (cmd === "which" && args[0] === "curl") {
        return curlInstalled ? ok : fail;
      }
      if (cmd === "which" && args[0] === "git") return ok;
      if (cmd === "which" && args[0] === "apt-get") return ok;
      if (cmd === "apt-get") {
        curlInstalled = true;
        return ok;
      }
      return fail;
    };

    await ensureSystemTools(run, () => {});

    expect(calls).toContainEqual(["apt-get", ["install", "-y", "curl"]]);
  });

  it("supports pacman when apt-get and dnf are missing", async () => {
    const calls: [string, string[]][] = [];
    let gitInstalled = false;
    const run: CommandRunner = async (cmd, args) => {
      calls.push([cmd, args]);
      if (cmd === "which" && args[0] === "curl") return ok;
      if (cmd === "which" && args[0] === "git") {
        return gitInstalled ? ok : fail;
      }
      if (cmd === "which" && args[0] === "pacman") return ok;
      if (cmd === "pacman") {
        gitInstalled = true;
        return ok;
      }
      return fail;
    };

    await ensureSystemTools(run, () => {});

    expect(calls).toContainEqual(["pacman", ["-S", "--noconfirm", "git"]]);
  });

  it("throws with manual command when no supported package manager is present", async () => {
    const run: CommandRunner = async () => fail;

    await expect(ensureSystemTools(run, () => {})).rejects.toThrow(
      /install curl/
    );
  });

  it("throws naming the tool when package manager install exits non-zero", async () => {
    const run: CommandRunner = async (cmd, args) => {
      if (cmd === "which" && args[0] === "apt-get") return ok;
      return fail;
    };

    await expect(ensureSystemTools(run, () => {})).rejects.toThrow(/curl/);
  });

  it("throws naming the tool when tool is still missing after install", async () => {
    const run: CommandRunner = async (cmd, args) => {
      if (cmd === "which" && args[0] === "apt-get") return ok;
      if (cmd === "apt-get") return ok;
      return fail;
    };

    await expect(ensureSystemTools(run, () => {})).rejects.toThrow(/curl/);
  });
});

describe("ensureSystemTools on apt", () => {
  it("refreshes package lists before installing", async () => {
    const calls: string[] = [];
    let curlInstalled = false;
    const run: CommandRunner = async (cmd, args) => {
      calls.push([cmd, ...args].join(" "));
      if (cmd === "which" && args[0] === "curl") return curlInstalled ? ok : fail;
      if (cmd === "which" && args[0] === "git") return ok;
      if (cmd === "which" && args[0] === "apt-get") return ok;
      if (cmd === "apt-get" && args[0] === "install") curlInstalled = true;
      return ok;
    };
    await ensureSystemTools(run, () => {});
    const update = calls.indexOf("apt-get update");
    const install = calls.indexOf("apt-get install -y curl");
    expect(update).toBeGreaterThan(-1);
    expect(update).toBeLessThan(install);
  });
});
