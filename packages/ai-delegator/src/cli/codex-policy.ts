import { homedir } from "node:os";
import { join, dirname } from "node:path";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { parse, type ParseError } from "jsonc-parser";

// Codex code-mode derives this namespace from the MCP registration name.
// It is client-specific; it must not be used as an MCP tool name.
export const CODEX_DIRECT_NAMESPACE = "mcp__ai_delegator";
export const CODEX_READ_ONLY_TOOLS = [
  "list_ai_models",
  "get_ai_status",
] as const;

type Section = {
  name: string;
  start: number;
  bodyStart: number;
  end: number;
};

function sections(raw: string): Section[] {
  const header = /^[ \t]*(?:\[\[([^\]\r\n]+)\]\]|\[([^\]\r\n]+)\])[ \t]*(?:#.*)?$/gm;
  const found = [...raw.matchAll(header)].map((match) => ({
    name: (match[2] ?? match[1]).replace(/"([^"]+)"/g, "$1"),
    start: match.index,
    bodyStart: match.index + match[0].length,
  }));

  return found.map((entry, index) => ({
    ...entry,
    end: found[index + 1]?.start ?? raw.length,
  }));
}

function section(raw: string, name: string): Section | undefined {
  const matches = sections(raw).filter((item) => item.name === name);
  if (matches.length > 1) {
    throw new Error(`Duplicate Codex config section: ${name}`);
  }
  return matches[0];
}

type Assignment = {
  valueStart: number;
  valueEnd: number;
  value: string;
  comment: string;
};

function assignment(raw: string, name: string, key: string): Assignment | undefined {
  const location = section(raw, name);
  if (!location) return undefined;

  const body = raw.slice(location.bodyStart, location.end);
  const matches = [...body.matchAll(
    new RegExp(`^[ \\t]*${key}[ \\t]*=[ \\t]*([^\\r\\n]*)`, "gm")
  )];

  if (matches.length > 1) {
    throw new Error(`Duplicate Codex config key: ${name}.${key}`);
  }
  const match = matches[0];
  if (!match) return undefined;

  const valueStart = location.bodyStart + match.index + match[0].length - match[1].length;
  const valueEnd = valueStart + match[1].length;

  // A # inside a quoted string is data, not a TOML comment.
  let quoted = false;
  let escaped = false;
  let commentAt = -1;
  for (let i = 0; i < match[1].length; i++) {
    const char = match[1][i];
    if (char === '"' && !escaped) quoted = !quoted;
    if (char === "#" && !quoted) {
      commentAt = i;
      break;
    }
    escaped = char === "\\" && !escaped;
    if (char !== "\\") escaped = false;
  }

  const value = commentAt < 0 ? match[1] : match[1].slice(0, commentAt);
  return {
    valueStart,
    valueEnd,
    value: value.trim(),
    comment: commentAt < 0 ? "" : match[1].slice(commentAt),
  };
}

function parseNames(value: string): string[] {
  const errors: ParseError[] = [];
  const parsed = parse(value, errors, {
    allowTrailingComma: true,
    disallowComments: true,
  });

  // Only edit the simple inline string-array representation. Preserve
  // unsupported TOML syntax untouched and tell the user what to fix.
  if (errors.length || !Array.isArray(parsed) ||
      !parsed.every((item) => typeof item === "string")) {
    throw new Error(
      "Codex direct_only_tool_namespaces must be an inline array of strings"
    );
  }
  return parsed as string[];
}

function put(raw: string, name: string, key: string, value: string): string {
  const existing = assignment(raw, name, key);
  if (existing) {
    if (existing.value === value) return raw;
    const whitespace = existing.comment ? " " : "";
    return raw.slice(0, existing.valueStart) + value + whitespace +
      existing.comment + raw.slice(existing.valueEnd);
  }

  const eol = raw.includes("\r\n") ? "\r\n" : "\n";
  const location = section(raw, name);
  if (location) {
    const before = raw.slice(0, location.end);
    const prefix = before.endsWith("\n") ? "" : eol;
    return before + prefix + key + " = " + value + eol + raw.slice(location.end);
  }

  const prefix = raw.length === 0 ? "" : raw.endsWith("\n") ? eol : eol + eol;
  return raw + prefix + "[" + name + "]" + eol + key + " = " + value + eol;
}

export function inspectCodexToolPolicy(raw: string): {
  current: boolean;
  missing: string[];
} {
  const missing: string[] = [];
  const existing = assignment(
    raw, "features.code_mode", "direct_only_tool_namespaces"
  );
  const namespaces = existing ? parseNames(existing.value) : [];
  if (!namespaces.includes(CODEX_DIRECT_NAMESPACE)) {
    missing.push("direct tool exposure");
  }

  for (const tool of CODEX_READ_ONLY_TOOLS) {
    const config = assignment(raw, `mcp_servers.ai-delegator.tools.${tool}`, "approval_mode");
    if (config?.value !== '"approve"') {
      missing.push(`read-only approval: ${tool}`);
    }
  }

  return { current: missing.length === 0, missing };
}

// Equivalent TOML spellings of the keys we manage (dotted/inline/literal-quoted
// forms). The editor only understands canonical tables, so appending a second
// definition would yield invalid TOML; refuse instead.
const ALIASED_SYNTAX = [
  /^[ \t]*(?:features|mcp_servers)\b[^\[\r\n]*=/m,
  /^[ \t]*(?:features\.)?code_mode[ \t]*[.=]/m,
  /^[ \t]*\[\[?[^\]\r\n]*'/m,
  /^[ \t]*tools[ \t]*=/m,
  /^[ \t]*\[mcp_servers\.(?:"ai-delegator"|ai-delegator)\.tools\]/m,
];

export function mergeCodexToolPolicy(raw: string): string {
  if (ALIASED_SYNTAX.some((pattern) => pattern.test(raw))) {
    throw new Error(
      "Codex config.toml uses dotted, inline, or literal-quoted syntax for " +
      "features/mcp_servers that the installer cannot edit safely; add " +
      `direct_only_tool_namespaces and the read-only approvals manually`
    );
  }
  const existing = assignment(
    raw, "features.code_mode", "direct_only_tool_namespaces"
  );
  const namespaces = existing ? parseNames(existing.value) : [];
  const unique = [...new Set([...namespaces, CODEX_DIRECT_NAMESPACE])];

  let updated = put(
    raw, "features.code_mode", "direct_only_tool_namespaces",
    JSON.stringify(unique)
  );

  for (const tool of CODEX_READ_ONLY_TOOLS) {
    updated = put(
      updated, `mcp_servers.ai-delegator.tools.${tool}`,
      "approval_mode", '"approve"'
    );
  }
  return updated;
}

export async function readCodexToolPolicy(
  configPath = join(homedir(), ".codex", "config.toml")
) {
  let raw = "";
  try {
    raw = await readFile(configPath, "utf8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
  }
  return { raw, ...inspectCodexToolPolicy(raw) };
}

export async function configureCodexToolPolicy(
  configPath = join(homedir(), ".codex", "config.toml")
): Promise<void> {
  let raw = "";
  try {
    raw = await readFile(configPath, "utf8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
  }
  const next = mergeCodexToolPolicy(raw);
  if (next !== raw) {
    await mkdir(dirname(configPath), { recursive: true });
    await writeFile(configPath, next, "utf8");
  }
}
