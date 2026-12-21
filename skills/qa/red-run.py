#!/usr/bin/env python3
"""red-run: prove a check can fail, and restore by file copy (never git: the Codex QA sandbox cannot write .git).
  red-run.py --file <path> --old <text> --new <text> [--scratch <dir>] -- <check command and args>
Copies <path> to a pristine copy in the scratch dir, replaces <old> with <new> once, runs the check, restores from the copy and compares bytes.
Prints `check exit: N`, then `RESTORED <path>` or `NOT RESTORED <path>`. A scratch dir it made itself (no --scratch) is removed after a restore; on NOT RESTORED it stays, with the pristine copy in it. Exit 0 only when the check failed (red) AND the file is restored; 1 otherwise.
Put the call in a checked-in script so the tester never retypes the quoting."""
import argparse, filecmp, os, shutil, subprocess, sys, tempfile

def main(argv):
    if "--" not in argv: print("red-run: end the options with -- then the check command"); return 2
    i = argv.index("--"); cmd = argv[i + 1:]
    p = argparse.ArgumentParser(prog="red-run"); p.add_argument("--file", required=True); p.add_argument("--old", required=True); p.add_argument("--new", required=True); p.add_argument("--scratch")
    a = p.parse_args(argv[:i])
    if not cmd: print("red-run: no check command after --"); return 2
    txt = open(a.file, encoding="utf-8", errors="surrogateescape").read()
    if txt.count(a.old) != 1: print("red-run: --old must occur exactly once in %s (found %d)" % (a.file, txt.count(a.old))); return 2
    scratch = a.scratch or tempfile.mkdtemp(prefix="red-run-"); os.makedirs(scratch, exist_ok=True)
    pristine = os.path.join(scratch, "pristine-" + os.path.basename(a.file)); shutil.copy2(a.file, pristine)
    try:
        open(a.file, "w", encoding="utf-8", errors="surrogateescape").write(txt.replace(a.old, a.new, 1))
        rc = subprocess.run(cmd).returncode
    finally:
        shutil.copy2(pristine, a.file)
    print("check exit: %d" % rc)
    restored = filecmp.cmp(pristine, a.file, shallow=False)
    print(("RESTORED " if restored else "NOT RESTORED ") + a.file)
    if not a.scratch and restored: shutil.rmtree(scratch, ignore_errors=True)  # our own scratch goes; a NOT RESTORED run keeps the pristine copy for repair
    return 0 if (rc != 0 and restored) else 1

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
