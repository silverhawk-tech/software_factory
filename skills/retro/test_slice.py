import json, stat, subprocess, sys, tempfile, unittest
from pathlib import Path

SLICE = Path(__file__).with_name('slice.py')


class SliceTest(unittest.TestCase):
    def _run(self, src, since, until, out):
        return subprocess.run([sys.executable, str(SLICE), str(src), since, until, str(out)], capture_output=True, text=True)

    def test_two_jobs_blanks_and_line_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / 'log.jsonl', Path(d) / 'out.jsonl'
            job1 = {'type': 'user', 'timestamp': '2026-01-01T09:59:59Z', 'message': 'first-job-secret'}
            at_since = {'type': 'user', 'timestamp': '2026-01-01T10:00:00Z', 'message': 'job2-start'}
            no_ts = {'type': 'user', 'message': 'missing-ts'}
            bad_ts = {'type': 'user', 'timestamp': 'not-a-timestamp', 'message': 'bad-ts'}
            compact = {'type': 'user', 'timestamp': '2026-01-01T10:05:00Z', 'isCompactSummary': True, 'message': 'summary'}
            at_until = {'type': 'assistant', 'timestamp': '2026-01-01T10:10:00Z', 'message': 'job2-end'}
            after = {'type': 'user', 'timestamp': '2026-01-01T10:10:01Z', 'message': 'after-window'}
            raw = [json.dumps(job1), json.dumps(at_since), json.dumps(no_ts), json.dumps(bad_ts), json.dumps(compact), json.dumps(at_until), json.dumps(after)]
            text = '\n'.join(raw) + '\n'
            src.write_text(text, encoding='utf-8')

            r = self._run(src, '2026-01-01T10:00:00Z', '2026-01-01T10:10:00Z', out)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)

            sliced = out.read_text(encoding='utf-8')
            self.assertNotIn('first-job-secret', sliced)
            self.assertNotIn('missing-ts', sliced)
            self.assertNotIn('bad-ts', sliced)
            self.assertNotIn('summary', sliced)
            self.assertNotIn('after-window', sliced)
            self.assertEqual(sliced.count('\n'), text.count('\n'))
            self.assertEqual(
                sliced.split('\n'),
                ['', raw[1], '', '', '', raw[5], '', ''],
            )

    def test_invalid_bounds(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / 'log.jsonl', Path(d) / 'out.jsonl'
            src.write_text(json.dumps({'timestamp': '2026-01-01T10:00:00Z'}) + '\n', encoding='utf-8')
            for since, until in [
                ('not-a-date', '2026-01-01T10:10:00Z'),
                ('2026-01-01T10:00:00Z', 'bad'),
                ('2026-01-01T10:10:00Z', '2026-01-01T10:00:00Z'),
            ]:
                self.assertNotEqual(self._run(src, since, until, out).returncode, 0)
                self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
