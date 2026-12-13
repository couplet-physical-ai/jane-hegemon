"""Contact-offset floor of the kit's colliders (R21's lower bound; jh-l12-offsetfloor, Nov 28 2026).

R21 (briefs/set-session3.md): a contact offset has a LOWER bound, the step's approach travel (speed x 1/480 s): on the
GPU pipeline swept CCD engages only above ~2.6-3.1 mm of motion per 480 Hz step (and most kit parts have no CCD at
all), so an approach faster than (sum of both offsets) x 480 Hz is first reported already inside. PhysX's automatic
contactOffset of an unauthored collider is 2 % of its smallest extent (measured, Isaac Sim 6.2): 0.08 mm for a 4 mm
plate, 0.4 mm for a 20 mm tube. In the 256 non-sealed packages 89 % of the dynamic and 96 % of the static colliders sit
under 1.42 mm, the travel of the fastest CARRIED part measured in lineage-11 lanes (0.68 m/s; tools/offsetlint.py).

Rule (`apply`, called by tasks.kit.build after every other collider author):
- FLOOR_M (1.5 mm = 0.72 m/s x 1/480 s, covering the 0.68 m/s carried-part maximum; stated, from the measured speed,
  never from an outcome) is authored as physxCollision:contactOffset on every enabled collider that
  (a) has no authored contactOffset (an author's or a family's own value, e.g. the insertion fits' 1 mm, the deformables',
      the bottle's R19 0.05 mm, stays as it is),
  (b) takes an automatic value below FLOOR_M, and
  (c) does NOT work through a clearance (R19): not under an item the task lists in task.json `clearance_items`, and not
      found by the slot check: a collider of a dynamic part and the two facing walls of a gap (any two colliders whose
      world boxes face each other along one axis and overlap on the other two) whose width exceeds one of the part's
      extents by less than CLEARANCE_PLAY_M (the part fits in the gap with a small play) keep their values. Those pairs
      are speed-limited (R21 (2)): the lane audit (exam key deep_contact_audit) counts their deep first contacts.
- restOffset is never touched (0, PhysX's automatic value for these shapes).
A task.json `"offset_floor": false` keeps the package exactly as before. Pure pxr; deterministic (sorted paths).
"""
from __future__ import annotations

FLOOR_M = 0.0015                 # 1.5 mm: >= 0.68 m/s (fastest carried part, L11 lanes) x 1/480 s = 1.42 mm
AUTO_FRAC = 0.02                 # PhysX's automatic contactOffset: 2 % of the smallest extent (measured)
CLEARANCE_PLAY_M = 4 * 2 * FLOOR_M   # a gap this much wider than the part (or less) is a clearance the part works through
MIN_OVERLAP_M = 1e-4             # facing walls must overlap by this on the other two axes
TOUCH_M = 1e-4                   # boxes closer than this are touching (one structure), not a gap


def _scale(m):
    import math

    return [math.sqrt(sum(m[r][c] ** 2 for c in range(3))) for r in range(3)]


def auto_offset(prim, xc) -> float | None:
    """PhysX's automatic contactOffset (m) of an analytic collider; None for a mesh (not modelled)."""
    from pxr import UsdGeom

    s = _scale(xc.GetLocalToWorldTransform(prim))
    t = prim.GetTypeName()
    if t == "Cube":
        return AUTO_FRAC * min(float(UsdGeom.Cube(prim).GetSizeAttr().Get() or 2.0) * k for k in s)
    if t in ("Cylinder", "Cone", "Capsule"):
        g = {"Cylinder": UsdGeom.Cylinder, "Cone": UsdGeom.Cone, "Capsule": UsdGeom.Capsule}[t](prim)
        r, h = float(g.GetRadiusAttr().Get() or 1.0), float(g.GetHeightAttr().Get() or 2.0)
        i = "XYZ".index(str(g.GetAxisAttr().Get() or "Z"))
        rs = min(s[j] for j in range(3) if j != i)
        return AUTO_FRAC * (2.0 * r * rs if t == "Capsule" else min(2.0 * r * rs, h * s[i]))
    if t == "Sphere":
        return AUTO_FRAC * 2.0 * float(UsdGeom.Sphere(prim).GetRadiusAttr().Get() or 1.0) * min(s)
    return None


def _body(p):
    from pxr import UsdPhysics

    b = p
    while b and b.IsValid():
        if b.HasAPI(UsdPhysics.RigidBodyAPI):
            return b
        b = b.GetParent()
    return None


def _item(p) -> str | None:
    """The kit item a collider belongs to: the child of /World/Props or /World/Setting it sits under."""
    parts = str(p.GetPath()).split("/")
    return parts[3] if len(parts) > 3 and parts[1] == "World" and parts[2] in ("Props", "Setting") else None


def colliders(stage) -> list[dict]:
    from pxr import Usd, UsdGeom, UsdPhysics

    xc = UsdGeom.XformCache()
    bc = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render,
                                                    UsdGeom.Tokens.proxy, UsdGeom.Tokens.guide], useExtentsHint=False)
    out = []
    for p in stage.Traverse():
        if not p.HasAPI(UsdPhysics.CollisionAPI):
            continue
        en = p.GetAttribute("physics:collisionEnabled")
        if en and en.HasAuthoredValue() and en.Get() is False:
            continue
        co = p.GetAttribute("physxCollision:contactOffset")
        authored = bool(co and co.HasAuthoredValue() and co.Get() is not None and co.Get() >= 0)
        r = bc.ComputeWorldBound(p).ComputeAlignedRange()
        if r.IsEmpty():
            continue
        b = _body(p)
        out.append({"prim": p, "path": str(p.GetPath()), "item": _item(p), "body": str(b.GetPath()) if b else None,
                    "authored": authored, "auto": None if authored else auto_offset(p, xc),
                    "lo": [float(x) for x in r.GetMin()], "hi": [float(x) for x in r.GetMax()]})
    return out


def _gap(a, b, k):
    """Gap of boxes a, b along axis k when they overlap on the other two axes by MIN_OVERLAP_M, else None."""
    for j in range(3):
        if j != k and min(a["hi"][j], b["hi"][j]) - max(a["lo"][j], b["lo"][j]) < MIN_OVERLAP_M:
            return None
    g = max(a["lo"][k] - b["hi"][k], b["lo"][k] - a["hi"][k])
    return g if g > TOUCH_M else None


def clearance_paths(cols: list[dict], play_m: float = CLEARANCE_PLAY_M) -> set[str]:
    """The slot check: colliders that work through a clearance (R19). For every pair of colliders facing each other
    across a gap (along x, y or z) and every dynamic part (a body's colliders, as one box) with an extent e: if
    0 < gap - e < play_m along that axis, the two walls and the part are clearance colliders."""
    parts: dict[str, dict] = {}
    for c in cols:
        if c["body"]:
            p = parts.setdefault(c["body"], {"lo": list(c["lo"]), "hi": list(c["hi"]), "paths": []})
            p["lo"] = [min(x, y) for x, y in zip(p["lo"], c["lo"])]
            p["hi"] = [max(x, y) for x, y in zip(p["hi"], c["hi"])]
            p["paths"].append(c["path"])
    ext = [(sorted(h - lo for lo, h in zip(p["lo"], p["hi"])), p["paths"], body) for body, p in parts.items()]
    out: set[str] = set()
    n = len(cols)
    for i in range(n):
        for j in range(i + 1, n):
            a, b = cols[i], cols[j]
            if a["body"] and a["body"] == b["body"]:
                continue
            for k in range(3):
                g = _gap(a, b, k)
                if g is None:
                    continue
                for es, paths, body in ext:
                    if body in (a["body"], b["body"]):
                        continue
                    if any(0.0 < g - e < play_m for e in es):
                        out.update((a["path"], b["path"]))
                        out.update(paths)
    return out


def plan(stage, tj: dict | None, floor_m: float = FLOOR_M) -> dict:
    """Which colliders take the floor; counts of the rest by reason. Nothing is written."""
    tj = tj or {}
    cols = colliders(stage)
    if tj.get("offset_floor") is False:
        return {"floor_m": floor_m, "off": True, "floored": [], "counts": {"colliders": len(cols)}}
    declared = set(tj.get("clearance_items") or [])
    slot = clearance_paths(cols)
    fl, cnt = [], {"colliders": len(cols), "authored": 0, "at_or_above": 0, "mesh": 0, "declared_clearance": 0,
                   "slot_clearance": 0, "floored": 0}
    for c in sorted(cols, key=lambda c: c["path"]):
        if c["authored"]:
            cnt["authored"] += 1
        elif c["auto"] is None:
            cnt["mesh"] += 1
        elif c["auto"] >= floor_m:
            cnt["at_or_above"] += 1
        elif c["item"] in declared:
            cnt["declared_clearance"] += 1
        elif c["path"] in slot:
            cnt["slot_clearance"] += 1
        else:
            fl.append(c["path"])
            cnt["floored"] += 1
    return {"floor_m": floor_m, "off": False, "floored": fl, "counts": cnt}


def apply(stage, tj: dict | None, floor_m: float = FLOOR_M) -> dict:
    """Author the floor (physxCollision:contactOffset) on plan()'s colliders; returns plan()'s counts."""
    from pxr import Sdf

    pl = plan(stage, tj, floor_m)
    for path in pl["floored"]:   # as insertion.apply_contact: the schema by name, the attribute typed (usd-core has no PhysxSchema)
        q = stage.GetPrimAtPath(path)
        q.AddAppliedSchema("PhysxCollisionAPI")
        q.CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float, custom=True).Set(float(floor_m))
    return pl["counts"]


def main(argv=None) -> int:
    """python3 -m tasks.kit.offsetfloor [--write] <package dir>...: the floor's counts per package (aggregates); with
    --write the package's isaac/setting.usda is re-written with the floor applied and task.json scene_sha256.isaac
    updated (what a rebuild with tasks.kit.build gives, without re-running Orb). Idempotent."""
    import argparse
    import hashlib
    import json
    from pathlib import Path

    from pxr import Sdf, Usd

    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("packages", nargs="+")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    for d in a.packages:
        d = Path(d)
        sp, tp = d / "isaac" / "setting.usda", d / "task.json"
        tj = json.loads(tp.read_text())
        layer = Sdf.Layer.FindOrOpen(str(sp))
        st = Usd.Stage.Open(layer)
        counts = apply(st, tj) if a.write else plan(st, tj)["counts"]
        if a.write and counts.get("floored"):
            sp.write_text(layer.ExportToString())
            tj.setdefault("scene_sha256", {})["isaac"] = hashlib.sha256(sp.read_bytes()).hexdigest()
            tp.write_text(json.dumps(tj, indent=1) + "\n")
        print(json.dumps(counts))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
