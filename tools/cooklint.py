#!/usr/bin/env python3
"""cooklint: does PhysX cook a task package's colliders smaller than authored? AGGREGATE COUNTS ONLY.

    python tools/cooklint.py <package dir> [--lab <lab tree>] [--realism] [--no-physx]

Prints only counts: colliders by type, how many PhysX cooks (convex meshes), how many of those lose more than 1 % of
their authored volume, and the largest loss in %. It never prints a prim path, a task id, a name or a file name, so it
can be run on a sealed package by the one who may open it (lineage-12 cook lint; jane-hegemon l12-world/cookfix.md).

What is exact on Isaac Sim 6.2 (omni.physx 110.4), measured: UsdGeom.Cube / Sphere / Capsule (PhysX primitives) and
UsdGeom.Cylinder / Cone (PhysX custom geometry: rest heights equal h/2 and r to 0.0002 mm; only scene-query rays read a
0.1 mm margin). What is cooked: every Mesh collider (convexHull, convexDecomposition, meshSimplification, none = triangle
mesh, sdf, bounding*). Surface / volume deformables (cloth) are their own collision geometry and are counted apart.
Convex hulls lose volume in cooking (an absolute ~0.7 mm plane tolerance and at most 64 polygons per hull); a hull
authored x100 with a 0.01 scale op (xformOp:*:cookScale) is the fix and is counted as such.

Without Isaac (or with --no-physx) only the counts by type are printed (no PhysX loss). With Isaac (an Isaac box, the
lanes' python) every convexHull / convexDecomposition collider is cooked on a stage holding the lab's PhysicsScene
(--lab, as the kit copies it; else a default GPU scene) and its PhysX volume compared with the authored hull's.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

EXACT = {"Cube": "primitive", "Sphere": "primitive", "Capsule": "primitive", "Cylinder": "custom geometry", "Cone": "custom geometry"}
DEFORM = ("PhysxDeformableBodyAPI", "PhysxSurfaceDeformableBodyAPI", "OmniPhysicsDeformableBodyAPI", "PhysxAutoDeformableBodyAPI")


def _block(text, start):
    open_, close = text[start], {"(": ")", "{": "}"}[text[start]]
    depth = 0
    for i in range(start, len(text)):
        if text[i] == open_:
            depth += 1
        elif text[i] == close:
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise ValueError("unbalanced")


def compose(pkg: Path, realism: bool, scene_txt: str) -> Path:
    iso = pkg / "isaac"
    layers = [iso / "setting.usda"]
    if realism:
        for nm in ("realism.usda", "realism3.usda", "realism4.usda", "realism5.usda", "realism6.usda"):
            if (iso / nm).exists():
                layers.append(iso / nm)
    subl = ",\n        ".join(f"@{p.resolve()}@" for p in reversed(layers))   # strongest first
    txt = ('#usda 1.0\n(\n    defaultPrim = "World"\n    kilogramsPerUnit = 1\n    metersPerUnit = 1\n    subLayers = [\n        '
           + subl + '\n    ]\n    upAxis = "Z"\n)\n\nover "World"\n{\n    ' + scene_txt + '\n}\n')
    out = Path(tempfile.mkdtemp(prefix="cooklint_")) / "stage.usda"
    out.write_text(txt)
    return out


OUT = sys.stdout


def say(*args) -> None:
    print(*args, file=OUT, flush=True)


def quiet() -> None:
    """Keep only cooklint's own lines: USD and Isaac write warnings / errors that name prims and files (a composition
    error, a PhysX parse warning) to fd 1 / 2, so both go to /dev/null and cooklint prints on a saved copy of stdout.
    Isaac's own kit log file (isaacsim kit/logs) is set to fatal-only."""
    global OUT
    sys.stdout.flush()
    sys.stderr.flush()
    OUT = os.fdopen(os.dup(1), "w")
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    os.dup2(null, 2)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("package")
    ap.add_argument("--lab", default="", help="lab tree whose PhysicsScene the kit copies (scenes/stage/physical_ai_lab_stage.usda)")
    ap.add_argument("--realism", action="store_true", help="also compose the package's realism layers (highest dressing level present)")
    ap.add_argument("--no-physx", action="store_true")
    ap.add_argument("--threshold-pct", type=float, default=1.0)
    ap.add_argument("--verbose", action="store_true", help="keep USD / Isaac output (it names prims: never on a sealed package)")
    a = ap.parse_args()
    if not a.verbose:
        quiet()
    try:
        return run(a)
    except Exception as ex:   # noqa: BLE001  (the message may name a prim or a file: only its type is printed)
        say(f"cooklint: failed ({type(ex).__name__}); re-run with --verbose on a non-sealed package to see why")
        return 3


def run(a) -> int:
    pkg = Path(a.package)
    if not (pkg / "isaac" / "setting.usda").exists():
        say("cooklint: no isaac/setting.usda in the package")
        return 2
    scene_txt = 'def PhysicsScene "PhysicsScene"\n    {\n    }'
    if a.lab:
        t = (Path(a.lab) / "scenes/stage/physical_ai_lab_stage.usda").read_text()
        j = t.index('def PhysicsScene "PhysicsScene"')
        scene_txt = t[j:t.index("{", t.index(")", j))] + _block(t, t.index("{", t.index(")", j)))
    stage_file = compose(pkg, a.realism, scene_txt)
    physx = not a.no_physx
    app = None
    if physx:
        try:
            from isaacsim import SimulationApp
            app = SimulationApp({"headless": True, "extra_args": ["--/log/fileLogLevel=fatal", "--/log/outputStreamLevel=fatal"]})
        except Exception:   # noqa: BLE001
            physx = False
    import numpy as np
    from pxr import Usd, UsdGeom, UsdPhysics
    if app is not None:
        import omni.usd
        ctx = omni.usd.get_context()
        ctx.open_stage(str(stage_file))
        for _ in range(20):
            app.update()
        st = ctx.get_stage()
    else:
        st = Usd.Stage.Open(str(stage_file))
    kinds = Counter()
    try:
        unresolved = len(st.GetCompositionErrors())
    except Exception:   # noqa: BLE001
        unresolved = 0

    def body_of(p):
        b = p
        while b and b.IsValid() and not b.IsPseudoRoot():
            if b.HasAPI(UsdPhysics.RigidBodyAPI):
                return b
            b = b.GetParent()
        return None

    cooked = []
    for p in Usd.PrimRange(st.GetPseudoRoot(), Usd.TraverseInstanceProxies()):
        if not p.HasAPI(UsdPhysics.CollisionAPI):
            continue
        tn = p.GetTypeName()
        dyn = "dynamic" if body_of(p) is not None else "static"
        if UsdPhysics.CollisionAPI(p).GetCollisionEnabledAttr().Get() is False:
            kinds[(f"{tn} collision disabled (e.g. dressing: looks only)", dyn)] += 1
            continue
        lo = p.GetMetadata("apiSchemas")
        names = set(p.GetAppliedSchemas()) | (set(lo.GetAddedOrExplicitItems()) | set(lo.prependedItems) | set(lo.appendedItems) if lo else set())
        if any(s in DEFORM for s in names):
            kinds[("deformable (own collision geometry)", dyn)] += 1
            continue
        if tn in EXACT:
            kinds[(f"{tn} ({EXACT[tn]}, exact)", dyn)] += 1
            continue
        if tn == "Mesh":
            apx = p.GetAttribute("physics:approximation").Get() if p.GetAttribute("physics:approximation") else None
            apx = str(apx) if apx else "none (triangle mesh)"
            x100 = any(op.GetOpName().endswith(":cookScale") for op in UsdGeom.Xformable(p).GetOrderedXformOps())
            kinds[(f"Mesh {apx}" + (" x100" if x100 else ""), dyn)] += 1
            cooked.append((p, apx, dyn))
            continue
        kinds[(f"other {tn}", dyn)] += 1
    say("cooklint: colliders", sum(kinds.values()))
    for (k, d), n in sorted(kinds.items()):
        say(f"  {n:6d}  {k}, {d}")
    say("cooklint: cooked by PhysX (mesh colliders):", len(cooked))
    if unresolved:
        say("cooklint: composition errors (e.g. a dressing mirror not linked on this machine):", unresolved)
    if not physx:
        say("cooklint: PhysX loss not measured (no Isaac here, or --no-physx)")
        return 0
    meas = [c for c in cooked if c[1] in ("convexHull", "convexDecomposition")]
    if not meas:
        say(f"cooklint: convex colliders measured: 0; losing > {a.threshold_pct:g} %: 0; max loss %: n/a")
        app.close()
        return 0
    import omni.physx
    from omni.physx import get_physx_property_query_interface
    from omni.physx.bindings._physx import PhysxPropertyQueryMode
    from pxr import PhysicsSchemaTools as PST, Sdf
    from scipy.spatial import ConvexHull
    for sp in [q for q in st.Traverse() if q.IsA(UsdPhysics.Scene)]:
        sp.CreateAttribute("physics:gravityMagnitude", Sdf.ValueTypeNames.Float).Set(0.0)
    xc = UsdGeom.XformCache()
    rows = []
    for p, apx, dyn in meas:
        if dyn == "static":
            q = p
            if q.IsInstanceProxy():
                r_ = q
                while r_ and not r_.IsInstance():
                    r_ = r_.GetParent()
                r_.SetInstanceable(False)
                q = st.GetPrimAtPath(p.GetPath())
            UsdPhysics.RigidBodyAPI.Apply(q).CreateKinematicEnabledAttr().Set(True)
            qb = q.GetPath()
        else:
            qb = body_of(p).GetPath()
        q = st.GetPrimAtPath(p.GetPath())
        raw = np.array(q.GetAttribute("points").Get() or [], float)
        if len(raw) < 4:
            continue
        M = np.array(xc.GetLocalToWorldTransform(q), float).T
        try:
            auth = float(ConvexHull((M[:3, :3] @ raw.T).T).volume)
        except Exception:   # noqa: BLE001
            continue
        rows.append([str(q.GetPath()), str(qb), apx, auth, None])
    for _ in range(5):
        app.update()
    simi = omni.physx.get_physx_simulation_interface()
    simi.attach_stage(ctx.get_stage_id())
    simi.simulate(1.0 / 480.0, 0.0)
    simi.fetch_results()
    vols = {}
    for qb in sorted({r[1] for r in rows}):
        def col_fn(ci):
            k = str(PST.intToSdfPath(ci.path_id))
            vols[k] = vols.get(k, 0.0) + float(ci.volume)
        get_physx_property_query_interface().query_prim(
            stage_id=ctx.get_stage_id(), prim_id=PST.sdfPathToInt(Sdf.Path(qb)),
            query_mode=PhysxPropertyQueryMode.QUERY_RIGID_BODY_WITH_COLLIDERS, collider_fn=col_fn, timeout_ms=60000)
    for r in rows:
        v = vols.get(r[0])
        r[4] = None if v is None else 100.0 * (v - r[3]) / r[3]
    for apx in ("convexHull", "convexDecomposition"):
        L = [r[4] for r in rows if r[2] == apx and r[4] is not None]
        if not L:
            continue
        lose = sum(1 for x in L if x < -a.threshold_pct)
        note = "" if apx == "convexHull" else " (decomposition vs the authored mesh's hull: an approximation by design)"
        say(f"cooklint: {apx} measured: {len(L)}; losing > {a.threshold_pct:g} %: {lose}; max loss %: {max(0.0, -min(L)):.2f}{note}")
    say("cooklint: not reported by PhysX:", sum(1 for r in rows if r[4] is None))
    app.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
