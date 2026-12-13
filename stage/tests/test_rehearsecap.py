"""stage/rehearsecap.py: the whole-generation rehearsal's knobs (D106) are off by default, refuse to act on a lineage
run dir or without the rehearsal marker, and the coverage subset keeps every task, profile, condition family and part."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import rehearsecap as RC
from ci import withheld as WH


def cell(s, rep=0, seed=0):
    return {"scenario": s, "rep": rep, "seed": seed}


class Knobs(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.out = Path(self.td.name) / "out"
        self.out.mkdir()
        self.env = mock.patch.dict(os.environ, {k: "" for k in (*RC.KNOBS, "JH_REHEARSE_OUT")})
        self.env.start()
        for k in (*RC.KNOBS, "JH_REHEARSE_OUT"):
            os.environ.pop(k, None)

    def tearDown(self):
        self.env.stop()
        self.td.cleanup()

    def test_off_by_default(self):
        cells = [cell(f"P4a/nominal/reg", r, r) for r in range(40)]
        self.assertIsNone(RC.cap(None))
        self.assertIs(RC.maybe_trim(cells, Path("/data/jane-hegemon/runs/lineage-9"), {}), cells)
        self.assertEqual(RC.lab_commit("b069f37", Path("/data/jane-hegemon/runs/lineage-9")), "b069f37")
        self.assertEqual(RC.night_min(120, Path("/data/jane-hegemon/runs/lineage-9/rounds/x")), 120)

    def test_refused_without_marker(self):
        os.environ["JH_REHEARSE_CAP"] = "8"
        os.environ["JH_REHEARSE_OUT"] = str(self.out)
        with self.assertRaises(RC.RehearsalRefused):
            RC.cap(self.out / "run")

    def test_refused_on_a_lineage_run_dir(self):
        (self.out / RC.MARKER).write_text("{}")
        os.environ.update(JH_REHEARSE_OUT=str(self.out), JH_REHEARSE_LAB_COMMIT="0c2757a", JH_REHEARSE_CAP="8",
                          JH_REHEARSE_NIGHT_MIN="20")
        live = Path("/data/jane-hegemon/runs/lineage-9")
        with self.assertRaises(RC.RehearsalRefused):
            RC.lab_commit("b069f37", live)
        with self.assertRaises(RC.RehearsalRefused):
            RC.cap(live)
        with self.assertRaises(RC.RehearsalRefused):
            RC.night_min(120, live / "rounds" / "g0-x")

    def test_acts_in_a_rehearsal(self):
        (self.out / RC.MARKER).write_text("{}")
        os.environ.update(JH_REHEARSE_OUT=str(self.out), JH_REHEARSE_LAB_COMMIT="0c2757a", JH_REHEARSE_CAP="8",
                          JH_REHEARSE_NIGHT_MIN="20")
        run = self.out / "run"
        self.assertEqual(RC.lab_commit("b069f37", run), "0c2757a")
        self.assertEqual(RC.cap(run), 8)
        self.assertEqual(RC.night_min(120, run / "rounds" / "g0-x"), 20)
        self.assertEqual(RC.night_min(10, run), 10)   # never longer than the recipe's own cap
        os.environ["JH_REHEARSE_NIGHTS"] = "1"
        self.assertEqual(RC.nights(2), 1)
        self.assertEqual(RC.nights(1), 1)

    def test_nights_refused_without_marker(self):
        self.assertEqual(RC.nights(2), 2)
        os.environ.update(JH_REHEARSE_NIGHTS="1", JH_REHEARSE_OUT=str(self.out))
        with self.assertRaises(RC.RehearsalRefused):
            RC.nights(2)

    def test_lanes_box_knob_refused_outside_a_rehearsal(self):
        from stage import lanes as L
        os.environ["JH_REHEARSE_BOXES"] = "i-abc:2"
        try:
            fv = L.FleetView(refresh=False, campaigns="*")
            with mock.patch.object(L.FleetView, "status", return_value={"boxes": [], "ts": 0}), \
                    mock.patch.object(L.fstate, "load", return_value={"boxes": {}}):
                with self.assertRaises(RC.RehearsalRefused):
                    fv.boxes()
        finally:
            os.environ.pop("JH_REHEARSE_BOXES", None)


class L2Margin(unittest.TestCase):
    def test_a_rehearsal_leaves_the_last_l2_slots_to_the_lineages(self):
        from stage import lanes as L
        with tempfile.TemporaryDirectory() as td:
            led = L.Ledger(Path(td) / "lanes.json", Path(td) / "l2.json", cap=14)
            for i in range(2):   # a lineage's two L2-on lanes
                self.assertIsNotNone(led.reserve("lin", f"a{i}", "box-a", True, 6, ["c"]))
            with mock.patch.dict(os.environ, {"JH_REHEARSE_BOXES": "@x", "JH_REHEARSE_OUT": td}):
                self.assertIsNone(led.reserve("reh", "r0", "box-b", True, 6, ["c"]))      # 14 - 2 < margin 12
                self.assertIsNotNone(led.reserve("reh", "r1", "box-b", False, 6, ["c"]))  # L2-off: no margin
            self.assertIsNotNone(led.reserve("lin", "a2", "box-a", True, 6, ["c"]))       # the lineage still gets it


class HeldOut(unittest.TestCase):
    def test_a_rehearsal_never_releases_heldout(self):
        from stage import round as R
        with mock.patch.dict(os.environ, {"JH_REHEARSE_OUT": "/tmp/x"}):
            with self.assertRaises(RC.RehearsalRefused):
                R.heldout_cells(Path("/tmp/run"), ["H1"], False)
            with self.assertRaises(RC.RehearsalRefused):
                R.ft_heldout_cells(Path("/tmp/run"), ["F1"], False)


class Trim(unittest.TestCase):
    def cells(self):
        out = []
        for t, conds in (("P4a", ["nominal", "v1:pose_far", "v2:missing_object"]), ("T306", ["nominal", "v:glare"]),
                         ("T911", ["nominal", "v:tight"]), ("T914", ["nominal", "v:x"])):
            for c in conds:
                for p in ("reg", "hard"):
                    for r in range(4):
                        out.append(cell(f"{t}/{c}/{p}", r, 960000 + r))
        return out

    def test_coverage(self):
        exam = {"first_time": {"tasks": {"T914": {}}}, "graduated": {"tasks": {"T306": {}, "T911": {}}}}
        with mock.patch("stage.firsttime.graduated_tids", return_value=["T306", "T911"]):
            t = RC.trim(self.cells(), 6, exam)
        parts = [RC.parts_of(c) for c in t]
        self.assertEqual({p[0] for p in parts}, {"P4a", "T306", "T911", "T914"})          # every task
        self.assertEqual({p[3] for p in parts}, {"reg", "hard"})                            # touch faults: hard cells
        self.assertEqual({p[2] for p in parts}, {"nominal", "v1", "v2", "v"})               # every condition family
        self.assertTrue(all(c["rep"] == 0 for c in t))                                     # lowest rep: off/on pair
        self.assertEqual(t, RC.trim(self.cells(), 6, exam))                                 # deterministic

    def test_cap_fills_groups_and_small_arms_untouched(self):
        cs = self.cells()
        self.assertEqual(RC.trim(cs[:5], 10), cs[:5])
        big = RC.trim(cs, 14)
        self.assertEqual(len(big), 14)
        self.assertEqual(len({c["scenario"] for c in big}), 14)


class Expected(unittest.TestCase):
    def test_lineage9_counts(self):
        exam_p = Path(__file__).resolve().parents[2] / "pack" / "exams" / "lineage-9.json"
        WH.require_withheld(exam_p, "the lineage-9 exam")
        from stage import round as R   # its module EXAM is whatever exam the first importer had: use lineage 9's
        exam = json.loads(exam_p.read_text())
        with mock.patch.dict(os.environ, {"JH_EXAM": str(exam_p)}), mock.patch.object(R, "EXAM", exam):
            e = RC.expected(exam, 16)
        self.assertGreaterEqual(e["dev"], 19)     # one per dev task at least (19 in lineage 9), whatever the cap
        self.assertLess(e["dev"], e["dev_full"])
        self.assertLessEqual(e["guard"], e["guard_full"])


if __name__ == "__main__":
    unittest.main()


class ConditionCover(unittest.TestCase):
    """JH_REHEARSE_COVER=condition (overseer 11:58Z Nov 29, D111 rule 4 for lineage 12): the scored dev arms keep one cell
    per (task, condition) whatever the cap; other arms and an unset knob are as before."""

    CELLS = [cell(f"{t}/{c}/{p}", r, 960000 + 20 * i + r) for i, (t, c, p) in enumerate(
        [(t, c, p) for t, cs in (("P4a", ["nominal", "v1:a", "v1:b", "v2:c", "v2:d", "v2:e"]), ("T461", ["nominal", "v:jam"]),
                                 ("T570", ["nominal", "v:jam", "v:stacked"]))
         for c in cs for p in ("reg", "hard")]) for r in (0, 1)]

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        out = Path(self.td.name)
        (out / "REHEARSAL.json").write_text("{}")
        self.env = mock.patch.dict(os.environ, {"JH_REHEARSE_OUT": str(out), "JH_REHEARSE_CAP": "4"})
        self.env.start()
        os.environ.pop("JH_REHEARSE_COVER", None)

    def tearDown(self):
        self.env.stop()
        self.td.cleanup()

    def tc(self, cells):
        return {tuple(c["scenario"].split("/")[:2]) for c in cells}

    def test_every_task_condition_in_the_scored_dev_arms(self):
        want = self.tc(self.CELLS)
        before = RC.maybe_trim(self.CELLS, None, None, "dev-off")
        self.assertLess(len(self.tc(before)), len(want))           # cap 4: the family subset misses conditions
        os.environ["JH_REHEARSE_COVER"] = "condition"
        for ph in ("dev-off", "dev-on"):
            got = RC.maybe_trim(self.CELLS, None, None, ph)
            self.assertEqual(self.tc(got), want)                    # every (task, condition) once, nominal included
            self.assertEqual(len(got), len(want))                   # and no more than one cell each here
            self.assertTrue(all(c["rep"] == 0 for c in got))        # the lowest (rep, seed) cell of each group
        self.assertEqual(RC.maybe_trim(self.CELLS, None, None, "g0-guard"), before if False else RC.trim(self.CELLS, 4))
        self.assertEqual(RC.maybe_trim(self.CELLS, None, None, "day"), RC.trim(self.CELLS, 4))

    def test_bad_value_and_marker(self):
        os.environ["JH_REHEARSE_COVER"] = "task"
        with self.assertRaises(RC.RehearsalRefused):
            RC.cover(None)
        os.environ["JH_REHEARSE_COVER"] = "condition"
        os.environ["JH_REHEARSE_OUT"] = "/nonexistent-out"
        with self.assertRaises(RC.RehearsalRefused):
            RC.cover(None)

    def test_kind_sub(self):
        self.assertEqual(RC.kind_sub(None), {})
        os.environ["JH_REHEARSE_KIND_SUB"] = "6000:4500"
        try:
            self.assertEqual(RC.kind_sub(None), {"6000": "4500"})
            os.environ["JH_REHEARSE_KIND_SUB"] = "6000"
            with self.assertRaises(RC.RehearsalRefused):
                RC.kind_sub(None)
        finally:
            os.environ.pop("JH_REHEARSE_KIND_SUB", None)
