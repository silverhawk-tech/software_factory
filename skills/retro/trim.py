#!/usr/bin/env python3
"""Extract conversation text from a redacted JSONL session log."""
import json, os, sys
from pathlib import Path


def main(src, out):
    rows = []
    for n, line in enumerate(Path(src).read_text(encoding="utf-8").split("\n"), 1):
        try: obj = json.loads(line)
        except ValueError: continue
        if not isinstance(obj, dict): continue
        if obj.get('type') in ('user', 'assistant'):
            msg = obj.get('message', {})
        elif obj.get('type') == 'response_item' and isinstance(obj.get('payload'), dict) and obj['payload'].get('type') == 'message':
            msg = obj['payload']
        else: continue
        if not isinstance(msg, dict): continue
        role, content = msg.get('role'), msg.get('content')
        if role not in ('user', 'assistant'): continue
        if isinstance(content, str): texts = [content]
        elif isinstance(content, list):
            texts = [x.get('text', '') for x in content if isinstance(x, dict) and x.get('type') in ('text', 'input_text', 'output_text')]
        else: continue
        for text in texts:
            if isinstance(text, str) and text.strip(): rows.append(f"{n}\t{role}: {' '.join(text.splitlines())}")
    if not rows: sys.exit('trim: no conversation text extracted')
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as fh: fh.write('\n'.join(rows) + '\n')


if __name__ == '__main__':
    if len(sys.argv) != 3: sys.exit(__doc__)
    main(*sys.argv[1:])
