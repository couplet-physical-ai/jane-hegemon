"""Cylinder colliders as faithful convex hulls (jh-l12-tubes, lineage-12 world change, Nov 29 2026).

Why (jane-hegemon l12-world/tubes.md): Isaac Sim 6.2's omni.physx turns a UsdGeom.Cylinder collider into PhysX
"convex core" custom geometry (PxConvexCoreGeometry(PxConvexCore::Cylinder), unless the app setting
/physics/collisionApproximateCylinders is on). Every pair with a convex-core shape gets its contacts from PhysX's
reference GJK-EPA (geomutils GuRefGjkEpa.h, GPU kernel convexCoreConvexNphase), which welds each shape's support
vertices within 1 % of that shape's largest extent. A box thinner than 1 % of its largest side (a 0.48 x 0.92 x
0.006 m rack deck: 6 mm < 9.2 mm) has its top and bottom corners merged, so a cylinder standing on it is missed for
8-10 steps, sinks to about half the deck's thickness and is thrown back, ~45 times a second, for as long as it stands
(measured: 0.48 x 0.92 m decks of 2-6 mm, a 1.2 m x 10 mm and a 2.4 m x 20 mm deck all do it; a 0.3 m x 6 mm deck and
decks of 10-20 mm on 0.92 m do not; box parts and convex-hull parts never do). Convex meshes and boxes take PhysX's
regular contact path and are exact against any box.

The fix is geometry, nothing else: each Cylinder collider becomes a convex-hull Mesh of the same cylinder, an
equal-area regular N-gon prism (same volume as the cylinder; N = the smallest multiple of 4 whose largest radial
deviation from the true circle, outward at the vertices or inward at the flats, is <= SEG_TOL_M = 0.1 mm at the
collider's world size: 20 sides for an r 10 mm tube, 0.083 mm at a vertex; the flats face the local radial axes,
so a tube lying or standing against an axis-aligned face deviates 0.041 mm), CAPPED at MAX_SEG = 28 sides (2 N = 56
vertices). 2 N = 64 is PhysX's limit for a GPU-compatible convex mesh (PxConvexMesh::isGpuCompatible) and omni.physx's
default hull vertex limit, but a 64-vertex prism does not survive cooking (jh-l12-hullmate, l12-world/hullmate.md,
measured with omni.physx 110.4.4's own collision representation): a 32-side prism cooks to 62 vertices / 33 polygons,
one side face dropped and its two neighbours extended to a new vertex 1.47 % of the radius OUTSIDE the drawn polygon
(r 29.845 mm: +0.44 mm), whatever hullVertexLimit says (64 or 255); a mate on that side meets the core early by the
protrusion (a bottle's ring and closure). 20, 24 and 28 sides cook exactly (2 N vertices, N + 2 polygons).
Radii above ~23.8 mm therefore deviate more than 0.1 mm (r 40 mm 0.168, r 60 mm 0.252 mm at a vertex: <= 0.42 % of the
radius; the volume stays exact). Authored x100 about its centroid with
the cookCentroid / cookScale (0.01) ops of the lineage-12 cook fix (so PhysX's cooking loses nothing). The prim keeps its path, name, purpose, transform ops, material binding and
every physics attribute; Cylinder-only attributes (radius, height, axis, extent) are replaced by the mesh's points,
faces and extent. Its contact offset is kept: an authored value stays, an unauthored one is authored at PhysX's
automatic value for the cylinder (2 % of its smallest extent, tasks.kit.offsetfloor.auto_offset), so the contact
offset does not change with the representation. Mass, inertia and centre of mass are the body's authored MassAPI
values and do not depend on the collider; the hull's volume equals the cylinder's.

`apply(stage, tj)` runs in tasks.kit.build after tasks.kit.offsetfloor (the floor models analytic shapes only, so it
must see the Cylinder first). A task.json `"round_hull": false` keeps the package as before. A task.json
`"round_hull_contact_offset_mm": c` (jh-l12-hullmate) raises the unauthored contact offset of its converted DYNAMIC hulls
to at least c: on the GPU a convex-mesh pair generates contacts only after ~0.9 mm (r 10 mm) of approach since its last
generation, so a hull resting in a tight cell with an offset sum below that rocks on late, overlapping contacts
(the law, jh-l12-m2scan: lag = min over the pair of 0.125 x the shape's smallest internal half-extent; l12-world/m2scan.md).
An already-converted hull follows the key too (`--write` re-authors its contact offset and cook text to what a rebuild
from its Cylinder gives: max(the cylinder's automatic value, the key); an authored source offset is kept). Cone colliders are
counted, not converted (none in the kit). Pure pxr; deterministic (sorted paths).

    python3 -m tasks.kit.roundhull [--write] <package dir>...   # counts per package; --write re-writes isaac/setting.usda
                                                               # and task.json scene_sha256.isaac (idempotent)
"""
from __future__ import annotations

import math
import re

SEG_TOL_M = 1.0e-4      # 0.1 mm: the hull's largest radial deviation from the cylinder
COOK_SCALE = 100.0      # the lineage-12 cook fix: points x100 about the centroid, scale op 1/100
MIN_SEG = 12
MAX_SEG = 28            # 2 N = 56 < 64: a 32-side (64-vertex) prism loses a face in cooking (+1.47 % vertex); multiples of 4
OP_C, OP_S = "xformOp:translate:cookCentroid", "xformOp:scale:cookScale"


def equal_area_radius(r: float, n: int) -> float:
    """Circumradius of the regular n-gon with the area of a circle of radius r."""
    return r * math.sqrt(2.0 * math.pi / (n * math.sin(2.0 * math.pi / n)))


def deviation(r: float, n: int) -> float:
    """Largest radial deviation (m) of the equal-area n-gon from the circle: outward at a vertex, inward at a flat."""
    rv = equal_area_radius(r, n)
    return max(rv - r, r - rv * math.cos(math.pi / n))


def segments(r_world: float, tol: float = SEG_TOL_M) -> int:
    """The smallest side count, a multiple of 4 (the section keeps the circle's mirror symmetry about both radial axes),
    whose equal-area prism deviates <= tol from the circle; at most MAX_SEG (GPU-compatible hull)."""
    for n in range(MIN_SEG, MAX_SEG + 1, 4):
        if deviation(r_world, n) <= tol:
            return n
    return MAX_SEG   # the GPU-compatible cap (module docstring): larger radii deviate more than tol, the volume stays exact


def prism(r: float, h: float, axis: str, n: int):
    """Points (x COOK_SCALE, about the centroid = the cylinder's centre) and faces of the equal-area n-gon prism."""
    rv = equal_area_radius(r, n)
    i = "XYZ".index(axis)
    j, k = (i + 1) % 3, (i + 2) % 3   # (j, k, i) right-handed: the faces wind outward for every axis
    pts = []
    for s in (-0.5, 0.5):
        for m in range(n):
            th = 2.0 * math.pi * (m + 0.5) / n   # flats (not vertices) face the radial axes: 0.041 mm, not 0.083, there
            p = [0.0, 0.0, 0.0]
            p[i] = s * h * COOK_SCALE
            p[j] = rv * math.cos(th) * COOK_SCALE
            p[k] = rv * math.sin(th) * COOK_SCALE
            pts.append(tuple(p))
    counts, idx = [], []
    for m in range(n):
        q = (m + 1) % n
        counts.append(4)
        idx += [m, q, n + q, n + m]
    counts += [n, n]
    idx += list(range(n - 1, -1, -1)) + list(range(n, 2 * n))
    lo = tuple(min(q[c] for q in pts) for c in range(3))
    hi = tuple(max(q[c] for q in pts) for c in range(3))
    return pts, counts, idx, (lo, hi), rv


def _scale(m):
    return [math.sqrt(sum(m[r][c] ** 2 for c in range(3))) for r in range(3)]


def _dynamic(p) -> bool:
    from pxr import UsdPhysics

    b = p
    while b and b.IsValid() and not b.IsPseudoRoot():
        if b.HasAPI(UsdPhysics.RigidBodyAPI):
            rb = UsdPhysics.RigidBodyAPI(b)
            return not rb.GetKinematicEnabledAttr().Get() and rb.GetRigidBodyEnabledAttr().Get() is not False
        b = b.GetParent()
    return False


def plan(stage, tj: dict | None) -> dict:
    """The Cylinder colliders to convert (path, size, sides, contact offset); counts. Nothing is written."""
    from pxr import UsdGeom, UsdPhysics

    tj = tj or {}
    xc = UsdGeom.XformCache()
    rows, cnt = [], {"cylinders": 0, "dynamic": 0, "static": 0, "cones_not_converted": 0, "disabled": 0, "converted": 0,
                     "reoffset": 0}
    reoffset = []
    for p in sorted(stage.Traverse(), key=lambda q: str(q.GetPath())):
        if not p.HasAPI(UsdPhysics.CollisionAPI):
            continue
        t = p.GetTypeName()
        if t == "Mesh":
            r_ = _reoffset_row(p, xc, tj)
            if r_:
                reoffset.append(r_)
            continue
        if t == "Cone":
            cnt["cones_not_converted"] += 1
            continue
        if t != "Cylinder":
            continue
        en = p.GetAttribute("physics:collisionEnabled")
        if en and en.HasAuthoredValue() and en.Get() is False:
            cnt["disabled"] += 1
            continue
        g = UsdGeom.Cylinder(p)
        r, h = float(g.GetRadiusAttr().Get() or 1.0), float(g.GetHeightAttr().Get() or 2.0)
        axis = str(g.GetAxisAttr().Get() or "Z")
        s = _scale(xc.GetLocalToWorldTransform(p))
        i = "XYZ".index(axis)
        rw = r * max(s[j] for j in range(3) if j != i)
        dyn = _dynamic(p)
        cnt["cylinders"] += 1
        cnt["dynamic" if dyn else "static"] += 1
        co = p.GetAttribute("physxCollision:contactOffset")
        authored = bool(co and co.HasAuthoredValue() and co.Get() is not None and co.Get() >= 0)
        from .offsetfloor import auto_offset   # noqa: PLC0415

        n = segments(rw)
        co_task = tj.get("round_hull_contact_offset_mm")   # jh-l12-hullmate: a task's floor for its converted dynamic hulls
        co_val = float(co.Get()) if authored else auto_offset(p, xc)
        co_src = "authored" if authored else "the cylinder automatic value"
        if co_task and dyn and not authored and (co_val or 0.0) < float(co_task) * 1e-3:
            co_val, co_src = float(co_task) * 1e-3, "task.json round_hull_contact_offset_mm"
        rows.append({"path": str(p.GetPath()), "r": r, "h": h, "axis": axis, "r_world": rw, "dynamic": dyn, "sides": n,
                     "contact_offset_source": co_src,
                     "deviation_m": deviation(rw, n), "contact_offset_authored": authored,
                     "contact_offset": co_val})
    if tj.get("round_hull") is False:
        return {"off": True, "rows": [], "reoffset": [], "counts": cnt}
    cnt["converted"] = len(rows)
    cnt["reoffset"] = len(reoffset)
    return {"off": False, "rows": rows, "reoffset": reoffset, "counts": cnt}


_COOK_RE = re.compile(r"^Cylinder r ([0-9.]+) mm h ([0-9.]+) mm axis ([XYZ]) as its convex hull: an equal-area \d+-gon prism .*"
                      r"\(tasks/kit/roundhull\.py; contact offset (the cylinder automatic value|task\.json round_hull_contact_offset_mm) "
                      r"([0-9.]+) mm\)$")


def _reoffset_row(p, xc, tj: dict) -> dict | None:
    """An ALREADY-converted dynamic hull (this module's cook text) whose contact offset is not what a rebuild from its
    Cylinder gives under the task's current round_hull_contact_offset_mm (jh-l12-m2scan): max(the cylinder's automatic
    value, the key) when its offset came from either; an authored source offset is kept. None = nothing to do."""
    if tj.get("round_hull") is False:
        return None
    en = p.GetAttribute("physics:collisionEnabled")
    if en and en.HasAuthoredValue() and en.Get() is False:
        return None
    cook = str(((p.GetCustomData() or {}).get("exowatt") or {}).get("cook", ""))
    m = _COOK_RE.match(cook)
    if not m or not _dynamic(p):
        return None
    if m.group(4) == "the cylinder automatic value":
        auto = float(m.group(5)) * 1e-3
    else:   # the key set it: the cylinder's automatic value from its size at world scale (the cook scale op undone)
        s = [k * COOK_SCALE for k in _scale(xc.GetLocalToWorldTransform(p))]
        i = "XYZ".index(m.group(3))
        r, h = float(m.group(1)) * 1e-3, float(m.group(2)) * 1e-3
        auto = 0.02 * min(2.0 * r * max(s[j] for j in range(3) if j != i), h * s[i])
    key = tj.get("round_hull_contact_offset_mm")
    want, src = auto, "the cylinder automatic value"
    if key and auto < float(key) * 1e-3:
        want, src = float(key) * 1e-3, "task.json round_hull_contact_offset_mm"
    co = p.GetAttribute("physxCollision:contactOffset")
    cur = float(co.Get()) if co and co.HasAuthoredValue() and co.Get() is not None else None
    if cur is not None and abs(cur - want) < 1e-9 and src == m.group(4):
        return None
    return {"path": str(p.GetPath()), "contact_offset": want, "contact_offset_source": src,
            "cook": cook[:m.start(4)] + f"{src} {want * 1e3:.3f} mm)"}


def convert(stage, row: dict) -> None:
    """Re-author one Cylinder collider prim as its faithful convex hull (in place, same path)."""
    from pxr import Gf, Sdf, UsdGeom, UsdPhysics, Vt

    p = stage.GetPrimAtPath(row["path"])
    pts, counts, idx, (lo, hi), rv = prism(row["r"], row["h"], row["axis"], row["sides"])
    for name in ("radius", "height", "axis", "extent"):
        if p.GetAttribute(name):
            p.RemoveProperty(name)
    p.SetTypeName("Mesh")
    m = UsdGeom.Mesh(p)
    m.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(*q) for q in pts]))
    m.CreateFaceVertexCountsAttr(Vt.IntArray(counts))
    m.CreateFaceVertexIndicesAttr(Vt.IntArray(idx))
    m.CreateExtentAttr(Vt.Vec3fArray([Gf.Vec3f(*lo), Gf.Vec3f(*hi)]))
    m.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
    x = UsdGeom.Xformable(p)
    ops = [str(o.GetOpName()) for o in x.GetOrderedXformOps()]
    if OP_C not in ops:
        x.AddTranslateOp(UsdGeom.XformOp.PrecisionDouble, "cookCentroid").Set(Gf.Vec3d(0.0, 0.0, 0.0))
        x.AddScaleOp(UsdGeom.XformOp.PrecisionDouble, "cookScale").Set(Gf.Vec3d(1.0 / COOK_SCALE, 1.0 / COOK_SCALE, 1.0 / COOK_SCALE))
    UsdPhysics.MeshCollisionAPI.Apply(p).CreateApproximationAttr().Set(UsdPhysics.Tokens.convexHull)
    if not row["contact_offset_authored"] and row["contact_offset"] is not None:
        # schema by name, attribute typed (usd-core has no PhysxSchema), as tasks.kit.offsetfloor / insertion do
        p.AddAppliedSchema("PhysxCollisionAPI")
        p.CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float, custom=True).Set(float(row["contact_offset"]))
    spec = stage.GetEditTarget().GetPrimSpecForScenePath(p.GetPath())   # the layer's own customData (not the schema's)
    cd = dict(spec.customData or {})
    ex = dict(cd.get("exowatt") or {})
    ex["cook"] = (f"Cylinder r {row['r'] * 1e3:.3f} mm h {row['h'] * 1e3:.3f} mm axis {row['axis']} as its convex hull: an "
                  f"equal-area {row['sides']}-gon prism (largest radial deviation {row['deviation_m'] * 1e3:.3f} mm at world size), "
                  f"points x{COOK_SCALE:g} about the centroid + scale op 1/{COOK_SCALE:g} (tasks/kit/roundhull.py; "
                  f"contact offset {row.get('contact_offset_source') or ('authored' if row['contact_offset_authored'] else 'the cylinder automatic value')} "
                  f"{(row['contact_offset'] or 0) * 1e3:.3f} mm)")
    cd["exowatt"] = ex
    spec.customData = cd


def apply(stage, tj: dict | None) -> dict:
    """Convert plan()'s Cylinder colliders; returns plan()'s counts."""
    from pxr import Sdf

    pl = plan(stage, tj)
    for row in pl["rows"]:
        convert(stage, row)
    for row in pl["reoffset"]:   # converted hulls follow the task's key (what a rebuild from the Cylinder gives)
        p = stage.GetPrimAtPath(row["path"])
        p.CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float, custom=True).Set(float(row["contact_offset"]))
        spec = stage.GetEditTarget().GetPrimSpecForScenePath(p.GetPath())
        cd = dict(spec.customData or {})
        ex = dict(cd.get("exowatt") or {})
        ex["cook"] = row["cook"]
        cd["exowatt"] = ex
        spec.customData = cd
    return pl["counts"]


def main(argv=None) -> int:
    """python3 -m tasks.kit.roundhull [--write] <package dir>...: the counts per package (aggregates); with --write the
    package's isaac/setting.usda is re-written with the Cylinder colliders as convex hulls and task.json
    scene_sha256.isaac updated (what a rebuild with tasks.kit.build gives, without re-running Orb). Idempotent."""
    import argparse
    import hashlib
    import json
    from pathlib import Path

    from pxr import Sdf, Usd

    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("packages", nargs="+")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--aggregate", action="store_true",
                    help="sealed-safe: USD's diagnostics (which name prims and files) and any traceback silenced; one line of "
                         "totals over all packages (packages, changed, errors, the counts summed), no id, path or name")
    a = ap.parse_args(argv)
    out = None
    if a.aggregate:
        import os
        out = os.fdopen(os.dup(1), "w")
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, 1)
        os.dup2(null, 2)
    tot: dict = {"packages": 0, "changed": 0, "errors": 0}
    for d in a.packages:
        d = Path(d)
        tot["packages"] += 1
        try:
            sp, tp = d / "isaac" / "setting.usda", d / "task.json"
            tj = json.loads(tp.read_text())
            layer = Sdf.Layer.FindOrOpen(str(sp))
            st = Usd.Stage.Open(layer)
            counts = apply(st, tj) if a.write else plan(st, tj)["counts"]
            if a.write and (counts.get("converted") or counts.get("reoffset")):
                sp.write_text(layer.ExportToString())
                tj.setdefault("scene_sha256", {})["isaac"] = hashlib.sha256(sp.read_bytes()).hexdigest()
                tp.write_text(json.dumps(tj, indent=1) + "\n")
                tot["changed"] += 1
        except Exception:   # noqa: BLE001 - aggregate mode never prints a path; plain mode re-raises
            if not a.aggregate:
                raise
            tot["errors"] += 1
            continue
        if a.aggregate:
            for k, v in counts.items():
                tot[k] = tot.get(k, 0) + int(v)
        else:
            print(json.dumps(counts))
    if a.aggregate:
        out.write(json.dumps(tot) + "\n")
        out.flush()
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
