import importlib.util, json, tempfile, unittest, subprocess, os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

spec = importlib.util.spec_from_file_location('close_job', Path(__file__).with_name('close_job.py'))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class FileTests(unittest.TestCase):
    def test_private_map_value_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            body = Path(d) / 'body'; body.write_text('private-value')
            private = Path(d) / 'map'; private.write_text(json.dumps({'<NAME_1>': 'private-value'}))
            a = SimpleNamespace(title='title', body_file=str(body), private_map=str(private))
            with patch.object(m, 'gh') as gh, self.assertRaises(ValueError): m.file_issue(a)
            gh.assert_not_called()

    def test_private_values_match_whole_tokens_only(self):
        with tempfile.TemporaryDirectory() as d:
            body = Path(d) / 'body'; body.write_text('development and x-alex')
            private = Path(d) / 'map'; private.write_text(json.dumps({'<USER>': 'dev', '<SHORT>': 'x'}))
            a = SimpleNamespace(title='title', body_file=str(body), private_map=str(private))
            with patch.object(m, 'gh', return_value='[]'): m.file_issue(a)
            body.write_text('hello dev!')
            with self.assertRaises(ValueError): m.file_issue(a)

    def test_private_substrings(self):
        with tempfile.TemporaryDirectory() as d:
            body = Path(d) / 'body'; body.write_text('prefixALICEsuffix')
            private = Path(d) / 'map'; private.write_text(json.dumps({'<NAME_1>': 'alice'}))
            a = SimpleNamespace(title='title', body_file=str(body), private_map=str(private))
            with self.assertRaises(ValueError): m.file_issue(a)

    def test_duplicate_and_label(self):
        with tempfile.TemporaryDirectory() as d:
            body = Path(d) / 'body'; body.write_text('evidence')
            a = SimpleNamespace(title=' Example  title ', body_file=str(body), private_map=None)
            calls = []
            def fake(*args):
                calls.append(args)
                if 'issues?state=all' in ' '.join(args): return json.dumps([[{'state':'closed','state_reason':'not_planned','title':'example title','number':42}]])
                return '[]'
            with patch.object(m, 'gh', side_effect=fake):
                with self.assertRaisesRegex(ValueError, '#42'): m.file_issue(a)
            self.assertEqual(len(calls), 1)
            def fresh(*args):
                calls.append(args)
                return '[]' if args[0] == 'api' else 'ok'
            calls.clear()
            with patch.object(m, 'gh', side_effect=fresh): m.file_issue(a)
            create = calls[-1]
            self.assertEqual(create[create.index('--label') + 1], 'retro')
            self.assertEqual(create.count('--label'), 1)

class CloseTests(unittest.TestCase):
    def test_records_copied_and_prs_checked(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as h:
            records = Path(d) / '.aidlc'; records.mkdir()
            (records / 'one.json').write_text(json.dumps({'pr': 'https://github.com/example-org/ai-dlc/pull/12'}))
            a = SimpleNamespace(issue=42, retro='full', session='archive', reason=None, findings_file=None, issues=None, open_reason=[], pr=[13])
            calls = []
            def run(*args):
                calls.append(args)
                if args[:3] == ('git', 'rev-parse', '--show-toplevel'): return d
                if args[0] == 'git': return '' if 'status' in args else '0'
                return 'ci OK\nowner check MISSING\n' if args[-1].endswith('/12') else 'ci OK\n'
            with patch.object(m.Path, 'home', return_value=Path(h)), patch.dict(os.environ, {}, clear=True), patch.object(m, 'run', side_effect=run), patch.object(m, 'gh') as gh:
                m.close(a)
            self.assertEqual(json.loads((Path(h) / '.local/state/station-listener/records/issue-42/one.json').read_text()), {'pr': 'https://github.com/example-org/ai-dlc/pull/12'})
            self.assertIn('production owner check missing', gh.call_args.args[-1])
            self.assertEqual({c[-1] for c in calls if c[0] == 'python3'}, {'https://github.com/example-org/ai-dlc/pull/12', '13'})

    def test_forced_open_reasons(self):
        cases = [('failed', 'retro failed'), ('dirty', 'uncommitted work'), ('ahead', 'unpushed work'), ('unpush_error', 'cannot verify unpushed work'), ('prod', 'production owner check missing'), ('prod_error', 'cannot verify production owner check'), ('jobs', 'background job running'), ('jobs_error', 'cannot verify background jobs')]
        for case, expected in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as d:
                findings = Path(d) / 'findings'; findings.write_text('finding')
                a = SimpleNamespace(issue=42, retro='failed' if case == 'failed' else 'full', session='archive', reason='failed' if case == 'failed' else None, findings_file=str(findings), issues=None, open_reason=[], pr=['https://github.com/example-org/ai-dlc/pull/131'])
                def run(*args):
                    if args[:3] == ('git', 'rev-parse', '--show-toplevel'): return d
                    if 'status' in args and args[0] == 'git': return ' M x' if case == 'dirty' else ''
                    if args[0] == 'git':
                        if case == 'unpush_error': raise subprocess.SubprocessError()
                        return '1' if case == 'ahead' else '0'
                    return 'ci OK\nowner check MISSING\n' if case == 'prod' else ('' if case == 'prod_error' else 'ci OK\n')
                original = Path.read_text
                def read(path, *args, **kwargs):
                    name = str(path)
                    if name.startswith('/proc/'):
                        if case == 'jobs_error': raise PermissionError()
                        if name.endswith('/stat'): return '1 (x) S 2'
                        if name.endswith('/comm'): return 'claude'
                        if name.endswith('/children'): return '99999'
                        if name.endswith('/cmdline'): return 'shell-snapshots' if case == 'jobs' else ''
                    return original(path, *args, **kwargs)
                with patch.object(m, 'run', side_effect=run), patch.object(m, 'gh') as gh, patch.object(Path, 'read_text', read), patch.object(Path, 'iterdir', return_value=iter([Path('/proc/2/task/2')])):
                    m.close(a)
                self.assertIn('session=open', gh.call_args.args[-1])
                self.assertIn(expected, gh.call_args.args[-1])

    def test_branch_pr_lookup_and_failure(self):
        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as d:
                a = SimpleNamespace(issue=1, retro='full', session='archive', reason=None, findings_file=None, issues=None, open_reason=[], pr=[])
                def run(*args):
                    if args[:3] == ('git', 'rev-parse', '--show-toplevel'): return d
                    if '--show-current' in args: return 'feature'
                    if args[0] == 'git': return '' if 'status' in args else '0'
                    self.assertEqual(args[-1], 'https://github.com/example-org/ai-dlc/pull/131')
                    return 'ci OK'
                def gh(*args):
                    if args[0] == 'pr':
                        if fail: raise subprocess.SubprocessError()
                        return '[{"url":"https://github.com/example-org/ai-dlc/pull/131"}]'
                    return ''
                with patch.object(m, 'run', side_effect=run), patch.object(m, 'gh', side_effect=gh) as g:
                    m.close(a)
                self.assertEqual('cannot verify production owner check' in g.call_args.args[-1], fail)

    def test_home_matches_substring(self):
        with tempfile.TemporaryDirectory() as d:
            body = Path(d) / 'body'; body.write_text('prefix/home/usersuffix')
            private = Path(d) / 'map'; private.write_text(json.dumps({'<HOME>': '/home/user'}))
            with self.assertRaises(ValueError): m.file_issue(SimpleNamespace(title='x', body_file=str(body), private_map=str(private)))

if __name__ == '__main__': unittest.main()
