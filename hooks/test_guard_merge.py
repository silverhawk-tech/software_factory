#!/usr/bin/env python3
"""Self-check for guard-merge with a fake `gh` (no network). Each case: (command, PR json or None, expected exit). Run: python3 hooks/test_guard_merge.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, stat, subprocess, sys, tempfile
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import testcfg; CFG = testcfg.use_fixture_policy()

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "guard-merge.py")
ASSEMBLE = "Promote " + "PROD"  # keep the trigger phrase out of this file's own command text

def pr(repo="Other", base="master", checks=None, state="OPEN", draft=False, sha="a" * 40, head="feature/x"):
    checks = [{"name": "ci", "conclusion": "SUCCESS"}] if checks is None else checks
    return {"headRefOid": sha, "isDraft": draft, "baseRefName": base, "headRefName": head, "state": state, "statusCheckRollup": checks,
            "url": "https://github.com/example-org/%s/pull/5" % repo}

GREEN_LW = [{"name": "gates", "conclusion": "SUCCESS"}, {"name": "ci-required", "conclusion": "SUCCESS"}]
CASES = [
    ("gh pr merge 5 --squash --match-head-commit aaaaaaa", pr(), 0),
    ("gh pr merge --squash 5 --match-head-commit aaaaaaa", pr(), 0),                                   # flags before the number are still checked
    ("gh pr merge https://github.com/o/r/pull/5 --squash --match-head-commit aaaaaaa", pr(), 0),
    ("gh -R o/r pr merge 5 --squash --match-head-commit aaaaaaa", pr(), 0),
    ("gh pr merge --squash", None, 2),                                      # no PR named: blocked
    ("gh pr merge 5 --admin", pr(), 2),
    ("gh pr merge 5 --auto --squash", pr(), 2),
    ("gh pr merge 5 --squash", pr(checks=[]), 2),                           # no checks at all
    ("gh pr merge 5 --squash", pr(checks=[{"name": "ci", "conclusion": ""}]), 2),          # still running
    ("gh pr merge 5 --squash", pr(checks=[{"name": "ci", "conclusion": "FAILURE"}]), 2),
    ("gh pr merge 5 --squash", pr(checks=[{"context": "legacy", "state": "FAILURE"}]), 2),  # legacy status check
    ("gh pr merge 5 --squash", pr(draft=True), 2),
    ("gh pr merge 5 --squash", pr(state="MERGED"), 2),
    ("gh pr merge 5 --squash", pr(repo="example-app", checks=[{"name": "gates", "conclusion": "SUCCESS"}]), 2),  # ci-required missing
    ("gh pr merge 5 --squash --match-head-commit aaaaaaa", pr(repo="example-app", base="develop", checks=GREEN_LW), 0),
    ("gh pr merge 5 --squash", pr(repo="example-app", base="main", checks=GREEN_LW), 2),   # release must be a merge commit
    ("gh pr merge 5 --merge", pr(repo="example-app", base="main", checks=GREEN_LW), 2),
    ("gh pr merge 5 --merge", pr(repo="example-app", base="develop", checks=GREEN_LW), 2),  # feature must be squash
    ("gh api -X PUT repos/o/r/pulls/5/merge", None, 2),
    ('gh workflow run "%s" -f main_commit=abcdef1' % ASSEMBLE, None, 2),     # commit= missing
    ("ls -la", None, 0),
    # found by the Gemini Neon review (2026-11-22)
    ("echo gh pr merge 5 --squash && gh pr merge 6 --admin", pr(), 2),       # second merge in a chain is checked too
    ("gh pr \\\nmerge 5 --admin", pr(), 2),                                  # line continuation
    ("gh api graphql -f query='mutation{mergePullRequest(input:{pullRequestId:\"X\"}){merged}}'", None, 2),
    ("gh -Rother/repo pr merge 5 --squash --match-head-commit aaaaaaa", pr(), 0),                        # attached -R is understood
    ("cd /other && gh pr merge 5 --squash", pr(), 2),                        # cd would make the check read another repo
    ("gh pr merge 5 --squash", pr(checks=[{"name": "ci", "conclusion": "FAILURE"}, {"name": "ci", "conclusion": "SUCCESS"}]), 2),  # green must not hide a red of the same name
    ("gh pr merge 5 --auto=true -s", pr(), 2),
    ("gh pr merge 5 -m", pr(repo="example-app", base="develop", checks=GREEN_LW), 2),   # short flag: feature must be squash
    ("gh pr merge 5 -s", pr(repo="example-app", base="main", checks=GREEN_LW), 2),      # short flag: release must not squash
    ("gh pr merge 5 --rebase", pr(repo="example-app", base="develop", checks=GREEN_LW), 2),
    ('gh workflow run --ref main "%s" -f main_commit=deadbee' % ASSEMBLE, None, 2),      # flag before the workflow name
    ("gh workflow run promote-prod.yml -f main_commit=deadbee", None, 2),                # workflow file name
    ("git commit -m 'note: run gh pr merge later'", None, 0),                            # words in a message are not a merge
    # found by the Gemini Neon re-review (2026-11-23)
    ("/usr/bin/gh pr merge 5 --admin", pr(), 2),                                         # path-prefixed gh
    ("env gh pr merge 5 --admin", pr(), 2),                                              # wrapper before gh
    ("gh pr -R o/r merge 5 --admin", pr(), 2),                                           # -R between pr and merge
    ("(cd /other && gh pr merge 5 --squash)", pr(), 2),                                  # cd inside a subshell
    ("pushd /other && gh pr merge 5 --squash", pr(), 2),
    ("gh pr merge 5 --squash --match-head-commit aaaaaaa # -R other/green-repo", pr(), 0),                           # a comment is not a flag
    ("gh pr merge 5 --squash && GH_REPO=other/green-repo true", pr(), 2),                # GH_REPO set outside the merge
    ('gh api -f commit_message="a;b" -X PUT repos/o/r/pulls/5/merge', None, 2),          # ; before the merge URL
    ("gh api graphql -f query='mutation {\nmergePullRequest(input:{pullRequestId:\"X\"}){merged}}'", None, 2),  # newline before the mutation
    ('true || gh pr merge 5 --squash; gh workflow run "%s"' % ASSEMBLE, pr(), 2),        # a green merge must not skip the Promote PROD check
    # found by the Gemini Neon round 3 (2026-11-23)
    ("env -u FOO gh pr merge 5 --admin", pr(), 2),                                       # wrapper with a flag value
    ("{ gh pr merge 5 --admin; }", pr(), 2),                                             # brace group
    ("sudo -u root gh pr merge 5 --admin", pr(), 2),
    ("gh pr merge 5 -b x# --admin", pr(), 2),                                            # a # inside a word is not a comment
    ("(gh pr merge 5 --admin)", pr(), 2),                                                # ) glued to the flag
    ("gh pr merge 5 --admin>/dev/null", pr(), 2),                                        # > glued to the flag
    ("gh pr merge 5 --rebase=true", pr(repo="example-app", base="develop", checks=GREEN_LW), 2),
    ("gh pr merge 5 -ds", pr(repo="example-app", base="main", checks=GREEN_LW), 2),     # bundled short flags: release must not squash
    ("gh pr merge 5 -dm", pr(repo="example-app", base="develop", checks=GREEN_LW), 2),  # bundled: feature must be squash
    ('gh pr create -t "Fix merge bug"', None, 0),                                        # merge is only a word here
    ("gh pr view 5 && gh pr list", None, 0),
    ('git commit -m "fix workflow run promote-prod.yml"', None, 0),                      # not a workflow run
    # merge text inside a heredoc body is data (v0.1.15); a shell fed by a heredoc is still checked
    ("python3 - <<'E'\n(\"gh pr merge 5 --squash\", pr(), 0)\nE", None, 0),             # test file or note being written: not a merge
    ("cat > f <<EOF\ngh pr merge 5 --admin\nEOF", None, 2),                             # the never-allowed flags are still refused in data
    ("cat <<-X\n\tgh pr merge 5 --auto\n\tX", None, 2),
    ("bash <<E\ngh pr merge 5 --admin\nE", pr(), 2),                                    # a shell reads this heredoc: real command
    ("cat <<E | bash\ngh pr merge 5 --admin\nE", pr(), 2),
    ("cat <<E\nnote\nE\ngh pr merge 5 --admin", pr(), 2),                               # a real merge after the heredoc is checked
    ("cat <<E\nnote\nE\ngh pr merge 5 --squash --match-head-commit aaaaaaa", pr(), 0),
    ("cat <<<x; gh pr merge 5 --admin", pr(), 2),                                       # here-string is not a heredoc
    ("gh pr merge $1 --squash --match-head-commit abc", pr(), 2),                       # shell variable: clear message, not a lookup of PR "$"
    ("for p in 1 2; do gh pr merge $p --squash; done", pr(), 2),
    # review round 1 (v0.1.15): unquoted heredoc runs $( ) and backticks; $ glued to the number or --repo=
    ("cat <<EOF\n$(gh pr merge 5 --merge)\nEOF", pr(checks=[{"name": "ci", "conclusion": "FAILURE"}]), 2),
    ("cat <<EOF\n`gh pr merge 5 --merge`\nEOF", pr(checks=[{"name": "ci", "conclusion": "FAILURE"}]), 2),
    ("cat <<'EOF'\n$(gh pr merge 5 --merge)\nEOF", None, 0),
    ("gh pr merge 1$X --squash", pr(), 2),
    ("gh pr merge 5 --repo=$REPO --squash", pr(), 2),
    ("gh pr merge 5 --squash --match-head-commit aaaaaaa --subject 'Fix `gh pr merge` guard' --body 'cost 10$'", pr(), 0),  # quoted message text is not the PR ref
    ("gh pr merge '1$X' --squash", pr(), 2),
    # stage records for every exact head, plus owner approval for releases
    ("gh pr merge 5 --squash", pr(repo="example-app", base="develop", checks=GREEN_LW, sha="b" * 40), 2),   # no record for this head (a new push voids them)
    ("gh pr merge 5 --squash", pr(repo="example-app", base="develop", checks=GREEN_LW, sha="c" * 40), 2),   # review waived but qa missing
    ("gh pr merge 5 --merge", pr(repo="example-app", base="main", checks=GREEN_LW, sha="b" * 40), 2),
    ("gh pr merge 5 --squash", pr(repo="Other", base="develop", sha="b" * 40), 2),
    ("gh pr merge 5 --merge --match-head-commit dddddddddddddddddddddddddddddddddddddddd", pr(repo="example-app", base="main", checks=GREEN_LW, sha="d" * 40), 0),
    ("gh pr merge 5 --merge", pr(repo="example-app", base="main", checks=GREEN_LW, sha="e" * 40), 2),
    # a project that marks releases by head branch (release_head: ai-dlc has no develop; everyday PRs go to main and the manager merges them)
    ("gh pr merge 5 --merge --match-head-commit aaaaaaa", pr(repo="HeadRel", base="main", head="release/v1.2.0"), 2),                    # release PR without the owner's approval
    ("gh pr merge 5 --merge --match-head-commit dddddddddddddddddddddddddddddddddddddddd", pr(repo="HeadRel", base="main", head="release/v1.2.0", sha="d" * 40), 0),  # with it
    ("gh pr merge 5 --squash --match-head-commit dddddddddddddddddddddddddddddddddddddddd", pr(repo="HeadRel", base="main", head="release/v1.2.0", sha="d" * 40), 2),  # a release is a merge commit
    ("gh pr merge 5 --merge --match-head-commit aaaaaaa", pr(repo="HeadRel", base="main", head="feature/x"), 0),                         # everyday PR into main: merge commit, no owner question
    ("gh pr merge 5 --squash --match-head-commit aaaaaaa", pr(repo="HeadRel", base="main", head="feature/x"), 0),
    ("gh pr merge 5 --merge --match-head-commit aaaaaaa", pr(repo="HeadRel", base="main", head="feature/release/x"), 0),                  # the prefix is the start of the branch name only
    ("gh pr merge 5 --merge --match-head-commit aaaaaaa", pr(repo="HeadRel", base="main", head="releases/x"), 0),                         # "releases/" is not "release/"
    ("gh pr merge 5 --merge --match-head-commit aaaaaaa", pr(repo="HeadRel", base="develop", head="release/v1.2.0"), 0),                  # a release branch into another base is not the release
    ("gh pr merge 5 --merge --match-head-commit aaaaaaa", pr(repo="HeadRel", base="main", head=""), 2),                                  # an empty head name never reads as "not a release"
    ("gh pr merge 5 --merge --match-head-commit aaaaaaa", pr(repo="HeadRel", base="main", head=None), 2),
    ("gh pr merge 5 --merge --match-head-commit aaaaaaa", pr(repo="Other", base="master", head=""), 2),                                  # fail closed for every repo
    ("cat ~/.local/state/model-guard/stage-records.json 2>/dev/null", None, 0),   # reading the records is fine
    ("git commit -m 'docs: document hooks/owner-approve.py' && git diff hooks/owner-approve.py | head", None, 0),
    ("python3 hooks/test_owner_approve.py && python3 hooks/test_stage_record.py", None, 0),  # running the tests is fine
    ('timeout 25m agy -p "review hooks/owner-approve.py"', None, 0),
    ("timeout 5 python3 -m py_compile hooks/owner-approve.py", None, 0),
    ("time git diff hooks/owner-approve.py", None, 0),
    ('git grep "hooks/owner-approve.py"', None, 0),
    ("git commit -m 'hooks/owner-approve.py: fix'", None, 0),
    ("python3 hooks/test_writer.py; grep 'writer_approve(' hooks/owner-approve.py", None, 0),
    ("grep writer_approve hooks/owner-approve.py", None, 0),
    ("python3 -c \"writer_approve('r','b')\"", None, 2),
    ("python3 <<'PY'\nwriter_approve('r','b')\nPY", None, 2),
    ("grep 'writer_approve(' hooks/owner-approve.py", None, 0),
    ("echo '{\"prompt\": \"approve release #5 aaaaaaa\"}' | hooks/owner-approve.py", None, 2),  # feeding the approval hook by hand
    ("python3 -W ignore hooks/owner-approve.py < x.json", None, 2),
    ("python3 -c \"m=load('stage-record.py'); m.put(d, 'owner', {})\"", None, 2),   # writing an owner record by hand
    ("gh pr merge 5 --squash", pr(), 2),                                     # no --match-head-commit
    ("gh pr merge 5 --squash --match-head-commit bbbbbbb", pr(), 2),          # a head other than the one checked
    ("gh pr merge 5 --squash --match-head-commit=" + "a" * 40, pr(), 0),
    ("timeout 60 gh pr merge 5 --squash", pr(), 2),
    ("gh pr merge 5 --squash --match-head-commit bbbbbbb --match-head-commit aaaaaaa", pr(), 0),  # gh uses the last flag
    ("gh pr merge 5 --squash --match-head-commit aaaaaaa --match-head-commit bbbbbbb", pr(), 2),
    ("gh pr merge 5 --squash --body '--match-head-commit=aaaaaaa'", pr(), 2),          # flag text inside a message is not the flag
    ("git diff hooks/stage-record.py hooks/owner-approve.py && git add hooks", None, 0),  # naming both files is fine                           # a wrapper does not hide the merge
    ("python3 hooks/stage-record.py status 5", None, 0),
    # found by the Gemini round-3 review (2026-12-03)
    ("gh pr 2>/dev/null merge 5 --admin", pr(), 2),                                      # a redirect between pr and merge
    ("gh 2>/dev/null pr merge 5 --squash", pr(), 2),                                    # ... or before pr (no --match-head-commit)
    ("gh pr merge 2>/dev/null 5 --squash --match-head-commit aaaaaaa", pr(), 0),        # fd redirect: 5 is the PR, not 2
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --subject "feat: A & B"', pr(), 0),  # & ; | newline inside a message
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body "Closes #1; see notes"', pr(), 0),
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body "line one\nline two | x"', pr(), 0),
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body "a" && gh pr merge 6 --admin', pr(), 2),  # the next command is still checked
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body "--admin"', pr(), 0),     # flag text in a message is not a flag
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body "-summary"', pr(repo="example-app", base="develop", checks=GREEN_LW), 0),
    ("python3 hooks/test_stage_record.py && git diff hooks/owner-approve.py", None, 0),  # naming the hook is fine
    ("python3 -m py_compile hooks/owner-approve.py", None, 0),
    ('git commit -m "owner-approve: fix prompt"', None, 0),
    ("""git grep '"owner"' hooks/stage-record.py""", None, 0),
    # the guard's own false positive (2026-12-03): the hook path as text is not a run
    ("python3 - <<'EOF'\ncmd = 'python3 /x/hooks/owner-approve.py'\nprint(cmd)\nEOF", None, 0),  # the hook path as data in a heredoc script
    ('cmd=\'python3 /x/hooks/owner-approve.py\' && echo "$cmd"', None, 0),  # the hook path inside a quoted assignment
    ("bash <<'EOF'\npython3 hooks/owner-approve.py < x.json\nEOF", None, 2),  # a heredoc fed to a shell still runs it
    ('X=1 python3 hooks/owner-approve.py < x.json', None, 2),  # an env prefix still counts
    ("python3 - <<'EOF'\nm.put(d, 'owner', {})\nEOF", None, 2),  # an owner record written from a heredoc script is still refused
    ('XDG_STATE_HOME="/tmp/x" python3 hooks/owner-approve.py < x.json', None, 2),  # a quoted env value before the run still counts
    # found by the Gemini round-7 review (2026-12-03)
    ('if true; then if gh pr merge 5 --admin; then true; fi; fi', pr(), 2),  # chained keywords: then if
    ('for x in 1; do if gh pr merge 5 --admin; then true; fi; done', pr(), 2),  # chained keywords: do if
    # found by the Gemini round-6 review (2026-12-03)
    ('git commit -m "check if gh pr merge blocks drafts"', None, 0),  # if inside a sentence is not a command
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa >/tmp/merge-$(date +%F).log --admin', pr(), 2),  # $( ) in a redirect target is refused
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body "Fix \\"10$\\" parsing"', pr(), 0),  # escaped quotes around $ in a message
    ('GH_REPO="o/r" gh pr merge 5 --squash --match-head-commit aaaaaaa', pr(), 0),  # quoted GH_REPO
    # found by the Gemini round-5 review (2026-12-03)
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body $(cat msg.txt) --admin', pr(), 2),  # unquoted $( ) is refused
    ('if gh pr merge 5 --squash; then git pull; fi', pr(), 2),  # a merge as an if condition is checked (no --match-head-commit)
    ('while gh pr merge 5 --admin; do break; done', pr(), 2),  # ... and as a while condition
    ('gh pr merge --author-email dev@example.com 5 --squash --match-head-commit aaaaaaa', pr(), 0),  # @ in a flag value
    ('BODY=$(cat /tmp/body.txt) && gh pr merge 5 --squash --match-head-commit aaaaaaa --body "$BODY"', pr(), 0),  # an earlier $( ) does not reach the merge
    ('gh pr comment 5 --body "Verified $(git rev-parse --short --squash --match-head-commit aaaaaaa); ready for gh pr merge"', None, 0),  # merge words in another command's message
    ('gh pr merge 5 >/tmp/merge.log --squash --match-head-commit aaaaaaa', pr(), 0),  # a spaced number before a redirect is the PR
    ('gh pr merge --squash --match-head-commit aaaaaaa 5 &>/dev/null', pr(), 0),  # &> after the PR number
    ("gh pr merge 5 --squash --match-head-commit aaaaaaa --body 'Fix `npm test` & docs'", pr(), 0),  # backticks and & in a single-quoted message
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body "cost 10$; see notes"', pr(), 0),  # $ and ; in a double-quoted message
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --subject "Fix \\"null\\" error"', pr(), 0),  # escaped quotes in a message
    # found by the Gemini round-4 review (2026-12-03)
    ('X=\\> gh pr merge 5 --admin', pr(), 2),  # escaped > before gh
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body "a > b" --admin --subject "c > d"', pr(), 2),  # > inside quotes does not swallow a flag
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --subject "feat: A -> B"', pr(), 0),  # -> in a message is fine
    ('gh pr &>/dev/null merge 5 --admin', pr(), 2),  # &> between pr and merge
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa &>/dev/null --admin', pr(), 2),  # &> before a flag
    ('2>/dev/null gh pr merge 5 --admin', pr(), 2),  # redirect before gh
    ('gh pr >"a b" merge 5 --admin', pr(), 2),  # quoted redirect target
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body ")" --admin', pr(), 2),  # quoted ) is message text
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body ";" --admin', pr(), 2),  # quoted ; is message text
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body a\\;b --admin', pr(), 2),  # escaped ; is message text
    ('echo `gh pr merge 5 --squash --match-head-commit aaaaaaa --admin`', pr(), 2),  # merge in backticks
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body "$(gh pr merge 6 --admin)"', pr(), 2),  # merge in $( ) inside a message
    ('gh pr merge 5 --squash --match-head-commit aaaaaaa --body="a;b"', pr(), 0),  # attached quoted value is one word
    ('/usr/bin/python3 hooks/owner-approve.py < x.json', None, 2),  # path-prefixed interpreter
    ('env python3 hooks/owner-approve.py < x.json', None, 2),  # wrapped interpreter
]


d = tempfile.mkdtemp()
os.makedirs(os.path.join(d, "model-guard"))
json.dump({"Other#" + "a" * 40: {"review": {"writer": ["codex"]}, "qa": {}}, "example-app#" + "a" * 40: {"review": {"by": "gemini", "writer": ["codex"]}, "qa": {"by": "codex"}}, "example-app#" + "c" * 40: {"review": {"waived": True}}, "example-app#" + "d" * 40: {"review": {"writer": ["codex"]}, "qa": {}, "owner": {}}, "example-app#" + "e" * 40: {"review": {"writer": ["codex"]}, "owner": {}}, "HeadRel#" + "a" * 40: {"review": {"writer": ["codex"]}, "qa": {}}, "HeadRel#" + "d" * 40: {"review": {"writer": ["codex"]}, "qa": {}, "owner": {}}}, open(os.path.join(d, "model-guard", "stage-records.json"), "w"))
fake = os.path.join(d, "gh")
open(fake, "w").write('#!/bin/sh\necho "$@" >> "$FAKE_LOG"\n[ "$1 $2" = "pr view" ] && { [ -n "$FAKE_PR" ] && cat "$FAKE_PR"; exit 0; }\n[ "$1 $2" = "run list" ] && { [ -n "$FAKE_RUNS" ] && cat "$FAKE_RUNS"; exit 0; }\nexit 1\n')
os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
failed = 0
for cmd, data, want in CASES:
    env = dict(TMPDIR=os.environ["TMPDIR"], PATH=d + os.pathsep + os.environ["PATH"], FAKE_LOG=os.path.join(d, "gh.log"), XDG_STATE_HOME=d, DEV_SKILLS_CONFIG=CFG, DEV_SKILLS_TEST_MODE="1")
    if data is not None:
        pj = os.path.join(d, "pr.json"); json.dump(data, open(pj, "w")); env["FAKE_PR"] = pj
    else: env.pop("FAKE_PR", None)
    p = subprocess.run([sys.executable, GUARD], input=json.dumps({"tool_input": {"command": cmd}}), capture_output=True, text=True, env=env)
    ok = p.returncode == want
    failed += not ok
    print(("PASS" if ok else "FAIL"), "expected", want, "got", p.returncode, "::", cmd[:55], "|", p.stderr.strip()[:60])
def one(cmd, runs=None, prj=None):  # run the hook once with a fake gh that records its arguments in gh.log
    log = os.path.join(d, "gh.log"); open(log, "w").close()
    env = dict(TMPDIR=os.environ["TMPDIR"], PATH=d + os.pathsep + os.environ["PATH"], FAKE_LOG=log, XDG_STATE_HOME=d, DEV_SKILLS_CONFIG=CFG, DEV_SKILLS_TEST_MODE="1")
    pj = os.path.join(d, "pr1.json"); json.dump(prj or pr(), open(pj, "w")); env["FAKE_PR"] = pj
    if runs is not None: rj = os.path.join(d, "runs.json"); json.dump(runs, open(rj, "w")); env["FAKE_RUNS"] = rj
    p = subprocess.run([sys.executable, GUARD], input=json.dumps({"tool_input": {"command": cmd}}), capture_output=True, text=True, env=env)
    return p.returncode, open(log).read()
rc, log = one("GH_REPO=green/repo GH_REPO=red/repo gh pr merge 5 --squash --match-head-commit aaaaaaa")   # the shell uses the last assignment
ok = rc == 0 and "-R red/repo" in log; failed += not ok; print(("PASS" if ok else "FAIL"), "last repo variable wins:", log.strip()[:60])
promote = 'gh workflow run "%s" -f main_commit=abcdef1 -f commit=abcdef1' % ASSEMBLE
rc, _ = one(promote, runs=[{"headSha": "abcdef1" + "0" * 33, "conclusion": "success"}]); ok = rc == 0; failed += not ok; print(("PASS" if ok else "FAIL"), "release with a passed gate: exit", rc)
rc, _ = one(promote, runs=[{"headSha": "abcdef1" + "0" * 33, "conclusion": "failure"}]); ok = rc == 2; failed += not ok; print(("PASS" if ok else "FAIL"), "release with a failed gate: exit", rc)
rc, _ = one(promote, runs=[]); ok = rc == 2; failed += not ok; print(("PASS" if ok else "FAIL"), "release with no gate run: exit", rc)
for bad in ({"tool_input": {"command": 123}}, {"tool_input": ["x"]}):  # odd input must never crash (exit 1 would let the command through)
    p = subprocess.run([sys.executable, GUARD], input=json.dumps(bad), capture_output=True, text=True)
    failed += p.returncode != 0
    print(("PASS" if p.returncode == 0 else "FAIL"), "odd input", bad, "exit", p.returncode)
rc, log = one("gh pr merge 2>/dev/null 5 --squash --match-head-commit aaaaaaa")
ok = rc == 0 and "pr view 5 " in log; failed += not ok; print("PASS" if ok else "FAIL", "fd redirect: PR 5 is the one read, not 2")
for cmd, want in (("gh pr merge https://github.com/o/r/pull/5 --squash --match-head-commit aaaaaaa", "pr view https://github.com/o/r/pull/5 "), ("gh pr merge -R https://github.com/o/r 5 --squash --match-head-commit aaaaaaa", "-R https://github.com/o/r ")):
    rc, log = one(cmd)
    ok = rc == 0 and want in log; failed += not ok; print("PASS" if ok else "FAIL", "URL read whole:", cmd[:50])
sys.exit(1 if failed else 0)
