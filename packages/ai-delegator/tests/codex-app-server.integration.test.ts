import { expect, it } from "vitest";
import { codexAppServerRequest } from "../src/providers/codex-app-server.js";

it("can request Codex models through the generic app-server client", async () => {
  const result = await codexAppServerRequest<{
    data: Array<{ model: string }>;
  }>(
    "/work/ai-delegator",
    "model/list",
    {
      limit: 100,
      cursor: null,
      includeHidden: false,
    }
  );

  expect(result.data.length).toBeGreaterThan(0);
}, 15000);

import { chmod, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

it("handles Codex stdin errors when the app-server exits immediately", async () => {
  const dir = await mkdtemp(join(tmpdir(), "fake-codex-"));
  const fakeCodex = join(dir, "codex");
  const originalPath = process.env.PATH;

  await writeFile(fakeCodex, "#!/bin/sh\nexit 0\n");
  await chmod(fakeCodex, 0o755);

  process.env.PATH = `${dir}:${originalPath}`;

  try {
    await expect(
      codexAppServerRequest(process.cwd(), "model/list")
    ).rejects.toThrow();
  } finally {
    process.env.PATH = originalPath;
    await rm(dir, { recursive: true, force: true });
  }
});
