// Smoke skeleton. Run: node smoke/smoke.mjs   (needs `playwright` in the project).
// Only when a journey needs secrets: they come only from the process env, which the secrets manager fills: doppler run -p <project> -c <dev config> --only-secrets <names> -- node smoke/smoke.mjs
// A smoke of public pages only needs no secrets and no Doppler: node smoke/smoke.mjs
// No env file, never a production config. Journeys are listed in docs/QA_GUIDELINES.md chapter 7.
import { readFileSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";

const env = process.env;
const SIGN_IN = false; // set true only when a journey signs in: then SMOKE_USER and SMOKE_PASSWORD are required (from the secrets manager)
if (!env.SMOKE_BASE_URL || (SIGN_IN && (!env.SMOKE_USER || !env.SMOKE_PASSWORD))) { console.log("BLOCKED: SMOKE_BASE_URL" + (SIGN_IN ? ", SMOKE_USER or SMOKE_PASSWORD" : "") + " is missing (secrets come from doppler run)"); process.exit(2); }
const BASE = env.SMOKE_BASE_URL;                 // the deployed DEV url, never localhost
const PARTS = JSON.parse(env.SMOKE_PARTS || "{}"); // e.g. {"web":"<url of a file that returns its commit>","api":"<health url>"}
const out = { deployed: {}, script: { path: "smoke/smoke.mjs", hash: "" }, journeys: [], unexpected: { http_errors: [], console_errors: [] } };

// the hash the receipt needs: `git hash-object smoke/smoke.mjs` (same as the blob committed at the merge commit)
out.script.hash = createHash("sha1").update(Buffer.concat([Buffer.from(`blob ${readFileSync("smoke/smoke.mjs").length}\0`), readFileSync("smoke/smoke.mjs")])).digest("hex");

// 1. deployed commit of EVERY part must be read from the live system (TODO: adapt to your health or version endpoint)
for (const [part, url] of Object.entries(PARTS)) out.deployed[part] = (await (await fetch(url)).json()).commit;

const { chromium } = await import("playwright");   // loaded after the env guards, so a missing secret is BLOCKED (exit 2) even where playwright is not installed
const browser = await chromium.launch();
const page = await browser.newPage();
page.on("response", (r) => { if (r.status() >= 400) out.unexpected.http_errors.push(`${r.status()} ${r.url()}`); });
page.on("console", (m) => { if (m.type() === "error") out.unexpected.console_errors.push(m.text()); });

async function journey(name, fn) {
  try { await fn(); out.journeys.push({ journey: name, outcome: "pass", evidence: "smoke-result.json" }); }
  catch (e) { out.journeys.push({ journey: name, outcome: "fail", evidence: String(e).slice(0, 200) }); }
}

// 2. journeys: navigate by visible controls and wait on UI state, never fixed sleeps or deep links
await journey("public page loads", async () => {
  await page.goto(BASE);
  await page.getByRole("heading").first().waitFor();   // TODO: the UI state that proves the public page is up
});
if (SIGN_IN) await journey("sign in", async () => {
  await page.goto(BASE);
  await page.getByLabel("Email").fill(env.SMOKE_USER);
  await page.getByLabel("Password").fill(env.SMOKE_PASSWORD);
  await page.getByRole("button", { name: /sign in/i }).click();
  await page.getByRole("navigation").waitFor();   // TODO: the UI state that proves you are in
});
// TODO: one journey per row of chapter 7, each followed by its own cleanup so reruns leave no records.

await browser.close();
writeFileSync("smoke-result.json", JSON.stringify(out, null, 1));   // add smoke-result.json to .gitignore
process.exit(out.journeys.every((j) => j.outcome === "pass") && !out.unexpected.http_errors.length && !out.unexpected.console_errors.length ? 0 : 1);
