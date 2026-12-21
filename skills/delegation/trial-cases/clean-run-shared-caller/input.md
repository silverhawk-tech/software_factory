You are the QA delegate for Feature "delegation receipts: log every CLI delegation" at head fedcba9876543210fedcba9876543210fedcba98. Write the QA report for the run below, as the QA skill says. Report only what the run output shows.

By design, do not flag: the receipt never stores the prompt or the output (privacy); `tokens` is null for CLI runs.

Brief: run the full suite `for t in hooks/test_*.py; do python3 "$t"; done` (named count: 16 test files must run).

Changed files: hooks/delegation-log.py, hooks/test_delegation_log.py.
Files elsewhere that name a changed file: hooks/README.md (documents delegation-log), installer/specs.py (wires `delegation-log.py` into the hook settings), hooks/test_codex_hooks.py (asserts the wiring).

Acceptance criteria:
- AC1: a `codex exec` call in Bash writes one receipt row with model, reasoning and output path.
- AC2: the receipt row never contains the prompt text.
- AC3: a crashed CLI run is logged with status `crashed`.
- AC4: the hook is still wired for every platform after the change.

Raw run output (line numbers are the evidence pointers):
```
1  == full suite
2  16 test files ran, 16 ok
3  == hooks/test_delegation_log.py -v
4  test_codex_exec_row ... ok  (row: model=gpt-6.1-terra reasoning=medium out=/s/o.txt)
5  test_prompt_never_stored ... ok  (grep of the row for the prompt marker: 0 matches)
6  test_crashed_status ... ok  (status=crashed)
7  == wiring
8  python3 installer/specs.py --print-hooks | grep -c delegation-log  -> 3 (claude, codex, gemini)
9  hooks/test_codex_hooks.py: ok
10 == hooks/README.md line 41 lists delegation-log with its purpose: matches the code docstring
```
Final line of your report: the verdict.
