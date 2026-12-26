#!/usr/bin/env python3
"""Self-check for review_findings and its stage-record commands, with a fake `gh` and a throwaway state folder. Run: python3 hooks/test_review_findings.py"""
import testtmp  # first: a private temp root, removed on exit
import json, os, stat, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testcfg; CFG = testcfg.use_fixture_policy()

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stage-record.py")
d = tempfile.mkdtemp()
fake = os.path.join(d, "gh"); open(fake, "w").write('#!/bin/sh\ncat "$FAKE_PR"\n'); os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
SHA, SHA2 = "a" * 40, "b" * 40
GREEN = [{"name": "gates", "conclusion": "SUCCESS"}, {"name": "ci-required", "conclusion": "SUCCESS"}]
LOG = os.path.join(d, "model-guard", "review-findings.jsonl")
failed = 0

def w(name, text): f = os.path.join(d, name); open(f, "w").write(text); return f
def run(*args, sha=SHA):
    pj = os.path.join(d, "pr.json")
    json.dump({"headRefOid": sha, "url": "https://github.com/example-org/example-app/pull/5", "statusCheckRollup": GREEN, "baseRefName": "develop", "state": "OPEN", "isDraft": False, "headRefName": "feat/x", "title": "Feat X"}, open(pj, "w"))
    env = dict(TMPDIR=os.environ["TMPDIR"], PATH=d + os.pathsep + os.environ["PATH"], FAKE_PR=pj, XDG_STATE_HOME=d, DEV_SKILLS_CONFIG=CFG, DEV_SKILLS_TEST_MODE="1")
    p = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, env=env, cwd=d)
    return p.returncode
def rows(): return [json.loads(l) for l in open(LOG)] if os.path.exists(LOG) else []
def check(name, got, want):
    global failed
    failed += got != want
    print("PASS" if got == want else "FAIL", name, "expected", want, "got", got)
def rec(sha, ev): return run("record", "review", "5", "--sha", sha, "--writer", "codex", "--by", "gemini", "--evidence", ev, sha=sha)

R1 = w("r1.txt", "0 CRITICAL, 2 HIGH, 1 MEDIUM, 0 LOW\n## Standards\n- HIGH hooks/a.py:12: secret SECRET-TEXT-123 leaks; fix it\n- MEDIUM skills/x/SKILL.md:3: wording; reword\n## Spec\nHIGH hooks/b.py:40: gate skipped; fix\n## Declined to judge\nHIGH not/counted.py:1: set aside\nFAIL\n")
R2 = w("r2.txt", "No findings\nPASS\n")
BAD = w("bad.txt", "0 CRITICAL, 1 HIGH, 0 MEDIUM, 0 LOW\nPASS\n")  # summary says 1 HIGH, no finding line
NOSUM = w("nosum.txt", "looks fine\nPASS\n")

check("summary disagrees with the finding lines: refused, nothing logged", (run("review-findings", "5", "--sha", SHA, "--by", "gemini", "--evidence", BAD), rows()), (2, []))
check("no summary line: refused", run("review-findings", "5", "--sha", SHA, "--by", "gemini", "--evidence", NOSUM), 2)
check("bad sha: refused", run("review-findings", "5", "--sha", "abc", "--by", "gemini", "--evidence", R1), 2)
check("round 1 (FAIL) logged", run("review-findings", "5", "--sha", SHA, "--by", "gemini", "--evidence", R1), 0)
rs = rows()
check("1 round row + 3 finding rows (declined section not counted)", ([r["kind"] for r in rs].count("round"), [r["kind"] for r in rs].count("finding")), (1, 3))
check("axis and severity per finding", [(r["severity"], r["path"], r["axis"]) for r in rs if r["kind"] == "finding"], [("HIGH", "hooks/a.py", "standards"), ("MEDIUM", "skills/x/SKILL.md", "standards"), ("HIGH", "hooks/b.py", "spec")])
check("no finding text, no line number stored", ("SECRET-TEXT-123" in open(LOG).read() or ":12" in open(LOG).read()), False)
check("log file is 0600", oct(os.stat(LOG).st_mode & 0o777), "0o600")
check("same evidence on the same head: logged once", (run("review-findings", "5", "--sha", SHA, "--by", "gemini", "--evidence", R1), len(rows())), (0, 4))
check("record review logs its own round (round 2, no findings)", (rec(SHA2, R2), [r["round"] for r in rows() if r["kind"] == "round"]), (0, [1, 2]))
check("record review again with the same evidence adds no round", (rec(SHA2, R2), len([r for r in rows() if r["kind"] == "round"])), (0, 2))
check("record review with a broken summary still records, logs nothing", (rec(SHA2, w("odd.txt", "1 HIGH here\nPASS\n")), len([r for r in rows() if r["kind"] == "round"])), (0, 2))
check("outcome: unknown value refused", run("review-outcome", "5", "--id", "r1.1", "--outcome", "maybe"), 2)
check("outcome: unknown id refused", run("review-outcome", "5", "--id", "r9.9", "--outcome", "fixed"), 2)
check("outcome: free-text class refused", run("review-outcome", "5", "--id", "r1.1", "--outcome", "fixed", "--class", "Secret SECRET-TEXT leak"), 2)
check("outcome set with a class slug", (run("review-outcome", "5", "--id", "r1.1", "--outcome", "fixed", "--class", "secret-leak"), [(r["outcome"], r["class"]) for r in rows() if r.get("id") == "r1.1"]), (0, [("fixed", "secret-leak")]))
MD = w("md.txt", "0 CRITICAL, 3 HIGH, 0 MEDIUM, 0 LOW\n```\nHIGH quoted/in/fence.py:1: example\n```\n- **HIGH** [hooks/m.py:12](x): a\n1. HIGH `hooks/n.py`:5: b\n* HIGH /home/u/secret.py:9: c\n")  # the absolute path is not a plain repo path: not read, so the summary disagrees
n0 = len(rows())
check("absolute path: nothing logged", (run("review-findings", "5", "--sha", SHA2, "--by", "gemini", "--evidence", MD, sha=SHA2), len(rows()) - n0), (2, 0))
MD2 = w("md2.txt", "0 CRITICAL, 2 HIGH, 0 MEDIUM, 0 LOW\n```\nHIGH quoted/in/fence.py:1: example\n```\n- **HIGH** [hooks/m.py:12](x): a\n1. HIGH hooks/n.py:5: b\nFAIL\n")
check("markdown forms parsed to clean paths, fence skipped", (run("review-findings", "5", "--sha", SHA2, "--by", "gemini", "--evidence", MD2, sha=SHA2), [r["path"] for r in rows()[n0:] if r["kind"] == "finding"]), (0, ["hooks/m.py", "hooks/n.py"]))
check("evidence that is a folder: refused", run("review-findings", "5", "--sha", SHA2, "--by", "gemini", "--evidence", d, sha=SHA2), 2)
good = open(LOG).read(); open(LOG, "a").write("[1]\n")
check("corrupt log line: outcome refused, log untouched", (run("review-outcome", "5", "--id", "r1.1", "--outcome", "fixed"), open(LOG).read().endswith("[1]\n")), (2, True))
check("corrupt log: record review still records", rec(SHA2, w("r4.txt", "No findings\nPASS\n")), 0)
check("corrupt log: findings command refused, nothing rewritten", (run("review-findings", "5", "--sha", SHA2, "--by", "gemini", "--evidence", w("r5.txt", "No findings\nFAIL\n"), sha=SHA2), open(LOG).read().endswith("[1]\n")), (2, True))
open(LOG, "w").write(good)
SHA3 = "c" * 40
n1 = len(rows())
check("--tier small is stored on the round row", (run("review-findings", "5", "--sha", SHA3, "--by", "gemini", "--evidence", w("t1.txt", "No findings\nPASS\n"), "--tier", "small", sha=SHA3), rows()[n1]["tier"]), (0, "small"))
check("no --tier: the round row says null, not a guess", (run("review-findings", "5", "--sha", SHA2, "--by", "gemini", "--evidence", w("t2.txt", "No findings\nFAIL\n"), sha=SHA2), rows()[n1 + 1]["tier"]), (0, None))
check("a tier that is not small, default or full: refused, nothing logged", (run("review-findings", "5", "--sha", SHA3, "--by", "gemini", "--evidence", w("t3.txt", "No findings\nPASS\n"), "--tier", "tiny", sha=SHA3), len(rows())), (2, n1 + 2))
check("record review with --tier logs it too", (run("record", "review", "5", "--sha", SHA3, "--writer", "codex", "--by", "gemini", "--evidence", w("t4.txt", "No findings\nA second look, same head.\nPASS\n"), "--tier", "full", sha=SHA3), rows()[-1]["tier"]), (0, "full"))
check("no temp file left behind", [f for f in os.listdir(os.path.dirname(LOG)) if f.startswith(".review-findings-")], [])
os.rename(LOG, LOG + ".bak"); os.mkdir(LOG)  # the log path is a folder: every log write fails
check("a failing findings log never blocks `record review`", rec(SHA2, w("r3.txt", "No findings\nPASS\n")), 0)
check("...and the review record was still written", "review" in json.load(open(os.path.join(d, "model-guard", "stage-records.json")))["example-app#" + SHA2], True)
sys.exit(1 if failed else 0)
