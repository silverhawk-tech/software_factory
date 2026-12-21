import { existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  getCliInvocation,
  getCliSpawnOptions,
} from "../src/cli/process.js";
import {
  getMcpLaunchCommand,
  PACKAGE_NAME,
  PACKAGE_VERSION,
} from "../src/cli/package.js";
import { runCommand } from "../src/runner.js";

describe("platform-specific CLI behavior", () => {
  it("avoids shell:true on all platforms", () => {
    expect(getCliSpawnOptions().shell).toBe(false);
  });

  it("runs commands directly on Linux", () => {
    expect(getCliInvocation("claude", ["--version"], "linux")).toEqual({
      command: "claude",
      args: ["--version"],
    });
  });

  describe.runIf(process.platform === "win32")(
    "Windows executable resolution (real filesystem, fixture PATH)",
    () => {
      let fixtureDir: string;
      let previousPath: string | undefined;

      beforeEach(() => {
        fixtureDir = mkdtempSync(join(tmpdir(), "ai-delegator-platform-"));
        writeFileSync(join(fixtureDir, "fakeapp.exe"), "");
        writeFileSync(join(fixtureDir, "fakecmd.cmd"), "@echo off\n");

        previousPath = process.env.PATH;
        process.env.PATH = `${fixtureDir}${previousPath ? ";" + previousPath : ""}`;
      });

      afterEach(() => {
        process.env.PATH = previousPath;
        rmSync(fixtureDir, { recursive: true, force: true });
      });

      it("spawns a native .exe directly, bypassing cmd.exe entirely", () => {
        const invocation = getCliInvocation("fakeapp", ["--version"]);

        expect(existsSync(invocation.command)).toBe(true);
        expect(invocation.command.toLowerCase()).toContain("fakeapp.exe");
        expect(invocation.args).toEqual(["--version"]);
      });

      it("wraps a .cmd shim in cmd.exe so PATHEXT resolution works", () => {
        const invocation = getCliInvocation("fakecmd", ["--version"]);

        expect(invocation.command.toLowerCase()).toContain("cmd.exe");
        expect(invocation.args).toEqual([
          "/d",
          "/s",
          "/c",
          "fakecmd",
          "--version",
        ]);
      });

      it.each([
        ["percent/env-var expansion", "check %SECRET_VAR% now"],
        ["ampersand command separator", "a & b"],
        ["pipe command separator", "a | b"],
        ["redirect operators", "a < b > c"],
        ["caret escape character", "a ^ b"],
        ["embedded double quote", 'a " b'],
        ["embedded newline", "a\nb"],
      ])(
        "refuses a %s argument routed through a .cmd shim instead of risking cmd.exe reinterpretation",
        (_label, arg) => {
          expect(() => getCliInvocation("fakecmd", [arg])).toThrow(
            /refusing to run/i
          );
        }
      );

      it("still allows a .cmd shim argument with none of the unsafe characters", () => {
        const invocation = getCliInvocation("fakecmd", [
          "a completely ordinary task description (with parens)",
        ]);

        expect(invocation.args).toEqual([
          "/d",
          "/s",
          "/c",
          "fakecmd",
          "a completely ordinary task description (with parens)",
        ]);
      });

      it("refuses a % argument for an unresolvable command falling back to cmd.exe", () => {
        expect(() =>
          getCliInvocation("totally-unknown-command-xyz", ["100%"])
        ).toThrow(/refusing to run/i);
      });

      it("falls back to cmd.exe for a command it cannot resolve itself", () => {
        const invocation = getCliInvocation("totally-unknown-command-xyz", [
          "--version",
        ]);

        expect(invocation.command.toLowerCase()).toContain("cmd.exe");
        expect(invocation.args).toEqual([
          "/d",
          "/s",
          "/c",
          "totally-unknown-command-xyz",
          "--version",
        ]);
      });
    }
  );

  describe.runIf(process.platform === "win32")(
    "runCommand against a real .cmd fixture (end-to-end, not just shape)",
    () => {
      let fixtureDir: string;
      let previousPath: string | undefined;

      beforeEach(() => {
        fixtureDir = mkdtempSync(join(tmpdir(), "ai-delegator-cmdexec-"));
        writeFileSync(
          join(fixtureDir, "echoarg.cmd"),
          "@echo off\r\necho ARG1=%~1\r\n"
        );

        previousPath = process.env.PATH;
        process.env.PATH = `${fixtureDir};${previousPath ?? ""}`;
      });

      afterEach(() => {
        process.env.PATH = previousPath;
        rmSync(fixtureDir, { recursive: true, force: true });
      });

      it.each([
        "a & b",
        "a | b",
        "a < b > c",
        "a ^ b",
        'a " b',
        "check %SECRET_VAR% now",
      ])(
        "never spawns cmd.exe for the unsafe argument %j (rejected up front)",
        async (arg) => {
          await expect(
            runCommand(["echoarg", arg], process.cwd())
          ).rejects.toThrow(/refusing to run/i);
        }
      );

      it("still executes correctly for an ordinary argument", async () => {
        const result = await runCommand(
          ["echoarg", "a completely ordinary task"],
          process.cwd()
        );

        expect(result.exitCode).toBe(0);
        expect(result.stdout.trim()).toBe("ARG1=a completely ordinary task");
      });
    }
  );

  it("registers the pinned npx package when run from the npx cache", () => {
    const npxEntry = "/home/u/.npm/_npx/abc/node_modules/pkg/dist/cli/index.js";

    expect(getMcpLaunchCommand("win32", npxEntry)).toEqual([
      "cmd",
      "/c",
      "npx",
      "-y",
      `${PACKAGE_NAME}@${PACKAGE_VERSION}`,
      "serve",
    ]);

    expect(
      getMcpLaunchCommand(
        "win32",
        "C:\\Users\\u\\AppData\\Local\\npm-cache\\_npx\\abc\\node_modules\\pkg\\dist\\cli\\index.js"
      )
    ).toEqual(expect.arrayContaining(["npx", "serve"]));

    expect(getMcpLaunchCommand("linux", npxEntry)).toEqual([
      "npx",
      "-y",
      `${PACKAGE_NAME}@${PACKAGE_VERSION}`,
      "serve",
    ]);
  });

  it("registers its own stable path for checkouts and non-npx installs", () => {
    for (const entry of [
      "/home/u/src/ai-delegator/dist/cli/index.js",
      "/usr/lib/node_modules/pkg/dist/cli/index.js",
      "C:\\src\\ai-delegator\\dist\\cli\\index.js",
    ]) {
      expect(getMcpLaunchCommand("linux", entry)).toEqual([
        "node",
        entry,
        "serve",
      ]);
    }
  });
});
