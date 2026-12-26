#!/usr/bin/env python3
"""guard-merge
PLAIN GOAL: Prove checks, review and QA passed on the exact head before a merge; release PRs also need the owner's approval on that head.
BLOCKS WHEN: the PR cannot be identified, is closed or a draft, checks or stage records are missing, release approval is missing, merge style is wrong, --admin or --auto is used, or no PROD deploy gate pass.
IF BLOCKED: Name the PR, complete the gates on its exact SHA and use the right merge style; ask the owner for release approval after all gates are green.
Every merge must carry --match-head-commit <the checked head>, so a commit pushed after this check cannot be merged.
Per-repo rules live in reference/projects.json (matched on the repo name); any other repo gets the generic rule: every check green (at least one), review and QA recorded, no release PRs.
See hooks/README.md for the full guide.
"""
import json, os, re, shlex, subprocess, sys

MINIMAL = "--minimal" in sys.argv[1:]
DEFAULT_STAGES = ("review",) if MINIMAL else ("review", "qa")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import projects, lane, writer
RECORDS = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "model-guard", "stage-records.json")
OK = ("SUCCESS", "SKIPPED", "NEUTRAL")
START = r"(?:^|[;&|({!'\"\n`]|\$\(|(?:^|[;&|({\n])\s*(?:(?:then|do|else|if|elif|while|until)\b\s*)+)\s*(?:\w+=\S+\s+)*"  # a command position: start, after ; & | ( { ! $( a quote, then/do/else, or after VAR=x
WRAP = r"(?:(?:env|command|sudo|exec|time|timeout|nohup|nice|setsid|stdbuf)(?:[ \t]+(?!(?:[\w./~-]*/)?gh\b)[^\s;&|]+)*[ \t]+)*"  # wrappers (and their flags and values) before gh
REDIR = r"\d*(?:&>>?|>>?&?|<&?)[ \t]*(?:\"[^\"]*\"|'[^']*'|[^\s;&|]+)"  # 2>/dev/null, &>x, >&2, <in
GH = START + r"(?:" + REDIR + r"[ \t]+)*" + WRAP + r"(?P<gh>(?:[\w./~-]*/)?gh\b"  # gh, also as /usr/bin/gh

try:
    ti = json.load(sys.stdin).get("tool_input"); c = ti.get("command") if isinstance(ti, dict) else ""
    c = c if isinstance(c, str) else ""
except Exception: sys.exit(0)
c = c.replace("\\\n", " ")  # line continuation
# shortcut: catches an honest agent "helping" (feeding the approval hook a prompt, or writing an owner record), not a determined one; the owner's chat word is the real lock

def heredoc_spans(s):  # char ranges of heredoc bodies fed to a command that is not a shell: a script or note being written is data, not a command
    spans, off, lines, i = [], 0, s.split("\n"), 0
    while i < len(lines):
        line = lines[i]; off += len(line) + 1; i += 1
        h = re.search(r"(?<!<)<<-?\s*(['\"]?)(\w+)\1", line)
        if h and not re.search(r"\b(?:bash|sh|zsh|dash|eval|source)\b", line):
            start = off
            while i < len(lines) and lines[i].strip() != h.group(2): off += len(lines[i]) + 1; i += 1
            if h.group(1) or not re.search(r"\$\(|`", s[start:off]): spans.append((start, off))  # an unquoted delimiter lets the shell run $( ) and backticks in the body: not data
            if i < len(lines): off += len(lines[i]) + 1; i += 1  # the terminator line
    return spans
DATA = heredoc_spans(c)
RUN_OA = r"(?:^|[;&|(\n])\s*(?:\w+=(?:\"[^\"]*\"|'[^']*'|[^\s'\"])*\s+)*(?:(?:env|command|exec|nohup|sudo|time|nice)\s+)*(?:(?:\S*/)?(?:python3?[\d.]*|bash|sh)(?:\s+-(?![mc]\b)[A-Za-z]+(?:\s+[^-\s]\S*)??)*\s+)?\S*owner-approve\.py\b"
if any(not any(a <= x.start() < b for a, b in DATA) for x in re.finditer(RUN_OA, c)) or re.search(r"""\bwriter_approve\s*\(\s*["'][\w.-]+[/"']""", c) or re.search(r"""\bput\s*\([^)]*["']owner["']""", c):
    sys.stderr.write("guard-merge: owner approval is recorded only from the owner's own chat message; stage records are written only by stage-record.py.\n"); sys.exit(2)

def block(m): sys.stderr.write("guard-merge: " + m + "\n"); sys.exit(2)

def gh(*a):
    r = subprocess.run(["gh", *a], capture_output=True, text=True, timeout=60)
    if r.returncode: raise RuntimeError(r.stderr.strip()[:120])
    return r.stdout

def strip_comment(s):  # cut at an unquoted # that starts a word (like the shell); a # inside a word or a quote stays
    q = None
    for i, ch in enumerate(s):
        if q: q = None if ch == q else q
        elif ch in "'\"": q = ch
        elif ch == "#" and (i == 0 or s[i - 1].isspace()): return s[:i]
    return s

def lex(s):  # shell-like split that also separates ( ) < > ; so --admin)  or  --admin>/dev/null  is still the flag
    x = shlex.shlex(strip_comment(s), posix=True, punctuation_chars=True); x.commenters = ""
    return list(x)

def command_at(i):  # (words, text) of the shell command starting at c[i]: it ends at an unquoted ; & | newline ) or #, redirects are dropped
    out, q, j = [], None, i
    while j < len(c):
        ch = c[j]
        if q == "'":
            if ch == "'": q = None
        elif ch == "\\": out.append(c[j:j + 2]); j += 2; continue
        elif ch == "`" or c.startswith("$(", j): raise ValueError("$( or backtick")  # shortcut: refused, not parsed; a message goes in --body "..." or --body-file
        elif q == '"':
            if ch == '"': q = None
        elif ch in "'\"": q = ch
        elif ch in ";|\n)" or (ch == "#" and (j == i or c[j - 1].isspace())) or (ch == "&" and not c.startswith("&>", j) and c[j - 1] not in "<>"): break
        elif ch in "<>" or c.startswith("&>", j):  # a redirect: drop it, and the fd number glued before it (2>), never a spaced number (5 >x)
            k = len(out)
            while k and out[k - 1].isdigit(): k -= 1
            if k < len(out) and (k == 0 or out[k - 1].isspace()): del out[k:]
            j += 1
            while j < len(c) and c[j] in "<>&": j += 1
            while j < len(c) and c[j] in " \t": j += 1
            tq = None
            while j < len(c) and (tq or not (c[j].isspace() or c[j] in ";|&)<>")):
                if tq != "'" and (c[j] == "`" or c.startswith("$(", j)): raise ValueError("$( or backtick")
                if c[j] == "\\" and tq != "'": j += 2; continue
                tq = (None if c[j] == tq else tq) if tq else (c[j] if c[j] in "'\"" else None)
                j += 1
            if tq: raise ValueError("open quote")
            out.append(" "); continue
        out.append(ch); j += 1
    if q: raise ValueError("open quote")
    text = "".join(out)
    return shlex.split(text), text

def has(flags, long, short): return any(re.fullmatch("--" + long + "(=.*)?", t) for t in flags) or any(re.fullmatch(r"-[a-zA-Z]+", t) and short in t[1:] for t in flags)

# A merge through the API skips every check below, so refuse it (REST and GraphQL). The target may sit after a ; or newline inside quotes, so look at the whole text.
if re.search(GH + r"[^\n;&|]*?\bapi\b)", c) and re.search(r"pulls/[^\s/]+/merge|mergePullRequest|enablePullRequestAutoMerge", c): block("do not merge through `gh api`; use `gh pr merge <number>` so the checks run.")

def check_merge(m):
    if any(a <= m.start("gh") < b for a, b in DATA):  # merge text inside a heredoc body is data: only the never-allowed flags still apply
        if re.search(r"--(?:admin|auto)\b", m.group("gh")): block("--admin/--auto are never used.")
        return None
    try: toks, text = command_at(m.start("gh"))
    except ValueError as e: block("cannot read the merge command (%s); write it plainly: `gh pr merge <number> --squash --match-head-commit <sha>`, a message as --body \"...\" or --body-file." % e)

    try: mi = toks.index("merge", toks.index("pr"))
    except ValueError: block("cannot parse the merge command; write it as `gh pr merge <number> --squash|--merge`.")
    repo, ref, i = None, None, 1
    prefix = c[m.start():m.start("gh")]
    g = re.findall(r"\bGH_REPO=(\S+)", prefix)
    if g: repo = g[-1].strip("'\"")  # the shell uses the last assignment
    elif "GH_REPO=" in c: block("do not set GH_REPO outside the merge command; pass -R owner/repo.")
    flags = []
    mh = ""  # --match-head-commit: read in this loop so a message value is skipped and the last flag wins, as gh does
    while i < len(toks):
        t = toks[i]
        if t.startswith("-"): flags.append(t)
        if t in ("-R", "--repo") and i + 1 < len(toks): repo = toks[i + 1]; i += 2; continue
        if t == "--match-head-commit" and i + 1 < len(toks): mh = toks[i + 1]; i += 2; continue
        if t.startswith("--match-head-commit="): mh = t.split("=", 1)[1]
        elif t.startswith("--repo="): repo = t[7:]
        elif t.startswith("-R") and len(t) > 2: repo = t[2:]
        elif t in ("-b", "--body", "-F", "--body-file", "-t", "--subject", "-A", "--author-email") and i + 1 < len(toks): i += 2; continue
        elif i > mi and not t.startswith("-") and not re.fullmatch(r"[();<>|&]+", t) and ref is None: ref = t
        i += 1
    if any(re.fullmatch(r"--(admin|auto)(=.*)?", t) for t in flags): block("--admin/--auto are never used.")
    if ref is None: block("name the PR number: `gh pr merge <number> --squash|--merge`.")
    if repo == "" or re.search(r"[$`*?]", ref + (repo or "")) or re.search(r"(?:^|\s)(?:--repo=|-R\s*)?[\w/.-]+[$`]", re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "", text)): block("write the PR number literally, for example `gh pr merge 203 --squash --match-head-commit <full sha>`; this check reads the command text, not shell variables.")
    if re.search(r"(?:^|[;&|(\n]\s*)(?:cd|pushd|popd)\b", c[:m.start()]): block("do not `cd` before a merge (the check would read another repo); run it in place or pass -R owner/repo.")
    view = ["pr", "view", ref] + (["-R", repo] if repo else []) + ["--json", "headRefOid,isDraft,baseRefName,headRefName,state,statusCheckRollup,url,additions,deletions"]
    try:
        d = json.loads(gh(*view))
        for k in ("url", "state", "isDraft", "baseRefName", "headRefName", "headRefOid"): d[k]
        if not all(isinstance(d[k], str) and d[k] for k in ("url", "state", "baseRefName", "headRefName", "headRefOid")): raise ValueError("a PR field is empty")  # an empty head name must not read as "not a release"
    except Exception as e: block("cannot read PR %s (%s)" % (ref, e))
    n = d["url"].rstrip("/").split("/")[-1]
    try: policy = projects.load()
    except ValueError as e: block("project policy file unreadable (%s); failing closed: no merge until reference/projects.json is fixed in dev-skills." % e)
    pol = policy.get(d["url"].rstrip("/").split("/")[-3], {})
    if d["state"] != "OPEN": block("PR #%s is %s." % (n, d["state"]))
    if d["isDraft"]: block("PR #%s is a draft." % n)
    if len(mh) < 7 or not d["headRefOid"].startswith(mh.lower()): block("PR #%s: add --match-head-commit %s (the head this check reads), so a commit pushed after the check cannot be merged." % (n, d["headRefOid"]))
    st = {}
    for x in d["statusCheckRollup"] or []:  # CheckRun has "conclusion", a legacy status has "state"; empty = still running
        k, v = x.get("name") or x.get("context"), x.get("conclusion") or x.get("state") or "PENDING"
        if st.get(k, "SUCCESS") in OK: st[k] = v  # same name twice: a failing or pending run is never overwritten by a green one
    if not st: block("PR #%s head %s has no checks at all; wait for CI." % (n, d["headRefOid"][:7]))
    miss = [k for k in pol.get("required", ()) if st.get(k) != "SUCCESS"]
    if miss: block("head %s: required checks not green: %s. State the exact SHA and wait for green." % (d["headRefOid"][:7], miss))
    bad = {k: v for k, v in st.items() if v not in OK}
    if bad: block("head %s: checks failing or pending: %s" % (d["headRefOid"][:7], bad))
    rel = projects.is_release(pol, d["baseRefName"], d["headRefName"])
    if MINIMAL and rel: block("minimal cannot record owner approval, so release PR #%s is refused; the owner merges it themselves in their own terminal (or install a bigger profile)." % n)
    if "release_base" in pol:  # example-app: release to main = merge commit, feature = squash, never rebase (a project with release_head merges everything with a merge commit: only squash of a release PR is refused)
        squash, merge = has(flags, "squash", "s"), has(flags, "merge", "m")  # also bundled short flags such as -ds
        if has(flags, "rebase", "r"): block("rebase merges are not used; use --merge (a merge commit), or --squash for a feature PR where the project policy has no release_head.")
        if rel and squash: block("release PR (base %s): use --merge (merge commit), never squash." % pol["release_base"])
        if not rel and merge and "release_head" not in pol: block("feature PR: use --squash.")
    try: have = json.load(open(RECORDS)).get(d["url"].rstrip("/").split("/")[-3] + "#" + d["headRefOid"], {})
    except Exception: have = {}
    if not isinstance(have, dict): have = {}
    stages = pol.get("stages", DEFAULT_STAGES)
    if "qa" in stages:  # docs lane: computed here from the PR's live file list, never read from a record; any doubt keeps qa required
        u = d["url"].rstrip("/").split("/")
        if lane.pr_is_docs(u[-4] + "/" + u[-3], n, d["headRefOid"], pol.get("docs_lane")): stages = tuple(s for s in stages if s != "qa")
    lack = [s for s in stages if not isinstance(have.get(s), dict)]
    if lack:
        waive = "" if MINIMAL else " (owner waiver: ... waive)"
        block("head %s: no %s record for this exact commit. Run the stage, then: python3 %s/stage-record.py record <stage> %s --sha %s ...%s. Check with: python3 %s/stage-record.py status %s" % (d["headRefOid"][:7], " or ".join(lack), HERE, n, d["headRefOid"], waive, HERE, n))
    if "review" in stages:
        if MINIMAL and isinstance(have.get("review"), dict) and have["review"].get("waived"): block("minimal cannot record owner approval, so a waived review is refused; the owner merges it themselves in their own terminal (or install a bigger profile).")
        if not MINIMAL:
            err = writer.merge_check(d, have.get("review"), pol)
            if err: block(err)
    if rel and not isinstance(have.get("owner"), dict): block('release PR #%s head %s: no owner approval for this exact commit. Run stage-record.py ask %s --sha <head>, report every gate green; the owner replies "approve release #%s" in chat.' % (n, d["headRefOid"][:7], n, n))
    return "PR #%s head %s: checks green, %s recorded; %s" % (n, d["headRefOid"][:7], " and ".join(stages).replace("qa", "QA"), "owner approved this head." if rel else "development merge is the manager's call.")

merges = list(re.finditer(GH + r"[ \t]+(?:(?:-\S+[ \t]+(?:[^\s;&|-]\S*[ \t]+)?)|" + REDIR + r"[ \t]+)*pr(?:[ \t]+(?:-\S+(?:[ \t]+[^\s;&|-]\S*)?|" + REDIR + r"))*[ \t]+merge(?=\s|$)[^\n;&|]*)", c))  # merge must be the pr subcommand
if merges:
    try: done = [check_merge(m) for m in merges]  # every merge in the command is checked, not only the first
    except SystemExit: raise
    except Exception as e: block("internal error while checking the merge (%s); failing closed." % type(e).__name__)
    done = [x for x in done if x]
    for item in done: sys.stderr.write("guard-merge: OK %s\n" % item)  # a Promote PROD later in the same command is still checked

if re.search(GH + r"[^\n;&|]*?\bworkflow\s+run\b[^\n]*(Promote\s+PROD|promote-prod))", c, re.I):
    mc = re.search(r"main_commit=([0-9a-f]{7,40})", c)
    cm = re.search(r"(?<![A-Za-z_])commit=([0-9a-f]{7,40})", c)  # not the tail of main_commit=
    if not (mc and cm): block("Promote PROD needs both commit= and main_commit=.")
    try: runs = json.loads(gh("run", "list", "--workflow", "PROD deploy gate", "--limit", "10", "--json", "headSha,conclusion"))
    except Exception: block("cannot read PROD deploy gate runs.")
    if not any(r["headSha"].startswith(mc.group(1)[:7]) and r["conclusion"] == "success" for r in runs): block("no successful PROD deploy gate run for main commit " + mc.group(1)[:7])
sys.exit(0)
