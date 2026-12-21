import { expect, it } from "vitest";
import { executeDelegation } from "../src/delegator.js";

it("executes a real AGY delegation", async () => {
  const result = await executeDelegation({
    provider: "agy",
    task: "Reply exactly: DELEGATION_OK",
    model: "gemini-3.7-flash",
    reasoning: "medium",
    cwd: "/work/ai-delegator",
    taskType: "read-only",
  });

  expect(result.exitCode).toBe(0);
  expect(result.stdout).toContain("DELEGATION_OK");
}, 15000);
