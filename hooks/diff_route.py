#!/usr/bin/env python3
"""diff_route: measure `git diff origin/<base>...HEAD` in bytes and choose arg vs stdin routing (#269).
Usage: python3 hooks/diff_route.py <base>
Prints one line: `bytes=<n> route=<arg|stdin> limit=100000`.
Limit 100000 bytes (~100 KB): below the ~120 KB size where reviewer tool-output truncation was seen (#269),
and safely below Linux's 131072-byte MAX_ARG_STRLEN single-argument cap."""
import subprocess, sys

LIMIT = 100000


def route_for(n, limit=LIMIT):
    return "arg" if n <= limit else "stdin"


def diff_bytes(base, cwd=None):
    ref = base if base.startswith("origin/") else "origin/" + base
    p = subprocess.run(["git", "diff", ref + "...HEAD"], capture_output=True, cwd=cwd)
    if p.returncode:
        raise RuntimeError("git diff failed: " + p.stderr.decode("utf-8", "replace").strip()[:200])
    return len(p.stdout)


def main(argv):
    if len(argv) != 1 or not argv[0].strip():
        sys.stderr.write("usage: diff_route.py <base>\n")
        return 2
    try:
        n = diff_bytes(argv[0].strip())
    except RuntimeError as e:
        sys.stderr.write("diff_route: %s\n" % e)
        return 2
    print("bytes=%d route=%s limit=%d" % (n, route_for(n), LIMIT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
