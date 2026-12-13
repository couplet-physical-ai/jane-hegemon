"""kit:slide (opt-in, routine_cfg slide; challenge v:snag -> withheld kit:reslide) and the referee's not_lifted check.

The push-line and contact geometry and the snag detector are plain math (tasks/kit/slide.py) and run anywhere. The
routine-level parts (the withheld list, the restore truth table for reslide) and the not_lifted check need numpy (the
routine's own imports; the lab's modules are stubbed when absent) and skip on CI's plain image:
    python -m unittest tasks.kit.tests.test_slide
"""
from __future__ import annotations

import importlib.util
import math
import types
import unittest

from tasks.kit import slide as SL

HAVE = all(importlib.util.find_spec(m) is not None for m in ("numpy", "scipy"))


class PushLine(unittest.TestCase):
    def test_push_dir(self):
        self.assertEqual(SL.push_dir((0.3, 0.0), (0.5, 0.0)), (1.0, 0.0))
        u = SL.push_dir((0.3, 0.1), (0.3, -0.2))
        self.assertAlmostEqual(u[0], 0.0)
        self.assertAlmostEqual(u[1], -1.0)
        u = SL.push_dir((0.3, 0.1), (0.9, 0.9), dir_deg=90)   # a fixed direction wins over the centres
        self.assertAlmostEqual(u[0], 0.0, places=9)
        self.assertAlmostEqual(u[1], 1.0)
        with self.assertRaises(ValueError):
            SL.push_dir((0.3, 0.1), (0.3, 0.1))

    def test_half_extent(self):
        # a 0.30 x 0.20 footprint, long axis along x: half its length along x, half its width along y
        self.assertAlmostEqual(SL.half_extent(0.30, 0.20, 0.0, (1.0, 0.0)), 0.15)
        self.assertAlmostEqual(SL.half_extent(0.30, 0.20, 0.0, (0.0, 1.0)), 0.10)
        self.assertAlmostEqual(SL.half_extent(0.30, 0.20, math.pi / 2, (1.0, 0.0)), 0.10)
        # turned 30 degrees: the support function of the rectangle
        e = SL.half_extent(0.30, 0.20, math.radians(30), (1.0, 0.0))
        self.assertAlmostEqual(e, 0.5 * (0.30 * math.cos(math.radians(30)) + 0.20 * math.sin(math.radians(30))))

    def test_face_offset(self):
        self.assertAlmostEqual(SL.face_offset(0.0), SL.FINGER_HALF_X)
        self.assertAlmostEqual(SL.face_offset(math.pi), SL.FINGER_HALF_X)
        self.assertAlmostEqual(SL.face_offset(math.pi / 2), SL.FINGER_HALF_Y)

    def test_contact_point_is_behind_the_centre_on_the_push_line(self):
        c, u = (0.40, 0.05), (1.0, 0.0)
        xy = SL.contact_xy(c, u, 0.30, 0.20, math.pi / 2, SL.FINGER_HALF_X, 0.015)   # pushed across its width
        self.assertAlmostEqual(xy[0], 0.40 - (0.10 + SL.FINGER_HALF_X + 0.015))
        self.assertAlmostEqual(xy[1], 0.05)
        # any direction: the TCP lies on the line through the centre, behind it by extent + face + gap
        u = SL.unit(1.0, 1.0)
        xy = SL.contact_xy(c, u, 0.12, 0.08, 0.3, SL.FINGER_HALF_X, 0.02)
        d = (c[0] - xy[0], c[1] - xy[1])
        self.assertAlmostEqual(SL.dot(d, SL.perp(u)), 0.0)
        self.assertAlmostEqual(SL.dot(d, u), SL.half_extent(0.12, 0.08, 0.3, u) + SL.FINGER_HALF_X + 0.02)
        # a lateral shift moves it along v only
        xy2 = SL.contact_xy(c, u, 0.12, 0.08, 0.3, SL.FINGER_HALF_X, 0.02, lateral=0.01)
        self.assertAlmostEqual(SL.dot((xy2[0] - xy[0], xy2[1] - xy[1]), SL.perp(u)), 0.01)

    def test_yaw_error_wraps_to_the_footprint_symmetry(self):
        d = math.radians
        self.assertAlmostEqual(SL.yaw_err(d(30), 0.0, 0.30, 0.20), d(30))
        self.assertAlmostEqual(SL.yaw_err(d(170), 0.0, 0.30, 0.20), d(-10))      # an axis: 170 deg = -10 deg
        self.assertAlmostEqual(SL.yaw_err(d(-185), 0.0, 0.30, 0.20), d(-5))
        self.assertAlmostEqual(SL.yaw_err(d(80), 0.0, 0.21, 0.20), d(-10))       # near square: modulo 90 deg
        self.assertAlmostEqual(SL.axis_period(0.30, 0.20), math.pi)
        self.assertAlmostEqual(SL.axis_period(0.21, 0.20), math.pi / 2)

    def test_rearmost_corner_and_turn_back_contact(self):
        # a 0.30 x 0.20 tote, long axis across the push (yaw 90 deg), turned a further +30 deg: pushed along +x, its
        # rearmost corner is on the +y side, and a push there (along +x, off the centre on +y) turns it back (-z)
        c, u = (0.40, 0.0), (1.0, 0.0)
        yaw = math.radians(90 + 30)
        t, s = SL.rearmost_corner(c, u, 0.30, 0.20, yaw)
        self.assertLess(t, 0.0)
        ks = SL.corners(c, 0.30, 0.20, yaw)
        self.assertAlmostEqual(c[0] + t, min(k[0] for k in ks))
        self.assertGreater(s, 0.0)
        torque_z = -s * 1.0   # r x F with F = +x at lateral offset s (+y): z = -s * F
        self.assertLess(torque_z, 0.0)
        err = SL.yaw_err(yaw, math.radians(90), 0.30, 0.20)
        self.assertGreater(err, 0.0)   # turned +; the torque turns it -
        xy = SL.turn_contact(c, u, 0.30, 0.20, yaw, SL.FINGER_HALF_X, 0.015, inset=0.01)
        self.assertAlmostEqual(xy[0], c[0] + t - SL.FINGER_HALF_X - 0.015)
        self.assertAlmostEqual(xy[1], c[1] + s - 0.01)
        # mirrored: turned the other way, the corner and the contact are on the -y side
        t2, s2 = SL.rearmost_corner(c, u, 0.30, 0.20, math.radians(90 - 30))
        self.assertAlmostEqual(t2, t)
        self.assertAlmostEqual(s2, -s)

    def test_rear_profile(self):
        # a 0.30 x 0.20 rectangle square to the push: its rear face at t = -0.10 across |s| <= 0.15, missed beyond
        self.assertAlmostEqual(SL.rear_profile((0, 0), (1.0, 0.0), 0.30, 0.20, math.pi / 2, 0.0), -0.10)
        self.assertAlmostEqual(SL.rear_profile((0, 0), (1.0, 0.0), 0.30, 0.20, math.pi / 2, 0.14), -0.10)
        self.assertIsNone(SL.rear_profile((0, 0), (1.0, 0.0), 0.30, 0.20, math.pi / 2, 0.16))
        # turned: the profile recedes toward the far corner
        a = SL.rear_profile((0, 0), (1.0, 0.0), 0.24, 0.04, math.radians(30), 0.0)
        b = SL.rear_profile((0, 0), (1.0, 0.0), 0.24, 0.04, math.radians(30), 0.04)
        self.assertLess(a, b)

    def turned_by(self, c, u, major, minor, yaw, err, xy):
        """The sign of the turn a push along u at the contact the face of a TCP at xy makes (torque -s F)."""
        v = SL.perp(u)
        lat = SL.dot((xy[0] - c[0], xy[1] - c[1]), v)
        prof = [(s / 1000.0, SL.rear_profile(c, u, major, minor, yaw, s / 1000.0)) for s in range(-200, 201)]
        win = [(s, t) for s, t in prof if t is not None and lat - SL.FINGER_HALF_Y <= s <= lat + SL.FINGER_HALF_Y]
        sc, tc = min(win, key=lambda q: q[1])
        # the face's front is `face + gap` ahead of nothing: the contact is gap behind the profile's rearmost point
        self.assertAlmostEqual(SL.dot((xy[0] - c[0], xy[1] - c[1]), u), tc - SL.FINGER_HALF_X - 0.015, places=2)
        return -sc

    def test_turn_back_contact_turns_the_item_back(self):
        c, u = (0.40, 0.0), (1.0, 0.0)
        d = math.radians
        # a wide tote across the push, turned +30 (err +30): the face meets its rearmost corner on +y; the push turns it -
        xy = SL.turn_contact(c, u, 0.30, 0.20, d(120), SL.FINGER_HALF_X, 0.015, err=d(30))
        self.assertLess(self.turned_by(c, u, 0.30, 0.20, d(120), d(30), xy), 0)
        # mirrored
        xy = SL.turn_contact(c, u, 0.30, 0.20, d(60), SL.FINGER_HALF_X, 0.015, err=d(-30))
        self.assertGreater(self.turned_by(c, u, 0.30, 0.20, d(60), d(-30), xy), 0)
        # a long bar along the push, turned +30: its rear end is on -y (a push there turns it further, as the Isaac probe
        # saw: 28 -> 58 deg); the contact must be on its long side, +y
        xy = SL.turn_contact(c, u, 0.24, 0.04, d(30), SL.FINGER_HALF_X, 0.015, err=d(30))
        self.assertLess(self.turned_by(c, u, 0.24, 0.04, d(30), d(30), xy), 0)
        self.assertGreater(xy[1], 0.0)
        xy = SL.turn_contact(c, u, 0.24, 0.04, d(-30), SL.FINGER_HALF_X, 0.015, err=d(-30))
        self.assertGreater(self.turned_by(c, u, 0.24, 0.04, d(-30), d(-30), xy), 0)
        # the wide tote's contact is its rearmost corner on the flat face, 1 cm in from the face's end (as squared a
        # 30-deg tote in Isaac), not the slanted side beyond it
        t, sc = SL.rearmost_corner(c, u, 0.30, 0.20, d(120))
        xy = SL.turn_contact(c, u, 0.30, 0.20, d(120), SL.FINGER_HALF_X, 0.015, err=d(30))
        self.assertAlmostEqual(xy[1] - c[1], sc - 0.01, places=4)

    def test_in_box(self):
        self.assertTrue(SL.in_box((0.50, 0.01), (0.50, 0.0), (0.02, 0.02)))
        self.assertFalse(SL.in_box((0.53, 0.0), (0.50, 0.0), (0.02, 0.02)))
        # a region turned 90 deg: its half sizes swap axes
        self.assertTrue(SL.in_box((0.50, 0.035), (0.50, 0.0), (0.04, 0.01), math.pi / 2))
        self.assertFalse(SL.in_box((0.52, 0.0), (0.50, 0.0), (0.04, 0.01), math.pi / 2))


class Snag(unittest.TestCase):
    def test_turned_past_the_tolerance(self):
        det = SL.SnagDetector(math.radians(12))
        self.assertIsNone(det.check(math.radians(11.9)))
        self.assertEqual(det.check(math.radians(12.5)), "turned")
        self.assertEqual(det.check(math.radians(-30), 0.03, 0.03), "turned")

    def test_stuck_after_two_slow_pushes(self):
        det = SL.SnagDetector(math.radians(12))
        self.assertIsNone(det.check(0.0, 0.028, 0.03))
        self.assertIsNone(det.check(0.0, 0.002, 0.03))
        self.assertEqual(det.check(0.0, 0.001, 0.03), "stuck")
        det.reset()
        self.assertIsNone(det.check(0.0, 0.001, 0.03))

    def test_progress_resets_and_short_pushes_do_not_count(self):
        det = SL.SnagDetector(math.radians(12))
        self.assertIsNone(det.check(0.0, 0.002, 0.03))
        self.assertIsNone(det.check(0.0, 0.025, 0.03))   # moved: the count starts again
        self.assertIsNone(det.check(0.0, 0.001, 0.03))
        self.assertIsNone(det.check(0.0, 0.000, 0.006))  # a last short push (< 1 cm) is no evidence either way
        self.assertEqual(det.check(0.0, 0.001, 0.03), "stuck")

    def test_a_synthetic_push_sequence(self):
        """A box pushed 3 cm a step: free for three steps, then its corner catches a rubber strip and it turns
        4 / 9 / 15 deg (turned at the third); another stops at a lip (stuck at the second slow push)."""
        det = SL.SnagDetector(math.radians(12))
        seq = [(0.0, 0.029), (1.0, 0.030), (0.5, 0.028), (4.0, 0.027), (9.0, 0.025), (15.0, 0.022)]
        out = [det.check(math.radians(y), p, 0.03) for y, p in seq]
        self.assertEqual(out, [None, None, None, None, None, "turned"])
        det = SL.SnagDetector(math.radians(12))
        seq = [(0.0, 0.029), (0.5, 0.030), (0.5, 0.012), (0.8, 0.003), (1.0, 0.001)]
        out = [det.check(math.radians(y), p, 0.03) for y, p in seq]
        self.assertEqual(out, [None, None, None, None, "stuck"])


@unittest.skipUnless(HAVE, "numpy/scipy not installed (CI plain image)")
class Routine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tasks.kit.tests.test_reorient import _stub_lab
        _stub_lab()
        global np, R
        import numpy as np  # noqa: F811
        from tasks.kit import routine as R  # noqa: F811

    def routine(self, rc: dict, kit=None):
        r = R.PickPlace.__new__(R.PickPlace)
        r.rc = rc
        r.cur = (rc.get("steps") or [{"target": {"name": "tote", "size": [0.30, 0.20, 0.12], "mass": 1.2, "faces": [2]}}])[0]
        r.size = np.asarray(r.cur["target"]["size"], float)
        r.HM_RES = 0.004
        r.mainline, r.report_fn, r.next_action, r.withheld_fired, r.kit = False, None, None, [], kit
        return r

    def test_withheld_list(self):
        base = ["kit:look_again", "kit:regrasp"]
        self.assertEqual(self.routine({}).withhold(None), base)
        to = {"to": {"center": [0.5, 0.0], "half": [0.02, 0.02]}}
        self.assertEqual(self.routine({"slide": to}).withhold(None), base + ["kit:reslide"])
        self.assertEqual(self.routine({"slide": {}}).withhold(None), base)          # empty: off
        self.assertEqual(self.routine({"slide": None}).withhold(None), base)
        st = [{"target": {"name": "a", "size": [0.1, 0.1, 0.1], "mass": 1}},
              {"target": {"name": "b", "size": [0.1, 0.1, 0.1], "mass": 1}, "slide": to}]
        self.assertEqual(self.routine({"steps": st}).withhold(None), base + ["kit:reslide"])
        self.assertEqual(self.routine({"reorient": {}, "unstack": {}, "slide": to}).withhold(None),
                         base + ["kit:reorient", "kit:unstack", "kit:reslide"])

    def test_slide_config_per_step(self):
        to = {"to": {"center": [0.5, 0.0], "half": [0.02, 0.02]}}
        r = self.routine({"slide": to})
        self.assertEqual(r.sl_cfg(), to)
        st = [{"target": {"name": "a", "size": [0.1, 0.1, 0.1], "mass": 1}},
              {"target": {"name": "b", "size": [0.1, 0.1, 0.1], "mass": 1}, "slide": to}]
        r = self.routine({"steps": st, "slide": to})   # with steps, only a step's own slide counts
        r.cur = st[0]
        self.assertIsNone(r.sl_cfg())
        r.cur = st[1]
        self.assertEqual(r.sl_cfg(), to)

    def allowed(self, kit, cur_action, next_action=None):
        r = self.routine({"slide": {"to": {"center": [0.5, 0.0], "half": [0.02, 0.02]}}}, kit=kit)
        r.withhold(None)
        r.cur_action, r.next_action = cur_action, next_action
        return r._allowed("reslide", "why")

    def test_restore_key(self):
        on = {"restore_branch": True}
        for kit in (None, {}, {"restore_branch": False}):   # off: the decision consumed by run() restores nothing
            for act in (None, "REPLAN_TO_OBSERVED", "REGRASP", "RETRY_STAGE"):
                self.assertFalse(self.allowed(kit, act), (kit, act))
        self.assertTrue(self.allowed(on, "REPLAN_TO_OBSERVED"))
        self.assertTrue(self.allowed(on, "REGRASP"))
        self.assertFalse(self.allowed(on, None))
        self.assertFalse(self.allowed(on, "RETRY_STAGE"))
        # the withheld report names the branch
        r = self.routine({"slide": {"to": {"center": [0.5, 0.0], "half": [0.02, 0.02]}}}, kit=on)
        r.withhold(None)
        r.cur_action = None
        r._allowed("reslide", "the item turned while being pushed")
        self.assertEqual(r.withheld_fired, [{"id": "kit:reslide", "reason": "the item turned while being pushed"}])
        # the teacher (no mainline) runs it
        self.assertTrue(self.routine({"slide": {"to": {"center": [0.5, 0.0], "half": [0.02, 0.02]}}})._allowed("reslide", "x"))

    def test_true_footprint(self):
        r = self.routine({})
        seen = R.Cuboid(np.array([0.4, 0.0, 0.9]), 0.315, 0.21, 0.121, 0.4, 900)   # oblique view: wider than it is
        t = r._true(seen)
        self.assertAlmostEqual(t.major, 0.30)
        self.assertAlmostEqual(t.minor, 0.20)
        self.assertAlmostEqual(t.yaw, 0.4)
        self.assertAlmostEqual(t.height, 0.121)
        self.assertIsNone(r._true(None))
        # the pushing hand hides the trailing part of the top face: the centre comes from the leading edge along u
        hid = R.Cuboid(np.array([0.43, 0.0, 0.9]), 0.30, 0.14, 0.121, math.pi / 2, 600)   # 14 of its 20 cm seen along x
        t = r._true(hid, (1.0, 0.0))
        self.assertAlmostEqual(float(t.center[0]), 0.40)   # leading edge 0.50, minus half its true depth
        self.assertAlmostEqual(float(t.center[1]), 0.0)
        self.assertAlmostEqual(float(r._true(t, (1.0, 0.0)).center[0]), 0.40)   # anchored once, never twice


@unittest.skipUnless(HAVE, "numpy not installed (CI plain image)")
class NotLifted(unittest.TestCase):
    """tasks.kit.gt not_lifted: the highest z over the episode (the monitor's track) or the z now, against the layout."""

    def score(self, z_now, track, at_z=0.85, rise=None):
        import sys
        import numpy as np
        try:
            real = importlib.util.find_spec("openyam_bench") is not None
        except ValueError:                                     # a stub (no __spec__) from _stub_lab is in sys.modules
            real = False
        if not real:
            from tasks.kit.tests.test_reorient import _stub_lab
            _stub_lab()

            class Pose:
                def __init__(self, m):
                    self.matrix = m

                @staticmethod
                def from_list(v):
                    return Pose(np.eye(4))

                @staticmethod
                def from_matrix(m):
                    return types.SimpleNamespace(to_list=lambda: [*m[:3, 3].tolist(), 1.0, 0.0, 0.0, 0.0])
            sys.modules["openyam_bench.geometry"].Pose = Pose
        from tasks.kit import gt

        T = np.eye(4)
        T[:3, 3] = [0.5, 0.0, z_now]
        ps = types.SimpleNamespace(pose=types.SimpleNamespace(matrix=T, position=T[:3, 3], to_list=lambda: [0.5, 0, z_now, 1, 0, 0, 0]))
        bench = types.SimpleNamespace(description=types.SimpleNamespace(stage_from_world=[0, 0, 0, 0, 0, 0, 1]),
                                      world={"tote": ps})
        chk = {"name": "tote_not_lifted", "kind": "not_lifted", "object": "tote"}
        if rise is not None:
            chk["max_rise_m"] = rise
        meta = {"gt_cfg": {"checks": [chk]}}
        kit = {"layout": {"items": {"tote": {"at": [0.4, 0.0, at_z]}}}}
        self.assertEqual(gt.tracked(meta), ["tote"])
        return gt.score(bench, meta, kit, track=track)["success"]

    def test_not_lifted(self):
        self.assertTrue(self.score(0.851, None))                    # no monitor: the z now
        self.assertTrue(self.score(0.851, {"tote": 0.853}))
        self.assertFalse(self.score(0.851, {"tote": 0.90}))          # carried at some point, set back down
        self.assertFalse(self.score(0.88, None))
        self.assertTrue(self.score(0.851, {"tote": 0.87}, rise=0.03))


if __name__ == "__main__":
    unittest.main()
