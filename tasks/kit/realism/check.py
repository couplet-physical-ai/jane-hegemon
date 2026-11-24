"""Prove a task's level-2 realism layer is visual only (D55), on the composed episode stages, the D48 way.

    python3 -m tasks.kit.realism.check <TID> [<TID> ...] [--lab /data/jane-hegemon/lab/cb81121] [--out f.json]

For each task, one episode stage per condition (seed offset +16, the D41 smoke block) is written at dressing level 1
and at level 2 (tasks.kit.stage, the same writer the boxes use), and compared with veil.dressing.check.compare:
every prim of the level-1 stage exists at level 2 with the same type, schemas and values (physics, colliders, joints,
transforms, lights, cameras), render bindings change only on prims with no collider, physics materials and collider
transforms are identical, and every added prim is under /World/Dressing with no physics, light or camera. On top, the
kit's own rules (tasks.kit.realism):
- keep-out: no added prim's box comes within KEEP_R of the bench below KEEP_Z, or inside a task prop's / hero line
  of sight's box;
- no prop touched: nothing under /World/Props differs at all (bindings included);
- the light rig is identical (every UsdLux light's attributes, by the compare above, plus their count).
At dressing level 3 (D66, tasks.kit.realism.level3) the level-3 stage (under the task's own level-3 key) is compared
with level 1 the same way, and the compare's findings are narrowed to what level 3 may do and nothing else:
- a changed prim is allowed only when it is a Mesh with no collider at or below it and every changed attribute is
  render geometry (points, normals, face lists, texture coordinates, extent, the subset family type);
- an added prim outside /World/Dressing is allowed only when it is a GeomSubset (no physics schema or attribute)
  under such a mesh;
- task items: nothing under /World/Props differs at all (as at level 2);
- the labels under /World/Dressing/Labels3 are exempt from the reach keep-out only because they are flat (thinner
  than 3 mm), on a face (within 1 mm of a setting visual's box), and outside every work region and task item.
At dressing level 4 (tasks.kit.realism.level4) the level-4 stage (under the task's level-4 key) is compared with level
1 the same way as level 3 (narrow3), and on top:
- task items: under /World/Props only collider-free meshes may differ, and only in render geometry and the render
  material binding; every rigid body, mass, collider and transform is identical (props4);
- lights: the same lights; a DomeLight may change only its texture, intensity, colour and colour temperature, and
  every other light only `inputs:exposure` and `inputs:color` (the episode's fixture variation) (lights4);
- the episode root's renderSettings add only keys veil.lighting allows, and none the lab root already sets;
- fit (fit4): every carton mesh lies centred in the box it replaced (the item's body box, a stock box), each axis
  within max(5 mm, 5 %), Z up (its top face's points at its top), never outside a task item's collider;
- neighbours: no two stock cartons within 3 cm of each other have the same geometry and material.
At dressing level 5 (D79, tasks.kit.realism.level5) the level-5 stage is compared with level 1 as at level 4 (level 5
contains level 4), and on top:
- a collider-free mesh may also change its visibility (the replaced visuals, level 3's labels on them), and render-only
  `l5_*` prims (Xform, Mesh, Material, Shader; no physics schema or attribute) may be added beside a replaced visual
  under /World/Setting or /World/Props (narrow3, props4 at level 5);
- fit (fit5): every placed mesh lies centred in the box of the visual it replaced, in that visual's own frame, each axis
  within max(5 mm, 5 %), the replaced visual invisible, never outside a task item's collider; no two placed meshes within
  3 cm of each other with the same prototype and turn.
At dressing level 6 (D87, tasks.kit.realism.level6) the level-6 stage is compared with level 1 as at level 5, with
render-only `l6_*` prims allowed under a task item where level 5 allows `l5_*` ones, and on top:
- fit (fit6): every hero prop lies centred in the box of the body visual it replaced, in that visual's own frame, each
  axis within max(5 mm, 5 %) over all its meshes, inside the item's collider, and every collider-free visual of the
  item (body, print, bands, labels) is invisible.
Exit 0 only when every task is ok. Needs pxr (re-executes under ORB_PYTHON like the builder).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from . import KEEP_R, KEEP_Z, ORB_PYTHON, ROOT
from .build import BASE_R


def keepout(stage_path: str, task: dict, skip: str | None = None) -> dict:
    """Added prims vs the reach cylinder and the task props' boxes (world boxes, render purpose)."""
    from pxr import Usd, UsdGeom

    st = Usd.Stage.Open(stage_path)
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render, UsdGeom.Tokens.guide])
    props = []
    for p in st.GetPrimAtPath("/World/Props").GetChildren():
        r = cache.ComputeWorldBound(p).ComputeAlignedRange()
        if not r.IsEmpty():
            props.append((str(p.GetPath()), list(r.GetMin()), list(r.GetMax())))
    bad, n = [], 0
    # low items (iteration 2): tops under the work surfaces - 0.25 m are below the arms' workspace (the work surfaces'
    # height = the lowest prop's bottom, as tasks.kit.realism.station.work_z); they only keep clear of the robot's base
    floor_z = (min(a[2] for _, a, _ in props) if props else 0.75) - 0.25
    dr = st.GetPrimAtPath("/World/Dressing")
    for q in (Usd.PrimRange(dr) if dr else []):
        if not q.IsA(UsdGeom.Gprim) or (skip and str(q.GetPath()).startswith(skip)):
            continue
        n += 1
        r = cache.ComputeWorldBound(q).ComputeAlignedRange()
        if r.IsEmpty():
            continue
        lo, hi = list(r.GetMin()), list(r.GetMax())
        if lo[2] < KEEP_Z:
            nx = 0.0 if lo[0] <= 0 <= hi[0] else min(abs(lo[0]), abs(hi[0]))
            ny = 0.0 if lo[1] <= 0 <= hi[1] else min(abs(lo[1]), abs(hi[1]))
            r = BASE_R if hi[2] <= floor_z + 1e-6 else KEEP_R
            if (nx * nx + ny * ny) ** 0.5 < r - 1e-6 and hi[2] > 0.01:     # floor sheet and tape lie under everything
                bad.append({"prim": str(q.GetPath()), "why": "reach", "lo": [round(v, 3) for v in lo], "hi": [round(v, 3) for v in hi]})
                continue
        for path, a, b in props:
            if all(lo[i] < b[i] and hi[i] > a[i] for i in range(3)) and hi[2] > 0.01:
                bad.append({"prim": str(q.GetPath()), "why": f"overlaps {path}"})
                break
    return {"added_gprims": n, "violations": bad[:20], "n_violations": len(bad)}


def props_identical(a_path: str, b_path: str) -> list[str]:
    """Every prim under /World/Props: same prims, same authored values (bindings included)."""
    from pxr import Usd

    a, b = Usd.Stage.Open(a_path), Usd.Stage.Open(b_path)
    diff = []

    def sig(st):
        out = {}
        for q in Usd.PrimRange(st.GetPrimAtPath("/World/Props")):
            props = {}
            for pr in q.GetProperties():
                if hasattr(pr, "GetTargets"):
                    props[pr.GetName()] = [str(t) for t in pr.GetTargets()]
                else:
                    props[pr.GetName()] = repr(pr.Get())
            out[str(q.GetPath())] = (q.GetTypeName(), props)
        return out

    sa, sb = sig(a), sig(b)
    for k in sorted(set(sa) | set(sb)):
        if sa.get(k) != sb.get(k):
            diff.append(k)
    return diff


def lights_same(a_path: str, b_path: str) -> bool:
    from pxr import Usd, UsdLux

    def ls(p):
        st = Usd.Stage.Open(p)
        return sorted((str(q.GetPath()), tuple(sorted((a.GetName(), repr(a.Get())) for a in q.GetAttributes())))
                      for q in st.Traverse() if q.HasAPI(UsdLux.LightAPI) or "Light" in q.GetTypeName())

    return ls(a_path) == ls(b_path)


L3_GEOM = ("points", "normals", "faceVertexCounts", "faceVertexIndices", "primvars:st", "primvars:st:indices", "extent",
           "subsetFamily:materialBind:familyType")
LABELS3 = "/World/Dressing/Labels3"


L5_ADDED_TYPES = ("Xform", "Mesh", "Material", "Shader", "GeomSubset", "Scope")


def _l5_added(path: str) -> bool:
    """A level-5 prim (D79): at or under an `l5_*` prim beside a replaced visual of the setting or a task item."""
    return (path.startswith("/World/Setting/") or path.startswith("/World/Props/")) and "/l5_" in path


def _l6_added(path: str) -> bool:
    """A level-6 prim (D87): at or under an `l6_*` prim beside a task item's replaced body."""
    return path.startswith("/World/Props/") and "/l6_" in path


def _added_ok(path: str, lvl: int) -> bool:
    """A render-only prim the level may add beside a replaced visual (levels 5 and 6)."""
    return (lvl >= 5 and _l5_added(path)) or (lvl >= 6 and _l6_added(path))


def narrow3(cmp: dict, plain_path: str, dressed_path: str, lvl: int = 3) -> dict:
    """The D48 compare's problems minus what level 3 may do (module doc). -> the compare with `problems` narrowed and
    `allowed3` counts."""
    from pxr import Usd
    from veil.dressing.check import PHYS_TOKENS, signature

    b = Usd.Stage.Open(dressed_path)
    sb = signature(b)
    ok_mesh = {p for p, y in sb.items() if y["type"] == "Mesh" and not y["collider"] and not y["collider_below"]}
    a = Usd.Stage.Open(plain_path)
    sa = signature(a)
    probs, n_geom, n_sub = [], 0, 0
    for pr in cmp["problems"]:
        if "changed_prims" in pr:
            rest = []
            for ch in [c for c in _all_changed(sa, sb)]:
                geom = L3_GEOM + (("visibility",) if lvl >= 5 else ())
                if ch["prim"] in ok_mesh and ch["schemas_same"] and ch["type"][0] == ch["type"][1] \
                        and all(k in geom for k in ch["props"]):
                    n_geom += 1
                    continue
                rest.append(ch)
            if rest:
                probs.append({"changed_prims": rest[:20], "n": len(rest)})
        elif "bad_added" in pr:
            rest = []
            for path in sorted(set(sb) - set(sa)):
                y = sb[path]
                phys = [s for s in y["schemas"] if any(t in s.lower() for t in PHYS_TOKENS)]
                attrs = [k for k in y["props"] if any(k.lower().startswith(t) or k.lower().startswith("rel:" + t) for t in PHYS_TOKENS)]
                bad = (not (path.startswith("/World/Dressing") or _added_ok(path, lvl))
                       or phys or attrs or "Light" in y["type"] or y["type"] == "Camera" or y["type"].startswith("Physics")
                       or (_added_ok(path, lvl) and y["type"] not in L5_ADDED_TYPES))
                if not bad:
                    continue
                if y["type"] == "GeomSubset" and not phys and not attrs and path.rsplit("/", 1)[0] in ok_mesh:
                    n_sub += 1
                    continue
                rest.append({"prim": path, "type": y["type"]})
            if rest:
                probs.append({"bad_added": rest[:20], "n": len(rest)})
        else:
            probs.append(pr)
    same = not any("changed_prims" in p or "missing_prims" in p for p in probs)
    return {**cmp, "ok": not probs, "problems": probs, "physics_prims_identical": same,
            "allowed3": {"render_geometry_prims": n_geom, "geom_subsets": n_sub}}


def _all_changed(sa: dict, sb: dict) -> list:
    out = []
    for path, x in sa.items():
        y = sb.get(path)
        if y is None:
            continue
        if (x["type"], x["schemas"], x["props"]) != (y["type"], y["schemas"], y["props"]):
            diff = sorted(k for k in set(x["props"]) | set(y["props"]) if x["props"].get(k) != y["props"].get(k))
            out.append({"prim": path, "type": [x["type"], y["type"]], "schemas_same": x["schemas"] == y["schemas"],
                        "props": diff})
    return out


def labels3(stage_path: str, task: dict) -> dict:
    """Level 3's labels: each one flat on a face of a setting visual mesh's box (its points' box in its own frame: all
    four corners within -0.5..+1.5 mm of the face's plane and inside the face), outside every work region (tasks.kit.realism.level3.regions) and every task
    item's box."""
    import numpy as np
    from pxr import Usd, UsdGeom, UsdPhysics

    from .level3 import _xf_scale, regions

    st = Usd.Stage.Open(stage_path)
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    xc = UsdGeom.XformCache(Usd.TimeCode.Default())
    lab = st.GetPrimAtPath(LABELS3)
    if not lab:
        return {"labels": 0, "violations": [], "n_violations": 0}
    boxes = []
    for q in Usd.PrimRange(st.GetPrimAtPath("/World/Setting")):
        if q.GetTypeName() != "Mesh" or q.HasAPI(UsdPhysics.CollisionAPI):
            continue
        pts = UsdGeom.Mesh(q).GetPointsAttr().Get()
        if not pts:
            continue
        pts = np.asarray(pts, float)
        lo, hi = pts.min(0), pts.max(0)
        if (hi - lo <= 0).any():
            continue
        M = np.asarray(xc.GetLocalToWorldTransform(q), float)
        boxes.append((np.linalg.inv(M), (lo + hi) / 2, (hi - lo) / 2, np.asarray(_xf_scale(q), float)))
    props = []
    for p in st.GetPrimAtPath("/World/Props").GetChildren():
        r = cache.ComputeWorldBound(p).ComputeAlignedRange()
        if not r.IsEmpty():
            props.append((list(r.GetMin()), list(r.GetMax())))
    regs = regions(task)

    def on_face(P):
        H = np.c_[P, np.ones(len(P))]
        for Minv, c, h, s in boxes:
            L = (H @ Minv)[:, :3] - c
            for a in range(3):
                for sg in (1.0, -1.0):
                    d = (sg * L[:, a] - h[a]) * s[a]
                    if not ((d >= -0.0005) & (d <= 0.0015)).all():
                        continue
                    o = [k for k in range(3) if k != a]
                    if all((np.abs(L[:, k]) <= h[k] * 1.001).all() for k in o):
                        return True
        return False

    bad, n = [], 0
    for q in lab.GetChildren():
        if q.GetTypeName() != "Mesh":
            continue
        n += 1
        P = np.asarray(UsdGeom.Mesh(q).GetPointsAttr().Get(), float)
        lo, hi = P.min(0).tolist(), P.max(0).tolist()
        why = None
        if not on_face(P):
            why = "not flat on a setting face"
        elif any(all(lo[i] < b[i] and hi[i] > a[i] for i in range(3)) for a, b in regs + props):
            why = "in a work region or on a task item"
        if why:
            bad.append({"prim": str(q.GetPath()), "why": why})
    return {"labels": n, "violations": bad[:20], "n_violations": len(bad)}


def props4(a_path: str, b_path: str, lvl: int = 4) -> list[str]:
    """Level 4: prims under /World/Props that differ in anything but a collider-free mesh's render geometry and
    binding (empty = ok). Level 5 (D79) also: a collider-free mesh's visibility, and render-only `l5_*` prims added
    beside it (no physics schema or attribute)."""
    from pxr import Usd, UsdPhysics

    from veil.dressing.check import PHYS_TOKENS

    allowed = set(L3_GEOM) | {"primvars:st:indices"} | ({"visibility"} if lvl >= 5 else set())

    def sig(st):
        out = {}
        for p in Usd.PrimRange(st.GetPrimAtPath("/World/Props")):
            free = p.GetTypeName() == "Mesh" and not any(q.HasAPI(UsdPhysics.CollisionAPI) for q in Usd.PrimRange(p))
            props = {}
            for a in p.GetAttributes():
                if free and (a.GetName() in allowed or a.GetName().startswith("normals")):
                    continue
                props[a.GetName()] = repr(a.Get())
            for r in p.GetRelationships():
                if free and r.GetName() == "material:binding":
                    continue
                props["rel:" + r.GetName()] = repr([str(x) for x in r.GetTargets()])
            if _added_ok(str(p.GetPath()), lvl):
                phys = [s for s in p.GetAppliedSchemas() if any(t in s.lower() for t in PHYS_TOKENS)]
                attrs = [a.GetName() for a in p.GetAttributes() if any(a.GetName().lower().startswith(t) for t in PHYS_TOKENS)]
                if not phys and not attrs and p.GetTypeName() in L5_ADDED_TYPES:
                    continue
            out[str(p.GetPath())] = (p.GetTypeName(), tuple(p.GetAppliedSchemas()), tuple(sorted(props.items())))
        return out

    a, b = sig(Usd.Stage.Open(a_path)), sig(Usd.Stage.Open(b_path))
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def fit5(plain_path: str, dressed_path: str) -> dict:
    """Level 5 (D79): every placed mesh against the visual it replaced, in that visual's own frame: centred, each axis
    within max(5 mm, 5 %) of its box (sizes in metres), Z up (the frame's own Z), the replaced visual invisible, inside a
    task item's collider; no two placed meshes within 3 cm of each other with the same prototype and turn."""
    import numpy as np
    from pxr import Usd, UsdGeom, UsdPhysics

    from .level5 import FIT_TOL_FRAC, FIT_TOL_M, NEIGHBOUR_GAP

    a, b = Usd.Stage.Open(plain_path), Usd.Stage.Open(dressed_path)
    xa, xb = UsdGeom.XformCache(), UsdGeom.XformCache()
    bad, rows, placed = [], [], []
    for q in b.Traverse():
        cd = q.GetCustomDataByKey("exowatt:kit5")
        if not cd or not _l5_added(str(q.GetPath())):
            continue
        v0 = a.GetPrimAtPath(q.GetParent().GetPath().AppendChild(cd["replaces"]))
        v1 = b.GetPrimAtPath(q.GetParent().GetPath().AppendChild(cd["replaces"]))
        g = b.GetPrimAtPath(q.GetPath().AppendChild("geom"))
        why = []
        if not v0 or not g:
            bad.append({"prim": str(q.GetPath()), "why": "no replaced visual or no mesh"})
            continue
        if UsdGeom.Imageable(v1).ComputeVisibility() != UsdGeom.Tokens.invisible:
            why.append("replaced visual still visible")
        P0 = np.asarray(v0.GetAttribute("points").Get(), float)
        lo0, hi0 = P0.min(0), P0.max(0)
        Mv = np.asarray(xa.GetLocalToWorldTransform(v0), float)
        sv = np.linalg.norm(Mv[:3, :3], axis=1)
        P = np.asarray(g.GetAttribute("points").Get(), float)
        Mg = np.asarray(xb.GetLocalToWorldTransform(g), float)
        W = np.c_[P, np.ones(len(P))] @ Mg
        L = (W @ np.linalg.inv(Mv))[:, :3]
        lo, hi = L.min(0), L.max(0)
        size, size0 = (hi - lo) * sv, (hi0 - lo0) * sv
        tol = np.maximum(FIT_TOL_M, FIT_TOL_FRAC * size0)
        if (np.abs(size - size0) > tol).any():
            why.append(f"size {np.round(size, 4).tolist()} vs {np.round(size0, 4).tolist()}")
        if (np.abs(((lo + hi) / 2 - (lo0 + hi0) / 2) * sv) > tol / 2).any():
            why.append("not centred")
        par = q.GetParent()
        if str(par.GetPath()).startswith("/World/Props/"):
            for c in par.GetChildren():
                if not c.HasAPI(UsdPhysics.CollisionAPI):
                    continue
                Mc = np.asarray(xb.GetLocalToWorldTransform(c), float)
                Lc = (W @ np.linalg.inv(Mc))[:, :3]
                if (np.abs(Lc) > 0.5 + 1e-3).any():
                    why.append("outside the item's collider")
        wlo, whi = W[:, :3].min(0), W[:, :3].max(0)
        placed.append((str(q.GetPath()), wlo, whi, (cd["model"], int(cd["turn"]))))
        rows.append({"prim": str(q.GetPath()), "model": cd["model"], "size": np.round(size, 4).tolist(),
                     "box": np.round(size0, 4).tolist()})
        if why:
            bad.append({"prim": str(q.GetPath()), "why": why})
    same, pairs = [], 0
    for i in range(len(placed)):
        for j in range(i + 1, len(placed)):
            if (np.maximum(placed[i][1], placed[j][1]) - np.minimum(placed[i][2], placed[j][2]) <= NEIGHBOUR_GAP).all():
                pairs += 1
                if placed[i][3] == placed[j][3]:
                    same.append([placed[i][0], placed[j][0]])
    if same:
        bad.append({"identical_neighbours": same[:10], "n": len(same)})
    return {"meshes": len(rows), "neighbour_pairs": pairs, "violations": bad[:20], "n_violations": len(bad),
            "rows": rows[:8]}


def fit6(plain_path: str, dressed_path: str) -> dict:
    """Level 6 (D87): every hero prop against the body visual it replaced, in that visual's own frame: centred, each axis
    within max(5 mm, 5 %) of its box over all the prop's meshes, inside the item's collider; the body and every other
    collider-free visual of the item invisible."""
    import numpy as np
    from pxr import Usd, UsdGeom, UsdPhysics

    from .level6 import CD_KEY, FIT_TOL_FRAC, FIT_TOL_M

    a, b = Usd.Stage.Open(plain_path), Usd.Stage.Open(dressed_path)
    xa, xb = UsdGeom.XformCache(), UsdGeom.XformCache()
    bad, rows = [], []
    for q in b.Traverse():
        cd = q.GetCustomDataByKey(CD_KEY)
        if not cd or not _l6_added(str(q.GetPath())):
            continue
        par = q.GetParent()
        v0 = a.GetPrimAtPath(par.GetPath().AppendChild(cd["replaces"]))
        meshes = [g for g in Usd.PrimRange(q) if g.GetTypeName() == "Mesh"]
        if not v0 or not meshes:
            bad.append({"prim": str(q.GetPath()), "why": "no replaced visual or no mesh"})
            continue
        why = []
        for v in par.GetChildren():
            if v.GetTypeName() == "Mesh" and not v.HasAPI(UsdPhysics.CollisionAPI) \
                    and UsdGeom.Imageable(v).ComputeVisibility() != UsdGeom.Tokens.invisible:
                why.append(f"item visual {v.GetName()} still visible")
        P0 = np.asarray(v0.GetAttribute("points").Get(), float)
        lo0, hi0 = P0.min(0), P0.max(0)
        Mv = np.asarray(xa.GetLocalToWorldTransform(v0), float)
        sv = np.linalg.norm(Mv[:3, :3], axis=1)
        W = np.vstack([np.c_[np.asarray(g.GetAttribute("points").Get(), float), np.ones(len(g.GetAttribute("points").Get()))]
                       @ np.asarray(xb.GetLocalToWorldTransform(g), float) for g in meshes])
        L = (W @ np.linalg.inv(Mv))[:, :3]
        lo, hi = L.min(0), L.max(0)
        size, size0 = (hi - lo) * sv, (hi0 - lo0) * sv
        tol = np.maximum(FIT_TOL_M, FIT_TOL_FRAC * size0)
        if (np.abs(size - size0) > tol).any():
            why.append(f"size {np.round(size, 4).tolist()} vs {np.round(size0, 4).tolist()}")
        if (np.abs(((lo + hi) / 2 - (lo0 + hi0) / 2) * sv) > tol / 2).any():
            why.append("not centred")
        cols = [c for c in par.GetChildren() if c.HasAPI(UsdPhysics.CollisionAPI)]
        if not cols:
            why.append("no collider on the item")
        for c in cols:
            Mc = np.asarray(xb.GetLocalToWorldTransform(c), float)
            if (np.abs((W @ np.linalg.inv(Mc))[:, :3]) > 0.5 + 1e-3).any():
                why.append("outside the item's collider")
        rows.append({"prim": str(q.GetPath()), "model": cd["model"], "turn": cd["turn"], "meshes": len(meshes),
                     "size": np.round(size, 4).tolist(), "box": np.round(size0, 4).tolist()})
        if why:
            bad.append({"prim": str(q.GetPath()), "why": why})
    if not rows:
        bad.append({"why": "no level-6 hero on the stage"})
    return {"heroes": len(rows), "violations": bad[:20], "n_violations": len(bad), "rows": rows[:8]}


L4_DOME = {"inputs:texture:file", "inputs:texture:format", "inputs:intensity", "inputs:color", "inputs:colorTemperature",
           "inputs:enableColorTemperature"}
L4_LIGHT = {"inputs:exposure", "inputs:color"}


def lights4(a_path: str, b_path: str) -> list[dict]:
    """Level 4's light rule (module doc) -> violations."""
    from pxr import Usd, UsdLux

    def ls(p):
        st = Usd.Stage.Open(p)
        return {str(q.GetPath()): (q.GetTypeName(), {a.GetName(): repr(a.Get()) for a in q.GetAttributes() if a.HasValue()})
                for q in st.Traverse() if q.HasAPI(UsdLux.LightAPI) or "Light" in q.GetTypeName()}

    a, b = ls(a_path), ls(b_path)
    bad = []
    if set(a) != set(b):
        bad.append({"lights_added_or_removed": sorted(set(a) ^ set(b))})
    for k in sorted(set(a) & set(b)):
        (ta, xa), (tb, xb) = a[k], b[k]
        if ta != tb:
            bad.append({"light": k, "type": [ta, tb]})
            continue
        diff = {n for n in set(xa) | set(xb) if xa.get(n) != xb.get(n)}
        ok = L4_DOME if ta == "DomeLight" else L4_LIGHT
        if diff - ok:
            bad.append({"light": k, "changed": sorted(diff - ok)})
    return bad


def render4(stage_path: str, lab: Path) -> list[str]:
    """Level 4's root renderSettings: keys the lab root does not set, all allowed by veil.lighting."""
    from pxr import Sdf

    from veil.lighting import render_key_ok

    from ..stage import LAB_STAGE

    have = dict(Sdf.Layer.FindOrOpen(str(stage_path)).customLayerData.get("renderSettings", {}))
    lab_rs = dict(Sdf.Layer.FindOrOpen(str(Path(lab) / LAB_STAGE)).customLayerData.get("renderSettings", {}))
    bad = [k for k in have if k not in lab_rs and not render_key_ok(k)]
    bad += [k for k in lab_rs if repr(have.get(k)) != repr(lab_rs[k])]
    return bad


def fit4(plain_path: str, dressed_path: str) -> dict:
    """Every carton mesh of level 4 against the box it replaced (module doc): -> {"cartons", "violations", ...}."""
    import numpy as np
    from pxr import Usd, UsdPhysics

    from .level4 import FIT_TOL_FRAC, FIT_TOL_M, LOOKS4, NEIGHBOUR_GAP

    a, b = Usd.Stage.Open(plain_path), Usd.Stage.Open(dressed_path)
    bad, rows = [], []
    stock = []
    for q in b.Traverse():
        if q.GetTypeName() != "Mesh":
            continue
        rel = q.GetRelationship("material:binding")
        tg = [str(x) for x in rel.GetTargets()] if rel else []
        if not tg or not tg[0].startswith(LOOKS4 + "/"):
            continue
        p0 = a.GetPrimAtPath(q.GetPath())
        P = np.asarray(q.GetAttribute("points").Get(), float)
        P0 = np.asarray(p0.GetAttribute("points").Get(), float) if p0 else None
        if P0 is None:
            bad.append({"prim": str(q.GetPath()), "why": "no such mesh at level 1"})
            continue
        s = np.abs(np.asarray(q.GetAttribute("xformOp:scale").Get(), float))
        lo, hi = P.min(0) * s, P.max(0) * s
        lo0, hi0 = P0.min(0) * s, P0.max(0) * s
        size, size0 = hi - lo, hi0 - lo0
        tol = np.maximum(FIT_TOL_M, FIT_TOL_FRAC * size0)
        why = []
        if (np.abs(size - size0) > tol).any():
            why.append(f"size {np.round(size, 4).tolist()} vs {np.round(size0, 4).tolist()}")
        if (np.abs((lo + hi) / 2 - (lo0 + hi0) / 2) > tol / 2).any():
            why.append("not centred")
        top = P[:, 2] >= P[:, 2].max() - 1e-6
        nz = np.asarray(q.GetAttribute("normals").Get(), float)
        if len(nz) == len(P) and float(nz[top][:, 2].mean()) < 0.5:
            why.append("not Z up")
        par = q.GetParent()
        cols = [c for c in par.GetChildren() if c.HasAPI(UsdPhysics.CollisionAPI)] if str(par.GetPath()).startswith("/World/Props/") else []
        for c in cols:
            cs = np.abs(np.asarray(c.GetAttribute("xformOp:scale").Get(), float))
            ct = np.asarray(c.GetAttribute("xformOp:translate").Get() or (0, 0, 0), float)
            t = np.asarray(q.GetAttribute("xformOp:translate").Get() or (0, 0, 0), float)
            if ((t + hi) > ct + cs / 2 + 1e-4).any() or ((t + lo) < ct - cs / 2 - 1e-4).any():
                why.append("outside the item's collider")
        rows.append({"prim": str(q.GetPath()), "size": np.round(size, 4).tolist(), "box": np.round(size0, 4).tolist()})
        if why:
            bad.append({"prim": str(q.GetPath()), "why": why})
        if str(q.GetPath()).startswith("/World/Setting/"):
            from pxr import UsdGeom
            r = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render]).ComputeWorldBound(q).ComputeAlignedRange()
            stock.append((str(q.GetPath()), np.asarray(r.GetMin()), np.asarray(r.GetMax()), P.round(6).tobytes() + tg[0].encode()))
    same, pairs = [], 0
    for i in range(len(stock)):
        for j in range(i + 1, len(stock)):
            pa, la, ha, ga = stock[i]
            pb, lb, hb, gb = stock[j]
            if (np.maximum(la, lb) - np.minimum(ha, hb) <= NEIGHBOUR_GAP).all():
                pairs += 1
                if ga == gb:
                    same.append([pa, pb])
    if same:
        bad.append({"identical_neighbours": same[:10], "n": len(same)})
    return {"cartons": len(rows), "stock": len(stock), "neighbour_pairs": pairs, "violations": bad[:20],
            "n_violations": len(bad), "rows": rows[:6]}


def check_task(tdir: Path, lab: Path, work: Path) -> dict:
    from veil.dressing.check import compare

    from .. import base_episode, load
    from ..stage import write_stage

    task = load(tdir)
    lvl = int(task.get("dressing_level") or 1)
    out = {"tid": task["id"], "level": lvl, "conditions": {}}
    ok = True
    for c in task["conditions"]:
        prof = task["profiles"][0]
        spec = base_episode(tdir, c, prof, _seed(task, c, prof))
        kit = spec["params"]["kit"]
        p1 = write_stage({**task, "dressing_level": 1}, tdir, kit, work / "l1", lab)
        extra = {}
        if lvl >= 3:
            from .level6 import task_key
            kit3 = {**kit, "dressing": task_key(task)}
            p2 = write_stage(task, tdir, kit3, work / f"l{lvl}", lab)
            cmp = narrow3(compare(str(p1), str(p2)), str(p1), str(p2), lvl)
            ko = keepout(str(p2), task, skip=LABELS3)
            l3 = labels3(str(p2), task)
            ko = {**ko, "labels3": l3, "n_violations": ko["n_violations"] + l3.get("n_violations", 0)}
            pdiff = props_identical(str(p1), str(p2)) if lvl == 3 else props4(str(p1), str(p2), lvl)
            if lvl >= 4:
                extra = {"lights4": lights4(str(p1), str(p2)), "render4": render4(str(p2), lab), "fit4": fit4(str(p1), str(p2))}
            if lvl >= 5:
                extra["fit5"] = fit5(str(p1), str(p2))
            if lvl >= 6:
                extra["fit6"] = fit6(str(p1), str(p2))
        else:
            p2 = write_stage({**task, "dressing_level": 2}, tdir, kit, work / "l2", lab)
            cmp = compare(str(p1), str(p2))
            ko = keepout(str(p2), task)
            pdiff = props_identical(str(p1), str(p2))
        lsame = lights_same(str(p1), str(p2)) if lvl < 4 else not extra["lights4"]
        good = cmp["ok"] and not ko["n_violations"] and not pdiff and lsame
        if lvl >= 4:
            good = good and not extra["render4"] and not extra["fit4"]["n_violations"]
        if lvl >= 5:
            good = good and not extra["fit5"]["n_violations"]
        if lvl >= 6:
            good = good and not extra["fit6"]["n_violations"]
        ok &= good
        out["conditions"][c] = {"ok": good, "compare": {k: cmp[k] for k in ("ok", "plain_prims", "dressed_prims", "added_prims",
                                                                            "rebound_visuals", "colliders", "physics_prims",
                                                                            "physics_prims_identical", "problems")
                                            if k in cmp} | ({"allowed3": cmp["allowed3"]} if "allowed3" in cmp else {}),
                                "keepout": ko, "props_changed": pdiff[:10], "lights_identical": lsame, **extra}
    out["ok"] = ok
    return out


def _seed(task: dict, condition: str, profile: str) -> int:
    from .. import seed_for

    return seed_for(task, condition, profile, 16)


def main(argv=None) -> int:
    import argparse

    try:
        import pxr  # noqa: F401
    except ImportError:
        if os.path.exists(ORB_PYTHON) and os.path.realpath(sys.executable) != os.path.realpath(ORB_PYTHON):
            os.execv(ORB_PYTHON, [ORB_PYTHON, "-m", "tasks.kit.realism.check", *(argv or sys.argv[1:])])
        raise
    ap = argparse.ArgumentParser()
    ap.add_argument("tids", nargs="+")
    ap.add_argument("--lab", default="/data/jane-hegemon/lab/cb81121")
    ap.add_argument("--tasks-root", default=str(ROOT))
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    res = []
    with tempfile.TemporaryDirectory(prefix="realism-check-") as d:
        for t in a.tids:
            res.append(check_task(Path(a.tasks_root) / t, Path(a.lab), Path(d) / t))
    txt = json.dumps(res, indent=1, default=str)
    if a.out:
        Path(a.out).write_text(txt)
    for r in res:
        print(r["tid"], "ok" if r["ok"] else "FAIL", {c: (v["compare"]["added_prims"], v["compare"]["rebound_visuals"],
                                                        v["keepout"]["n_violations"], v["compare"]["problems"][:2])
                                                    for c, v in r["conditions"].items()})
    return 0 if all(r["ok"] for r in res) else 1


if __name__ == "__main__":
    sys.exit(main())
