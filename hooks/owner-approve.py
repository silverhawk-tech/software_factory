#!/usr/bin/env python3
"""owner-approve
PLAIN GOAL: Record the owner's release approval for the PR's current head.
BLOCKS WHEN: never; this hook trusts that UserPromptSubmit carries the human's prompt.
IF BLOCKED: Check the PR and try the owner's chat approval again.
"""
import importlib.util, json, os, re, subprocess, sys, time, tempfile

try:
    event = json.load(sys.stdin); cwd = event.get("cwd") or None
    dialog = event.get("tool_name") == "AskUserQuestion"  # PostToolUse: the owner answered a pop-up dialog (works over Remote Control)
    prompt = "" if dialog else event["prompt"]
    if not isinstance(prompt, str) or not isinstance(cwd, (str, type(None))): sys.exit(0)
except Exception: sys.exit(0)

if not dialog and re.search(r"(?:^|[\r\n])\[inbox [A-Za-z0-9-]{1,64}\]", prompt): sys.exit(0)

def writer_approve(repo, branch):
    import writer
    path = os.path.join(writer.STATE, "writer-ok.json")
    os.makedirs(writer.STATE, exist_ok=True)
    try: data = json.load(open(path))
    except (OSError, ValueError): data = {}
    if not isinstance(data, dict): data = {}
    data[repo.split("/")[-1] + "#" + branch] = {"by": "owner", "time": time.time()}
    fd, tmp = tempfile.mkstemp(dir=writer.STATE)
    try:
        with os.fdopen(fd, "w") as f: json.dump(data, f)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print("owner-approve: recorded Claude code approval for %s %s." % (repo, branch))

m = re.fullmatch(r"approve claude code ([\w.-]+(?:/[\w.-]+)?) ([\w./-]+)", prompt.strip(), re.I)
if m:
    try: writer_approve(*m.groups())
    except Exception as e: print("owner-approve: could not record Claude code approval (%s)." % type(e).__name__)

# the approval must open a line ("do not approve release #5" is no approval); it approves the head the manager asked about
# (stage-record ask), or the SHA the owner typed; a head pushed after the question is never approved; the "#" is optional
text = re.sub(r"[`\"'*]", "", prompt)  # a pasted reply may keep its backticks, quotes or bold; a quoted line (>) is someone else's words
spec = importlib.util.spec_from_file_location("stage_record", os.path.join(os.path.dirname(os.path.abspath(__file__)), "stage-record.py"))
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
found = False
for m in re.finditer(r"^\s*approve\s+release\s+(?:pr\s+)?(?:([\w.-]+/[\w.-]+)\s*)?#?(\d+)\b(?:\s+(?:at\s+)?([0-9a-f]{7,40}))?[.!]?[ \t]*$", text, re.I | re.M):
    repo, n, seen = m.groups(); found = True
    try:
        cmd = ["gh", "pr", "view", n] + (["-R", repo] if repo else []) + ["--json", "headRefOid,url,baseRefName,state,isDraft"]
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=60)
        if r.returncode: raise ValueError("gh failed")
        d = json.loads(r.stdout)
        if d["state"] != "OPEN" or d.get("isDraft"): raise ValueError("PR is not open, or is a draft")
        name = d["url"].rstrip("/").split("/")[-3]; sha = d["headRefOid"]
        if not name or not isinstance(sha, str) or not sha: raise ValueError("invalid PR data")
        if seen and not sha.startswith(seen.lower()): raise ValueError("head is now %s, not %s; nothing approved" % (sha[:7], seen))  # the owner approves what they were shown
        asked = module.load().get(module.key(d), {}).get("asked")
        if not seen and not (isinstance(asked, dict) and str(asked.get("pr")) == n): raise ValueError("head %s was not the one you were asked about (new commit?); nothing approved, the manager must re-check and ask again" % sha[:7])
        module.put(d, "owner", {"by": "owner", "prompt": prompt[:200]})
        print("owner-approve: recorded the owner's release approval for %s PR #%s at head %s." % (name, n, sha[:7]))
    except Exception as e: print("owner-approve: could not record approval for #%s (%s)." % (n, str(e)[:160] or type(e).__name__))

# a plain reply ("approved", "yes", "go ahead") to the release question approves too (owner, 2026-12-04), only when the whole
# prompt is one of these replies, the manager ran "ask" in the last day, the question the turn ended on is exactly
# "Approve release #<n>?" (optionally "to <branch>", "at <sha>", ", yes or not now"), exactly one ask fits, and the head is unchanged
APPROVE = "Approve"  # the one dialog option label that approves
YES = re.compile(r"^\s*(approved?|yes(,?\s+approved?)?|yep|go\s+ahead|merge(\s+it)?|ship\s+it|ok(ay)?|lgtm)\s*[.!]?\s*$", re.I)

def question(path):  # the question the turn ended on: the last paragraph of the closing text, else the latest wrap-up "ask"
    with open(path, "rb") as f:
        f.seek(0, 2); f.seek(max(0, f.tell() - 2000000)); lines = f.read().decode("utf-8", "replace").splitlines()  # a cut first line fails to parse
    closing = None
    for line in reversed(lines):
        try: r = json.loads(line)
        except ValueError: continue
        if not isinstance(r, dict) or r.get("isSidechain") or r.get("isApiErrorMessage"): continue
        c = (r.get("message") or {}).get("content")
        if r.get("type") == "user" and (isinstance(c, str) or (isinstance(c, list) and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c))): break
        if r.get("type") != "assistant" or not isinstance(c, list): continue
        for b in reversed(c):
            if not isinstance(b, dict): continue
            if b.get("type") == "tool_use":  # words before the latest tool call were not the question
                i = b.get("input") if isinstance(b.get("input"), dict) else {}
                if closing is not None: return closing  # closing text after the box replaces its ask
                return str(i.get("ask", "")) if str(b.get("name", "")).endswith("wrap_up") else ""
            if b.get("type") == "text" and closing is None:
                closing = ([p for p in re.split(r"\n\s*\n", b.get("text", "")) if p.strip()] or [""])[-1]
    return closing or ""

def names(n, q):  # the whole last paragraph is the release ask, so "Do not\napprove release #n?" or "#n after X?" is none
    # at column 0 with at most bold around it: a list item, its continuation or a code block is not the question
    return re.match(r"^(?P<b>\*\*)?approve\s+release\s+(?:pr\s+)?#?%s(?:\s+(?:to|into)\s+(?P<base>[\w./-]+))?(?:\s+(?:at\s+)?(?P<sha>[0-9a-f]{7,40}))?(?:[ \t]*[,—–-][ \t]*yes\s+or\s+(?:no|not(?:\s+now)?))?[ \t]*\?(?(b)\*\*)\s*$" % re.escape(n), q, re.I)

def settle(q, how, note):  # q is the release question, "how" what the owner did, "note" what is stored
    asks = [(k, v["asked"]) for k, v in module.load().items() if isinstance(v, dict) and isinstance(v.get("asked"), dict) and not isinstance(v.get("owner"), dict)
            and time.time() - v["asked"].get("time", 0) < 86400 and names(str(v["asked"].get("pr")), q)]
    if len(asks) > 1: print('owner-approve: your %s fits more than one release question; reply "approve release #<n>".' % how)
    elif not asks and dialog: print("owner-approve: no fresh release question was asked for that PR; nothing approved.")
    elif asks:
        k, a = asks[0]; n = str(a["pr"])
        r = subprocess.run(["gh", "pr", "view", n, "--json", "headRefOid,url,baseRefName,state,isDraft"], cwd=cwd, capture_output=True, text=True, timeout=60)
        if r.returncode: raise ValueError("gh failed")
        d = json.loads(r.stdout)
        if d["state"] != "OPEN" or d.get("isDraft"): raise ValueError("PR is not open, or is a draft")
        if module.key(d) != k: raise ValueError("head is now %s, not the one you were asked about; nothing approved, the manager must re-check and ask again" % d["headRefOid"][:7])
        m = names(n, q)  # the sha and base the question named must be the PR's
        if (m["sha"] and not d["headRefOid"].startswith(m["sha"].lower())) or (m["base"] and m["base"] != d["baseRefName"]): raise ValueError("the question named another head or base; nothing approved")
        module.put(d, "owner", {"by": "owner", "prompt": note[:200]})
        print("owner-approve: recorded your %s as the release approval for PR #%s at head %s." % (how, n, d["headRefOid"][:7]))

if dialog:  # the owner picked exactly "Approve", an offered option (free text under "Other" is never an approval), on "Approve release #<n>?"
    try:
        resp = event.get("tool_response") if isinstance(event.get("tool_response"), dict) else {}
        ans = resp.get("answers") if isinstance(resp.get("answers"), dict) else {}
        qs = resp.get("questions") if isinstance(resp.get("questions"), list) else []
        # exactly one question, single choice, "Approve" next to at least one other option: another answer in the same dialog may qualify it
        if len(ans) == 1 and len(qs) == 1 and isinstance(qs[0], dict) and not qs[0].get("multiSelect"):
            (q, a), = ans.items(); x = qs[0]
            offered = [o.get("label") for o in x.get("options") or [] if isinstance(o, dict)] if isinstance(x.get("options"), list) else []
            match = re.fullmatch(r"Approve Claude code on ([\w.-]+(?:/[\w.-]+)?) ([\w./-]+)\?", q) if isinstance(q, str) else None
            if match and x.get("question") == q and a == APPROVE and APPROVE in offered and len(set(offered)) > 1: writer_approve(*match.groups())
            if isinstance(q, str) and x.get("question") == q and a == APPROVE and APPROVE in offered and len(set(offered)) > 1 and re.match(r"^\**approve\s+release\b", q.lstrip("\r\n"), re.I):
                settle(q.lstrip("\r\n"), "dialog answer", "dialog: " + q)
    except Exception as e: print("owner-approve: could not record your dialog answer as an approval (%s)." % (str(e)[:160] or type(e).__name__))

if not found and YES.match(text):
    try:
        tp = event.get("transcript_path"); settle(question(tp).lstrip("\r\n") if isinstance(tp, str) and os.path.isfile(tp) else "", "reply", prompt)
    except Exception as e: print("owner-approve: could not record your reply as an approval (%s)." % (str(e)[:160] or type(e).__name__))
