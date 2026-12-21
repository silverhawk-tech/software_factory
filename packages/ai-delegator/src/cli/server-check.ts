import { access } from "node:fs/promises";
import { spawn } from "node:child_process";

export type ServerCheck = {
  ok: boolean;
  message: string;
};

export async function checkServerEntry(
  serverEntry: string,
  timeoutMs = 2000
): Promise<ServerCheck> {
  try {
    await access(serverEntry);
  } catch {
    return { ok: false, message: `server entry not found: ${serverEntry}` };
  }

  return new Promise((resolve) => {
    const child = spawn(process.execPath, [serverEntry], {
      stdio: ["pipe", "ignore", "pipe"],
      env: process.env,
    });

    let stderr = "";
    let settled = false;
    let timer: NodeJS.Timeout | undefined;

    const finish = (result: ServerCheck) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      resolve(result);
    };

    child.stderr.on("data", (chunk) => {
      stderr += chunk.toString();
    });

    child.on("error", (error) => {
      finish({ ok: false, message: error.message });
    });

    child.on("close", (code) => {
      if (code === 0) {
        finish({ ok: true, message: "server starts successfully" });
      } else {
        finish({
          ok: false,
          message: stderr.trim() || `server exited with code ${code ?? "unknown"}`,
        });
      }
    });

    timer = setTimeout(() => {
      child.kill("SIGTERM");
      finish({
        ok: true,
        message: "server started and remained available over stdio",
      });
    }, timeoutMs);

    child.stdin.end();
  });
}
