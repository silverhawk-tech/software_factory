#!/usr/bin/env python3
"""Self-check for guard-secrets: each case is (command text, expected exit code). Run: python3 hooks/test_guard_secrets.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "guard-secrets.py")
FENCE = "EO" + "F"
GET = "doppler secrets " + "get"

CASES = [
    (GET + " X -p y -c prd", 2),                                   # real secret read: blocked
    ("doppler secrets --only-names -p y -c prd", 0),               # names only: allowed
    ("cat .env.smoke", 2),                                         # reading an env file: blocked
    ("printenv", 2),                                               # environment dump: blocked
    ("ls -la", 0),                                                 # unrelated: allowed
    ("cat > README.md <<'" + FENCE + "'\nrun " + GET + " to see values\n" + FENCE + "\necho done", 0),  # words inside a heredoc: allowed
    ("cat > a.md <<'" + FENCE + "'\ntext\n" + FENCE + "\n" + GET + " X", 2),                          # real command after a heredoc: still blocked
    ("bash <<'" + FENCE + "'\ncat .env\n" + FENCE, 2),             # heredoc fed to an interpreter is a command: blocked
    ("python3 -I - <<'" + FENCE + "'\nprint(1)\n" + FENCE, 0),     # harmless script through an interpreter: allowed
    ("printenv DATABASE_URL", 2),                                  # one variable's value: blocked
    ("python3 -c \"print(open('.env').read())\"", 2),              # other readers of .env: blocked
    ("cat /proc/self/environ", 2),                                 # environment through /proc: blocked
    ("export -p", 2),                                              # environment dump: blocked
    ("cat > .env.smoke <<'" + FENCE + "'\nA=1\n" + FENCE, 0),       # writing an env file: allowed
    ("node --env-file .env app.js", 0),                            # loading .env into a process without printing: allowed
    ("cat .env.example", 0),                                       # example file: allowed
    ("ls -la .env", 0),                                            # listing: allowed
    ("set -euo pipefail", 0),                                      # shell option, not a dump: allowed
    # found by the Gemini Neon review (2026-11-22)
    ("cat .env; true <<'" + FENCE + "'\n\n" + FENCE, 2),            # a read on the same line as a heredoc: still blocked
    ("cat .env .env.example", 2),                                  # an example file next to a real one: blocked
    ("doppler secrets --json # --only-names", 2),                  # the flag only in a comment: blocked
    ("doppler secrets --only-names --json", 0),                    # names only: allowed
    ("cd env", 0),                                                 # a folder called env: allowed
    ("printf '%s' $API_TOKEN", 2),
    ("export", 2),
    ("git diff --no-index /dev/null .env", 2),
    (None, 0),                                                     # no command at all: no crash
    # found by the Gemini Neon re-review (2026-11-23)
    ('echo "<<' + FENCE + '"\ncat .env\ncat >/dev/null <<X\n' + FENCE + '\nX', 2),   # << inside a quote is not a here-document
    ("cat .env*", 2),
    ("cat $(ls .env)", 2),
    ("grep -v test .env", 2),
    ("cat {.env.example,.env}", 2),
    ("cat .envrc.bak", 0),                                         # not an env file
    ("doppler secrets --only-names=false -p y -c prd", 2),
    ("doppler --silent secrets " + "get API_KEY", 2),              # global flag before secrets
    ("true && export", 2),
    ("env --", 2),
    ("env > /tmp/e", 2),
    ("/usr/bin/env", 2),
    ("cat /proc/$$/environ", 2),
    ("echo $SECRET_KEY_BASE", 2),
    ("env FOO=1 node app.js", 0),                                  # env running a program is fine
    # found by the Gemini Neon round 3 (2026-11-23)
    ("cat <<" + FENCE + "\n$(cat .env)\n" + FENCE, 2),               # an unquoted here-document runs $( )
    ("cat <<<true\ncat .env\ntrue", 2),                            # <<< is a here-string, not a here-document
    ("cat <> .env", 2),
    ("cat -- --env-file .env", 2),
    ('ls "$(cat .env >&2)"', 2),
    ("cat $(true; ls .env)", 2),
    ("cat \\.env", 2),
    ('echo "$(env)"', 2),
    ("env -u _", 2),
    ("env --null", 2),
    ("env 2>&1", 2),
    ("doppler run -c prd -- /usr/bin/env", 2),
    ("declare", 2),
    ('echo "run" && psql "$DATABASE_URL" -c "SELECT 1"', 0),        # an echo ends at &&
    ("doppler secrets -c dev set A=1", 0),                         # set after another flag
    ("docker compose --env-file .env up", 0),                      # a runner loading the file without printing it
    ("ls -la .env && echo done", 0),
    ("env -i node app.js", 0),
]

failed = 0
import time
t0 = time.time(); p = subprocess.run([sys.executable, GUARD], input=json.dumps({"tool_input": {"command": "doppler" + " -a" * 40 + " run -- true"}}), capture_output=True, text=True, timeout=30)
ok = p.returncode == 0 and time.time() - t0 < 5; failed += not ok; print(("PASS" if ok else "FAIL"), "many flags: no catastrophic backtracking, %.2fs" % (time.time() - t0))
for cmd, want in CASES:
    p = subprocess.run([sys.executable, GUARD], input=json.dumps({"tool_input": {"command": cmd}}), capture_output=True, text=True)
    ok = p.returncode == want
    failed += not ok
    print(("PASS" if ok else "FAIL"), "expected", want, "got", p.returncode, "::", (cmd or repr(cmd)).splitlines()[0][:60])
for bad in ({"tool_input": {"command": 123}}, {"tool_input": ["x"]}):  # odd input must never crash (exit 1 would let the command through)
    p = subprocess.run([sys.executable, GUARD], input=json.dumps(bad), capture_output=True, text=True)
    failed += p.returncode != 0
    print(("PASS" if p.returncode == 0 else "FAIL"), "odd input", bad, "exit", p.returncode)
sys.exit(1 if failed else 0)
