"""Prove a task's level-2 realism layer is visual only (D55), on the composed episode stages, the D48 way.

    python3 -m tasks.kit.realism.check T403 [T406 ...] [--lab /data/jane-hegemon/lab/cb81121] [--out f.json]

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


def narrow3(cmp: dict, plain_path: str, dressed_path: str) -> dict:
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
                if ch["prim"] in ok_mesh and ch["schemas_same"] and ch["type"][0] == ch["type"][1] \
                        and all(k in L3_GEOM for k in ch["props"]):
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
                bad = (not path.startswith("/World/Dressing") or phys or attrs or "Light" in y["type"]
                       or y["type"] == "Camera" or y["type"].startswith("Physics"))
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
        if lvl >= 3:
            kit3 = {**kit, "dressing": (task.get("realism") or {}).get("l3_key")}
            p2 = write_stage(task, tdir, kit3, work / "l3", lab)
            cmp = narrow3(compare(str(p1), str(p2)), str(p1), str(p2))
            ko = keepout(str(p2), task, skip=LABELS3)
            l3 = labels3(str(p2), task)
            ko = {**ko, "labels3": l3, "n_violations": ko["n_violations"] + l3.get("n_violations", 0)}
            pdiff = props_identical(str(p1), str(p2))
        else:
            p2 = write_stage({**task, "dressing_level": 2}, tdir, kit, work / "l2", lab)
            cmp = compare(str(p1), str(p2))
            ko = keepout(str(p2), task)
            pdiff = props_identical(str(p1), str(p2))
        lsame = lights_same(str(p1), str(p2))
        good = cmp["ok"] and not ko["n_violations"] and not pdiff and lsame
        ok &= good
        out["conditions"][c] = {"ok": good, "compare": {k: cmp[k] for k in ("ok", "plain_prims", "dressed_prims", "added_prims",
                                                                            "rebound_visuals", "colliders", "physics_prims",
                                                                            "physics_prims_identical", "problems")
                                            if k in cmp} | ({"allowed3": cmp["allowed3"]} if "allowed3" in cmp else {}),
                                "keepout": ko, "props_changed": pdiff[:10], "lights_identical": lsame}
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
