#!/usr/bin/env python3
"""Self-check for guard-config and the test-only DEV_SKILLS_CONFIG override. Run: python3 hooks/test_guard_config.py"""
import testtmp  # first: a private temp root for this run, removed on exit (hooks/testtmp.py)
import json, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "guard-config.py")
home = tempfile.mkdtemp(prefix="gc-")
ENV = dict(TMPDIR=os.environ["TMPDIR"], PATH=os.environ["PATH"], HOME=home)
C = "~/.config/dev-skills/config.json"
fails = 0
os.makedirs(os.path.join(home, ".config/dev-skills")); os.symlink(os.path.join(home, ".config/dev-skills"), os.path.join(home, "lnk"))
def run(payload, env=ENV):
    return subprocess.run([sys.executable, GUARD], input=json.dumps(payload), capture_output=True, text=True, env=env).returncode
def bash(c): return run({"tool_name": "Bash", "tool_input": {"command": c}})
def check(name, got, want):
    global fails
    ok = got == want; fails += not ok
    print("PASS" if ok else "FAIL", name, "want", want, "got", got)
for c in ["python3 hooks/dsconfig.py repos manager alpha on", "python3 hooks/dsconfig.py repos manager alpha off", "python3 hooks/stationrepos.py manager alpha on", "cd ~/.config/dev-skills && cp /tmp/config.json .", "python3 hooks/dsconfig.py </dev/null configure --yes", "sed -i 's/foo;bar/baz/' ~/.config/dev-skills/config.json", "git -C ~/.config/dev-skills checkout config.json", "bash \"./install.sh\" --configure --yes", "python3 hooks/dsconfig.py \"configure\" --yes", "python3 hooks/dsconfig.py 'configure'", "python3 hooks/dsconfig.py configure 2>1 --dry-run", "python3 hooks/dsconfig.py configure --yes> --dry-run", "python3 hooks/dsconfig.py configure --yes 2> --dry-run", "python3 hooks/dsconfig.py configure --yes 2>/tmp/--dry-run", "python3 hooks/dsconfig.py configure --dry-run", "python3 hooks/dsconfig.py configure --yes", "python3 \"hooks/dsconfig.py\" configure", "./install.sh --configure --dry-run", "./install.sh --configure --yes", "printf '\\n\\n' | python3 hooks/dsconfig.py configure", f"python3 -c \"print('x', file=open('{home}/.config/dev-skills/config.json', 'rt+'))\"", "python3 hooks/dsconfig.py configure; echo --dry-run", "python3 \"hooks/dsconfig.py\" configure", f"python3 -c \"print('x', file=open('{home}/.config/dev-skills/config.json', 'r+'))\"", "printf '\\n\\n' | python3 hooks/dsconfig.py configure", "./install.sh --configure --yes", "python3 -c \"from pathlib import Path; Path('~/.config/dev-skills/config.json').expanduser().unlink()\"", "cd ~/.config && rm -rf dev-skills", f"python3 -c \"open('{home}/lnk/config.json','w').write('{{}}')\"", f"cp --target-directory=$HOME/.config/dev-skills /tmp/config.json", f"echo x>{C}", "rm -rf ~/.config", f"echo x > {home}/lnk/config.json", f"echo x > {C}", f"echo x >> {C}", f"echo x >{C}", f"echo '{{}}' | tee {C}", f"sed -i s/a/b/ {C}", f"cp /tmp/x {C}", f"mv /tmp/x {C}",
          f"install -m600 /tmp/x {C}", f"cp -t ~/.config/dev-skills /tmp/x", f"rm {C}", f"truncate -s0 {C}",
          f"cd ~/.config/dev-skills && echo x > config.json", f"cd ~/.config/dev-skills && sed -i s/a/b/ config.json",
          f"f={C}; echo x > $f", f"echo x > $HOME/.config/dev-skills/config.json", f"echo x > \"$XDG_CONFIG_HOME/dev-skills/config.json\"",
          f"python3 -c \"open('{C}','w').write('x')\"", f"python3 - <<'E'\nimport os\nopen(os.path.expanduser('{C}'),'w').write('x')\nE",
          "ed -s ~/.config/dev-skills/config.json <<< w", "mv ~/.config/dev-skills ~/.config/old", "git -C ~/.config/dev-skills checkout config.json", f"echo x > $DEV_SKILLS_CONFIG", f"dd if=/tmp/x of={C}", f"ln -sf /tmp/x {C}", "bash -c \"chmod 777 /tmp/dir ~/.config/dev-skills\"", "bash -c \"chmod 777 dir ~/.config/dev-skills\"", "bash -c \"chmod 777 $dir ~/.config/dev-skills\"", "bash -c \"find ~ -path ~/.config/dev-skills -exec chmod 777 {} +\"", "bash -c \"for d in ~/.config/dev-skills; do chmod 777 $d; done\"", "sh -c \"for d in $HOME/.config/dev-skills; do rmdir $d; done\"", "bash -c \"chmod 777 ~/.config/dev-skills\"", "sh -c 'chmod -R 000 $HOME/.config/dev-skills'", "python3 -c 'import os; os.system(\"chmod 777 ~/.config/dev-skills\")'", "bash -c \"rmdir ~/.config/dev-skills\"", f"python3 -c \"import shutil; shutil.rmtree('{home}/lnk')\"", f"python3 -c \"import os; os.chmod('{home}/lnk', 0o777)\"", f"cd {home}/lnk && python3 -c \"open('config.json','w').write('x')\"", "python3 -c \"from shutil import rmtree; rmtree('~/.config/dev-skills')\"", "node -e \"require('fs').chmodSync(process.env.HOME+'/.config/dev-skills', 0o777)\"", "python3 -c \"import os; os.chown(os.path.expanduser('~/.config/dev-skills'), 0, 0)\"", "python3 -c \"import os; os.rmdir(os.path.expanduser('~/.config/dev-skills'))\"", "python3 -c \"import os; open(os.environ['DEV_SKILLS_CONFIG'],'w').write('x')\"", "python3 -c \"import os; os.chmod('~/.config/dev-skills', 0o777)\"", "python3 -c \"from pathlib import Path; (Path('~/.config/dev-skills')/'config.json').write_text('x')\"", "cd ~/.config/dev-skills && python3 -c \"open('config.json','w').write('x')\"", "python3 -c \"import os; open(os.path.join(os.path.expanduser('~/.config/dev-skills'), 'config.json'), 'w').write('x')\"", "python3 -c \"import shutil; shutil.copy('/tmp/x', '~/.config/dev-skills')\"", "python3 -c \"import shutil; shutil.rmtree('~/.config/dev-skills')\""]:
    check("blocks " + c.replace("\n", "\\n")[:60], bash(c), 2)
for c in [f"cat {C}", f"jq .trusted_owners {C}", f"cp {C} /tmp/backup", f"cat {C} > /tmp/out", "python3 hooks/dsconfig.py show", "ls ~/.config/dev-skills",
          "echo hi > /tmp/x", "sed -i s/a/b/ README.md", "cd ~/.config/dev-skills && cat config.json", f"cat {C} | python3 -c 'print(\"write\")'", "rm -rf ~/.config/other", f"git diff -- {C}", "echo '{}' > /tmp/dev-skills/config.json", "python3 hooks/dsconfig.py get trusted_owners", f"python3 -c \"print(open('{home}/.config/dev-skills/config.json').read())\" > /tmp/out.txt", "python3 hooks/dsconfig.py show", f"python3 -c \"print(open('{home}/.config/dev-skills/config.json').read())\"", f"python3 -c 'print(\"write\")' {C}",
          "python3 - <<'E'\nopen('docs/p12.md','w').write('folders ~/.local/share/dev-skills and ~/.config/dev-skills')\nE", "python3 -c \"open('a.md','w').write('see ~/.config/dev-skills')\"", "sed -i 's#old#~/.config/dev-skills#' docs/x.md", "git commit -m 'reset ~/.config/dev-skills folder'", "git commit -m 'clean up ~/.config/dev-skills'", "python3 -c \"open('a.md','w').write('do not remove ~/.config/dev-skills')\""]:
    check("allows " + c, bash(c), 0)
for tool, key in [("Write", "file_path"), ("Edit", "file_path"), ("NotebookEdit", "notebook_path")]:
    check(tool + " config", run({"tool_name": tool, "tool_input": {key: os.path.join(home, ".config/dev-skills/config.json")}}), 2)
os.makedirs(os.path.join(home, ".local/state/model-guard"))
os.symlink(os.path.join(home, "alternate.json"), os.path.join(home, ".local/state/model-guard/writer-ok.json"))
D = "~/.config/dev-skills"
for c in [a for f in ("config.json", "station-repos.json") for a in (f"sh -c 'cp x {D}/{f}'", f"bash -c 'echo hi > {D}/{f}'")] + [f'bash -c "rm -rf {D}"', f"bash -c 'mv {D} /tmp/x'", f"bash -lc 'rm -rf {D}'", f"timeout 5 bash -c 'rm -rf {D}'", "bash -c 'rm -rf ~/.config'", f"find {D} -delete"]:
    check("blocks issue 193 " + c, bash(c), 2)
for c in [f"echo 'bash -c rm -rf the {D}'", f"git commit -m 'block bash -c rm in {D}'", f"bash -c 'cat {D}/config.json'", f"find {D} -name '*.json'"]:
    check("allows issue 193 " + c, bash(c), 0)
check("symlinked writer approval permits unrelated command",bash("echo ok"), 0)
check("symlinked writer approval remains protected", bash("echo x > ~/.local/state/model-guard/writer-ok.json"), 2)
os.unlink(os.path.join(home, ".local/state/model-guard/writer-ok.json"))
check("Write other file", run({"tool_name": "Write", "tool_input": {"file_path": os.path.join(home, "x.json")}}), 0)
check("apply_patch config", run({"tool_name": "apply_patch", "tool_input": {"command": "*** Begin Patch\n*** Update File: " + os.path.join(home, ".config/dev-skills/config.json") + "\n*** End Patch"}}), 2)
check("Write via symlink", run({"tool_name": "Write", "tool_input": {"file_path": os.path.join(home, "lnk/config.json")}}), 2)
check("apply_patch move onto config", run({"tool_name": "apply_patch", "tool_input": {"command": "*** Update File: /tmp/s\n*** Move to: " + os.path.join(home, ".config/dev-skills/config.json")}}), 2)
cfgdir = os.path.join(home, ".config/dev-skills")
check("relative write uses the payload cwd", run({"tool_name": "Bash", "cwd": cfgdir, "tool_input": {"command": "echo '{}' > config.json"}}), 2)
check("relative write elsewhere is fine", run({"tool_name": "Bash", "cwd": home, "tool_input": {"command": "echo '{}' > config.json"}}), 0)
check("bad stdin", subprocess.run([sys.executable, GUARD], input="nope", capture_output=True, text=True, env=ENV).returncode, 0)
# DEV_SKILLS_CONFIG is ignored outside tests
sys.path.insert(0, HERE); import dsconfig
tmpcfg = os.path.join(tempfile.mkdtemp(), "config.json")
def cp(env): 
    return subprocess.run([sys.executable, "-c", "import sys;sys.path.insert(0,%r);import dsconfig;print(dsconfig.config_path())" % HERE], capture_output=True, text=True, env=dict(ENV, **env)).stdout.strip()
default = os.path.join(home, ".config/dev-skills/config.json")
check("override ignored without test mode", cp({"DEV_SKILLS_CONFIG": tmpcfg}), default)
check("override ignored outside temp dir", cp({"DEV_SKILLS_CONFIG": "/etc/x.json", "DEV_SKILLS_TEST_MODE": "1"}), default)
check("override honoured in test mode", cp({"DEV_SKILLS_CONFIG": tmpcfg, "DEV_SKILLS_TEST_MODE": "1"}), tmpcfg)
for c in ["cp /tmp/writer-ok.json ~/.local/state/model-guard", "mv /tmp/writer-ok.json ~/.local/state/model-guard", "install /tmp/writer-ok.json ~/.local/state/model-guard", "ln /tmp/writer-ok.json ~/.local/state/model-guard", "cp -t ~/.local/state/model-guard /tmp/writer-ok.json", "cd ~/.local/state/model-guard && echo x > writer-ok.json", "f=~/.local/state/model-guard/writer-ok.json; echo x > $f", 'echo x > "$XDG_STATE_HOME/model-guard/writer-ok.json"']:
    check("writer approval blocked " + c, bash(c), 2)
for c in ["cat ~/.local/state/model-guard/log", "rm ~/.local/state/model-guard/other", "python3 hooks/delegation-log.py reconcile"]:
    check("other state work allowed " + c, bash(c), 0)
sys.exit(1 if fails else 0)
