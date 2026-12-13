"""scripts/fit_timeouts.py (jh-archive-gate, Nov 28): the archive units' time limits from the data. The prediction from
archive.log lines (compare rate, the read-back's per-file time, the multi-version count of the last check, a killed
check's plan left in staging), max(4 h, 3 x predicted) rounded to 30 min, the drop-ins (written and daemon-reloaded only
on a change), the lineages it covers (enabled path units + the running one), the verifier's limit.

    timeout 300 python3 -m unittest scripts.tests.test_fit_timeouts
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("fit_timeouts", REPO / "scripts/fit_timeouts.py")
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)

# Nov 27 08:28Z, lineage 11's generation-1 boundary sync (archive.log, shortened)
LOG_NOV27 = """\
[2026-11-27T08:28:41Z] sync start lane=boundary reason=boundary-lineage-11 lineage=lineage-11
[2026-11-27T08:32:00Z] fast (timer-fast): previous fast pass still running; waiting up to 1800s
[2026-11-27T08:39:42Z] fast runs/lineage-11 <- /data/jane-hegemon/runs/lineage-11 mode=full rc=0 aws_rc=0 compared=2613528 bytes=74235754187 set=2613528 hard=0 soft=0 reup=0 still=0 link=hard secs=660
[2026-11-27T08:40:23Z] fast other/timing <- /data/jane-hegemon/timing mode=full rc=0 aws_rc=0 compared=1 bytes=1477 set=1 hard=0 soft=0 reup=0 still=0 link=hard secs=11
[2026-11-27T10:36:39Z] sync other/scratch <- /data/jane-hegemon/scratch rc=124 files=293940 bytes=17857514686
[2026-11-27T11:58:14Z] parse-check runs/lineage-11: mode=full, skipped 0 unchanged; 41707 json with more than one version, read 41707 (2709642058 bytes): whole 41707, cut off 0, live 0, not json locally either 0, unread 0 -> OK (with --fix)
[2026-11-27T11:58:16Z] boundary lineage-11 generation=1 recorded (reason=boundary-lineage-11)
[2026-11-27T11:58:16Z] sync done lane=boundary reason=boundary-lineage-11 failures=0 secs=12575
"""
# the same with the timing lines archive.sh writes since jh-archive-gate
LOG_NEW = """\
[2026-11-29T08:00:00Z] sync start lane=boundary reason=lineage-12-end lineage=lineage-12
[2026-11-29T08:10:00Z] fast runs/lineage-12 <- /data/jane-hegemon/runs/lineage-12 mode=full rc=0 aws_rc=0 compared=1000000 bytes=1 set=1000000 hard=0 soft=0 reup=0 still=0 link=hard secs=400
[2026-11-29T08:11:00Z] fast fleet <- /data/jane-hegemon/fleet mode=full rc=0 aws_rc=0 compared=10 bytes=1 set=10 hard=0 soft=0 reup=0 still=0 link=hard secs=1
[2026-11-29T08:21:00Z] parse-check runs/lineage-12: plan json=90000 multi=20000 bytes=1000 skipped=0 listing_secs=500
[2026-11-29T10:21:00Z] parse-check runs/lineage-12: mode=full, skipped 0 unchanged; 20000 json with more than one version, read 20000 (1 bytes): whole 20000, cut off 0, live 0, not json locally either 0, unread 0 -> OK (with --fix) secs=7800 reads_secs=8000
[2026-11-29T10:21:02Z] sync done lane=boundary reason=lineage-12-end failures=0 secs=8462
"""


class Predict(unittest.TestCase):
    def test_measured_from_the_nov27_boundary(self):
        m = F.measure(LOG_NOV27.splitlines(), now=F.epoch("2026-11-27T12:00:00Z"))
        self.assertEqual(m["obs"]["lineage-11"], [(41707, 2613528, "2026-11-27T11:58:14Z")])
        self.assertEqual(m["points"][0]["parse_check_s"], 11871)    # 08:40:23 -> 11:58:14
        self.assertAlmostEqual(m["rates"]["cmp_fps"], 2613528 / 660)
        # (11871 - 2613528 / 3000) / 41707 = 0.264 < the bootstrap 0.30: the slower one is used
        self.assertEqual(m["rates"]["s_per_multi"], F.BOOT["s_per_multi"])
        self.assertAlmostEqual(m["rates"]["multi_ratio"], max(F.BOOT["multi_ratio"], 41707 / 2613528))

    def test_timing_lines_measure_listing_and_reads_directly(self):
        m = F.measure(LOG_NEW.splitlines(), now=F.epoch("2026-11-29T11:00:00Z"))
        self.assertAlmostEqual(m["rates"]["list_fps"], 1000000 / 500)      # slower than the bootstrap 3,000/s
        self.assertAlmostEqual(m["rates"]["s_per_multi"], 8000 / 20000 if 8000 / 20000 > 0.30 else 0.30)
        self.assertEqual(m["points"][0]["parse_check_s"], 7800)
        self.assertEqual(m["rates"]["wait_s"], F.BOOT["wait_s"])        # no fast pass in 48 h: bootstrap

    def test_a_killed_checks_plan_in_staging_is_an_observation(self):
        lines = LOG_NOV27.splitlines() + [
            "[2026-11-28T10:07:17Z] sync start lane=boundary reason=boundary-lineage-11 lineage=lineage-11",
            "[2026-11-28T10:22:58Z] fast runs/lineage-11 <- /x mode=full rc=0 aws_rc=0 compared=3875007 bytes=1 set=1 "
            "hard=0 soft=0 reup=2 still=0 link=hard secs=941"]
        plans = [("runs/lineage-11", 45121, F.epoch("2026-11-28T10:43:03Z"))]
        m = F.measure(lines, now=F.epoch("2026-11-28T22:00:00Z"), plans=plans)
        self.assertEqual(m["obs"]["lineage-11"][-1], (45121, 3875007, "2026-11-28T10:43:03Z"))
        multi, why = F.estimate_multi("lineage-11", 4337518, m)
        self.assertEqual(multi, int(45121 * 4337518 / 3875007))
        self.assertIn("scaled", why)
        multi, why = F.estimate_multi("lineage-12", 100000, m)        # no count yet: the largest ratio measured
        self.assertEqual(multi, int(100000 * m["rates"]["multi_ratio"]))

    def test_lineage_11_now_fits_well_over_4h_and_a_small_lineage_keeps_4h(self):
        r = dict(F.BOOT, cmp_fps=3350.0)
        p = F.predict(4337518, 50506, r)
        self.assertEqual(set(p["parts"]), {"wait_fast_lock", "compare", "small_prefixes", "listing", "reads", "fixed"})
        self.assertGreater(p["total"], 4 * 3600)                   # the reads alone: 50,506 x 0.30 s = 4.2 h
        lim = F.limit_s(p["total"])
        self.assertEqual(lim % 1800, 0)
        self.assertGreaterEqual(lim, 3 * p["total"])
        self.assertLess(lim, 3 * p["total"] + 1800)
        self.assertEqual(F.limit_s(F.predict(10403, 249, r)["total"]), 4 * 3600)
        self.assertEqual(F.limit_s(0), 4 * 3600)

    def test_freak_slow_compare_does_not_set_the_rate(self):
        rates = [4160, 3570, 4300, 189, 1762, 3960, 3216, 4173, 3443, 3793, 3959, 3349, 4151, 3655, 3786, 4117, 3833]
        self.assertGreater(F.low(rates), 3000)
        self.assertEqual(F.low([100.0]), 100.0)

    def test_verifier_limit(self):
        self.assertEqual(F.verify_limit_s(10, 10), 2 * 3600)
        v = F.verify_limit_s(4337518, 119184789195)
        self.assertGreater(v, 3 * 119184789195 / F.VERIFY["bps"])
        self.assertEqual(v % 1800, 0)


class Apply(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-fit-"))
        self.root, self.adir, self.units = self.tmp / "root", self.tmp / "archive", self.tmp / "units"
        for n in (9, 11):
            d = self.root / f"runs/lineage-{n}"
            d.mkdir(parents=True)
            (d / "ADOPTION-RULE.md").write_text("r")
            (d / "ended.json").write_text("{}")
        (self.root / "runs/lineage-12").mkdir(parents=True)
        (self.root / "runs/lineage-12/ADOPTION-RULE.md").write_text("r")      # running, path unit not enabled yet
        wants = self.units / "default.target.wants"
        wants.mkdir(parents=True)
        for n in (9, 11):
            (wants / f"jh-archive-boundary@lineage-{n}.path").symlink_to("/dev/null")
        self.adir.mkdir()
        (self.adir / "archive.log").write_text(LOG_NOV27)
        pref = {"runs/lineage-9": {"files": 91361, "bytes": 1}, "runs/lineage-11": {"files": 4337518, "bytes": 2},
                "runs/lineage-12": {"files": 50000, "bytes": 3}}
        (self.adir / "index-state.json").write_text(json.dumps({"prefixes": pref}))
        self.reloads = 0

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def reload(self):
        self.reloads += 1

    def test_dropins_written_and_reloaded_only_on_a_change(self):
        t = F.table(self.root, self.adir, self.units)
        self.assertEqual([r["lineage"] for r in t["rows"]], [9, 11, 12])
        self.assertEqual(t["running"], 12)
        ch = F.apply(t, self.units, reload=self.reload)
        self.assertEqual(len(ch), 3)
        self.assertEqual(self.reloads, 1)
        txt = (self.units / "jh-archive-boundary@lineage-11.service.d/timeout.conf").read_text()
        lim11 = [r for r in t["rows"] if r["lineage"] == 11][0]["limit_s"]
        self.assertIn(f"[Service]\nTimeoutStartSec={lim11}\n", txt)
        self.assertGreater(lim11, 4 * 3600)
        self.assertIn("TimeoutStartSec=14400", (self.units / "jh-archive-boundary@lineage-9.service.d/timeout.conf").read_text())
        t2 = F.table(self.root, self.adir, self.units)
        self.assertEqual(F.apply(t2, self.units, reload=self.reload), [])
        self.assertEqual(self.reloads, 1)                           # nothing changed: no daemon-reload
        p = json.loads((self.adir / "index-state.json").read_text())
        p["prefixes"]["runs/lineage-11"]["files"] *= 2               # the run dir doubled: a new value, one reload
        (self.adir / "index-state.json").write_text(json.dumps(p))
        ch = F.apply(F.table(self.root, self.adir, self.units), self.units, reload=self.reload)
        self.assertEqual(len(ch), 1)
        self.assertTrue(ch[0].startswith(f"lineage-11: TimeoutStartSec {lim11} -> "))
        self.assertEqual(self.reloads, 2)

    def test_only_the_newest_lineage_counts_as_running(self):
        self.assertEqual(F.running_lineage(self.root), 12)
        (self.root / "runs/lineage-12/ended.json").write_text("{}")
        (self.root / "runs/lineage-1").mkdir()
        (self.root / "runs/lineage-1/ADOPTION-RULE.md").write_text("r")    # old, never got an ended.json
        self.assertIsNone(F.running_lineage(self.root))

    def test_limit_for(self):
        self.assertEqual(F.limit_for(11, self.root, self.adir),
                         [r for r in F.table(self.root, self.adir, self.units)["rows"] if r["lineage"] == 11][0]["limit_s"])
        self.assertGreaterEqual(F.limit_for(11, self.root, self.adir, kind="verify"), 2 * 3600)

    def test_staging_plan_is_read(self):
        d = self.adir / "staging/parse.abc"
        d.mkdir(parents=True)
        (d / "plan").write_text("289011 45121 2939464171 0\n")
        (d / "keys.jsonl").write_text(json.dumps(["runs/lineage-11/driver.json", 1, "x"]) + "\n")
        self.assertEqual([(p, n) for p, n, _ in F.staging_plans(self.adir)], [("runs/lineage-11", 45121)])


if __name__ == "__main__":
    unittest.main()
