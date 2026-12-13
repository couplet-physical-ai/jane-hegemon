"""kit:insert (opt-in, routine_cfg insert; challenge v:jam -> withheld kit:reseat) on the routine's pure logic: the seat
tolerance check, the jam detector on synthetic cuboids, the withheld list, the restore truth table, and run_insert's
flow with the perception and the arm stubbed.

Needs numpy and scipy (the routine's own imports); the lab's modules are stubbed when absent:
    python -m unittest tasks.kit.tests.test_insert
"""
from __future__ import annotations

import importlib.util
import math
import unittest

HAVE = all(importlib.util.find_spec(m) is not None for m in ("numpy", "scipy"))

DOCK = {"center": [0.44, 0.30], "half": [0.004, 0.004], "surface_z": 0.80, "drop_clear": 0.004, "item_yaw_deg": [0]}
CHECK = {"center": [0.44, 0.30], "half": [0.07, 0.04], "surface_z": 0.80}
TARGET = {"name": "drive", "size": [0.147, 0.102, 0.026], "mass": 0.6, "mu": 0.5, "faces": [2]}


@unittest.skipUnless(HAVE, "numpy/scipy not importable (run under the Orb venv)")
class Insert(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tasks.kit.tests.test_reorient import _stub_lab
        _stub_lab()
        global np, R
        import numpy as np  # noqa: F811
        from tasks.kit import routine as R  # noqa: F811

    def routine(self, rc: dict | None = None, kit=None):
        rc = {"target": TARGET, "pick": {"center": [0.46, 0.0], "half": [0.1, 0.1], "surface_z": 0.78}, "place": DOCK,
              "place_check": CHECK, "insert": {}, **(rc or {})}
        r = R.PickPlace.__new__(R.PickPlace)
        r.rc = rc
        r.cur = {k: rc[k] for k in ("target", "pick", "place", "place_check") if k in rc}
        r.size = np.asarray(TARGET["size"], float)
        r.HM_RES = 0.004
        r.world_T_stage = np.eye(4)
        r.spot = None
        r.placed, r.events = {}, []
        r.mainline, r.report_fn, r.next_action, r.withheld_fired, r.kit = False, None, None, [], kit
        r.cfg = {"retries": 2}
        r.note = lambda *a, **k: None
        r.caption = lambda *a, **k: None
        return r

    def cub(self, x=0.44, y=0.30, h=0.026, yaw=0.0, major=0.147, minor=0.102, cells=900):
        return R.Cuboid(np.array([x, y, 0.80 + h]), major, minor, h, yaw, cells)

    def test_withheld_list(self):
        base = ["kit:look_again", "kit:regrasp"]
        self.assertEqual(self.routine().withhold(None), base + ["kit:reseat"])
        r = self.routine()
        r.rc.pop("insert")
        self.assertEqual(r.withhold(None), base)
        r = self.routine({"insert": None})
        self.assertEqual(r.withhold(None), base)

    def test_seat_check(self):
        r = self.routine()
        self.assertEqual(r.seat_check(self.cub()), (True, ""))
        self.assertEqual(r.seat_check(self.cub(yaw=math.pi))[0], True)           # either way round
        self.assertFalse(r.seat_check(None)[0])
        self.assertIn("seated height", r.seat_check(self.cub(h=0.036))[1])
        self.assertIn("centre", r.seat_check(self.cub(x=0.46))[1])
        self.assertIn("turned", r.seat_check(self.cub(yaw=math.radians(12)))[1])
        self.assertTrue(r.seat_check(self.cub(yaw=math.radians(6)))[0])
        r2 = self.routine({"insert": {"yaw_deg": 90}})
        self.assertFalse(r2.seat_check(self.cub())[0])
        self.assertTrue(r2.seat_check(self.cub(yaw=math.pi / 2))[0])

    def test_square_item_seats_every_quarter_turn(self):
        r = self.routine({"target": {**TARGET, "size": [0.07, 0.07, 0.12]}})
        r.cur["target"] = r.rc["target"]
        r.size = np.asarray([0.07, 0.07, 0.12])
        c = lambda yaw: R.Cuboid(np.array([0.44, 0.30, 0.92]), 0.07, 0.07, 0.12, yaw, 300)
        self.assertTrue(r.seat_check(c(math.pi / 2))[0])
        self.assertTrue(r.seat_check(c(math.radians(93)))[0])
        self.assertFalse(r.seat_check(c(math.radians(45)))[0])

    def test_dock_look_widens_by_look_widen_m(self):
        seen = []
        for cfg, want in (({}, 0.0), ({"look_widen_m": 0.05}, 0.05)):
            r = self.routine({"insert": cfg})
            r.look = lambda key, widen=0.0: (seen.append((key, widen)), ([], None))[1]
            r.dock_look()
            self.assertEqual(seen[-1], ("place_check", want))

    def test_jam_detector(self):
        r = self.routine()
        self.assertIsNone(r.jammed([]))
        self.assertIsNone(r.jammed([self.cub()]))                                # seated
        j = r.jammed([self.cub(h=0.05, yaw=math.radians(25), major=0.12, minor=0.09)])   # on the lip, tilted
        self.assertIsNotNone(j)
        self.assertIn("lip", j["why"])
        self.assertAlmostEqual(j["cuboid"].height, 0.026)                        # the known footprint and height
        self.assertAlmostEqual(j["cuboid"].major, 0.147)
        j = r.jammed([self.cub(yaw=math.radians(20))])                          # in, but turned
        self.assertIn("turned", j["why"])
        self.assertIsNone(r.jammed([self.cub(h=0.15)]))                          # far too high: not the item
        self.assertIsNone(r.jammed([self.cub(h=0.05, major=0.3)]))               # too big: not the item
        self.assertIsNone(r.jammed([self.cub(h=0.05, major=0.03, minor=0.03)]))  # a sliver

    def allowed(self, kit, cur_action, next_action=None):
        r = self.routine(kit=kit)
        r.withhold(None)
        r.cur_action, r.next_action = cur_action, next_action
        return r._allowed("reseat", "why")

    def test_restore_key(self):
        on = {"restore_branch": True}
        for kit in (None, {}, {"restore_branch": False}):
            for act in (None, "REPLAN_TO_OBSERVED", "REGRASP", "RETRY_STAGE"):
                self.assertFalse(self.allowed(kit, act), (kit, act))
        self.assertTrue(self.allowed(on, "REPLAN_TO_OBSERVED"))
        self.assertTrue(self.allowed(on, "REGRASP"))
        self.assertFalse(self.allowed(on, "RETRY_STAGE"))
        self.assertTrue(self.routine()._allowed("reseat", "x"))                  # the teacher runs it

    def _flow(self, looks, mainline=False, kit=None, reseat_ok=True, place_ok=True):
        """run_insert with the dock looks scripted (a list of cuboid lists) and the arm stubbed."""
        r = self.routine(kit=kit)
        if mainline:
            r.withhold(None)
        seq = list(looks)
        calls = []

        def dock_look():
            cs = seq.pop(0) if seq else []
            return cs, next((c for c in cs if math.isfinite(r.match(c))), None)
        r.dock_look = dock_look
        r.reseat = lambda jam, cs: (calls.append("reseat"), R.StepResult(reseat_ok, "" if reseat_ok else "x"))[1]

        def run_step(action):
            calls.append("pickplace")
            return {"success": place_ok, "reason": "" if place_ok else "placement not verified (pole camera)", "arm": "left"}
        r.run_step = run_step
        r.held = None
        return r.run_insert(None), calls, r

    def test_flow_nominal(self):
        v, calls, _ = self._flow([[], [self.cub()]])
        self.assertTrue(v["success"])
        self.assertEqual(calls, ["pickplace"])

    def test_flow_jam_teacher(self):
        jam = self.cub(h=0.05, yaw=math.radians(25), major=0.12, minor=0.09)
        v, calls, _ = self._flow([[jam], [self.cub()]])
        self.assertTrue(v["success"])
        self.assertEqual(calls, ["reseat"])

    def test_flow_jam_mainline_withheld(self):
        jam = self.cub(h=0.05, yaw=math.radians(25), major=0.12, minor=0.09)
        v, calls, r = self._flow([[jam], [self.cub()]], mainline=True)
        self.assertFalse(v["success"])
        self.assertEqual(calls, [])
        self.assertIn("lip", v["reason"])
        self.assertEqual(r.withheld_fired[0]["id"], "kit:reseat")

    def test_flow_jam_mainline_restored(self):
        jam = self.cub(h=0.05, yaw=math.radians(25), major=0.12, minor=0.09)
        r = self.routine(kit={"restore_branch": True})
        r.withhold(None)
        r.cur_action = "REPLAN_TO_OBSERVED"
        looks = [[jam], [self.cub()]]
        r.dock_look = lambda: ((lambda cs: (cs, next((c for c in cs if math.isfinite(r.match(c))), None)))(looks.pop(0)))
        r.reseat = lambda jam, cs: R.StepResult(True, "")
        r.held = None
        self.assertTrue(r.run_insert(None)["success"])

    def test_flow_teacher_reseats_after_a_bad_seat(self):
        jam = self.cub(h=0.045, yaw=math.radians(30), major=0.12, minor=0.09)
        v, calls, _ = self._flow([[], [jam], [self.cub()]], place_ok=False)
        self.assertTrue(v["success"])
        self.assertEqual(calls, ["pickplace", "reseat"])

    def test_flow_teacher_gives_up(self):
        jam = self.cub(h=0.045, yaw=math.radians(30), major=0.12, minor=0.09)
        v, calls, _ = self._flow([[jam]] * 8, reseat_ok=False)
        self.assertFalse(v["success"])
        self.assertEqual(calls, ["reseat", "reseat"])


if __name__ == "__main__":
    unittest.main()
