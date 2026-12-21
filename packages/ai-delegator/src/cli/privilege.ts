import { readFileSync } from "node:fs";

export type TargetUser = {
  name: string;
  uid: number;
  gid: number;
  home: string;
};

const USAGE = "run: sudo ai-delegator install";

export function lookupUser(
  name: string,
  passwdText: string = readFileSync("/etc/passwd", "utf8")
): TargetUser | undefined {
  for (const line of passwdText.split("\n")) {
    const f = line.split(":");
    if (f[0] === name && f.length >= 6) {
      return { name, uid: Number(f[2]), gid: Number(f[3]), home: f[5] };
    }
  }
  return undefined;
}

export function resolveTargetUser(
  env: NodeJS.ProcessEnv,
  getuid: () => number,
  lookup: (name: string) => TargetUser | undefined = lookupUser
): TargetUser {
  const name = env.SUDO_USER;
  if (getuid() !== 0 || !name || name === "root") {
    throw new Error(`${USAGE} (root via sudo from a normal user is required)`);
  }
  const user = lookup(name);
  if (!user) throw new Error(`${USAGE}: cannot find user "${name}"`);
  return user;
}

export function userPath(home: string, path: string): string {
  const bin = `${home}/.local/bin`;
  return path.split(":").includes(bin) ? path : `${bin}:${path}`;
}

// Permanent: everything after this (spawns and file writes) is user-owned.
export function dropPrivileges(user: TargetUser): void {
  // initgroups exists at runtime but is missing from @types/node
  (process as unknown as { initgroups(u: string, g: number): void }).initgroups(user.name, user.gid);
  process.setgid!(user.gid);
  process.setuid!(user.uid);
  process.env.HOME = user.home;
  process.env.USER = user.name;
  // sudo resets PATH; the vendor scripts install into the user's ~/.local/bin
  process.env.PATH = userPath(user.home, process.env.PATH ?? "");
}
