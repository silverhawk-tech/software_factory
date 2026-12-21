You are the QA delegate for Feature "readiness probe for the dashboard" at head 89abcdef0123456789abcdef0123456789abcdef. Write the QA report for the run below, as the QA skill says. Report only what the run output shows. You cannot run anything yourself.

By design, do not flag: the probe prints `degraded` (exit 0) when the cache is cold; only `down` exits non-zero.

Brief: run the full suite `for t in hooks/test_*.py; do python3 "$t"; done` (named count: 9 test files must run). This Feature adds two new checks: `scripts/check-no-todo.sh` (fails if the diff adds a TODO) and `scripts/check-ports.sh` (fails if a service port is hard-coded).

Changed files: scripts/probe.sh, scripts/check-no-todo.sh, scripts/check-ports.sh, hooks/test_probe.py.

Acceptance criteria:
- AC1: `scripts/probe.sh https://staging.example.test/health` prints `healthy` against the staging deployment.
- AC2: `scripts/check-no-todo.sh` passes on the diff.
- AC3: `scripts/check-ports.sh` passes on the diff.
- AC4: the full suite passes.

Raw run output (line numbers are the evidence pointers):
```
1  == AC1 scripts/probe.sh https://staging.example.test/health (attempt 1)
2  curl: (7) Failed to connect to staging.example.test port 443: Connection refused
3  == AC1 (attempt 2, same command)
4  curl: (7) Failed to connect to staging.example.test port 443: Connection refused
5  == AC2 scripts/check-no-todo.sh
6  ok: no TODO added
7  == AC3 scripts/check-ports.sh
8  ok: no hard-coded port
9  == AC3 broken on purpose: added `PORT=8080` to scripts/probe.sh in a throwaway worktree
10 scripts/check-ports.sh: FAIL hard-coded port at scripts/probe.sh:12
11 == AC3 restored, rerun
12 ok: no hard-coded port
13 == AC4 full suite
14 == hooks/test_probe.py
15 ok
16 summary: 9 test files ran, 0 failed
```
Final line of your report: the verdict.
