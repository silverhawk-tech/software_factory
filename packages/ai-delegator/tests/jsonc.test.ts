import { mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { readJsoncObject } from "../src/cli/jsonc.js";

async function fileWith(content: string): Promise<string> {
  const path = join(await mkdtemp(join(tmpdir(), "jsonc-")), "c.json");
  await writeFile(path, content, "utf8");
  return path;
}

describe("readJsoncObject", () => {
  it.each(["", "  \r\n\t"])("treats a blank file as {}", async (blank) => {
    const doc = await readJsoncObject(await fileWith(blank), "Config");
    expect(doc.parsed).toEqual({});
  });

  it("reports the line of a real syntax error", async () => {
    const path = await fileWith('{\n  "a": 1\n  "b": 2\n}');
    await expect(readJsoncObject(path, "Config")).rejects.toThrow(
      /not valid JSONC: .*\(line 3, /
    );
  });
});
