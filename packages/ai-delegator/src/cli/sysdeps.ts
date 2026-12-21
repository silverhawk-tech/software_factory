import type { CommandRunner } from "./types.js";

const SYSTEM_TOOLS = ["curl", "git"] as const;

type PackageManager = {
  command: string;
  refreshArgs?: string[];
  installArgs: (tool: string) => string[];
};

const PACKAGE_MANAGERS: readonly PackageManager[] = [
  {
    command: "apt-get",
    refreshArgs: ["update"],
    installArgs: (tool) => ["install", "-y", tool],
  },
  { command: "dnf", installArgs: (tool) => ["install", "-y", tool] },
  { command: "pacman", installArgs: (tool) => ["-S", "--noconfirm", tool] },
];

async function isPresent(run: CommandRunner, binary: string): Promise<boolean> {
  const result = await run("which", [binary]);
  return result.exitCode === 0;
}

async function detectPackageManager(
  run: CommandRunner
): Promise<PackageManager | undefined> {
  for (const manager of PACKAGE_MANAGERS) {
    if (await isPresent(run, manager.command)) {
      return manager;
    }
  }
  return undefined;
}

export async function ensureSystemTools(
  run: CommandRunner,
  log: (l: string) => void
): Promise<void> {
  for (const tool of SYSTEM_TOOLS) {
    if (await isPresent(run, tool)) {
      continue;
    }

    const manager = await detectPackageManager(run);
    if (!manager) {
      throw new Error(
        `Missing required tool "${tool}" and no supported package manager (apt-get, dnf, pacman) found. Please run manually: sudo apt-get install -y ${tool} (or install ${tool} with your system package manager)`
      );
    }

    const args = manager.installArgs(tool);
    const manualCmd = `sudo ${manager.command} ${args.join(" ")}`;
    log(`Installing ${tool} via ${manager.command}...`);

    if (manager.refreshArgs) {
      await run(manager.command, manager.refreshArgs);
    }
    const installResult = await run(manager.command, args);
    if (installResult.exitCode !== 0 || !(await isPresent(run, tool))) {
      throw new Error(
        `Failed to install required tool "${tool}". Try running manually: ${manualCmd}`
      );
    }
  }
}
