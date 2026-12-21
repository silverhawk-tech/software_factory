import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import estimate as e
_TMP = tempfile.TemporaryDirectory()  # every temp dir of this file lives here and goes when the run ends

def row(c, f, h, m=0): return {"tickets": c, "files": f, "risky": 0, "active_h": h, "merged": m, "transcript": True}

def hist(n, hours, start=0):
    return [{**row(2, 3, hours, start + i), "repo": "r", "pr": start + i} for i in range(n)]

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
        r = subprocess.run([sys.executable, tool, "record", "review", "9", "--sha", sha, "--writer", "claude", "--by", "gemini", "--evidence", ev], capture_output=True, text=True, env=env, cwd=d)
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

    def test_stage_hours_and_not_enough_history(self):
        rows = [{**r, "stages": {"qa": 0.3}} for r in hist(5, 1.0)]
        self.assertEqual(e.stage_report(rows), ["per-stage qa: not enough stage history (5 of 20)"])
        self.assertIn("held-out coverage", e.stage_report([{**r, "stages": {"qa": 0.3}} for r in hist(30, 1.0)], 2, 3, 0)[0])
        self.assertTrue(e.stage_report(hist(5, 1.0))[0].startswith("per-stage: not enough stage history (0 of 20)"))
