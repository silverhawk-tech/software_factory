#!/usr/bin/env python3
"""Checks for the writer gate."""
import testtmp
import json, os, subprocess, sys, tempfile

home = tempfile.mkdtemp(prefix='writer-')
env = dict(PATH=os.environ['PATH'], TMPDIR=os.environ['TMPDIR'], HOME=home, CLAUDECODE='1')
guard = os.path.join(os.path.dirname(__file__), 'guard-config.py')
path = os.path.join(home, '.local/state/model-guard/writer-ok.json')
payload = {'tool_name': 'Write', 'tool_input': {'file_path': path}}
result = subprocess.run([sys.executable, guard], input=json.dumps(payload), text=True, capture_output=True, env=env)
print('PASS' if result.returncode == 2 else 'FAIL', 'writer approval is protected')
failures = int(result.returncode != 2)

# Exercise parsing independently of the checkout policy: these commands must
# identify the checkout where the eventual commit will run.
import writer
for command, expected in [
    ('git commit -m x', '/tmp/job'),
    ('git -C /tmp/other commit -m x', '/tmp/other'),
    ('cd /tmp/other && git commit -m x', '/tmp/other'),
    ('git -c user.name=x commit -m x', '/tmp/job'),
    ('(cd /tmp/other && git commit -m x)', '/tmp/other'),
    ("cat > script <<'END'\nhello\nEND\ngit commit -m x", '/tmp/job'),
    ('git status', None),
]:
    actual = writer.commit_dir(command, '/tmp/job')
    ok = actual == ([expected] if expected else [])
    print('PASS' if ok else 'FAIL', 'commit command:', command.splitlines()[0], actual)
    failures += not ok

for reason, additions, paths, expected in [
    ('r30', 20, ['src/a.py'], True),
    ('r30', 21, ['src/a.py'], False),
    ('anything', 1, ['src/a.py'], False),
    ('security', 21, ['src/auth/login.py', 'tests/test_login.py'], True),
    ('security', 21, ['src/auth/login.py', 'src/app.py'], False),
    ('security', 1, ['tests/test_auth.py'], False),
]:
    actual = writer.reason_ok(reason, 'fixture', 'feature', additions, 0, paths)
    ok = actual == expected
    print('PASS' if ok else 'FAIL', 'reason:', reason, additions, paths)
    failures += not ok


import time, shutil
import testcfg
from pathlib import Path

D = Path(tempfile.mkdtemp()); repo = D / 'repo'; state = D / 'state'; state.mkdir()
cfg = testcfg.use_fixture_policy(); hooks = Path(__file__).resolve().parent
baseenv = dict(PATH=str(D) + os.pathsep + os.environ['PATH'], TMPDIR=os.environ['TMPDIR'], HOME=str(D), XDG_STATE_HOME=str(state), DEV_SKILLS_CONFIG=cfg, DEV_SKILLS_TEST_MODE='1')
def git(*args):
    return subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c', 'user.email=test@example.com', *args], check=True, capture_output=True, text=True).stdout.strip()
subprocess.run(['git', 'init', '-q', '-b', 'feat/x', str(repo)], check=True)
git('remote', 'add', 'origin', 'git@github.com:example-org/example-app.git')
(repo / 'base.py').write_text('base\n'); git('add', '.'); git('commit', '-qm', 'base'); git('update-ref', 'refs/remotes/origin/develop', 'HEAD')
(repo / 'code.py').write_text('x\n'); git('add', '.'); git('commit', '-qm', 'change'); sha = git('rev-parse', 'HEAD')
pr = dict(headRefOid=sha, url='https://github.com/example-org/example-app/pull/5', statusCheckRollup=[dict(name=x, conclusion='SUCCESS') for x in ('gates', 'ci-required')], baseRefName='develop', headRefName='feat/x', state='OPEN', isDraft=False, additions=1, deletions=0)
(D / 'gh').write_text('#!/bin/sh\ncase "$1 $2" in\n "pr view") cat "$FAKE_PR";;\n "api --paginate") cat "$FAKE_FILES";;\n *) exit 1;;\nesac\n'); (D / 'gh').chmod(0o755)
baseenv.update(FAKE_PR=str(D / 'pr.json'), FAKE_FILES=str(D / 'files.json'))
(D / 'files.json').write_text(json.dumps({'filename':'code.py'})+'\n')
evfile = D / 'review.txt'; evfile.write_text('No findings\nPASS\n')
mg = state / 'model-guard'; mg.mkdir(exist_ok=True)
def writepr(): (D / 'pr.json').write_text(json.dumps(pr))
def run(hook, args=(), event=None, claude=True, cwd=repo):
    e = dict(baseenv)
    if claude: e['CLAUDECODE'] = '1'
    p = subprocess.run([sys.executable, str(hooks / hook), *map(str,args)], input=json.dumps(event) if event is not None else None, text=True, capture_output=True, env=e, cwd=cwd)
    return p.returncode

def check(name, got, want):
    global failures
    ok = got == want; failures += not ok
    print('PASS' if ok else 'FAIL', name, 'expected', want, 'got', got)
def clear():
    for p in mg.iterdir():
        if p.is_file(): p.unlink()
def commit(): return run('writer.py', event={'tool_input':{'command':'git commit -m x'}, 'cwd':str(repo)})
def reg(reason): return run('writer.py', ['register', reason, '--cwd', repo])
def rows(*rs): (mg / 'delegations.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rs))
def row(provider='agy', status='ran', branch='feat/x', age=0, task='file-edit'):
    return dict(provider=provider, status=status, repo='example-app', branch=branch, time=time.time()-age, taskType=task)
def change(path, lines):
    p=repo / path; p.parent.mkdir(parents=True, exist_ok=True); p.write_text('x\n'*lines)
def remove(path):
    p=repo / path
    if p.exists(): p.unlink()
for raw in ('{bad', json.dumps({'tool_input': ['odd']})):
    p = subprocess.run([sys.executable, str(hooks / 'writer.py')], input=raw, text=True, capture_output=True, env=baseenv, cwd=repo)
    check('invalid input allows Bash', p.returncode, 0)
p = subprocess.run([sys.executable, str(hooks / 'writer.py'), 'register', 'invalid', '--cwd', str(repo)], text=True, capture_output=True, env=baseenv, cwd=repo)
check('register error reports message', (p.returncode, bool(p.stderr.strip())), (2, True))
change('new/code.py', 1)
check('commit no run or reason', commit(), 2)
git('remote','set-url','origin','git@github.com:o/Unknown.git'); check('commit non-job',commit(),0); git('remote','set-url','origin','git@github.com:example-org/example-app.git')
git('checkout','-qb','develop'); check('commit base branch',commit(),0); git('checkout','-q','feat/x')
(repo / '.git/MERGE_HEAD').write_text(sha+'\n'); check('commit merge in progress',commit(),0); (repo / '.git/MERGE_HEAD').unlink()
remove('new/code.py'); change('README.md',1); check('commit docs only',commit(),0); remove('README.md'); change('new/code.py',1)
for provider in ('codex','agy'):
    rows(row(provider)); check('commit logged '+provider,commit(),0)
rows(row(task='read-only')); check('commit read-only run',commit(),2)
rows(row(branch='feat/other')); check('commit other branch run',commit(),2)
clear(); change('new/code.py',20); check('register r30 20 untracked in new folder',reg('r30'),0); check('commit r30 20',commit(),0)
change('new/code.py',21); check('register r30 21 untracked',reg('r30'),2); check('commit r30 now 21',commit(),2)
clear(); rows(row(status='crashed')); check('register fresh gemini-down',reg('gemini-down'),0); check('commit gemini-down',commit(),0)
clear(); rows(row(status='crashed',age=86401)); check('register stale gemini-down',reg('gemini-down'),2)
clear(); rows(row(status='crashed',age=20),row(status='ran')); check('register successful latest gemini-down',reg('gemini-down'),2)
clear(); remove('new/code.py'); change('src/auth/login.py',1); check('register security only',reg('security'),0); check('commit security only',commit(),0); change('src/app.py',1); check('register security mixed',reg('security'),2); check('commit security mixed',commit(),2)
clear(); check('register owner absent',reg('owner'),2)
def approval(event): return run('owner-approve.py',event=event)
for msg in ('please approve claude code example-app feat/x','> approve claude code example-app feat/x'):
    clear(); approval({'prompt':msg}); check('owner rejects '+msg, (mg/'writer-ok.json').exists(),False)
clear(); approval({'prompt':'approve claude code example-org/example-app feat/x'}); check('owner whole message',reg('owner'),0); check('commit owner',commit(),0)
clear(); q='Approve Claude code on example-app feat/x?'; approval({'tool_name':'AskUserQuestion','tool_response':{'answers':{q:'Approve'},'questions':[{'question':q,'options':[{'label':'Approve'},{'label':'Not now'}]}]}}); check('owner dialog',reg('owner'),0)
remove('src/auth/login.py'); remove('src/app.py'); change('new/code.py',23); clear(); check('replay 232 commit 23 lines',commit(),2)
# The receipt must use the delegate's worktree rather than the caller's cwd.
other=D/'other'; subprocess.run(['git','-C',str(repo),'worktree','add','-qb','feat/other',str(other)],check=True)
run('delegation-log.py',event={'tool_name':'Bash','cwd':str(repo),'tool_input':{'command':f'ai-delegator delegate codex --cwd {other} --task-type file-edit'}})
receipt=json.loads((mg/'delegations.jsonl').read_text().splitlines()[-1]); check('delegation worktree identity',(receipt['repo'],receipt['branch']),('example-app','feat/other'))
clear(); writepr()
def records(review): (mg/'stage-records.json').write_text(json.dumps({'example-app#'+pr['headRefOid']:{'review':review,'qa':{},'owner':{}}}))
def merge(review, claude=True):
    writepr(); records(review)
    return run('guard-merge.py',event={'tool_input':{'command':'gh pr merge 5 '+('--merge' if pr['baseRefName']=='main' else '--squash')+' --match-head-commit '+pr['headRefOid']}},claude=claude)
def review(writers, reason='', claude=True, by='gemini'):
    writepr(); return run('stage-record.py',['record','review','5','--sha',pr['headRefOid'],'--writer',writers,'--writer-reason',reason,'--by',by,'--evidence',evfile],claude=claude)
def both(name,writers,reason,want,claude=True,by='gemini'):
    check(name+' record',review(writers,reason,claude,by),want)
    check(name+' merge',merge({'writer':writers.split(','),'writer_reason':reason},claude),want)
clear(); both('free text claude','claude','because',2)
check('old record no writer merge',merge({}),2)
for provider in ('gemini','codex'):
    clear(); both(provider+' no log inside',provider,'',2,True,'claude')
    both(provider+' no log outside',provider,'',0,False,'claude')
clear(); rows(row('codex')); both('codex logged','codex','',0,True,'gemini')
clear(); rows(row('agy')); both('mixed writers still check claude','gemini,claude','',2,True,'codex')
clear(); pr['additions']=20; both('r30 live 20','claude','r30',0)
pr['headRefOid']='b'*40; pr['additions']=21; both('r30 larger new head','claude','r30',2)
pr['additions']=23; both('replay 232 merge','claude','',2)
pr['baseRefName']='main'; check('release skipped merge writer gate',merge({}),0); check('release skipped record writer gate',review('claude',''),0)
pr['baseRefName']='develop'; check('codex reviewing codex refused',review('codex','',False,'codex'),2)
# Additional writer and delegation acceptance cases.
for cmd, expected in [
    ('# comment\ngit commit', [str(repo)]),
    ('echo ${#x}; git commit -m x', [str(repo)]),
    ('echo "a"#; git commit -m x', [str(repo)]),
    ('sudo -u bob git commit', [str(repo)]),
    *[(x + ' git commit', [str(repo)]) for x in ('2>&1', '&>/dev/null', '&>>/dev/null', '>|/tmp/x', '<&0', '<>/tmp/x', 'env -i', 'sudo -n')],
    ('env -C/tmp git commit', ['/tmp']),
    ('echo ok;# note\ngit commit', [str(repo)]),
    ('git \\\ncommit', [str(repo)]),
    ('cat <<< value; git commit', [str(repo)]),
    ('echo "<<"; git commit', [str(repo)]),
    ('git -C /tmp commit; git commit', ['/tmp', str(repo)]),
    ('if true; then timeout -k 2 10 env -C /tmp nohup git commit; fi', ['/tmp']),
    ('cd -- /tmp && cd -P x && git --work-tree y commit', ['/tmp/x/y']),
    ('> /tmp/out exec git -C "$DIR" commit', [str(repo)]),
    ('git -C ~/commit-test commit', [os.path.expanduser('~/commit-test')]),
]: check('parse '+cmd.splitlines()[0], writer.commit_dir(cmd, str(repo)), expected)
clear(); rows(row('agy')); both('gemini logged','gemini','',0,True,'codex')
clear(); rows(row(status='crashed')); both('gemini down fresh','claude','gemini-down',0)
clear(); rows(row(status='crashed',age=86401)); both('gemini down stale','claude','gemini-down',2)
clear(); (D/'files.json').write_text(json.dumps({'filename':'src/auth/login.py'})+'\n'); both('security reason','claude','security',0)
(D/'files.json').write_text(json.dumps({'filename':'src/app.py'})+'\n'); both('security reason rejected','claude','security',2)
clear(); both('owner absent','claude','owner',2)
approval({'prompt':'approve claude code example-app feat/x'}); both('owner approved','claude','owner',0)
clear(); check('waived inside',merge({'waived':True}),2); check('waived outside',merge({'waived':True},False),0)
clear(); rows(dict(row(status='crashed'),time='bad')); check('invalid timestamp',reg('gemini-down'),2)
for data in ('broken', '"string"', '[]'):
    clear(); (mg/'writer-reasons.json').write_text(data); change('new/code.py',1); check('corrupt reasons '+data,reg('r30'),0)
clear()
for command, expected in [('echo codex exec hi',False),('printf agy -p x',False),('timeout 5 codex exec -sworkspace-write -C'+str(other)+' x',True),('cd '+str(other)+' && agy -p x --mode accept-edits',True),('codex exec -C$WHERE -sworkspace-write x',True)]:
    before = len((mg/'delegations.jsonl').read_text().splitlines()) if (mg/'delegations.jsonl').exists() else 0
    run('delegation-log.py',event={'tool_name':'Bash','cwd':str(repo),'tool_input':{'command':command}})
    after = len((mg/'delegations.jsonl').read_text().splitlines()) if (mg/'delegations.jsonl').exists() else 0
    check('delegation '+command,after-before,int(expected))
    if expected:
        rec=json.loads((mg/'delegations.jsonl').read_text().splitlines()[-1]); check('delegation branch '+command,rec['branch'],None if '$' in command else 'feat/other')
run('delegation-log.py',event={'tool_name':'mcp__ai-delegator__delegate_codex','cwd':str(repo),'tool_input':{'cwd':str(other),'taskType':'file-edit'}})
check('MCP delegate cwd',json.loads((mg/'delegations.jsonl').read_text().splitlines()[-1])['branch'],'feat/other')
clear(); change('new/code.py',23)
check('second commit blocked',run('writer.py',event={'cwd':str(repo),'tool_input':{'command':'git -C /tmp commit; git commit'}}),2)
pr['headRefOid']=sha
(D/'files.json').write_text(json.dumps({'filename':'README.md'})+'\n')
check('docs lane under Claude Code',merge({'writer':['gemini']}),0)
check('docs lane record under Claude Code',review('gemini','',True,'codex'),0)
check('security excludes policy docs',writer.reason_ok('security','fixture','feature',1,0,['src/auth/a.py','notes.txt'],{'allow':['notes.txt']}),True)
(D/'files.json').write_text(json.dumps({'filename':'code.py'})+'\n')
(D/'claude-config.json').write_text(json.dumps({'projects_file':testcfg.FIXTURE,'agents':['claude']}))
oldcfg=baseenv['DEV_SKILLS_CONFIG']; baseenv['DEV_SKILLS_CONFIG']=str(D/'claude-config.json')
check('Claude only commit',commit(),0); both('Claude only review','claude','',0,False,'codex')
baseenv['DEV_SKILLS_CONFIG']=oldcfg
(D/'bad-policy.json').write_text('{bad')
(D/'bad-config.json').write_text(json.dumps({'projects_file':str(D/'bad-policy.json')}))
baseenv['DEV_SKILLS_CONFIG']=str(D/'bad-config.json'); check('invalid policy blocks commit',commit(),2); baseenv['DEV_SKILLS_CONFIG']=oldcfg
policy = json.loads(Path(testcfg.FIXTURE).read_text()); policy['example-app']['stages'] = ['qa']
(D/'policy.json').write_text(json.dumps(policy)); (D/'config.json').write_text(json.dumps({'projects_file':str(D/'policy.json')}))
baseenv['DEV_SKILLS_CONFIG'] = str(D/'config.json')
check('merge without review stage', merge(None), 0)
sys.exit(bool(failures))
