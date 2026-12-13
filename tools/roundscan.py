#!/usr/bin/env python3
"""roundscan: round colliders on dynamic parts and the box colliders they can rest on (jh-l12-tubes, Nov 29 2026).
pxr only; nothing is written.

    python3 tools/roundscan.py <package dir> [<package dir> ...] [--detail] [--aggregate] [--json out.json]
    python3 tools/roundscan.py --usd <any stage .usd[a]> [--variant set=sel ...] [--detail]   # a lab / robot stage

Why (l12-world/tubes.md): Isaac Sim 6.2 turns a UsdGeom.Cylinder (or Cone) collider into PhysX convex-core custom
geometry, whose contacts come from PhysX's reference GJK-EPA. That algorithm welds each shape's support vertices within
1 % of the shape's largest extent, so against a box thinner than 1 % of its largest side (the WELD test: thickness <
0.01 x largest side) a resting cylinder is missed, sinks to about half the box's thickness and is thrown back, every
~9 steps (T984's 0.48 x 0.92 x 0.006 m rack deck). Capsules and spheres are native PhysX shapes (not convex core) and
take PhysX's regular contact path, like boxes and convex meshes: counted here, measured unaffected in the report.

Per package (isaac/setting.usda composed; dressing colliders the builder disables are skipped):
- round colliders by type (Cylinder / Cone = convex core; Capsule / Sphere = native) on DYNAMIC bodies (rigid, not
  kinematic), and on static / kinematic ones;
- for every dynamic body with a round collider: the box (Cube) colliders it RESTS ON at its authored start pose (a
  horizontal box of another body or of the static world whose top face is within 3 mm of the body's lowest point and
  overlaps its footprint), with each one's thickness (along its most vertical axis), largest side, and the flags
  THIN (< 10 mm, the brief's line) and WELD (thickness < 1 % of its largest side, the mechanism's line);
- every horizontal box collider in the package that such a body could be set down on (static / kinematic; tilt < 10
  deg): counts THIN / WELD; and dynamic box parts that are WELD-thin (a convex-core collider touching one is the same
  case with the roles swapped).
--detail: per package the task id, each round body by name, its supports with sizes (non-sealed packages only).
--aggregate: prints ONLY counts over all packages (no task id, prim path, part name or file name); USD's own output
(which names prims and files) is silenced: safe on sealed packages.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

OUT = sys.stdout
ROUND = ("Cylinder", "Cone", "Capsule", "Sphere")
CORE = ("Cylinder", "Cone")      # omni.physx: PxConvexCoreGeometry (custom geometry), GJK-EPA contacts
THIN_M = 0.010
WELD_FRAC = 0.01                 # RefGjkEpa Convex::mAccuracy = 1 % of the shape's largest extent (vertex weld)
REST_TOL_M = 0.003
TILT_COS = math.cos(math.radians(10.0))


def silence():
    """USD's diagnostics name prims and files: send fd 1 / 2 to /dev/null and print on a saved copy of stdout."""
    global OUT
    sys.stdout.flush()
    sys.stderr.flush()
    OUT = os.fdopen(os.dup(1), "w")
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    os.dup2(null, 2)


def say(*x):
    print(*x, file=OUT, flush=True)


def scan_stage(st) -> dict:
    from pxr import Usd, UsdGeom, UsdPhysics

    xc = UsdGeom.XformCache()
    bc = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render, UsdGeom.Tokens.proxy,
                                                    UsdGeom.Tokens.guide], useExtentsHint=False)

    def body_of(p):
        b = p
        while b and b.IsValid() and not b.IsPseudoRoot():
            if b.HasAPI(UsdPhysics.RigidBodyAPI):
                return b
            b = b.GetParent()
        return None

    def kind_of(b):
        if b is None:
            return "static"
        rb = UsdPhysics.RigidBodyAPI(b)
        if rb.GetRigidBodyEnabledAttr().Get() is False:
            return "static"
        return "kinematic" if rb.GetKinematicEnabledAttr().Get() else "dynamic"

    cols = []
    for p in Usd.PrimRange(st.GetPseudoRoot(), Usd.TraverseInstanceProxies()):
        if not p.HasAPI(UsdPhysics.CollisionAPI):
            continue
        en = p.GetAttribute("physics:collisionEnabled")
        if en and en.Get() is False:
            continue
        b = body_of(p)
        r = bc.ComputeWorldBound(p).ComputeAlignedRange()
        if r.IsEmpty():
            continue
        c = {"path": str(p.GetPath()), "type": p.GetTypeName(), "body": str(b.GetPath()) if b else None, "kind": kind_of(b),
             "lo": [float(v) for v in r.GetMin()], "hi": [float(v) for v in r.GetMax()]}
        if c["type"] == "Cube":
            m = xc.GetLocalToWorldTransform(p)
            s = float(UsdGeom.Cube(p).GetSizeAttr().Get() or 2.0)
            dims, upz = [], []
            for i in range(3):
                row = [m[i][j] for j in range(3)]
                n = math.sqrt(sum(v * v for v in row))
                dims.append(s * n)
                upz.append(abs(row[2]) / n if n > 0 else 0.0)
            up = max(range(3), key=lambda i: upz[i])
            c.update(dims=dims, up=up, horizontal=upz[up] >= TILT_COS, thickness=dims[up], largest=max(dims))
            c["thin"] = c["thickness"] < THIN_M
            c["weld"] = c["thickness"] < WELD_FRAC * c["largest"]
        cols.append(c)
    bodies: dict = {}
    for c in cols:
        if c["kind"] == "dynamic":
            e = bodies.setdefault(c["body"], {"cols": [], "lo": list(c["lo"]), "hi": list(c["hi"])})
            e["cols"].append(c)
            e["lo"] = [min(a, b) for a, b in zip(e["lo"], c["lo"])]
            e["hi"] = [max(a, b) for a, b in zip(e["hi"], c["hi"])]
    round_bodies = []
    for bp, e in sorted(bodies.items()):
        types = sorted({c["type"] for c in e["cols"] if c["type"] in ROUND})
        if not types:
            continue
        sup = []
        for c in cols:
            if c["type"] != "Cube" or c["body"] == bp or not c["horizontal"]:
                continue
            if abs(c["hi"][2] - e["lo"][2]) > REST_TOL_M:
                continue
            if min(c["hi"][0], e["hi"][0]) - max(c["lo"][0], e["lo"][0]) <= 0 or min(c["hi"][1], e["hi"][1]) - max(c["lo"][1], e["lo"][1]) <= 0:
                continue
            sup.append({"path": c["path"], "kind": c["kind"], "thickness_mm": round(c["thickness"] * 1e3, 3),
                        "largest_mm": round(c["largest"] * 1e3, 1), "thin": c["thin"], "weld": c["weld"]})
        tc = {t: sum(1 for c in e["cols"] if c["type"] == t) for t in types}
        round_bodies.append({"body": bp, "types": types, "type_counts": tc, "core": any(t in CORE for t in types),
                             "n_round": sum(1 for c in e["cols"] if c["type"] in ROUND), "supports": sup})
    horiz = [c for c in cols if c["type"] == "Cube" and c["kind"] != "dynamic" and c["horizontal"]]
    dyn_weld_boxes = [c for c in cols if c["type"] == "Cube" and c["kind"] == "dynamic" and c["weld"]]
    by_type: dict = {}
    for c in cols:
        k = f'{c["type"]}:{c["kind"]}'
        by_type[k] = by_type.get(k, 0) + 1
    return {"colliders": len(cols), "by_type": by_type, "round_bodies": round_bodies,
            "static_round": sum(1 for c in cols if c["type"] in ROUND and c["kind"] != "dynamic"),
            "static_core": sum(1 for c in cols if c["type"] in CORE and c["kind"] != "dynamic"),
            "horiz_boxes": len(horiz), "horiz_thin": sum(1 for c in horiz if c["thin"]),
            "horiz_weld": sum(1 for c in horiz if c["weld"]),
            "horiz_weld_examples": [{"path": c["path"], "thickness_mm": round(c["thickness"] * 1e3, 3),
                                     "largest_mm": round(c["largest"] * 1e3, 1)} for c in horiz if c["weld"]][:12],
            "dynamic_weld_boxes": len(dyn_weld_boxes),
            "dynamic_weld_box_examples": [{"path": c["path"], "thickness_mm": round(c["thickness"] * 1e3, 3),
                                           "largest_mm": round(c["largest"] * 1e3, 1)} for c in dyn_weld_boxes][:12]}


def scan_pkg(pkg: Path) -> dict:
    from pxr import Usd

    st = Usd.Stage.Open(str(pkg / "isaac" / "setting.usda"))
    r = scan_stage(st)
    tj = json.loads((pkg / "task.json").read_text()) if (pkg / "task.json").exists() else {}
    r["task"] = tj.get("id") or pkg.name
    return r


def summarize(rows: list[dict]) -> dict:
    def cnt(f):
        return sum(1 for r in rows if f(r))

    rb = [b for r in rows for b in r["round_bodies"]]
    agg = {
        "packages": len(rows),
        "packages with a dynamic body with a round collider": cnt(lambda r: r["round_bodies"]),
        "packages with a dynamic body with a Cylinder / Cone collider (convex core)": cnt(lambda r: any(b["core"] for b in r["round_bodies"])),
        "dynamic bodies with a round collider": len(rb),
        "  of which Cylinder / Cone (convex core)": sum(1 for b in rb if b["core"]),
        "  of which Capsule / Sphere only (native)": sum(1 for b in rb if not b["core"]),
        "round colliders on dynamic bodies by type": {t: sum(b["type_counts"].get(t, 0) for b in rb) for t in ROUND},
        "static / kinematic round colliders (all packages)": sum(r["static_round"] for r in rows),
        "  of which Cylinder / Cone": sum(r["static_core"] for r in rows),
        "round dynamic bodies resting at start on a box": sum(1 for b in rb if b["supports"]),
        "  on a THIN (< 10 mm) box": sum(1 for b in rb if any(s["thin"] for s in b["supports"])),
        "  on a WELD box (thickness < 1 % of its largest side)": sum(1 for b in rb if any(s["weld"] for s in b["supports"])),
        "  convex core on a WELD box (EXPOSED at start: the miss band 0 to ~t/2 is reached by any set-down or push)": sum(1 for b in rb if b["core"] and any(s["weld"] for s in b["supports"])),
        "packages with a convex-core dynamic body resting at start on a WELD box": cnt(lambda r: any(b["core"] and any(s["weld"] for s in b["supports"]) for b in r["round_bodies"])),
        "packages with a convex-core dynamic body resting at start on a THIN box": cnt(lambda r: any(b["core"] and any(s["thin"] for s in b["supports"]) for b in r["round_bodies"])),
        "support thicknesses mm under round dynamic bodies (sorted, distinct)": sorted({s["thickness_mm"] for b in rb for s in b["supports"]}),
        "horizontal static / kinematic boxes (all packages)": sum(r["horiz_boxes"] for r in rows),
        "  THIN (< 10 mm)": sum(r["horiz_thin"] for r in rows),
        "  WELD (< 1 % of largest side)": sum(r["horiz_weld"] for r in rows),
        "packages with a convex-core dynamic body AND any horizontal WELD box (could be set down on it)": cnt(lambda r: any(b["core"] for b in r["round_bodies"]) and r["horiz_weld"] > 0),
        "packages with a convex-core collider (any body) AND a WELD-thin dynamic box part": cnt(lambda r: (any(b["core"] for b in r["round_bodies"]) or r["static_core"]) and r["dynamic_weld_boxes"] > 0),
        "packages with a WELD-thin dynamic box part (all)": cnt(lambda r: r["dynamic_weld_boxes"] > 0),
    }
    return agg


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("packages", nargs="*")
    ap.add_argument("--usd", default="", help="scan one composed stage (lab stage, robot cell) instead of packages")
    ap.add_argument("--variant", action="append", default=[], help="set=selection on the default prim (with --usd)")
    ap.add_argument("--detail", action="store_true")
    ap.add_argument("--aggregate", action="store_true")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    if a.aggregate:
        silence()
    rows, failed = [], 0
    if a.usd:
        from pxr import Usd

        st = Usd.Stage.Open(a.usd)
        for v in a.variant:
            k, sel = v.split("=", 1)
            for p in Usd.PrimRange(st.GetPseudoRoot()):
                vs = p.GetVariantSets()
                if vs.HasVariantSet(k):
                    vs.GetVariantSet(k).SetVariantSelection(sel)
        r = scan_stage(st)
        r["task"] = Path(a.usd).name
        rows.append(r)
    for d in a.packages:
        try:
            rows.append(scan_pkg(Path(d)))
        except Exception as ex:   # noqa: BLE001
            failed += 1
            if not a.aggregate:
                say(f"{Path(d).name}: failed ({type(ex).__name__}: {str(ex)[:200]})")
    if a.detail and not a.aggregate:
        for r in rows:
            if not r["round_bodies"] and not r["static_round"] and not a.usd:
                continue
            say(json.dumps({"task": r["task"], "colliders": r["colliders"], "by_type": r["by_type"],
                            "round_bodies": [{**b, "body": b["body"].rsplit("/", 1)[-1] if not a.usd else b["body"]} for b in r["round_bodies"]],
                            "static_round": r["static_round"], "horiz_boxes": r["horiz_boxes"], "horiz_thin": r["horiz_thin"],
                            "horiz_weld": r["horiz_weld"], "horiz_weld_examples": r["horiz_weld_examples"],
                            "dynamic_weld_boxes": r["dynamic_weld_boxes"], "dynamic_weld_box_examples": r["dynamic_weld_box_examples"]}))
        say("packages listed above (with a round collider): " + " ".join(r["task"] for r in rows if r["round_bodies"] or r["static_round"]))
    if a.json and not a.aggregate:
        Path(a.json).write_text(json.dumps(rows, indent=1))
    agg = summarize(rows)
    agg["failed"] = failed
    say(json.dumps(agg, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
