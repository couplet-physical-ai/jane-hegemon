"""L13 lot L2 materials-lab measuring parts (tasks/kit/matlab_gauge.py): builders, Orb text, judge helpers. Stdlib only:
python3 -m unittest tasks.kit.tests.test_matlab_gauge"""
from __future__ import annotations

import math
import re
import unittest

from tasks.kit import matlab_gauge as G


def _colliders(txt: str) -> list[tuple[list[float], list[float]]]:
    out = []
    for m in re.finditer(r'collision "box" \{ size = \[([^\]]+)\] m at = \[([^\]]+)\] m', txt):
        out.append(([float(v) for v in m.group(1).split(",")], [float(v) for v in m.group(2).split(",")]))
    return out


def _balanced(txt: str) -> bool:
    return txt.count("{") == txt.count("}") and txt.strip().endswith("}")


class Cube(unittest.TestCase):
    def test_whole_cube_mass(self):
        g = G.cube(side=0.05)
        self.assertAlmostEqual(g["mass"], 2600 * 0.05 ** 3, places=6)        # 0.325 kg: inside 0.29-0.38
        self.assertTrue(all(abs(v) < 1e-12 for v in g["com"]))
        self.assertEqual(sum(b["collide"] for b in g["boxes"]), 1)

    def test_chipped_cube_is_a_real_notch(self):
        c = 0.012
        g = G.cube(side=0.05, chip=c, tag_rgb="#2f5f8a")
        coll = [b for b in g["boxes"] if b["collide"]]
        self.assertEqual(len(coll), 3)
        vol = sum(b["size"][0] * b["size"][1] * b["size"][2] for b in coll)
        self.assertAlmostEqual(vol, 0.05 ** 3 - c ** 3, places=12)            # exactly the corner is gone
        self.assertTrue(all(min(b["size"]) >= 0.010 - 1e-12 for b in coll))  # no collider thinner than 10 mm
        # the corner point (+x, +y, +z) inside the notch lies in no collider; the opposite corner does
        def inside(p):
            return any(all(abs(p[k] - b["at"][k]) <= b["size"][k] / 2 + 1e-12 for k in range(3)) for b in coll)
        self.assertFalse(inside([0.024, 0.024, 0.024]))
        self.assertTrue(inside([-0.024, -0.024, 0.024]))
        self.assertTrue(inside([0.024, 0.024, 0.010]))
        self.assertGreater(g["com"][2], -0.002)
        self.assertLess(g["com"][2], 0.0)                                       # mass lost at the top

    def test_chip_too_small_is_refused(self):
        with self.assertRaises(ValueError):
            G.cube(chip=0.004)


class Gauge(unittest.TestCase):
    def test_pockets_and_fit_truth(self):
        pk = G.gauge_pockets([0.45, 0.10], floor_z=0.80, clear=0.0025)
        self.assertAlmostEqual(pk["go"]["inner"], 0.0525)
        self.assertAlmostEqual(pk["nogo"]["inner"], 0.046)
        self.assertGreater(pk["go"]["center"][1], pk["nogo"]["center"][1])
        self.assertTrue(G.fits(0.050, pk["go"]["inner"]))
        self.assertFalse(G.fits(0.0525, pk["go"]["inner"]))                    # 2.5 mm over: no seat
        self.assertFalse(G.fits(0.053, pk["go"]["inner"]))
        self.assertFalse(G.fits(0.050, pk["nogo"]["inner"]))                   # nothing in tolerance enters NO-GO

    def test_orb_text(self):
        t = G.gonogo_gauge_orb("gauge", [0.45, 0.10], 0.80)
        self.assertTrue(t.startswith("# gauge"))
        self.assertTrue(_balanced(t))
        cs = _colliders(t)
        self.assertGreaterEqual(len(cs), 1 + 8 + 8 + 1)                         # base, 2 x (4 walls + 4 ridges), web
        # the GO pocket's inside is free of walls: no 15 mm-deep wall/web collider overlaps its square
        pk = G.gauge_pockets([0.45, 0.10], floor_z=0.80)["go"]
        h = pk["inner"] / 2 - 1e-6
        walls = [(s_, a_) for s_, a_ in cs if abs(s_[2] - 0.015) < 1e-9]
        self.assertGreaterEqual(len(walls), 9)
        for s_, a_ in walls:
            ox = abs(a_[0] - pk["center"][0]) < s_[0] / 2 + h
            oy = abs(a_[1] - pk["center"][1]) < s_[1] / 2 + h
            self.assertFalse(ox and oy, (s_, a_))

    def test_seated_and_dwell(self):
        pk = {"center": [0.45, 0.12], "floor_z": 0.80}
        up = [1, 0, 0, 0]
        seat = [0.451, 0.121, 0.825, *up]
        proud = [0.451, 0.121, 0.840, *up]                                       # resting on the ridges
        self.assertTrue(G.seated_ok(seat, pk, 0.05))
        self.assertFalse(G.seated_ok(proud, pk, 0.05))
        tilt = math.radians(10)
        self.assertFalse(G.seated_ok([0.451, 0.121, 0.825, math.cos(tilt / 2), math.sin(tilt / 2), 0, 0], pk, 0.05))
        tr = [{"t": 0.2 * i, "obj": {"cube_a": seat if 3 <= i <= 9 else proud}} for i in range(15)]
        self.assertAlmostEqual(G.dwell(tr, "cube_a", pk, 0.05, 1.0), 1.6)        # seated from 0.6 s, latched at 1.6 s
        self.assertIsNone(G.dwell(tr, "cube_a", pk, 0.05, 1.5))
        self.assertIsNone(G.dwell(tr, "cube_a", pk, 0.05, 1.0, after_t=1.0))


class TraysRailsTruth(unittest.TestCase):
    def test_tray(self):
        t = G.tray_orb("reject_tray", [0.40, -0.2], 0.79, [0.08, 0.08], label_rgb="#b8322a")
        self.assertTrue(_balanced(t))
        self.assertEqual(len(_colliders(t)), 5)
        r = G.tray_region([0.40, -0.2], 0.79, [0.08, 0.08])
        self.assertEqual(r["half"][:2], [0.04, 0.04])

    def test_rail(self):
        p = G.rail_pitch()
        self.assertAlmostEqual(p, 0.043)
        s = G.rail_slots([0.45, 0.0], 3, p)
        self.assertEqual(s[0][1], 0.043)
        self.assertEqual(s[2][1], -0.043)
        t = G.tag_rail_orb("tag_rail", [0.45, 0.0], 0.80, 3)
        self.assertTrue(_balanced(t))
        self.assertEqual(len(_colliders(t)), 1 + 4 + 2 * 4)
        tx = G.tag_rail_orb("tx", [0.35, -0.06], 0.80, 3, along="x")
        cx = _colliders(tx)
        self.assertEqual(len(cx), len(_colliders(t)))
        xs = [a[0] for _, a in cx]
        self.assertAlmostEqual(min(xs) + max(xs), 0.70, places=4)        # centred on x 0.35, long along x
        self.assertGreater(max(xs) - min(xs), 0.1)
        self.assertLess(max(a[1] for _, a in cx) - min(a[1] for _, a in cx), 0.03)
        sl = G.rail_slots([0.35, -0.06], 3, p, yaw_deg=90)
        self.assertAlmostEqual(sl[0][0], 0.307)
        self.assertAlmostEqual(sl[0][1], -0.06)
        tg = G.tag()
        self.assertTrue(0.010 < tg["mass"] < 0.016, tg["mass"])
        js = G.jack_strip_orb("jacks", [0.45, 0.0], 0.80, 3, colors=["#d9a21b", "#2f5f8a", "#b8322a"])
        self.assertTrue(_balanced(js))
        self.assertEqual(js.count("channel colour"), 3)

    def test_chain2_truth(self):
        sp = {"cube_a": {"side": 0.050, "tag_rgb": "J"}, "cube_b": {"side": 0.050, "tag_rgb": "J"},
              "cube_c": {"side": 0.050, "chip": 0.012, "tag_rgb": "J"}, "cube_d": {"side": 0.053, "tag_rgb": "J"},
              "cube_e": {"side": 0.050, "tag_rgb": "X"}, "cube_f": {"side": 0.050, "tag_rgb": "J", "absent": True}}
        tr = G.chain2_truth(sp, go_inner=0.0525, job_rgb="J")
        self.assertEqual(tr["fired"], ["cube_a", "cube_b"])
        self.assertEqual(tr["rejects"], ["cube_c"])
        self.assertEqual(tr["fails"], ["cube_d"])
        self.assertEqual(tr["decoys"], ["cube_e"])
        self.assertNotIn("cube_f", tr["cubes"])

    def test_record(self):
        ok = G.tag_record_ok({"s0": "tag_a", "s1": "tag_b", "s2": None}, {"s0": "tag_a", "s1": "tag_b"})
        self.assertTrue(ok["ok"])
        bad = G.tag_record_ok({"s0": "tag_b", "s1": None}, {"s0": "tag_a", "s1": "tag_b"})
        self.assertEqual(bad, {"ok": False, "wrong": ["s0"], "missing": ["s1"]})
        self.assertEqual(G.which_slot([0.45, 0.043, 0.8], G.rail_slots([0.45, 0], 3, 0.043)), 0)
        self.assertIsNone(G.which_slot([0.45, 0.02, 0.8], G.rail_slots([0.45, 0], 3, 0.043)))


if __name__ == "__main__":
    unittest.main()
