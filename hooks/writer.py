#!/usr/bin/env python3
"""Writer evidence shared by the commit and merge gates."""
import json, os, re, shlex, subprocess, sys, time, tempfile
import dsconfig, lane, projects

STATE = os.path.join(os.environ.get('XDG_STATE_HOME') or os.path.expanduser('~/.local/state'), 'model-guard')
def git(cwd, *args):
    return subprocess.check_output(['git', '-C', cwd] + list(args), text=True, stderr=subprocess.DEVNULL, timeout=10).strip()
def identity(cwd):
    if not cwd or '$' in cwd or '`' in cwd: return None, None
    try:
        url = git(cwd, 'remote', 'get-url', 'origin'); repo = re.split(r'[:/]', url.rstrip('/'))[-1].removesuffix('.git')
        return repo, git(cwd, 'branch', '--show-current') or None
    except Exception: return None, None
def default(): return 'gemini' if 'gemini' in dsconfig.get('agents') else dsconfig.get('roles')['implementer']
def rows(repo, branch, provider):
    try:
        with open(os.path.join(STATE, 'delegations.jsonl')) as f:
            result = []
            for line in f:
                try: r = json.loads(line)
                except ValueError: continue
                if isinstance(r, dict) and r.get('repo') == repo and r.get('branch') == branch and r.get('provider') in (('agy', 'delegate_agy', 'gemini') if provider == 'gemini' else (provider, 'delegate_' + provider)) and r.get('taskType') in ('file-edit', 'command-required'): result.append(r)
            return sorted(result, key=lambda r: r.get('time') if type(r.get('time')) in (int, float) else 0, reverse=True)
    except OSError: return []
def logged(repo, branch, provider): return any(r.get('status') in ('ran', 'background') for r in rows(repo, branch, provider))
def owner(repo, branch):
    try: return bool(json.load(open(os.path.join(STATE, 'writer-ok.json'))).get(repo + '#' + branch))
    except (OSError, ValueError, AttributeError): return False
def security(path):
    parts = path.lower().split('/'); name = parts[-1]
    return bool(set(parts[:-1]) & {'auth', 'security', 'secret', 'secrets', 'tenant', 'tenants', 'migration', 'migrations'} or name.startswith('.env') or re.search(r'auth|secret|token|crypt|password|tenant|migrat', name) or path in ('hooks/guard-secrets.py', 'hooks/guard-config.py', 'hooks/guard-prod.py', 'hooks/owner-approve.py'))
def reason_ok(reason, repo, branch, additions, deletions, paths, docs_lane=None):
    reason = reason.lower().strip()
    if re.match(r'^r30\b', reason): return type(additions) is int and type(deletions) is int and additions + deletions <= 20
    if re.match(r'^(gemini-down|gemini down)\b', reason):
        r = rows(repo, branch, default()); return bool(r and r[0].get('status') in ('crashed', 'timed_out') and 0 <= time.time() - (r[0].get('time') if type(r[0].get('time')) in (int, float) else 0) < 86400)
    if re.match(r'^owner\b', reason): return owner(repo, branch)
    if re.match(r'^security\b', reason):
        code = [p for p in paths if not lane.allowed(p, docs_lane) and not re.search(r'(^|/)(tests?|__tests__)(/|$)|(^|/)(test_|.*[._-]test\.)', p, re.I)]
        return bool(code) and all(security(p) for p in code)
    return False
def merge_check(d, review, pol, cwd=None):
    if projects.is_release(pol, d['baseRefName'], d['headRefName']): return None
    u = d['url'].rstrip('/').split('/'); repo, slug, n = u[-3], '/'.join(u[-4:-2]), u[-1]
    guidance = 'Accepted codes: r30, gemini-down, security, owner. For owner approval, the owner types: approve claude code %s %s. Security-sensitive work goes to Codex Terra first and needs no reason.' % (repo, d['headRefName'])
    if lane.pr_is_docs(slug, n, d['headRefOid'], pol.get('docs_lane'), cwd): return None
    writers = review.get('writer', []) if isinstance(review, dict) else []
    if not writers and isinstance(review, dict) and review.get('waived'):
        return None if not os.environ.get('CLAUDECODE') or owner(repo, d['headRefName']) else 'waived review needs owner Claude code approval. ' + guidance
    if not isinstance(writers, list) or not writers or not set(writers) <= {'claude', 'codex', 'gemini'}: return 'review must list code writers. ' + guidance
    if os.environ.get('CLAUDECODE') and any(not logged(repo, d['headRefName'], p) for p in writers if p in ('codex', 'gemini')): return 'writer has no logged writing run for this branch; start the delegate with a literal --cwd and a writing --task-type (file-edit or command-required). ' + guidance
    if 'claude' in writers and default() != 'claude':
        try:
            files = lane.pr_files(slug, n) if re.match(r'^security\b', review.get('writer_reason', '').strip(), re.I) else []
            paths = [p for f in files for p in (f['filename'], f.get('previous_filename')) if p]
            if len(files) >= lane.MAX_FILES: return 'PR file list is incomplete. ' + guidance
            if not reason_ok(review.get('writer_reason', ''), repo, d['headRefName'], d.get('additions'), d.get('deletions'), paths, pol.get('docs_lane')): return 'Claude writer reason does not verify. ' + guidance
        except Exception: return 'cannot verify Claude writer reason. ' + guidance
    return None
def job(cwd):
    repo, branch = identity(cwd); pol = projects.load().get(repo)
    if pol is None or not branch or branch in ('main', 'master', 'develop', pol.get('release_base')) or branch.startswith(pol.get('release_head') or '\0'): return None
    return repo, branch, pol
def working(cwd):
    cwd = git(cwd, 'rev-parse', '--show-toplevel')
    status = subprocess.check_output(['git', '-C', cwd, 'status', '--porcelain', '-z', '--untracked-files=all'], text=True, stderr=subprocess.DEVNULL, timeout=10); entries = status.split('\0'); paths = []; i = 0
    while i < len(entries) and entries[i]:
        s = entries[i]; paths.append(s[3:]); i += 1
        if 'R' in s[:2] or 'C' in s[:2]:
            if i < len(entries): paths.append(entries[i]); i += 1
    diff = git(cwd, 'diff', '--numstat', 'HEAD'); a = b = 0
    for line in diff.splitlines():
        x, y, _ = line.split('\t', 2)
        if not x.isdigit() or not y.isdigit(): return paths, None, None
        a += int(x); b += int(y)
    for p in paths:
        if os.path.isfile(os.path.join(cwd, p)) and not subprocess.run(['git','-C',cwd,'ls-files','--error-unmatch','--',p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            with open(os.path.join(cwd,p), 'rb') as f: a += len(f.read().splitlines())
    return paths, a, b
def registered(repo, branch):
    try: return json.load(open(os.path.join(STATE, 'writer-reasons.json'))).get(repo + '#' + branch, '')
    except (OSError, ValueError, AttributeError): return ''
def strip_comments(line):
    return re.sub(r"\"(?:\\.|[^\"\\])*\"|'[^']*'|(?<![^\s;&|()])#[^\n]*", lambda m: "" if m.group().startswith("#") else m.group(), line)

def command_tokens(command):
    command = command.replace('\\\n', '')
    lines = command.splitlines(); kept = []; delimiter = None
    for line in lines:
        if delimiter:
            if line.strip() == delimiter: delimiter = None
            continue
        line = strip_comments(line)
        kept.append(line)
        masked = re.sub(r"\"(?:\\.|[^\"\\])*\"|'[^']*'", lambda m: ' ' * len(m.group()), line)
        for m in re.finditer(r'(?<!<)<<(?!<)-?\s*([\"\']?)([\w-]+)\1', line):
            if masked[m.start():m.start()+2] == '<<': delimiter = m.group(2); break
    lx = shlex.shlex('\n'.join(kept).replace('\n', ';'), posix=True, punctuation_chars='();&|{}<>')
    lx.whitespace_split = True; lx.commenters = ""
    return list(lx)

def command_start(seg, current):
    i = 0
    while i < len(seg):
        w = seg[i]
        if w in ('if','then','else','elif','do','while','until','!') or re.match(r'^[A-Za-z_][A-Za-z0-9_]*=', w): i += 1; continue
        if w.isdigit() and i+1 < len(seg) and seg[i+1] in ('<','>','>>','>&','&>','&>>','>|','<&','<>'): i += 1; continue
        if w in ('<','>','>>','<<<','>&','&>','&>>','>|','<&','<>') and i+1 < len(seg): i += 2; continue
        if w in ('env','command','exec','nice','sudo','time','nohup','setsid','stdbuf','timeout'):
            i += 1
            while i < len(seg) and seg[i].startswith('-'):
                opt = seg[i]; i += 1
                if opt in ('-C','--chdir') and i < len(seg) and w == 'env': current = resolve(current, seg[i]); i += 1
                elif (opt in ('-u','--unset') and w == 'env' or opt == '-u' and w == 'sudo' or opt in ('-k','--kill-after','-s','--signal') and w == 'timeout' or opt == '-n' and w == 'nice' or opt in ('-o','-e','-i') and w == 'stdbuf') and i < len(seg): i += 1
                elif w == 'env' and opt.startswith('-C') and len(opt) > 2: current = resolve(current, opt[2:])
                elif w == 'env' and opt.startswith('--chdir='): current = resolve(current, opt.split('=',1)[1])
            if w == 'timeout' and i < len(seg): i += 1
            continue
        break
    return i, current

def resolve(base, path):
    return os.path.join(base, os.path.expanduser(path))

def commit_dir(command, cwd):
    if 'commit' not in command: return []
    try: tokens = command_tokens(command)
    except ValueError: return [cwd] if re.search(r'\bgit\b[^\n;|&]*\bcommit\b', command) else []
    current = cwd; stack = []; seg = []; found = []
    for token in tokens + [';']:
        if token and set(token) <= set(';&|(){}'):
            i, target = command_start(seg, current); args = seg[i:]
            if args and args[0] == 'cd':
                j = 1
                while j < len(args) and args[j] in ('--','-P','-L'): j += 1
                if j < len(args): current = resolve(current, args[j])
            elif args and os.path.basename(args[0]) == 'git':
                j = 1
                while j < len(args):
                    arg = args[j]
                    if arg == 'commit':
                        found.append(cwd if '$' in target or '`' in target else target); break
                    if arg in ('-C','--work-tree') and j+1 < len(args): target = resolve(target, args[j+1]); j += 2; continue
                    if arg.startswith('-C') and len(arg)>2: target = resolve(target,arg[2:]); j += 1; continue
                    if arg.startswith('--work-tree='): target = resolve(target,arg.split('=',1)[1]); j += 1; continue
                    if arg in ('-c','--git-dir','--namespace','--config-env') and j+1 < len(args): j += 2; continue
                    if arg.startswith('-'): j += 1; continue
                    break
            seg = []
            for char in token:
                if char == '(': stack.append(current)
                elif char == ')' and stack: current = stack.pop()
        else: seg.append(token)
    return found
def main():
    if sys.argv[1:2] == ['register']:
        import argparse
        p = argparse.ArgumentParser(); p.add_argument('register'); p.add_argument('code'); p.add_argument('--cwd', default=os.getcwd()); x = p.parse_args()
        j = job(x.cwd)
        if not j: raise ValueError('not a job checkout')
        paths, a, b = working(x.cwd)
        if not reason_ok(x.code, j[0], j[1], a, b, paths, j[2].get('docs_lane')): raise ValueError('reason does not verify')
        os.makedirs(STATE, exist_ok=True); path = os.path.join(STATE, 'writer-reasons.json')
        try: data = json.load(open(path))
        except (OSError, ValueError): data = {}
        if not isinstance(data, dict): data = {}
        data[j[0] + '#' + j[1]] = x.code
        with tempfile.NamedTemporaryFile(mode='w', dir=STATE, delete=False) as f:
            tmp = f.name; json.dump(data, f)
        os.replace(tmp, path)
        return
    try:
        ev = json.load(sys.stdin)
        targets = commit_dir((ev.get('tool_input') or {}).get('command', ''), ev.get('cwd') or os.getcwd())
    except Exception:
        return
    for cwd in targets:
        j = job(cwd)
        if not j: continue
        if os.path.exists(git(cwd, 'rev-parse', '--path-format=absolute', '--git-path', 'MERGE_HEAD')): continue
        paths, a, b = working(cwd)
        if paths and all(lane.allowed(p, j[2].get('docs_lane')) for p in paths): continue
        if default() == 'claude' or any(logged(j[0], j[1], p) for p in ('gemini', 'codex')) or reason_ok(registered(*j[:2]), *j[:2], a, b, paths, j[2].get('docs_lane')): continue
        raise ValueError('delegate with --cwd or run python3 %s register <code> --cwd <dir>' % __file__)
if __name__ == '__main__':
    try: main()
    except Exception as e:
        print('writer: %s' % e, file=sys.stderr); sys.exit(2)
