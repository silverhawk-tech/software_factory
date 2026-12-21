import { readFileSync, realpathSync } from "node:fs";
import { fileURLToPath } from "node:url";

type PackageMetadata = {
  name: string;
  version: string;
};

const metadata = JSON.parse(
  readFileSync(new URL("../../package.json", import.meta.url), "utf8")
) as PackageMetadata;

export const PACKAGE_NAME = metadata.name;
export const PACKAGE_VERSION = metadata.version;

function resolveCliEntry(): string {
  const entry = fileURLToPath(new URL("./index.js", import.meta.url));
  try {
    return realpathSync(entry);
  } catch {
    return entry;
  }
}

// The npx cache (`_npx`) can be pruned at any time, so a CLI run from it
// registers the pinned published package. Anywhere else (a git checkout, a
// global install, a local tarball install) the CLI registers its own stable
// path, so unpublished builds can be installed and tested directly. `node` is
// resolved from PATH, like `npx`, so a Node upgrade does not break it.
export function getMcpLaunchCommand(
  platform: NodeJS.Platform = process.platform,
  cliEntry: string = resolveCliEntry()
): string[] {
  if (!cliEntry.split(/[\\/]/).includes("_npx")) {
    return ["node", cliEntry, "serve"];
  }

  const npxCommand = [
    "npx",
    "-y",
    `${PACKAGE_NAME}@${PACKAGE_VERSION}`,
    "serve",
  ];

  return platform === "win32"
    ? ["cmd", "/c", ...npxCommand]
    : npxCommand;
}
