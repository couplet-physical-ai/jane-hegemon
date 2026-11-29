"""Cylinder colliders as faithful convex hulls (tasks/kit/roundhull.py) and tools/roundscan.py (jh-l12-tubes).

A synthetic setting: a 0.48 x 0.92 x 0.006 m rack deck (static; WELD-thin: 6 mm < 1 % of 920 mm), a tube (dynamic
Cylinder r 10 / h 60 mm, 22 g, authored mass and inertia) standing on it, a scaled static Cylinder post (radius 60 mm at
world size: capped at 28 sides), a Cylinder with an authored contact offset, and a disabled one. Checks: sides <= 0.1 mm, the hull's volume
equals the cylinder's, extents, the cook ops, contact offsets kept / authored at the cylinder's automatic value, the
mass properties untouched, idempotence, the task.json opt-out; roundscan's counts and that --aggregate prints no name.
pxr only (the Orb venv / an Isaac box); skipped without it.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def _has_pxr() -> bool:
    try:
        import pxr  # noqa: F401
        return True
    except ImportError:
        return False


def _stage():
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics

    st = Usd.Stage.CreateInMemory()
    UsdGeom.Xform.Define(st, "/World")
    UsdGeom.Xform.Define(st, "/World/Setting")
    UsdGeom.Xform.Define(st, "/World/Props")
    UsdGeom.Xform.Define(st, "/World/Setting/secret_rack")
    d = UsdGeom.Cube.Define(st, "/World/Setting/secret_rack/collision_1")
    d.CreateSizeAttr(1.0)
    x = UsdGeom.Xformable(d)
    x.AddTranslateOp().Set(Gf.Vec3d(0.56, -0.02, 0.783))
    x.AddScaleOp().Set(Gf.Vec3f(0.48, 0.92, 0.006))
    UsdPhysics.CollisionAPI.Apply(d.GetPrim())
    t = UsdGeom.Xform.Define(st, "/World/Props/secret_tube")
    UsdGeom.Xformable(t).AddTranslateOp().Set(Gf.Vec3d(0.45, 0.13, 0.816))
    UsdPhysics.RigidBodyAPI.Apply(t.GetPrim())
    ma = UsdPhysics.MassAPI.Apply(t.GetPrim())
    ma.CreateMassAttr(0.022)
    ma.CreateDiagonalInertiaAttr(Gf.Vec3f(7.2e-6, 7.2e-6, 1.1e-6))
    c = UsdGeom.Cylinder.Define(st, "/World/Props/secret_tube/collision_6")
    c.CreateRadiusAttr(0.01)
    c.CreateHeightAttr(0.06)
    c.CreateAxisAttr("Z")
    c.CreatePurposeAttr("guide")
    UsdGeom.Xformable(c).AddTranslateOp().Set(Gf.Vec3d(0, 0, 0))
    UsdPhysics.CollisionAPI.Apply(c.GetPrim())
    p = UsdGeom.Xform.Define(st, "/World/Setting/secret_post")
    UsdGeom.Xformable(p).AddScaleOp().Set(Gf.Vec3f(2.0, 2.0, 1.0))
    c2 = UsdGeom.Cylinder.Define(st, "/World/Setting/secret_post/collision_0")
    c2.CreateRadiusAttr(0.03)
    c2.CreateHeightAttr(0.1)
    c2.CreateAxisAttr("Y")
    UsdPhysics.CollisionAPI.Apply(c2.GetPrim())
    c3 = UsdGeom.Cylinder.Define(st, "/World/Setting/secret_post/collision_1")
    c3.CreateRadiusAttr(0.01)
    c3.CreateHeightAttr(0.02)
    UsdPhysics.CollisionAPI.Apply(c3.GetPrim())
    c3.GetPrim().AddAppliedSchema("PhysxCollisionAPI")
    c3.GetPrim().CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float, custom=True).Set(0.002)
    c4 = UsdGeom.Cylinder.Define(st, "/World/Setting/secret_post/collision_2")
    UsdPhysics.CollisionAPI.Apply(c4.GetPrim()).CreateCollisionEnabledAttr(False)
    return st


@unittest.skipUnless(_has_pxr(), "pxr not available")
class RoundHullTest(unittest.TestCase):
    def test_sides_and_deviation(self):
        from tasks.kit import roundhull as RH

        self.assertEqual(RH.segments(0.010), 20)
        for r in (0.004, 0.008, 0.010, 0.025, 0.060, 0.100):
            n = RH.segments(r)
            self.assertEqual(n % 4, 0)
            self.assertLess(2 * n, 64)   # below 64 vertices: a 64-vertex prism loses a face in cooking (hullmate.md)
            if r <= 0.023:   # the 28-side cap deviates more than 0.1 mm above ~23.8 mm
                self.assertLessEqual(RH.deviation(r, n), RH.SEG_TOL_M)
        self.assertEqual(RH.segments(0.06), 28)
        self.assertLess(RH.deviation(0.06, 28), 0.00026)   # the cap: 0.253 mm at r 60 mm (0.42 %)
        # equal area: the prism's volume is the cylinder's
        pts, counts, idx, ext, rv = RH.prism(0.01, 0.06, "Z", 20)
        n = 20
        area = 0.5 * n * rv * rv * math.sin(2 * math.pi / n)
        self.assertAlmostEqual(area, math.pi * 1e-4, places=12)

    def test_apply(self):
        from pxr import Usd, UsdGeom, UsdPhysics
        from tasks.kit import roundhull as RH

        st = _stage()
        pl = RH.plan(st, {})
        self.assertEqual(pl["counts"]["cylinders"], 3)
        self.assertEqual(pl["counts"]["dynamic"], 1)
        self.assertEqual(pl["counts"]["disabled"], 1)
        cnt = RH.apply(st, {})
        self.assertEqual(cnt["converted"], 3)
        tube = st.GetPrimAtPath("/World/Props/secret_tube/collision_6")
        self.assertEqual(tube.GetTypeName(), "Mesh")
        self.assertFalse(tube.GetAttribute("radius").IsValid() and tube.GetAttribute("radius").HasAuthoredValue())
        self.assertEqual(UsdPhysics.MeshCollisionAPI(tube).GetApproximationAttr().Get(), "convexHull")
        self.assertEqual(str(UsdGeom.Imageable(tube).GetPurposeAttr().Get()), "guide")
        ops = [o.GetOpName() for o in UsdGeom.Xformable(tube).GetOrderedXformOps()]
        self.assertEqual(ops[-2:], ["xformOp:translate:cookCentroid", "xformOp:scale:cookScale"])
        self.assertAlmostEqual(tube.GetAttribute("physxCollision:contactOffset").Get(), 0.0004, places=7)
        # world points: radius within 0.1 mm of 10 mm, height 60 mm
        m = UsdGeom.Xformable(tube).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        P = [m.Transform(p) for p in UsdGeom.Mesh(tube).GetPointsAttr().Get()]
        rr = [math.hypot(p[0] - 0.45, p[1] - 0.13) for p in P]
        self.assertLess(max(abs(r - 0.01) for r in rr), 1e-4)
        self.assertAlmostEqual(max(p[2] for p in P) - min(p[2] for p in P), 0.06, places=7)
        # the body's mass properties are untouched
        body = st.GetPrimAtPath("/World/Props/secret_tube")
        self.assertAlmostEqual(UsdPhysics.MassAPI(body).GetMassAttr().Get(), 0.022, places=7)
        # the scaled post: capped at 28 sides at its world radius (60 mm): 56 vertices, no vertex limit authored
        post = st.GetPrimAtPath("/World/Setting/secret_post/collision_0")
        self.assertEqual(len(UsdGeom.Mesh(post).GetPointsAttr().Get()), 56)
        self.assertFalse(post.GetAttribute("physxConvexHullCollision:hullVertexLimit").IsValid())
        # an authored contact offset stays
        self.assertAlmostEqual(st.GetPrimAtPath("/World/Setting/secret_post/collision_1").GetAttribute(
            "physxCollision:contactOffset").Get(), 0.002, places=7)
        # disabled stays a Cylinder; idempotent
        self.assertEqual(st.GetPrimAtPath("/World/Setting/secret_post/collision_2").GetTypeName(), "Cylinder")
        self.assertEqual(RH.apply(st, {})["converted"], 0)

    def test_task_contact_offset(self):
        """task.json round_hull_contact_offset_mm raises an unauthored dynamic hull's contact offset (jh-l12-hullmate)."""
        from tasks.kit import roundhull as RH

        st = _stage()
        RH.apply(st, {"round_hull_contact_offset_mm": 1.0})
        tube = st.GetPrimAtPath("/World/Props/secret_tube/collision_6")
        self.assertAlmostEqual(tube.GetAttribute("physxCollision:contactOffset").Get(), 0.001, places=7)
        self.assertIn("task.json round_hull_contact_offset_mm", tube.GetCustomDataByKey("exowatt")["cook"])
        # an authored offset (the post's 2 mm) and static hulls are untouched
        self.assertAlmostEqual(st.GetPrimAtPath("/World/Setting/secret_post/collision_1").GetAttribute(
            "physxCollision:contactOffset").Get(), 0.002, places=7)

    def test_task_contact_offset_converted(self):
        """An already-converted hull follows the key on a re-run: raised, idempotent, lowered back to the cylinder's
        automatic value when the key goes, an authored source offset kept (jh-l12-m2scan)."""
        from tasks.kit import roundhull as RH

        st = _stage()
        RH.apply(st, {})
        tube = st.GetPrimAtPath("/World/Props/secret_tube/collision_6")
        self.assertAlmostEqual(tube.GetAttribute("physxCollision:contactOffset").Get(), 0.0004, places=7)
        cnt = RH.apply(st, {"round_hull_contact_offset_mm": 1.0})
        self.assertEqual((cnt["converted"], cnt["reoffset"]), (0, 1))
        self.assertAlmostEqual(tube.GetAttribute("physxCollision:contactOffset").Get(), 0.001, places=7)
        self.assertTrue(tube.GetCustomDataByKey("exowatt")["cook"].endswith("contact offset task.json round_hull_contact_offset_mm 1.000 mm)"))
        self.assertEqual(RH.apply(st, {"round_hull_contact_offset_mm": 1.0})["reoffset"], 0)   # idempotent
        # the same as a conversion with the key from the Cylinder
        st2 = _stage()
        RH.apply(st2, {"round_hull_contact_offset_mm": 1.0})
        t2 = st2.GetPrimAtPath("/World/Props/secret_tube/collision_6")
        self.assertEqual(t2.GetCustomDataByKey("exowatt")["cook"], tube.GetCustomDataByKey("exowatt")["cook"])
        self.assertAlmostEqual(t2.GetAttribute("physxCollision:contactOffset").Get(), tube.GetAttribute("physxCollision:contactOffset").Get(), places=9)
        # the key removed: back to the cylinder's automatic value (from its size at world scale)
        self.assertEqual(RH.apply(st, {})["reoffset"], 1)
        self.assertAlmostEqual(tube.GetAttribute("physxCollision:contactOffset").Get(), 0.0004, places=7)
        self.assertTrue(tube.GetCustomDataByKey("exowatt")["cook"].endswith("contact offset the cylinder automatic value 0.400 mm)"))
        # a key below the automatic value leaves it; static hulls and the authored source offset are not touched
        self.assertEqual(RH.apply(st, {"round_hull_contact_offset_mm": 0.3})["reoffset"], 0)
        self.assertAlmostEqual(st.GetPrimAtPath("/World/Setting/secret_post/collision_1").GetAttribute(
            "physxCollision:contactOffset").Get(), 0.002, places=7)
        self.assertEqual(RH.apply(st, {"round_hull": False, "round_hull_contact_offset_mm": 2.0})["reoffset"], 0)

    def test_opt_out(self):
        from tasks.kit import roundhull as RH

        st = _stage()
        self.assertEqual(RH.apply(st, {"round_hull": False})["converted"], 0)
        self.assertEqual(st.GetPrimAtPath("/World/Props/secret_tube/collision_6").GetTypeName(), "Cylinder")


@unittest.skipUnless(_has_pxr(), "pxr not available")
class RoundScanTest(unittest.TestCase):
    def _pkg(self, td: Path, convert: bool):
        from tasks.kit import roundhull as RH

        st = _stage()
        if convert:
            RH.apply(st, {})
        (td / "isaac").mkdir(parents=True)
        (td / "isaac" / "setting.usda").write_text(st.GetRootLayer().ExportToString())
        (td / "task.json").write_text(json.dumps({"id": "T9secret"}))

    def test_counts_and_aggregate(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / "A", Path(d) / "B"
            self._pkg(a, False)
            self._pkg(b, True)
            out = subprocess.run([sys.executable, str(REPO / "tools" / "roundscan.py"), str(a), str(b), "--aggregate"],
                                 capture_output=True, text=True, timeout=300, cwd=str(REPO)).stdout
            agg = json.loads(out)
            self.assertEqual(agg["packages"], 2)
            self.assertEqual(agg["  convex core on a WELD box (EXPOSED at start: the miss band 0 to ~t/2 is reached by any set-down or push)"], 1)
            self.assertEqual(agg["packages with a dynamic body with a Cylinder / Cone collider (convex core)"], 1)
            self.assertEqual(agg["  of which Cylinder / Cone"], 2)
            for secret in ("secret", "T9", "collision_", "/World", str(d)):
                self.assertNotIn(secret, out)
            # the converter's sealed-safe mode: totals only, then nothing left to convert
            bad = Path(d) / "C"
            (bad / "isaac").mkdir(parents=True)
            (bad / "task.json").write_text("{}")
            w = subprocess.run([sys.executable, "-m", "tasks.kit.roundhull", "--write", "--aggregate", str(a), str(b), str(bad)],
                               capture_output=True, text=True, timeout=300, cwd=str(REPO))
            self.assertEqual(w.stderr, "")
            tot = json.loads(w.stdout)
            self.assertEqual((tot["packages"], tot["changed"], tot["errors"], tot["converted"]), (3, 1, 1, 3))
            for secret in ("secret", "T9", "collision_", "/World", str(d)):
                self.assertNotIn(secret, w.stdout)
            again = json.loads(subprocess.run([sys.executable, "-m", "tasks.kit.roundhull", "--aggregate", str(a), str(b)],
                                              capture_output=True, text=True, timeout=300, cwd=str(REPO)).stdout)
            self.assertEqual(again["cylinders"], 0)


if __name__ == "__main__":
    unittest.main()
