import { spawn } from "node:child_process";
import { getCliInvocation, getCliSpawnOptions } from "./cli/process.js";

export type CommandResult = {
  exitCode: number;
  stdout: string;
  stderr: string;
};

export function runCommand(
  command: string[],
  cwd: string,
  env: NodeJS.ProcessEnv = process.env
): Promise<CommandResult> {
  const timeoutMs = Number(env.AI_DELEGATOR_TIMEOUT_MS ?? "900000");

  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
    return Promise.reject(new Error("Invalid command timeout"));
  }

  return new Promise((resolve, reject) => {
    const [executable, ...args] = command;
    const invocation = getCliInvocation(executable, args);

    const child = spawn(invocation.command, invocation.args, {
      ...getCliSpawnOptions(),
      cwd,
      env,
    });

    let stdout = "";
    let stderr = "";
    let timedOut = false;
    let forceKill: NodeJS.Timeout | undefined;

    const timeout = setTimeout(() => {
      timedOut = true;
      child.kill("SIGTERM");

      forceKill = setTimeout(() => {
        child.kill("SIGKILL");
      }, 1000);
    }, timeoutMs);

    child.stdout?.on("data", (data) => {
      stdout += data.toString();
    });

    child.stderr?.on("data", (data) => {
      stderr += data.toString();
    });

    child.on("error", (error) => {
      clearTimeout(timeout);
      if (forceKill) clearTimeout(forceKill);
      reject(error);
    });

    child.on("close", (code) => {
      clearTimeout(timeout);
      if (forceKill) clearTimeout(forceKill);

      resolve({
        exitCode: timedOut ? -1 : (code ?? -1),
        stdout,
        stderr: timedOut
          ? `${stderr}${stderr && !stderr.endsWith("\n") ? "\n" : ""}Command timed out after ${timeoutMs}ms`
          : stderr,
      });
    });
  });
}
