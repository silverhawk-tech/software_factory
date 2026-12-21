import type { ClientAdapter } from "./types.js";
import type { ServerCheck } from "./server-check.js";

export type DoctorResult = {
  label: string;
  status: "healthy" | "skipped" | "unhealthy";
  message?: string;
  details?: string[];
};

export type DoctorSummary = {
  ok: boolean;
  results: DoctorResult[];
};

export async function runDoctor(
  adapters: ClientAdapter[],
  checkServer: () => Promise<ServerCheck>,
  log: (line: string) => void = console.log
): Promise<DoctorSummary> {
  const results: DoctorResult[] = [];

  log(`Node.js       ✓ ${process.version}`);

  const server = await checkServer();
  log(`Server        ${server.ok ? "✓" : "✗"} ${server.message}`);
  results.push({
    label: "Server",
    status: server.ok ? "healthy" : "unhealthy",
    message: server.message,
  });

  for (const adapter of adapters) {
    try {
      const detected = await adapter.detect();

      if (!detected) {
        log(`${adapter.label.padEnd(13)} - not installed`);
        results.push({ label: adapter.label, status: "skipped" });
        continue;
      }

      const inspection = await adapter.inspect();
      const healthy = inspection.configured && inspection.current;

      const message =
        inspection.detail ||
        (healthy ? "configuration healthy" : "configuration missing or stale");

      log(
        `${adapter.label.padEnd(13)} ${healthy ? "✓" : "✗"} ${message}`
      );
      for (const detail of inspection.details ?? []) {
        log(`  ${detail}`);
      }

      results.push({
        label: adapter.label,
        status: healthy ? "healthy" : "unhealthy",
        message,
        details: inspection.details,
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      log(`${adapter.label.padEnd(13)} ✗ ${message}`);
      results.push({
        label: adapter.label,
        status: "unhealthy",
        message,
      });
    }
  }

  return {
    ok: results.every((result) => result.status !== "unhealthy"),
    results,
  };
}
