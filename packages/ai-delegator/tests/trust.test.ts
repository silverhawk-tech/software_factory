import { mkdir, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { describe, expect, it } from "vitest";
import { trustFolder } from "../src/cli/trust.js";

const FOLDER = "/home/user/work";

describe("trustFolder", () => {
  describe("claude (~/.claude.json)", () => {
    it("creates missing file with trust entry", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-claude-"));
      const file = join(home, ".claude.json");

      await expect(trustFolder("claude", FOLDER, home)).resolves.toBe("added");

      const parsed = JSON.parse(await readFile(file, "utf8"));
      expect(parsed.projects[FOLDER].hasTrustDialogAccepted).toBe(true);
    });

    it("handles an empty file", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-claude-"));
      const file = join(home, ".claude.json");
      await writeFile(file, "", "utf8");

      await expect(trustFolder("claude", FOLDER, home)).resolves.toBe("added");

      const parsed = JSON.parse(await readFile(file, "utf8"));
      expect(parsed.projects[FOLDER].hasTrustDialogAccepted).toBe(true);
    });

    it("preserves existing content and // comments, and is byte-identical on repeat", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-claude-"));
      const file = join(home, ".claude.json");
      await writeFile(
        file,
        `{\n  // user comment in claude config\n  "theme": "dark"\n}\n`,
        "utf8"
      );

      await expect(trustFolder("claude", FOLDER, home)).resolves.toBe("added");
      const afterFirst = await readFile(file, "utf8");
      expect(afterFirst).toContain("// user comment in claude config");
      expect(afterFirst).toContain('"theme": "dark"');

      await expect(trustFolder("claude", FOLDER, home)).resolves.toBe(
        "already"
      );
      const afterSecond = await readFile(file, "utf8");
      expect(afterSecond).toBe(afterFirst);
    });

    it("normalises trailing slash so it matches no-slash input", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-claude-"));
      const file = join(home, ".claude.json");

      await expect(trustFolder("claude", `${FOLDER}/`, home)).resolves.toBe(
        "added"
      );
      await expect(trustFolder("claude", FOLDER, home)).resolves.toBe(
        "already"
      );

      const parsed = JSON.parse(await readFile(file, "utf8"));
      expect(Object.keys(parsed.projects)).toEqual([FOLDER]);
    });
  });

  describe("codex (~/.codex/config.toml)", () => {
    it("creates missing file and parent dir with trust entry", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-codex-"));
      const file = join(home, ".codex", "config.toml");

      await expect(trustFolder("codex", FOLDER, home)).resolves.toBe("added");

      const text = await readFile(file, "utf8");
      expect(text).toContain(`[projects."${FOLDER}"]`);
      expect(text).toContain('trust_level = "trusted"');
    });

    it("handles an empty file", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-codex-"));
      const file = join(home, ".codex", "config.toml");
      await mkdir(dirname(file), { recursive: true });
      await writeFile(file, "", "utf8");

      await expect(trustFolder("codex", FOLDER, home)).resolves.toBe("added");

      const text = await readFile(file, "utf8");
      expect(text).toBe(`\n[projects."${FOLDER}"]\ntrust_level = "trusted"\n`);
    });

    it("preserves existing content and comments, and is byte-identical on repeat", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-codex-"));
      const file = join(home, ".codex", "config.toml");
      await mkdir(dirname(file), { recursive: true });
      await writeFile(file, `# existing comment\nmodel = "o3"\n`, "utf8");

      await expect(trustFolder("codex", FOLDER, home)).resolves.toBe("added");
      const afterFirst = await readFile(file, "utf8");
      expect(afterFirst).toContain("# existing comment");
      expect(afterFirst).toContain('model = "o3"');

      await expect(trustFolder("codex", FOLDER, home)).resolves.toBe("already");
      const afterSecond = await readFile(file, "utf8");
      expect(afterSecond).toBe(afterFirst);
    });

    it("normalises trailing slash so it matches no-slash input", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-codex-"));
      const file = join(home, ".codex", "config.toml");

      await expect(trustFolder("codex", `${FOLDER}/`, home)).resolves.toBe(
        "added"
      );
      const afterFirst = await readFile(file, "utf8");
      await expect(trustFolder("codex", FOLDER, home)).resolves.toBe("already");
      const afterSecond = await readFile(file, "utf8");
      expect(afterSecond).toBe(afterFirst);
      expect(afterSecond).toContain(`[projects."${FOLDER}"]`);
      expect(afterSecond).not.toContain(`[projects."${FOLDER}/"]`);
    });

    it("appends real table when header is commented out", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-codex-"));
      const file = join(home, ".codex", "config.toml");
      await mkdir(dirname(file), { recursive: true });
      await writeFile(
        file,
        `# [projects."${FOLDER}"]\n# trust_level = "trusted"\n`,
        "utf8"
      );

      await expect(trustFolder("codex", FOLDER, home)).resolves.toBe("added");
      const text = await readFile(file, "utf8");
      expect(text).toContain(`# [projects."${FOLDER}"]`);
      expect(text).toContain(
        `\n[projects."${FOLDER}"]\ntrust_level = "trusted"\n`
      );
    });

    it("throws when existing table has a different trust_level", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-codex-"));
      const file = join(home, ".codex", "config.toml");
      await mkdir(dirname(file), { recursive: true });
      await writeFile(
        file,
        `[projects."${FOLDER}"]\ntrust_level = "untrusted"\n`,
        "utf8"
      );

      const header = `[projects."${FOLDER}"]`;
      await expect(trustFolder("codex", FOLDER, home)).rejects.toThrow(
        `${header} already exists in ${file} with a different trust_level; edit it manually`
      );
    });

    it("escapes double quotes in folder path", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-codex-"));
      const folderWithQuote = '/home/user/quote"dir';
      await expect(
        trustFolder("codex", folderWithQuote, home)
      ).resolves.toBe("added");

      const file = join(home, ".codex", "config.toml");
      const text = await readFile(file, "utf8");
      expect(text).toContain('[projects."/home/user/quote\\"dir"]');
    });
  });

  describe("agy (~/.gemini/antigravity-cli/settings.json)", () => {
    it("creates missing file and parent dirs with trust entry", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-agy-"));
      const file = join(home, ".gemini", "antigravity-cli", "settings.json");

      await expect(trustFolder("agy", FOLDER, home)).resolves.toBe("added");

      const parsed = JSON.parse(await readFile(file, "utf8"));
      expect(parsed.trustedWorkspaces).toEqual([FOLDER]);
    });

    it("handles an empty file", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-agy-"));
      const file = join(home, ".gemini", "antigravity-cli", "settings.json");
      await mkdir(dirname(file), { recursive: true });
      await writeFile(file, "", "utf8");

      await expect(trustFolder("agy", FOLDER, home)).resolves.toBe("added");

      const parsed = JSON.parse(await readFile(file, "utf8"));
      expect(parsed.trustedWorkspaces).toEqual([FOLDER]);
    });

    it("preserves existing content and // comments, and is byte-identical on repeat", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-agy-"));
      const file = join(home, ".gemini", "antigravity-cli", "settings.json");
      await mkdir(dirname(file), { recursive: true });
      await writeFile(
        file,
        `{\n  // agy comment\n  "enableTelemetry": false,\n  "trustedWorkspaces": ["/existing"]\n}\n`,
        "utf8"
      );

      await expect(trustFolder("agy", FOLDER, home)).resolves.toBe("added");
      const afterFirst = await readFile(file, "utf8");
      expect(afterFirst).toContain("// agy comment");
      expect(afterFirst).toContain('"enableTelemetry": false');
      expect(afterFirst).toContain('"/existing"');
      expect(afterFirst).toContain(`"${FOLDER}"`);

      await expect(trustFolder("agy", FOLDER, home)).resolves.toBe("already");
      const afterSecond = await readFile(file, "utf8");
      expect(afterSecond).toBe(afterFirst);
    });

    it("normalises trailing slash so it matches no-slash input", async () => {
      const home = await mkdtemp(join(tmpdir(), "trust-agy-"));
      const file = join(home, ".gemini", "antigravity-cli", "settings.json");

      await expect(trustFolder("agy", `${FOLDER}/`, home)).resolves.toBe(
        "added"
      );
      await expect(trustFolder("agy", FOLDER, home)).resolves.toBe("already");

      const parsed = JSON.parse(await readFile(file, "utf8"));
      expect(parsed.trustedWorkspaces).toEqual([FOLDER]);
    });
  });

  describe("control characters", () => {
    const clients = ["claude", "codex", "agy"] as const;

    for (const id of clients) {
      it(`throws for ${id} when folder contains control characters`, async () => {
        const home = await mkdtemp(join(tmpdir(), `trust-ctrl-${id}-`));
        await expect(
          trustFolder(id, "/home/user/\x00invalid", home)
        ).rejects.toThrow();
        await expect(
          trustFolder(id, "/home/user/\x1finvalid", home)
        ).rejects.toThrow();
        await expect(
          trustFolder(id, "/home/user/\ninvalid", home)
        ).rejects.toThrow();
      });
    }
  });
});
