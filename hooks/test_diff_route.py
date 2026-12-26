#!/usr/bin/env python3
"""Self-check for diff_route. Run: python3 hooks/test_diff_route.py"""
import testtmp  # first: a private temp root, removed on exit
import os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import diff_route as dr

TOOL = os.path.join(HERE, "diff_route.py")
failed = 0


def check(name, got, want):
    global failed
    failed += got != want
    print("PASS" if got == want else "FAIL", name, "expected", want, "got", got)


# Pure boundary checks
check("route_for at limit (100000) is arg", dr.route_for(100000), "arg")
check("route_for above limit (100001) is stdin", dr.route_for(100001), "stdin")
check("route_for zero is arg", dr.route_for(0), "arg")


def git(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, check=True)


def run_tool(*a, cwd):
    return subprocess.run([sys.executable, TOOL, *a], cwd=cwd, capture_output=True, text=True)


def set_exact_diff_bytes(repo, target):
    """Adjust a.txt on HEAD so `git diff origin/main...HEAD` is exactly `target` bytes."""
    path = os.path.join(repo, "a.txt")
    open(path, "w").write("x" * 100 + "\n")
    git("add", "a.txt", cwd=repo)
    git("commit", "--amend", "-qm", "change", cwd=repo)
    overhead = len(git("diff", "origin/main...HEAD", cwd=repo).stdout) - 100
    payload = target - overhead
    for _ in range(3):
        open(path, "w").write("x" * payload + "\n")
        git("add", "a.txt", cwd=repo)
        git("commit", "--amend", "-qm", "change", cwd=repo)
        got = len(git("diff", "origin/main...HEAD", cwd=repo).stdout)
        if got == target:
            return got
        payload += target - got
    return len(git("diff", "origin/main...HEAD", cwd=repo).stdout)


with tempfile.TemporaryDirectory() as repo:
    git("init", "-q", "-b", "main", cwd=repo)
    git("config", "user.email", "t@t", cwd=repo)
    git("config", "user.name", "t", cwd=repo)
    open(os.path.join(repo, "a.txt"), "w").write("")
    git("add", "a.txt", cwd=repo)
    git("commit", "-qm", "base", cwd=repo)
    git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=repo)
    git("checkout", "-qb", "feat", cwd=repo)

    # Small diff
    open(os.path.join(repo, "a.txt"), "w").write("hello\n")
    git("add", "a.txt", cwd=repo)
    git("commit", "-qm", "small", cwd=repo)
    p = run_tool("main", cwd=repo)
    small_n = len(git("diff", "origin/main...HEAD", cwd=repo).stdout)
    check("small diff routes to arg", (p.returncode, p.stdout.strip()), (0, "bytes=%d route=arg limit=100000" % small_n))

    # Exact boundary: 100000 bytes -> arg
    n100k = set_exact_diff_bytes(repo, 100000)
    p = run_tool("main", cwd=repo)
    check("exact 100000-byte diff routes to arg", (n100k, p.returncode, p.stdout.strip()), (100000, 0, "bytes=100000 route=arg limit=100000"))

    # Exact boundary: 100001 bytes -> stdin
    n100k1 = set_exact_diff_bytes(repo, 100001)
    p = run_tool("main", cwd=repo)
    check("exact 100001-byte diff routes to stdin", (n100k1, p.returncode, p.stdout.strip()), (100001, 0, "bytes=100001 route=stdin limit=100000"))

    # Large diff (125000 bytes -> stdin)
    n125k = set_exact_diff_bytes(repo, 125000)
    p = run_tool("main", cwd=repo)
    check("large diff (125000 bytes) routes to stdin", (n125k, p.returncode, p.stdout.strip()), (125000, 0, "bytes=125000 route=stdin limit=100000"))

    # Unknown base fails cleanly
    p = run_tool("nosuchbase", cwd=repo)
    check("unknown base exits 2", p.returncode, 2)

    # Missing arg fails cleanly
    p = run_tool(cwd=repo)
    check("missing arg exits 2", p.returncode, 2)

print("FAILED" if failed else "OK", failed)
sys.exit(1 if failed else 0)
