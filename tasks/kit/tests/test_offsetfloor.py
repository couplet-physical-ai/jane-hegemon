"""R21's contact-offset floor of the kit (tasks/kit/offsetfloor.py) and tools/offsetlint.py (jh-l12-offsetfloor).

A synthetic setting: an open shelf (static, 6 mm thick: PhysX's automatic offset 0.12 mm), a part standing on it far from
anything (floored), a tube-sized part next to a rack cell whose walls are 4 mm wider than the part (a clearance, R19: kept),
a collider whose offset an author set (kept), the floor slab (automatic 2 mm, above the floor value: kept). offsetlint
prints aggregates only (no path, no name). pxr only (the Orb venv / an Isaac box); skipped without it.
"""
from __future__ import annotations

import json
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

    def box(path, size, at, dynamic=False, co=None):
        parent = path.rsplit("/", 1)[0]
        if not st.GetPrimAtPath(parent).IsValid():
            UsdGeom.Xform.Define(st, parent)
        if dynamic:
            UsdPhysics.RigidBodyAPI.Apply(st.GetPrimAtPath(parent))
        c = UsdGeom.Cube.Define(st, path)
        c.CreateSizeAttr(1.0)
        c.AddTranslateOp().Set(Gf.Vec3d(*at))
        c.AddScaleOp().Set(Gf.Vec3f(*size))
        UsdPhysics.CollisionAPI.Apply(c.GetPrim())
        if co is not None:
            c.GetPrim().AddAppliedSchema("PhysxCollisionAPI")
            c.GetPrim().CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float, custom=True).Set(co)
        return c

    box("/World/Setting/store/floor", (8, 6, 0.1), (0, 0, -0.05))
    box("/World/Setting/shelf/top", (0.6, 0.4, 0.006), (0, 0, 0.3))
    box("/World/Props/carton/c", (0.05, 0.05, 0.05), (-0.2, 0.1, 0.328), dynamic=True)
    # rack cell 24 mm wide (walls 4 mm thick) for a 20 x 20 x 60 mm tube standing on the shelf elsewhere
    box("/World/Setting/rack/wall_a", (0.004, 0.06, 0.06), (0.15, -0.1, 0.333))
    box("/World/Setting/rack/wall_b", (0.004, 0.06, 0.06), (0.178, -0.1, 0.333))
    box("/World/Props/tube/c", (0.02, 0.02, 0.06), (0.05, 0.1, 0.333), dynamic=True)
    box("/World/Setting/peg/c", (0.01, 0.01, 0.02), (-0.25, -0.15, 0.313), co=0.00005)
    return st


@unittest.skipUnless(_has_pxr(), "pxr not importable (run under the Orb venv or on an Isaac box)")
class Floor(unittest.TestCase):
    def test_plan(self):
        from tasks.kit import offsetfloor as OF

        st = _stage()
        pl = OF.plan(st, {})
        self.assertEqual(pl["counts"], {"colliders": 7, "authored": 1, "at_or_above": 1, "mesh": 0, "declared_clearance": 0,
                                        "slot_clearance": 3, "floored": 2})
        self.assertEqual(pl["floored"], ["/World/Props/carton/c", "/World/Setting/shelf/top"])

    def test_auto_offset_is_two_percent_of_the_smallest_extent(self):
        from pxr import UsdGeom

        from tasks.kit import offsetfloor as OF

        st = _stage()
        xc = UsdGeom.XformCache()
        self.assertAlmostEqual(OF.auto_offset(st.GetPrimAtPath("/World/Setting/shelf/top"), xc), 0.00012, places=9)
        self.assertAlmostEqual(OF.auto_offset(st.GetPrimAtPath("/World/Setting/store/floor"), xc), 0.002, places=9)
        cy = UsdGeom.Cylinder.Define(st, "/World/Props/cyl")
        cy.CreateRadiusAttr(0.01)
        cy.CreateHeightAttr(0.06)
        self.assertAlmostEqual(OF.auto_offset(cy.GetPrim(), xc), 0.0004, places=9)
        cy.CreateHeightAttr(0.004)
        self.assertAlmostEqual(OF.auto_offset(cy.GetPrim(), xc), 0.00008, places=9)

    def test_apply_writes_only_the_planned_and_is_idempotent(self):
        from tasks.kit import offsetfloor as OF

        st = _stage()
        OF.apply(st, {})
        got = {str(p.GetPath()): p.GetAttribute("physxCollision:contactOffset").Get() for p in st.Traverse()
               if p.GetAttribute("physxCollision:contactOffset") and p.GetAttribute("physxCollision:contactOffset").HasAuthoredValue()}
        self.assertEqual({k: round(v, 7) for k, v in got.items()},
                         {"/World/Props/carton/c": 0.0015, "/World/Setting/shelf/top": 0.0015, "/World/Setting/peg/c": 0.00005})
        self.assertEqual(OF.plan(st, {})["counts"]["floored"], 0)   # a second run: everything is authored now

    def test_opt_out_and_declared_clearance(self):
        from tasks.kit import offsetfloor as OF

        st = _stage()
        self.assertEqual(OF.plan(st, {"offset_floor": False})["floored"], [])
        pl = OF.plan(st, {"clearance_items": ["carton"]})
        self.assertEqual(pl["floored"], ["/World/Setting/shelf/top"])
        self.assertEqual(pl["counts"]["declared_clearance"], 1)

    def test_build_calls_it_after_every_other_collider_author(self):
        src = (REPO / "tasks/kit/build.py").read_text()
        i = src.index("OFL.apply(stage, tj)")
        for other in ("INS.apply_contact(", "author(stage, tj)", "p_author(stage, tj)", "d_author(stage, tj)", "wipe_author(stage, tj)"):
            self.assertLess(src.index(other), i, other)


@unittest.skipUnless(_has_pxr(), "pxr not importable (run under the Orb venv or on an Isaac box)")
class Lint(unittest.TestCase):
    def test_aggregates_only(self):
        sys.path.insert(0, str(REPO))
        from tools import offsetlint as OL

        with tempfile.TemporaryDirectory() as d:
            pkg = Path(d) / "T000"
            (pkg / "isaac").mkdir(parents=True)
            st = _stage()   # keep the stage alive while its layer is exported
            (pkg / "isaac" / "setting.usda").write_text(st.GetRootLayer().ExportToString())
            rep = OL.report(OL.scan(pkg), 0.68 / 480)
            self.assertEqual(rep["colliders"], 7)
            self.assertEqual(rep["classes"]["dynamic"]["n"], 2)
            self.assertEqual(rep["classes"]["static"]["below_bound"], 4)   # shelf 0.12, walls 0.08 x 2, peg 0.05 (authored)
            self.assertEqual(rep["classes"]["static"]["authored_values_mm"], {0.05: 1})
            self.assertEqual(rep["by_class_type"]["dynamic Cube"]["contact_offset"]["min_mm"], 0.4)
            out = json.dumps(rep)
            for word in ("World", "carton", "tube", "shelf", "rack", "T000", "setting.usda", str(pkg)):
                self.assertNotIn(word, out)


if __name__ == "__main__":
    unittest.main()
