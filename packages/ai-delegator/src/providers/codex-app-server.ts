import { spawn } from "node:child_process";
import readline from "node:readline";

export function codexAppServerRequest<T>(
  cwd: string,
  method: string,
  params?: unknown
): Promise<T> {
  return new Promise((resolve, reject) => {
    const child = spawn(
      "codex",
      ["app-server", "--listen", "stdio://"],
      {
        cwd,
        env: process.env,
        stdio: ["pipe", "pipe", "pipe"],
      }
    );

    const rl = readline.createInterface({ input: child.stdout });

    let stderr = "";
    let settled = false;

    const timeout = setTimeout(() => {
      finish(new Error("Codex app-server request timed out"));
    }, 10000);

    function finish(error?: Error, result?: T) {
      if (settled) return;
      settled = true;
      clearTimeout(timeout);
      rl.close();

      if (!child.killed) child.kill();

      if (error) reject(error);
      else resolve(result as T);
    }

    child.stderr.on("data", (data) => {
      stderr += data.toString();
    });

    child.on("error", (error) => finish(error));

    child.stdin.on("error", (error) => finish(error));

    child.on("close", (code) => {
      if (!settled) {
        finish(
          new Error(`Codex app-server exited with code ${code}: ${stderr}`)
        );
      }
    });

    child.stdin.write(
      JSON.stringify({
        id: 1,
        method: "initialize",
        params: {
          clientInfo: {
            name: "ai-delegator",
            version: "0.1.0",
          },
          capabilities: {
            experimentalApi: true,
          },
        },
      }) + "\n"
    );

    rl.on("line", (line) => {
      let message: any;

      try {
        message = JSON.parse(line);
      } catch {
        return;
      }

      if (message.id === 1) {
        child.stdin.write(
          JSON.stringify({ method: "initialized" }) + "\n"
        );

        child.stdin.write(
          JSON.stringify({
            id: 2,
            method,
            ...(params === undefined ? {} : { params }),
          }) + "\n"
        );
      }

      if (message.id === 2) {
        if (message.error) {
          finish(
            new Error(
              `Codex ${method} failed: ${JSON.stringify(message.error)}`
            )
          );
        } else {
          finish(undefined, message.result);
        }
      }
    });
  });
}
