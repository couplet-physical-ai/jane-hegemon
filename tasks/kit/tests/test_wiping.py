"""D99 family 6 kit (tasks/kit/wiping.py, era2-wipe): the raster, the referee kinds (wiped, pieces_in, pieces_out) on a
fake bench, the build hook's marks (pxr: the Orb venv), and the prototypes' packages. Run:
/data/jane-hegemon/orbsrc/orb-venv/bin/python -m unittest tasks.kit.tests.test_wiping"""
from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

from tasks.kit import wiping as W

ROOT = Path(__file__).resolve().parents[2]
HAVE_NP = importlib.util.find_spec("numpy") is not None
HAVE_PXR = importlib.util.find_spec("pxr") is not None
try:
    from openyam_bench.geometry import Pose as _P  # noqa: F401
    HAVE_OYB = True
except Exception:  # noqa: BLE001
    HAVE_OYB = False


class Raster(unittest.TestCase):
    def test_rows_cover_the_area(self):
        s = W.raster((0.49, -0.07), (0.07, 0.075), (0.09, 0.06), "y", None, 0.006)
        self.assertEqual(len(s), 2)
        xs = sorted(a[0] for a, _ in s)
        # the swaths (90 mm wide) reach both edges (+6 mm) and overlap
        self.assertAlmostEqual(xs[0] - 0.045, 0.49 - 0.07 - 0.006, places=9)
        self.assertAlmostEqual(xs[1] + 0.045, 0.49 + 0.07 + 0.006, places=9)
        for a, b in s:   # the pad (60 mm deep along the stroke) passes 6 mm beyond each edge
            lo, hi = min(a[1], b[1]) - 0.03, max(a[1], b[1]) + 0.03
            self.assertAlmostEqual(lo, -0.07 - 0.075 - 0.006, places=9)
            self.assertAlmostEqual(hi, -0.07 + 0.075 + 0.006, places=9)
        self.assertNotEqual(s[0][0][1], s[1][0][1])   # boustrophedon

    def test_x_axis_and_single_row(self):
        s = W.raster((0.5, 0.0), (0.06, 0.02), (0.09, 0.06), "x")
        self.assertEqual(len(s), 1)
        (a, b), = s
        self.assertAlmostEqual(a[1], 0.0)
        self.assertAlmostEqual(abs(b[0] - a[0]), 0.12 + 0.012 - 0.06)


class _Pose:
    def __init__(self, p):
        self.p = p
        self.position = p

    def to_list(self):
        return [*self.p, 0.0, 0.0, 0.0, 1.0]


class _Item:
    def __init__(self, name, p):
        self.name = name
        self.pose = _Pose(p)
        self.linear_velocity = [0, 0, 0]
        self.angular_velocity = [0, 0, 0]


class _World(dict):
    def list(self):
        return list(self.values())


class _Loop:
    def run(self, x):
        return x


class _T:
    def __init__(self, reply):
        self.reply = reply
        self.asked = []

    def request(self, op, **kw):
        self.asked.append((op, kw))
        return self.reply


class _Bench:
    def __init__(self, items, reply):
        self.world = _World({n: _Item(n, p) for n, p in items.items()})
        self._l = _Loop()
        self.aio = type("A", (), {})()
        self.aio._t = _T(reply)
        self.description = type("D", (), {"stage_from_world": [0, 0, 0, 0, 0, 0, 1]})()


@unittest.skipUnless(HAVE_NP and HAVE_OYB, "numpy + openyam_bench (PYTHONPATH=~/src/openyam-bench)")
class Referee(unittest.TestCase):
    def test_wiped_and_pieces(self):
        from tasks.kit import gt as G
        reply = {"wipe_scene": True, "surfaces": {"stock_rack": {"regions": {"area": {"coverage": 0.91, "max_force_n": 14.0}}}}}
        items = {f"crumb_{i:02d}": [0.4 + 0.01 * i, 0.0, 0.8] for i in range(10)}
        b = _Bench(items, reply)
        meta = {"gt_cfg": {"checks": [
            {"name": "wiped", "kind": "wiped", "surface": "stock_rack", "region": "area", "min_force_n": 2.0, "min_steps": 3,
             "min_coverage": 0.85},
            {"name": "in_tray", "kind": "pieces_in", "prefix": "crumb_", "min_frac": 0.5,
             "region": {"center": [0.42, 0.0, 0.8], "half": [0.025, 0.05, 0.05]}},
            {"name": "left", "kind": "pieces_out", "prefix": "crumb_", "max_count": 4,
             "region": {"center": [0.47, 0.0, 0.8], "half": [0.025, 0.05, 0.05]}}]}}
        r = G.score(b, meta, {"condition": "nominal"})
        self.assertEqual(dict(r["checks"]), {"wiped": True, "in_tray": True, "left": False})
        self.assertEqual(r["objects"]["_pieces"], {"in_tray": [5, 10], "left": [5, 10]})
        self.assertEqual(b.aio._t.asked[0], ("world.wiped", {"surface": "stock_rack", "region": "area", "min_force_n": 2.0, "min_steps": 3}))
        reply["surfaces"]["stock_rack"]["regions"]["area"]["coverage"] = 0.80
        self.assertFalse(dict(G.score(b, meta)["checks"])["wiped"])
        reply["wipe_scene"] = False   # an older lab tree: no op answer -> not wiped
        self.assertFalse(dict(G.score(b, meta)["checks"])["wiped"])


class Packages(unittest.TestCase):
    def test_prototypes(self):
        for d in sorted(ROOT.glob("T96?")):
            t = json.loads((d / "task.json").read_text())
            self.assertEqual(t["family"], 6)
            self.assertIn(t["authored_for"], (10, 11))   # one of the family (c186945c) is authored for lineage 11
            self.assertIn(t.get("pool"), ("prototype", "ready", "dropped", "pending"))
            if t.get("wiping"):
                w = t["wiping"]
                for wd in w.get("wipers") or []:
                    self.assertIn(wd["item"], (d / "scene.orb").read_text())
                for pc in w.get("pieces") or []:
                    self.assertIn(f'id = "{pc}"', (d / "scene.orb").read_text())
                regs = (w.get("surface") or {}).get("regions") or {}
                for c in t["gt_cfg"]["checks"]:
                    if c["kind"] == "wiped":
                        self.assertIn(c["region"], regs)


@unittest.skipUnless(HAVE_PXR and HAVE_NP, "pxr + numpy (the Orb venv)")
class Build(unittest.TestCase):
    def test_author_marks(self):
        from pxr import Usd, UsdGeom, UsdPhysics
        st = Usd.Stage.CreateInMemory()
        UsdGeom.Xform.Define(st, "/World/Setting/deck")
        c = UsdGeom.Cube.Define(st, "/World/Setting/deck/collision_0")
        UsdPhysics.CollisionAPI.Apply(c.GetPrim())
        sp = UsdGeom.Xform.Define(st, "/World/Props/sponge").GetPrim()
        UsdPhysics.RigidBodyAPI.Apply(sp)
        for i, z in enumerate((-0.02, 0.01)):
            q = UsdGeom.Cube.Define(st, f"/World/Props/sponge/collision_{i}")
            q.AddTranslateOp().Set((0, 0, z))
            UsdPhysics.CollisionAPI.Apply(q.GetPrim())
        UsdGeom.Scope.Define(st, "/World/SettingLooks")
        tj = {"wiping": {"wipers": [{"item": "sponge", "pad_compliance": {"stiffness": 3000.0, "damping": 30.0}}],
                         "surface": {"prim": "/World/Setting/deck", "z": 0.786, "regions": {"area": {"center": [0.5, 0.0], "half": [0.07, 0.07]}}}}}
        done = W.author(st, tj)
        self.assertEqual(done["pad"]["/World/Props/sponge"]["collider"], "/World/Props/sponge/collision_0")
        self.assertEqual(dict(sp.GetCustomDataByKey("exowatt:wipe")), {"role": "wiper"})
        self.assertIn("PhysxContactReportAPI", [str(s) for s in sp.GetMetadata("apiSchemas").GetAddedOrExplicitItems()])
        m = dict(st.GetPrimAtPath("/World/Setting/deck").GetCustomDataByKey("exowatt:wipe"))
        self.assertEqual(m["role"], "surface")
        self.assertAlmostEqual(m["z"], 0.786)
        mat = st.GetPrimAtPath("/World/SettingLooks/phys_sponge_pad")
        self.assertEqual(mat.GetAttribute("physxMaterial:compliantContactStiffness").Get(), 3000.0)


if __name__ == "__main__":
    unittest.main()
