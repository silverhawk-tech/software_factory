import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import estimate as e
_TMP = tempfile.TemporaryDirectory()  # every temp dir of this file lives here and goes when the run ends

def row(c, f, h, m=0): return {"tickets": c, "files": f, "risky": 0, "active_h": h, "merged": m, "transcript": True}

def hist(n, hours, start=0):
    return [{**row(2, 3, hours, start + i), "repo": "r", "pr": start + i} for i in range(n)]

def _w(d, rows):
    import json
    f = os.path.join(d, "n.jsonl"); open(f, "w").write("".join(json.dumps(r) + "\n" for r in rows)); return f

class T(unittest.TestCase):
    def test_refit_not_due_then_adopts_only_if_better(self):
        old = hist(20, 1.0)
        self.assertFalse(e.refit_decision(old, old + hist(3, 1.0, 100), 1000, 900)[0])  # 3 new, recent fit
        better = old + hist(10, 1.0, 100)  # same behaviour, more data: score ties, so not adopted
        self.assertFalse(e.refit_decision(old, better, 1000, 900)[0])
        self.assertTrue(e.quality({"n": 1, "cover": .9, "mae": .1}) > e.quality({"n": 1, "cover": .6, "mae": .5}))
        self.assertTrue(e.refit_decision(old, old + hist(1, 1.0, 100), 40 * 86400, 0)[1].startswith("old fit"))  # due by age

    def test_small_history_and_unmerged(self):
        with self.assertRaises(SystemExit): e.need_rows(hist(3, 1.0))
        self.assertEqual(e.need_rows(hist(25, 1.0)), hist(25, 1.0))
        self.assertIsNone(e.feature_row("r", {"mergedAt": None, "headRefName": "x", "title": "t"}, {}))
        self.assertEqual(e.compare(hist(5, 1.0), hist(8, 1.0))[1]["n"], 0)

    def test_update_aidlc_keeps_other_keys(self):
        import json, tempfile
        p = os.path.join(tempfile.mkdtemp(dir=_TMP.name), ".aidlc", "b.json")
        old = e.aidlc_path; self.addCleanup(setattr, e, "aidlc_path", old)
        e.aidlc_path = lambda: (p, "b"); e.update_aidlc("estimate", {"x": 1}); e.update_aidlc("actual", {"y": 2})
        with open(p) as fh: self.assertEqual(json.load(fh), {"branch": "b", "estimate": {"x": 1}, "actual": {"y": 2}})
        with open(p, "w") as fh: fh.write("[]")
        e.update_aidlc("estimate", {"x": 3})  # a non-dict record is replaced, not a crash
        with open(p) as fh: self.assertEqual(json.load(fh)["estimate"], {"x": 3})

    def test_save_history_atomic_roundtrip(self):
        import tempfile
        d = tempfile.mkdtemp(dir=_TMP.name); self.addCleanup(setattr, e, "HIST", e.HIST); self.addCleanup(setattr, e, "STATE", e.STATE)
        e.STATE = d; e.HIST = os.path.join(d, "h.json"); e.save_history(hist(2, 1.0))
        self.assertEqual(e.load_history(), hist(2, 1.0)); self.assertEqual(os.listdir(d), ["h.json"])

    def test_active_drops_long_gaps(self):
        self.assertAlmostEqual(e.active_hours([0, 600, 600 + 3 * 3600, 600 + 3 * 3600 + 1200, None]), (600 + 1200) / 3600)

    def test_range_uses_nearest(self):
        rows = [row(1, 1, 0.5) for _ in range(7)] + [row(20, 40, 10) for _ in range(7)]
        lo, mid, hi = e.range_for(rows, 1, 1, 0)
        self.assertEqual(mid, 0.5); self.assertLessEqual(lo, mid); self.assertGreaterEqual(hi, mid)

    def test_tickets_proxy_and_filter(self):
        self.assertEqual(e.tickets(["a: x", "A: x", "b: y", "Merge pull request", "fix review notes"]), 2)
        self.assertEqual(len(e.usable([row(1, 1, 0.01), row(1, 1, 1), {**row(1, 1, 1), "transcript": False}])), 1)

    def test_range_widens_with_noise(self):
        tight = [row(2, 3, 1.0) for _ in range(10)]; noisy = [row(2, 3, h) for h in (0.1, 0.2, 1, 3, 9) * 2]
        w = lambda rows: (lambda r: r[2] / r[0])(e.range_for(rows, 2, 3, 0))
        self.assertGreater(w(noisy), w(tight))

    def test_split_is_chronological(self):
        tr, te = e.split([row(1, 1, 1, m) for m in (5, 1, 4, 2, 3)])
        self.assertEqual([r["merged"] for r in tr], [1, 2, 3, 4]); self.assertEqual([r["merged"] for r in te], [5])

    def test_summary_and_target(self):
        s = e.summarize([(1, 0.5, 1, 2)] * 9 + [(1, 3, 4, 5)])
        self.assertAlmostEqual(s["cover"], .9); self.assertTrue(e.met(s)); self.assertFalse(e.met(e.summarize([(1, 3, 4, 5)])))

    def test_delegate_span_turns_a_gap_into_work(self):
        t = [0, 3600]
        self.assertEqual(e.active_hours(t), 0)
        self.assertAlmostEqual(e.active_hours(t, [(600, 3000)]), 1.0)
        self.assertEqual(e.active_hours(t, [(0, 600)]), 0)

    def test_base_backtest_filters_on_base_hours(self):
        r = {**hist(1, 1.0)[0], "active_base_h": 0.0}
        self.assertEqual(e.usable([r]), [r])
        e.BASE = True
        try: self.assertEqual(e.usable([r]), [])
        finally: e.BASE = False

    def test_stage_hours_from_marks(self):
        t = [1e9 + x for x in (0, 300, 600, 1200, 1800, 9000)]
        h = e.stage_hours({"review": t[2], "qa": t[4], "smoke": t[5]}, t, merged=t[4])
        self.assertAlmostEqual(h["review"], 600 / 3600); self.assertAlmostEqual(h["qa"], 1200 / 3600)
        self.assertNotIn("smoke", h)  # after the merge
        self.assertEqual(e.stage_hours({}, t), {})  # old Feature, nothing recorded

    def test_record_a_step_then_history_row_has_its_stage_time(self):
        """whole path: hooks/stage-record.py writes the store, feature_row reads it back by head SHA"""
        import json, stat, subprocess, tempfile, time
        d = tempfile.mkdtemp(dir=_TMP.name); sha = "c" * 40; now = time.time()
        pj = os.path.join(d, "pr.json")
        json.dump({"headRefOid": sha, "url": "https://github.com/o/r/pull/9", "statusCheckRollup": [], "baseRefName": "main", "state": "OPEN", "isDraft": False, "headRefName": "feat/z", "title": "Z"}, open(pj, "w"))
        gh = os.path.join(d, "gh"); open(gh, "w").write('#!/bin/sh\ncat "$FAKE_PR"\n'); os.chmod(gh, os.stat(gh).st_mode | stat.S_IEXEC)
        ev = os.path.join(d, "ev.txt"); open(ev, "w").write("ok\nPASS\n")
        tool = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "hooks", "stage-record.py")
        env = dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"], FAKE_PR=pj, XDG_STATE_HOME=d)
        env.pop("CLAUDECODE", None)
        r = subprocess.run([sys.executable, tool, "record", "review", "9", "--sha", sha, "--writer", "codex", "--by", "gemini", "--evidence", ev], capture_output=True, text=True, env=env, cwd=d)
        self.assertEqual(r.returncode, 0, r.stdout)
        old = os.environ.get("XDG_STATE_HOME"); os.environ["XDG_STATE_HOME"] = d
        try:
            iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
            pr = {"number": 9, "mergedAt": iso(now + 600), "createdAt": iso(now - 1200), "headRefName": "feat/z", "title": "Z", "headRefOid": sha, "changedFiles": 1, "files": [{"path": "a"}],
                  "commits": [{"committedDate": iso(now - 1100), "messageHeadline": "one"}, {"committedDate": iso(now - 900), "messageHeadline": "two"}]}
            row = e.feature_row("r", pr, {("r", "feat/z"): [now - 1000, now - 500]})
            self.assertIn("review", row["stages"]); self.assertGreater(row["stages"]["review"], 0.15)
            pr["headRefOid"] = "d" * 40  # another head: nothing recorded for it
            self.assertEqual(e.feature_row("r", pr, {("r", "feat/z"): [now - 1000, now - 500]})["stages"], {})
        finally:
            if old is None: os.environ.pop("XDG_STATE_HOME")
            else: os.environ["XDG_STATE_HOME"] = old

    def test_tokens_per_pr_manager_and_delegates(self):
        import json, tempfile
        d = tempfile.mkdtemp(dir=_TMP.name)
        def line(mid, br, cwd, **u): return json.dumps({"gitBranch": br, "cwd": cwd, "timestamp": "2026-12-22T10:00:00Z", "message": {"id": mid, "role": "assistant", "content": "SECRET-TEXT-123", "usage": u}})
        with open(os.path.join(d, "a.jsonl"), "w") as f:
            f.write(line("m1", "feat/t", "/h/.w/r-1", input_tokens=2, cache_creation_input_tokens=100, cache_read_input_tokens=1000, output_tokens=10) + "\n")
            f.write(line("m1", "feat/t", "/h/.w/r-1", input_tokens=2, cache_creation_input_tokens=100, cache_read_input_tokens=1000, output_tokens=30) + "\n")  # the same streamed message again, larger
            f.write(line("m2", "feat/t", "/h/r", input_tokens=1, output_tokens=5) + "\n")
            f.write(line("m3", "other", "/h/r", input_tokens=999, output_tokens=999) + "\n")  # another branch
            f.write(line("m4", "feat/t", "/h/elsewhere", input_tokens=999, output_tokens=999) + "\n")  # another repo
            f.write(line("m6", "feat/t", "/h/r-unrelated", input_tokens=999, output_tokens=999) + "\n")  # a folder that only starts with the repo name is another repo
            f.write(line("m5", "feat/t", "/h/r") .replace('"usage": {}', '"usage": {"input_tokens": null, "output_tokens": true}') + "\n")  # no valid count: skipped, not counted as 0
            f.write(line("m1", "feat/t", "/h/.w/r-1", input_tokens=2, output_tokens=40) + "\n")  # a later chunk without cache counters must not erase the cache_read already seen
            f.write(line("m1", "feat/t", "/h/.w/r-1", input_tokens=1, cache_creation_input_tokens=7, cache_read_input_tokens=3, output_tokens=5) + "\n")  # a later chunk with SMALLER counters must not lower what was seen (largest of each counter wins, not the last)
            f.write("not json\n")
        r = e.manager_tokens("r", "feat/t", pattern=os.path.join(d, "*.jsonl"))
        self.assertEqual(r, {"fresh": 2 + 100 + 40 + 1 + 5, "cache_read": 1000, "messages": 2})  # one count per message id, usage only
        self.assertNotIn("SECRET-TEXT-123", json.dumps(r))
        self.assertIsNone(e.manager_tokens("r", "no/such", pattern=os.path.join(d, "*.jsonl")))  # unknown, never 0
        self.assertIsNone(e.manager_tokens("r", "feat/t", pattern=os.path.join(d, "none*.jsonl")))
        log = os.path.join(d, "delegations.jsonl")
        with open(log, "w") as f:
            for r_ in ({"branch": "feat/t", "tokens": 100, "time": 1}, {"branch": "feat/t", "tokens": None, "time": 2}, {"branch": "feat/t", "tokens": 7, "time": 99}, {"branch": "other", "tokens": 5, "time": 1}): f.write(json.dumps(r_) + "\n")
        self.assertEqual(e.delegate_tokens("feat/t", merged=50, log=log), {"tokens": 100, "runs": 2, "runs_without_tokens": 1})  # a run after the merge is not this PR's
        self.assertEqual(e.delegate_tokens("feat/n", log=_w(d, [{"branch": "feat/n", "tokens": None, "time": 1}])), {"tokens": None, "runs": 1, "runs_without_tokens": 1})  # runs seen, no count: unknown, not 0
        self.assertIsNone(e.delegate_tokens("nobody", log=log))
        self.assertIsNone(e.delegate_tokens("feat/t", log=os.path.join(d, "missing.jsonl")))

    def test_actual_records_tokens_next_to_hours(self):
        """cmd_actual end to end with the outside world replaced: the record gets tokens, the old keys stay, unknown is `not recorded`"""
        import argparse, contextlib, io
        saved = {k: getattr(e, k) for k in ("gh", "feature_row", "transcript_events", "delegate_spans", "aidlc_path", "update_aidlc", "manager_tokens", "delegate_tokens")}
        got = {}
        e.gh = lambda *a: {"headRefName": "feat/t", "mergedAt": "2026-12-22T10:00:00Z"} if a[0] == "pr" else {"nameWithOwner": "o/r"}
        e.feature_row = lambda *a: {"pr": 9, "wall_h": 1.234, "active_h": 0.5}
        e.transcript_events = lambda repos: {}; e.delegate_spans = lambda: ()
        e.aidlc_path = lambda: ("/x", "feat/t"); e.update_aidlc = lambda k, v: got.update({k: v})
        try:
            e.manager_tokens = lambda *a, **k: {"fresh": 10, "cache_read": 20, "messages": 2}
            e.delegate_tokens = lambda *a, **k: {"tokens": 7, "runs": 2, "runs_without_tokens": 1}
            out = io.StringIO()
            with contextlib.redirect_stdout(out): e.cmd_actual(argparse.Namespace(pr="9", repo="o/r"))
            self.assertEqual(got["actual"], {"pr": 9, "wall_h": 1.23, "active_h": 0.5, "tokens": {"manager": {"fresh": 10, "cache_read": 20, "messages": 2}, "delegates": {"tokens": 7, "runs": 2, "runs_without_tokens": 1}}})
            self.assertIn("manager 10 fresh + 20 cache-read, delegates 7 (1 of 2 runs had no token count)", out.getvalue())
            e.manager_tokens = lambda *a, **k: None; e.delegate_tokens = lambda *a, **k: {"tokens": None, "runs": 1, "runs_without_tokens": 1}
            out = io.StringIO()
            with contextlib.redirect_stdout(out): e.cmd_actual(argparse.Namespace(pr="9", repo="o/r"))
            self.assertEqual(got["actual"]["tokens"]["manager"], "not recorded")  # never 0
            self.assertIn("manager not recorded, delegates not recorded", out.getvalue())
            self.assertEqual(got["actual"]["tokens"]["delegates"], {"tokens": None, "runs": 1, "runs_without_tokens": 1})  # runs seen, no count: null tokens, not 0
            e.delegate_tokens = lambda *a, **k: None  # no run at all for the branch
            out = io.StringIO()
            with contextlib.redirect_stdout(out): e.cmd_actual(argparse.Namespace(pr="9", repo="o/r"))
            self.assertEqual(got["actual"]["tokens"]["delegates"], "not recorded")
            self.assertNotIn("runs had no token count", out.getvalue())
        finally:
            for k, v in saved.items(): setattr(e, k, v)

    def test_stage_hours_and_not_enough_history(self):
        rows = [{**r, "stages": {"qa": 0.3}} for r in hist(5, 1.0)]
        self.assertEqual(e.stage_report(rows), ["per-stage qa: not enough stage history (5 of 20)"])
        self.assertIn("held-out coverage", e.stage_report([{**r, "stages": {"qa": 0.3}} for r in hist(30, 1.0)], 2, 3, 0)[0])
        self.assertTrue(e.stage_report(hist(5, 1.0))[0].startswith("per-stage: not enough stage history (0 of 20)"))
