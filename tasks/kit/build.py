"""Build a task's scene from its OrbLang source: MJCF + USD (Orb seams) and the Isaac setting layer the episodes run on.

    python3 -m tasks.kit.build T301 [--orb /path/to/orb]

1. `orb validate`, `orb apply --seam mujoco --seam usd`, `orb ir` in tasks/<TID>/ -> build/{mujoco/scene.xml, usd/scene.usda,
   ir.json} (git-ignored, as orb/lab-p4a; sim/README.md).
2. tasks/<TID>/isaac/setting.usda (committed: the box bundle carries it, so a box never needs Orb): the Orb USD's
   setting with the bench taken out, Z up (Orb's /Scene/World is already the Orb frame), every static item under
   /World/Setting, every dynamic one (Orb `body = "dynamic"`) under /World/Props/<item> as a PhysX rigid body
   (Orb's USD seam authors bodies kinematic, for viewing; here they are dynamic), each part's PhysX material from its
   Orb part attributes (mu_static / mu_dynamic / restitution), the task's `light` blocks as UsdLux lights under
   /World/Lights (photometric: a rect/disk emitter's luminance = lumens / (pi x area), a sphere's = lumens /
   (4 pi^2 r^2)), Orb's default sun/sky, physics scene and viewing camera dropped. The robot is NOT in it: each
   episode's stage (tasks.kit.stage) references the lab's own OpenYAM cell (robots/openyam_cell.usda) at /World/Bench,
   which the Isaac backend drives, and adds the lab's GPU physics scene and camera exposure.
3. task.json scene_sha256 = {mjcf: the MJCF + assets, usd: Orb's USD, isaac: setting.usda}.

Needs pxr (usd-core): runs itself under the Orb venv's python when the current one has none (ORB_PYTHON).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORB = os.environ.get("ORB", "/data/jane-hegemon/orbsrc/orb-venv/bin/orb")
ORB_PYTHON = os.environ.get("ORB_PYTHON", "/data/jane-hegemon/orbsrc/orb-venv/bin/python")
DROP = ("physicsScene", "sun", "sky", "overview", "Looks")


def orb(args: list[str], cwd: Path, timeout: int = 600) -> str:
    p = subprocess.run(["timeout", str(timeout), ORB, *args], cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                       timeout=timeout + 30)
    if p.returncode != 0:
        raise SystemExit(f"orb {' '.join(args)} rc={p.returncode}: {(p.stderr or p.stdout)[-2000:]}")
    return p.stdout


def mjcf_sha(build: Path) -> str:
    x = build / "mujoco" / "scene.xml"
    h = hashlib.sha256(x.read_bytes())
    for f in sorted((x.parent / "assets").glob("*")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def _lux(stage, path: str, spec: dict):
    from pxr import Gf, UsdGeom, UsdLux

    kind = spec.get("kind", "rect")
    at = spec.get("at") or [0, 0, 0]
    if kind == "rect":
        w, h = spec["size"]
        L = UsdLux.RectLight.Define(stage, path)
        L.CreateWidthAttr(float(w))
        L.CreateHeightAttr(float(h))
        nits = float(spec["lumens"]) / (math.pi * w * h)
    elif kind == "disk":
        r = float(spec["radius"])
        L = UsdLux.DiskLight.Define(stage, path)
        L.CreateRadiusAttr(r)
        nits = float(spec["lumens"]) / (math.pi * math.pi * r * r)
    elif kind == "sphere":
        r = float(spec["radius"])
        L = UsdLux.SphereLight.Define(stage, path)
        L.CreateRadiusAttr(r)
        nits = float(spec["lumens"]) / (4 * math.pi * math.pi * r * r)
    elif kind == "dome":
        L = UsdLux.DomeLight.Define(stage, path)
        nits = float(spec.get("intensity", 30))
    elif kind == "distant":
        L = UsdLux.DistantLight.Define(stage, path)
        L.CreateAngleAttr(float(spec.get("angle_deg", 0.53)))
        nits = float(spec.get("intensity", 3000))
    else:
        raise SystemExit(f"light {path}: unknown kind {kind!r}")
    L.CreateIntensityAttr(round(nits, 2))
    L.CreateNormalizeAttr(False)
    if spec.get("cct"):
        L.CreateEnableColorTemperatureAttr(True)
        L.CreateColorTemperatureAttr(float(spec["cct"]))
    if spec.get("color"):
        L.CreateColorAttr(Gf.Vec3f(*[float(c) for c in spec["color"]]))
    if spec.get("cone_deg") is not None:
        sh = UsdLux.ShapingAPI.Apply(L.GetPrim())
        sh.CreateShapingConeAngleAttr(float(spec["cone_deg"]))
        sh.CreateShapingConeSoftnessAttr(float(spec.get("cone_softness", 0.3)))
    prim = L.GetPrim()
    prim.CreateAttribute("exowatt:lumens", __import__("pxr").Sdf.ValueTypeNames.Float).Set(float(spec.get("lumens", 0)))
    xf = UsdGeom.Xformable(prim)
    xf.AddTranslateOp().Set(Gf.Vec3d(*[float(v) for v in at]))
    # a rect / disk emits along its local -Z (down) by default; `aim_rpy_deg` tilts it (a wall-washer, a low sun)
    if spec.get("aim_rpy_deg"):
        xf.AddRotateXYZOp().Set(Gf.Vec3f(*[float(v) for v in spec["aim_rpy_deg"]]))
    return L


def setting_layer(tdir: Path, ir: dict, out: Path) -> None:
    from pxr import Sdf, Usd, UsdGeom, UsdPhysics, UsdShade

    src = Sdf.Layer.FindOrOpen(str(tdir / "build" / "usd" / "scene.usda"))
    if src is None:
        raise SystemExit("no build/usd/scene.usda")
    items = (ir.get("items") or {})
    parts = ir.get("parts") or {}
    dst = Sdf.Layer.CreateAnonymous(".usda")
    stage = Usd.Stage.Open(dst)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdPhysics.SetStageKilogramsPerUnit(stage, 1.0)
    world = UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(world.GetPrim())
    for p in ("/World/Setting", "/World/Props", "/World/Lights", "/World/SettingLooks"):
        UsdGeom.Xform.Define(stage, p) if p != "/World/SettingLooks" else UsdGeom.Scope.Define(stage, p)
    # Looks (visual materials) first: the copied items bind them
    Sdf.CopySpec(src, "/Scene/World/Looks", dst, "/World/SettingLooks")
    root = src.GetPrimAtPath("/Scene/World")
    moved = {}
    for child in root.nameChildren:
        name = child.name
        if name in DROP or name.startswith("bench_"):
            continue
        it = items.get(name) or {}
        dynamic = (it.get("body") == "dynamic") or "PhysicsRigidBodyAPI" in str(child.GetInfo("apiSchemas"))
        dpath = f"/World/Props/{name}" if dynamic else f"/World/Setting/{name}"
        Sdf.CopySpec(src, child.path, dst, dpath)
        moved[name] = (dpath, dynamic, it)
    # retarget material bindings /Scene/World/Looks/... -> /World/SettingLooks/...
    for prim in stage.Traverse():
        for rel in prim.GetRelationships():
            tg = rel.GetTargets()
            if any(str(t).startswith("/Scene/World/Looks") for t in tg):
                rel.SetTargets([Sdf.Path(str(t).replace("/Scene/World/Looks", "/World/SettingLooks", 1)) for t in tg])
    # PhysX materials per part (Orb part attributes), bound to every collider of the item; dynamic bodies made dynamic
    for name, (dpath, dynamic, it) in moved.items():
        of = str(it.get("of") or "")
        pa = parts.get(of.split(".", 1)[1] if of.startswith("part.") else of) or {}
        prim = stage.GetPrimAtPath(dpath)
        if dynamic:
            UsdPhysics.RigidBodyAPI.Apply(prim)
            a = prim.GetAttribute("physics:kinematicEnabled")
            if a and a.IsValid():
                a.Set(False)
        mu_s = pa.get("mu_static")
        if mu_s is None:
            continue
        mpath = f"/World/SettingLooks/phys_{name}"
        mat = UsdShade.Material.Define(stage, mpath)
        pm = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
        pm.CreateStaticFrictionAttr(float(_num(mu_s)))
        pm.CreateDynamicFrictionAttr(float(_num(pa.get("mu_dynamic", mu_s))))
        pm.CreateRestitutionAttr(float(_num(pa.get("restitution", 0.0))))
        for q in Usd.PrimRange(prim):
            if q.HasAPI(UsdPhysics.CollisionAPI):
                UsdShade.MaterialBindingAPI.Apply(q).Bind(mat, UsdShade.Tokens.weakerThanDescendants, "physics")
    for lname, spec in sorted(((ir.get("other") or {}).get("light") or {}).items()):
        _lux(stage, f"/World/Lights/{lname}", spec)
    dst.customLayerData = {"exowatt:task": tdir.name, "doc": f"tasks/{tdir.name} setting (tasks.kit.build from scene.orb); do not hand-edit"}
    out.parent.mkdir(parents=True, exist_ok=True)
    txt = dst.ExportToString()
    out.write_text(txt)


def _num(v):
    """IR quantities may be plain numbers or {value, unit} objects."""
    if isinstance(v, dict):
        return v.get("value", v.get("v"))
    return v


def build(tid: str) -> dict:
    tdir = ROOT / tid
    orb(["validate", "."], tdir, 300)
    orb(["apply", ".", "--seam", "mujoco", "--seam", "usd"], tdir, 900)
    ir_txt = orb(["ir", "."], tdir, 300)
    (tdir / "build" / "ir.json").write_text(ir_txt)
    ir = json.loads(ir_txt)
    setting = tdir / "isaac" / "setting.usda"
    setting_layer(tdir, ir, setting)
    sha = {"mjcf": mjcf_sha(tdir / "build"), "usd": hashlib.sha256((tdir / "build" / "usd" / "scene.usda").read_bytes()).hexdigest(),
           "isaac": hashlib.sha256(setting.read_bytes()).hexdigest()}
    tj = tdir / "task.json"
    t = json.loads(tj.read_text())
    t["scene_sha256"] = sha
    tj.write_text(json.dumps(t, indent=1) + "\n")
    return sha


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tid", nargs="+")
    a = ap.parse_args(argv)
    try:
        import pxr  # noqa: F401
    except ImportError:
        os.execv(ORB_PYTHON, [ORB_PYTHON, "-m", "tasks.kit.build", *a.tid])
    for tid in a.tid:
        print(tid, json.dumps(build(tid)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
