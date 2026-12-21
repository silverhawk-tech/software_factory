#!/usr/bin/env python3
"""Self-check for red-run.py. Run: python3 skills/qa/test_red_run.py"""
import os, subprocess, sys, tempfile
T = os.path.join(os.path.dirname(os.path.abspath(__file__)), "red-run.py"); _TMP = tempfile.TemporaryDirectory(); d = _TMP.name; failed = 0  # removed when the run ends
f = os.path.join(d, "t.txt"); open(f, "w").write("good\n")
chk = [sys.executable, "-c", "import sys; sys.exit(1 if 'bad' in open(sys.argv[1]).read() else 0)", f]
def rr(*a, cmd=chk): return subprocess.run([sys.executable, T, "--file", f, "--scratch", d + "/s", *a, "--", *cmd], capture_output=True, text=True)
def check(n, got, want):
    global failed; failed += got != want; print("PASS" if got == want else "FAIL", n, "expected", want, "got", got)
r = rr("--old", "good", "--new", "bad"); check("red run: check fails, file restored, exit 0", (r.returncode, "check exit: 1" in r.stdout, "\nRESTORED" in "\n" + r.stdout, open(f).read()), (0, True, True, "good\n"))
r = rr("--old", "good", "--new", "fine"); check("mutation the check does not catch: exit 1 (never seen red)", (r.returncode, open(f).read()), (1, "good\n"))
r = rr("--old", "absent", "--new", "x"); check("old text not found: exit 2, file untouched", (r.returncode, open(f).read()), (2, "good\n"))
r = rr("--old", "good", "--new", "bad", cmd=[sys.executable, "-c", "import os,sys; open(sys.argv[1],'w').write('other\\n'); sys.exit(1)", f]); check("check that rewrites the file is still restored", (r.returncode, open(f).read()), (0, "good\n"))
own = os.path.join(d, "own-tmp"); os.mkdir(own)  # no --scratch: the scratch dir red-run makes goes once the file is restored
r = subprocess.run([sys.executable, T, "--file", f, "--old", "good", "--new", "bad", "--", *chk], capture_output=True, text=True, env=dict(os.environ, TMPDIR=own)); check("own scratch removed after a restore", (r.returncode, os.listdir(own), open(f).read()), (0, [], "good\n"))
sys.exit(1 if failed else 0)
