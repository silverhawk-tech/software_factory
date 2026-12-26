import json, subprocess, sys, tempfile, unittest
from pathlib import Path


class TrimTest(unittest.TestCase):
    def test_formats_and_empty(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / 'log', Path(d) / 'out'
            lines = [{'type': 'user', 'message': {'role': 'user', 'content': 'hello\nworld'}},
                     {'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'tool_use'}, {'type': 'text', 'text': 'answer'}]}},
                     {'type': 'response_item', 'payload': {'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': 'next'}]}},
                     {'type': 'response_item', 'payload': {'type': 'function_call', 'role': 'assistant'}}]
            src.write_text('\n'.join(map(json.dumps, lines)))
            cmd = [sys.executable, str(Path(__file__).with_name('trim.py')), str(src), str(out)]
            self.assertEqual(subprocess.run(cmd).returncode, 0)
            self.assertEqual(out.read_text(), '1\tuser: hello world\n2\tassistant: answer\n3\tuser: next\n')
            src.write_text('{}\n')
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    def test_unicode_separator_preserves_log_lines(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / 'log', Path(d) / 'out'
            src.write_text('ignored\u2028ignored\n' + json.dumps({'type': 'user', 'message': {'role': 'user', 'content': 'héllo'}}, ensure_ascii=False), encoding='utf-8')
            r = subprocess.run([sys.executable, str(Path(__file__).with_name('trim.py')), str(src), str(out)])
            self.assertEqual(r.returncode, 0)
            self.assertEqual(out.read_text(encoding='utf-8'), '2\tuser: héllo\n')

    def test_skill_describes_trimmed_file_and_citations(self):
        text = Path(__file__).with_name('SKILL.md').read_text(encoding='utf-8')
        self.assertIn('only if trimming was needed', text)
        self.assertIn('number at the start of each row', text)

if __name__ == '__main__': unittest.main()
