import { serveStdio } from "@modelcontextprotocol/server/stdio";
import { createServer } from "../server.js";

export async function runServe(): Promise<void> {
  await serveStdio(createServer);
}
