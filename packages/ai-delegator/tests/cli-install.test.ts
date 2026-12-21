import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";
import {
  CLI_INSTALLS,
  installOfficialClis,
  pathHint,
} from "../src/cli/cli-install.js";
import type { CommandResult, CommandRunner } from "../src/cli/types.js";

function ok(stdout = ""): CommandResult {
  return { exitCode: 0, stdout, stderr: "" };
}

function fail(stderr = "error", exitCode = 1): CommandResult {
  return { exitCode, stdout: "", stderr };
}

describe("cli-install", () => {
  it("defines official install specs for claude, codex, and agy", () => {
    expect(CLI_INSTALLS).toEqual([
      {
        id: "claude",
        binary: "claude",
        url: "https://claude.ai/install.sh",
        shell: "bash",
      },
      {
        id: "codex",
        binary: "codex",
        url: "https://chatgpt.com/codex/install.sh",
        shell: "sh",
      },
      {
        id: "agy",
        binary: "agy",
        url: "https://antigravity.google/cli/install.sh",
        shell: "bash",
      },
    ]);
  });

  it("marks present CLIs without downloading or running installers", async () => {
    const run = vi.fn<CommandRunner>(async (cmd) => {
      if (cmd === "which") return ok("/usr/bin/tool\n");
      return fail("unexpected command");
    });
    const download = vi.fn(async () => {});
    const confirm = vi.fn(async () => true);

    const results = await installOfficialClis({
      run,
      download,
      confirm,
      yes: false,
      tmpDir: "/tmp/test-cli-install",
      log: () => {},
    });

    expect(results).toEqual([
      { id: "claude", status: "present" },
      { id: "codex", status: "present" },
      { id: "agy", status: "present" },
    ]);
    expect(download).not.toHaveBeenCalled();
    expect(confirm).not.toHaveBeenCalled();
    expect(run).toHaveBeenCalledTimes(3);
  });

  it("processes only specified specs when only is provided", async () => {
    const run = vi.fn<CommandRunner>(async (cmd) => {
      if (cmd === "which") return fail("", 1);
      if (cmd === "bash" || cmd === "sh") return ok();
      return fail("unexpected");
    });
    const download = vi.fn(async () => {});
    const confirm = vi.fn(async () => false);

    const results = await installOfficialClis({
      run,
      download,
      confirm,
      yes: true,
      tmpDir: "/tmp/inst",
      log: () => {},
      only: ["claude"],
    });

    expect(results).toEqual([{ id: "claude", status: "installed" }]);
    expect(download).toHaveBeenCalledTimes(1);
    expect(download).toHaveBeenCalledWith(
      "https://claude.ai/install.sh",
      "/tmp/inst/claude-install.sh"
    );
    expect(run).toHaveBeenCalledWith("which", ["claude"]);
    expect(run).not.toHaveBeenCalledWith("which", ["codex"]);
    expect(run).not.toHaveBeenCalledWith("which", ["agy"]);
  });

  it("processes subset of specs when only contains multiple agents", async () => {
    const run = vi.fn<CommandRunner>(async (cmd) => {
      if (cmd === "which") return ok("/usr/bin/tool\n");
      return fail("unexpected");
    });
    const download = vi.fn(async () => {});
    const confirm = vi.fn(async () => false);

    const results = await installOfficialClis({
      run,
      download,
      confirm,
      yes: false,
      tmpDir: "/tmp/inst",
      log: () => {},
      only: ["codex", "agy"],
    });

    expect(results).toEqual([
      { id: "codex", status: "present" },
      { id: "agy", status: "present" },
    ]);
    expect(run).toHaveBeenCalledTimes(2);
    expect(run).toHaveBeenCalledWith("which", ["codex"]);
    expect(run).toHaveBeenCalledWith("which", ["agy"]);
    expect(run).not.toHaveBeenCalledWith("which", ["claude"]);
  });

  it("downloads and runs the official script once per missing CLI when yes is true", async () => {
    const run = vi.fn<CommandRunner>(async (cmd) => {
      if (cmd === "which") return fail("", 1);
      if (cmd === "bash" || cmd === "sh") return ok();
      return fail("unexpected");
    });
    const download = vi.fn(async () => {});
    const confirm = vi.fn(async () => false);
    const logs: string[] = [];

    const results = await installOfficialClis({
      run,
      download,
      confirm,
      yes: true,
      tmpDir: "/tmp/inst",
      log: (l) => logs.push(l),
    });

    expect(results).toEqual([
      { id: "claude", status: "installed" },
      { id: "codex", status: "installed" },
      { id: "agy", status: "installed" },
    ]);
    expect(confirm).not.toHaveBeenCalled();
    expect(download).toHaveBeenCalledTimes(3);
    expect(download).toHaveBeenCalledWith(
      "https://claude.ai/install.sh",
      "/tmp/inst/claude-install.sh"
    );
    expect(download).toHaveBeenCalledWith(
      "https://chatgpt.com/codex/install.sh",
      "/tmp/inst/codex-install.sh"
    );
    expect(download).toHaveBeenCalledWith(
      "https://antigravity.google/cli/install.sh",
      "/tmp/inst/agy-install.sh"
    );
    expect(run).toHaveBeenCalledWith("bash", ["/tmp/inst/claude-install.sh"]);
    expect(run).toHaveBeenCalledWith("sh", ["/tmp/inst/codex-install.sh"]);
    expect(run).toHaveBeenCalledWith("bash", ["/tmp/inst/agy-install.sh"]);
    expect(logs.some((l) => l.includes("https://claude.ai/install.sh"))).toBe(
      true
    );
  });

  it("marks declined and does not run script when confirm returns false", async () => {
    const events: string[] = [];
    const run = vi.fn<CommandRunner>(async (cmd, args) => {
      if (cmd === "which") return fail("", 1);
      events.push(`run:${cmd}:${args.join(",")}`);
      return ok();
    });
    const download = vi.fn(async () => {
      events.push("download");
    });
    const confirm = vi.fn(async () => {
      events.push("confirm");
      return false;
    });
    const logs: string[] = [];

    const results = await installOfficialClis({
      run,
      download,
      confirm,
      yes: false,
      tmpDir: "/tmp/inst",
      log: (l) => {
        events.push(`log:${l}`);
        logs.push(l);
      },
    });

    expect(results).toEqual([
      { id: "claude", status: "declined" },
      { id: "codex", status: "declined" },
      { id: "agy", status: "declined" },
    ]);
    expect(confirm).toHaveBeenCalledTimes(3);
    expect(events.filter((e) => e.startsWith("run:"))).toEqual([]);
    const firstLogIdx = events.findIndex((e) =>
      e.includes("https://claude.ai/install.sh")
    );
    const firstConfirmIdx = events.indexOf("confirm");
    expect(firstLogIdx).toBeGreaterThanOrEqual(0);
    expect(firstLogIdx).toBeLessThan(firstConfirmIdx);
  });

  it("reports failed when download throws, does not run script, and continues to next CLI", async () => {
    const run = vi.fn<CommandRunner>(async (cmd) => {
      if (cmd === "which") return fail("", 1);
      return ok();
    });
    const download = vi.fn(async (url: string) => {
      if (url.includes("claude")) {
        throw new Error("network failure");
      }
    });

    const results = await installOfficialClis({
      run,
      download,
      confirm: async () => true,
      yes: true,
      tmpDir: "/tmp/inst",
      log: () => {},
    });

    expect(results).toEqual([
      { id: "claude", status: "failed", message: "network failure" },
      { id: "codex", status: "installed" },
      { id: "agy", status: "installed" },
    ]);
    expect(run).not.toHaveBeenCalledWith("bash", [
      "/tmp/inst/claude-install.sh",
    ]);
    expect(run).toHaveBeenCalledWith("sh", ["/tmp/inst/codex-install.sh"]);
    expect(run).toHaveBeenCalledWith("bash", ["/tmp/inst/agy-install.sh"]);
  });

  it("reports failed when downloaded script file is empty and does not run it", async () => {
    const tempDir = mkdtempSync(join(tmpdir(), "cli-install-empty-"));
    try {
      const run = vi.fn<CommandRunner>(async (cmd) => {
        if (cmd === "which") return fail("", 1);
        return ok();
      });
      const download = vi.fn(async (_url: string, dest: string) => {
        if (dest.includes("claude")) {
          writeFileSync(dest, "");
        } else {
          writeFileSync(dest, "#!/bin/sh\necho ok\n");
        }
      });

      const results = await installOfficialClis({
        run,
        download,
        confirm: async () => true,
        yes: true,
        tmpDir: tempDir,
        log: () => {},
      });

      expect(results[0]?.id).toBe("claude");
      expect(results[0]?.status).toBe("failed");
      expect(results[1]).toEqual({ id: "codex", status: "installed" });
      expect(results[2]).toEqual({ id: "agy", status: "installed" });
      expect(run).not.toHaveBeenCalledWith("bash", [
        join(tempDir, "claude-install.sh"),
      ]);
    } finally {
      rmSync(tempDir, { recursive: true, force: true });
    }
  });

  it("reports failed when installer script exits non-zero", async () => {
    const run = vi.fn<CommandRunner>(async (cmd, args) => {
      if (cmd === "which") return fail("", 1);
      if (args[0]?.includes("codex")) return fail("codex script error", 2);
      return ok();
    });

    const results = await installOfficialClis({
      run,
      download: async () => {},
      confirm: async () => true,
      yes: true,
      tmpDir: "/tmp/inst",
      log: () => {},
    });

    expect(results).toEqual([
      { id: "claude", status: "installed" },
      { id: "codex", status: "failed", message: "codex script error" },
      { id: "agy", status: "installed" },
    ]);
  });

  it("pathHint returns export line only when ~/.local/bin is missing from PATH", () => {
    expect(pathHint("/usr/local/bin:/usr/bin:/bin", "/home/user")).toBe(
      'export PATH="$HOME/.local/bin:$PATH"'
    );
    expect(
      pathHint("/home/user/.local/bin:/usr/local/bin:/usr/bin", "/home/user")
    ).toBeUndefined();
    expect(
      pathHint("/usr/bin:/home/user/.local/bin/", "/home/user/")
    ).toBeUndefined();
  });
});
