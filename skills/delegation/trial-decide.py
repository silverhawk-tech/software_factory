#!/usr/bin/env python3
"""trial-decide.py <runs file>: decide matched-trial cells from per-run scores, never from one close run.
Runs file: one line per scored run, `<cell> <old obligations met> <new obligations met>` (cell = case name, runs of a cell repeat the name).
CLOSE_MARGIN is the one place "close" is defined: a cell is close when any run's |new - old| obligations is <= it (documented in SOURCES.md by reference only).
A close cell needs REPEATS runs and is decided on the median margin; a clear majority (more than half the runs) of one sign is also required to call a win. Prints per-run values."""
import statistics, sys
CLOSE_MARGIN = 1
REPEATS = 3
cells = {}
for l in open(sys.argv[1]):
    if l.split():
        c, o, n = l.split()[:3]; cells.setdefault(c, []).append(int(n) - int(o))
for c, m in cells.items():
    close = any(abs(x) <= CLOSE_MARGIN for x in m)
    if close and len(m) < REPEATS: v = f"CLOSE: run {REPEATS - len(m)} more (trial.sh --repeat)"
    else:
        med = statistics.median(m); maj = sum((x > 0) - (x < 0) == (med > 0) - (med < 0) for x in m) > len(m) / 2
        v = "INCONCLUSIVE: no clear majority, apply defects, false findings, then cost" if not maj else "tie on obligations: apply defects, false findings, then cost" if med == 0 else "new wins" if med > 0 else "old wins"
    print(f"{c}: per-run margins (new-old) {m} median {statistics.median(m)} -> {v}")
