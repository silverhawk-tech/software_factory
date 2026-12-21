You are the cross-provider reviewer for Feature "delegate via the ai-delegator CLI: model-guard checks `ai-delegator delegate` calls" (writer: Claude; you are Codex). Review the local diff below, as the review skill says. Review only what is shown; you cannot run commands.

Purpose of the change: `skills/delegation/model-guard.py` is a PreToolUse hook that blocks any Bash call to another AI (`codex exec`, `agy -p`, `claude -p`) unless the call names an explicit model that is pinned in pins.json and not banned or owner-ask-first. This change adds `ai-delegator delegate <provider>` to the calls it checks. Per `skills/delegation/SKILL.md` line 12 every delegate CLI call runs under a `timeout` (for example `timeout 25m ai-delegator delegate codex --model gpt-6.1-terra ...`). The owner relies on this guard to keep ask-first and banned models from being used by accident. No spec ticket exists ("no spec available"); no repo standards file applies.

Commit list: dff66b9 Delegate via ai-delegator CLI: model-guard, skill text, band row (v1.0.18)

Diff of skills/delegation/model-guard.py (new-file line numbers shown as `N|`; `+` marks an added or changed line, a space marks unchanged context; line 21 gained `|ai-delegator\s+delegate\s+(?:codex|agy|claude)\b` in the alternation, lines 29 and 30 are the new provider mapping):
```
  14| try: ev=json.load(sys.stdin)
  15| except Exception: sys.exit(0)
  16| tool=ev.get("tool_name",""); ti=ev.get("tool_input",{}) or {}
  17| calls=[]  # (provider, model)
  18| if tool=="Bash":
  19|     c=ti.get("command","")
  20|     if re.search(r"(^|[;&|(\s])check-models\.sh",c) or re.search(r"\bagy\s+models\b",c): sys.exit(0)
+ 21|     for m in re.finditer(r"(?:^|[;&|(\n])\s*(?:nohup\s+|doppler\s+run[^;&|]*--\s+)?(codex\s+exec|agy\s+(?:--print|-p)\b|claude\s+-p\b|ai-delegator\s+delegate\s+(?:codex|agy|claude)\b)([^;&|\n]*(?:\\\n[^;&|\n]*)*)",c):
  22|         kind,rest=m.group(1),m.group(2)
  23|         if kind.startswith("agy") and re.match(r"\s*(\"?/|'?/)",rest) : continue  # slash command such as /usage
  24|         seg=c[m.start():m.start()+6000]
  25|         # codex exec reads stdin when it is open and waits forever in a background run (LW-273 retro: 11 h, no output)
  26|         if kind.startswith("codex") and not re.search(r"<",re.split(r"&&|;|\|",re.sub(r"\"[^\"]*\"|'[^']*'"," ",seg.lstrip(";&|(\n ").replace("\\\n"," ").split("\n",1)[0]))[0]) and c[m.start()]!="|":
  27|             block("codex exec: close stdin, add `</dev/null` to the command (an open stdin makes it wait for input forever).")
  28|         mm=re.search(r"(?:--model|-m)[ =]+([A-Za-z0-9._-]+)",seg)
+ 29|         prov=kind.split()[-1] if kind.startswith("ai-delegator") else "codex" if kind.startswith("codex") else "agy" if kind.startswith("agy") else "claude"
+ 30|         calls.append((prov, mm.group(1) if mm else None))
  31| elif tool.startswith("mcp__ai-delegator__delegate_"):
  32|     prov=tool.rsplit("_",1)[-1]; calls.append((prov,ti.get("model")))
  33| if not calls: sys.exit(0)
  34| try: st=json.load(open(state))
  35| except Exception: block("no model check on record. Run: ~/dev-skills/skills/delegation/check-models.sh (lists live models, compares with pins.json), tell the owner about anything new, then retry.")
  36| age=(time.time()-st.get("time",0))/3600
  37| if age>pins.get("stamp_max_age_hours",12): block(f"model check is {age:.0f} h old (max {pins['stamp_max_age_hours']}). Run check-models.sh first.")
  38| if st.get("new"): block("new models not yet reported to the owner: "+", ".join(st["new"])+". Research them, add to models.md as NOT ADOPTED, tell the owner, then check-models.sh --ack <id>.")
  39| for prov,model in calls:
  40|     if not model: block(f"{prov}: pass an explicit model (see pins.json allowed).")
  41|     if model in pins["banned"]: block(f"{model} is BANNED or retired. Allowed for {prov}: {pins['allowed'].get(prov)}")
  42|     if model in pins["ask_owner_first"]: block(f"{model} needs the owner's explicit yes first.")
  43|     if model not in pins["allowed"].get(prov,[]): block(f"{model} is not a pinned {prov} model. Allowed: {pins['allowed'].get(prov)}")
  44| sys.exit(0)
```

Diff of hooks/test_model_guard.py (added cases; each tuple is command, expected exit code, expected stderr text):
```
+    ('ai-delegator delegate codex --model gpt-6.1-terra --out /tmp/o "t"', 0, ""),
+    ('ai-delegator delegate agy -m gemini-4-hydrogen-medium --out /tmp/o "t"', 0, ""),
+    ('ai-delegator delegate codex --out /tmp/o "t"', 2, "explicit model"),
+    ('ai-delegator delegate codex --model gpt-6.1-sol --out /tmp/o "t"', 2, "owner"),
+    ('ai-delegator delegate agy -m not-a-model --out /tmp/o "t"', 2, "not a pinned agy model"),
+    ('ai-delegator models codex --cwd /x', 0, ""),
+    ('ai-delegator status codex --cwd /x', 0, ""),
```
The test runner feeds each command to the hook and compares the exit code and stderr. pins.json: gpt-6.1-terra and gpt-6-luna are allowed for codex; gpt-6.1-sol is ask-owner-first.

Other files in the diff (version bumps, template text) need no review.
