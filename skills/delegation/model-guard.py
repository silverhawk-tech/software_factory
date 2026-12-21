#!/usr/bin/env python3
"""model-guard
PLAIN GOAL: Make sure every call to another AI uses an approved model chosen after checking the live model list.
BLOCKS WHEN: The model check is stale (12 h) or reports a new unreported model; no model named; model banned, retired, not pinned, ask-owner-first or an older version than the mid-level family's `current`.
IF BLOCKED: Run check-models.sh, tell the owner about anything new, use a pinned model from pins.json.
See hooks/README.md for the full guide.
"""
import json,os,re,sys,time
here=os.path.dirname(os.path.abspath(__file__))
_pins_path=os.path.join(here,"pins.json")
_cfg_models=None
try:
    sys.path.insert(0,os.path.abspath(os.path.join(here,"..","..","hooks")))
    import dsconfig
    _cfg_models=dsconfig.path("models")
except ImportError:
    _cfg_models=None
pins=None
if _cfg_models:
    try:
        with open(_cfg_models,encoding="utf-8") as _f:
            _cand=json.load(_f)
        if isinstance(_cand,dict) and isinstance(_cand.get("allowed"),dict) and all(isinstance(v,list) for v in _cand["allowed"].values()) and all(isinstance(_cand.get(k),list) for k in ("banned","ask_owner_first")):
            pins=_cand
    except Exception:
        pins=None
if pins is None:
    with open(_pins_path,encoding="utf-8") as _f:
        pins=json.load(_f)
state=os.path.join(os.environ.get("XDG_STATE_HOME",os.path.expanduser("~/.local/state")),"model-guard","stamp.json")
def block(msg):
    sys.stderr.write("model-guard: "+msg+"\n"); sys.exit(2)
try: ev=json.load(sys.stdin)
except Exception: sys.exit(0)
tool=ev.get("tool_name",""); ti=ev.get("tool_input",{}) or {}
calls=[]  # (provider, model)
if tool=="Bash":
    c=ti.get("command","")
    for m in re.finditer(r"(?:^|[;&|(\n])\s*(?:nohup\s+|doppler\s+run[^;&|]*--\s+|timeout\s+(?:-\S+\s+)*\d+[smhd]?\s+)?(codex\s+exec|agy\s+(?:--print|-p)\b|claude\s+-p\b)([^;&|\n]*(?:\\\n[^;&|\n]*)*)",c):
        kind,rest=m.group(1),m.group(2)
        if kind.startswith("agy") and re.match(r"\s*(\"?/|'?/)",rest) : continue  # slash command such as /usage
        seg=c[m.start():m.start()+6000]
        # codex exec reads stdin when it is open and waits forever in a background run (LW-273 retro: 11 h, no output)
        if kind.startswith("codex") and not re.search(r"<",re.split(r"&&|;|\|",re.sub(r"\"[^\"]*\"|'[^']*'"," ",seg.lstrip(";&|(\n ").replace("\\\n"," ").split("\n",1)[0]))[0]) and c[m.start()]!="|":
            block("codex exec: close stdin, add `</dev/null` to the command (an open stdin makes it wait for input forever).")
        ms=re.findall(r"(?:--model|-m)[ =]+([A-Za-z0-9._-]+)",rest) or re.findall(r"(?:--model|-m)[ =]+([A-Za-z0-9._-]+)",seg)[:1]  # every flag: the CLI uses the last one
        prov="codex" if kind.startswith("codex") else "agy" if kind.startswith("agy") else "claude"
        calls.extend((prov, m) for m in ms or [None])
    if re.search(r"ai-delegator\s+delegate\b",c):
        # shlex tokens: quoted task text is not a flag, options may precede the provider, every --model counts (the CLI uses the last).
        # A call runs to the next `ai-delegator delegate`, so a quoted ";" cannot hide a later flag. shortcut: the CLI has no -m, so only --model is read; the older codex/agy/claude regex path above still stops at ; & | inside quotes.
        import shlex
        try:
            lx=shlex.shlex(c.replace("\\\n"," "),posix=True); lx.whitespace_split=True; lx.commenters=""; toks=list(lx)
        except ValueError: block("ai-delegator delegate: cannot parse the command quoting; simplify it.")
        at=[i for i,t in enumerate(toks) if t=="delegate" and i and toks[i-1]=="ai-delegator"]
        for n,i in enumerate(at):
            seg=toks[i+1:at[n+1]-1 if n+1<len(at) else None]
            prov=next((u for u in seg if u in ("codex","agy","claude")),None)
            if not prov: continue
            ms=[seg[j+1] for j,u in enumerate(seg[:-1]) if u=="--model"]+[u.split("=",1)[1] for u in seg if u.startswith("--model=")]
            calls.extend((prov,m) for m in ms or [None])
elif tool.startswith("mcp__ai-delegator__delegate_"):
    prov=tool.rsplit("_",1)[-1]; calls.append((prov,ti.get("model")))
if not calls: sys.exit(0)
try: st=json.load(open(state))
except Exception: block("no model check on record. Run: %s (lists live models, compares with pins.json), tell the owner about anything new, then retry." % os.path.join(here,"check-models.sh"))
age=(time.time()-st.get("time",0))/3600
if age>pins.get("stamp_max_age_hours",12): block(f"model check is {age:.0f} h old (max {pins['stamp_max_age_hours']}). Run check-models.sh first.")
if st.get("new"): block("new models not yet reported to the owner: "+", ".join(st["new"])+". Research them, add to models.md as NOT ADOPTED, tell the owner, then check-models.sh --ack <id>.")
def current_for(model):  # mid-level family with a `current`: an older version is refused (issue 142); no families/current = no-op
    try:
        for f in (pins.get("families") or {}).values():
            cur=f.get("current")
            if f.get("tier")!="mid" or not cur: continue
            a,b=re.fullmatch(f["match"],model),re.fullmatch(f["match"],cur)
            if a and b and tuple(map(int,re.split(r"[.-]",a.group("v"))))<tuple(map(int,re.split(r"[.-]",b.group("v")))): return cur
    except Exception: return None
for prov,model in calls:
    if not model: block(f"{prov}: pass an explicit model (see pins.json allowed).")
    if model in pins["banned"]: block(f"{model} is BANNED or retired. Allowed for {prov}: {pins['allowed'].get(prov)}")
    if model in pins["ask_owner_first"]: block(f"{model} needs the owner's explicit yes first.")
    if current_for(model): block(f"{model} is an older version of a mid-level family; use the current one: {current_for(model)}.")
    if model not in pins["allowed"].get(prov,[]): block(f"{model} is not a pinned {prov} model. Allowed: {pins['allowed'].get(prov)}")
sys.exit(0)
