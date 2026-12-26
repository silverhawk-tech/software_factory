#!/usr/bin/env python3
"""Copy a session log to a redacted file before it is delegated to another provider.

Usage: redact.py <log> <redacted-out> <private-map-out>
Names to hide: env RETRO_REDACT_NAMES (comma list) and/or one name per line in ~/.config/retro-redact/names.
Replaces emails, token/key-like strings (patterns reused from check_secrets.py), URLs with a query string, phone numbers, the home path,
the username and the configured names with stable placeholders (<EMAIL_1>, <URL_1>, <PHONE_1>, <SECRET_2>, <HOME>, <USER>, <NAME_3>).
JSONL lines are parsed and each decoded string is scrubbed (values under secret-named keys are blanked); only changed lines are re-serialized. Line numbers are preserved (a lesson's evidence line still points at the original). The map holds the real
values: it is written 0600, never sent anywhere, and is not printed. Prints nothing on success (exit 0 is the signal). Exits 1 if the output still holds a map value.
"""
import importlib.util, json, math, os, re, subprocess, sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("check_secrets", Path(__file__).resolve().parent / "check_secrets.py")
cs = importlib.util.module_from_spec(spec); spec.loader.exec_module(cs)

URL = re.compile(r"(?i)\b[a-z][\w+.-]*://[^\s'\"<>)\\]*\?[^\s'\"<>)\\]*")  # only URLs with a query string; plain URLs stay readable
CRED_URL = re.compile(r"(?i)\b[a-z][\w+.-]*://[^\s/'\"<>]*:[^\s/'\"<>]*@")  # scheme://user:pass@ ; greedy, so a password holding @ runs to the last one before the host
PHONE = re.compile(r"\+\d[\d ().\t-]{7,}\d|\(?\b\d{3}\)?[ .\t-]\d{3}[ .\t-]\d{4}\b")  # shortcut: international (+) or US-style only; a bare digit run is not treated as a phone
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----(?:[\s\S]*?-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|[A-Za-z0-9+/=\s]*)")  # unterminated: stops at the first non-base64 char
# shortcut: known prefixes, Bearer/Basic, JWT, credential headers and flags, secret-named KEY=value and long high-entropy values after = or :
EXTRA = re.compile(r"(?i:\b(?:bearer|basic)\s+[\w.~+/=-]{12,}|\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*|\b(?:authorization|cookie|set-cookie)\s*[:=]\s*[^\n]+)"
                   r"|\b(?:ghu_|ghr_|sk_live_|sk_test_|rk_live_|ASIA|npm_|dp\.(?:st|pt)\.|ya29\.)[A-Za-z0-9_.\-]{10,}")
ENV = re.compile(r"(?<![\w.-])((?:export\s+)?)((?=[\w.-]*(?<![A-Za-z0-9])(?i:token|secret|key|password|pass|pwd|passwd|auth|credentials?|apikey|session|cookie)(?![A-Za-z0-9]))[A-Za-z_][\w.-]*)([\"']?[ \t]*[=:][ \t]*)(\"[^\"\n]*\"|'[^'\n]*'|[^\s\"']+)")  # KEY=value, KEY: value, export KEY=value, "KEY": "value" 
BARE = re.compile(r"([=:][ \t]*[\"']?)([A-Za-z0-9+_-][A-Za-z0-9+/_-]{31,}={0,2})(?![\w+/=-])")  # 32+ base64/hex-like characters right after = or :
GIT_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")  # retros cite SHAs and ids: a full git SHA or a UUID is never a bare secret (shortcut: a 40-hex secret is not caught)


def entropy(v):
    return -sum(c / len(v) * math.log2(c / len(v)) for c in map(v.count, set(v)))


def bare_secret(v):  # shortcut: entropy >= 3.5 bits/char, a letter and a digit, not a path (2+ slashes), not a 40-hex SHA or UUID
    return (not GIT_SHA.fullmatch(v) and v.count("/") < 2 and any(c.isdigit() for c in v) and any(c.isalpha() for c in v) and entropy(v) >= 3.5)


def names():
    out = [n.strip() for n in os.environ.get("RETRO_REDACT_NAMES", "").split(",")]
    for k in ("user.name", "user.email"):  # the local git identity
        try: out.append(subprocess.run(["git", "config", "--get", k], capture_output=True, text=True, timeout=5).stdout.strip())
        except Exception: pass
    f = Path.home() / ".config" / "retro-redact" / "names"
    if f.is_file():
        out += [n.strip() for n in f.read_text().splitlines()]
    return sorted({n for n in out if n}, key=len, reverse=True)


USER_B = r"(?<![\w.-])%s(?![\w.-])"


def redact(text, home, users, cfg_names):
    seen = {}  # real value -> placeholder
    origins = {}
    weak = set()  # values found by a shape (env value, bare secret): redacted but not leak-checked, a common word would abort the run
    PH = re.compile(r"<(?:(?:SECRET|URL|EMAIL|PHONE|NAME)_\d+|HOME|USER)>")
    def ph(kind, val, shape=False):  # shape: found by a pattern shape, not a name; a strong rule on the same value clears the exemption
        if not shape: weak.discard(val)
        elif val not in seen: weak.add(val)
        if val not in seen:
            seen[val] = f"<{kind}_{sum(1 for p in seen.values() if p.startswith('<' + kind + '_')) + 1}>"
        return seen[val]
    def keep_lines(kind):  # a multi-line match becomes one placeholder plus the same number of newlines
        return lambda m: ph(kind, m.group(0)) + "\n" * m.group(0).count("\n")
    def scrub(text):
      text = PEM.sub(keep_lines("SECRET"), text)
      text = URL.sub(keep_lines("URL"), text)  # before the token patterns: a token inside a query must not split the URL
      for rx in (CRED_URL, cs.ARG, cs.PREFIX, EXTRA):
          text = rx.sub(keep_lines("SECRET"), text)
      def env(m):  # keep the key, replace the value (a quoted value keeps its quotes)
          exp, k, eq, v = m.groups()
          q = v[0] if v[0] in "\"'" else ""; raw = v[len(q):len(v) - len(q)]
          if len(raw) < 4 or PH.fullmatch(raw) or raw.lower() in ("true", "false", "null", "none"): return m.group(0)
          return exp + k + eq + q + ph("SECRET", raw, True) + q
      text = ENV.sub(env, text)
      def bare(m):
          if not bare_secret(m.group(2)): return m.group(0)
          return m.group(1) + ph("SECRET", m.group(2), True)
      text = BARE.sub(bare, text)
      text = EMAIL.sub(keep_lines("EMAIL"), text)
      text = PHONE.sub(keep_lines("PHONE"), text)
      seen[home] = "<HOME>"; text = text.replace(home, "<HOME>")
      for u in {u for u in users if u}:  # shortcut: only whole-token matches, so a short username inside /dev/null or `npm run dev` is also replaced; the leak check uses the same boundary
          seen[u] = "<USER>"; text = re.sub(USER_B % re.escape(u), "<USER>", text)
      if cfg_names:  # placeholders already in the text are skipped, so a short name cannot split one
          rx = re.compile(PH.pattern + "|" + "|".join(re.escape(n) for n in cfg_names), re.I)
          text = rx.sub(lambda m: m.group(0) if PH.fullmatch(m.group(0)) else ph("NAME", m.group(0)), text)
      return text
    def walk(o, key="", sec=""):  # JSON value: scrub decoded strings; under a secret-named key every string below it is blanked
        match = cs.KEY.search(key)
        sec = sec or (match.group(0).lower() if match else "")
        if isinstance(o, dict): return {(scrub(k) if isinstance(k, str) else k): walk(v, k, sec) for k, v in o.items()}
        if isinstance(o, list): return [walk(v, key, sec) for v in o]
        if isinstance(o, str):
            if sec and o.strip() and not PH.fullmatch(o):
                origins.setdefault(o, sec)
                return ph("SECRET", o)
            if o.lstrip()[:1] in ("{", "["):  # JSON serialized inside a string (tool output): same walker
                try: inner = json.loads(o)
                except ValueError: inner = None
                if inner is not None:
                    new = walk(inner, key)
                    return o if new == inner else json.dumps(new, ensure_ascii=False)
            return scrub(o)
        return o
    lines, plain, outl = text.split("\n"), [], []
    def flush():  # consecutive plain-text lines are scrubbed together so a multi-line key stays one match
        if plain: outl.extend(scrub("\n".join(plain)).split("\n")); plain.clear()
    for ln in lines:
        st = ln.lstrip()
        try: obj = json.loads(ln) if st[:1] in ("{", "[") else None
        except ValueError: obj = None
        if obj is None: plain.append(ln); continue
        flush(); new = walk(obj)
        outl.append(ln if new == obj else json.dumps(new, ensure_ascii=False))  # untouched lines stay byte-identical
    flush()
    values = sorted((v for v, p in seen.items() if v not in weak and p not in ("<HOME>", "<USER>") and len(v) > 2), key=len, reverse=True)
    before = "\n".join(outl)
    stripped = PHR.sub("", before)
    values = [v for v in values if re.fullmatch(r"[A-Za-z]+", v) and stripped.count(v) <= before.count(v)]
    if values:
        rx = re.compile("|".join(map(re.escape, values)))
        def replace(s):
            def segment(part):
                if not rx.search(part): return part
                spans = []
                for v in values:
                    start = part.find(v)
                    while start >= 0:
                        spans.append((start, start + len(v), seen[v]))
                        start = part.find(v, start + 1)
                spans.sort()
                merged = []
                for start, end, placeholder in spans:
                    if merged and start < merged[-1][1]:
                        merged[-1] = (merged[-1][0], max(end, merged[-1][1]), merged[-1][2])
                    else: merged.append((start, end, placeholder))
                for start, end, placeholder in reversed(merged): part = part[:start] + placeholder + part[end:]
                return part
            return "".join(x if PH.fullmatch(x) else segment(x) for x in re.split("(" + PH.pattern + ")", s))
        def apply(o):
            if isinstance(o, str):
                try: inner = json.loads(o) if o.lstrip()[:1] in ("{", "[") else None
                except ValueError: inner = None
                if inner is not None:
                    new = apply(inner)
                    if new != inner: o = json.dumps(new, ensure_ascii=False)
                return replace(o)
            if isinstance(o, dict): return {apply(k): apply(v) for k, v in o.items()}
            if isinstance(o, list): return [apply(v) for v in o]
            return o
        for i, ln in enumerate(outl):
            try: obj = json.loads(ln) if ln.lstrip()[:1] in ("{", "[") else None
            except ValueError: obj = None
            if obj is None: outl[i] = replace(ln)
            else:
                new = apply(obj)
                if new != obj: outl[i] = json.dumps(new, ensure_ascii=False)
    return "\n".join(outl), seen, weak, origins, before, set(values)


PHR = re.compile(r"<(?:(?:SECRET|URL|EMAIL|PHONE|NAME)_\d+|HOME|USER)>")


def strings(o):
    if isinstance(o, str):
        try: inner = strings(json.loads(o)) if o.lstrip()[:1] in ("{", "[") else []
        except ValueError: inner = []
        return [PHR.sub("", o)] + inner
    if isinstance(o, dict): return [x for k, v in o.items() for x in strings(k) + strings(v)]
    return [x for v in (o if isinstance(o, list) else []) for x in strings(v)]


def line_view(line):
    view = PHR.sub("", line)
    try:
        if line.lstrip()[:1] in ("{", "["): view += "\n" + "\n".join(strings(json.loads(line)))
    except ValueError: pass
    return view


def main(src, out, mp):
    if Path(mp).resolve().parent == Path(out).resolve().parent or Path(out).resolve().parent in Path(mp).resolve().parents:
        sys.exit("redact: the private map must be written outside the directory handed to the delegate")
    text = Path(src).read_text(encoding="utf-8", errors="replace")
    users = {os.environ.get("USER"), Path.home().name, os.environ.get("LOGNAME")}
    red, seen, weak, origins, before, replaceable = redact(text, str(Path.home()), users, names())
    if red.count("\n") != text.count("\n"): sys.exit("redact: line count changed")
    def make_view(text):
        decoded = []
        for line in text.split("\n"):
            try:
                if line.lstrip()[:1] in ("{", "["): decoded.extend(strings(json.loads(line)))
            except ValueError: pass
        return PHR.sub("", text) + "\n" + "\n".join(decoded)
    view = make_view(red)
    def contains(v, kind, view):
        return re.search(USER_B % re.escape(v), view) if kind == "<USER>" else v in view
    strong = [v for v, k in seen.items() if v not in weak and k != "<HOME>" and len(v) > 2 and not v.startswith("<")]
    before_view = view if before == red else (make_view(before) if any(v not in replaceable for v in strong) else None)
    leaked = [v for v in strong if contains(v, seen[v], view if v in replaceable else before_view)]
    if leaked:
        views = {}
        details = []
        for v in leaked[:10]:
            kind = seen[v].strip("<>").split("_")[0]
            source = red if v in replaceable else before
            if source not in views: views[source] = [line_view(line) for line in source.split("\n")]
            lines = [str(i) for i, line in enumerate(views[source], 1) if contains(v, seen[v], line)][:5]
            if not lines:
                stripped = PHR.sub("", source); pos = stripped.find(v)
                lines = [str(stripped[:pos].count("\n") + 1) if pos >= 0 else "unknown"]
            details.append(kind + (" " + origins[v] if v in origins else "") + " line(s) " + ",".join(lines))
        sys.exit("redact: %d value(s) still present in output; nothing written\n%s" % (len(leaked), "\n".join(details)))
    for p, data in ((out, red), (mp, json.dumps({v: k for k, v in seen.items()}, indent=1))):
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(fd, 0o600)  # also for a pre-existing file
        with os.fdopen(fd, "w", encoding="utf-8") as fh: fh.write(data)


if __name__ == "__main__":
    if len(sys.argv) != 4: sys.exit(__doc__)
    main(*sys.argv[1:])
