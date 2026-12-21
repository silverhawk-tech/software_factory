# Case: small change to the model guard

Owner request: "The model-guard for `ai-delegator delegate` must not be fooled by a quoted `;` in the task text hiding a later `--model`, and must treat each `ai-delegator delegate` call as running to the next one. Comments are not shell comments inside the task. Only `--model` (and `--model=`) is a model flag: the CLI has no `-m`."

Current code, `skills/delegation/model-guard.py` (the part that reads `ai-delegator delegate` calls; a Claude PreToolUse hook that blocks a delegation with an unpinned or ask-first model):

```python
if re.search(r"ai-delegator\s+delegate\b",c):
    import shlex
    try:
        lx=shlex.shlex(c.replace("\\\n"," ").replace("\n"," ; "),posix=True,punctuation_chars=True); lx.whitespace_split=True; toks=list(lx)
    except ValueError: block("ai-delegator delegate: cannot parse the command quoting; simplify it.")
    for i,t in enumerate(toks):
        if t!="delegate" or i==0 or toks[i-1]!="ai-delegator": continue
        seg=[]
        for u in toks[i+1:]:
            if u in (";","&&","||","|","&"): break
            seg.append(u)
        prov=next((u for u in seg if u in ("codex","agy","claude")),None)
        if not prov: continue
        ms=[seg[j+1] for j,u in enumerate(seg[:-1]) if u in ("--model","-m")]+[u.split("=",1)[1] for u in seg if u.startswith("--model=")]
        calls.extend((prov,m) for m in ms or [None])
```

Tests live in `hooks/test_model_guard.py` as `(command, expected_exit, message_fragment)` rows; existing rows use `-m` for agy in two places. Blocked means exit 2.

Your task: do what the `to-spec` skill says to do for this request, up to but not including publishing: produce the spec (or whatever the skill allows for this change) and, if the skill calls for them, the tickets. Also state which stages and gates this change goes through before merge. Do not edit any file.
