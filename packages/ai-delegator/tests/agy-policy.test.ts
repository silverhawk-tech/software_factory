import { describe, expect, it } from "vitest";
import {
  AGY_DEPRECATED_DENY_RULES,
  AGY_REQUIRED_ALLOW_RULES,
  AGY_REQUIRED_DENY_RULES,
} from "../src/cli/clients/agy.js";

// Model of AGY 1.3 command-rule matching, established by probing the real CLI:
// a rule matches a prefix of the command's tokens, one whole token per
// space-separated rule part. Regex parts (`.*` included) are anchored regexes
// for exactly one token; plain parts compare literally. A quoted argument is
// one token.
function ruleMatches(rule: string, command: string): boolean {
  const inner = /^command\((.*)\)$/.exec(rule)?.[1];
  if (!inner) return false;

  const tokens = command.match(/"[^"]*"|'[^']*'|\S+/g) ?? [];
  const regex = inner.startsWith("regex:");
  const parts = (regex ? inner.slice("regex:".length) : inner).split(" ");

  return parts.length <= tokens.length && parts.every((part, index) =>
    regex
      ? new RegExp(`^(?:${part})$`).test(tokens[index])
      : part === tokens[index]
  );
}

function decide(command: string): "allow" | "deny" | "no-rule" {
  if (AGY_REQUIRED_DENY_RULES.some((rule) => ruleMatches(rule, command))) {
    return "deny";
  }
  return AGY_REQUIRED_ALLOW_RULES.some((rule) => ruleMatches(rule, command))
    ? "allow"
    : "no-rule";
}

describe("AGY default policy", () => {
  it("models the observed AGY matcher", () => {
    expect(ruleMatches("command(npm run lint)", "npm run lint --fix")).toBe(true);
    expect(ruleMatches("command(npm run lint)", "npm run lintfix")).toBe(false);
    expect(ruleMatches("command(regex:git log .*ccc.*)", "git log -1 --ccc")).toBe(false);
    expect(ruleMatches("command(regex:git log .* --qqq)", "git log -2 --qqq")).toBe(true);
    expect(ruleMatches("command(regex:git log .* --qqq)", "git log -1 -2 --qqq")).toBe(false);
    expect(ruleMatches("command(regex:git log --yy$)", "git log --yy -2")).toBe(true);
    expect(ruleMatches("command(regex:git log -1 .*)", "git log -1")).toBe(false);
    expect(ruleMatches("command(regex:git log --xx)", "git log --xxyy")).toBe(false);
  });

  it.each([
    "npm test",
    "npm test -- --watch=false",
    "npm run build",
    "npm run typecheck",
    "mkdir -p src/lib",
    "git status --short",
    "git add -A",
    "git commit -m message",
    'git commit -m "add the hello module, its tests, and the docs for it"',
    "git log --q1 'a b c d e f g h i'",
    "git branch feature/y",
    "git branch --format=%(refname:short)",
    "git log --oneline -n 5",
    "git diff HEAD~1 -- src",
    "git grep -n pattern",
    "git grep -eFOO -- src",
    "git branch -uorigin/fix",
    "gh pr create --fill",
  ])("allows %s", (command) => {
    expect(decide(command)).toBe("allow");
  });

  it.each([
    "git push --force origin main",
    "git push origin main --force",
    "git push --dry-run origin feature/x --force",
    "git push --dry-run -u --no-verify origin feature/x feature/x --force",
    "git push origin main --force-with-lease",
    "git push origin main -f",
    "git push -fu origin main",
    "git push origin +main",
    "git push origin x +HEAD:main",
    "git push origin --delete feature/x",
    "git push origin --de feature/x",
    "git push origin -d feature/x",
    "git push origin :feature/x",
    "git push --mirror",
    "git push origin --pru",
    "git commit -m message --amend",
    "git commit --amen",
    "git switch main --discard-changes",
    "git switch --disc main",
    "git switch -C feature/x",
    "git switch -Cfeature/x HEAD~1",
    "git switch -qCfix/x",
    "git push -fo/x origin main",
    "git push -uf origin main",
    "git branch -Dfeature",
    "git switch feature/x -f",
    "git branch feature/x -D",
    "git branch --del feature/x",
    "git branch -M old new",
    "git branch feature/x main --force",
    "git merge feature/x",
    "git reset --hard",
    "git restore .",
    "git push --receive-pack=evil /tmp/remote main",
    "git push --exec=evil /tmp/remote main",
    "git fetch --upload-pack=evil /tmp/remote",
    "git push --e=evil /tmp/remote main",
    "git push --m origin",
    "git grep -1O/bin/evil pattern",
    "git grep -1nO/bin/evil pattern",
    "git branch --d feature/x",
    "git grep -Oevil pattern",
    "git grep -nO evil pattern",
    "git grep --open-files-in-pager=evil pattern",
    "git log --output=/home/u/.bashrc",
    "git diff HEAD --output=/home/u/.bashrc",
    "git show --ou=/home/u/.bashrc",
    "rm -rf src",
  ])("denies %s", (command) => {
    expect(decide(command)).toBe("deny");
  });

  it.each([
    "git -c color.ui=false merge --help",
    "git checkout main",
    "git pull origin main",
    "git fetch origin",
    "git switch -c feature/x",
    "git switch main",
    "git fetch --prune origin refs/heads/*:refs/heads/*",
    "git pull --ff-only origin main",
    "git push origin feature/x",
    "git push -u origin feature/x",
    "New-Item -ItemType Directory -Path HKCU:\\Software\\X -Force",
    "npm install left-pad",
    "npx some-package",
    "npm run lintfix",
  ])("leaves %s without an allow rule", (command) => {
    expect(decide(command)).toBe("no-rule");
  });

  it("denies guarded commands with more arguments than the rules can inspect", () => {
    expect(decide("git push a b c d e f g --force")).toBe("deny");
    expect(decide("git push -q -q -q -q -q -q -q -q --force origin main")).toBe("deny");
    expect(decide("git switch -q -q -q -q -q -q -q -q --discard-changes main")).toBe("deny");
    expect(decide("git log --oneline -n 5")).toBe("allow");
  });

  it("never lists a rule as both required and deprecated", () => {
    for (const rule of AGY_DEPRECATED_DENY_RULES) {
      expect(AGY_REQUIRED_DENY_RULES).not.toContain(rule);
    }
  });
});
