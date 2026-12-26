#!/usr/bin/env python3
"""Self-check for the model policy (skills/delegation/model_policy.py + check-models.sh, issue 136). Run: python3 hooks/test_model_policy.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import copy, json, os, re, stat, subprocess, sys, tempfile
root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "delegation")
sys.path.insert(0, root)
import model_policy as mp
base = json.load(open(os.path.join(root, "pins.json")))
bad = 0
def check(name, cond):
    global bad
    bad += not cond
    print("ok  " if cond else "FAIL", name)
def run(live):
    p = copy.deepcopy(base); rep = tempfile.mkdtemp()
    log, new, reports = mp.apply(p, live, None, rep)
    return p, log, new, reports

# 1 frontier: newer ask-first version gets the older one's lists, never allowed; both kept
p, log, new, _ = run({"codex": ["gpt-6.4-astra", "gpt-6.2-astra"]})
check("frontier: added to ask_owner_first", "gpt-6.4-astra" in p["ask_owner_first"])
check("frontier: never in allowed", "gpt-6.4-astra" not in sum(p["allowed"].values(), []))
check("frontier: same lists as 6.3 astra (known_not_adopted)", "gpt-6.4-astra" in p["known_not_adopted"])
check("frontier: older kept", "gpt-6.2-astra" in p["ask_owner_first"] and not new)

fp = {"allowed": {"codex": ["gpt-6-zed"]}, "ask_owner_first": ["gpt-6-zed"], "banned": [], "known_not_adopted": ["gpt-6-zed"],
      "families": {"gpt-zed": {"match": r"gpt-(?P<v>\d+(?:\.\d+)*)-zed", "tier": "frontier", "ask_first": True}}}
mp.apply(fp, {"codex": ["gpt-6.1-zed"]})
check("frontier ask_first: older id sitting in allowed does not pull the newer one into allowed", "gpt-6.1-zed" not in fp["allowed"]["codex"] and "gpt-6.1-zed" in fp["ask_owner_first"] and "gpt-6.1-zed" in fp["known_not_adopted"])

# 2 weaker: copies config incl. allowed
p, log, new, _ = run({"codex": ["gpt-6.1-luna", "gpt-6-luna"]})
check("weaker: copies allowed of older version", "gpt-6.1-luna" in p["allowed"]["codex"] and "gpt-6-luna" in p["allowed"]["codex"] and not new)

# 3 mid: added, allowed, tier moves
p, log, new, _ = run({"codex": ["gpt-6.2-terra", "gpt-6.1-terra"]})
check("mid: added to allowed", "gpt-6.2-terra" in p["allowed"]["codex"] and not new)
check("mid: tier moves to it", p["families"]["gpt-terra"].get("current") == "gpt-6.2-terra")
p, _, new, _ = run({"agy": ["gemini-5-hydrogen-medium", "gemini-4-hydrogen-medium"]})
check("mid agy: effort variant matched to its own older variant", "gemini-5-hydrogen-medium" in p["allowed"]["agy"] and "gemini-5-hydrogen-high" not in p["allowed"]["agy"])

p, _, new, _ = run({"agy": [f"gemini-5-hydrogen-{e}" for e in ("low", "medium", "high", "xhigh")] + ["gemini-4-hydrogen-medium"]})
check("mid: tier moves to an allowed variant, not xhigh", p["families"]["gemini-hydrogen"].get("current") in ("gemini-5-hydrogen-low", "gemini-5-hydrogen-medium", "gemini-5-hydrogen-high") and "gemini-5-hydrogen-xhigh" not in p["allowed"]["agy"])
p2 = copy.deepcopy(base); del p2["known_not_adopted"]
check("missing known_not_adopted does not crash", mp.apply(p2, {"codex": ["gpt-6.4-astra"]})[2] == [])

# 3b mid: the machine-read defaults line in models.md follows `current` (issue 142)
md = os.path.join(tempfile.mkdtemp(), "models.md"); import shutil; shutil.copy(os.path.join(root, "models.md"), md)
mp.apply(copy.deepcopy(base), {"codex": ["gpt-6.2-terra", "gpt-6.1-terra"]}, md)
check("mid: models.md defaults line moves to the new current", "gpt-terra=gpt-6.2-terra" in open(md).read() and "gpt-terra=gpt-6.1-terra" not in open(md).read())

# 4 no reference: nothing changes, report written, id stays NEW
p, log, new, reports = run({"agy": ["gemini-4-helium-medium"], "codex": ["gpt-7-zeta"]})
p.pop("families"); b = copy.deepcopy(base); b.pop("families")
check("no reference: pins unchanged", p == b and not log)
check("no reference: reported as new", new == ["gemini-4-helium-medium", "gpt-7-zeta"])
check("no reference: report file has the three fields", len(reports) == 2 and all(all(w in open(r).read() for w in ("official docs", "tier", "decide", "never blogs or news", "ai.google.dev" if "helium" in r else "openai.com")) for r in reports))
p, log, new, reports = run({"agy": ["gemini-4-neon-medium", "gemini-4-neon-high"]})
check("known ids: nothing happens", not log and not new and not reports)

# 5 retired: older removed only when a newer sibling is live
p, log, new, _ = run({"codex": ["gpt-6.3-astra"]})
check("retired: 6.2 astra removed when 6.3 live and 6.2 gone", "gpt-6.2-astra" not in p["ask_owner_first"] and "gpt-6.3-astra" in p["ask_owner_first"])
check("retired: logged once", [l[2] for l in log].count("gpt-6.2-astra") == 1)
p, log, new, _ = run({"codex": []})
check("retired: empty live list removes nothing", not log and "gpt-6.2-astra" in p["ask_owner_first"])

# 6 issue 166: an id with no number gets ONE official-docs check, then `decide`
U = "https://ai.google.dev/gemini-api/docs/models"
def dec(tier, items, src=U, prov="agy", pins=None):
    p = pins or copy.deepcopy(base)
    try: mp.decide(p, prov, tier, src, items); err = None
    except ValueError as e: err = str(e)
    return p, err
p, err = dec("mid", ["gemini-lithium-medium=gemini-helium-medium", "gemini-lithium-xhigh=gemini-helium-xhigh"])
check("decide mid: new id allowed like the old one", not err and "gemini-lithium-medium" in p["allowed"]["agy"])
check("decide mid: xhigh pair stays ask-first, not allowed", "gemini-lithium-xhigh" in p["ask_owner_first"] and "gemini-lithium-xhigh" not in p["allowed"]["agy"])
check("decide mid: the family default moves", p["families"]["gemini-hydrogen"]["current"] == "gemini-lithium-medium")
check("decide mid: source recorded", p["decisions"][-1]["source"] == U and p["decisions"][-1]["ids"][0] == "gemini-lithium-medium")
md2 = os.path.join(tempfile.mkdtemp(), "models.md"); shutil.copy(os.path.join(root, "models.md"), md2)
p = copy.deepcopy(base); mp.decide(p, "agy", "mid", U, ["gemini-lithium-medium=gemini-helium-medium"], md2)
check("decide mid: models.md defaults line and note follow", "gemini-hydrogen=gemini-lithium-medium" in open(md2).read() and U in open(md2).read())
p, err = dec("frontier", ["gemini-xenon-high"])
check("decide frontier: ask-first and not adopted, never allowed", not err and "gemini-xenon-high" in p["ask_owner_first"] and "gemini-xenon-high" in p["known_not_adopted"] and "gemini-xenon-high" not in p["allowed"]["agy"])
check("decide frontier: family default does not move", p["families"]["gemini-hydrogen"]["current"] == base["families"]["gemini-hydrogen"]["current"])
p, err = dec("weaker", ["gemini-krypton-low"])
check("decide weaker: not adopted, not allowed", not err and "gemini-krypton-low" in p["known_not_adopted"] and "gemini-krypton-low" not in p["ask_owner_first"] and "gemini-krypton-low" not in p["allowed"]["agy"])
for name, args, want in (("a blog is refused", ("mid", ["gemini-lithium-medium=gemini-helium-medium"], "https://blog.example.com/gemini"), "official docs"),
                         ("a look-alike host is refused", ("frontier", ["gemini-xenon-high"], "https://ai.google.dev.evil.example/x"), "official docs"),
                         ("the wrong maker is refused", ("frontier", ["gemini-xenon-high"], "https://openai.com/index/x"), "official docs"),
                         ("mid without OLD is refused", ("mid", ["gemini-lithium-medium"]), "NEW=OLD"),
                         ("an unpinned OLD is refused", ("mid", ["gemini-lithium-medium=gemini-nope-medium"]), "NEW=OLD"),
                         ("an unknown tier is refused", ("god", ["gemini-xenon-high"]), "tier"),
                         ("an id already pinned is refused", ("frontier", ["gemini-helium-high"]), "already")):
    p, err = dec(*args)
    check("decide: " + name + ", pins unchanged", bool(err) and want in err and p == base)
ov = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "export", "overlay", "skills", "delegation", "pins.json")
check("official_docs in the public overlay pins equals the private one (the overlay is merged away in the export)", not os.path.exists(ov) or json.load(open(ov)).get("official_docs") == base["official_docs"])
for name, args, want in (("an http source is refused", ("frontier", ["gemini-xenon-high"], "http://ai.google.dev/x"), "official docs"),
                         ("a file source is refused", ("frontier", ["gemini-xenon-high"], "file://ai.google.dev/etc/passwd"), "official docs"),
                         ("a userinfo source is refused", ("frontier", ["gemini-xenon-high"], "https://evil.example@ai.google.dev/x"), "official docs"),
                         ("a backslash source is refused", ("frontier", ["gemini-xenon-high"], "https://evil.example\\@ai.google.dev/x"), "official docs"),
                         ("an empty id is refused", ("frontier", [""]), "model id"),
                         ("an empty NEW in a pair is refused", ("mid", ["=gemini-helium-medium"]), "model id"),
                         ("mid with a codex source for a gemini family is refused", ("mid", ["gemini-lithium-medium=gemini-helium-medium"], "https://openai.com/index/x", "codex"), "exactly one"),
                         ("mid with a frontier id of the same vendor riding along is refused", ("mid", ["gpt-6.2-terra=gpt-6.1-terra", "gpt-sneaky=gpt-6.1-sol"], "https://openai.com/index/x", "codex"), "family"),
                         ("mid with a second family riding along is refused", ("mid", ["gemini-lithium-medium=gemini-helium-medium", "gemini-sneaky=gemini-4-neon-medium"]), "family")):
    p, err = dec(*args)
    check("decide: " + name + ", pins unchanged", bool(err) and want in err and p == base)
# the CLI end to end
tmp2 = tempfile.mkdtemp(); pp = os.path.join(tmp2, "pins.json"); shutil.copy(os.path.join(root, "pins.json"), pp)
cli = subprocess.run([sys.executable, os.path.join(root, "model_policy.py"), "decide", pp, "--provider", "agy", "--tier", "frontier", "--source", U, "gemini-xenon-high"], capture_output=True, text=True)
check("decide CLI: writes pins.json", cli.returncode == 0 and "gemini-xenon-high" in json.load(open(pp))["ask_owner_first"])
cli = subprocess.run([sys.executable, os.path.join(root, "model_policy.py"), "decide", pp, "--provider", "agy", "--tier", "frontier", "--source", "https://news.example.com/x", "gemini-zzz-high"], capture_output=True, text=True)
check("decide CLI: a news source exits 2 and writes nothing", cli.returncode == 2 and "gemini-zzz-high" not in open(pp).read())

# check-models.sh end to end with stub agy / ai-delegator
tmp = tempfile.mkdtemp(); bindir = os.path.join(tmp, "bin"); os.makedirs(bindir)
for n, body in (("agy", 'printf "gemini-4-hydrogen-medium\\t-\\ngemini-9-hydrogen-medium\\t-\\ngemini-4-helium-low\\t-\\n"'), ("ai-delegator", 'echo \'{"model": "gpt-6.1-terra"}\'')):
    open(os.path.join(bindir, n), "w").write("#!/bin/sh\n" + body + "\n"); os.chmod(os.path.join(bindir, n), 0o755)
skill = os.path.join(tmp, "skill"); os.makedirs(skill)
for n in ("check-models.sh", "model_policy.py", "pins.json", "models.md"):
    open(os.path.join(skill, n), "w").write(open(os.path.join(root, n)).read())
PAGE = """# Models overview
| Feature | Claude Fable 5.3 | Claude Opus 5.7 |
| Model page | [Claude Fable 5.3](https://platform.claude.com/docs/en/models/fable-5-3/overview) | x |
## All models
| Model | Context |
| [Claude Fable 5.3](https://platform.claude.com/docs/en/models/fable-5-3/overview) | 1M |
| [Claude Opus 5.7](https://platform.claude.com/docs/en/models/opus-5-7/overview) | 1M |
| [Claude Sonnet 5.7](https://platform.claude.com/docs/en/models/sonnet-5-7/overview) | 1M |
| [Claude Haiku 5.5](https://platform.claude.com/docs/en/models/haiku-5-5/overview) | 1M |
| [Claude Fable 5.1](https://platform.claude.com/docs/en/models/fable-5-1/overview) | 1M |
| [Claude Fable 5](https://platform.claude.com/docs/en/models/fable-5/overview) | 1M |
| [Claude Opus 5.5](https://platform.claude.com/docs/en/models/opus-5-5/overview) | 1M |
| [Claude Opus 4.8](https://platform.claude.com/docs/en/models/opus-4-8/overview) | 1M |
| Claude Opus 4 ([retired](https://platform.claude.com/docs/en/about-claude/model-deprecations)) | 200K |
| [Claude Sonnet 5.5](https://platform.claude.com/docs/en/models/sonnet-5-5/overview) | 1M |
| [Claude Sonnet 4.6](https://platform.claude.com/docs/en/models/sonnet-4-6/overview) | 1M |
| [Claude Haiku 4.5](https://platform.claude.com/docs/en/models/haiku-4-5/overview) | 200K |
"""
check("claude_ids: model-page links of the All models table only, retired row and comparison row skipped",
      mp.claude_ids(PAGE) == sorted("claude-" + x for x in ("fable-5-3", "opus-5-7", "sonnet-5-7", "haiku-5-5", "fable-5-1", "fable-5", "opus-5-5", "opus-4-8", "sonnet-5-5", "sonnet-4-6", "haiku-4-5")))
check("claude_ids: a page with no table gives nothing", mp.claude_ids("# 404 not found") == [])
check("claude_ids: a model row outside the All models section or on a look-alike host is not read", mp.claude_ids("## Other\n| [Claude X 9](https://platform.claude.com/docs/en/models/x-9/overview) | 1 |\n## All models\n| [Claude Y 1](https://evilclaude.com/docs/en/models/y-1/overview) | 1 |\n| [Claude Z 2](https://platform.claude.com/docs/en/models/z-2/overview) | 1 |\n## After\n| [Claude W 3](https://platform.claude.com/docs/en/models/w-3/overview) | 1 |\n") == ["claude-z-2"])
pv, _, newv, _ = run({"agy": ["gemini-4-carbon-xhigh", "gemini-3.8-flash-xhigh"], "claude": ["claude-opus-5-5"]})
check("an unpinned effort variant of a pinned version is still reported; a plain id of a pinned version is not", set(newv) == {"gemini-4-carbon-xhigh", "gemini-3.8-flash-xhigh"})
pc, _, _, _ = run({"claude": ["claude-sonnet-5-7"], "agy": ["claude-sonnet-5-7-low", "claude-sonnet-5-7-medium", "claude-sonnet-5-7-high"]})
check("Sonnet 5.7 plain moves `current`, its agy effort variants do not take it over", pc["families"]["claude-sonnet"]["current"] == "claude-sonnet-5-7" and "claude-sonnet-5-7-medium" in pc["allowed"]["agy"])
# the policy over the Claude page (pins as they are today)
p, log, new, reps = run({"claude": mp.claude_ids(PAGE)})
check("claude mid: newer Sonnet added to allowed.claude and `current` moves", "claude-sonnet-5-7" in p["allowed"]["claude"] and p["families"]["claude-sonnet"]["current"] == "claude-sonnet-5-7")
check("claude frontier: newer Opus is ask-first, never allowed", "claude-opus-5-7" in p["ask_owner_first"] and "claude-opus-5-7" not in sum(p["allowed"].values(), []))
check("claude: older and legacy ids (opus 5.5/4.8, sonnet 5.5/4.6, haiku 4.5) cause no report and no change", not any(x in json.dumps(p) for x in ("claude-opus-4-8", "claude-sonnet-4-6", "claude-haiku-4-5")) and not any(x in new for x in ("claude-opus-5-5", "claude-opus-4-8", "claude-sonnet-4-6", "claude-haiku-4-5")))
check("claude: an unknown family gets ONE report, for its newest version", new == ["claude-fable-5-3"] and len(reps) == 1 and "docs.claude.com" in open(reps[0]).read())
check("claude: the pinned weaker id is untouched", p["allowed"]["claude"].count("claude-haiku-5-5") == 1)
p2, _, new2, _ = run({"claude": []})
check("claude: nothing read, nothing removed or reported", p2 == base and not new2)
p3, log3, _, _ = run({"claude": ["claude-opus-5-7", "claude-opus-5-8"]})
check("claude frontier chain: both ask-first, none allowed", {"claude-opus-5-7", "claude-opus-5-8"} <= set(p3["ask_owner_first"]) and not any("claude-opus" in x for x in sum(p3["allowed"].values(), [])))
page1 = os.path.join(tmp, "page1.md"); open(page1, "w").write("## All models\n| [Claude Haiku 5.5](https://platform.claude.com/docs/en/models/haiku-5-5/overview) | 1M |\n")
page2 = os.path.join(tmp, "page2.md"); open(page2, "w").write(PAGE)
env = dict(os.environ, PATH=bindir + ":" + os.environ["PATH"], XDG_STATE_HOME=os.path.join(tmp, "state"), HOME=tmp, CLAUDE_MODELS_URL="file://" + page1)
r = subprocess.run(["bash", os.path.join(skill, "check-models.sh")], env=env, capture_output=True, text=True, cwd=tmp)
pins = json.load(open(os.path.join(skill, "pins.json")))
stamp = json.load(open(os.path.join(tmp, "state", "model-guard", "stamp.json")))
check("e2e: exit 0, and the Claude page was read", r.returncode == 0 and "NOT checked" not in r.stderr)
check("e2e: mid version added to allowed", "gemini-9-hydrogen-medium" in pins["allowed"]["agy"])
check("e2e: no-reference id only in stamp.new, not in pins", stamp["new"] == ["gemini-4-helium-low"] and "gemini-4-helium-low" not in json.dumps(pins))
check("e2e: report file + models.md note", os.path.exists(os.path.join(tmp, "state", "model-guard", "new-model-reports", "gemini-4-helium-low.md")) and "gemini-9-hydrogen-medium" in open(os.path.join(skill, "models.md")).read())
# e2e 2: Claude page with new models; then an unreachable page
r2 = subprocess.run(["bash", os.path.join(skill, "check-models.sh")], env=dict(env, CLAUDE_MODELS_URL="file://" + page2), capture_output=True, text=True, cwd=tmp)
pins2 = json.load(open(os.path.join(skill, "pins.json"))); stamp2 = json.load(open(os.path.join(tmp, "state", "model-guard", "stamp.json")))
check("e2e claude: Sonnet 5.7 added, tier moved; Opus 5.7 ask-first; Fable reported once", r2.returncode == 0 and "claude-sonnet-5-7" in pins2["allowed"]["claude"] and "claude-opus-5-7" in pins2["ask_owner_first"] and stamp2["new"] == ["claude-fable-5-3", "gemini-4-helium-low"])
check("e2e claude: models.md current line follows", "claude-sonnet=claude-sonnet-5-7" in open(os.path.join(skill, "models.md")).read())
snap = open(os.path.join(skill, "pins.json")).read()
r3 = subprocess.run(["bash", os.path.join(skill, "check-models.sh")], env=dict(env, CLAUDE_MODELS_URL="file://" + os.path.join(tmp, "missing.md")), capture_output=True, text=True, cwd=tmp)
check("e2e claude: unreachable page warns, exits 0, changes no pin", r3.returncode == 0 and "Claude models were NOT checked" in r3.stderr and open(os.path.join(skill, "pins.json")).read() == snap)
open(os.path.join(bindir, "curl"), "w").write('#!/bin/sh\necho "$@" >> "$CURL_LOG"\nexit 22\n'); os.chmod(os.path.join(bindir, "curl"), 0o755)
clog = os.path.join(tmp, "curl.log")
subprocess.run(["bash", os.path.join(skill, "check-models.sh")], env=dict(env, CLAUDE_MODELS_URL="https://evil.example/x.md", CURL_LOG=clog), capture_output=True, text=True, cwd=tmp)
cl = open(clog).read()
check("e2e claude: a non-file URL override is ignored, only the official page is fetched, https only", "evil.example" not in cl and "https://platform.claude.com/docs/en/models/overview.md" in cl and "--proto =https --proto-redir =https " in cl)
# the pins as they are today (not a fixture). Version-agnostic, so a later auto-update does not break them; the exact-id check runs only in the private repo (the public export has no overlay folder and its pins carry no decisions)
allowed_all = set(sum(base["allowed"].values(), []))
check("pins: no id is both ask-first and allowed", not (set(base["ask_owner_first"]) & allowed_all))
check("pins: no allowed id belongs to an ask-first family", not any(re.fullmatch(f["match"], i) for f in base.get("families", {}).values() if f.get("ask_first") for i in allowed_all))
check("pins: every mid family has a `current` and it is allowed", all(f.get("current") in allowed_all for f in base.get("families", {}).values() if f.get("tier") == "mid" or "current" in f))
dec = [x for x in base.get("decisions", []) if x.get("tier") == "frontier"]
check("pins: each frontier decision id is ask-first, known-not-adopted and in no allowed list", all(i in base["ask_owner_first"] and i in base["known_not_adopted"] and i not in allowed_all for x in dec for i in x["ids"]))
private = os.path.exists(os.path.join(root, "..", "..", "export", "overlay"))  # the overlay folder is merged away in the public export (same test as the official_docs check above)
check("pins (private repo only): the 2026-12-22 Fable 5.2 and Mythos 5.2 decision is recorded, and both are ask-first and not adopted", not private or ({"claude-fable-5-2", "claude-mythos-5-2"} <= {i for x in dec for i in x["ids"]} and {"claude-fable-5-2", "claude-mythos-5-2"} <= set(base["ask_owner_first"]) & set(base["known_not_adopted"])))
sys.exit(1 if bad else 0)
