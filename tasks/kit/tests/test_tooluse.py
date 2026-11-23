"""D99 family 5 (tool use) kit module (era2-tool): tool builders, the Orb text, the referee kind, the withheld branches and
the family-5 prototypes' episodes. Stdlib parts always run; the referee kind needs numpy (the Orb venv:
/data/jane-hegemon/orbsrc/orb-venv/bin/python -m unittest tasks.kit.tests.test_tooluse)."""
from __future__ import annotations

import importlib.util
import json
import math
import types
import unittest
from pathlib import Path

import tasks.kit as K
from tasks.kit import tooluse as TU

ROOT = Path(__file__).resolve().parents[2]
HAVE_NP = importlib.util.find_spec("numpy") is not None


class Builders(unittest.TestCase):
    def test_rake_geometry_and_mass(self):
        g = TU.rake(reach=0.26, head_h=0.07)
        self.assertAlmostEqual(g["post_top"], 0.07 + 0.008 + 0.05, places=9)
        self.assertAlmostEqual(g["face_pull"], 0.26 - 0.002, places=9)
        self.assertAlmostEqual(g["face_push"], 0.26 + 0.002, places=9)
        self.assertEqual(g["post"], [0.044, 0.016, g["post_top"]])   # across, along the shaft (the fingers close along it)
        self.assertTrue(0.08 < g["mass"] < 0.2, g["mass"])
        self.assertTrue(0.0 < g["com"][0] < 0.26)                      # the head end is the heavy end
        self.assertLess(TU.weight_moment(g), 0.2)                      # N m the grip carries holding it level
        self.assertTrue(all(v >= 0 for v in g["inertia"][:3]))
        # every collider is a box in the part frame; the lowest point is the support plane (z = 0)
        low = min(b["at"][2] - b["size"][2] / 2 for b in g["boxes"] if b["collide"])
        self.assertAlmostEqual(low, 0.0, places=9)

    def test_pusher_has_no_tines(self):
        r, p = TU.rake(), TU.rake(tines=False)
        self.assertEqual(sum(b["cm"] == "tine" for b in r["boxes"]), 2)
        self.assertEqual(sum(b["cm"] == "tine" for b in p["boxes"]), 0)
        self.assertEqual(r["boxes"][2]["at"][1] > 0, True)   # authored order kept: the +y tine right after the head plate

    def test_orb_part_text(self):
        g = TU.rake()
        txt = TU.orb_part("shelf_rake", g, comment="a rake")
        self.assertIn('part "shelf_rake" {', txt)
        self.assertEqual(txt.count('collision "box"'), sum(b["collide"] for b in g["boxes"]))
        self.assertEqual(txt.count('visual "box"'), len(g["boxes"]))
        self.assertIn("mass = ", txt)
        self.assertNotIn("limit", txt)

    def test_mass_props_parallel_axis(self):
        b = [TU._box([0.1, 0.1, 0.1], [0, 0, 0], "#000", 1000.0), TU._box([0.1, 0.1, 0.1], [0.2, 0, 0], "#000", 1000.0)]
        m = TU.mass_props(b)
        self.assertAlmostEqual(m["mass"], 2.0, places=9)
        self.assertAlmostEqual(m["com"][0], 0.1, places=9)
        self.assertAlmostEqual(m["inertia"][1], 2 * (1.0 * 0.02 / 12) + 2 * 0.01, places=9)

    def test_tongs_and_spatula_builders(self):
        t = TU.tongs()
        self.assertGreater(t["mass"], 0)
        s = TU.spatula()
        self.assertGreater(s["post_top"], 0.05)
        self.assertIn('part "spatula"', TU.orb_part("spatula", s))

    def test_branches_restore_by_replan(self):
        self.assertEqual(set(TU.BRANCHES), {"find_tool", "reach_behind"})
        for v in TU.BRANCHES.values():
            self.assertEqual(v, ("REPLAN_TO_OBSERVED",))


@unittest.skipUnless(HAVE_NP, "numpy (Orb venv)")
class Referee(unittest.TestCase):
    def _T(self, x, y, yaw_deg, tilt_deg=0.0):
        import numpy as np
        a, b = math.radians(yaw_deg), math.radians(tilt_deg)
        Rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
        Rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
        T = np.eye(4)
        T[:3, :3] = Rz @ Rx
        T[:3, 3] = [x, y, 0.786]
        return T

    def test_tool_home(self):
        ps = types.SimpleNamespace(linear_velocity=[0, 0, 0], angular_velocity=[0, 0, 0])
        c = {"region": {"center": [0.4, -0.31, 0.786], "half": [0.03, 0.03, 0.02]}, "yaw_deg": 0, "yaw_tol_deg": 12,
             "max_tilt_deg": 8}
        self.assertTrue(TU.tool_home_ok(self._T(0.41, -0.30, 5), ps, c, True))
        self.assertFalse(TU.tool_home_ok(self._T(0.41, -0.30, 5), ps, c, False))      # still held
        self.assertFalse(TU.tool_home_ok(self._T(0.45, -0.30, 0), ps, c, True))       # off its rest
        self.assertFalse(TU.tool_home_ok(self._T(0.40, -0.31, 20), ps, c, True))      # turned
        self.assertFalse(TU.tool_home_ok(self._T(0.40, -0.31, 0, 15), ps, c, True))   # tipped
        self.assertTrue(TU.tool_home_ok(self._T(0.40, -0.31, 359), ps, c, True))      # yaw wraps
        moving = types.SimpleNamespace(linear_velocity=[0.05, 0, 0], angular_velocity=[0, 0, 0])
        self.assertFalse(TU.tool_home_ok(self._T(0.40, -0.31, 0), moving, c, True))


class Prototypes(unittest.TestCase):
    def test_family5_packages_compile(self):
        for td in sorted((ROOT / "tasks").glob("T95?")):
            t = K.load(td)
            self.assertEqual(t["family"], 5)
            self.assertEqual(t["authored_for"], 10)
            self.assertIn(t.get("status"), ("prototype", None))
            self.assertIn("tasks.kit.tooluse", (td / "routine.py").read_text())
            kinds = {c["kind"] for c in t["gt_cfg"]["checks"]}
            self.assertIn("tool_home", kinds)
            self.assertIn("not_lifted", kinds)
            self.assertIn(t["routine_cfg"]["tool"]["name"], t["routine_cfg"]["movable"])
            for cond in t["conditions"]:
                for prof in t["profiles"]:
                    s = K.base_episode(td, cond, prof, K.seed_for(t, cond, prof, 16))
                    self.assertEqual(s["task"], t["id"])
            json.dumps(t)


if __name__ == "__main__":
    unittest.main()
