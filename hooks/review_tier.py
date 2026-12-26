#!/usr/bin/env python3
"""review_tier: how deep a review a diff needs (R10 trial, #215 step 4). A command, not a hook; nothing enforces it.
Usage: python3 hooks/review_tier.py [BASE]   (default origin/main; reads `git diff --numstat BASE...HEAD`)
Prints one line: `tier=<small|default|full> <why>`.
  full     a risky path is in the diff (the R31 governance paths plus a few more): line-by-line read, cross-provider review, security-audit.
  default  today's review: too big for small, or code without a test file in the diff.
  small    under SMALL_MAX_LINES lines of code changed, no risky path, a test file present (or no code at all): one reviewer pass, both axes in one prompt, no OCR, no smell list.
Raise-only: every rule can only raise the tier, none can lower it, and the trial rule in skills/review/SKILL.md never lowers a tier mid-review."""
import re, subprocess, sys

SMALL_MAX_LINES = 40  # the owner's D4(a) start value, a guess to be measured by the trial, not a finding
GOVERNANCE = r"(^|/)(hooks|skills|mods|migrations?|auth)(/|$)|(^|/)settings[^/]*\.json$"  # the same text as _profile() in sdlc-judge.py (R31); test_review_tier.py keeps them equal
EXTRA = r"(^|/)(installer|security|secrets?|tenants?|\.github|station)(/|$)|(^|/)(install|bootstrap)\.sh$|(^|/)pins\.json$|(^|/)\.env|(^|/)(AGENTS|CLAUDE|GEMINI)\.md$|(^|/)[^/]*(auth|secret|token|crypt|password|migrat)[^/]*\.(py|js|jsx|ts|tsx|mjs|cjs|go|rb|sql|sh)$"
RISKY = re.compile(GOVERNANCE + "|" + EXTRA, re.I)  # case-insensitive: Hooks/ is hooks/ on a case-insensitive disk; re.I only ever raises
DOC = re.compile(r"\.(md|mdx|rst|txt|png|jpe?g|gif|svg|pdf)$|(^|/)(README|CHANGELOG|SOURCES)(\.(md|mdx|rst|txt))?$", re.I)  # by extension or bare name: docs/conf.py and src/sources.py are code
TEST = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*$|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$")
RANK = {"small": 0, "default": 1, "full": 2}

def tier(files):
    """files: [(path, added, deleted)] -> (tier, why); added and deleted are None for a binary file (size unknown). Each rule may raise the result, never lower it."""
    if not files: return "default", "no diff to tier"
    got, why = "small", "under %d code lines, a test or no code, no risky path" % SMALL_MAX_LINES
    def raise_to(t, w):
        nonlocal got, why
        if RANK[t] > RANK[got]: got, why = t, w
    code = [(p, a, d) for p, a, d in files if not DOC.search(p)]
    lines = sum((a or 0) + (d or 0) for _, a, d in code)
    unknown = [p for p, a, d in code if a is None or d is None]
    if unknown: raise_to("default", "a binary file of unknown size: " + unknown[0])
    if code and not any(TEST.search(p) for p, _, _ in code): raise_to("default", "code changed (%d lines) and no test file in the diff" % lines)
    if lines >= SMALL_MAX_LINES: raise_to("default", "%d code lines, %d or more" % (lines, SMALL_MAX_LINES))
    risky = sorted(p for p, _, _ in files if RISKY.search(p))
    if risky: raise_to("full", "risky path: " + ", ".join(risky[:3]) + (" and %d more" % (len(risky) - 3) if len(risky) > 3 else ""))
    return got, why

def numstat(base):
    p = subprocess.run(["git", "diff", "--numstat", "-z", "--no-renames", base + "...HEAD"], capture_output=True)  # -z: raw paths, never quoted; --no-renames: a rename is a delete plus an add, so both paths are seen
    if p.returncode: raise SystemExit("review_tier: git diff failed: " + p.stderr.decode("utf-8", "replace").strip()[:200])
    out = []
    for rec in p.stdout.decode("utf-8", "surrogateescape").split("\0"):
        if not rec: continue
        a, d, path = rec.split("\t", 2)
        out.append((path, int(a) if a.isdigit() else None, int(d) if d.isdigit() else None))  # "-" is a binary file: size unknown, never 0
    return out

if __name__ == "__main__":
    t, w = tier(numstat(sys.argv[1] if len(sys.argv) > 1 else "origin/main"))
    print("tier=%s %s" % (t, w))
