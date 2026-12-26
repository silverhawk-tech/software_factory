import contextlib
import io
import json
import os
import re
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import request, error

import aidlc_watch as watch

TOKEN = '123456:SECRET-xyz'


class Stub(BaseHTTPRequestHandler):
    updates, sent, methods, raw, status = [], [], [], [], 200

    def do_POST(self):
        method = self.path.rsplit('/', 1)[-1]
        type(self).methods.append(method)
        body = self.rfile.read(int(self.headers['Content-Length']))
        type(self).raw.append(body)
        params = json.loads(body)
        if self.status != 200:
            self.send_response(self.status)
            self.end_headers()
            return
        if method == 'sendMessage':
            type(self).sent.append(params)
            result = True
        else:
            offset = params['offset']
            result = self.updates[-1:] if offset == -1 else [x for x in self.updates if x['update_id'] >= offset]
        data = json.dumps({'ok': True, 'result': result}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Stub)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = 'http://127.0.0.1:%d' % cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conf = Path(self.tmp.name) / 'conf'
        self.status = Path(self.tmp.name) / 'status'
        self.conf.mkdir()
        self.status.mkdir()
        self.now = time.time()
        Stub.updates, Stub.sent, Stub.methods, Stub.raw, Stub.status = [], [], [], [], 200
        self.tg = watch.Telegram(TOKEN, self.base)
        self.bot = watch.Bot(self.tg, self.conf, self.status, lambda: self.now)
        self.row = {'id': 'a', 'title': 'Lab', 'stage': 'review', 'mark': 'Moving', 'next': 'check', 'judged': True, 'at': self.now * 1000}
        self.snapshot([self.row])

    def snapshot(self, rows, name='a.json', written=None):
        (self.status / name).write_text(json.dumps({'writtenAt': self.now * 1000 if written is None else written, 'sessions': rows}))

    def update(self, chat=42, text='/status', typ='private', ident=1):
        return {'update_id': ident, 'message': {'chat': {'id': chat, 'type': typ}, 'text': text}}

    def paired(self, chat='42'):
        watch.private_write(self.conf / 'chat', chat)

    def test_status_from_paired_chat_gets_the_summary(self):
        self.paired()
        self.bot.handle(self.update())
        self.assertEqual(len(Stub.sent), 1)
        self.assertEqual(Stub.sent[0]['chat_id'], '42')
        self.assertIn('1 in progress', Stub.sent[0]['text'])
        self.assertIn('Lab', Stub.sent[0]['text'])
        self.assertEqual(Stub.sent[0]['parse_mode'], 'HTML')

    def test_other_chats_get_nothing(self):
        self.paired()
        for text in ['/status', '/start', 'code']:
            self.bot.handle(self.update(99, text))
        self.assertEqual(Stub.sent, [])

    def test_unpaired_bot_ignores_status(self):
        self.bot.handle(self.update())
        self.assertEqual(Stub.sent, [])

    def test_pairing_first_chat_with_the_code_wins(self):
        watch.private_write(self.conf / 'pair-code', 'abc')
        os.utime(self.conf / 'pair-code', (self.now, self.now))
        self.bot.handle(self.update(7, '/start abc'))
        self.bot.handle(self.update(8, 'abc'))
        self.assertEqual((self.conf / 'chat').read_text(), '7')
        self.assertEqual((self.conf / 'chat').stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.conf / 'pair-code').exists())
        self.assertEqual(len(Stub.sent), 1)
        self.assertIn('Paired', Stub.sent[0]['text'])

    def test_wrong_or_expired_code_gets_nothing(self):
        path = self.conf / 'pair-code'
        watch.private_write(path, 'abc')
        self.bot.handle(self.update(7, 'wrong'))
        os.utime(path, (self.now - 901, self.now - 901))
        self.bot.handle(self.update(7, 'abc'))
        self.assertEqual(Stub.sent, [])

    def test_group_chat_cannot_pair_or_ask(self):
        watch.private_write(self.conf / 'pair-code', 'abc')
        self.bot.handle(self.update(7, 'abc', 'group'))
        self.paired('7')
        self.bot.handle(self.update(7, '/status', 'group'))
        self.assertEqual(Stub.sent, [])

    def test_no_commands_besides_status_and_start(self):
        self.paired()
        for text in ['/stop', '/help', 'hello']:
            self.bot.handle(self.update(text=text))
        self.bot.poll_once()
        self.assertEqual(Stub.sent, [])
        self.assertLessEqual(set(Stub.methods), {'getUpdates', 'sendMessage'})

    def test_stage_change_pushes_once(self):
        self.paired()
        self.bot.push_changes()
        self.row['stage'] = 'pr'
        self.snapshot([self.row])
        self.bot.push_changes()
        self.bot.push_changes()
        self.assertEqual(len(Stub.sent), 1)
        self.assertIn('Lab: Review → PR+CI', Stub.sent[0]['text'])
        self.assertIn('→'.encode(), Stub.raw[-1])  # sent as UTF-8, not \u escapes

    def test_needs_you_alone_is_quiet_done_pushes(self):
        self.paired()
        self.bot.push_changes()
        self.row.update(mark='Needs you', next='approve')
        self.snapshot([self.row])
        self.bot.push_changes()
        self.row['mark'] = 'Done'
        self.snapshot([self.row])
        self.bot.push_changes()
        self.bot.push_changes()
        self.assertEqual([m['text'] for m in Stub.sent], ['Lab: done\nArchive the session in the Claude app.'])

    def test_only_development_is_listed_and_unjudged_views_never_push(self):
        self.paired()
        plain = dict(self.row, judged=False)
        old = {k: v for k, v in self.row.items() if k != 'judged'}  # a writer before v1.0.2
        self.snapshot([plain, dict(old, id='old')])  # not watched, and an old writer
        self.assertEqual(watch.read_status(self.status, self.now), [])
        self.assertIn('nothing running', watch.render_text([]))
        self.bot.push_changes()
        self.snapshot([dict(plain, stage='qa', mark='Needs you')])
        self.bot.push_changes()
        self.snapshot([dict(self.row, stage='gate')])  # first judged view after a reload: the baseline, silent
        self.bot.push_changes()
        self.assertEqual(Stub.sent, [])

    def test_the_freshest_judged_view_wins_and_an_unjudged_one_never_does(self):
        (self.status / 'a.json').unlink()  # setUp's file would win on its own
        self.snapshot([dict(self.row, stage='qa', at=self.now * 1000 - 5000)], 'manager.json')
        self.snapshot([dict(self.row, stage='merge', at=self.now * 1000 - 1000)], 'other.json')
        self.snapshot([dict(self.row, judged=False, stage=None, at=self.now * 1000)], 'self.json')
        self.assertEqual([s['stage'] for s in watch.read_status(self.status, self.now)], ['merge'])

    def test_tiles_count_needs_you_stalled_and_in_progress(self):
        rows = [dict(self.row, id='n', mark='Needs you'), dict(self.row, id='s', stalled=True), self.row]
        self.assertEqual(watch.tiles(rows), [('Needs you', 1), ('Stalled', 1), ('In progress', 1)])
        page = watch.render_html(rows, self.now)
        self.assertIn('<div class="tile"><span>Stalled</span><b>1</b></div>', page)
        self.assertIn('<span class="p needs">Stalled</span>', page)
        self.assertEqual(watch.heading(rows), 'AI-DLC · 1 needs you · 1 stalled · 1 in progress')

    def test_restart_sends_nothing(self):
        self.paired()
        self.bot.push_changes()
        self.row['stage'] = 'pr'
        self.snapshot([self.row])
        self.bot.push_changes()
        Stub.sent = []
        watch.Bot(self.tg, self.conf, self.status, lambda: self.now).push_changes()
        self.assertEqual(Stub.sent, [])

    def test_new_session_is_recorded_not_pushed(self):
        self.paired()
        self.bot.push_changes()
        self.snapshot([self.row, dict(self.row, id='b')])
        self.bot.push_changes()
        self.assertEqual(Stub.sent, [])

    def test_stale_files_are_ignored(self):
        self.snapshot([self.row], written=(self.now - 180) * 1000)
        self.snapshot([dict(self.row, title='Old', at=1)], 'b.json')
        self.snapshot([dict(self.row, title='New', at=2)], 'c.json')
        (self.status / 'bad.json').write_text('{')
        self.snapshot([dict(self.row, title='temp')], 'd.json.tmp')
        self.assertEqual([s['title'] for s in watch.read_status(self.status, self.now)], ['New'])

    def test_token_never_appears_in_output(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            watch.set_token(lambda _: TOKEN, self.conf / 'token')
            print(repr(self.tg))
            self.tg.call('getUpdates', offset=0)
            for status in (401, 500):
                Stub.status = status
                try:
                    self.tg.call('getUpdates', offset=0)
                except watch.TelegramError as exc:
                    print(exc)
            try:
                watch.Telegram(TOKEN, 'http://127.0.0.1:1').call('getUpdates', offset=0)
            except watch.TelegramError as exc:
                print(exc)
            watch.log('oops ' + TOKEN, TOKEN)
        self.assertNotIn(TOKEN, output.getvalue())
        self.assertNotIn('SECRET-xyz', output.getvalue())

    def test_token_file_is_600_and_loose_modes_are_refused(self):
        path = self.conf / 'token'
        with contextlib.redirect_stdout(io.StringIO()):
            watch.set_token(lambda _: TOKEN, path)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        path.chmod(0o644)
        with self.assertRaises(PermissionError) as ctx:
            watch.load_token(path)
        self.assertNotIn(TOKEN, str(ctx.exception))

    def test_page_renders_the_fixture(self):
        self.row.update(title='<script>alert(1)</script>', stage='owner', mark='Needs you')
        self.snapshot([self.row])
        server = watch.serve_page(0, self.status)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        page = request.urlopen('http://127.0.0.1:%d/' % server.server_port).read().decode()
        self.assertIn('&lt;script&gt;', page)
        self.assertNotIn('<script>', page)
        self.assertIn('class="p needs"', page)
        self.assertIn('http-equiv="refresh"', page)
        self.assertIn('>Owner</span>', page)
        self.assertIn('nothing running', watch.render_html([], self.now))
        self.assertNotIn('>Owner</span>', watch.render_html([dict(self.row, stage='review')], self.now))
        qa = watch.render_html([dict(self.row, stage='qa', mark='Moving')], self.now)
        self.assertIn('<span class="chip done">Build</span>', qa)
        self.assertIn('<span class="chip cur">QA</span>', qa)
        self.assertIn('<span class="chip">Smoke</span>', qa)
        self.assertIn('<span class="chip done">Smoke</span>', watch.render_html([dict(self.row, stage='smoke', mark='Done')], self.now))

    def test_old_moving_mark_reads_as_in_progress(self):
        self.assertIn('In progress', watch.render_html([self.row], self.now))
        self.assertEqual(watch.heading([self.row]), 'AI-DLC · 1 in progress')

    def test_status_text_groups_sessions_without_repeating_them(self):
        rows = [dict(self.row, id='n', title='Hebrew', stage='owner', mark='Needs you', next='Smoke PROD'),
                dict(self.row, id='d', title='CSV', stage='smoke', mark='Done')]
        text = watch.render_text(sorted(rows + [self.row], key=lambda s: s['id']))
        self.assertEqual(text, '<b>AI-DLC · 1 needs you · 1 in progress · 1 done</b>\n\n<b>Needs you</b>\nHebrew · Owner\n<i>Smoke PROD</i>\n\n<b>In progress</b>\nLab · Review\n\n<b>Done</b>\nCSV · archive it in the Claude app')

    def test_status_text_escapes_and_never_cuts_a_tag(self):
        text = watch.render_text([dict(self.row, id='x', title='<b>a & b', mark='Needs you', stage='owner', next='<i>')])
        self.assertIn('&lt;b&gt;a &amp; b · Owner\n<i>&lt;i&gt;</i>', text)
        rows = [dict(self.row, id='n%d' % i, title='😀' * 60, mark='Needs you', stage='owner', next='S' * 60) for i in range(40)]
        long = watch.render_text(rows + [dict(self.row, id='p%d' % i, title='P' * 60) for i in range(40)])
        self.assertLessEqual(len(long.encode('utf-16-le')) // 2, 4000)
        self.assertTrue(long.startswith('<b>AI-DLC') and long.endswith('\n…'))
        self.assertNotIn('<b>In progress</b>\n…', long)  # no empty group left behind
        self.assertEqual(re.findall(r'<[^>]*>', long), [t for t in re.findall(r'<[^>]*>', long) if t in ('<b>', '</b>', '<i>', '</i>')])
        self.assertEqual(re.sub(r'<b>[^<]*</b>|<i>[^<]*</i>', '', long).count('<'), 0)  # every tag closed, none nested or cut

    def test_page_is_loopback_and_read_only(self):
        server = watch.serve_page(0, self.status)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.assertEqual(server.server_address[0], '127.0.0.1')
        url = 'http://127.0.0.1:%d' % server.server_port
        for method in ('POST', 'PUT', 'DELETE'):
            with self.assertRaises(error.HTTPError) as ctx:
                request.urlopen(request.Request(url, method=method))
            self.assertEqual(ctx.exception.code, 405)
            ctx.exception.close()
        with self.assertRaises(error.HTTPError) as ctx:
            request.urlopen(url + '/unknown')
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

    def test_offset_advances_so_no_update_is_answered_twice(self):
        self.paired()
        self.bot.poll_once()
        Stub.updates = [self.update(ident=4)]
        self.bot.poll_once()
        self.bot.poll_once()
        self.assertEqual(len(Stub.sent), 1)
        self.assertEqual(self.bot.offset, 5)

    def test_status_rejects_unsafe_files(self):
        (self.status / 'link.json').symlink_to(self.status / 'a.json')
        (self.status / 'huge.json').write_bytes(b' ' * (1048576 + 1))
        os.mkfifo(self.status / 'pipe.json')
        self.assertEqual(len(watch.read_status(self.status, self.now)), 1)

    def test_status_rejects_bad_types(self):
        self.snapshot([dict(self.row, mark=[]), dict(self.row, id='b', at=True), dict(self.row, id='c', title=[])])
        self.assertEqual(watch.read_status(self.status, self.now), [])
        self.snapshot([self.row], written=float('nan'))
        self.assertEqual(watch.read_status(self.status, self.now), [])

    def test_host_and_security_headers(self):
        server = watch.serve_page(0, self.status)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = 'http://127.0.0.1:%d/' % server.server_port
        with self.assertRaises(error.HTTPError) as ctx:
            request.urlopen(request.Request(url, headers={'Host': 'evil.example'}))
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()
        with request.urlopen(request.Request(url, headers={'Host': 'machine.tail.ts.net:8443'})) as response:
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
            self.assertIn("default-src 'none'", response.headers['Content-Security-Policy'])

    def test_initial_drain_is_nonblocking(self):
        with mock.patch.object(self.tg, 'call', return_value={'result': []}) as call:
            self.bot.poll_once()
        self.assertEqual(call.call_args.kwargs['timeout'], 0)

    def test_private_reads_reject_invalid_files(self):
        path = self.conf / 'token'
        for value in ('', 'bad/token', '123:ok?bad'):
            watch.private_write(path, value)
            with self.assertRaises(ValueError):
                watch.load_token(path)
        watch.private_write(self.conf / 'chat', '42')
        (self.conf / 'chat').chmod(0o644)
        self.assertIsNone(self.bot.chat())
        watch.private_write(self.conf / 'pair-code', 'abc')
        (self.conf / 'pair-code').chmod(0o644)
        self.bot.handle(self.update(text='abc'))
        self.assertEqual(Stub.sent, [])

    def test_server_limits_connections(self):
        server = watch.serve_page(0, self.status)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.assertTrue(server.daemon_threads)
        for _ in range(32):
            self.assertTrue(server.slots.acquire(blocking=False))
        try:
            with self.assertRaises(error.HTTPError) as ctx:
                request.urlopen('http://127.0.0.1:%d/' % server.server_port)
            self.assertEqual(ctx.exception.code, 503)
            ctx.exception.close()
        finally:
            for _ in range(32):
                server.slots.release()

    def test_pair_code_entropy_and_attempt_limit(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            watch.pair(self.conf / 'pair-code')
        self.assertEqual(len(output.getvalue().strip()), 16)
        os.utime(self.conf / 'pair-code', (self.now, self.now))
        for _ in range(5):
            self.bot.handle(self.update(text='wrong'))
        self.assertFalse((self.conf / 'pair-code').exists())

    def test_push_cap_and_prune(self):
        last = {'gone': ('review', False), 'a': ('review', False)}
        events = watch.diff_events(last, [dict(self.row, stage='qa', title='x' * 5000)])
        self.assertEqual(len(events[0]), 4000)
        self.assertIn('gone', last)  # one skipped read must not forget a session

    PR = ('ai-dlc', 194, 'https://github.com/o/ai-dlc/pull/194', 'OPEN')
    K1 = ('f1', 'feat/x', '/w')  # the stage memory of a Feature row: session, branch, checkout
    K2 = ('f2', 'feat/x', '/w')

    def feature_row(self, **kw):
        return dict(self.row, id='f1', title='Fullstack', feature='New-model discovery (#166)', branch='feat/x', featureCwd='/w', **kw)

    def test_line_names_repo_feature_issue_and_pr_with_link(self):
        last = {self.K1: ('review', False)}
        events = watch.diff_events(last, [self.feature_row(stage='qa')], lambda s: self.PR)
        self.assertEqual(events, ['ai-dlc · New-model discovery (#166): Review → QA · PR 194\nhttps://github.com/o/ai-dlc/pull/194'])
        self.assertNotIn('Fullstack', events[0])

    def test_line_without_a_pr_still_names_the_feature(self):
        last = {self.K1: ('review', False)}
        events = watch.diff_events(last, [self.feature_row(stage='qa')], lambda s: ('ai-dlc', None, None, None))
        self.assertEqual(events, ['ai-dlc · New-model discovery (#166): Review → QA'])

    def test_backward_move_gives_its_reason(self):
        last = {self.K1: ('qa', False)}
        events = watch.diff_events(last, [self.feature_row(stage='gate', next='4 commits are not pushed: run the local gate')], lambda s: self.PR)
        self.assertIn('back from QA to Gate — 4 commits are not pushed: run the local gate', events[0])
        last = {self.K1: ('qa', False)}
        self.assertIn('no reason given', watch.diff_events(last, [self.feature_row(stage='gate', next=None)])[0])

    def test_done_is_sent_once_per_feature(self):
        sent, last = set(), {}
        for key in (self.K1, self.K2):  # two sessions of one Feature, each reaching Done, and one flapping back and forth
            last[key] = ('qa', False)
        rows = [dict(self.feature_row(stage='merge', mark='Done'), id=i) for i in ('f1', 'f2')]
        events = watch.diff_events(last, rows, lambda s: self.PR, sent)
        self.assertEqual(len(events), 1)
        self.assertIn('done · PR 194', events[0])
        last[self.K1] = ('qa', False)
        self.assertEqual(watch.diff_events(last, [dict(rows[0])], lambda s: self.PR, sent), [])

    def test_done_survives_a_flap_but_a_new_stage_rearms_it_and_old_rows_do_not_collide(self):
        sent, last = set(), {self.K1: ('qa', False)}
        row = self.feature_row(stage='merge', mark='Done')
        self.assertEqual(len(watch.diff_events(last, [row], None, sent)), 1)
        last[self.K1] = ('merge', False)  # idle flap: no new done
        self.assertEqual(watch.diff_events(last, [row], None, sent), [])
        watch.diff_events(last, [self.feature_row(stage='qa')], None, sent)  # a real move back, then done again
        last[self.K1] = ('qa', False)
        self.assertEqual(len(watch.diff_events(last, [row], None, sent)), 1)
        old = [dict(self.row, id=i, title='Fullstack', stage='merge', mark='Done') for i in ('s1', 's2')]
        self.assertEqual(len(watch.diff_events({'s1': ('qa', False), 's2': ('qa', False)}, old, None, set())), 2)

    def test_done_is_not_resent_for_a_restart_or_a_lagging_sibling(self):
        sent = set()
        done = self.feature_row(stage='merge', mark='Done')
        watch.diff_events({}, [done], None, sent)  # first seen already Done
        flap = {self.K1: ('merge', False)}
        self.assertEqual(watch.diff_events(flap, [done], None, sent), [])
        sent = set()
        lag = dict(self.feature_row(stage='qa'), id='f2')
        last = {self.K1: ('qa', False), self.K2: ('review', False)}
        self.assertEqual(len(watch.diff_events(last, [done, lag], None, sent)), 2)  # done + f2's forward move
        last[self.K2] = ('qa', False)
        self.assertEqual(watch.diff_events(last, [done, dict(done, id='f2')], None, sent), [])

    def test_the_next_feature_of_a_session_is_not_a_stage_move_but_its_own_moves_are(self):
        sent, last = set(), {}
        first = self.feature_row(stage='smoke', mark='Done')
        watch.diff_events(last, [first], None, sent)  # first seen: remembered, no move
        nxt = dict(first, feature='Next (#9)', branch='feat/y', stage='implement', mark='In progress')
        self.assertEqual(watch.diff_events(last, [nxt], None, sent), [])  # the same session on a new Feature: no "Smoke -> Build"
        self.assertEqual(watch.diff_events(last, [dict(nxt, stage='gate')], None, sent), ['Next (#9): Build → Gate'])
        old = dict(self.row, id='s1', title='Fullstack', stage='smoke')  # a row from an old mod still keys on its session
        watch.diff_events(last, [old], None, sent)
        self.assertEqual(len(watch.diff_events(last, [dict(old, stage='review')], None, sent)), 1)

    def test_pr_lookup_rejects_a_flag_branch_a_foreign_remote_and_non_object_json(self):
        with mock.patch.object(watch, 'repo_of', return_value='o/r'), mock.patch.object(watch.subprocess, 'run') as run:
            self.assertEqual(watch.pr_lookup('/w', '--web'), ('r', None, None, None))
            run.assert_not_called()
            run.return_value = mock.Mock(returncode=0, stdout='null')
            self.assertEqual(watch.pr_lookup('/w', 'b'), ('r', None, None, None))
        with mock.patch.object(watch.subprocess, 'run', side_effect=ValueError('embedded null byte')):
            self.assertIsNone(watch.repo_of('/w\x00x'))
        with mock.patch.object(watch.subprocess, 'run', return_value=mock.Mock(returncode=128, stdout='https://github.com/o/r.git')):
            self.assertIsNone(watch.repo_of('/w'))
        for url, want in (('https://evil.example/github.com/o/r.git', None), ('https://github.com/o/r.git', 'o/r'), ('git@github.com:o/r.git', 'o/r')):
            with mock.patch.object(watch.subprocess, 'run', return_value=mock.Mock(returncode=0, stdout=url)):
                self.assertEqual(watch.repo_of('/w'), want)

    def test_bot_looks_a_pr_up_once_a_minute_and_only_with_a_checkout(self):
        with mock.patch.object(watch, 'pr_lookup', return_value=self.PR) as look:
            self.assertIsNone(self.bot.pr_of(self.row))
            row = self.feature_row()
            self.assertEqual(self.bot.pr_of(row), self.PR)
            self.assertEqual(self.bot.pr_of(row), self.PR)
            self.assertEqual(look.call_count, 1)
            self.now += 61
            self.bot.pr_of(row)
            self.assertEqual(look.call_count, 2)

    def test_feature_fields_are_read_and_must_be_strings(self):
        self.snapshot([self.feature_row(stage='qa')])
        self.assertEqual(watch.read_status(self.status, self.now)[0]['feature'], 'New-model discovery (#166)')
        self.snapshot([dict(self.feature_row(stage='qa'), feature=5)])
        self.assertEqual(watch.read_status(self.status, self.now), [])

    def test_status_text_shows_the_feature_not_the_folder_name(self):
        self.snapshot([self.feature_row(stage='qa')])
        self.assertIn('New-model discovery (#166)', watch.render_text(watch.read_status(self.status, self.now)))

    def test_session_missing_from_one_read_still_pushes_its_change(self):
        self.paired()
        self.bot.push_changes()
        (self.status / 'a.json').write_text('{"writtenAt": 1')  # half-written
        self.bot.push_changes()
        self.row.update(stage='owner', mark='Needs you')
        self.snapshot([self.row])
        self.bot.push_changes()
        self.assertEqual(len(Stub.sent), 1)
        self.assertEqual('Lab: Review → Owner — check', Stub.sent[0]['text'])

    def test_null_optional_fields_are_read(self):
        self.snapshot([dict(self.row, stage=None, next=None, ownerStep=None)])
        self.assertEqual([s['id'] for s in watch.read_status(self.status, self.now)], ['a'])

    def test_malformed_updates_and_chat_ids(self):
        watch.private_write(self.conf / 'pair-code', 'abc')
        for chat_id in (None, True, '42', 0):
            self.bot.handle(self.update(chat=chat_id, text='abc'))
        self.assertFalse((self.conf / 'chat').exists())
        with mock.patch.object(self.tg, 'call', return_value={'result': [{}, None, {'update_id': True}] } ):
            self.bot.poll_once()
        self.assertEqual(self.bot.offset, 0)

    def test_invalid_base_is_redacted(self):
        with self.assertRaises(watch.TelegramError) as ctx:
            watch.Telegram(TOKEN, 'bad').call('getUpdates')
        self.assertNotIn(TOKEN, str(ctx.exception))


class NoOwnerStrings(unittest.TestCase):
    """The service and the manager-watch mod ship in the public copy: no owner path or name, only the install prefix or config."""
    ROOT = Path(__file__).resolve().parents[2]
    DIRS = ('services/aidlc-watch', 'mods/manager-watch')
    GENERIC = (re.compile(r'/home/(?!u\b)[A-Za-z]'), re.compile(r'~/Fullstack'), re.compile(r'Dev-station', re.I), re.compile(r'dev-base', re.I))

    def files(self):
        for d in self.DIRS:
            for f in (self.ROOT / d).rglob('*'):
                if f.is_file() and f != Path(__file__).resolve() and 'node_modules' not in f.parts and '__pycache__' not in f.parts:
                    yield f

    def patterns(self):
        pats = list(self.GENERIC)
        deny = self.ROOT / 'export' / 'denylist.txt'  # private list; absent in the public copy
        if deny.exists():
            for line in deny.read_text(encoding='utf-8').splitlines():
                line = line.strip()
                if line and not line.startswith('#'):
                    pats.append(re.compile(re.escape(line), re.I))
        return pats

    def test_no_owner_specific_strings(self):
        pats, hits = self.patterns(), []
        for f in self.files():
            text = f.read_text(encoding='utf-8', errors='ignore')
            hits += ['%s: %s' % (f.relative_to(self.ROOT), p.pattern) for p in pats if p.search(text)]
        self.assertEqual(hits, [])

    def test_unit_path_comes_from_the_prefix(self):
        unit = (self.ROOT / 'services/aidlc-watch/aidlc-watch.service').read_text(encoding='utf-8')
        self.assertIn('ExecStart=/usr/bin/python3 %h/.local/share/dev-skills/current/', unit)


class AutoRetroWordingTest(unittest.TestCase):
    def test_delegate_auto_and_other_modes(self):
        row = {'id': 'a', 'title': 'delegate #42', 'mark': 'Done', 'judged': True, 'stage': 'merge'}
        self.assertIn('the job archives it, or says why it stays open', watch.render_text([row], mode='auto'))
        self.assertIn('archive it in the Claude app', watch.render_text([row], mode='ask'))
        row['title'] = 'other session'
        self.assertIn('archive it in the Claude app', watch.render_text([row], mode='auto'))

    def test_closing_done_uses_next(self):
        row = {'id': 'station:closing:1', 'title': 'job', 'mark': 'Done', 'judged': True, 'stage': 'merge', 'next': 'archived'}
        self.assertIn('archived', watch.render_text([row], mode='ask'))
        self.assertIn('archived', watch.diff_events({'station:closing:1': ('merge', False)}, [row], mode='ask')[0])

if __name__ == '__main__':
    unittest.main()
