"""Refuse a station snapshot that holds anything secret-shaped. Prints file and key only, never a value.

Usage: check_secrets.py <dir>   (exit 1 on a finding)
"""
import json, os, re, sys, tomllib

# a command-line flag naming a credential, followed by a value: --api-key X, "--token", "X", --auth=X
ARG = re.compile(r"(?<![\w./-])--?[\w-]*(token|secret|passw|api[_-]?key|auth|credential)[\w-]*[\"']?(?:\s*[=:]\s*|\s*,\s*[\"']|\s+)[\"']?(?!-)[^\s\"',\]]+", re.I)
FLAG = re.compile(r"--?[\w-]*(token|secret|passw|api[_-]?key|auth|credential)[\w-]*", re.I)
PREFIX = re.compile(r"(sk-|ghp_|gho_|ghs_|github_pat_|xox[abp]-|AKIA|AIza|glpat-)[A-Za-z0-9_\-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY")
KEY = re.compile(r"token|secret|passw|api[_-]?key|bearer|authorization|credential|cookie", re.I)
# keys whose name matches KEY but whose value is never a secret
SAFE_KEYS = {"model_auto_compact_token_limit", "model_auto_compact_token_limit_scope"}


def walk(obj, path, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}"
            if isinstance(v, str) and v.strip() and KEY.search(str(k)) and k not in SAFE_KEYS:
                out.append(p)
            walk(v, p, out)
    elif isinstance(obj, list):
        # an argument list: a credential flag followed by any value that is not another flag
        for i, v in enumerate(obj):
            if isinstance(v, str) and FLAG.fullmatch(v.split("=", 1)[0]):
                if "=" in v:
                    val = v.split("=", 1)[1]  # --flag=value: any non-empty value counts
                else:
                    nxt = obj[i + 1] if i + 1 < len(obj) else None
                    val = nxt if isinstance(nxt, str) and not nxt.startswith("-") else None
                if val:
                    out.append(f"{path}[{i}]")
        for i, v in enumerate(obj):
            walk(v, f"{path}[{i}]", out)


def findings(root):
    out = []
    for dp, _, files in os.walk(root):
        for n in files:
            f = os.path.join(dp, n)
            text = open(f, encoding="utf-8", errors="replace").read()
            if PREFIX.search(text) or (n.endswith((".json", ".toml")) and ARG.search(text)):
                out.append(f"{f}: secret-shaped value")
            data = None
            try:
                data = json.loads(text) if n.endswith(".json") else tomllib.loads(text) if n.endswith(".toml") else None
            except ValueError:
                out.append(f"{f}: does not parse")
            if data is not None:
                hits = []
                walk(data, "", hits)
                out += [f"{f}: key {h}" for h in hits]
    return out


if __name__ == "__main__":
    bad = findings(sys.argv[1])
    for b in bad:
        print("check_secrets:", b, file=sys.stderr)
    sys.exit(1 if bad else 0)
