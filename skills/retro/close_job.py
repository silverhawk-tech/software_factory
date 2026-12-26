#!/usr/bin/env python3
"""File job-retro findings and post a closing comment."""
import argparse, json, os, re, shutil, subprocess, sys
from pathlib import Path

REPO = 'example-org/ai-dlc'
ROOT = Path(__file__).resolve().parents[2]


def run(*args):
    return subprocess.run(args, text=True, capture_output=True, check=True, timeout=30).stdout


def gh(*args): return run('gh', *args)


def file_issue(a):
    body = Path(a.body_file).read_text()
    if a.private_map:
        values = json.loads(Path(a.private_map).read_text())
        for placeholder, value in values.items():
            if len(value) < 3: continue
            pattern = re.escape(value)
            if placeholder == '<USER>':
                pattern = r'(?<![\w-])' + pattern + r'(?![\w-])'
            flags = re.I if placeholder.startswith(('<NAME_', '<EMAIL_')) else 0
            if any(re.search(pattern, text, flags) for text in (a.title, body)):
                raise ValueError('private map value in title or body')
    issues = json.loads(gh('api', '--paginate', '--slurp', f'repos/{REPO}/issues?state=all&per_page=100'))
    title = ' '.join(a.title.casefold().split())
    for page in issues:
        for issue in page:
            if 'pull_request' not in issue and (issue['state'] == 'open' or issue.get('state_reason') == 'not_planned') and ' '.join(issue['title'].casefold().split()) == title:
                raise ValueError('duplicate issue #' + str(issue['number']))
    labels = json.loads(gh('api', '--paginate', '--slurp', f'repos/{REPO}/labels?per_page=100'))
    if not any(label['name'] == 'retro' for page in labels for label in page):
        gh('label', 'create', 'retro', '--repo', REPO)
    print(gh('issue', 'create', '--repo', REPO, '--title', a.title, '--body-file', a.body_file, '--label', 'retro').strip())


def close(a):
    if a.retro != 'full' and not a.reason: raise ValueError('partial/failed requires --reason')
    if a.retro == 'failed' and not a.findings_file: raise ValueError('failed requires --findings-file')
    if a.issues and not re.fullmatch(r'\d+(,\d+)*', a.issues): raise ValueError('invalid issues')
    reasons = list(a.open_reason)
    if a.retro == 'failed': reasons.append('retro failed')
    top = Path(run('git', 'rev-parse', '--show-toplevel').strip())
    status = run('git', '-C', str(top), 'status', '--porcelain', '--untracked-files=all', '--', '.', ':(exclude).aidlc', ':(exclude).aidlc/**')
    if status.strip(): reasons.append('uncommitted work')
    try:
        if int(run('git', 'rev-list', '--count', 'HEAD', '--not', '--remotes').strip()): reasons.append('unpushed work')
    except (subprocess.SubprocessError, ValueError): reasons.append('cannot verify unpushed work')
    files = list((top / '.aidlc').glob('*.json'))
    prs = set(getattr(a, 'pr', None) or [])
    for path in files:
        try:
            record = json.loads(path.read_text())
            if record.get('pr') is not None: prs.add(str(record['pr']))
        except (OSError, ValueError, TypeError, AttributeError):
            reasons.append('cannot verify production owner check')
    if not prs:
        try:
            branch = run('git', '-C', str(top), 'branch', '--show-current').strip()
            if branch:
                prs.update(item['url'] for item in json.loads(gh('pr', 'list', '--state', 'merged', '--head', branch, '--json', 'url')))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            reasons.append('cannot verify production owner check')
    for pr in prs:
        try:
            output = run('python3', str(ROOT / 'hooks/stage-record.py'), 'status', str(pr))
        except subprocess.CalledProcessError as e:
            output = e.stdout or ''
        except (OSError, subprocess.SubprocessError):
            output = ''
        if re.search(r'^owner check MISSING', output, re.M): reasons.append('production owner check missing')
        elif not re.search(r'^ci\b', output, re.M): reasons.append('cannot verify production owner check')
    try:
        ancestors = set(); pid = os.getpid(); claude = None
        while pid > 1:
            ancestors.add(pid)
            pid = int(Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[1])
            if Path(f'/proc/{pid}/comm').read_text().strip() == 'claude':
                claude = pid
                ancestors.add(pid)
                break
        if claude:
            for task in Path(f'/proc/{claude}/task').iterdir():
                for child in (task / 'children').read_text().split():
                    if int(child) in ancestors: continue
                    try:
                        if 'shell-snapshots' in Path(f'/proc/{child}/cmdline').read_text():
                            reasons.append('background job running')
                    except FileNotFoundError:
                        continue
    except (OSError, ValueError, IndexError): reasons.append('cannot verify background jobs')
    dest = Path.home() / '.local/state/station-listener/records' / ('issue-' + str(a.issue))
    if files:
        dest.mkdir(parents=True, exist_ok=True)
        for path in files: shutil.copy2(path, dest / path.name)
    session = 'open' if reasons else a.session
    lines = [f'delegate closing: retro={a.retro} session={session}']
    if a.reason: lines.append('retro reason: ' + a.reason.replace('\n', ' '))
    lines.append('issues: ' + (', '.join('#' + n for n in a.issues.split(',')) if a.issues else '0 findings'))
    lines.extend('open reason: ' + reason.replace('\n', ' ') for reason in reasons)
    if a.retro == 'failed': lines.append(Path(a.findings_file).read_text())
    gh('issue', 'comment', str(a.issue), '--repo', REPO, '--body', '\n'.join(lines))


def main():
    p = argparse.ArgumentParser(); sub = p.add_subparsers(dest='command', required=True)
    f = sub.add_parser('file'); f.add_argument('--title', required=True); f.add_argument('--body-file', required=True); f.add_argument('--private-map')
    c = sub.add_parser('close'); c.add_argument('issue', type=int); c.add_argument('--retro', choices=['full', 'partial', 'failed'], required=True); c.add_argument('--session', choices=['archive', 'open'], required=True); c.add_argument('--reason'); c.add_argument('--open-reason', action='append', default=[]); c.add_argument('--issues'); c.add_argument('--findings-file'); c.add_argument('--pr', action='append', default=[])
    a = p.parse_args(); (file_issue if a.command == 'file' else close)(a)


if __name__ == '__main__':
    try: main()
    except (OSError, ValueError, subprocess.SubprocessError) as e: sys.exit(str(e))
