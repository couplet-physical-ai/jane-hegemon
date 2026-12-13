"""tools/cooklint.py (lineage-12 cook lint): aggregate counts only, never a path / name / task id.

pxr part (skipped without pxr; run it under the Orb venv): a synthetic package with one collider of every kind the
lint tells apart (Cube, Cylinder, Capsule, a convexHull mesh x1 static and dynamic, an x100 mesh, a disabled dressing
mesh) gives the expected counts, and no prim name or package name appears in the output. PhysX loss is measured
only on an Isaac box (jane-hegemon l12-world/cookfix.md); here --no-physx.
"""
from __future__ import annotations

import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
LINT = REPO / "tools" / "cooklint.py"

try:
    from pxr import Gf, Usd, UsdGeom, UsdPhysics
except ImportError:   # noqa: SIM105
    Usd = None


def _package(root: Path) -> Path:
    pkg = root / "Tsecretname"
    (pkg / "isaac").mkdir(parents=True)
    st = Usd.Stage.CreateNew(str(pkg / "isaac" / "setting.usda"))
    UsdGeom.SetStageUpAxis(st, "Z")
    w = UsdGeom.Xform.Define(st, "/World")
    st.SetDefaultPrim(w.GetPrim())

    def body(path, dyn):
        b = UsdGeom.Xform.Define(st, path)
        if dyn:
            UsdPhysics.RigidBodyAPI.Apply(b.GetPrim())
        return path

    def hull(path, x100=False, enabled=True):
        n, r, h = 12, 0.01, 0.06
        k = 100.0 if x100 else 1.0
        m = UsdGeom.Mesh.Define(st, path)
        m.CreatePointsAttr([Gf.Vec3f(k * r * math.cos(2 * math.pi * i / n), k * r * math.sin(2 * math.pi * i / n), k * z)
                            for z in (-h / 2, h / 2) for i in range(n)])
        if x100:
            m.AddTranslateOp(UsdGeom.XformOp.PrecisionDouble, "cookCentroid").Set(Gf.Vec3d(0, 0, 0))
            m.AddScaleOp(UsdGeom.XformOp.PrecisionDouble, "cookScale").Set(Gf.Vec3d(0.01, 0.01, 0.01))
        c = UsdPhysics.CollisionAPI.Apply(m.GetPrim())
        if not enabled:
            c.CreateCollisionEnabledAttr(False)
        UsdPhysics.MeshCollisionAPI.Apply(m.GetPrim()).CreateApproximationAttr("convexHull")

    for kind, typ in (("secret_cube", UsdGeom.Cube), ("secret_cyl", UsdGeom.Cylinder), ("secret_cap", UsdGeom.Capsule)):
        g = typ.Define(st, body(f"/World/Props/{kind}", True) + "/col")
        UsdPhysics.CollisionAPI.Apply(g.GetPrim())
    hull(body("/World/Setting/secret_hull_static", False) + "/col")
    hull(body("/World/Props/secret_hull_dyn", True) + "/col")
    hull(body("/World/Props/secret_hull_x100", True) + "/col", x100=True)
    hull(body("/World/Setting/dressing/secret_dressing", False) + "/col", enabled=False)
    st.GetRootLayer().Save()
    return pkg


@unittest.skipIf(Usd is None, "pxr not installed (run under the Orb venv)")
class Counts(unittest.TestCase):
    def test_counts_and_no_names(self):
        with tempfile.TemporaryDirectory() as td:
            pkg = _package(Path(td))
            out = subprocess.run([sys.executable, str(LINT), str(pkg), "--no-physx"], capture_output=True, text=True,
                                 timeout=300, check=True).stdout
        self.assertIn("cooklint: colliders 7", out)
        self.assertIn("1  Cube (primitive, exact), dynamic", out)
        self.assertIn("1  Cylinder (custom geometry, exact), dynamic", out)
        self.assertIn("1  Capsule (primitive, exact), dynamic", out)
        self.assertIn("1  Mesh convexHull, static", out)
        self.assertIn("1  Mesh convexHull, dynamic", out)
        self.assertIn("1  Mesh convexHull x100, dynamic", out)
        self.assertIn("1  Mesh collision disabled (e.g. dressing: looks only), static", out)
        self.assertIn("cooked by PhysX (mesh colliders): 3", out)
        for word in ("secret", "Tsecretname", "/World", "setting.usda", td):
            self.assertNotIn(word, out)


if __name__ == "__main__":
    unittest.main()
