#!/usr/bin/env python3
"""offsetlint: a task package's contact / rest offsets against a travel bound (R21). AGGREGATE COUNTS ONLY.

    python3 tools/offsetlint.py <package dir> [--speed-mps 0.68 | --bound-mm 1.42] [--hz 480] [--realism] [--json]

Prints only aggregates: colliders by class (dynamic / static) and type, how many author their contactOffset and how many
take PhysX's automatic one, the effective contact offsets (min / median / max, mm), the rest offsets, and how many
colliders are below the bound. It never prints a prim path, a task id, a name or a file name, so Hegemon can run it on a
sealed package himself (jane-hegemon l12-world/offsetfloor.md, R21).

The bound (R21 (ii), briefs/set-session3.md): a contact offset must catch the fastest approach the collider meets: speed x
1/hz (default 480 Hz, the lineage-12 rate). `--speed-mps` (default 0.68 m/s, the fastest carried-part speed measured in
lineage-11 lanes) or `--bound-mm` directly. A collider's own offset is compared with the bound (its partner may carry as
little as 0.05 mm, R19's value). A collider below the bound is not automatically wrong: where it works through a
clearance (R19) the clearance wins and the pair is speed-limited (audited, exam key deep_contact_audit).

PhysX's automatic contactOffset (unauthored, i.e. -inf), measured on Isaac Sim 6.2 / omni.physx 110.4, GPU, lab
PhysicsScene (jh-l12-offsetfloor offread, every shape type, dynamic and kinematic): 2 % of the shape's smallest full
extent (Cube: the smallest scaled edge; Cylinder / Cone: min(2r, h); Capsule / Sphere: 2r), restOffset 0. A Mesh
collider's automatic value is not modelled here: it is counted as "mesh auto" (read it back on an Isaac box).
Stdlib + pxr (usd-core) only; nothing is written.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

AUTO_FRAC = 0.02          # PhysX automatic contactOffset = 2 % of the smallest full extent (measured)
REALISM = ("realism.usda", "realism3.usda", "realism4.usda", "realism5.usda", "realism6.usda")
DEFORM = ("PhysxDeformableBodyAPI", "PhysxSurfaceDeformableBodyAPI", "OmniPhysicsDeformableBodyAPI", "PhysxAutoDeformableBodyAPI")


def _scale(xc, prim):
    import math

    m = xc.GetLocalToWorldTransform(prim)
    return [math.sqrt(sum(m[r][c] ** 2 for c in range(3))) for r in range(3)]   # row-vector convention: rows = axes


def auto_offset(prim, xc) -> float | None:
    """PhysX's automatic contactOffset (m) of an analytic collider, None for a mesh."""
    from pxr import UsdGeom

    s = _scale(xc, prim)
    t = prim.GetTypeName()
    if t == "Cube":
        size = float(UsdGeom.Cube(prim).GetSizeAttr().Get() or 2.0)
        return AUTO_FRAC * min(size * k for k in s)
    if t in ("Cylinder", "Cone", "Capsule"):
        g = UsdGeom.Cylinder(prim) if t == "Cylinder" else (UsdGeom.Cone(prim) if t == "Cone" else UsdGeom.Capsule(prim))
        r = float(g.GetRadiusAttr().Get() or 1.0)
        h = float(g.GetHeightAttr().Get() or 2.0)
        ax = str(g.GetAxisAttr().Get() or "Z")
        i = "XYZ".index(ax)
        rs = min(s[j] for j in range(3) if j != i)
        if t == "Capsule":
            return AUTO_FRAC * 2.0 * r * rs
        return AUTO_FRAC * min(2.0 * r * rs, h * s[i])
    if t == "Sphere":
        return AUTO_FRAC * 2.0 * float(UsdGeom.Sphere(prim).GetRadiusAttr().Get() or 1.0) * min(s)
    return None


def scan(pkg: Path, realism: bool = False) -> list[dict]:
    from pxr import Usd, UsdGeom, UsdPhysics

    iso = pkg / "isaac"
    layers = [iso / "setting.usda"] + ([iso / n for n in REALISM if (iso / n).exists()] if realism else [])
    st = Usd.Stage.CreateInMemory()
    st.GetRootLayer().subLayerPaths = [str(p.resolve()) for p in reversed(layers)]
    xc = UsdGeom.XformCache()
    rows = []
    for p in st.Traverse():
        if not p.HasAPI(UsdPhysics.CollisionAPI):
            continue
        en = p.GetAttribute("physics:collisionEnabled")
        if en and en.HasAuthoredValue() and en.Get() is False:
            continue
        b, dyn, kin = p, False, False
        while b and b.IsValid():
            if b.HasAPI(UsdPhysics.RigidBodyAPI):
                dyn = True
                k = b.GetAttribute("physics:kinematicEnabled")
                kin = bool(k.Get()) if k and k.HasAuthoredValue() else False
                break
            b = b.GetParent()
        schemas = [str(x) for x in p.GetAppliedSchemas()]
        t = "deformable" if any(x in DEFORM for x in schemas) else p.GetTypeName()
        co = p.GetAttribute("physxCollision:contactOffset")
        ro = p.GetAttribute("physxCollision:restOffset")
        co_a = float(co.Get()) if co and co.HasAuthoredValue() and co.Get() is not None and co.Get() >= 0 else None
        ro_a = float(ro.Get()) if ro and ro.HasAuthoredValue() and ro.Get() is not None and ro.Get() > -1e30 else None
        auto = auto_offset(p, xc) if co_a is None and t not in ("Mesh", "deformable") else None
        rows.append({"cls": ("kinematic" if kin else "dynamic") if dyn else "static", "type": t,
                     "authored": co_a is not None, "co": co_a if co_a is not None else auto, "ro": ro_a if ro_a is not None else 0.0,
                     "ro_authored": ro_a is not None})
    return rows


def _stats(v: list[float]) -> dict:
    if not v:
        return {"n": 0}
    return {"n": len(v), "min_mm": round(min(v) * 1e3, 4), "median_mm": round(statistics.median(v) * 1e3, 4),
            "max_mm": round(max(v) * 1e3, 4)}


def report(rows: list[dict], bound_m: float) -> dict:
    out = {"bound_mm": round(bound_m * 1e3, 4), "colliders": len(rows), "by_class_type": {}, "classes": {}}
    groups = defaultdict(list)
    for r in rows:
        groups[(r["cls"], r["type"])].append(r)
    for (c, t), rs in sorted(groups.items()):
        known = [r["co"] for r in rs if r["co"] is not None]
        out["by_class_type"][f"{c} {t}"] = {
            "n": len(rs), "authored": sum(r["authored"] for r in rs), "auto": sum(not r["authored"] for r in rs),
            "unknown_auto": sum(r["co"] is None for r in rs), "contact_offset": _stats(known),
            "below_bound": sum(1 for x in known if x < bound_m),
            "rest_offset_nonzero": sum(1 for r in rs if r["ro"]), "rest_offset_authored": sum(r["ro_authored"] for r in rs)}
    for c in ("dynamic", "kinematic", "static"):
        rs = [r for r in rows if r["cls"] == c]
        known = [r["co"] for r in rs if r["co"] is not None]
        out["classes"][c] = {"n": len(rs), "contact_offset": _stats(known), "below_bound": sum(1 for x in known if x < bound_m),
                             "authored": sum(r["authored"] for r in rs),
                             "authored_values_mm": dict(sorted(Counter(round(r["co"] * 1e3, 4) for r in rs if r["authored"]).items()))}
    return out


OUT = sys.stdout


def quiet() -> None:
    """Keep only offsetlint's own lines: USD writes composition warnings that name prims and files (an unresolved
    dressing reference) to fd 2 / 1, so both go to /dev/null and offsetlint prints on a saved copy of stdout."""
    global OUT
    import os

    sys.stdout.flush()
    sys.stderr.flush()
    OUT = os.fdopen(os.dup(1), "w")
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    os.dup2(null, 2)


def say(*args) -> None:
    print(*args, file=OUT, flush=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("package", help="a task package dir (holds isaac/setting.usda)")
    ap.add_argument("--speed-mps", type=float, default=0.68, help="fastest approach speed (default: carried part, L11 lanes)")
    ap.add_argument("--bound-mm", type=float, default=None, help="the bound directly (overrides --speed-mps)")
    ap.add_argument("--hz", type=float, default=480.0)
    ap.add_argument("--realism", action="store_true", help="compose the realism layers too (they carry no colliders today)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    pkg = Path(a.package)
    if not (pkg / "isaac" / "setting.usda").exists():
        print("offsetlint: no isaac/setting.usda in the given dir", file=sys.stderr)
        return 2
    bound = (a.bound_mm / 1e3) if a.bound_mm is not None else a.speed_mps / a.hz
    quiet()
    rep = report(scan(pkg, a.realism), bound)
    rep["bound_from"] = f"--bound-mm {a.bound_mm}" if a.bound_mm is not None else f"{a.speed_mps} m/s x 1/{a.hz:g} s"
    if a.json:
        say(json.dumps(rep, indent=1))
        return 0
    say(f"offsetlint: {rep['colliders']} colliders; bound {rep['bound_mm']} mm ({rep['bound_from']})")
    for c, v in rep["classes"].items():
        if v["n"]:
            co = v["contact_offset"]
            say(f"  {c:9s} n {v['n']:5d}  authored {v['authored']:5d}  contactOffset mm min {co.get('min_mm')} median "
                  f"{co.get('median_mm')} max {co.get('max_mm')}  below bound {v['below_bound']}  authored values {v['authored_values_mm']}")
    for k, v in rep["by_class_type"].items():
        co = v["contact_offset"]
        say(f"    {k:22s} n {v['n']:5d} auto {v['auto']:5d} (unknown {v['unknown_auto']}) min {co.get('min_mm')} "
              f"median {co.get('median_mm')} max {co.get('max_mm')} below {v['below_bound']} rest>0 {v['rest_offset_nonzero']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
