import { spawn, type SpawnOptions } from "node:child_process";
import { existsSync } from "node:fs";
import { delimiter, extname, isAbsolute, join } from "node:path";
import type { CommandResult, CommandRunner } from "./types.js";

export function getCliSpawnOptions(): SpawnOptions {
  return {
    env: process.env,
    stdio: ["ignore", "pipe", "pipe"],
    shell: false,
  };
}

const BATCH_EXTENSIONS = new Set([".bat", ".cmd"]);

// cmd.exe's /C parser reinterprets several characters in the line it
// receives, even inside a double-quoted argument Node built for it:
//   %  - variable expansion (can corrupt the arg or leak an env var's value)
//   & | < > - command separators / redirection operators (confirmed
//             empirically: `cmd /c foo "a & b"` runs `foo "a` then `b`, not
//             one argument, despite the quotes)
//   ^  - cmd's own escape character (silently eaten, corrupting the arg)
//   "  - an embedded quote desyncs cmd's quote tracking mid-argument
//   \r \n - a literal newline truncates the rest of the line
// Free-form task text can easily contain any of these, and there is no
// reliable way to escape them from outside a .bat/.cmd file, so we only ever
// hand cmd.exe's parser arguments confirmed to contain none of them.
const UNSAFE_CMD_CHARS = /[%&|<>^"\r\n]/;

function findUnsafeCmdArg(args: string[]): string | undefined {
  return args.find((arg) => UNSAFE_CMD_CHARS.test(arg));
}

// Windows can only CreateProcess a real executable (.exe, .com, ...)
// directly; a .bat/.cmd file has no PE header and must be interpreted by
// cmd.exe itself. We replicate cmd's own PATH/PATHEXT search (extension
// tried per directory before moving to the next directory) purely in Node,
// so a native executable — which is how the delegator's own providers
// (agy/claude/codex) actually ship on Windows — can be spawned directly,
// with the real args array and no shell re-parsing at all.
function resolveWindowsExecutable(
  command: string
): { path: string; isBatch: boolean } | undefined {
  const pathExt = (process.env.PATHEXT || ".COM;.EXE;.BAT;.CMD")
    .split(";")
    .filter(Boolean);

  const hasOwnPath = isAbsolute(command) || /[\\/]/.test(command);
  const dirs = hasOwnPath
    ? [""]
    : (process.env.PATH || "").split(delimiter).filter(Boolean);

  for (const dir of dirs) {
    const candidate = dir ? join(dir, command) : command;
    const ext = extname(candidate).toLowerCase();

    if (ext) {
      if (existsSync(candidate)) {
        return { path: candidate, isBatch: BATCH_EXTENSIONS.has(ext) };
      }
      continue;
    }

    for (const candidateExt of pathExt) {
      const full = candidate + candidateExt;
      if (existsSync(full)) {
        return {
          path: full,
          isBatch: BATCH_EXTENSIONS.has(candidateExt.toLowerCase()),
        };
      }
    }
  }

  return undefined;
}

export function getCliInvocation(
  command: string,
  args: string[],
  platform: NodeJS.Platform = process.platform
): { command: string; args: string[] } {
  if (platform !== "win32") {
    return { command, args };
  }

  const resolved = resolveWindowsExecutable(command);

  if (resolved && !resolved.isBatch) {
    return { command: resolved.path, args };
  }

  // Either a genuine .bat/.cmd shim, or we couldn't resolve it ourselves and
  // are falling back to cmd.exe's own PATHEXT search — either way, cmd.exe's
  // parser is about to see these args, so none of them may contain a
  // character it reinterprets (see UNSAFE_CMD_CHARS above).
  const unsafeArg = findUnsafeCmdArg(args);
  if (unsafeArg) {
    throw new Error(
      `Refusing to run "${command}" through cmd.exe with an argument containing a ` +
        `cmd.exe metacharacter (one of % & | < > ^ " or a newline): cmd.exe can ` +
        `re-tokenize, redirect, corrupt, or truncate the command line even inside a ` +
        `quoted argument. Argument: ${JSON.stringify(unsafeArg)}`
    );
  }

  return {
    command: process.env.ComSpec || "cmd.exe",
    args: ["/d", "/s", "/c", command, ...args],
  };
}

export const runCliCommand: CommandRunner = (
  command: string,
  args: string[]
): Promise<CommandResult> => {
  return new Promise((resolve) => {
    const invocation = getCliInvocation(command, args);
    const child = spawn(
      invocation.command,
      invocation.args,
      getCliSpawnOptions()
    );

    let stdout = "";
    let stderr = "";
    let settled = false;

    const finish = (result: CommandResult) => {
      if (settled) return;
      settled = true;
      resolve(result);
    };

    child.stdout?.on("data", (chunk) => {
      stdout += chunk.toString();
    });

    child.stderr?.on("data", (chunk) => {
      stderr += chunk.toString();
    });

    child.on("error", (error: NodeJS.ErrnoException) => {
      if (error.code === "ENOENT") {
        finish({ exitCode: 127, stdout, stderr, notFound: true });
        return;
      }

      finish({
        exitCode: 1,
        stdout,
        stderr: error.message || stderr,
      });
    });

    child.on("close", (code) => {
      finish({
        exitCode: code ?? 1,
        stdout,
        stderr,
      });
    });
  });
};
