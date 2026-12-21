import { join } from "node:path";
import type { ClientId } from "./types.js";

export type McpAction = "install" | "keep" | "remove" | "skip";

export type SetupAnswers = {
  agents: ClientId[];
  dir: string;
  repo?: string;
  mcp: McpAction;
};

export type SetupPreset = {
  agents?: ClientId[];
  dir?: string;
  repo?: string;
  mcp?: boolean /* false when --no-mcp */;
};

export type FolderState = "missing" | "empty" | "git" | "other";

export type PromptDeps = {
  ask: (q: string) => Promise<string>;
  log: (l: string) => void;
  defaultDir: string;
  folderState: (dir: string) => Promise<FolderState>;
  registeredMcp: ClientId[];
  home?: string;
};

const AGENT_MAP: Record<string, ClientId> = {
  "1": "claude",
  "2": "codex",
  "3": "agy",
  claude: "claude",
  codex: "codex",
  agy: "agy",
};

function parseAgentsInput(input: string): ClientId[] | undefined {
  const trimmed = input.trim();
  if (trimmed === "") {
    return ["claude", "codex", "agy"];
  }

  const parts = trimmed.includes(",")
    ? trimmed.split(",").map((p) => p.trim())
    : trimmed.split(/\s+/).map((p) => p.trim());

  if (parts.length === 0 || parts.some((p) => p === "")) {
    return undefined;
  }

  const selected: ClientId[] = [];
  for (const part of parts) {
    const id = AGENT_MAP[part.toLowerCase()];
    if (!id) {
      return undefined;
    }
    if (!selected.includes(id)) {
      selected.push(id);
    }
  }

  return selected;
}

export async function runSetupPrompts(
  deps: PromptDeps,
  preset: SetupPreset
): Promise<SetupAnswers | undefined> {
  // 1. agents: unless preset.agents, log options and ask. Max 3 tries.
  let agents: ClientId[] | undefined =
    preset.agents && preset.agents.length > 0 ? preset.agents : undefined;

  if (!agents) {
    deps.log("1) Claude Code  2) Codex  3) Antigravity (AGY)");
    for (let attempt = 0; attempt < 3; attempt++) {
      const answer = await deps.ask(
        "Install which? e.g. 1,3 [Enter = all]: "
      );
      const parsed = parseAgentsInput(answer);
      if (parsed) {
        agents = parsed;
        break;
      }
      deps.log(`Invalid selection "${answer.trim()}". Please choose from 1, 2, 3.`);
    }
    if (!agents) {
      return undefined;
    }
  }

  // 2. dir: unless preset.dir, ask for baseline folder. Check folderState. Max 3 tries.
  let dir: string | undefined = preset.dir;
  let folderStateResult: FolderState | undefined;

  if (dir !== undefined && dir !== "") {
    folderStateResult = await deps.folderState(dir);
    if (folderStateResult === "other") {
      deps.log(`${dir} is not empty and not a git repository.`);
      return undefined;
    }
  } else {
    for (let attempt = 0; attempt < 3; attempt++) {
      const answer = (
        await deps.ask(`Baseline folder [${deps.defaultDir}]: `)
      ).trim();
      let expanded = answer;
      if (deps.home && (answer === "~" || answer.startsWith("~/"))) {
        expanded = answer === "~" ? deps.home : join(deps.home, answer.slice(2));
      }
      const chosenDir = expanded === "" ? deps.defaultDir : expanded;
      const state = await deps.folderState(chosenDir);
      if (state === "other") {
        deps.log(`${chosenDir} is not empty and not a git repository.`);
        continue;
      }
      dir = chosenDir;
      folderStateResult = state;
      break;
    }
    if (!dir || !folderStateResult) {
      return undefined;
    }
  }

  // 3. repo: unless preset.repo, ask Git URL only when folderState is "missing" or "empty"
  let repo: string | undefined = preset.repo;
  if (preset.repo === undefined) {
    if (folderStateResult === "missing" || folderStateResult === "empty") {
      let repoAccepted = false;
      for (let attempt = 0; attempt < 3; attempt++) {
        const answer = (
          await deps.ask("Git URL to clone into it (Enter = git init): ")
        ).trim();
        if (answer.startsWith("-")) {
          deps.log("Invalid git URL.");
          continue;
        }
        repo = answer !== "" ? answer : undefined;
        repoAccepted = true;
        break;
      }
      if (!repoAccepted) {
        return undefined;
      }
    }
  }

  // 4. mcp: if preset.mcp === false -> skip. Else check registeredMcp.
  let mcp: McpAction;
  if (preset.mcp === false) {
    mcp = "skip";
  } else {
    const reg = deps.registeredMcp.filter((id) => agents!.includes(id));
    if (reg.length > 0) {
      const answer = (
        await deps.ask(
          `ai-delegator MCP is registered in ${reg.join(", ")}. keep or remove? [keep]: `
        )
      ).trim();
      mcp = /^r/i.test(answer) ? "remove" : "keep";
    } else {
      const answer = (
        await deps.ask("Also register the MCP server? [y/N]: ")
      ).trim().toLowerCase();
      mcp = answer === "y" || answer === "yes" ? "install" : "skip";
    }
  }

  // 5. log summary and ask confirmation
  const repoSummary =
    repo ?? (folderStateResult === "git" ? "existing repo" : "git init");
  deps.log(
    `Summary:\n  Agents: ${agents.join(", ")}\n  Folder: ${dir}\n  Repo:   ${repoSummary}\n  MCP:    ${mcp}`
  );

  const proceed = (await deps.ask("Proceed? [Y/n]: ")).trim().toLowerCase();
  if (proceed === "n" || proceed === "no") {
    return undefined;
  }

  const answers: SetupAnswers = {
    agents,
    dir,
    mcp,
  };
  if (repo !== undefined) {
    answers.repo = repo;
  }

  return answers;
}
