import testtmp
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
class Wording(unittest.TestCase):
    def test_instructions_follow_setting(self):
        for name in ('AGENTS.md', 'hooks/standing-orders.md', 'hooks/README.md', 'skills/retro/SKILL.md', 'skills/smoke/SKILL.md', 'skills/merge-gate/SKILL.md', 'installer/templates/claude.md', 'installer/templates/codex.md', 'installer/templates/gemini.md', 'station/claude/CLAUDE.md', 'station/codex/AGENTS.md', 'station/gemini/GEMINI.md', 'station/notes/CLAUDE.md', 'station/notes/AGENTS.md', 'station/notes/GEMINI.md'):
            if name.startswith('station/') and not (ROOT / 'station' / 'claude').exists():
                continue
            with self.subTest(name=name):
                text = (ROOT / name).read_text()
                self.assertIn('`retro` is `auto`', text)
                self.assertIn('run it only on yes', text)

    def test_other_retro_instructions_are_conditional(self):
        text = (ROOT / 'skills/retro/agents/openai.yaml').read_text()
        self.assertIn('automatically when configured, otherwise ask', text)
        text = (ROOT / 'hooks/retro-reminder.py').read_text()
        self.assertIn('if dsconfig.get("retro") == "auto"', text)
        self.assertIn('else "ask the owner', text)

if __name__ == '__main__': unittest.main()
