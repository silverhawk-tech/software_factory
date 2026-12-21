import { homedir } from "node:os";
import { join } from "node:path";
import {
  isJsonObject,
  mergeStringRules,
  readJsoncObject,
  readStringArray,
  setJsoncValue,
  writeJsonc,
} from "../jsonc.js";
import type {
  ClientAdapter,
  ClientInspection,
  CommandRunner,
} from "../types.js";

type AgyMcpServer = {
  command?: string;
  args?: string[];
  serverUrl?: string;
  disabled?: boolean;
  headers?: Record<string, unknown>;
  [key: string]: unknown;
};

type AgyMcpConfig = {
  mcpServers?: Record<string, AgyMcpServer>;
  [key: string]: unknown;
};

type AgySettings = {
  permissions?: {
    allow?: unknown;
    deny?: unknown;
    [key: string]: unknown;
  };
  [key: string]: unknown;
};

export const AGY_REQUIRED_ALLOW_RULES = [
  "command(Get-ChildItem)",
  "command(mkdir)",
  "command(git status)",
  "command(git diff)",
  "command(git log)",
  "command(git show)",
  "command(git grep)",
  "command(git ls-tree)",
  "command(git rev-parse)",
  "command(git rev-list)",
  "command(git merge-base)",
  "command(git cat-file)",
  "command(git branch)",
  "command(git add)",
  "command(git commit)",
  "command(npm test)",
  "command(npm run lint)",
  "command(npm run typecheck)",
  "command(npm run test)",
  "command(npm run build)",
  "command(node --version)",
  "command(npm --version)",
  "command(git --version)",
  "command(gh pr view)",
  "command(gh pr list)",
  "command(gh pr create)",
  "command(gh pr comment)",
  "command(gh run view)",
  "command(gh run list)",
  "command(gh repo view)",
  "mcp(github/*)",
  "mcp(ai-delegator/*)",
] as const;

// AGY matches a command rule against a prefix of the command line, one whole
// token per space-separated rule part; a regex part, `.*` included, matches
// exactly one token and nothing matches "any number of tokens". So
// `regex:git push .*--force.*` only ever caught --force as the first argument.
// Git accepts options after positional arguments and unique abbreviations of
// long options (`--de` is `--delete`), so a dangerous option pattern is denied
// at each argument position separately. A short-option bundle is dangerous
// when a dangerous letter comes before the first option that takes a value,
// since the rest of the token is that value (`-Cfeature/x`, `-fo/x`).
// AGY has no unbounded wildcard, so the options are denied at each of the
// first eight argument positions and a longer command is denied outright.
// AGY keeps a quoted argument as one token, so commit messages are unaffected.
const MAX_ARGS = 8;

function denyOptions(command: string, options: string): string[] {
  return [
    ...Array.from(
      { length: MAX_ARGS },
      (_, position) =>
        `command(regex:${command} ${".* ".repeat(position)}(${options}))`
    ),
    `command(regex:${command}${" .*".repeat(MAX_ARGS + 1)})`,
  ];
}

export const AGY_REQUIRED_DENY_RULES = [
  "command(git merge)",
  "command(git reset)",
  "command(git clean)",
  "command(git rebase)",
  "command(git cherry-pick)",
  "command(git restore)",
  "command(git checkout --)",
  "command(git checkout -f)",
  "command(git checkout --force)",
  "command(git checkout -B)",
  "command(git checkout .)",
  "command(regex:git checkout .* -- .*)",
  "command(git rm)",
  // --delete, --force (not --format), -d/-D/-f/-M/-C; -u takes a value
  ...denyOptions("git branch", "--d.*|--forc.*|-[^-u]*[dDfMC].*"),
  // --force, --force-create, --discard-changes, -f/-C; -c/-C take a value
  ...denyOptions("git switch", "--f.*|--di.*|-[^-cC]*[fC].*"),
  ...denyOptions("git commit", "--am.*"), // --amend
  // git push, fetch, and switch are not allowed by default: remote history is
  // the one change a delegated run cannot undo, fetch refspecs can rewrite or
  // prune local branches, and switching branches can overwrite ignored local
  // files. These denies still apply if a user allows them.
  // --force*, --delete, --mirror, --prune, -f/-d (-o takes a value),
  // +refspec, :refspec deletion, and --receive-pack/--exec, which run a
  // local program for path remotes
  ...denyOptions(
    "git push",
    "--for.*|--de.*|--m.*|--pru.*|--rece.*|--e.*|-[^-o]*[fd].*|[+].*|:.*"
  ),
  // Options that run an arbitrary program or overwrite an arbitrary file.
  ...denyOptions("git fetch", "--upl.*"), // --upload-pack
  // --open-files-in-pager; -e/-f/-A/-B/-C/-m take a value
  ...denyOptions("git grep", "-[^-efABCm]*O.*|--op.*"),
  ...denyOptions("git (diff|log|show)", "--ou.*"), // --output
  "command(gh pr merge)",
  "command(Remove-Item)",
  "command(Clear-Content)",
  "command(del)",
  "command(rm)",
  "command(rmdir)",
  "command(sudo)",
  "command(Invoke-Expression)",
];

export const AGY_DEPRECATED_ALLOW_RULES = [
  "unsandboxed(npm test)",
  "command(regex:git .*)",
  "command(regex:npm run (build|lint|test|typecheck))",
  "command(regex:git (status|diff|log|show|add|commit|fetch|checkout|switch|restore|rev-parse)( .*)?)",
  "command(regex:git branch( .*)?)",
  "command(regex:git push( .*)?)",
  "command(git push)",
  "command(git pull --ff-only)",
  "command(git fetch)",
  "command(New-Item -ItemType Directory)",
  "command(git switch)",
] as const;

// Rules earlier installer versions added that AGY only applied to the first
// argument (or never); each is covered by a denyOptions set above.
export const AGY_DEPRECATED_DENY_RULES = [
  "command(git branch -d)",
  "command(git branch -D)",
  "command(git branch --delete)",
  "command(git branch -f)",
  "command(git branch --force)",
  "command(git branch -M)",
  "command(git switch -f)",
  "command(git switch --force)",
  "command(git switch --discard-changes)",
  "command(git switch -C)",
  "command(git commit --amend)",
  "command(regex:git push .*--force.*)",
  "command(regex:git push .*-f( |$).*)",
  "command(regex:git push .*--delete.*)",
  "command(regex:git push .*--mirror.*)",
  "command(regex:git push .*--prune.*)",
  "command(regex:git push .* :.*)",
  "command(regex:git push [+][^ ]+.*)",
  "command(regex:git push .* [+][^ ]+.*)",
] as const;

const AGY_UNSAFE_BARE_COMMANDS = new Set([
  "git",
  "npm",
  "npx",
  "gh",
  "rm",
  "rmdir",
  "del",
  "remove-item",
]);

function isUnsafeAgyAllowRule(rule: string): boolean {
  const match = /^command\((.*)\)$/.exec(rule.trim());
  if (!match) return false;

  const inner = match[1].trim();
  if (inner === "*") return true;

  if (!inner.startsWith("regex:")) {
    return AGY_UNSAFE_BARE_COMMANDS.has(inner.toLowerCase());
  }

  const pattern = inner.slice("regex:".length).trim();
  if (/^\^?\.\*\$?$/.test(pattern)) return true;

  return (
    /\b(?:git|npm|npx|gh|rm|rmdir|del|Remove-Item)\b/i.test(pattern) &&
    (pattern.includes(".*") || pattern.includes(".+"))
  );
}

function findUnsafeAgyAllowRules(rules: string[]): string[] {
  return rules.filter(isUnsafeAgyAllowRule);
}

export const AGY_GITHUB_MCP_URL = "https://api.githubcopilot.com/mcp/";
export const AGY_GITHUB_MCP_TOOLS =
  "pull_request_read,add_issue_comment";

function hasBearerToken(value: unknown): boolean {
  return (
    typeof value === "string" &&
    /^Bearer\s+\S+/i.test(value.trim()) &&
    !value.includes("<PAT>")
  );
}

function sameStrings(
  current: string[],
  required: readonly string[]
): boolean {
  return required.every((rule) => current.includes(rule));
}

export function createAgyAdapter(
  runner: CommandRunner,
  launchCommand: string[],
  configPath = join(homedir(), ".gemini", "config", "mcp_config.json"),
  settingsPath = join(
    homedir(),
    ".gemini",
    "antigravity-cli",
    "settings.json"
  )
): ClientAdapter {
  async function readMcpConfig() {
    const document = await readJsoncObject<AgyMcpConfig>(
      configPath,
      "Antigravity MCP config"
    );

    if (
      document.parsed.mcpServers !== undefined &&
      !isJsonObject(document.parsed.mcpServers)
    ) {
      throw new Error("Antigravity mcpServers must be an object");
    }

    const aiDelegator = document.parsed.mcpServers?.["ai-delegator"];
    const github = document.parsed.mcpServers?.github;

    if (aiDelegator !== undefined && !isJsonObject(aiDelegator)) {
      throw new Error("Antigravity ai-delegator MCP entry must be an object");
    }
    if (github !== undefined && !isJsonObject(github)) {
      throw new Error("Antigravity GitHub MCP entry must be an object");
    }
    if (
      github?.headers !== undefined &&
      !isJsonObject(github.headers)
    ) {
      throw new Error("Antigravity GitHub MCP headers must be an object");
    }

    return document;
  }

  async function readSettings() {
    const document = await readJsoncObject<AgySettings>(
      settingsPath,
      "Antigravity CLI settings"
    );
    const permissions = document.parsed.permissions;

    if (permissions !== undefined && !isJsonObject(permissions)) {
      throw new Error("Antigravity permissions must be an object");
    }

    const allow = readStringArray(
      permissions?.allow,
      "Antigravity permissions.allow"
    );
    const deny = readStringArray(
      permissions?.deny,
      "Antigravity permissions.deny"
    );

    return { ...document, allow, deny };
  }

  async function inspect(): Promise<ClientInspection> {
    try {
      const [{ parsed }, settings] = await Promise.all([
        readMcpConfig(),
        readSettings(),
      ]);
      const [command, ...args] = launchCommand;
      const aiDelegator = parsed.mcpServers?.["ai-delegator"];
      const github = parsed.mcpServers?.github;
      const githubHeaders =
        github?.headers && isJsonObject(github.headers)
          ? github.headers
          : undefined;

      const aiDelegatorCurrent =
        aiDelegator?.command === command &&
        JSON.stringify(aiDelegator.args ?? []) === JSON.stringify(args);

      const deprecatedAllowPresent =
        AGY_DEPRECATED_ALLOW_RULES.filter((rule) =>
          settings.allow.includes(rule)
        );
      const unsafeAllowPresent =
        findUnsafeAgyAllowRules(settings.allow);
      const allowCurrent =
        sameStrings(settings.allow, AGY_REQUIRED_ALLOW_RULES) &&
        deprecatedAllowPresent.length === 0 &&
        unsafeAllowPresent.length === 0;
      const denyCurrent = sameStrings(
        settings.deny,
        AGY_REQUIRED_DENY_RULES
      );
      const githubTokenCurrent = hasBearerToken(
        githubHeaders?.Authorization
      );
      const githubCurrent =
        github?.serverUrl === AGY_GITHUB_MCP_URL &&
        github?.disabled !== true &&
        githubHeaders?.["X-MCP-Tools"] === AGY_GITHUB_MCP_TOOLS &&
        githubHeaders?.["X-MCP-Toolsets"] === undefined &&
        githubTokenCurrent;

      const missing: string[] = [];
      if (!aiDelegatorCurrent) {
        missing.push("ai-delegator MCP missing or stale");
      }
      if (!allowCurrent || !denyCurrent) {
        missing.push("AGY allow/deny policy missing or stale");
      }
      if (unsafeAllowPresent.length > 0) {
        missing.push(
          `unsafe broad AGY allow rule present: ${unsafeAllowPresent.join(", ")}`
        );
      }
      if (!github) {
        missing.push("GitHub MCP missing");
      } else {
        if (
          github.serverUrl !== AGY_GITHUB_MCP_URL ||
          github.disabled === true ||
          githubHeaders?.["X-MCP-Tools"] !== AGY_GITHUB_MCP_TOOLS ||
          githubHeaders?.["X-MCP-Toolsets"] !== undefined
        ) {
          missing.push("GitHub MCP endpoint/tool filter missing or stale");
        }
        if (!githubTokenCurrent) {
          missing.push(
            `GitHub MCP PAT missing in ${configPath} (set headers.Authorization to Bearer <PAT>)`
          );
        }
      }

      const current =
        aiDelegatorCurrent &&
        allowCurrent &&
        denyCurrent &&
        githubCurrent;

      return {
        configured: Boolean(aiDelegator) && Boolean(github),
        current,
        detail: current
          ? "MCP + policy + GitHub MCP configured"
          : missing.join("; "),
        details: [
          `ai-delegator: ${aiDelegatorCurrent ? "configured" : "missing/stale"}`,
          `permissions: ${allowCurrent && denyCurrent ? "current" : "missing/stale"}`,
          `GitHub MCP: ${githubCurrent ? "configured" : "missing/stale"}`,
          ...(githubCurrent
            ? [`tools: ${AGY_GITHUB_MCP_TOOLS.split(",").join(", ")}`]
            : []),
        ],
      };
    } catch (error) {
      return {
        configured: false,
        current: false,
        detail: error instanceof Error ? error.message : String(error),
      };
    }
  }

  async function configure() {
    // Validate both JSONC documents before writing either one.
    const mcp = await readMcpConfig();
    const settings = await readSettings();
    const [command, ...args] = launchCommand;

    let nextMcpRaw = setJsoncValue(
      mcp.raw,
      ["mcpServers", "ai-delegator"],
      { command, args }
    );

    const existingGithub = mcp.parsed.mcpServers?.github;
    const existingHeaders =
      existingGithub?.headers && isJsonObject(existingGithub.headers)
        ? existingGithub.headers
        : {};

    const nextGithubHeaders: Record<string, unknown> = {
      ...existingHeaders,
      "X-MCP-Tools": AGY_GITHUB_MCP_TOOLS,
    };
    delete nextGithubHeaders["X-MCP-Toolsets"];

    const nextGithub: AgyMcpServer = {
      ...(existingGithub ?? {}),
      disabled: false,
      serverUrl: AGY_GITHUB_MCP_URL,
      headers: nextGithubHeaders,
    };

    nextMcpRaw = setJsoncValue(
      nextMcpRaw,
      ["mcpServers", "github"],
      nextGithub
    );

    const nextAllow = mergeStringRules(
      settings.allow,
      AGY_REQUIRED_ALLOW_RULES,
      AGY_DEPRECATED_ALLOW_RULES
    );
    const nextDeny = mergeStringRules(
      settings.deny,
      AGY_REQUIRED_DENY_RULES,
      AGY_DEPRECATED_DENY_RULES
    );

    let nextSettingsRaw = setJsoncValue(
      settings.raw,
      ["permissions", "allow"],
      nextAllow
    );
    nextSettingsRaw = setJsoncValue(
      nextSettingsRaw,
      ["permissions", "deny"],
      nextDeny
    );

    if (nextMcpRaw !== mcp.raw) {
      await writeJsonc(configPath, nextMcpRaw);
    }
    if (nextSettingsRaw !== settings.raw) {
      await writeJsonc(settingsPath, nextSettingsRaw);
    }
  }

  return {
    id: "agy",
    label: "Antigravity",
    detect: async () => {
      const result = await runner("agy", ["--version"]);
      return !result.notFound && result.exitCode === 0;
    },
    inspect,
    configure,
  };
}
