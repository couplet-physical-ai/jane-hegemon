"""tasks.kit.cellplan (L13 lot L0): the cell plan of a chain task and the lane-budget fit (pure)."""
import copy
import unittest

from tasks.kit import cellplan as P
from tasks.kit.tests import test_chainjudge as TC


class Plan(unittest.TestCase):
    def test_plan_default_rates(self):
        p = P.plan(TC.task(), full=2, per_start=4)
        self.assertEqual(p["check_errors"], [])
        self.assertEqual(p["stages"], 8)
        self.assertEqual(p["sim_s_full"], 120.0)
        full, seg = p["cells"]
        self.assertEqual((full["kind"], full["n"], full["stages"]), ("full", 2, [1, 8]))
        self.assertEqual((seg["condition"], seg["n"], seg["stages"]), ("start:K5", 4, [5, 8]))
        self.assertAlmostEqual(full["lane_h"], (120 * 30.7 + 120) / 3600, places=3)
        self.assertEqual(p["n_cells"], 6)
        self.assertEqual(p["stages_without_start_cell"], [1, 2, 3, 4])
        self.assertTrue(p["wall_cap"]["lane_default_covers"])

    def test_chain_1a_size(self):   # 14 stages x 15 s = 210 sim s ~ 1.8 lane-h (families.md)
        self.assertAlmostEqual(P.cell_cost(210)["lane_h"], 1.82, places=2)

    def test_measured_and_card_seconds(self):
        t = TC.task()
        t["gt_cfg"]["chain"]["stages"]["S1"]["sim_s"] = 4
        gt = TC.run(TC.task(), TC.job(), TC.hands())
        m = P.measured_stage_s([gt])
        secs = {s["id"]: s for s in P.plan(t, measured=m)["stage_s"]}
        self.assertEqual(secs["S1"]["source"], "measured")   # measured wins over the card
        t2 = copy.deepcopy(t)
        secs2 = {s["id"]: s for s in P.plan(t2)["stage_s"]}
        self.assertEqual((secs2["S1"]["source"], secs2["S1"]["sim_s"]), ("card", 4.0))
        self.assertEqual(secs2["S2"]["source"], "default")

    def test_head_segment_allowed_with_to(self):
        t = TC.task()
        t["conditions"].append("start:K1")
        t["layout"]["conditions"]["start:K1"] = {"items": {}}
        t["gt_cfg"]["chain"]["starts"]["start:K1"] = {"stage": "S1", "to": "S4", "routine_to": "r4"}
        self.assertEqual(P.plan(t)["check_errors"], [])
        t["gt_cfg"]["chain"]["starts"]["start:K1"].pop("to")
        self.assertTrue(P.plan(t)["check_errors"])

    def test_fits(self):
        p = P.plan(TC.task())
        ok = P.fits([p, p], lanes=8, wall_h=9, budget_h=50)
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(ok["cells"], 12)
        bad = P.fits([p] * 40, lanes=2, wall_h=3, budget_h=10)
        self.assertFalse(bad["ok"])
        self.assertEqual(len(bad["why"]), 2)
        self.assertAlmostEqual(P.makespan([3, 3, 2, 2, 2], 2), 7)   # longest-first (not optimal: 6)


if __name__ == "__main__":
    unittest.main()
