import type {
  ClientAdapter,
  ClientId,
  ClientInspection,
  CommandRunner,
} from "../types.js";

type NativeClientOptions = {
  id: ClientId;
  label: string;
  executable: string;
  runner: CommandRunner;
  launchCommand: string[];
  inspectArgs: string[];
  addArgs: (launchCommand: string[]) => string[];
  removeArgs: string[];
  currentMatcher?: (stdout: string, launchCommand: string[]) => boolean;
};

function inspectionDetails(stdout: string): string[] {
  const keys = new Set(["enabled", "transport", "command"]);

  return stdout
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => {
      const separator = line.indexOf(":");
      if (separator < 0) return false;
      return keys.has(line.slice(0, separator).trim().toLowerCase());
    });
}

export function createNativeClientAdapter(
  options: NativeClientOptions
): ClientAdapter {
  const {
    id,
    label,
    executable,
    runner,
    launchCommand,
    inspectArgs,
    addArgs,
    removeArgs,
    currentMatcher = (stdout, command) =>
      stdout.includes("ai-delegator") &&
      command.every((token) => stdout.includes(token)),
  } = options;

  async function detect() {
    const result = await runner(executable, ["--version"]);
    return !result.notFound && result.exitCode === 0;
  }

  async function inspect(): Promise<ClientInspection> {
    const result = await runner(executable, inspectArgs);

    if (result.notFound) {
      return { configured: false, current: false, detail: "client not found" };
    }

    if (result.exitCode !== 0) {
      return { configured: false, current: false };
    }

    const current = currentMatcher(result.stdout, launchCommand);

    const details = inspectionDetails(result.stdout);
    if (!current && launchCommand[0]) {
      details.push(`expected command: ${launchCommand[0]}`);
    }

    return {
      configured: true,
      current,
      detail: current ? "MCP configured" : "MCP registration is stale",
      details,
    };
  }

  async function configure(inspection?: ClientInspection) {
    const before = inspection ?? (await inspect());

    if (before.configured && before.current) {
      return;
    }

    if (before.configured) {
      await runner(executable, removeArgs);
    }

    const result = await runner(executable, addArgs(launchCommand));

    if (result.exitCode !== 0) {
      throw new Error(
        result.stderr.trim() ||
          result.stdout.trim() ||
          `${label} MCP registration failed`
      );
    }
  }

  return { id, label, detect, inspect, configure };
}
