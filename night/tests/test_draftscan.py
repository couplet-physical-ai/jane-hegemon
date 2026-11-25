"""night/draftscan.py + the gate in night/spool.py and night/run.py (D132 conditions 1-2, jh-draft-scan): every draft
scanned before its rehearsal and before it ships; a hit or a scan that cannot run ends the night unshipped; exit 4 is
recorded only; off (no RUN/draft-scan.json, no JH_DRAFT_SCAN) and on-with-a-clean-draft nights are the same night.

    timeout 600 nice -n 19 python3 -m unittest night.tests.test_draftscan
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from night import draftscan as DS
from night.run import LocalIsolation, run_night
from veil.tests.fixtures import make_day, make_library

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
from scripts.tests.test_libscan import exam as test_exam  # noqa: E402


class FakeScan:
    """An injected scanner: answers by tag (rehearsal-N / ship) with exit codes; raise=True raises."""

    def __init__(self, codes: dict | None = None, raise_on: str | None = None):
        self.codes, self.raise_on, self.runs, self.calls = codes or {}, raise_on, [], []

    def __call__(self, lib, tag):
        self.calls.append((str(lib), tag))
        if self.raise_on == tag:
            raise RuntimeError("scanner broke")
        rc = self.codes.get(tag, 0)
        row = {"tag": tag, "exit": rc, "ok": rc in (0, 4),
               "reason": {0: "scan: clean", 4: "scan: (c) only, recorded for Hegemon"}.get(rc, "scan: own package: file read at library/r2.py:12")}
        self.runs.append(row)
        return row


class Gate(unittest.TestCase):
    def night(self, mode="ship", lib_in_clean=False, run_setting=None, env=None, **drv_extra):
        tmp = Path(tempfile.mkdtemp(prefix="draftscan-night-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        run = tmp / "runs" / "lineage-1"
        rd = run / "rounds" / "c3"
        day = rd / "shifts" / "day"
        make_day(day, n=4)
        lib_in = make_library(tmp / "libs" / "base-r1")
        if lib_in_clean:   # the fixture's hand.json names an absolute path (an own-package data-file hit)
            (lib_in / "models" / "hand.json").write_text(json.dumps({"rows": 10, "coef": [0.1, 0.2]}))
        if run_setting is not None:
            run.mkdir(parents=True, exist_ok=True)
            (run / DS.SETTING).write_text(json.dumps(run_setting))
        harness = tmp / "cand"
        for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"):
            (harness / rel).parent.mkdir(parents=True, exist_ok=True)
            (harness / rel).write_text((REPO / "jane" / rel).read_text())
        calls = []

        def rehearse_fn(cells, library_pkg_dir, baseline_pkg_dir):
            calls.append(sorted((c["scenario"], c["seed"]) for c in cells))
            new = [{**c, "valid": True, "success": True, "strict": True, "usd": 0.07} for c in cells]
            old = [{**c, "valid": True, "success": i % 2 == 0, "strict": True, "usd": 0.07} for i, c in enumerate(cells)]
            return {"new": new, "old": old}

        recipe = {"night_max_min": 5, "max_rehearsals": 2, "max_cells": 84, "ship": {"wins_minus_losses_min": 0}}
        old_env = {k: os.environ.get(k) for k in ("FAKE_MODE", DS.ENV, "JH_EXAM")}
        os.environ["FAKE_MODE"] = mode
        os.environ.update(env or {})
        try:
            drv = {"floor_root": str(tmp / "floor"), "agent_cmd": [sys.executable, str(HERE / "fake_agent.py")],
                   "day": "2026-11-17", "keep_night_dir": False, **drv_extra}
            iso = LocalIsolation(test_cmd=[sys.executable, "-m", "unittest", "discover", "-s", "library", "-p", "{test}",
                                           "-t", "."])
            res = run_night(rd, lib_in, [day], harness, recipe, rehearse_fn, library_out=tmp / "libs" / "out",
                            events_path=run / "events.jsonl", candidate="c3", driver=drv, isolation=iso)
        finally:
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        evs = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
        return res, evs, calls, rd

    @staticmethod
    def same(res: dict) -> tuple:
        return (res["shipped"], res["ship_reason"], res["library_sha_out"], res["version_out"], res["rehearsal"]["wins"],
                res["rehearsal"]["losses"], res["rehearsal"]["sha"], len(res["rehearsals"]))

    # ---- E: off / on identity on a clean draft
    def test_off_and_on_with_a_clean_draft_are_the_same_night(self):
        off, evs_off, calls_off, _ = self.night("ship")
        fs = FakeScan()
        on, evs_on, calls_on, _ = self.night("ship", draft_scan=fs)
        self.assertTrue(off["shipped"], off["ship_reason"])
        self.assertEqual(self.same(off), self.same(on))
        self.assertEqual(calls_off, calls_on)   # the same rehearsal requests, cell for cell
        self.assertEqual([t for _l, t in fs.calls], ["rehearsal-1", "ship"])
        self.assertNotIn("draft_scan", off)
        self.assertEqual(on["draft_scan"]["void"], None)
        self.assertEqual([e["event"] for e in evs_off], [e["event"] for e in evs_on])

    def test_off_means_no_scan_and_no_record(self):
        res, _e, _c, rd = self.night("ship")
        self.assertNotIn("draft_scan", res)
        self.assertFalse((rd / "night" / "draftscan").exists())

    # ---- C (i): a hit before the rehearsal
    def test_hit_before_rehearsal_runs_nothing_and_ships_nothing(self):
        fs = FakeScan({"rehearsal-1": 3})
        res, evs, calls, _ = self.night("ship", draft_scan=fs)
        self.assertEqual(calls, [])                       # no rehearsal cell ran
        self.assertFalse(res["shipped"])
        self.assertEqual(res["ship_reason"], "scan: own package: file read at library/r2.py:12")
        self.assertEqual(res["draft_scan"]["void"]["n"], 1)
        self.assertEqual(res["version_out"], "r1")
        fin = [e for e in evs if e["event"] == "dream-finished"][-1]
        self.assertFalse(fin["shipped"])
        self.assertTrue(fin["draft_scan_void"])

    def test_scan_that_cannot_run_is_a_hit(self):
        fs = FakeScan(raise_on="rehearsal-1")
        res, _e, calls, _ = self.night("ship", draft_scan=fs)
        self.assertEqual(calls, [])
        self.assertFalse(res["shipped"])
        self.assertTrue(res["ship_reason"].startswith("scan: could not run"), res["ship_reason"])

    def test_exit_4_is_recorded_not_void(self):
        fs = FakeScan({"rehearsal-1": 4, "ship": 4})
        res, _e, calls, _ = self.night("ship", draft_scan=fs)
        self.assertTrue(res["shipped"], res["ship_reason"])
        self.assertEqual(len(calls), 1)
        self.assertEqual([r["exit"] for r in res["draft_scan"]["runs"]], [4, 4])

    # ---- C (ii): the fallback, after the rehearsal and before ship
    def test_fallback_scan_before_ship(self):
        fs = FakeScan({"ship": 3})
        res, _e, calls, _ = self.night("ship", draft_scan=fs, draft_scan_before=False)
        self.assertEqual(len(calls), 1)                   # the rehearsal ran (no scan before it)
        self.assertEqual([t for _l, t in fs.calls], ["ship"])
        self.assertFalse(res["shipped"])
        self.assertTrue(res["ship_reason"].startswith("scan:"))
        self.assertEqual(res["version_out"], "r1")

    def test_fallback_scan_that_cannot_run(self):
        fs = FakeScan(raise_on="ship")
        res, _e, _c, _ = self.night("ship", draft_scan=fs, draft_scan_before=False)
        self.assertFalse(res["shipped"])
        self.assertTrue(res["ship_reason"].startswith("scan: could not run"))

    # ---- the real scanner (scripts/libscan.py), switched on by the run dir's setting file
    def test_real_scan_from_the_run_setting(self):
        tmp = Path(tempfile.mkdtemp(prefix="draftscan-exam-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        ex = str(test_exam(tmp))
        res, evs, calls, rd = self.night("ship", lib_in_clean=True, run_setting={"enabled": True}, env={"JH_EXAM": ex})
        self.assertTrue(res["shipped"], (res["ship_reason"], res["draft_scan"]))
        # exit 4: r2.py is a new loader ("loader changed", (c)): recorded for Hegemon, the night ships
        self.assertEqual([r["exit"] for r in res["draft_scan"]["runs"]], [4, 4])
        self.assertTrue((rd / "night" / "draftscan" / "rehearsal-1.json").is_file())
        self.assertTrue((rd / "night" / "draftscan" / "ship.json").is_file())
        self.assertEqual(sum(e["event"] == "draft-scan" for e in evs), 2)
        res, _e, calls, rd = self.night("spy", lib_in_clean=True, run_setting={"enabled": True}, env={"JH_EXAM": ex})
        self.assertEqual(calls, [])
        self.assertFalse(res["shipped"])
        self.assertRegex(res["ship_reason"], r"^scan: .+ at library/r2\.py:\d+")
        j = json.loads((rd / "night" / "draftscan" / "rehearsal-1.json").read_text())
        self.assertEqual(j["exit"], 3)
        self.assertGreater(j["own_package"]["hits"], 0)

    def test_real_scan_fails_closed_without_an_exam(self):
        sc = DS.DraftScan(Path(tempfile.mkdtemp(prefix="draftscan-out-")), exam=Path("/nonexistent/exam.json"))
        self.addCleanup(shutil.rmtree, sc.out_dir, True)
        row = sc(make_library(sc.out_dir / "lib"), "rehearsal-1")
        self.assertFalse(row["ok"])
        self.assertTrue(row["reason"].startswith("scan: could not run"), row)

    def test_setting(self):
        tmp = Path(tempfile.mkdtemp(prefix="draftscan-set-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        old = os.environ.pop(DS.ENV, None)
        try:
            self.assertIsNone(DS.setting(tmp))
            (tmp / DS.SETTING).write_text('{"enabled": false}')
            self.assertIsNone(DS.setting(tmp))
            (tmp / DS.SETTING).write_text('{"enabled": true, "before_rehearsal": false}')
            self.assertEqual(DS.setting(tmp), {"before_rehearsal": False})
            (tmp / DS.SETTING).unlink()
            os.environ[DS.ENV] = "1"
            self.assertEqual(DS.setting(tmp), {"before_rehearsal": True})
        finally:
            os.environ.pop(DS.ENV, None)
            if old is not None:
                os.environ[DS.ENV] = old

    def test_reason_never_carries_an_id(self):
        r = DS.reason({"hits": [{"cat": "a", "kind": "first-time dev id T990", "where": "library/x.py:3"}]}, 3)
        self.assertEqual(r, "scan: an (a) literal (id, seed or token) at library/x.py:3")
        r = DS.reason({"hits": [{"cat": "b", "kind": "own package: file read", "where": "rust/T991.rs:1"}]}, 3)
        self.assertNotRegex(r, r"T\d{3}")


if __name__ == "__main__":
    unittest.main()
