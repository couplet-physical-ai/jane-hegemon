"""tasks.kit.tooluse2: the lineage-11 tool-use challenge (the tool on its rest the wrong way round, REGRASP only)."""
import math
import unittest

from tasks.kit import tooluse2 as T2
from tasks.kit.inhand2 import _withheld

try:
    import numpy as np
except ImportError:   # pragma: no cover - the kit's pure tests need numpy for the geometry
    np = None


def _tool(T):
    return np.asarray(T, float)


def _frame(x, y, z, yaw_deg):
    a = math.radians(yaw_deg)
    T = np.eye(4)
    T[:2, 0] = [math.cos(a), math.sin(a)]
    T[:2, 1] = [-math.sin(a), math.cos(a)]
    T[:3, 3] = [x, y, z]
    return T


class _Rt:
    def __init__(self, cur_action=None):
        self.mainline, self.next_action, self.cur_action = True, None, cur_action
        self.kit = {"restore_branch": True}
        self.withheld_fired, self.reported = [], []
        self.report_fn = lambda i, r: self.reported.append((i, r))


@unittest.skipIf(np is None, "numpy")
class TestTurn(unittest.TestCase):
    def test_only_regrasp_restores(self):
        self.assertEqual(T2.BRANCHES2["turn_tool"], ("REGRASP",))
        for act in ("RETRY_STAGE", "REPLAN_TO_OBSERVED", "WAIT_CLEAR", "GIVE_UP", None):
            rt = _Rt(act)
            self.assertFalse(_withheld(rt, "turn_tool", T2.TURN_TOOL_SAY, T2.BRANCHES2["turn_tool"]), act)
            self.assertEqual(rt.withheld_fired, [{"id": "kit:turn_tool", "reason": T2.TURN_TOOL_SAY}])
        self.assertTrue(_withheld(_Rt("REGRASP"), "turn_tool", T2.TURN_TOOL_SAY, T2.BRANCHES2["turn_tool"]))

    def test_half_turn_maps_reversed_onto_rest(self):
        A = _frame(0.52, -0.31, 0.914, 180)     # post 12 cm further back, head toward the robot
        B = _frame(0.40, -0.31, 0.918, 0)       # the rest, head to the back
        for sign in (-1, 1):
            ps = T2.turn_poses(A, B, sign=sign, steps=6, lift=0.10)
            self.assertEqual(len(ps), 7)
            np.testing.assert_allclose(ps[0][:2, 3], A[:2, 3], atol=1e-9)
            np.testing.assert_allclose(ps[-1][:2, :], B[:2, :], atol=1e-9)
            self.assertAlmostEqual(ps[0][2, 3], A[2, 3] + 0.10)
            self.assertAlmostEqual(ps[-1][2, 3], B[2, 3] + 0.10)
            mid = ps[3]
            # half way: the post on the circle about the midpoint, the head pointing across the deck
            np.testing.assert_allclose(np.linalg.norm(mid[:2, 3] - np.array([0.46, -0.31])), 0.06, atol=1e-9)
            head = mid[:2, 3] + 0.18 * mid[:2, 0]
            # sign -1 swings the head over the deck (+y side), sign +1 over the right edge (-y side)
            if sign < 0:
                self.assertGreater(head[1], -0.25)
            else:
                self.assertLess(head[1], -0.37)
            for T in ps:   # every frame a proper rotation about the vertical
                np.testing.assert_allclose(T[:3, :3] @ T[:3, :3].T, np.eye(3), atol=1e-9)
                self.assertAlmostEqual(T[2, 2], 1.0)

    def test_turn_angle(self):
        self.assertAlmostEqual(T2.turn_angle((-1, 0), (1, 0), -1), -math.pi)
        self.assertAlmostEqual(T2.turn_angle((-1, 0), (1, 0), 1), math.pi)
        self.assertAlmostEqual(T2.turn_angle((-1, 0.05), (1, 0), -1), -abs(T2.turn_angle((-1, 0.05), (1, 0), 1)))
        self.assertAlmostEqual(T2.turn_angle((1, 0), (0, 1), -1), math.pi / 2)   # not near a half turn: the short way

    def test_head_side_counts_the_long_shaft(self):
        rng = np.random.default_rng(0)
        zs = 0.786
        post = np.array([0.52, -0.31])
        # shaft points from the post toward -x (the head at 0.34), 8 mm wide strip at 7.8 cm; a short tail toward +x
        s = rng.uniform(-0.18, 0.03, 4000)
        q = rng.uniform(-0.008, 0.008, 4000)
        shaft = np.c_[post[0] + s, post[1] + q, np.full(4000, zs + 0.078)]
        deck = np.c_[rng.uniform(0.3, 0.8, 4000), rng.uniform(-0.45, 0.4, 4000), np.full(4000, zs)]
        box = np.c_[rng.uniform(0.55, 0.62, 800), rng.uniform(-0.15, -0.07, 800), np.full(800, zs + 0.05)]
        n_p, n_m = T2.head_side(np.r_[shaft, deck, box], post, (1.0, 0.0), zs)
        self.assertLess(n_p, 5)
        self.assertGreater(n_m, 300)
        n_p2, n_m2 = T2.head_side(np.r_[shaft, deck], post, (-1.0, 0.0), zs)
        self.assertGreater(n_p2, 300)
        self.assertLess(n_m2, 5)
        self.assertEqual(T2.head_side(np.zeros((0, 3)), post, (1, 0), zs), (0, 0))

    def test_band_side_washed_out(self):
        rng = np.random.default_rng(1)
        # a 70 x 90 mm top face (x along 70), lit so bright the board reads 236 and the dark band 150; band at -x
        xy = np.c_[rng.uniform(-0.035, 0.035, 1500), rng.uniform(-0.045, 0.045, 1500)]
        rgb = np.where((xy[:, 0] < -0.015)[:, None], [150.0, 155.0, 165.0], [236.0, 236.0, 237.0]) + rng.normal(0, 3, (1500, 3))
        for yaw in (0.0, math.pi / 2, math.pi, -math.pi / 2):
            R = np.array([[math.cos(yaw), -math.sin(yaw)], [math.sin(yaw), math.cos(yaw)]])
            pts = np.c_[xy @ R.T + [0.6, -0.1], rgb]
            d = T2.band_side(pts)
            self.assertIsNotNone(d)
            self.assertAlmostEqual(math.atan2(d[1], d[0]), T2._wrap(yaw + math.pi), places=1)
            a = T2.part_turn(d, (-1.0, 0.0))
            self.assertAlmostEqual(math.cos(math.atan2(d[1], d[0]) + a), -1.0, places=1)
        self.assertIsNone(T2.band_side(np.c_[xy, np.full((1500, 3), 236.0)]))   # no print seen: unknown
        self.assertEqual(T2.part_turn((-1.0, 0.02), (-1.0, 0.0)), 0.0)

    def test_band_side_box_ignores_rim_pixels(self):
        rng = np.random.default_rng(2)
        xy = np.c_[rng.uniform(-0.035, 0.035, 1500), rng.uniform(-0.045, 0.045, 1500)]
        rgb = np.where((xy[:, 0] < -0.015)[:, None], [60.0, 62.0, 66.0], [240.0, 238.0, 234.0]) + rng.normal(0, 3, (1500, 3))
        rim = np.c_[np.full(120, -0.034) + rng.uniform(0, 0.002, 120), rng.uniform(-0.045, 0.045, 120)]   # dark mixed pixels
        for yaw in (0.0, math.pi / 2, math.pi, -math.pi / 2):
            R = np.array([[math.cos(yaw), -math.sin(yaw)], [math.sin(yaw), math.cos(yaw)]])
            pts = np.r_[np.c_[xy @ R.T + [0.55, -0.1], rgb], np.c_[(rim @ R.T) * [1, 1] + [0.55, -0.1], np.full((120, 3), 40.0)]]
            # the cuboid's yaw is known only modulo a quarter turn: give it the box's major-axis yaw (+90 deg)
            d = T2.band_side_box(pts, (0.55, -0.1), yaw + math.pi / 2)
            self.assertIsNotNone(d)
            self.assertAlmostEqual(math.cos(math.atan2(d[1], d[0]) - (yaw + math.pi)), 1.0, places=6)
        self.assertIsNone(T2.band_side_box(np.c_[xy, np.full((1500, 3), 236.0)], (0, 0), 0.0))

    def test_stop_words_avoid_library_keywords(self):
        keys = ("turned off the line", "hangs on the", "stacked on the item", "is lying on its side", "only partly seen",
                "found at the pick", "not seen at the pick", "fixture walls", "no arm reaches", "pre-grasp unreachable",
                "grasp missed", "off the aim", "nothing between the fingers", "slipped out", "no free spot",
                "no free position", "first position is taken", "place is not empty", "taken by another part",
                "no collision-free release", "placement not verified", "cannot be slid aside", "push failed",
                "cannot be moved", "trajectory timeout", " trip", "raised", "not on its rest", "not found")
        import json
        from pathlib import Path
        says = [T2.TURN_TOOL_SAY]
        for p in sorted(Path(__file__).resolve().parents[2].glob("T*/task.json")):
            tt = (((json.loads(p.read_text()).get("routine_cfg") or {}).get("tool") or {}).get("turn"))
            if isinstance(tt, dict) and tt.get("say"):
                says.append(tt["say"])
        for say in says:
            self.assertFalse([k for k in keys if k in say.lower()], say)
            self.assertFalse(any(ch.isdigit() for ch in say))


if __name__ == "__main__":
    unittest.main()
