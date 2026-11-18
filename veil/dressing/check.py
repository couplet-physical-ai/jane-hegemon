"""Prove a dressing layer is visual-only on the composed stage (D48): compose an episode stage with and without the
layer and compare every prim.

    python -m veil.dressing.check --lab /data/jane-hegemon/lab/cb81121 --layer p4a-xxxxxxxx [--stage robots/stages/lab_boat_fill.usda] [--out f.json]

Needs pxr. The verdict is `ok` only when all of these hold:

1. Every prim of the plain stage exists in the dressed one with the same type, the same applied schemas and the same
   value for every attribute and relationship, except the render material binding (`material:binding`, no purpose)
   and render-material shader inputs/outputs. That covers every physics schema and attribute (rigid bodies, masses,
   colliders and their geometry, joints, drives, physics materials, the PhysX scene), every transform, every light and
   every camera.
2. A `material:binding` differs only on prims with no collider anywhere under them.
3. Every collider's bound physics material (ComputeBoundMaterial, purpose physics) is the same.
4. Every prim the layer adds is under /World/Dressing, and none has a physics schema, a physics attribute or a light
   or camera type.
5. Every collider's world transform is the same.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

RENDER_ONLY_PREFIXES = ("inputs:", "outputs:", "info:")
PHYS_TOKENS = ("physics", "physx")


def _val(v) -> str:
    return hashlib.sha256(repr(v).encode()).hexdigest()[:16]


def signature(st) -> dict:
    """{path: {"type", "schemas", "props": {name: value-hash}, "binding": target, "collider_below": bool}}"""
    from pxr import Usd, UsdPhysics

    out = {}
    coll_paths = set()
    for p in st.Traverse():
        if p.HasAPI(UsdPhysics.CollisionAPI):
            coll_paths.add(p.GetPath())
    anc = set()
    for c in coll_paths:
        q = c
        while not q.isEmpty:
            anc.add(q)
            q = q.GetParentPath()
    for p in Usd.PrimRange.Stage(st, Usd.TraverseInstanceProxies(Usd.PrimAllPrimsPredicate)):
        props = {}
        for a in p.GetAttributes():
            n = a.GetName()
            if n.startswith(RENDER_ONLY_PREFIXES):
                continue
            props[n] = _val(a.Get()) if a.HasValue() else "-"
        binding = None
        for r in p.GetRelationships():
            n = r.GetName()
            t = [str(x) for x in r.GetTargets()]
            if n == "material:binding":
                binding = t
                continue
            if n.startswith(RENDER_ONLY_PREFIXES):
                continue
            props["rel:" + n] = _val(t)
        out[str(p.GetPath())] = {"type": str(p.GetTypeName()), "schemas": list(p.GetAppliedSchemas()), "props": props,
                                 "binding": binding, "collider_below": p.GetPath() in anc,
                                 "collider": p.GetPath() in coll_paths}
    return out


def physics_materials(st) -> dict:
    from pxr import UsdPhysics, UsdShade

    out = {}
    for p in st.Traverse():
        if p.HasAPI(UsdPhysics.CollisionAPI):
            m, _ = UsdShade.MaterialBindingAPI(p).ComputeBoundMaterial("physics")
            out[str(p.GetPath())] = str(m.GetPath()) if m else None
    return out


def collider_xforms(st) -> dict:
    from pxr import UsdGeom, UsdPhysics

    cache = UsdGeom.XformCache(0)
    out = {}
    for p in st.Traverse():
        if p.HasAPI(UsdPhysics.CollisionAPI):
            m = cache.GetLocalToWorldTransform(p)
            out[str(p.GetPath())] = [round(float(v), 9) for row in m for v in row]
    return out


def compare(plain_path: str, dressed_path: str) -> dict:
    from pxr import Usd

    a = Usd.Stage.Open(plain_path)
    b = Usd.Stage.Open(dressed_path)
    sa, sb = signature(a), signature(b)
    problems = []
    missing = sorted(set(sa) - set(sb))
    if missing:
        problems.append({"missing_prims": missing[:20], "n": len(missing)})
    changed, rebound = [], []
    for path, x in sa.items():
        y = sb.get(path)
        if y is None:
            continue
        if (x["type"], x["schemas"], x["props"]) != (y["type"], y["schemas"], y["props"]):
            diff = sorted(k for k in set(x["props"]) | set(y["props"]) if x["props"].get(k) != y["props"].get(k))
            changed.append({"prim": path, "type": [x["type"], y["type"]], "schemas_same": x["schemas"] == y["schemas"],
                            "props": diff[:12]})
        if x["binding"] != y["binding"]:
            rebound.append(path)
            if x["collider_below"] or x["collider"]:
                problems.append({"rebound_collider": path})
    if changed:
        problems.append({"changed_prims": changed[:20], "n": len(changed)})
    added = sorted(set(sb) - set(sa))
    bad_added = []
    for path in added:
        y = sb[path]
        phys = [s for s in y["schemas"] if any(t in s.lower() for t in PHYS_TOKENS)]
        attrs = [k for k in y["props"] if any(k.lower().startswith(t) or k.lower().startswith("rel:" + t) for t in PHYS_TOKENS)]
        if not path.startswith("/World/Dressing") or phys or attrs or "Light" in y["type"] or y["type"] == "Camera" \
                or y["type"].startswith("Physics"):
            bad_added.append({"prim": path, "type": y["type"], "schemas": phys, "attrs": attrs[:6]})
    if bad_added:
        problems.append({"bad_added": bad_added[:20], "n": len(bad_added)})
    pa, pb = physics_materials(a), physics_materials(b)
    if pa != pb:
        problems.append({"physics_material_changed": sorted(k for k in pa if pa.get(k) != pb.get(k))[:20]})
    xa, xb = collider_xforms(a), collider_xforms(b)
    if xa != xb:
        problems.append({"collider_xform_changed": sorted(k for k in xa if xa.get(k) != xb.get(k))[:20]})
    n_coll = len(pa)
    n_phys = sum(1 for x in sa.values() if any(any(t in s.lower() for t in PHYS_TOKENS) for s in x["schemas"])
                 or any(k.lower().startswith(PHYS_TOKENS) for k in x["props"]))
    return {"ok": not problems, "plain_prims": len(sa), "dressed_prims": len(sb), "added_prims": len(added),
            "rebound_visuals": len(rebound), "colliders": n_coll, "physics_prims": n_phys,
            "physics_prims_identical": not changed and not missing, "problems": problems,
            "plain": plain_path, "dressed": dressed_path}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", required=True)
    ap.add_argument("--layer", required=True)
    ap.add_argument("--stage", default="robots/stages/lab_boat_fill.usda")
    ap.add_argument("--out", default=None)
    ap.add_argument("--tmp", default="/tmp/jh-dressing-check")
    a = ap.parse_args(argv)
    from veil import dressing as VD

    lab = Path(a.lab)
    plain = Path(a.stage) if Path(a.stage).is_absolute() else lab / a.stage
    dressed = VD.wrap(plain, a.layer, Path(a.tmp), repo=lab)
    rep = compare(str(plain), str(dressed))
    rep["layer"] = a.layer
    txt = json.dumps(rep, indent=1)
    if a.out:
        Path(a.out).write_text(txt + "\n")
    print(txt if not rep["ok"] else json.dumps({k: v for k, v in rep.items() if k != "problems"}))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
