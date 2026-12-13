"""Kit realism, dressing level 6 (D87 trial 1): an authored NVIDIA prop as a non-box hero, over level 4.

A task opts in with `"dressing_level": 6` in task.json. `python3 -m tasks.kit.realism.level6 <TID>` writes
`tasks/<TID>/isaac/realism6.usda` (over the setting, level-2 and level-3 layers), pins its sha256 in task.json
`scene_sha256.realism6` and records the key it was built with in `realism.l6_key`. `tasks.kit.stage` sublayers it over
the level-3 layer ONLY when the episode's kit params carry that key as `dressing` (the exam key tasks_kit.dressing); a
level-6 task without it is refused, never run at another level. Level 6 contains level 4: no `realism4.usda` is needed,
and the stage adds level 4's per-episode light variation and light transport for it as for a level-4 task.

The key is `kit6-<sha8>`: sha256 over this file, level5.py, level4.py, level3.py and the level-4, -5 and -6 asset
manifests (which pin every asset file's sha256; `verify_assets` refuses a file that does not match). Any change is a new
key value. Levels 1-5 are untouched by this file: their code paths, layers and keys stay as they are.

What level 6 does, the same for every task that opts in:

1. **Level 4, as it is** (level4.light_layer through level5.light_layer, and level4.mesh_layer): the room's light and the
   library cartons. A task that is a variant of another (task.json `variant_of`: a trial arm built from a committed
   task, D87) builds this part under its base task's id, so its level-4 opinions are exactly the base task's
   realism4.usda (the carton choices and tints hash the task id); `variant_diff` proves it on the layer.
2. **The hero.** The task's hero item (task.json `realism.l6_items`, default the routine's target
   `routine_cfg.target.name`) shows an authored NVIDIA prop (assets6: SimReady props, CC BY 4.0, one prototype file
   each, normalised to the unit cube, Z up, with their own PBR materials) instead of its own visuals: the model
   `realism.l6_items` names for it (a dict item -> model; D87's addendum: a plausible item the routine perceives,
   chosen by least distortion), else one of the item's class (CLASSES on the item's object text):
   - every collider-free visual mesh of the item is made invisible: its body (level4.item_body: the biggest box
     visual inside its one cube collider that fills at least half of it) and the print, bands and labels on it, which
     belong to a box, not to the prop;
   - the prototype is referenced beside the body, under the item's prim (so it moves with the rigid body), its
     transform mapping the unit cube onto exactly the body's own box (level5.fit_matrix: centred, Z up, turned about Z
     in quarter turns);
   - the prototype (the named one, else the class's) and turn are the least distorted over the four turns (level5.distortion: the
     spread of the per-axis log size ratios; ties by model name, then the smaller turn); one more than MAX_DISTORT from
     the box is never used, and an item with no usable model fails the build.
   - the prop keeps its own materials: no tint, no colour of the item's (the routine's colour cues are not used by a
     level-6 hero; a task whose routine reads the hero's colour should not opt in).
3. **Visual only.** No collider, rigid body, mass, physics material or collider transform changes; every added prim is
   render-only (`l6_*` under the hero's prim, with the prototype's meshes and materials). `python3 -m
   tasks.kit.realism.check <TID>` proves it on the composed episode stages and checks the fit (each axis within
   max(5 mm, 5 %), centred, inside the item's collider, every item visual hidden). Nothing is clamped or limited.

Needs pxr, numpy, PIL (the Orb venv): the CLI re-executes itself under ORB_PYTHON when the current python has no pxr.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

from . import ORB_PYTHON, ROOT
from . import level4 as L4
from . import level5 as L5

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets6"
LAYER6 = "isaac/realism6.usda"
KEY_FILES = ("level6.py", "level5.py", "level4.py", "level3.py", "assets4/manifest.json", "assets5/manifest.json",
             "assets6/manifest.json")
ASSET_REL = "../../kit/realism/assets6"           # from tasks/<TID>/isaac/
PREFIX = "l6_"
CD_KEY = "exowatt:kit6"

# class -> what names it in the item's object text (the first match wins); level 5's classes after the fan
CLASSES = (("fan", r"\b(cooling|desk|axial|shop|box|blower) fans?\b|\bfans?\b"),) + L5.CLASSES
MAX_DISTORT = L5.MAX_DISTORT
FIT_TOL_M, FIT_TOL_FRAC = L5.FIT_TOL_M, L5.FIT_TOL_FRAC
TURNS = L5.TURNS


def key() -> str:
    """The level-6 dressing key, `kit6-<sha8>` (an exam's `tasks_kit.dressing` value)."""
    h = hashlib.sha256()
    for f in KEY_FILES:
        h.update(f.encode())
        h.update(hashlib.sha256((HERE / f).read_bytes()).digest())
    return "kit6-" + h.hexdigest()[:8]


def task_key(task: dict) -> str | None:
    """The dressing key a level-3, -4, -5 or -6 task was built with (the value its cells must carry), else None."""
    if int(task.get("dressing_level") or 1) >= 6:
        return (task.get("realism") or {}).get("l6_key")
    return L5.task_key(task)


def realism6_sha(task_dir: Path) -> str | None:
    p = Path(task_dir) / LAYER6
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def manifest() -> dict:
    return json.loads((ASSETS / "manifest.json").read_text())


def verify_assets() -> list[str]:
    """Asset files (levels 4, 5 and 6) whose bytes do not match their manifests (empty = all good)."""
    bad = list(L5.verify_assets())
    for r in manifest()["files"]:
        p = ASSETS / r["file"]
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != r["sha256"]:
            bad.append("assets6/" + r["file"])
    return bad


def models() -> dict:
    """{class: [manifest rows of its models]} (sorted by name)."""
    out = {}
    for r in manifest()["files"]:
        if r.get("kind") == "model":
            out.setdefault(r["class"], []).append(r)
    return {k: sorted(v, key=lambda r: r["model"]) for k, v in out.items()}


def classify(text: str) -> str | None:
    for cls, rx in CLASSES:
        if text and re.search(rx, text, re.I):
            return cls
    return None


def choose(cls_models: list, size) -> tuple | None:
    """(model row, turn, distortion): the least distorted (model, turn) for a box of `size` (ties: model name, then the
    smaller turn); None when nothing is within MAX_DISTORT."""
    opts = sorted((round(L5.distortion(size, r["size_m"], t), 9), r["model"], t, r) for r in cls_models for t in TURNS)
    opts = [o for o in opts if o[0] <= MAX_DISTORT]
    return (opts[0][3], opts[0][2], opts[0][0]) if opts else None


def hero_names(task: dict) -> list[str]:
    r = (task.get("realism") or {}).get("l6_items")
    if r:
        return list(r)   # a list of items, or a dict item -> model (its keys)
    t = ((task.get("routine_cfg") or {}).get("target") or {}).get("name")
    return [t] if t else []


def hero_plan(st, task: dict) -> list[dict]:
    """Module doc 2's choices, on the stage before level 4 (level 4 turns a printed-board body into a carton, after
    which it is no longer a plain box): [{name, prop, body, class, row, turn, distortion, size, fit}]."""
    lib = models()
    byname = {r["model"]: r for rows in lib.values() for r in rows}
    named = (task.get("realism") or {}).get("l6_items")
    named = named if isinstance(named, dict) else {}
    objs = L4._parse_objects(task)
    plan = []
    for name in hero_names(task):
        prop = st.GetPrimAtPath(f"/World/Props/{name}")
        if not prop:
            raise SystemExit(f"{task['id']}: level-6 hero {name!r} is not a task item (/World/Props/{name})")
        if named.get(name):
            if named[name] not in byname:
                raise SystemExit(f"{task['id']}: level-6 hero {name!r}: no assets6 model {named[name]!r}")
            cls, cands = byname[named[name]]["class"], [byname[named[name]]]
        else:
            text = L4.item_text(prop, objs) or ""
            cls = classify(name.replace("_", " ") + " " + text)
            if not cls or cls not in lib:
                raise SystemExit(f"{task['id']}: level-6 hero {name!r}: no assets6 model for its class ({cls!r})")
            cands = lib[cls]
        body = L4.item_body(prop)
        if body is None:
            raise SystemExit(f"{task['id']}: level-6 hero {name!r} has no single-cube body")
        bx = L5._local_box(body)
        size = bx[1] * L5._scale_of(body)
        ch = choose(cands, size)
        if ch is None:
            raise SystemExit(f"{task['id']}: level-6 hero {name!r}: every {cls} model is more than MAX_DISTORT from its box")
        row, turn, dist = ch
        plan.append({"name": name, "prop": prop, "body": body.GetName(), "class": cls, "row": row, "turn": int(turn),
                     "distortion": dist, "size": size, "fit": L5.fit_matrix(body, turn)})
    if not plan:
        raise SystemExit(f"{task['id']}: level 6 found no hero (realism.l6_items or routine_cfg.target.name)")
    return plan


def hero_layer(st, plan: list[dict]) -> dict:
    """Module doc 2 on the edit target (after level 4), from hero_plan. -> report."""
    from pxr import UsdGeom, UsdPhysics

    rep = {"items": []}
    for h in plan:
        prop, row, turn, cls, name = h["prop"], h["row"], h["turn"], h["class"], h["name"]
        hidden = []
        for v in prop.GetChildren():
            if v.GetTypeName() == "Mesh" and not v.HasAPI(UsdPhysics.CollisionAPI):
                UsdGeom.Imageable(v).CreateVisibilityAttr().Set(UsdGeom.Tokens.invisible)
                hidden.append(v.GetName())
        path = prop.GetPath().AppendChild(PREFIX + h["body"])
        x = UsdGeom.Xform.Define(st, path)
        x.GetPrim().GetReferences().AddReference(f"{ASSET_REL}/{row['file']}")
        x.ClearXformOpOrder()
        x.AddTransformOp().Set(h["fit"])
        x.GetPrim().SetCustomDataByKey(CD_KEY, {"model": row["model"], "turn": turn, "replaces": h["body"],
                                                "hidden": hidden})
        rep["items"].append({"item": name, "class": cls, "model": row["model"], "turn": turn,
                             "distortion": round(h["distortion"], 3), "box_m": [round(float(v), 4) for v in h["size"]],
                             "model_size_m": row["size_m"], "hidden": hidden, "new": str(path)})
    return rep


def _base(task: dict) -> dict:
    """The task as level 4 sees it: a variant (`variant_of`) under its base task's id (module doc 1)."""
    v = task.get("variant_of")
    return {**task, "id": v} if v else task


# ------------------------------------------------------------------------------------------------ build
def build_task(tdir: Path) -> dict:
    """Write tasks/<TID>/isaac/realism6.usda over the setting, level-2 and level-3 layers. -> report."""
    from pxr import Sdf, Usd

    tdir = Path(tdir)
    task = json.loads((tdir / "task.json").read_text())
    for p in ("realism.usda", "realism3.usda"):
        if not (tdir / "isaac" / p).exists():
            raise SystemExit(f"{tdir.name}: level 6 goes over the level-2 and level-3 layers (isaac/{p} missing)")
    bad = verify_assets()
    if bad:
        raise SystemExit(f"level 6: assets do not match their manifests: {bad[:5]}")
    out = (tdir / LAYER6).resolve()
    if out.exists():
        out.unlink()
    lay = Sdf.Layer.CreateNew(str(out))
    root = Sdf.Layer.CreateAnonymous(".usda")
    root.subLayerPaths = [str(out), str((tdir / "isaac" / "realism3.usda").resolve()),
                          str((tdir / "isaac" / "realism.usda").resolve()), str((tdir / "isaac" / "setting.usda").resolve())]
    st = Usd.Stage.Open(root)
    st.SetEditTarget(Usd.EditTarget(lay))
    base = _base(task)
    plan = hero_plan(st, task)
    rep = {"tid": task["id"], "key": key(), "level4_as": base["id"], "light": L5.light_layer(st, base),
           "cartons": L4.mesh_layer(st, base, tdir), "hero": hero_layer(st, plan)}
    lay.documentation = (f"{task['id']} kit realism level 6 (tasks.kit.realism.level6, D87, key {key()}): level 4's light "
                         f"and cartons, and an authored prop as the hero; render only")
    lay.Save()
    rep["sha256"] = realism6_sha(tdir)
    rep["bytes"] = out.stat().st_size
    return rep


def pin(tdir: Path, rep: dict) -> None:
    tj = Path(tdir) / "task.json"
    task = json.loads(tj.read_text())
    task.setdefault("scene_sha256", {})["realism6"] = rep["sha256"]
    task.setdefault("realism", {})["l6_key"] = rep["key"]
    tj.write_text(json.dumps(task, indent=1, ensure_ascii=False) + "\n")


def variant_diff(tdir: Path, base_dir: Path) -> dict:
    """A variant's realism6.usda against its base task's realism4.usda, spec by spec: every base spec is in the variant
    with the same fields, and every other or changed spec is at or under a hero item's prim. -> {"ok", ...}."""
    from pxr import Sdf

    task = json.loads((Path(tdir) / "task.json").read_text())
    a = Sdf.Layer.FindOrOpen(str(Path(base_dir) / L4.LAYER4))
    b = Sdf.Layer.FindOrOpen(str(Path(tdir) / LAYER6))
    heroes = [Sdf.Path(f"/World/Props/{n}") for n in hero_names(task)]

    def specs(layer):
        out = {}

        def visit(path):
            spec = layer.GetObjectAtPath(path)
            if spec is None:
                return
            info = {k: repr(spec.GetInfo(k)) for k in spec.ListInfoKeys() if k not in ("documentation",)}
            out[str(path)] = info
        layer.Traverse(Sdf.Path.absoluteRootPath, visit)
        return out

    sa, sb = specs(a), specs(b)
    under = lambda p: any(Sdf.Path(p).HasPrefix(h) for h in heroes)  # noqa: E731
    outside = sorted(p for p in set(sa) | set(sb) if p != "/" and sa.get(p) != sb.get(p) and not under(p))
    root_a = {k: v for k, v in sa.get("/", {}).items()}
    root_b = {k: v for k, v in sb.get("/", {}).items()}
    hero_changed = sorted(p for p in set(sa) | set(sb) if under(p) and sa.get(p) != sb.get(p))
    return {"ok": not outside and root_a == root_b, "base_specs": len(sa), "variant_specs": len(sb),
            "differ_outside_hero": outside[:20], "n_outside": len(outside), "root_same": root_a == root_b,
            "hero_specs_changed_or_added": len(hero_changed)}


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("tids", nargs="*")
    ap.add_argument("--tasks-root", default=str(ROOT))
    ap.add_argument("--no-pin", action="store_true")
    ap.add_argument("--key", action="store_true", help="print the level-6 key and exit")
    a = ap.parse_args(argv)
    if a.key:
        print(key())
        return 0
    try:
        import pxr  # noqa: F401
    except ImportError:
        if os.path.exists(ORB_PYTHON) and os.path.realpath(sys.executable) != os.path.realpath(ORB_PYTHON):
            os.execv(ORB_PYTHON, [ORB_PYTHON, "-m", "tasks.kit.realism.level6", *(argv or sys.argv[1:])])
        raise
    for t in a.tids:
        td = Path(a.tasks_root) / t
        rep = build_task(td)
        if not a.no_pin:
            pin(td, rep)
        task = json.loads((td / "task.json").read_text())
        if task.get("variant_of"):
            rep["variant_diff"] = variant_diff(td, Path(a.tasks_root) / task["variant_of"])
        print(json.dumps(rep, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
