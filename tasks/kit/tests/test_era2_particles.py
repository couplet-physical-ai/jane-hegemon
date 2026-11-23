"""D99 Era-2 families 2 and 4 (era2-p-kit): tasks/kit/particles.py and tasks/kit/deformable.py pure parts, the
prototype task files (T921, T922, T941, T942), the liquid-look stage key, and (with pxr) the build hook.

    python -m unittest tasks.kit.tests.test_era2_particles          (the pxr parts: the Orb venv)
"""
from __future__ import annotations

import importlib.util
import json
import math
import unittest
from pathlib import Path

from tasks.kit import deformable as D
from tasks.kit import particles as PT

ROOT = Path(__file__).resolve().parents[2]
HAVE_PXR = importlib.util.find_spec("pxr") is not None
PROTOS = {"T921": 2, "T922": 2, "T941": 4, "T942": 4}


def task(tid: str) -> dict:
    return json.loads((ROOT / tid / "task.json").read_text())


class Media(unittest.TestCase):
    def test_cohesive_powder_refused(self):
        with self.assertRaises(ValueError):
            PT.check_system({"kind": "granular", "material": {"cohesion": 0.02}})
        with self.assertRaises(ValueError):
            PT.check_system({"kind": "granular", "material": {"adhesion": 0.1}})
        with self.assertRaises(ValueError):
            PT.check_system({"kind": "powder"})
        PT.check_system({"kind": "granular", "material": {"friction": 0.35}})
        PT.check_system({"kind": "liquid"})

    def test_spacing_defaults(self):
        self.assertAlmostEqual(PT.spacing({"kind": "granular"}), PT.GRAIN_SPACING)
        self.assertAlmostEqual(PT.spacing({"kind": "liquid"}), PT.LIQUID_SPACING)
        self.assertAlmostEqual(PT.spacing({"kind": "liquid", "spacing": 0.004}), 0.004)

    def test_box_fill_inside_its_walls(self):
        sp = 0.003
        f = {"shape": "box", "half": [0.029, 0.029], "z0": 0.003, "z1": 0.045, "bulk_density": 700.0}
        P = PT.fill_points(f, sp)
        self.assertGreater(len(P), 1000)
        for x, y, z in P:
            self.assertLessEqual(abs(x), 0.029 - sp / 2 + 1e-9)
            self.assertLessEqual(abs(y), 0.029 - sp / 2 + 1e-9)
            self.assertTrue(0.003 < z < 0.045)
        self.assertAlmostEqual(PT.fill_mass_g(f, sp), len(P) * 700.0 * sp ** 3 * 1e3)

    def test_round_fill_inside_its_radius(self):
        sp = 2.0 * 0.99 * 0.6 * 0.0025
        f = {"shape": "round", "radius": 0.03, "z0": 0.0035, "z1": 0.095}
        for x, y, _ in PT.fill_points(f, sp):
            self.assertLessEqual(math.hypot(x, y), 0.03 - sp / 2 + 1e-6)

    def test_tub_is_five_box_colliders(self):
        txt = PT.tub_orb("tub", (0.12, 0.12), 0.072, 0.003, "#ffffff", 0.2)
        self.assertEqual(txt.count('collision "box"'), 5)
        self.assertIn('part "tub"', txt)


class Deformables(unittest.TestCase):
    def test_grid_mesh(self):
        P, T = D.grid_mesh((0.24, 0.30), 24)
        self.assertEqual(len(P), 25 * 31)
        self.assertEqual(len(T), 2 * 24 * 30)
        self.assertTrue(all(max(t) < len(P) for t in T))

    def test_chain_links(self):
        L = D.chain_links([[-0.14, 0, 0.005], [0.14, 0, 0.005]], 0.28, 0.01)
        self.assertEqual(len(L), 28)
        self.assertAlmostEqual(L[0][0][0], -0.135, places=6)
        self.assertEqual(L[5][1], [1.0, 0.0, 0.0])
        with self.assertRaises(ValueError):
            D.chain_links([[0, 0, 0], [0.1, 0, 0]], 0.28, 0.01)

    def test_rail_and_clip_have_colliders_and_no_joint(self):
        for txt in (D.rail_orb("rail", 0.0, 0.3, 0.6, 0.786, 0.26), D.clip_orb("clip", [0.5, 0.0, 0.786], 0.01)):
            self.assertIn('collision "box"', txt)
            self.assertNotIn("joint", txt)


class Prototypes(unittest.TestCase):
    def test_family_status_and_pool(self):
        for tid, fam in PROTOS.items():
            t = task(tid)
            self.assertEqual(t["family"], fam, tid)
            self.assertEqual(t.get("authored_for"), 11, tid)
            if (t.get("validation") or {}).get("passed") is not True:
                self.assertEqual(t.get("pool"), "prototype", tid)
            self.assertEqual(len(t["conditions"]), 3, tid)
            self.assertEqual(t["conditions"][0], "nominal", tid)
            self.assertEqual(len(t["challenges"]), 2, tid)

    def test_era2_names_placed_by_the_layout(self):
        for tid in PROTOS:
            t = task(tid)
            names = PT.era2_names(t)
            self.assertTrue(names, tid)
            for n in names:
                self.assertIn(n, t["layout"]["items"], f"{tid}: {n}")

    def test_granular_prototype_is_free_flowing(self):
        t = task("T921")
        PT.check_system(t["particles"]["system"])
        for f in t["particles"]["fills"]:
            PT.check_system({**t["particles"]["system"], "material": f.get("material") or {}})

    def test_liquid_look_key_only_for_the_liquid(self):
        self.assertIsNone(PT.look_layer_data(task("T921")))
        self.assertIsNone(PT.look_layer_data(task("T941")))
        from tasks.kit.era2_looks import LIQUIDS
        cfg = json.loads(PT.look_layer_data(task("T922")))
        self.assertEqual(cfg["points"], "/World/Era2/tea/points")
        self.assertEqual(cfg["material"], LIQUIDS["tea"])
        self.assertAlmostEqual(cfg["radius"], 0.009)

    def test_challenge_branches_withheld_in_the_mainline_exist(self):
        rc = task("T921")["routine_cfg"]["pour"]
        self.assertGreater(rc["tilt_rest_deg"], rc["tilt_deg"])   # v:short: the repour is steeper than the pour


@unittest.skipUnless(HAVE_PXR, "pxr not importable (run under the Orb venv)")
class Build(unittest.TestCase):
    def test_per_fill_systems_and_liquid_offsets(self):
        from pxr import Usd
        st = Usd.Stage.CreateInMemory()
        done = PT.author(st, task("T921"))
        systems = [p for p in done if "particle_system" in p]
        self.assertEqual(len(systems), 2)   # mustard and lentils: each its own PBD material
        st2 = Usd.Stage.CreateInMemory()
        t = task("T922")
        PT.author(st2, t)
        ps = st2.GetPrimAtPath(f"{PT.ERA2_ROOT}/particle_system")
        sp = t["particles"]["system"]["spacing"]
        self.assertAlmostEqual(ps.GetAttribute("particleContactOffset").Get(), sp / (2 * 0.99 * 0.6), places=5)
        pts = st2.GetPrimAtPath(f"{PT.ERA2_ROOT}/tea/points")
        self.assertEqual(len(pts.GetAttribute("points").Get()), t["particles"]["fills"][0]["max_n"])


if __name__ == "__main__":
    unittest.main()
