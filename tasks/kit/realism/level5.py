"""Kit realism, dressing level 5 (D79): real item meshes on the bench, over level 4.

A task opts in with `"dressing_level": 5` in task.json. `python3 -m tasks.kit.realism.level5 <TID>` writes
`tasks/<TID>/isaac/realism5.usda` (over the setting, level-2 and level-3 layers), pins its sha256 in task.json
`scene_sha256.realism5` and records the key it was built with in `realism.l5_key`. `tasks.kit.stage` sublayers it over
the level-3 layer ONLY when the episode's kit params carry that key as `dressing` (the exam key tasks_kit.dressing); a
level-5 task without it is refused, never run at another level. Level 5 contains level 4: no `realism4.usda` is needed,
and the stage adds level 4's per-episode light variation and light transport for it as for a level-4 task.

The key is `kit5-<sha8>`: sha256 over this file, level4.py, level3.py and the level-4 and level-5 asset manifests (which
pin every asset file's sha256; `verify_assets` refuses a file that does not match). Any change is a new key value.

What level 5 does, the same for every task that opts in (from what real benches hold, never tuned on a canary):

1. **Level 4, as it is**: the room's image-based light (level4.light_layer; a site with no level-4 HDRI takes level 5's
   own, SITE_HDRI5, by the same brightness rule L = 0.3 E / pi and colour rule; a daylight setting with no indoor
   HDRI keeps its sky as level 2 has it) and the library cartons (level4.mesh_layer).
2. **Real meshes.** A photographed/scanned prop of the same class (assets5: Poly Haven CC0 models, one prototype file
   each, normalised to the unit cube, Z up) replaces the render geometry of
   - task items (`/World/Props`): the item's body visual (level4.item_body: the biggest box visual inside its one cube
     collider that fills at least half of it), when the item's object text names a class (CLASSES) and level 4 did not
     make it a carton; caps, lids, bands and labels stay;
   - setting stock: every collider-free visual mesh of the setting whose scene-source comment (scene.orb) names a
     class and no part word (PART_WORDS: a riser, a lid, a base, a handle ... is part of something else), with every
     side 1.5-70 cm, outside every work region of routine_cfg grown by 2 cm, and not already a level-4 carton.
   Bins, totes and trays that are work regions are never touched (the routine reads their floors by depth).
3. **Fit.** The replaced visual is made invisible and the prototype is referenced beside it, under the same parent (so a
   moving item's mesh moves with its rigid body), its transform mapping the unit cube onto exactly the replaced mesh's
   own box (its points' box in its own frame, through its own transform): centred, Z up, the prototype turned about Z
   in quarter turns. Level 3's labels on a replaced prim's faces are hidden with it.
4. **Choice and variety.** The candidates of the class are ranked by distortion (the spread of the per-axis log size
   ratios, over the four turns); a prototype more than MAX_DISTORT from the box is never used. Among those within
   CHOICE_BAND of the best, a hash of (task, prim) picks; prims within 3 cm of each other never share a prototype and
   turn. Each instance gets its own tint (+-6 % brightness). Task items take the item's own colour over the scan's
   surface detail (assets5 `detail`; the routine's colour cues are kept); setting stock keeps the scan's colours.
5. **Visual only.** No collider, rigid body, mass, physics material or collider transform changes; every added prim is
   render-only (`l5_*` under the replaced visual's parent, with the prototype's mesh and material). `python3 -m
   tasks.kit.realism.check <TID>` proves it on the composed episode stages and checks every fit (each axis within
   max(5 mm, 5 %), centred, inside a task item's collider) and the neighbour rule. Nothing is clamped or limited.

Needs pxr, numpy, PIL (the Orb venv): the CLI re-executes itself under ORB_PYTHON when the current python has no pxr.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import sys
from pathlib import Path

from . import ORB_PYTHON, ROOT
from . import level4 as L4

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets5"
LAYER5 = "isaac/realism5.usda"
KEY_FILES = ("level5.py", "level4.py", "level3.py", "assets4/manifest.json", "assets5/manifest.json")
ASSET_REL = "../../kit/realism/assets5"           # from tasks/<TID>/isaac/
PREFIX = "l5_"

SITE_HDRI5 = {   # site profiles level 4 has no HDRI for -> assets5 HDRI
    "pharmacy": "hospital_room_2",
    "optician_lab": "hospital_room",
    "battery_lab": "university_workshop",
    "library_back": "storeroom",
    "rental_house": "storeroom",
    "bike_shop": "autoshop_01",
    "pottery": "artist_workshop",
}

# class -> what names it (scene-source comment or object text); the first class that matches wins (order matters)
CLASSES = (
    ("tape_measure", r"\btape measures?\b"),
    ("tape_roll", r"\b(tape roll|roll of tape|label roll|receipt roll)s?\b"),
    ("pen_cup", r"\b(pen cup|cup of pens|pens|pencils)\b"),
    ("bottle", r"\b(bottles?|sanitizer|detergent|bleach|coolant)\b"),
    ("spray", r"\b(spray|aerosol)s?\b"),
    ("tin", r"\b(tins?|cans?|jars?|canisters?|tubs?)\b"),
    ("jug", r"\b(pitchers?|jugs?|thermos(es)?|kettles?|flasks?)\b"),
    ("case", r"\b(cases?|toolbox(es)?|tool box(es)?|kits?|holsters?)\b"),
    ("stapler", r"\bstaplers?\b"),
    ("torch", r"\b(torch(es)?|flashlights?)\b"),
    ("hand_tool", r"\b(screwdrivers?|drivers?|wrench(es)?|spanners?|pliers|cutters)\b"),
    ("pastry", r"\b(croissants?|muffins?|pastries|pastry)\b"),
    ("sack", r"\b(sacks?|bag of|bags of)\b"),
    ("device", r"\b(edger|lensmeter|cleaner|printer|mixer|grinder|warmer|charger|monitor|meter|scale|radio|speaker|"
               r"reader|register|analy[sz]er|centrifuge|incubator|microscope|controller|timer|thermometer|"
               r"battery|player|calculator|terminal)s?\b"),
    ("bin", r"\b(parts bin|bins?|crates?|baskets?|job trays?|seed(ling)? trays?|totes?|containers?)\b"),
)
PART_WORDS = re.compile(
    r"\b(riser|lip|floor|shelf|shelves|wall|liner|rail|stand|post|leg|base|lid|band|label|text|handle|knob|screen|"
    r"window|strap|cord|plug|hose|cover|top|grille|spout|eyepiece|column|water|arm|clip|button|cap|stain|ring|ticket|"
    r"blank|slot|panel|door|light|sign|mat|towel|cloth|sheet|paper|shadow|hole|drawer|pull|cable|wire|head|shaft|"
    r"holder|in the bin|on the|strip)\b", re.I)
SIDES = (0.015, 0.70)                 # m: every side of a replaced setting prim
MAX_DISTORT = math.log(3.0)           # spread of the per-axis log size ratios
CHOICE_BAND = 0.35
NEIGHBOUR_GAP = 0.03                  # m
TINT_JITTER = 0.06
FIT_TOL_M, FIT_TOL_FRAC = 0.005, 0.05
WORK_MARGIN = 0.02
LABEL_SNAP = 0.003                    # m: a level-3 label within this of a replaced box is hidden with it
TURNS = (0, 90, 180, 270)


def key() -> str:
    """The level-5 dressing key, `kit5-<sha8>` (an exam's `tasks_kit.dressing` value)."""
    h = hashlib.sha256()
    for f in KEY_FILES:
        h.update(f.encode())
        h.update(hashlib.sha256((HERE / f).read_bytes()).digest())
    return "kit5-" + h.hexdigest()[:8]


def task_key(task: dict) -> str | None:
    """The dressing key a level-3, -4 or -5 task was built with (the value its cells must carry), else None."""
    lvl = int(task.get("dressing_level") or 1)
    if lvl >= 5:
        return (task.get("realism") or {}).get("l5_key")
    return L4.task_key(task)


def realism5_sha(task_dir: Path) -> str | None:
    p = Path(task_dir) / LAYER5
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def manifest() -> dict:
    return json.loads((ASSETS / "manifest.json").read_text())


def verify_assets() -> list[str]:
    """Asset files (level 4's and level 5's) whose bytes do not match their manifests (empty = all good)."""
    bad = list(L4.verify_assets())
    for r in manifest()["files"]:
        p = ASSETS / r["file"]
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != r["sha256"]:
            bad.append("assets5/" + r["file"])
    return bad


def models() -> dict:
    """{class: [manifest rows of its models]} (sorted by name)."""
    out = {}
    for r in manifest()["files"]:
        if r.get("kind") == "model":
            out.setdefault(r["class"], []).append(r)
    return {k: sorted(v, key=lambda r: r["model"]) for k, v in out.items()}


def classify(text: str, part_words: bool = True) -> str | None:
    if not text or (part_words and PART_WORDS.search(text)):
        return None
    for cls, rx in CLASSES:
        if re.search(rx, text, re.I):
            return cls
    return None


def _np():
    import numpy as np

    return np


# ------------------------------------------------------------------------------------------------ 1. light
def light_layer(st, task: dict) -> dict:
    """Level 4's light (level4.light_layer) for a site it has an HDRI for; else the same rule with level 5's HDRI; a
    site with neither (a daylight setting) keeps its light. -> report."""
    site = (task.get("realism") or {}).get("site")
    if site in L4.SITE_HDRI:
        return L4.light_layer(st, task)
    hdri = SITE_HDRI5.get(site)
    if not hdri:
        return {"unchanged": f"no indoor HDRI for site {site!r} (daylight setting keeps its sky)"}
    row = next((r for r in manifest()["files"] if r["file"] == f"hdri/{hdri}_1k.hdr"), None)
    if row is None:
        raise SystemExit(f"{task['id']}: assets5 has no hdri/{hdri}_1k.hdr (run assets5/prep.py)")
    # level4.light_layer's rule with this row (the same code path: a stand-in table and manifest for the call)
    saved = (L4.SITE_HDRI, L4.manifest, L4.ASSET_REL)
    try:
        L4.SITE_HDRI = {**L4.SITE_HDRI, site: hdri}
        L4.manifest = lambda: {"files": [row]}
        L4.ASSET_REL = ASSET_REL
        return L4.light_layer(st, task)
    finally:
        L4.SITE_HDRI, L4.manifest, L4.ASSET_REL = saved


# ------------------------------------------------------------------------------------------------ 2.-4. meshes
def _local_box(prim):
    """(centre, size) of a mesh's points' box in its own frame, or None."""
    np = _np()
    pts = prim.GetAttribute("points").Get()
    if pts is None or len(pts) < 4:
        return None
    p = np.asarray(pts, float)
    lo, hi = p.min(0), p.max(0)
    if ((hi - lo) <= 1e-9).any():
        return None
    return (lo + hi) / 2, hi - lo


def _scale_of(prim):
    """The per-axis scale of a prim's local transform (column norms)."""
    from pxr import UsdGeom

    np = _np()
    M = np.asarray(UsdGeom.Xformable(prim).GetLocalTransformation(), float)
    return np.linalg.norm(M[:3, :3], axis=1)


def distortion(box_size, proto_size, turn: int) -> float:
    np = _np()
    p = np.asarray(proto_size, float)
    if turn in (90, 270):
        p = p[[1, 0, 2]]
    r = np.log(np.asarray(box_size, float) / p)
    return float(r.max() - r.min())


def choose(cls_models: list, size, h: int, taken: set) -> tuple | None:
    """(model row, turn) for a box of world `size`: the least-distorted candidates within CHOICE_BAND, picked by `h`,
    never a (model, turn) in `taken`; None when nothing is within MAX_DISTORT."""
    opts = sorted((distortion(size, r["size_m"], t), r["model"], t, r) for r in cls_models for t in TURNS)
    opts = [o for o in opts if o[0] <= MAX_DISTORT]
    if not opts:
        return None
    best = opts[0][0]
    band = [o for o in opts if o[0] <= best + CHOICE_BAND]
    free = [o for o in band if (o[1], o[2]) not in taken] or [o for o in opts if (o[1], o[2]) not in taken] or band
    o = free[h % len(free)]
    return o[3], o[2]


def fit_matrix(prim, turn: int):
    """The new prim's local transform (relative to the replaced prim's parent): unit cube -> turned about Z -> the
    replaced mesh's own box -> its own transform."""
    from pxr import Gf, UsdGeom

    c, s = _local_box(prim)
    R = Gf.Matrix4d().SetRotate(Gf.Rotation(Gf.Vec3d(0, 0, 1), float(turn)))
    S = Gf.Matrix4d().SetScale(Gf.Vec3d(*map(float, s)))
    T = Gf.Matrix4d().SetTranslate(Gf.Vec3d(*map(float, c)))
    return R * S * T * UsdGeom.Xformable(prim).GetLocalTransformation()


def place(st, prim, row: dict, turn: int, tint, detail: bool, cache) -> str:
    """Hide `prim` and reference the prototype beside it, fitted; tint (and with `detail` the scan's detail map) on the
    instance's own material. -> the new prim's path."""
    from pxr import Sdf, UsdGeom

    par = prim.GetParent()
    path = par.GetPath().AppendChild(PREFIX + prim.GetName())
    UsdGeom.Imageable(prim).CreateVisibilityAttr().Set(UsdGeom.Tokens.invisible)
    x = UsdGeom.Xform.Define(st, path)
    x.GetPrim().GetReferences().AddReference(f"{ASSET_REL}/{row['file']}")
    x.ClearXformOpOrder()
    x.AddTransformOp().Set(fit_matrix(prim, turn))
    sh = st.OverridePrim(path.AppendPath("mat/Shader"))
    sh.CreateAttribute("inputs:diffuse_tint", Sdf.ValueTypeNames.Color3f).Set(tuple(round(float(v), 4) for v in tint))
    if detail:
        a = sh.CreateAttribute("inputs:diffuse_texture", Sdf.ValueTypeNames.Asset)
        a.Set(Sdf.AssetPath(f"{ASSET_REL}/models/{row['model']}/detail.jpg"))
        a.SetMetadata("colorSpace", "sRGB")
    x.GetPrim().SetCustomDataByKey("exowatt:kit5", {"model": row["model"], "turn": int(turn), "replaces": prim.GetName()})
    return str(path)


def hide_labels(st, boxes: list) -> int:
    """Level 3's labels lying on a replaced prim's box (world, grown by LABEL_SNAP): made invisible. -> count."""
    from pxr import Usd, UsdGeom

    from .level3 import DECALS3

    np = _np()
    lab = st.GetPrimAtPath(DECALS3)
    if not lab or not boxes:
        return 0
    bb = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    n = 0
    for q in lab.GetChildren():
        if q.GetTypeName() != "Mesh":
            continue
        r = bb.ComputeWorldBound(q).ComputeAlignedRange()
        lo, hi = np.asarray(r.GetMin(), float), np.asarray(r.GetMax(), float)
        for a, b in boxes:
            if (lo >= a - LABEL_SNAP).all() and (hi <= b + LABEL_SNAP).all():
                UsdGeom.Imageable(q).CreateVisibilityAttr().Set(UsdGeom.Tokens.invisible)
                n += 1
                break
    return n


def mesh_layer(st, task: dict, tdir: Path) -> dict:
    """Module doc 2-4 on the edit target (after level 4's cartons). -> report."""
    from pxr import Usd, UsdGeom, UsdPhysics

    from .level3 import _overlap, _skip, regions

    np = _np()
    lib = models()
    bb = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    rep = {"items": [], "stock": [], "skipped": {}, "labels_hidden": 0, "neighbour_pairs": 0, "neighbour_same": 0}

    def skip(why):
        rep["skipped"][why] = rep["skipped"].get(why, 0) + 1

    def is_carton(q):
        rel = q.GetRelationship("material:binding")
        tg = [str(x) for x in rel.GetTargets()] if rel else []
        return bool(tg and tg[0].startswith(L4.LOOKS4 + "/"))

    jobs = []   # (prim, class, item?, colour)
    objs = L4._parse_objects(task)
    props = st.GetPrimAtPath("/World/Props")
    for prop in sorted(props.GetChildren() if props else [], key=lambda p: p.GetName()):
        text = L4.item_text(prop, objs)
        cls = classify(prop.GetName().replace("_", " ") + " " + (text or ""), part_words=False) if text else None
        if not cls or cls not in lib:
            continue
        body = L4.item_body(prop)
        if body is None:
            rep["items"].append({"item": prop.GetName(), "skipped": "no single-cube body"})
            continue
        if is_carton(body):
            rep["items"].append({"item": prop.GetName(), "skipped": "level-4 carton"})
            continue
        jobs.append((body, cls, True, L4._lin_colour(st, body) or (0.5, 0.5, 0.5)))
    com = L4.orb_comments(tdir)
    work = regions(task, WORK_MARGIN)
    top = st.GetPrimAtPath("/World/Setting")
    for q in (Usd.PrimRange(top) if top else []):
        if q.GetTypeName() != "Mesh" or q.HasAPI(UsdPhysics.CollisionAPI) or _skip(str(q.GetPath())):
            continue
        m = re.match(r"/World/Setting/([^/]+)/visual_(\d+)$", str(q.GetPath()))
        if not m:
            continue
        c = com.get((m.group(1), int(m.group(2))), ("", None, None))[0].split("#")[-1].strip()   # after a colour's '#'
        cls = classify(c)
        if not cls:
            continue
        if cls not in lib:
            skip(f"no model for class {cls}")
            continue
        if is_carton(q) or q.GetCustomDataByKey("exowatt:kit4"):
            skip("level-4 carton")
            continue
        r = bb.ComputeWorldBound(q).ComputeAlignedRange()
        lo, hi = np.asarray(r.GetMin(), float), np.asarray(r.GetMax(), float)
        if not ((hi - lo >= SIDES[0]).all() and (hi - lo <= SIDES[1]).all()):
            skip("size")
            continue
        if any(_overlap(list(lo), list(hi), a, b) for a, b in work):
            skip("work region")
            continue
        jobs.append((q, cls, False, None))
    placed = []   # (world lo, world hi, (model, turn))
    rng = random.Random(f"kit5:{task['id']}")
    for prim, cls, item, colour in jobs:
        bx = _local_box(prim)
        if bx is None:
            skip("no box")
            continue
        size = bx[1] * _scale_of(prim)
        r = bb.ComputeWorldBound(prim).ComputeAlignedRange()
        lo, hi = np.asarray(r.GetMin(), float), np.asarray(r.GetMax(), float)
        near = [k for a, b, k in placed if (np.maximum(lo, a) - np.minimum(hi, b) <= NEIGHBOUR_GAP).all()]
        h = int(hashlib.sha256(f"{task['id']}:{prim.GetPath()}".encode()).hexdigest(), 16)
        ch = choose(lib[cls], size, h, set(near))
        if ch is None:
            skip(f"too distorted ({cls})")
            continue
        row, turn = ch
        jit = 1.0 + rng.uniform(-TINT_JITTER, TINT_JITTER)
        if item:
            tint = [min(1.9, 2.0 * max(0.0, float(v)) * jit) for v in colour]
        else:
            tint = [jit] * 3
        path = place(st, prim, row, turn, tint, item, bb)
        placed.append((lo, hi, (row["model"], turn)))
        e = {"prim": str(prim.GetPath()), "class": cls, "model": row["model"], "turn": turn,
             "distortion": round(distortion(size, row["size_m"], turn), 3), "new": path}
        (rep["items"] if item else rep["stock"]).append(e)
    rep["labels_hidden"] = hide_labels(st, [(a, b) for a, b, _ in placed])
    for i in range(len(placed)):
        for j in range(i + 1, len(placed)):
            if (np.maximum(placed[i][0], placed[j][0]) - np.minimum(placed[i][1], placed[j][1]) <= NEIGHBOUR_GAP).all():
                rep["neighbour_pairs"] += 1
                rep["neighbour_same"] += int(placed[i][2] == placed[j][2])
    return rep


# ------------------------------------------------------------------------------------------------ build
def build_task(tdir: Path) -> dict:
    """Write tasks/<TID>/isaac/realism5.usda over the setting, level-2 and level-3 layers. -> report."""
    from pxr import Sdf, Usd

    tdir = Path(tdir)
    task = json.loads((tdir / "task.json").read_text())
    for p in ("realism.usda", "realism3.usda"):
        if not (tdir / "isaac" / p).exists():
            raise SystemExit(f"{tdir.name}: level 5 goes over the level-2 and level-3 layers (isaac/{p} missing)")
    bad = verify_assets()
    if bad:
        raise SystemExit(f"level 5: assets do not match their manifests: {bad[:5]}")
    out = (tdir / LAYER5).resolve()
    if out.exists():
        out.unlink()
    lay = Sdf.Layer.CreateNew(str(out))
    root = Sdf.Layer.CreateAnonymous(".usda")
    root.subLayerPaths = [str(out), str((tdir / "isaac" / "realism3.usda").resolve()),
                          str((tdir / "isaac" / "realism.usda").resolve()), str((tdir / "isaac" / "setting.usda").resolve())]
    st = Usd.Stage.Open(root)
    st.SetEditTarget(Usd.EditTarget(lay))
    rep = {"tid": task["id"], "key": key(), "light": light_layer(st, task), "cartons": L4.mesh_layer(st, task, tdir),
           "meshes": mesh_layer(st, task, tdir)}
    lay.documentation = (f"{task['id']} kit realism level 5 (tasks.kit.realism.level5, key {key()}): level 4's light and "
                         f"cartons, and real item meshes; render only")
    lay.Save()
    rep["sha256"] = realism5_sha(tdir)
    rep["bytes"] = out.stat().st_size
    return rep


def pin(tdir: Path, rep: dict) -> None:
    tj = Path(tdir) / "task.json"
    task = json.loads(tj.read_text())
    task.setdefault("scene_sha256", {})["realism5"] = rep["sha256"]
    task.setdefault("realism", {})["l5_key"] = rep["key"]
    tj.write_text(json.dumps(task, indent=1, ensure_ascii=False) + "\n")


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("tids", nargs="*")
    ap.add_argument("--tasks-root", default=str(ROOT))
    ap.add_argument("--no-pin", action="store_true")
    ap.add_argument("--key", action="store_true", help="print the level-5 key and exit")
    a = ap.parse_args(argv)
    if a.key:
        print(key())
        return 0
    try:
        import pxr  # noqa: F401
    except ImportError:
        if os.path.exists(ORB_PYTHON) and os.path.realpath(sys.executable) != os.path.realpath(ORB_PYTHON):
            os.execv(ORB_PYTHON, [ORB_PYTHON, "-m", "tasks.kit.realism.level5", *(argv or sys.argv[1:])])
        raise
    for t in a.tids:
        td = Path(a.tasks_root) / t
        rep = build_task(td)
        if not a.no_pin:
            pin(td, rep)
        print(json.dumps(rep, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
