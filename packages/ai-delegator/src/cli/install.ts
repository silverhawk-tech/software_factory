import type { ClientAdapter } from "./types.js";

export type InstallStatus = "skipped" | "ready" | "configured" | "failed";

export type InstallResult = {
  id: ClientAdapter["id"];
  label: string;
  status: InstallStatus;
  message?: string;
};

export type InstallSummary = {
  ok: boolean;
  results: InstallResult[];
};

export async function runInstall(
  adapters: ClientAdapter[],
  log: (line: string) => void = console.log
): Promise<InstallSummary> {
  const results: InstallResult[] = [];

  log("Scanning installed agents...");
  log("");

  for (const adapter of adapters) {
    try {
      const detected = await adapter.detect();

      if (!detected) {
        log(`- ${adapter.label} not detected -> skip`);
        results.push({
          id: adapter.id,
          label: adapter.label,
          status: "skipped",
        });
        continue;
      }

      log(`✓ ${adapter.label} detected`);
      const before = await adapter.inspect();

      if (before.configured && before.current) {
        log(`✓ ${adapter.label} already configured`);
        results.push({
          id: adapter.id,
          label: adapter.label,
          status: "ready",
        });
        continue;
      }

      await adapter.configure(before);
      const after = await adapter.inspect();

      if (!after.configured || !after.current) {
        throw new Error(
          after.detail || "configuration could not be verified"
        );
      }

      log(`✓ ${adapter.label} configured`);
      results.push({
        id: adapter.id,
        label: adapter.label,
        status: "configured",
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      log(`✗ ${adapter.label}: ${message}`);
      results.push({
        id: adapter.id,
        label: adapter.label,
        status: "failed",
        message,
      });
    }
  }

  const ok = results.every((result) => result.status !== "failed");

  log("");
  log(
    "Next: install git, work in a git repository (git init), and start each " +
      "agent (Codex, Claude Code, Antigravity) once from that folder, " +
      "accepting its trust prompt. Delegation only works in trusted git folders."
  );
  log("");
  log(ok ? "ai-delegator ready." : "ai-delegator finished with errors.");

  return { ok, results };
}
