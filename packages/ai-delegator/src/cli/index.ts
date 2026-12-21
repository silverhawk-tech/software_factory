#!/usr/bin/env node

import { realpathSync } from "node:fs";
import { mkdtemp, readdir } from "node:fs/promises";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline/promises";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createClientAdapters } from "./clients/index.js";
import { runCliCommand } from "./process.js";
import { runInstall } from "./install.js";
import { runDoctor } from "./doctor.js";
import { checkServerEntry } from "./server-check.js";
import { getMcpLaunchCommand, PACKAGE_VERSION } from "./package.js";
import { runServe } from "./serve.js";
import { executeDelegation } from "../delegator.js";
import { runDelegate } from "./delegate.js";
import { listAiModels } from "../models.js";
import { runModels } from "./models-cmd.js";
import { runStatus } from "./status-cmd.js";
import { getAiStatus } from "../status.js";
import { lookupUser } from "./privilege.js";
import { runInstallFull } from "./install-full.js";
import { checkUserSetup } from "./doctor-setup.js";
import { defaultBaselineDir, hasGit } from "./baseline.js";
import { removeMcpRegistrations } from "./mcp-remove.js";
import { runSetupPrompts, type FolderState, type PromptDeps } from "./prompts.js";
import type { ClientId } from "./types.js";

export const CLI_VERSION = PACKAGE_VERSION;

export type InstallArgs = {
  dir?: string;
  repo?: string;
  yes: boolean;
  mcp: boolean;
  agents?: ClientId[];
};

function parseAgentsList(
  val: string
): { agents: ClientId[] } | { error: string } {
  const parts = val.split(",");
  const seen = new Set<ClientId>();
  const agents: ClientId[] = [];

  for (const part of parts) {
    if (part !== "claude" && part !== "codex" && part !== "agy") {
      return { error: `Unknown agent: ${part} (use claude, codex, agy)` };
    }
    if (!seen.has(part)) {
      seen.add(part);
      agents.push(part);
    }
  }

  return { agents };
}

export function parseInstallArgs(
  argv: string[]
): InstallArgs | { error: string } {
  let dir: string | undefined;
  let repo: string | undefined;
  let yes = false;
  let mcp = true;
  let agents: ClientId[] | undefined;

  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "--yes") {
      yes = true;
    } else if (arg === "--no-mcp") {
      mcp = false;
    } else if (arg === "--dir") {
      if (i + 1 >= argv.length || argv[i + 1].startsWith("--")) {
        return { error: "Missing value for --dir" };
      }
      dir = argv[++i];
    } else if (arg.startsWith("--dir=")) {
      const val = arg.slice("--dir=".length);
      if (!val) {
        return { error: "Missing value for --dir" };
      }
      dir = val;
    } else if (arg === "--repo") {
      if (i + 1 >= argv.length || argv[i + 1].startsWith("--")) {
        return { error: "Missing value for --repo" };
      }
      repo = argv[++i];
    } else if (arg.startsWith("--repo=")) {
      const val = arg.slice("--repo=".length);
      if (!val) {
        return { error: "Missing value for --repo" };
      }
      repo = val;
    } else if (arg === "--agents") {
      if (i + 1 >= argv.length || argv[i + 1].startsWith("--")) {
        return { error: "Missing value for --agents" };
      }
      const val = argv[++i];
      if (!val) {
        return { error: "Missing value for --agents" };
      }
      const parsed = parseAgentsList(val);
      if ("error" in parsed) {
        return parsed;
      }
      agents = parsed.agents;
    } else if (arg.startsWith("--agents=")) {
      const val = arg.slice("--agents=".length);
      if (!val) {
        return { error: "Missing value for --agents" };
      }
      const parsed = parseAgentsList(val);
      if ("error" in parsed) {
        return parsed;
      }
      agents = parsed.agents;
    } else {
      return { error: `Unknown flag: ${arg}` };
    }
  }

  const result: InstallArgs = { yes, mcp };
  if (dir !== undefined) result.dir = dir;
  if (repo !== undefined) result.repo = repo;
  if (agents !== undefined) result.agents = agents;
  return result;
}

export type DoctorArgs = { dir?: string; mcp?: boolean };

export function parseDoctorArgs(
  argv: string[]
): DoctorArgs | { error: string } {
  let dir: string | undefined;
  let mcp: boolean | undefined;

  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "--no-mcp") {
      mcp = false;
    } else if (arg === "--dir") {
      if (i + 1 >= argv.length || argv[i + 1].startsWith("--")) {
        return { error: "Missing value for --dir" };
      }
      dir = argv[++i];
    } else if (arg.startsWith("--dir=")) {
      const val = arg.slice("--dir=".length);
      if (!val) {
        return { error: "Missing value for --dir" };
      }
      dir = val;
    } else {
      return { error: `Unknown flag: ${arg}` };
    }
  }

  const result: DoctorArgs = {};
  if (dir !== undefined) result.dir = dir;
  if (mcp !== undefined) result.mcp = mcp;
  return result;
}

export type CliHandlers = {
  install: (args: InstallArgs) => Promise<boolean>;
  doctor: (args: DoctorArgs) => Promise<boolean>;
  delegate?: (
    argv: string[],
    log?: (line: string) => void
  ) => Promise<number>;
  models?: (
    argv: string[],
    log?: (line: string) => void,
    errorLog?: (line: string) => void
  ) => Promise<number>;
  status?: (
    argv: string[],
    log?: (line: string) => void,
    errorLog?: (line: string) => void
  ) => Promise<number>;
};

export function printHelp(log: (line: string) => void = console.log) {
  log("ai-delegator");
  log("");
  log("Usage:");
  log("  sudo ai-delegator install [--dir DIR] [--repo URL] [--agents claude,codex,agy] [--yes] [--no-mcp]");
  log("  ai-delegator doctor [--dir DIR] [--no-mcp]");
  log("  ai-delegator delegate  Delegate a task to an agent CLI and write the output to a file");
  log("  ai-delegator models    List available models and reasoning levels for a provider");
  log("  ai-delegator status    Print usage/quota status for a provider (same JSON as get_ai_status)");
  log("  ai-delegator --version");
  log("  ai-delegator --help");
  log("");
  log("Install options:");
  log("  --dir DIR                   Baseline directory (default: git repo of current folder, or ~/dev)");
  log("  --repo URL                  Git repository to clone if directory is empty or missing");
  log("  --agents claude,codex,agy   Limit installation to specific agent CLIs (default: all three)");
  log("  --yes                       Non-interactive; auto-confirm vendor installer scripts");
  log("  --no-mcp                    Skip MCP server registration in client configurations");
  log("");
  log("When run in a terminal without --yes, install asks interactive setup questions.");
}

export async function runFullDoctor(
  args: { dir?: string; agents?: ClientId[]; mcp?: boolean },
  home: string
): Promise<boolean> {
  const adapters = createClientAdapters(runCliCommand, getMcpLaunchCommand());
  const serverEntry = fileURLToPath(new URL("../index.js", import.meta.url));
  const summary = await runDoctor(
    args.mcp === false ? [] : adapters,
    () => checkServerEntry(serverEntry)
  );

  let present: ClientId[] = [];
  for (const adapter of adapters) {
    try {
      if (await adapter.detect()) {
        present.push(adapter.id);
      }
    } catch {
      // ignore detection error
    }
  }

  if (args.agents) {
    present = present.filter((id) => args.agents!.includes(id));
  }

  const baseline = args.dir ?? defaultBaselineDir(process.cwd(), home);
  const setupResults = await checkUserSetup({
    baseline,
    home,
    present,
    run: runCliCommand,
  });

  for (const res of setupResults) {
    console.log(
      `${res.label.padEnd(13)} ${res.status === "healthy" ? "✓" : "✗"} ${res.message}`
    );
  }

  const setupOk = setupResults.every((r) => r.status !== "unhealthy");
  return summary.ok && setupOk;
}

function createDefaultHandlers(): CliHandlers {
  const home = process.env.SUDO_USER
    ? lookupUser(process.env.SUDO_USER)?.home ?? homedir()
    : homedir();

  return {
    install: async (args: InstallArgs) => {
      const defaultDir = defaultBaselineDir(process.cwd(), home);
      const dir = args.dir ?? defaultDir;
      const isInteractive = Boolean(process.stdin.isTTY && !args.yes);

      return await runInstallFull(
        {
          dir,
          repo: args.repo,
          yes: args.yes,
          mcp: args.mcp,
          agents: args.agents,
        },
        {
          platform: process.platform,
          env: process.env,
          getuid: process.getuid!,
          run: runCliCommand,
          confirm: async (question: string) => {
            const rl = createInterface({
              input: process.stdin,
              output: process.stdout,
            });
            try {
              const answer = await rl.question(question);
              const trimmed = answer.trim().toLowerCase();
              return trimmed === "y" || trimmed === "yes";
            } finally {
              rl.close();
            }
          },
          ...(isInteractive
            ? {
                prompt: async () => {
                  const ask = async (q: string): Promise<string> => {
                    const rl = createInterface({
                      input: process.stdin,
                      output: process.stdout,
                    });
                    try {
                      return await new Promise<string>((resolve, reject) => {
                        rl.once("close", () =>
                          reject(
                            new Error("Input closed before setup finished.")
                          )
                        );
                        rl.question(q).then(resolve, reject);
                      });
                    } finally {
                      rl.close();
                    }
                  };

                  const registeredMcp: ClientId[] = [];
                  for (const adapter of createClientAdapters(
                    runCliCommand,
                    getMcpLaunchCommand()
                  )) {
                    try {
                      if (await adapter.detect()) {
                        const status = await adapter.inspect();
                        if (status.configured) {
                          registeredMcp.push(adapter.id);
                        }
                      }
                    } catch {
                      // ignore errors
                    }
                  }

                  const folderState = async (
                    d: string
                  ): Promise<FolderState> => {
                    try {
                      const entries = await readdir(d);
                      if (entries.length === 0) {
                        return "empty";
                      }
                      if (hasGit(d)) {
                        return "git";
                      }
                      return "other";
                    } catch (err: unknown) {
                      if (
                        err &&
                        typeof err === "object" &&
                        "code" in err &&
                        (err as NodeJS.ErrnoException).code === "ENOENT"
                      ) {
                        return "missing";
                      }
                      return "other";
                    }
                  };

                  return await runSetupPrompts(
                    {
                      ask,
                      log: console.log,
                      defaultDir,
                      folderState,
                      registeredMcp,
                      home,
                    } as PromptDeps,
                    {
                      agents: args.agents,
                      dir: args.dir,
                      repo: args.repo,
                      mcp: args.mcp ? undefined : false,
                    }
                  );
                },
              }
            : {}),
          makeTmpDir: () => mkdtemp(join(tmpdir(), "ai-delegator-")),
          skillSource: fileURLToPath(new URL("../../skill", import.meta.url)),
          launchPrefix: `${process.execPath} ${realpathSync(fileURLToPath(import.meta.url))}`,
          runMcpInstall: async (ids) =>
            (
              await runInstall(
                createClientAdapters(
                  runCliCommand,
                  getMcpLaunchCommand()
                ).filter((a) => ids.includes(a.id))
              )
            ).ok,
          runMcpRemove: async (ids) => {
            for (const r of await removeMcpRegistrations(
              runCliCommand,
              home,
              ids
            )) {
              console.log(
                `${r.id}: MCP ${r.removed ? "removed" : "not found"}`
              );
            }
          },
          runDoctor: (d, o) =>
            runFullDoctor(
              { dir: d, agents: o.agents, mcp: o.mcp },
              home
            ),
          log: console.log,
        }
      );
    },
    doctor: async (args: DoctorArgs = {}) =>
      runFullDoctor(
        {
          dir: args.dir ?? defaultBaselineDir(process.cwd(), home),
          mcp: args.mcp,
        },
        home
      ),
    delegate: async (args: string[], l?: (line: string) => void) =>
      runDelegate(args, executeDelegation, l),
    models: async (
      args: string[],
      l?: (line: string) => void,
      errLog?: (line: string) => void
    ) => runModels(args, listAiModels, l, errLog),
    status: async (
      args: string[],
      l?: (line: string) => void,
      errLog?: (line: string) => void
    ) => runStatus(args, getAiStatus, l, errLog),
  };
}

export async function main(
  argv: string[],
  handlers: CliHandlers = createDefaultHandlers(),
  log: (line: string) => void = console.log,
  errorLog: (line: string) => void = console.error
): Promise<number> {
  const [command] = argv;

  if (!command || command === "--help" || command === "-h") {
    printHelp(log);
    return 0;
  }

  if (command === "--version" || command === "-v") {
    log(CLI_VERSION);
    return 0;
  }

  if (command === "serve") {
    await runServe();
    return 0;
  }

  if (command === "install") {
    const parsed = parseInstallArgs(argv.slice(1));
    if ("error" in parsed) {
      log(parsed.error);
      printHelp(log);
      return 2;
    }
    return (await handlers.install(parsed)) ? 0 : 1;
  }

  if (command === "doctor") {
    const parsed = parseDoctorArgs(argv.slice(1));
    if ("error" in parsed) {
      log(parsed.error);
      printHelp(log);
      return 2;
    }
    return (await handlers.doctor(parsed)) ? 0 : 1;
  }

  if (command === "delegate") {
    if (handlers.delegate) {
      return await handlers.delegate(argv.slice(1), log);
    }
    return await runDelegate(argv.slice(1), executeDelegation, log);
  }

  if (command === "models") {
    if (handlers.models) {
      return await handlers.models(argv.slice(1), log, errorLog);
    }
    return await runModels(argv.slice(1), listAiModels, log, errorLog);
  }

  if (command === "status") {
    if (handlers.status) {
      return await handlers.status(argv.slice(1), log, errorLog);
    }
    return await runStatus(argv.slice(1), getAiStatus, log, errorLog);
  }

  log(`Unknown command: ${command}`);
  printHelp(log);
  return 2;
}

export function isDirectCliInvocation(
  moduleUrl: string,
  argv1: string | undefined = process.argv[1]
): boolean {
  if (!argv1) return false;

  try {
    const modulePath = realpathSync(fileURLToPath(moduleUrl));
    const invokedPath = realpathSync(argv1);
    return modulePath === invokedPath;
  } catch {
    // Fall back to the original URL comparison when either path cannot be
    // resolved (for example, in synthetic tests). Realpath resolution is
    // required for npm/npx package bins on POSIX because node_modules/.bin
    // invokes the CLI through a symlink.
    return moduleUrl === pathToFileURL(argv1).href;
  }
}

if (isDirectCliInvocation(import.meta.url)) {
  process.exitCode = await main(process.argv.slice(2));
}
