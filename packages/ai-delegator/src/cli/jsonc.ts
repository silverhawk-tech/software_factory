import { mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import {
  applyEdits,
  modify,
  parse,
  printParseErrorCode,
  type ParseError,
} from "jsonc-parser";

export type JsonObject = Record<string, unknown>;

export type JsoncDocument<T extends JsonObject = JsonObject> = {
  raw: string;
  parsed: T;
};

function formattingOptions(raw: string) {
  return {
    insertSpaces: true,
    tabSize: 2,
    eol: raw.includes("\r\n") ? "\r\n" : "\n",
  };
}

export async function readJsoncObject<T extends JsonObject = JsonObject>(
  filePath: string,
  label: string
): Promise<JsoncDocument<T>> {
  try {
    const raw = (await readFile(filePath, "utf8")).replace(/^\uFEFF/, "");
    if (raw.trim() === "") return { raw: "{}\n", parsed: {} as T };

    const errors: ParseError[] = [];
    const parsed = parse(raw, errors, {
      allowTrailingComma: true,
      disallowComments: false,
    }) as T | undefined;

    if (
      errors.length > 0 ||
      !parsed ||
      typeof parsed !== "object" ||
      Array.isArray(parsed)
    ) {
      const at =
        errors.length > 0
          ? ` (line ${raw.slice(0, errors[0].offset).split("\n").length}, ` +
            `${printParseErrorCode(errors[0].error)})`
          : "";
      throw new Error(`${label} is not valid JSONC: ${filePath}${at}`);
    }

    return { raw, parsed };
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") {
      return { raw: "{}\n", parsed: {} as T };
    }

    throw error;
  }
}

export function setJsoncValue(
  raw: string,
  path: (string | number)[],
  value: unknown
): string {
  const edits = modify(raw, path, value, {
    formattingOptions: formattingOptions(raw),
  });

  return applyEdits(raw, edits);
}

export async function writeJsonc(
  filePath: string,
  raw: string
): Promise<void> {
  await mkdir(dirname(filePath), { recursive: true });
  await writeFile(filePath, raw, "utf8");
}

export function isJsonObject(value: unknown): value is JsonObject {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

export function readStringArray(
  value: unknown,
  label: string
): string[] {
  if (value === undefined) return [];

  if (!Array.isArray(value) || value.some((item) => typeof item !== "string")) {
    throw new Error(`${label} must be an array of strings`);
  }

  return value;
}

export function mergeStringRules(
  current: string[],
  required: readonly string[],
  remove: readonly string[] = []
): string[] {
  const removed = new Set(remove);
  const result: string[] = [];
  const seen = new Set<string>();

  for (const item of current) {
    if (removed.has(item) || seen.has(item)) continue;
    seen.add(item);
    result.push(item);
  }

  for (const item of required) {
    if (seen.has(item)) continue;
    seen.add(item);
    result.push(item);
  }

  return result;
}
