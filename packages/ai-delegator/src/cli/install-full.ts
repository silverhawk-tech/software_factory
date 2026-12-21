import { access, constants, rm } from "node:fs/promises";
import { join } from "node:path";
import { ensureBaseline } from "./baseline.js";
import { installOfficialClis, pathHint } from "./cli-install.js";
import {
  dropPrivileges,
  resolveTargetUser,
  type TargetUser,
} from "./privilege.js";
import { copySkill } from "./skill-copy.js";
import { ensureSystemTools } from "./sysdeps.js";
import { trustFolder } from "./trust.js";
import type { ClientId, CommandRunner } from "./types.js";
import type { McpAction, SetupAnswers } from "./prompts.js";

export type InstallFullOptions = {
  dir: string;
  repo?: string;
  yes: boolean;
  mcp: boolean;
  agents?: ClientId[];
};

export type InstallFullDeps = {
  platform: NodeJS.Platform;
  env: NodeJS.ProcessEnv;
  getuid: () => number;
  lookup?: Parameters<typeof resolveTargetUser>[2];
  run: CommandRunner;
  confirm: (question: string) => Promise<boolean>;
  makeTmpDir: () => Promise<string>;
  skillSource: string; // dir containing skill/SKILL.md
  launchPrefix: string; // absolute node path + absolute dist/cli/index.js
  runMcpInstall: (ids: ClientId[]) => Promise<boolean>; // existing runInstall(...).ok, built by the caller AFTER the drop
  runMcpRemove?: (ids: ClientId[]) => Promise<void>;
  runDoctor?: (
    dir: string,
    opts: { agents: ClientId[]; mcp: boolean }
  ) => Promise<boolean>;
  canRead?: (path: string) => Promise<boolean>;
  drop?: (user: TargetUser) => void; // default dropPrivileges
  log: (line: string) => void;
  prompt?: () => Promise<SetupAnswers | undefined>;
};

export async function runInstallFull(
  opts: InstallFullOptions,
  deps: InstallFullDeps
): Promise<boolean> {
  // (1) platform must be "linux", else log one line and return false.
  if (deps.platform !== "linux") {
    deps.log(`Unsupported platform "${deps.platform}": install is only supported on Linux`);
    return false;
  }

  // (2) resolveTargetUser(deps.env, deps.getuid, deps.lookup); on throw log the message and return false BEFORE any other dependency is called.
  let user: TargetUser;
  try {
    user = resolveTargetUser(deps.env, deps.getuid, deps.lookup);
  } catch (error) {
    deps.log(error instanceof Error ? error.message : String(error));
    return false;
  }

  // (3) ensureSystemTools(deps.run, deps.log) as root; on throw log and return false.
  try {
    await ensureSystemTools(deps.run, deps.log);
  } catch (error) {
    deps.log(error instanceof Error ? error.message : String(error));
    return false;
  }

  // (4) (deps.drop ?? dropPrivileges)(user).
  const pathBefore = deps.env.PATH ?? "";
  const drop = deps.drop ?? dropPrivileges;
  drop(user);

  const canRead =
    deps.canRead ??
    (async (p: string) => {
      try {
        await access(p, constants.R_OK);
        return true;
      } catch {
        return false;
      }
    });

  if (!(await canRead(join(deps.skillSource, "SKILL.md")))) {
    deps.log(
      `The ai-delegator package is not readable by ${user.name}. Install it globally first: sudo npm i -g @maximus_shogun/ai-delegator@^1, then run: sudo ai-delegator install`
    );
    return false;
  }

  const DEFAULT_AGENTS: ClientId[] = ["claude", "codex", "agy"];

  const effective = {
    agents: opts.agents ?? DEFAULT_AGENTS,
    dir: opts.dir,
    repo: opts.repo,
    mcpAction: (opts.mcp ? "install" : "skip") as McpAction,
  };

  if (deps.prompt) {
    let answers: SetupAnswers | undefined;
    try {
      answers = await deps.prompt();
    } catch (error) {
      deps.log(error instanceof Error ? error.message : String(error));
      return false;
    }
    if (!answers) {
      deps.log("Cancelled.");
      return false;
    }
    effective.agents = answers.agents;
    effective.dir = answers.dir;
    effective.repo = answers.repo;
    effective.mcpAction = answers.mcp;
  }

  // (5) Wrap steps from makeTmpDir through runDoctor in try/catch; on any throw log error.message and return false.
  // Always remove the tmpDir in a finally with fs.rm(tmpDir, {recursive:true, force:true}) (ignore rm errors).
  let tmpDir: string | undefined;
  let anyCliFailed = false;
  let mcpOk = true;
  let doctorOk = true;
  let baseline = "";

  try {
    tmpDir = await deps.makeTmpDir();
    const cliResults = await installOfficialClis({
      run: deps.run,
      confirm: deps.confirm,
      yes: opts.yes,
      tmpDir,
      log: deps.log,
      only: effective.agents,
    });

    const readyIds: ClientId[] = [];
    for (const res of cliResults) {
      deps.log(`${res.id}: ${res.status}${res.message ? ` (${res.message})` : ""}`);
      if (res.status === "present" || res.status === "installed") {
        readyIds.push(res.id);
      }
      if (res.status === "failed") {
        anyCliFailed = true;
      }
    }

    baseline = await ensureBaseline(
      { dir: effective.dir, repo: effective.repo },
      deps.run
    );

    for (const id of readyIds) {
      const res = await trustFolder(id, baseline, user.home);
      deps.log(`${id}: trust ${res} for ${baseline}`);
    }

    const copiedSkills = await copySkill(
      deps.skillSource,
      user.home,
      deps.launchPrefix,
      effective.agents
    );
    for (const s of copiedSkills) {
      deps.log(`Skill copied to ${s.path}`);
    }

    if (effective.mcpAction === "install") {
      mcpOk = await deps.runMcpInstall(effective.agents);
    } else if (effective.mcpAction === "remove") {
      await deps.runMcpRemove?.(effective.agents);
      deps.log("MCP registration removed from selected agents.");
    }

    if (deps.runDoctor) {
      deps.log("Running doctor...");
      doctorOk = await deps.runDoctor(effective.dir, {
        agents: effective.agents,
        mcp:
          effective.mcpAction === "install" || effective.mcpAction === "keep",
      });
    }
  } catch (error) {
    deps.log(error instanceof Error ? error.message : String(error));
    return false;
  } finally {
    if (tmpDir) {
      try {
        await rm(tmpDir, { recursive: true, force: true });
      } catch {
        // ignore rm errors
      }
    }
  }

  // (10) log pathHint(pathBefore, user.home) if defined, then log "Next: run each CLI once to log in (claude, codex login, agy), then start them from <baseline>". Return the AND of all results.
  const hint = pathHint(pathBefore, user.home);
  if (hint) {
    deps.log(hint);
  }
  deps.log(
    `Next: run each CLI once to log in (claude, codex login, agy), then start them from ${baseline}`
  );

  return !anyCliFailed && mcpOk && doctorOk;
}
