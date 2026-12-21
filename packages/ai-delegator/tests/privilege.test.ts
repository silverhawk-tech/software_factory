import { describe, expect, it } from "vitest";
import { lookupUser, resolveTargetUser } from "../src/cli/privilege.js";

const dev = { name: "dev", uid: 1000, gid: 1000, home: "/home/user" };
const lookup = (name: string) => (name === "dev" ? dev : undefined);

describe("resolveTargetUser", () => {
  it("refuses a non-root caller", () => {
    expect(() =>
      resolveTargetUser({ SUDO_USER: "dev" }, () => 1000, lookup)
    ).toThrow(/run: sudo ai-delegator install/);
  });

  it("refuses a root login without SUDO_USER", () => {
    expect(() => resolveTargetUser({}, () => 0, lookup)).toThrow(
      /run: sudo ai-delegator install/
    );
  });

  it("refuses SUDO_USER=root", () => {
    expect(() =>
      resolveTargetUser({ SUDO_USER: "root" }, () => 0, lookup)
    ).toThrow(/run: sudo ai-delegator install/);
  });

  it("returns the invoking user under sudo", () => {
    expect(resolveTargetUser({ SUDO_USER: "dev" }, () => 0, lookup)).toEqual(dev);
  });

  it("refuses an unknown SUDO_USER", () => {
    expect(() =>
      resolveTargetUser({ SUDO_USER: "ghost" }, () => 0, lookup)
    ).toThrow(/ghost/);
  });
});

describe("lookupUser", () => {
  const passwd =
    "root:x:0:0:root:/root:/bin/bash\ndev:x:1000:1001:Dev,,,:/home/user:/bin/bash\n";

  it("parses uid, gid and home", () => {
    expect(lookupUser("dev", passwd)).toEqual({
      name: "dev",
      uid: 1000,
      gid: 1001,
      home: "/home/user",
    });
  });

  it("returns undefined for a missing user", () => {
    expect(lookupUser("nobody2", passwd)).toBeUndefined();
  });
});

import { userPath } from "../src/cli/privilege.js";

describe("userPath", () => {
  it("prepends the user's ~/.local/bin once", () => {
    expect(userPath("/home/user", "/usr/bin:/bin")).toBe(
      "/home/user/.local/bin:/usr/bin:/bin"
    );
    expect(userPath("/home/user", "/home/user/.local/bin:/usr/bin")).toBe(
      "/home/user/.local/bin:/usr/bin"
    );
  });
});
