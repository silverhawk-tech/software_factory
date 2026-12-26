#!/usr/bin/env python3
"""Read v1 snapshots: {writtenAt: milliseconds, sessions: [{id, at, ...}]}.

Snapshots live in $CLAUDE_CONFIG_DIR/manager-watch/status/<writer>.json.
"""
import getpass
import hmac
import html
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import error, request

BIND, PORT, MAX_AGE, POLL, CODE_TTL = '127.0.0.1', 8788, 120, 25, 900
MAX_BYTES, MAX_FILES, MAX_SESSIONS = 1048576, 200, 200
CONF = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'aidlc-watch'
STATUS = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude') / 'manager-watch/status'
CHIPS = [('Spec', ()), ('Build', ('implement',)), ('Gate', ('gate',)), ('Review', ('review',)), ('PR+CI', ('pr', 'ci')), ('QA', ('qa',)), ('Merge', ('merge',)), ('Smoke', ('smoke',)), ('Owner', ('owner',))]  # keep equal to CHIPS in the manager-watch mod


def chip_at(stage):
    return next((i for i, (_, stages) in enumerate(CHIPS) if stage in stages), 0)


def label(stage):
    return CHIPS[chip_at(stage)][0] if stage else '—'


def read_status(directory, now):
    merged = {}
    try:
        files = []
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.name.endswith('.json'):
                    files.append(entry.path)
                    if len(files) == MAX_FILES:
                        break
    except OSError:
        return []
    for path in files:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as source:
                st = os.fstat(source.fileno())
                if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
                    continue
                raw = source.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                continue
            data = json.loads(raw)
            if not isinstance(data, dict) or not finite_number(data.get('writtenAt')) or now * 1000 - data['writtenAt'] > MAX_AGE * 1000 or not isinstance(data.get('sessions'), list):
                continue
            for row in data['sessions'][:MAX_SESSIONS]:
                if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not finite_number(row.get('at')) or any(row.get(key) is not None and not isinstance(row[key], str) for key in ('mark', 'stage', 'title', 'next', 'ownerStep', 'feature', 'branch', 'featureCwd')) or any(not isinstance(row.get(key, False), bool) for key in ('judged', 'stalled')):
                    continue
                if not row.get('judged'):  # only development (a Feature watch on) is listed; writers before v1.0.2 have no `judged`
                    continue
                if row['id'] not in merged and len(merged) >= MAX_SESSIONS:
                    continue
                if row['id'] not in merged or row['at'] > merged[row['id']]['at']:
                    merged[row['id']] = row
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return sorted(merged.values(), key=lambda s: ({'Needs you': 0, 'In progress': 1, 'Done': 2}[mark_of(s)], str(s.get('title') or '').casefold()))


def finite_number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def mark_of(s):
    # Writers before v1.0.1 say 'Moving'; anything not waiting on the owner and not done is in progress.
    return s.get('mark') if s.get('mark') in ('Needs you', 'Done') else 'In progress'


def step_of(s):
    return s.get('next') or s.get('ownerStep') or ''


def heading(sessions):
    if not sessions:
        return 'AI-DLC · nothing running'
    return 'AI-DLC' + ''.join(f' · {n} {name.lower()}' for name, n in tiles(sessions) + [('Done', sum(mark_of(s) == 'Done' for s in sessions))] if n)


def tiles(sessions):
    # The band's three squares: a stalled session counts as stalled, not in progress.
    return [('Needs you', sum(mark_of(s) == 'Needs you' for s in sessions)),
            ('Stalled', sum(bool(s.get('stalled')) and mark_of(s) == 'In progress' for s in sessions)),
            ('In progress', sum(not s.get('stalled') and mark_of(s) == 'In progress' for s in sessions))]


def retro_mode():
    try:
        spec = importlib.util.spec_from_file_location('dsconfig', Path(__file__).resolve().parents[2] / 'hooks' / 'dsconfig.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.load().get('retro', 'ask')
    except Exception:
        return 'ask'


def archive_step(s, mode):
    if s.get('id', '').startswith('station:closing:'):
        return step_of(s) or s.get('next') or 'archived'
    if mode == 'auto' and re.fullmatch(r'delegate #\d+', s.get('title') or ''):
        return 'the job archives it, or says why it stays open'
    return None


def render_text(sessions, mode=None):
    # Telegram HTML (parse_mode HTML), as the mockup: bold heading and groups, the step italic under its title.
    mode = retro_mode() if mode is None else mode
    e = html.escape
    lines = [f'<b>{e(heading(sessions))}</b>']
    for group in ('Needs you', 'In progress', 'Done'):
        rows = [s for s in sessions if mark_of(s) == group]
        if rows:
            lines += ['', f'<b>{group}</b>']
        for s in rows:
            title = e(s.get('feature') or s.get('title') or s['id'])
            if group == 'Done':
                lines.append(f"{title} · {e(archive_step(s, mode) or 'archive it in the Claude app')}")
            else:
                lines.append(f"{title} · {e(label(s.get('stage')))}" + (f"\n<i>{e(step_of(s) or 'waiting for the owner')}</i>" if group == 'Needs you' or s['id'].startswith('station:closing:') else ''))
    text = '\n'.join(lines)
    units = lambda t: len(t.encode('utf-16-le')) // 2  # Telegram's limit is in UTF-16 units; raw HTML is never shorter than what it shows
    while units(text) > 4000 and len(lines) > 1:  # too long for one message: drop whole rows (each one balanced), so no tag is ever cut
        lines.pop()
        while len(lines) > 1 and (lines[-1] == '' or lines[-1].startswith('<b>')):  # no empty group left behind
            lines.pop()
        text = '\n'.join(lines + ['…'])
    return text


STYLE = (':root{color-scheme:light dark;--bg:#f5f4ef;--card:#fff;--fg:#1f1e1d;--dim:#6b6a66;--line:#d3d1c7;--warn:#854f0b;--ok:#0f6e56;--info:#185fa5}'
         '@media(prefers-color-scheme:dark){:root{--bg:#1a1a19;--card:#242423;--fg:#ecebe6;--dim:#9c9a92;--line:#444441;--warn:#fac775;--ok:#5dcaa5;--info:#85b7eb}}'
         'body{font:14px system-ui,sans-serif;background:var(--bg);color:var(--fg);max-width:720px;margin:0 auto;padding:14px 12px}'
         'h1{font-size:15px;font-weight:500;margin:0}h1 span{color:var(--dim);font-weight:400}.sub{font-size:11px;color:var(--dim);margin:2px 0 4px}'
         'details{border:1px solid var(--line);border-radius:10px;padding:8px 10px;margin-top:8px;background:var(--card)}details.needs{border-color:#ef9f27}details.done{border-color:#1d9e75}'
         'summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:6px;flex-wrap:wrap}summary::-webkit-details-marker{display:none}'
         'summary:before{content:"\\25B8";color:var(--dim)}details[open] summary:before{content:"\\25BE"}summary b{font-weight:500}'
         '.p{font-size:11px;padding:2px 8px;border-radius:999px;white-space:nowrap}.stage{background:#88878026;color:var(--dim)}'
         '.p.needs{background:#ef9f2733;color:var(--warn)}.p.progress{background:#378add33;color:var(--info)}.p.done{background:#1d9e7533;color:var(--ok)}'
         '.step{font-size:12px;color:var(--dim);margin-top:4px}.chips{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:4px;margin-top:6px}'
         '.chip{font-size:11px;text-align:center;padding:3px 0;border-radius:6px;background:#8887801a;color:var(--dim)}'
         '.chip.done{background:#1d9e7533;color:var(--ok)}.chip.cur{background:#378add33;color:var(--info)}.needs .chip.cur{background:#ef9f2733;color:var(--warn)}'
         '.chip:nth-child(9){grid-column:span 4}'
         '.tiles{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin:8px 0 4px}.tile{background:#8887801a;border-radius:8px;padding:6px 10px}'
         '.tile span{display:block;font-size:12px;color:var(--dim)}.tile b{font-size:18px;font-weight:500}')


def render_html(sessions, now):
    esc = lambda value: html.escape(str(value or ''), quote=True)
    rows = []
    for s in sessions:
        mark = mark_of(s)
        if s.get('stalled') and mark == 'In progress':
            mark = 'Stalled'  # amber, like the band's nudged pill
        color = {'Needs you': 'needs', 'Stalled': 'needs', 'Done': 'done'}.get(mark, 'progress')
        at = len(CHIPS) if mark == 'Done' else chip_at(s.get('stage'))
        shown = CHIPS if s.get('stage') == 'owner' else CHIPS[:-1]
        chips = ''.join('<span class="chip%s">%s</span>' % (' done' if i < at else ' cur' if i == at else '', esc(name)) for i, (name, _) in enumerate(shown))
        folder = str(s.get('folder') or '').rstrip('/').rsplit('/', 1)[-1]
        step = ' · '.join(x for x in (folder, step_of(s)) if x)
        stage = f'<span class="p stage">{esc(label(s.get("stage")))}</span>' if s.get('stage') else ''
        rows.append(f'<details class="{color}"><summary><b>{esc(s.get("feature") or s.get("title") or s["id"])}</b>{stage}<span class="p {color}">{esc(mark)}</span></summary>'
                    + (f'<div class="step">{esc(step)}</div>' if step else '') + (f'<div class="chips">{chips}</div>' if s.get('stage') else '') + '</details>')
    squares = ''.join(f'<div class="tile"><span>{esc(name)}</span><b>{n}</b></div>' for name, n in tiles(sessions)) if sessions else ''
    head, _, rest = heading(sessions).partition(' · ')
    updated = time.strftime('%H:%M:%S', time.localtime(now))
    return ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="30"><title>AI-DLC</title><style>' + STYLE + '</style></head><body>'
            f'<h1>{esc(head)}' + (f' <span>· {esc(rest)}</span>' if rest else '') + f'</h1><div class="sub">updated {updated} · read-only</div>' + (f'<div class="tiles">{squares}</div>' if squares else '') + ''.join(rows) + '</body></html>')


def pr_line(pr):
    return f' · PR {pr[1]}\n{pr[2]}' if pr and pr[1] and pr[2] else ''


def diff_events(last, sessions, pr_of=None, done_sent=None, mode=None):
    mode = retro_mode() if mode is None else mode
    events = []
    # Only judged views (a Feature watch on) are remembered, and only a stage move or reaching Done pushes. A session missing from one read (its file half-written) keeps its last state. shortcut: state is in memory; a restart re-learns it on the first poll without pushing.
    # A line names the repo, the Feature (with its issue number) and the PR with its link, so it reads without opening the session. A backward move says why (the judge's next step). Done goes out once per Feature, not on every idle.
    if len(last) > 1000:
        last.clear()
    if done_sent is not None and len(done_sent) > 500:
        done_sent.clear()
    done_now = {done_key(s) for s in sessions if s.get('judged') and s.get('stage') and mark_of(s) == 'Done'}
    for s in sessions:
        if not s.get('judged') or not s.get('stage'):
            continue
        state = (s['stage'], mark_of(s) == 'Done')
        key = stage_key(s)
        previous = last.get(key)
        last[key] = state
        if previous is None and state[1] and done_sent is not None:
            done_sent.add(done_key(s))  # already Done when first seen (restart): a later flap is not news
        if previous is None or previous == state:
            continue
        pr = pr_of(s) if pr_of else None
        name = s.get('feature') or s.get('title') or s['id']
        head = f'{pr[0]} · {name}' if pr and pr[0] else name
        if state[1]:
            key = done_key(s)
            if done_sent is not None:
                if key in done_sent:
                    continue
                done_sent.add(key)
            events.append(f"{head}: done{pr_line(pr)}\n{archive_step(s, mode) or 'Archive the session in the Claude app.'}")
        elif previous[0] != state[0]:
            if done_sent is not None and done_key(s) not in done_now:
                done_sent.discard(done_key(s))  # a real stage move re-arms done; a Done/idle flap does not
            step = step_of(s) or (s.get('next') or '')
            if chip_at(state[0]) < chip_at(previous[0]):
                events.append(f"{head}: back from {label(previous[0])} to {label(state[0])} — {step or 'no reason given'}{pr_line(pr)}")
            else:
                note = f' — {step}' if mark_of(s) == 'Needs you' and step else ''
                events.append(f"{head}: {label(previous[0])} → {label(state[0])}{note}{pr_line(pr)}")
    return [event[:3997] + '...' if len(event) > 4000 else event for event in events]


def done_key(s):
    # a Feature is its branch in its checkout; a row without them (old mod) is its own session
    return (s['branch'], s.get('featureCwd')) if s.get('branch') else s['id']


def stage_key(s):
    # The stage a row was last at is remembered per Feature of a session: one session writes one row and moves on to its next Feature, which must not read as a stage move
    return (s['id'], s['branch'], s.get('featureCwd')) if s.get('branch') else s['id']


def repo_of(cwd):
    # 'owner/repo' of the checkout's origin, or None
    try:
        done = subprocess.run(['git', '-C', cwd, 'remote', 'get-url', 'origin'], capture_output=True, text=True, timeout=8)
    except (OSError, ValueError, subprocess.SubprocessError):  # ValueError: NUL byte in the path, undecodable output
        return None
    out = done.stdout.strip() if done.returncode == 0 else ''
    m = re.search(r'^(?:https://|ssh://git@|git@)github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?$', out)
    return m.group(1) if m else None


def pr_lookup(cwd, branch):
    # (short repo name, PR number, PR url, state) for a Feature's branch; any part is None when it cannot be told
    repo = repo_of(cwd)
    if not repo:
        return None
    number = url = state = None
    if branch.startswith('-'):
        return repo.split('/')[-1], number, url, state
    try:
        out = subprocess.run(['gh', 'pr', 'view', branch, '-R', repo, '--json', 'number,url,state'], capture_output=True, text=True, timeout=10)
        if out.returncode == 0:
            data = json.loads(out.stdout)
            if isinstance(data, dict):
                number, url, state = data.get('number'), data.get('url'), data.get('state')
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return repo.split('/')[-1], number, url, state


class TelegramError(Exception):
    def __init__(self, method, kind):
        self.method, self.kind = method, kind
        super().__init__(f'telegram {method} failed: {kind}')


class Telegram:
    def __init__(self, token, base='https://api.telegram.org'):
        self._token, self.base = token, base.rstrip('/')

    def __repr__(self):
        return 'Telegram(<redacted>)'

    def call(self, method, **params):
        if method not in ('getUpdates', 'sendMessage'):
            raise ValueError('unsupported Telegram method')
        try:
            if not self.base.startswith(('https://', 'http://')):
                raise ValueError('invalid base')
            req = request.Request(f'{self.base}/bot{self._token}/{method}', data=json.dumps(params, ensure_ascii=False).encode(), headers={'Content-Type': 'application/json'})
            with request.urlopen(req, timeout=POLL + 10) as response:
                result = json.load(response)
            if not result.get('ok'):
                raise TelegramError(method, 'API error')
            return result
        except error.HTTPError as exc:
            code = exc.code
            exc.close()
            raise TelegramError(method, f'HTTP {code}') from None
        except TelegramError:
            raise
        except Exception as exc:
            raise TelegramError(method, type(exc).__name__) from None


def private_write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'w') as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(value)


def set_token(read=getpass.getpass, path=None):
    token = read('Bot token: ').strip()
    if not token:
        raise ValueError('empty token')
    private_write(path or CONF / 'token', token)
    print('token saved')


def private_read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as source:
        st = os.fstat(source.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o077:
            raise PermissionError('insecure private file')
        if st.st_size > 4096:
            raise ValueError('private file too large')
        data = source.read(4097)
        if len(data) > 4096:
            raise ValueError('private file too large')
        return data.decode().strip(), st


def load_token(path=None):
    token, _ = private_read(path or CONF / 'token')
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+', token):
        raise ValueError('invalid token')
    return token


def pair(path=None):
    code = secrets.token_hex(8)
    private_write(path or CONF / 'pair-code', code)
    print(code)


def redact(text, token):
    return text.replace(token, '[redacted]') if token else text


def log(text, token=''):
    print(redact(text, token), file=sys.stderr)


class Bot:
    def __init__(self, tg, conf_dir, status_dir, clock=time.time):
        self.tg, self.conf, self.status, self.clock = tg, Path(conf_dir), Path(status_dir), clock
        self.offset, self.last, self.initialized = -1, {}, False
        self.failed_code, self.failures = None, 0
        self.pr_cache, self.done_sent = {}, set()

    def chat(self):
        try:
            return private_read(self.conf / 'chat')[0]
        except (OSError, ValueError, UnicodeDecodeError):
            return None

    def handle(self, update):
        if not isinstance(update, dict):
            return
        message = update.get('message') or {}
        if not isinstance(message, dict):
            return
        chat = message.get('chat') or {}
        if not isinstance(chat, dict) or chat.get('type') != 'private' or type(chat.get('id')) is not int or chat['id'] <= 0 or not isinstance(message.get('text'), str):
            return
        chat_id, text = str(chat['id']), message['text'].strip()
        paired = self.chat()
        if not paired:
            path = self.conf / 'pair-code'
            try:
                code, st = private_read(path)
                fresh = 0 <= self.clock() - st.st_mtime < CODE_TTL
                if not code or not fresh:
                    return
                identity = (st.st_ino, st.st_mtime_ns, code)
                if identity != self.failed_code:
                    self.failed_code, self.failures = identity, 0
                if not hmac.compare_digest(text.removeprefix('/start ').strip(), code):
                    self.failures += 1
                    if self.failures >= 5:
                        path.unlink()
                    return
                private_write(self.conf / 'chat', chat_id)
                path.unlink()
            except (OSError, TypeError, ValueError, UnicodeDecodeError):
                return
            self.tg.call('sendMessage', chat_id=chat_id, text='Paired. /status shows your sessions.')
        elif chat_id == paired:
            command = text.split('@', 1)[0] if ' ' not in text else text
            if command == '/status':
                self.tg.call('sendMessage', chat_id=chat_id, text=render_text(read_status(self.status, self.clock())), parse_mode='HTML')
            elif text == '/start':
                self.tg.call('sendMessage', chat_id=chat_id, text='Use /status to see your sessions.')

    def poll_once(self):
        result = self.tg.call('getUpdates', offset=self.offset, timeout=0 if self.offset == -1 else POLL, allowed_updates=['message'])
        updates = result.get('result', [])
        if not isinstance(updates, list):
            updates = []
        updates = [u for u in updates if isinstance(u, dict) and type(u.get('update_id')) is int and u['update_id'] >= 0]
        draining = self.offset == -1
        if updates:
            self.offset = max(self.offset, max(update['update_id'] for update in updates) + 1)
        for update in updates:
            if not draining:
                self.handle(update)
        if draining and self.offset == -1:
            self.offset = 0

    def pr_of(self, s):
        cwd, branch = s.get('featureCwd'), s.get('branch')
        if not cwd or not branch:
            return None
        hit = self.pr_cache.get((cwd, branch))
        if hit and self.clock() - hit[0] < 60:
            return hit[1]
        value = pr_lookup(cwd, branch)
        if len(self.pr_cache) > 200:
            self.pr_cache.clear()
        self.pr_cache[(cwd, branch)] = (self.clock(), value)
        return value

    def push_changes(self):
        events = diff_events(self.last, read_status(self.status, self.clock()), self.pr_of, self.done_sent)
        paired = self.chat()
        if self.initialized and paired:
            for event in events:
                self.tg.call('sendMessage', chat_id=paired, text=event)
        self.initialized = True

    def run(self):
        while True:
            try:
                self.poll_once()
                self.push_changes()
            except TelegramError as exc:
                log(str(exc), self.tg._token)
                time.sleep(30 if exc.kind == 'HTTP 429' else 5)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def end_headers(self):
        self.send_header('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def parse_request(self):
        if not super().parse_request():
            return False
        host = self.headers.get('Host', '')
        if not re.fullmatch(r'(?:127\.0\.0\.1|localhost|\[::1\]|(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+ts\.net)(?::[0-9]+)?', host, re.IGNORECASE):
            self.send_error(403)
            return False
        return True

    def do_GET(self):
        if self.path == '/':
            content = render_html(read_status(self.server.status_dir, time.time()), time.time()).encode()
            content_type = 'text/html; charset=utf-8'
        elif self.path == '/healthz':
            content, content_type = b'ok\n', 'text/plain; charset=utf-8'
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def denied(self):
        self.send_error(405)

    do_POST = do_PUT = do_DELETE = denied

    def log_message(self, format, *args):
        pass


class LimitedHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, *args):
        self.slots = threading.BoundedSemaphore(32)
        super().__init__(*args)

    def process_request(self, sock, address):
        if not self.slots.acquire(blocking=False):
            sock.settimeout(5)
            try:
                sock.sendall(b'HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            except OSError:
                pass
            self.shutdown_request(sock)
            return
        try:
            super().process_request(sock, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, sock, address):
        try:
            super().process_request_thread(sock, address)
        finally:
            self.slots.release()


def serve_page(port, status_dir):
    server = LimitedHTTPServer((BIND, port), Handler)
    server.status_dir = status_dir
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ('serve', 'set-token', 'pair', 'status'):
        print('usage: aidlc_watch.py serve|set-token|pair|status', file=sys.stderr)
        return 2
    command = sys.argv[1]
    if command == 'set-token':
        set_token()
    elif command == 'pair':
        pair()
    elif command == 'status':
        print(render_text(read_status(STATUS, time.time())))
    else:
        server = serve_page(PORT, STATUS)
        try:
            try:
                token = load_token()
            except (OSError, ValueError):
                log('token unavailable or insecure; Telegram bot disabled')
                threading.Event().wait()
                return 0
            Bot(Telegram(token), CONF, STATUS).run()
        finally:
            server.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
