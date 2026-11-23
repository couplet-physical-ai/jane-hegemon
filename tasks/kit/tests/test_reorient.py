"""kit:reorient and kit:unstack (opt-in, routine_cfg reorient / unstack) and the restore key (D58), on the routine's pure logic: the lying-item
and stacked-item detectors on synthetic cuboids, the top-end cue, the withheld list, and when a decision restores a withheld branch.

Needs numpy and scipy (the routine's own imports); the lab's modules are stubbed when absent. CI's plain image has no
numpy, so this skips there; run it with the Orb venv (or on a box):
    python -m unittest tasks.kit.tests.test_reorient
"""
from __future__ import annotations

import importlib.util
import math
import sys
import types
import unittest

HAVE = all(importlib.util.find_spec(m) is not None for m in ("numpy", "scipy"))


def _found(name: str) -> bool:
    """find_spec, but a stub already in sys.modules (no __spec__: find_spec raises ValueError) counts as found."""
    try:
        return importlib.util.find_spec(name) is not None
    except ValueError:
        return name in sys.modules


def _stub_lab() -> None:
    """Minimal stand-ins for the lab modules routine.py imports at module level (only when the lab is not on the path)."""
    if _found("lab_autonomy") and _found("openyam_bench"):
        return
    import numpy as np

    def mod(name, **kw):
        m = types.ModuleType(name)
        m.__dict__.update(kw)
        sys.modules[name] = m
        return m

    class Transfer:  # noqa: D401 - a placeholder base class
        pass

    def _rot_down(yaw):
        c, s = math.cos(yaw), math.sin(yaw)
        X, Z = np.array([c, s, 0.0]), np.array([0.0, 0.0, -1.0])
        return np.stack([X, np.cross(Z, X), Z], axis=1)

    mod("lab_autonomy")
    mod("lab_autonomy.perception")
    mod("lab_autonomy.capacity", GRIPPER=types.SimpleNamespace(max_opening_per_finger=0.05, feedforward_torque=0.8),
        grip_check=lambda *a, **k: {"squeeze_N": 0.0, "required_N": 0.0})
    mod("lab_autonomy.executor", StepResult=lambda ok, reason="", info=None: types.SimpleNamespace(ok=ok, reason=reason))
    mod("lab_autonomy.transfer", PAD_X=0.015, TIP_BELOW_TCP=0.0227, Scene=object, Transfer=Transfer,
        _pose=lambda R, p: (R, p), _rot_down=_rot_down)
    mod("openyam_bench")
    mod("openyam_bench.geometry", Pose=object)


@unittest.skipUnless(HAVE, "numpy/scipy not installed (CI plain image)")
class Reorient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _stub_lab()
        global np, R
        import numpy as np  # noqa: F811
        from tasks.kit import routine as R  # noqa: F811

    def routine(self, rc: dict, size=(0.07, 0.05, 0.16), kit=None):
        r = R.PickPlace.__new__(R.PickPlace)
        r.rc, r.cur = rc, {"target": {"name": "carton", "size": list(size), "mass": 0.3, "faces": [2]}}
        r.size = np.asarray(size, float)
        r.HM_RES = 0.004
        r.mainline, r.report_fn, r.next_action, r.withheld_fired, r.kit = False, None, None, [], kit
        return r

    @staticmethod
    def cub(c, major, minor, h, yaw_deg, pts=None):
        cb = R.Cuboid(np.asarray(c, float), major, minor, h, math.radians(yaw_deg), 400)
        if pts is not None:
            cb.extra["top_pts"] = pts
        return cb

    @staticmethod
    def top_pts(center, yaw_deg, L, w, top_rgb, body_rgb, top_toward=+1, n=24):
        """Points on a lying item's top face (x, y, r, g, b): the outer 22 % of the length at the top end in the cap's
        colour, the rest the body's."""
        e = np.array([math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))])
        f = np.array([-e[1], e[0]])
        rows = []
        for i in range(n):
            t = (i + 0.5) / n - 0.5
            for j in range(5):
                xy = np.asarray(center[:2]) + e * t * L + f * ((j + 0.5) / 5 - 0.5) * w
                rgb = top_rgb if t * top_toward > 0.28 else body_rgb
                rows.append([*xy, *rgb])
        return np.asarray(rows, float)

    def test_detects_an_item_lying_on_its_side_only(self):
        r = self.routine({"reorient": {"axis": "x", "top_rgb": [200, 40, 30]}})
        # lying on its y dimension (0.05 high): top face 0.16 x 0.07 along yaw 20 deg, the red cap toward -e
        pts = self.top_pts([0.45, 0.0], 20, 0.16, 0.07, [200, 40, 30], [90, 95, 100], top_toward=-1)
        lying = self.cub([0.45, 0.0, -0.01], 0.165, 0.074, 0.051, 20, pts)
        ly = r.lying([lying])
        self.assertIsNotNone(ly)
        self.assertAlmostEqual(ly["length"], 0.16)
        self.assertAlmostEqual(ly["width"], 0.07)
        self.assertTrue(ly["top"]["known"])
        e = np.array([math.cos(math.radians(20)), math.sin(math.radians(20)), 0.0])
        self.assertTrue(np.allclose(ly["axis"], -e))           # toward the red end
        # the same blob with the cap toward +e
        lying.extra["top_pts"] = self.top_pts([0.45, 0.0], 20, 0.16, 0.07, [200, 40, 30], [90, 95, 100], top_toward=1)
        self.assertTrue(np.allclose(r.lying([lying])["axis"], e))
        # standing (height = 0.16): not lying; a wrong height or a short top face: not this item
        self.assertIsNone(r.lying([self.cub([0.45, 0.0, 0.1], 0.074, 0.054, 0.158, 0)]))
        self.assertIsNone(r.lying([self.cub([0.45, 0.0, 0.0], 0.165, 0.074, 0.030, 0)]))
        self.assertIsNone(r.lying([self.cub([0.45, 0.0, 0.0], 0.090, 0.074, 0.051, 0)]))
        # axis "x" means it lies on its y dimension: a blob 0.07 high (lying on x) is not taken
        self.assertIsNone(r.lying([self.cub([0.45, 0.0, 0.0], 0.165, 0.054, 0.070, 0)]))
        # without the axis both sides count; with no reorient config the detector is off
        self.assertIsNotNone(self.routine({"reorient": {}}).lying([self.cub([0.45, 0.0, 0.0], 0.165, 0.054, 0.070, 0)]))
        self.assertIsNone(self.routine({}).lying([lying]))

    def test_no_cue_points_toward_the_major_axis(self):
        r = self.routine({"reorient": {"axis": "x"}})
        ly = r.lying([self.cub([0.45, 0.0, 0.0], 0.165, 0.074, 0.051, 90)])
        self.assertFalse(ly["top"]["known"])
        self.assertTrue(np.allclose(ly["axis"], [0.0, 1.0, 0.0], atol=1e-9))

    def test_withheld_list(self):
        self.assertEqual(self.routine({}).withhold(None), ["kit:look_again", "kit:regrasp"])
        self.assertEqual(self.routine({"reorient": {}}).withhold(None), ["kit:look_again", "kit:regrasp", "kit:reorient"])
        self.assertEqual(self.routine({"unstack": {}}).withhold(None), ["kit:look_again", "kit:regrasp", "kit:unstack"])
        self.assertEqual(self.routine({"unstack": None, "reorient": False}).withhold(None), ["kit:look_again", "kit:regrasp"])

    def test_detects_something_stacked_on_the_item(self):
        rc = {"unstack": {}, "item_sizes": {"carton": [0.07, 0.05, 0.16], "lid_box": [0.10, 0.08, 0.04]}}
        r = self.routine(rc)
        # a 0.10 x 0.08 box (0.04 high) on the standing carton: a blob 0.20 high with the box's footprint
        on = self.cub([0.45, 0.0, 0.2], 0.108, 0.085, 0.201, 30)
        st = r.stacked([on, self.cub([0.40, 0.2, 0.05], 0.1, 0.08, 0.04, 0)])
        self.assertIsNotNone(st)
        self.assertEqual(st["name"], "lid_box")
        self.assertAlmostEqual(st["cuboid"].height, 0.04)      # the top item's own size, not the stack's
        self.assertAlmostEqual(st["cuboid"].major, 0.10)
        self.assertTrue(st["seen"] is on)
        # the carton alone, the box alone on the support, a stack of the wrong height or footprint: nothing stacked
        self.assertIsNone(r.stacked([self.cub([0.45, 0.0, 0.16], 0.074, 0.054, 0.16, 0)]))
        self.assertIsNone(r.stacked([self.cub([0.40, 0.2, 0.04], 0.1, 0.08, 0.04, 0)]))
        self.assertIsNone(r.stacked([self.cub([0.45, 0.0, 0.2], 0.108, 0.085, 0.230, 0)]))
        self.assertIsNone(r.stacked([self.cub([0.45, 0.0, 0.2], 0.160, 0.085, 0.201, 0)]))
        # `items` limits the candidates; no unstack config: off
        self.assertIsNone(self.routine({**rc, "unstack": {"items": ["other"]}}).stacked([on]))
        self.assertIsNone(self.routine({k: v for k, v in rc.items() if k != "unstack"}).stacked([on]))

    def allowed(self, kit, cur_action, branch, next_action=None):
        r = self.routine({"reorient": {}, "unstack": {}}, kit=kit)
        r.withhold(None)
        r.cur_action, r.next_action = cur_action, next_action
        return r._allowed(branch, "why")

    def test_restore_key(self):
        on = {"restore_branch": True}
        for kit in (None, {}, {"restore_branch": False}):   # off: the decision consumed by run() restores nothing
            for act in (None, "REPLAN_TO_OBSERVED", "REGRASP", "RETRY_STAGE"):
                for b in ("look_again", "regrasp", "reorient", "unstack"):
                    self.assertFalse(self.allowed(kit, act, b), (kit, act, b))
        # on: the attempt's decision restores the branches it maps to, nothing else
        self.assertTrue(self.allowed(on, "REPLAN_TO_OBSERVED", "look_again"))
        self.assertTrue(self.allowed(on, "REPLAN_TO_OBSERVED", "regrasp"))
        self.assertTrue(self.allowed(on, "REPLAN_TO_OBSERVED", "reorient"))
        self.assertTrue(self.allowed(on, "REGRASP", "regrasp"))
        self.assertTrue(self.allowed(on, "REGRASP", "reorient"))
        self.assertFalse(self.allowed(on, "REGRASP", "look_again"))
        self.assertTrue(self.allowed(on, "REPLAN_TO_OBSERVED", "unstack"))
        self.assertFalse(self.allowed(on, "REGRASP", "unstack"))
        for b in ("look_again", "regrasp", "reorient", "unstack"):   # on, no decision (or a plain retry): withheld as before
            self.assertFalse(self.allowed(on, None, b))
            self.assertFalse(self.allowed(on, "RETRY_STAGE", b))
        # the teacher (no mainline) runs every branch
        r = self.routine({"reorient": {}})
        self.assertTrue(r._allowed("reorient", "why"))


if __name__ == "__main__":
    unittest.main()
