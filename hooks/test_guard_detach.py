#!/usr/bin/env python3
"""Self-check for guard-detach. Each case: (command, run_in_background, expected exit). Run: python3 hooks/test_guard_detach.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys
G = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard-detach.py")
CASES = [
    # the 2026-12-03 example-app miss: gate and review detached, nothing woke the manager
    ("cd w && (nohup bash scripts/prepush.sh > /tmp/x.log 2>&1 &) ; sleep 1; echo started", False, 2),
    ("(nohup bash /tmp/rev.sh >/dev/null 2>&1 &); echo started", False, 2),
    ("nohup agy -p x > out.txt", False, 2),
    ("setsid bash gate.sh", False, 2),
    ("bash gate.sh & disown", False, 2),
    ("npm run dev &", False, 2),
    ("sleep 5& echo hi", False, 2),
    ("X=1 nohup bash gate.sh", False, 2),
    ("bash -c 'bash gate.sh &'", False, 2),             # code inside bash -c counts
    # fine: no detaching
    ("bash gate.sh > log 2>&1 && echo ok", False, 0),
    ("make test &> out.log || true", False, 0),
    ("cmd |& tee log", False, 0),
    ("echo 'nohup is banned & so is &'", False, 0),    # quoted words
    ("git commit -m \"use nohup & disown\"", False, 0),
    ("# nohup later\nls", False, 0),
    ("cat > s.sh <<'EOF'\nnohup x &\nEOF", False, 0),   # a script being written is data
    ("echo hi >&2", False, 0),
    # run_in_background needs a timeout under the cap
    ("timeout 45m bash scripts/prepush.sh > log 2>&1", True, 0),
    ("cd w && timeout 40m bash scripts/prepush.sh", True, 0),
    ("timeout -k 30s 25m agy --model m --print=x > out.txt", True, 0),
    ("timeout -s KILL 1500 codex exec x </dev/null", True, 0),
    ("timeout --signal=TERM 20m claude -p 'review' > out", True, 0),
    ("bash scripts/prepush.sh > log", True, 2),          # no timeout
    ("timeout 1h bash scripts/prepush.sh", True, 2),     # over 45m
    ("timeout 30m agy --model m --print=x", True, 2),    # delegate over 25m
    ("timeout 2h codex exec x </dev/null", True, 2),
    ("echo 'timeout 5m' && bash gate.sh", True, 2),      # a quoted timeout is not one
    ("timeout 45m nohup bash gate.sh", True, 2),         # still detaching
    ("ls", False, 0),
    # found by the Gemini review (2026-12-04)
    ("echo a\\&b", False, 0),                        # escaped &
    ("echo $((flags & 1))", False, 0),                 # arithmetic
    ("echo ${s//&/x}", False, 0),                      # parameter expansion
    ("bash -c \"curl 'https://x.com?a=1&b=2'\"", False, 0),  # quoted URL inside bash -c
    ("bash -c 'ok' && git commit -m \"a & b\"", False, 0),
    ("# Don't\ntimeout 10m bash gate.sh\n# Can't", True, 0),  # apostrophes in comments
    ("timeout 40m pytest tests/codex/run.py", True, 0),        # codex in a path is not a delegate
    ("timeout 0 bash gate.sh", True, 2),                       # 0 disables the timeout
    ("timeout 30m claude --print 'x' > out", True, 2),         # claude --print is a delegate
    ("timeout 20m env X=1 agy -p x", True, 0),
    ("cat > s.sh <<\\EOF\nnohup x &\nEOF", False, 0),       # <<\EOF delimiter
    # round 2
    ('bash -c "git commit -m \\"fix a & b\\""', False, 0),      # escaped quotes inside bash -c
    ('bash -c "echo \\"hi\\"" && git commit -m "a & b"', False, 0),
    ("timeout --kill-after 10s 60m bash gate.sh", True, 2),      # the duration is 60m, not 10s
    ("timeout --signal TERM 25m agy -p x", True, 0),
    ("echo $(( (flags & 1) == 0 ))", False, 0),                  # nested arithmetic
    ("timeout 30m nice -n 10 codex exec x </dev/null", True, 2), # delegate behind nice flags
    ("if timeout 10m bash gate.sh; then echo ok; fi", True, 0),
    # round 3
    ("timeout --kill-after 10s bash gate.sh", True, 2),          # no duration after the option value
    ("timeout --signal 9 bash gate.sh", True, 2),
    ("timeout 40m echo foo!claude", True, 0),                    # ! inside a word is not a command start
    ("! timeout 20m agy -p x", True, 0),
]
bad = 0
for cmd, bg, want in CASES:
    r = subprocess.run([sys.executable, G], input=json.dumps({"tool_input": {"command": cmd, "run_in_background": bg}}), capture_output=True, text=True)
    if r.returncode != want or (want == 2 and "run_in_background" not in r.stderr and "timeout" not in r.stderr) or (want == 0 and r.stderr): bad += 1; print("FAIL", want, r.returncode, bg, repr(cmd), r.stderr.strip())
for raw in ("not json", "{}", '{"tool_input": null}', '{"tool_input": {"command": 5}}'):  # malformed input fails open
    if subprocess.run([sys.executable, G], input=raw, capture_output=True, text=True).returncode != 0: bad += 1; print("FAIL fail-open", raw)
print("guard-detach: %d/%d ok" % (len(CASES) - bad, len(CASES))); sys.exit(1 if bad else 0)
