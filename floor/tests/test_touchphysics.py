"""floor/touchphysics.py: the fixed estimator of a force move's physics block (exam key touch_record, lineage 12+).

    python -m unittest floor.tests.test_touchphysics -v          (stdlib)

Synthetic traces with a known answer: a press-and-slide on a surface of known stiffness and friction, contact lost
part way, a surface giving way, single-frame spikes, dropouts, and the hard profile's wrist faults (floor/touchfaults.py
draws) on a clean stroke over many cells (no spurious event).
"""
from __future__ import annotations

import math
import random
import unittest

from floor import touchfaults as TF
from floor import touchphysics as TP

FPS = 30.0


def slide(n_appr=20, n_settle=30, n_stroke=90, force=5.0, k_n_per_mm=10.0, mu=0.4, jitter=0.0, lift_at=None,
          give_at=None, give_to=1.0, rng=None):
    """A press and slide along +x on a surface whose normal is +z (the hand presses along -z): frames as
    floor/touch.py's move_frames builds them. Returns (frames, press)."""
    rng = rng or random.Random(1)
    frames, t, path = [], 0.0, 0.0
    for i in range(n_appr):            # guarded approach: free air, then the first touch (push ~1 N at the end)
        t += 1 / FPS
        p = max(0.0, (i - (n_appr - 3)) * 0.5)
        path += 0.0003
        j = jitter if p > 0 else 0.0     # the contact's jitter; free air is quiet
        frames.append({"t": t, "f": [0.0, 0.0, p + rng.gauss(0, j)], "s": 0.0, "x": None, "path": path, "p": None,
                       "stale": False})
    z0 = 0.0
    x = 0.0
    L = n_stroke * (0.02 / FPS)
    for i in range(n_settle + n_stroke):
        t += 1 / FPS
        settle = i < n_settle
        depth_mm = min(force / k_n_per_mm, (i + 1) * force / k_n_per_mm / 15.0)   # rises over 15 frames, then holds
        push = k_n_per_mm * depth_mm
        if not settle:
            x += 0.02 / FPS
            path += 0.02 / FPS
        s = x / L
        if lift_at is not None and s > lift_at:
            push = max(0.0, push - k_n_per_mm * (s - lift_at) * 20)
        if give_at is not None and s > give_at:
            push = give_to
        fx = -mu * push if not settle else 0.0
        frames.append({"t": t, "f": [fx + rng.gauss(0, jitter), rng.gauss(0, jitter), push + rng.gauss(0, jitter)],
                       "s": s, "x": depth_mm / 1e3, "path": path, "p": [x, 0.0, z0 - depth_mm / 1e3], "stale": False})
    return frames, [0.0, 0.0, -1.0]


class EstimatorTest(unittest.TestCase):
    def test_clean_slide(self):
        fr, press = slide()
        ph = TP.estimate(fr, press, load={"start": [9.0] * 6, "end": 9.0, "end_spread": 0.01, "end_push": 0.0})
        self.assertEqual(ph["frames"], len(fr))
        self.assertEqual(len(ph["contact"]["made"]), 1)
        self.assertEqual(ph["contact"]["made"][0], 0.0)   # made during the approach (before the slide)
        self.assertEqual(ph["contact"]["lost"], [])
        self.assertAlmostEqual(ph["push_n"]["mean"], 4.6, delta=0.6)   # the 1-2 N of the approach's touch included
        self.assertTrue(ph["grip_ratio"]["sliding"])
        self.assertAlmostEqual(ph["grip_ratio"]["value"], 0.4, delta=0.02)
        self.assertAlmostEqual(ph["stiffness_n_per_mm"]["value"], 10.0, delta=0.5)
        self.assertEqual(ph["gave_way"], [])
        self.assertEqual(ph["load_change_n"]["value"], 0.0)
        self.assertEqual(ph["reading"]["repeats"], 0)
        self.assertEqual(ph["reading"]["spikes"], 0)
        for k in ("contact", "push_n", "side_n", "grip_ratio", "stiffness_n_per_mm", "load_change_n"):
            self.assertIn("unc", ph[k])

    def test_contact_lost_part_way(self):
        fr, press = slide(lift_at=0.84, jitter=0.2)
        ph = TP.estimate(fr, press)
        self.assertEqual(len(ph["contact"]["lost"]), 1)
        self.assertAlmostEqual(ph["contact"]["lost"][0], 0.84 + 5.0 / 200, delta=0.04)   # 5 N fades over 2.5 % of L

    def test_gave_way(self):
        fr, press = slide(give_at=0.5, give_to=1.0, jitter=0.3)
        ph = TP.estimate(fr, press)
        self.assertEqual(len(ph["gave_way"]), 1, ph["gave_way"])
        g = ph["gave_way"][0]
        self.assertAlmostEqual(g["at"], 0.5, delta=0.03)
        self.assertGreater(g["drop_n"], 3.0)
        self.assertLess(g["over_mm"], 3.0)

    def test_single_frame_spike_is_not_an_event(self):
        fr, press = slide(jitter=0.2)
        for i in (60, 90):
            fr[i]["f"] = [fr[i]["f"][0], fr[i]["f"][1], fr[i]["f"][2] - 7.0]   # a 7 N one-frame dip
        fr[100]["f"] = [fr[100]["f"][0], fr[100]["f"][1], fr[100]["f"][2] + 8.0]
        ph = TP.estimate(fr, press)
        self.assertEqual(ph["gave_way"], [])
        self.assertEqual(ph["reading"]["spikes"], 3)
        self.assertEqual(ph["contact"]["lost"], [])

    def test_dropout_repeats_are_left_out(self):
        fr, press = slide(jitter=0.2)
        for i in range(70, 100):
            fr[i] = {**fr[i], "f": list(fr[69]["f"]), "stale": True}
        ph = TP.estimate(fr, press)
        self.assertEqual(ph["reading"]["repeats"], 30)
        self.assertEqual(ph["gave_way"], [])

    def test_guarded_move_ends_touching(self):
        fr = []
        for i in range(40):   # 10 mm/s toward the bench, contact after 30 frames, stop at 3 N
            push = max(0.0, (i - 30) * 0.6)
            fr.append({"t": i / FPS, "f": [0.0, 0.0, push], "s": (i + 1) * (0.01 / FPS) / 0.1, "x": (i + 1) * 0.01 / FPS,
                       "path": (i + 1) * 0.01 / FPS, "p": None, "stale": False})
            if push >= 3.0:
                break
        ph = TP.estimate(fr, [0, 0, -1], load={"start": [9.0] * 6, "end": 6.0, "end_spread": 0.0, "end_push": 3.0})
        self.assertEqual(len(ph["contact"]["made"]), 1)
        self.assertAlmostEqual(ph["contact"]["made"][0], 0.1, delta=0.01)
        self.assertIsNone(ph["load_change_n"])   # still pressed at the end: not measurable

    def test_no_contact(self):
        fr = [{"t": i / FPS, "f": [0.0, 0.0, 0.01], "s": i / 50, "x": i * 1e-4, "path": i * 1e-4, "p": None,
               "stale": False} for i in range(50)]
        ph = TP.estimate(fr, [0, 0, -1], load={"start": [9.0] * 6, "end": 7.0, "end_spread": 0.0, "end_push": 0.0})
        self.assertEqual(ph["contact"]["made"], [])
        self.assertIsNone(ph["push_n"])
        self.assertIsNone(ph["grip_ratio"])
        self.assertEqual(ph["load_change_n"]["value"], -2.0)   # 2 N lighter: a part lost

    def test_empty_and_degenerate(self):
        self.assertEqual(TP.estimate([], [0, 0, 1]), {"frames": 0})
        self.assertEqual(TP.estimate([{"f": [0, 0, 1], "s": 0}], [0, 0, 0]), {"frames": 1})

    def test_hard_profile_faults_no_spurious_events(self):
        """The hard profile's wrist faults (stage/variants/touch.toml, floor/touchfaults.py's draws) on a clean 5 N
        stroke with ~1 N in-contact jitter, 60 cells: the contact is found, never lost along the stroke, and nothing
        gives way."""
        prof = TF.load_profiles()["hard"]
        spurious_gave, lost, made_ok = 0, 0, 0
        for c in range(60):
            tf = TF.TouchFaults("TX/v/hard", 940100 + c, prof)
            fr, press = slide(jitter=1.0, rng=random.Random(c))
            lag = tf.lag("left")
            true = [list(x["f"]) for x in fr]
            held = None
            for i, x in enumerate(fr):
                fi = 300 + i                          # 10 s into the shift
                src = max(0, i - lag)
                of, _ = tf.offset("left", "run", 300 + src)
                if tf.dropout("left", fi / FPS) is not None and held is not None:
                    x["f"], x["stale"] = list(held), True
                    continue
                bias0, _ = tf.offset("left", "run", 300)       # the move's own zero takes the bias + drift so far
                x["f"] = [a + b - c0 for a, b, c0 in zip(true[src], of, bias0)]
                held = x["f"]
            ph = TP.estimate(fr, press)
            spurious_gave += len(ph["gave_way"])
            lost += len([x for x in ph["contact"]["lost"] if x > 0])   # the first touch may flicker; the stroke not
            made_ok += ph["contact"]["made"][:1] == [0.0]
        self.assertEqual(spurious_gave, 0)
        self.assertEqual(lost, 0)
        self.assertGreaterEqual(made_ok, 57)

    def test_names_pass_the_veil(self):
        from veil import core
        fr, press = slide(give_at=0.5, jitter=0.3)
        ph = TP.estimate(fr, press, load={"start": [9.0], "end": 9.0, "end_spread": 0.0, "end_push": 0.0})
        self.assertEqual(core.lint(repr(ph)), [])
        self.assertTrue(set(ph) >= {"contact", "push_n", "side_n", "grip_ratio", "stiffness_n_per_mm", "gave_way",
                                    "load_change_n"})
        self.assertTrue(all(math.isfinite(v) for v in ph["push_n"].values()))


if __name__ == "__main__":
    unittest.main()
