#!/usr/bin/env python3
"""guard-prod
PLAIN GOAL: Log everything that touches PROD and block PROD changes without a recent owner approval.
BLOCKS WHEN: A command changes PROD and no owner go is recorded (prod-go.sh, valid 6 h).
IF BLOCKED: After the owner approves exact counts in chat, run prod-go.sh with what was approved.
See hooks/README.md for the full guide.
"""
import json,os,re,sys,time
os.umask(0o077)  # the audit log holds up to 300 characters of each PROD command: owner-only
st=os.path.join(os.environ.get("XDG_STATE_HOME",os.path.expanduser("~/.local/state")),"model-guard"); os.makedirs(st,exist_ok=True)
try:
    ti=json.load(sys.stdin).get("tool_input"); c=ti.get("command") if isinstance(ti,dict) else ""
    c=(c if isinstance(c,str) else "").replace("\\\n"," ")
except Exception: sys.exit(0)
_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _here)
import projects
try:
    import dsconfig
    _pcfg = dsconfig.load().get("prod", {})
except Exception:
    _pcfg = {}
_cfg_services = [s for s in _pcfg.get("services", ()) if isinstance(s, str) and s]
_doppler_cfgs = sorted({"prd"} | {x for x in _pcfg.get("doppler_configs", ()) if isinstance(x, str) and x.strip()})
_cmd_res = []  # each pattern is compiled alone (flags like (?i) and group names stay its own); case-insensitive as before
for _p in list(_pcfg.get("command_patterns", ())) + [r"Promote\s+PROD", "promote-prod"]:
    if isinstance(_p, str) and _p:
        try:
            _cmd_res.append(re.compile(_p, re.I))
        except re.error:
            pass
try:
    _names = sorted({s for v in projects.load().values() for s in v.get("prod_services", ())} | set(_cfg_services))
    SVC = r"(?<![a-z])(?:" + "|".join(re.escape(s) for s in _names) + r")\b" if _names else r"(?!)"
    BAD = False
except ValueError:  # unreadable policy: any command naming prod counts as a PROD write and no go helps, until the file is fixed
    SVC, BAD = r"(?i)prod", True  # shortcut: any command with "prod" in it, so a bad file never blocks unrelated commands (git, ls); narrow on purpose
_dcfg_alt = "(?:" + "|".join(re.escape(x) for x in _doppler_cfgs) + ")"
CFG=r"(?<![\w-])(?:-c|--config)[ =]*['\"]?" + _dcfg_alt + r"\b"  # -c prd, -cprd, --config=prd, -c "prd"
ENV=r"\bDOPPLER_CONFIG=['\"]?" + _dcfg_alt + r"\b"
prod=re.search(r"\bdoppler\b[^\n]*(?:"+CFG+"|"+ENV+")",c) or (re.search(ENV,c) and re.search(r"\bdoppler\b",c)) or re.search(SVC,c) or any(r.search(c, m.end(), (c.find("\n", m.end()) + 1 or len(c) + 1) - 1) for m in re.finditer(r"workflow\s+run\b",c,re.I) for r in _cmd_res)  # each pattern runs on the rest of that line, with the text before it still visible to lookbehinds
if not prod: sys.exit(0)
SQL=r"(?<![\w.-])(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE|COPY|MERGE)(?![\w.-])"  # capitals only, unless psql runs it: a file or commit message that says "update" is not SQL
cq=re.sub(r"'[^']*'|\"[^\"]*\"","''",c)  # c without quoted text (a < inside SQL is a comparison)
psql=re.search(r"\bpsql\b",c)
write=bool(re.search(r"--apply\b|--rollback\b|\bworkflow\s+run\b|\b(fly|flyctl)\s+deploy\b|\bsecrets\b[^\n]*\b(set|delete|upload)\b",c) or (psql and (re.search(r"\\ir?\b|\s-[a-zA-Z]*f|--file",c) or re.search(r"<",cq) or not re.search(r"(?<!\S)-[a-zA-Z]*c|--command",c[psql.end():]))) or re.search(SQL,c,re.I if psql else 0))  # psql without -c reads SQL from stdin or a pipe
write=write or (BAD and bool(re.search(SVC,c)))  # unreadable policy: a PROD-looking command is a write, whatever the tool
with open(os.path.join(st,"prod-audit.log"),"a") as f: f.write(f"{time.strftime('%F %T')} {'WRITE' if write else 'read '} {c[:300]!r}\n")
if not write: sys.exit(0)
try: m=json.load(open(os.path.join(st,"prod-go.json")))
except Exception: m=None
t=m.get("time") if isinstance(m,dict) else None
if BAD or not isinstance(t,(int,float)) or time.time()-t>6*3600:  # missing, malformed or older than 6 h: no go
    sys.stderr.write("guard-prod: PROD write without a fresh owner go. After the owner approves exact counts in chat, run: %s \"<what + exact counts the owner approved>\"\n" % os.path.join(_here, "prod-go.sh")); sys.exit(2)
sys.exit(0)
