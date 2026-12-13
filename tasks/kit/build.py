"""Build a task's scene from its OrbLang source: MJCF + USD (Orb seams) and the Isaac setting layer the episodes run on.

    python3 -m tasks.kit.build <TID> [--orb /path/to/orb]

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
import re
import subprocess
import sys
import zlib
from pathlib import Path

from . import colour as COL
from . import textures as TX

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
    # lineage-12 world change (kit colour fault): Orb's colour looks carry the sRGB value in the linear diffuseColor;
    # decoded here, once, before finishes / texture_looks / the realism levels read it (tasks/kit/colour.py)
    linear_looks(stage)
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
    tj = json.loads((tdir / "task.json").read_text())
    if tj.get("insertion"):   # D99 family 1 only (tasks/kit/insertion.py): the fit's contact / rest offsets + CCD
        from . import insertion as INS   # noqa: PLC0415
        ins = tj["insertion"]
        INS.apply_contact(stage, list(ins["items"]), float(ins.get("contact_offset", INS.CONTACT_OFFSET_M)),
                          float(ins.get("rest_offset", INS.REST_OFFSET_M)))
    urls = dressing(stage, tj.get("dressing") or [], local=bool(tj.get("dressing_local")))
    tex = finishes(stage, dst, json.loads((tdir / "task.json").read_text()).get("finishes") or [])
    texture_looks(stage, tdir, tex)
    smooth_visuals(stage)
    if tj.get("articulated"):   # D99 family 3: the props' joints (tasks.kit.articulated); without the key nothing changes
        from .articulated import author   # noqa: PLC0415
        author(stage, tj)
    if tj.get("particles"):   # D99 family 2: particle media (tasks.kit.particles); without the key nothing changes
        from .particles import author as p_author   # noqa: PLC0415
        p_author(stage, tj)
    if tj.get("deformables"):   # D99 family 4: cloth and cables (tasks.kit.deformable); without the key nothing changes
        from .deformable import author as d_author   # noqa: PLC0415
        d_author(stage, tj)
    if tj.get("wiping"):   # D99 family 6: wiper / surface marks, contact reports, the pad's compliance (tasks.kit.wiping)
        from .wiping import author as wipe_author   # noqa: PLC0415
        print("wiping:", json.dumps(wipe_author(stage, tj)))
    # R21 (jh-l12-offsetfloor): the contact-offset floor on every collider that works through no clearance, after every
    # other collider author (their own offsets stay); task.json "offset_floor": false keeps the package as before
    from . import offsetfloor as OFL   # noqa: PLC0415
    print("offset floor:", json.dumps(OFL.apply(stage, tj)))
    # lineage-12 world change (jh-l12-tubes): Cylinder colliders become their faithful x100 convex hulls (PhysX's
    # convex-core cylinder misses contact against boxes thinner than 1 % of their largest side); after the floor, which
    # models analytic shapes only and must see the Cylinder; task.json "round_hull": false keeps the package as before
    from . import roundhull as RH   # noqa: PLC0415
    print("round hull:", json.dumps(RH.apply(stage, tj)))
    if tj.get("labdev"):   # L13 lot L3: the lab's own devices (tasks.kit.labdev), after the floor and the hulls (the lab
        from . import labdev as LD   # noqa: PLC0415 - assets keep their validated colliders); without the key nothing changes
        print("labdev:", json.dumps(LD.author(stage, tj, tdir)))
        t2 = json.loads((tdir / "task.json").read_text())
        t2["labdev_assets"] = tj["labdev_assets"]
        (tdir / "task.json").write_text(json.dumps(t2, indent=1) + "\n")
    for lname, spec in sorted(((ir.get("other") or {}).get("light") or {}).items()):
        _lux(stage, f"/World/Lights/{lname}", spec)
    dst.customLayerData = {"exowatt:task": tdir.name, "doc": f"tasks/{tdir.name} setting (tasks.kit.build from scene.orb); do not hand-edit",
                           COL.MARK_KEY: COL.MARK_VALUE}
    out.parent.mkdir(parents=True, exist_ok=True)
    txt = dst.ExportToString()
    out.write_text(txt)
    if tj.get("labdev"):   # the devices' placement, on the written layer (its relative asset references resolve there)
        from . import labdev as LD   # noqa: PLC0415
        hits = {d: h for d, h in LD.overlaps(Usd.Stage.Open(str(out))).items() if h}
        print("labdev overlaps:", json.dumps(hits)[:800])
        if hits and not tj.get("labdev_overlap_ok"):
            raise SystemExit(f"labdev: a device starts inside another collider (move it; AABB, > 1 mm): {json.dumps(hits)[:1500]}")
    if tj.get("dressing_local"):
        write_dressing_manifest(tdir, urls)


def linear_looks(stage, scope: str = "/World/SettingLooks") -> int:
    """Decode every Orb colour look's diffuseColor (an sRGB value, tasks/kit/colour.py) to linear, in place, and every
    finishes copy of one; a texture scale made from it (texture_looks) follows. -> how many looks changed. A look whose
    value is neither its name's sRGB colour nor its decode is refused (ColourError), never guessed."""
    from pxr import Gf, UsdShade

    root = stage.GetPrimAtPath(scope)
    n = 0
    if not root or not root.IsValid():
        return 0
    for prim in root.GetChildren():
        look = COL.look_name(prim.GetName())
        if prim.GetTypeName() != "Material" or look is None:
            continue
        sh = UsdShade.Shader(stage.GetPrimAtPath(f"{prim.GetPath()}/Shader"))
        if not sh or sh.GetIdAttr().Get() != "UsdPreviewSurface":
            continue
        dc = sh.GetInput("diffuseColor")
        v = dc.Get() if dc else None
        if v is None:
            continue
        lin, changed = COL.decode_look(look, v)
        if not changed:
            continue
        dc.Set(Gf.Vec3f(*lin))
        tx = stage.GetPrimAtPath(f"{prim.GetPath()}/tex")
        if tx and tx.IsValid():
            sc = UsdShade.Shader(tx).GetInput("scale")
            s = sc.Get() if sc else None
            if s is not None:
                c = Gf.Vec3f(*lin)
                sc.Set(Gf.Vec4f(c[0], c[1], c[2], s[3]))
        n += 1
    return n


FINISH_KEYS = {"roughness": "roughness", "metallic": "metallic", "clearcoat": "clearcoat",
               "clearcoat_roughness": "clearcoatRoughness", "specular": "specularColor"}


def finishes(stage, dst, rules: list[dict]) -> None:
    """Surface finishes (Orb gives every visual one plain colour at roughness 0.55): task.json `finishes`, in order,
    later rules win. A rule names `colors` ("#rrggbb": every visual of that colour, the shared material changes) and/or
    `items` (scene items: their visuals get their own copy of their material, `of_color` limits it to some colours),
    and sets `roughness`, `metallic`, `clearcoat`, `clearcoat_roughness`. Looks only: nothing physical changes."""
    from pxr import Sdf, Usd, UsdShade

    def shader(mpath: str):
        return stage.GetPrimAtPath(f"{mpath}/Shader")

    def setf(sh, rule):
        for k, a in FINISH_KEYS.items():
            if k in rule and k != "specular":
                attr = sh.GetAttribute(f"inputs:{a}")
                if not attr or not attr.IsValid():
                    attr = sh.CreateAttribute(f"inputs:{a}", Sdf.ValueTypeNames.Float)
                attr.Set(float(rule[k]))

    def cname(hexc: str) -> str:
        h = hexc.lstrip("#")
        return "c_{}_{}_{}_255".format(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

    tex: dict[str, tuple] = {}

    def settex(mpath: str, rule):
        if "texture" in rule:
            kind = rule["texture"]
            if kind != "none" and kind not in TX.KINDS:
                raise SystemExit(f"finishes: unknown texture {kind} (one of {sorted(TX.KINDS)} or none)")
            tex[mpath] = (kind, float(rule.get("texture_m") or TX.KINDS.get(kind, 1.0)))

    for k, rule in enumerate(rules):
        for hexc in rule.get("colors") or []:
            sh = shader(f"/World/SettingLooks/{cname(hexc)}")
            if not sh or not sh.IsValid():
                raise SystemExit(f"finishes[{k}]: no visual has colour {hexc}")
            setf(sh, rule)
            settex(f"/World/SettingLooks/{cname(hexc)}", rule)
        only = {cname(c) for c in rule.get("of_color") or []}
        for name in rule.get("items") or []:
            roots = [p for p in (f"/World/Setting/{name}", f"/World/Props/{name}") if stage.GetPrimAtPath(p).IsValid()]
            if not roots:
                raise SystemExit(f"finishes[{k}]: no item {name}")
            for q in Usd.PrimRange(stage.GetPrimAtPath(roots[0])):
                rel = q.GetRelationship("material:binding")
                if not rel or not rel.GetTargets():
                    continue
                src = str(rel.GetTargets()[0])
                base = src.rsplit("/", 1)[1]
                if only and base not in only:
                    continue
                mpath = f"/World/SettingLooks/{name}_{base}_f{k}"
                if not stage.GetPrimAtPath(mpath).IsValid():
                    Sdf.CopySpec(dst, src, dst, mpath)
                    m = stage.GetPrimAtPath(mpath)
                    m.GetAttribute("outputs:surface").SetConnections([Sdf.Path(f"{mpath}/Shader.outputs:surface")])
                    setf(shader(mpath), rule)
                    settex(mpath, rule)
                rel.SetTargets([Sdf.Path(mpath)])
    return tex


ASSET_BASE = os.environ.get("JH_FT_ASSET_BASE", "https://omniverse-content-production.s3-us-west-2.amazonaws.com/Assets")
ASSET_ROOTS = {   # NVIDIA Isaac Sim 6.1 / SimReady content (the lab's own scenes reference the same library)
    "wh": "Isaac/6.1/Isaac/Environments/Simple_Warehouse/Props",
    "office": "Isaac/6.1/Isaac/Environments/Office/Props",
    "hospital": "Isaac/6.1/Isaac/Environments/Hospital/Props",
    "props": "Isaac/6.1/Isaac/Props",
    "simready": "simready_content/common_assets/props",
}


ASSET_CACHE = Path(os.environ.get("JH_FT_ASSET_CACHE", "/data/jane-hegemon/cache/ft-assets"))


def _asset_physics(url: str) -> list[tuple[str, set]]:
    """[(prim path relative to the model's default prim, {"collision", "rigid"})] of a library model (its .usd is fetched
    once into ASSET_CACHE; textures are not)."""
    from pxr import Usd, UsdPhysics

    f = ASSET_CACHE / url.split("://", 1)[1]
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".part")
        subprocess.run(["curl", "-sfL", "--max-time", "120", "-o", str(tmp), url], check=True)
        tmp.rename(f)
    st = Usd.Stage.Open(str(f))
    root = st.GetDefaultPrim()
    out = []
    for q in Usd.PrimRange(root):
        kinds = set()
        if q.HasAPI(UsdPhysics.CollisionAPI):
            kinds.add("collision")
        if q.HasAPI(UsdPhysics.RigidBodyAPI):
            kinds.add("rigid")
        if kinds:
            out.append((str(q.GetPath().MakeRelativePath(root.GetPath())), kinds))
    return out


def _fetch_cached(url: str) -> Path:
    f = ASSET_CACHE / url.split("://", 1)[1]
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(f.suffix + ".part")
        subprocess.run(["curl", "-sfL", "--max-time", "120", "-o", str(tmp), url], check=True)
        tmp.rename(f)
    return f


def asset_files(url: str) -> list[str]:
    """Every file a library model needs, as URLs: the .usd and, recursively, its sublayers, references, payloads and
    asset-valued attributes (textures, MDL modules beside it). Core MDL modules (a bare `OmniPBR.mdl`) are built in."""
    from urllib.parse import urljoin

    from pxr import Sdf

    seen, order = set(), []

    def deps(path: Path) -> set:
        lay = Sdf.Layer.FindOrOpen(str(path))
        out = set(lay.subLayerPaths) if lay is not None else set()

        def visit(sp):
            spec = lay.GetObjectAtPath(sp)
            if isinstance(spec, Sdf.PrimSpec):
                for lst in (spec.referenceList, spec.payloadList):
                    for it in [*lst.prependedItems, *lst.appendedItems, *lst.explicitItems, *lst.addedItems]:
                        if it.assetPath:
                            out.add(it.assetPath)
            elif isinstance(spec, Sdf.AttributeSpec):
                v = spec.default
                vals = [v] if isinstance(v, Sdf.AssetPath) else (list(v) if hasattr(v, "__len__") and not isinstance(v, str) else [])
                out.update(x.path for x in vals if isinstance(x, Sdf.AssetPath) and x.path)

        if lay is not None:
            lay.Traverse(Sdf.Path.absoluteRootPath, visit)
        return out

    def crawl(u: str) -> None:
        if u in seen:
            return
        seen.add(u)
        f = _fetch_cached(u)
        order.append(u)
        if f.suffix in (".usd", ".usda", ".usdc"):
            for d in sorted(deps(f)):
                if d.endswith(".mdl") and "/" not in d:
                    continue
                crawl(urljoin(u, d))
        elif f.suffix == ".mdl":   # its relative module imports (`using .::OmniUe4Base import *;`) sit beside it
            for m in sorted(set(re.findall(r"^\s*(?:using|import)\s+\.::(\w+)", f.read_text(errors="replace"), re.M))):
                crawl(urljoin(u, f"{m}.mdl"))

    crawl(url)
    return order


def write_dressing_manifest(tdir: Path, urls: list[str]) -> None:
    """isaac/dressing.json: every file the task's dressing models need, pinned by sha256 (tasks.kit.dressing)."""
    import hashlib

    files = {}
    for u in urls:
        for f in asset_files(u):
            rel = f[len(ASSET_BASE) + 1:]
            p = _fetch_cached(f)
            files[rel] = {"path": rel, "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "size": p.stat().st_size}
    doc = {"doc": "tasks.kit.dressing: the dressing models' files, fetched on the box into the asset mirror; not committed",
           "base": ASSET_BASE, "files": [files[k] for k in sorted(files)]}
    (tdir / "isaac" / "dressing.json").write_text(json.dumps(doc, indent=1) + "\n")


def dressing(stage, items: list[dict], local: bool = False) -> list[str]:
    """Set dressing (task.json `dressing`): real product and fixture models referenced from the asset library, placed
    outside every work region (racking, pallets, cartons, totes, signs, a fire extinguisher...). Static: their own
    colliders and rigid bodies are switched off (looks only, never an obstacle); they never enter the MJCF. Each entry:
    {"asset": "<root>:<name>" (ASSET_ROOTS) or a full URL, "at": [x, y, z], "yaw_deg", "rpy_deg", "scale"}.
    local (task.json `dressing_local`): reference `./dressing/<path under ASSET_BASE>` (tasks.kit.dressing's mirror)
    instead of the URL, which the episode server cannot open. -> the models' URLs."""
    import re as _re

    from pxr import Gf, Sdf, UsdGeom

    if not items:
        return []
    urls = []
    UsdGeom.Xform.Define(stage, "/World/Setting/dressing")
    for k, d in enumerate(items):
        a = str(d["asset"])
        if "://" in a:
            url = a
        else:
            root, name = a.split(":", 1)
            url = f"{ASSET_BASE}/{ASSET_ROOTS[root]}/{name}" + ("" if name.endswith((".usd", ".usda", ".usdc")) else ".usd")
        nm = _re.sub(r"[^A-Za-z0-9_]", "_", url.rsplit("/", 1)[1].rsplit(".", 1)[0])
        x = UsdGeom.Xform.Define(stage, f"/World/Setting/dressing/d{k:02d}_{nm}")
        prim = x.GetPrim()
        urls.append(url)
        prim.GetReferences().AddReference(f"./dressing/{url[len(ASSET_BASE) + 1:]}" if local and url.startswith(ASSET_BASE) else url)
        # looks only: every collider and rigid body of the model is switched off (it is dressing, never an obstacle)
        for rel, kinds in _asset_physics(url):
            q = stage.OverridePrim(prim.GetPath().AppendPath(rel)) if rel != "." else prim
            if "collision" in kinds:
                q.CreateAttribute("physics:collisionEnabled", Sdf.ValueTypeNames.Bool).Set(False)
            if "rigid" in kinds:
                q.CreateAttribute("physics:rigidBodyEnabled", Sdf.ValueTypeNames.Bool).Set(False)
        x.AddTranslateOp().Set(Gf.Vec3d(*[float(v) for v in d.get("at", [0, 0, 0])]))
        rpy = d.get("rpy_deg") or [0.0, 0.0, float(d.get("yaw_deg", 0.0))]
        x.AddRotateXYZOp().Set(Gf.Vec3f(*[float(v) for v in rpy]))
        sc = d.get("scale")
        if sc is not None:
            x.AddScaleOp().Set(Gf.Vec3f(*([float(sc)] * 3 if not isinstance(sc, list) else [float(v) for v in sc])))
    return urls


def texture_looks(stage, tdir: Path, tex: dict) -> None:
    """Every setting material gets a texture kind (task.json finishes `texture`, default grime; `none` = flat): its
    diffuse colour becomes colour x the kind's albedo map, its roughness the configured one +- 0.1 from the map's alpha.
    The maps are written to isaac/textures/ (committed with setting.usda). The tile size (metres) is recorded on the
    material for the UVs smooth_visuals writes."""
    from pxr import Gf, Sdf, UsdShade

    used = set()
    for prim in stage.GetPrimAtPath("/World/SettingLooks").GetChildren():
        mpath = str(prim.GetPath())
        if prim.GetTypeName() != "Material" or prim.GetName().startswith("phys_"):
            continue
        kind, tile = tex.get(mpath, ("grime", TX.KINDS["grime"]))
        if kind == "none":
            continue
        sh = UsdShade.Shader(stage.GetPrimAtPath(f"{mpath}/Shader"))
        if not sh:
            continue
        dc = sh.GetInput("diffuseColor")
        c = dc.Get() if dc else None
        c = Gf.Vec3f(c) if c is not None else Gf.Vec3f(0.5, 0.5, 0.5)
        ri = sh.GetInput("roughness")
        r = float(ri.Get()) if ri and ri.Get() is not None else 0.55
        met = sh.GetInput("metallic")
        amp = 0.25 if (met and (met.Get() or 0) > 0.3) else 0.2
        rd = UsdShade.Shader.Define(stage, f"{mpath}/st")
        rd.CreateIdAttr("UsdPrimvarReader_float2")
        rd.CreateInput("varname", Sdf.ValueTypeNames.Token).Set("st")
        rd.CreateOutput("result", Sdf.ValueTypeNames.Float2)
        tx = UsdShade.Shader.Define(stage, f"{mpath}/tex")
        tx.CreateIdAttr("UsdUVTexture")
        tx.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath(f"./textures/{kind}.png"))
        tx.CreateInput("st", Sdf.ValueTypeNames.Float2).ConnectToSource(rd.ConnectableAPI(), "result")
        tx.CreateInput("wrapS", Sdf.ValueTypeNames.Token).Set("repeat")
        tx.CreateInput("wrapT", Sdf.ValueTypeNames.Token).Set("repeat")
        tx.CreateInput("sourceColorSpace", Sdf.ValueTypeNames.Token).Set("raw")
        tx.CreateInput("scale", Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(c[0], c[1], c[2], amp))
        tx.CreateInput("bias", Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(0, 0, 0, max(r - amp / 2, 0.0)))
        tx.CreateOutput("rgb", Sdf.ValueTypeNames.Float3)
        tx.CreateOutput("a", Sdf.ValueTypeNames.Float)
        sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).ConnectToSource(tx.ConnectableAPI(), "rgb")
        sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).ConnectToSource(tx.ConnectableAPI(), "a")
        prim.SetCustomDataByKey("exowatt:tile_m", float(tile))
        used.add(kind)
    for kind in sorted(used):
        TX.write(kind, tdir / "isaac" / "textures")


def _cyl_mesh(radius: float, height: float, axis: str, n: int = 96):
    """A closed cylinder as a mesh: n sides with smooth (radial) normals, flat caps."""
    pts, idx, cnt, nrm = [], [], [], []
    h = height / 2
    ring = [(math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n)]
    for c, sn in ring:
        pts.append((radius * c, radius * sn, -h))
    for c, sn in ring:
        pts.append((radius * c, radius * sn, h))
    pts += [(0.0, 0.0, -h), (0.0, 0.0, h)]
    bc, tc = 2 * n, 2 * n + 1
    st = []
    arc = 2 * math.pi * radius / n
    for i in range(n):
        j = (i + 1) % n
        idx += [i, j, n + j, n + i]
        cnt.append(4)
        nrm += [(ring[i][0], ring[i][1], 0.0), (ring[j][0], ring[j][1], 0.0), (ring[j][0], ring[j][1], 0.0),
                (ring[i][0], ring[i][1], 0.0)]
        st += [(i * arc, -h), ((i + 1) * arc, -h), ((i + 1) * arc, h), (i * arc, h)]
    for i in range(n):
        j = (i + 1) % n
        idx += [bc, j, i]
        cnt.append(3)
        nrm += [(0.0, 0.0, -1.0)] * 3
        st += [(0.0, 0.0), (pts[j][0], pts[j][1]), (pts[i][0], pts[i][1])]
        idx += [tc, n + i, n + j]
        cnt.append(3)
        nrm += [(0.0, 0.0, 1.0)] * 3
        st += [(0.0, 0.0), (pts[i][0], pts[i][1]), (pts[j][0], pts[j][1])]
    perm = {"Z": lambda v: v, "X": lambda v: (v[2], v[0], v[1]), "Y": lambda v: (v[1], v[2], v[0])}[axis]
    return [perm(v) for v in pts], idx, cnt, [perm(v) for v in nrm], st


def _rbox_mesh(size, r: float):
    """A box with rounded edges and corners (radius r) as a mesh: each face a grid whose outer rows (at 0.3 r and r
    from the edge) wrap the rounding; smooth normals. A real part's edges catch light; a primitive's knife edges do
    not."""
    H = [float(v) / 2 for v in size]
    inner = [max(h - r, 0.0) for h in H]

    def coords(h):
        if r <= 0:
            return [-h, h]
        c = {-h, -h + 0.3 * r, -h + r, h - r, h - 0.3 * r, h}
        return sorted(x for x in c if -h <= x <= h)

    pts, nrm, idx, cnt, st = [], [], [], [], []
    face = [0, 1, 2, 1.0]

    def put(c):
        st.append((c[face[0]], c[face[1]]))
        q = [min(max(c[i], -inner[i]), inner[i]) for i in range(3)]
        d = [c[i] - q[i] for i in range(3)]
        L = math.sqrt(sum(x * x for x in d))
        if L < 1e-12:   # a flat face (r = 0): the face's own normal
            nv = tuple(float(i == face[2]) * face[3] for i in range(3))
        else:
            nv = tuple(x / L for x in d)
        pts.append(tuple(q[i] + r * nv[i] for i in range(3)))
        nrm.append(nv)
        return len(pts) - 1

    for ax in range(3):
        for sgn in (-1.0, 1.0):
            u, v = [a for a in range(3) if a != ax]
            face[0], face[1], face[2], face[3] = u, v, ax, sgn
            cu, cv = coords(H[u]), coords(H[v])
            grid = []
            for a in cu:
                row = []
                for b in cv:
                    c = [0.0, 0.0, 0.0]
                    c[ax], c[u], c[v] = sgn * H[ax], a, b
                    row.append(put(c))
                grid.append(row)
            for i in range(len(cu) - 1):
                for j in range(len(cv) - 1):
                    q = [grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]]
                    if (sgn > 0) != ((u, v) in ((0, 1), (1, 2), (2, 0))):
                        q = q[::-1]
                    idx += q
                    cnt.append(4)
    return pts, idx, cnt, nrm, st


def smooth_visuals(stage) -> None:
    """Visual cylinders become 96-sided meshes (the renderer's implicit cylinders are visibly faceted close up);
    visual boxes become meshes with rounded edges (r = min(3 mm, a fifth of their thinnest side)). Both carry UVs
    (primvars:st in tiles of their material's texture, offset per prim so equal parts do not repeat the pattern).
    Collision shapes are not touched: nothing physical changes."""
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, Vt

    for prim in list(stage.Traverse()):
        tn = prim.GetTypeName()
        if tn not in ("Cylinder", "Cube") or prim.HasAPI(UsdPhysics.CollisionAPI):
            continue
        if not str(prim.GetPath()).startswith(("/World/Setting", "/World/Props")):
            continue
        if tn == "Cylinder":
            g = UsdGeom.Cylinder(prim)
            rad, hgt = float(g.GetRadiusAttr().Get() or 1.0), float(g.GetHeightAttr().Get() or 2.0)
            axis = str(g.GetAxisAttr().Get() or "Z")
            pts, idx, cnt, nrm, st = _cyl_mesh(rad, hgt, axis, n=max(16, min(96, int(2 * math.pi * rad / 0.003))))
            props = ("radius", "height", "axis", "extent")
        else:
            g = UsdGeom.Cube(prim)
            size = float(g.GetSizeAttr().Get() or 2.0)
            # the cube's scale op carries the box's extents
            sc = Gf.Vec3d(1, 1, 1)
            for op in UsdGeom.Xformable(prim).GetOrderedXformOps():
                if op.GetOpType() == UsdGeom.XformOp.TypeScale:
                    sc = Gf.Vec3d(op.Get())
            dims = [size * abs(sc[i]) for i in range(3)]
            r = min(0.003, min(dims) / 5) if min(dims) >= 0.004 else 0.0   # labels, tape, print: flat
            # author the rounded box in the cube's unit frame: divide by the scale so the scale op still applies
            pts, idx, cnt, nrm, st = _rbox_mesh(dims, r)
            pts = [(p[0] / max(abs(sc[0]), 1e-9), p[1] / max(abs(sc[1]), 1e-9), p[2] / max(abs(sc[2]), 1e-9)) for p in pts]
            nrm = [(n[0] * sc[0], n[1] * sc[1], n[2] * sc[2]) for n in nrm]
            nrm = [tuple(c / (math.sqrt(sum(x * x for x in n)) or 1.0) for c in n) for n in nrm]
            props = ("size", "extent")
        for a in props:
            if prim.HasAttribute(a):
                prim.RemoveProperty(a)
        prim.SetTypeName("Mesh")
        mesh = UsdGeom.Mesh(prim)
        mesh.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(*p) for p in pts]))
        mesh.CreateFaceVertexIndicesAttr(Vt.IntArray(idx))
        mesh.CreateFaceVertexCountsAttr(Vt.IntArray(cnt))
        mesh.CreateSubdivisionSchemeAttr("none")
        if tn == "Cylinder":
            na = mesh.CreateNormalsAttr(Vt.Vec3fArray([Gf.Vec3f(*n) for n in nrm]))
            mesh.SetNormalsInterpolation(UsdGeom.Tokens.faceVarying)
        else:
            mesh.CreateNormalsAttr(Vt.Vec3fArray([Gf.Vec3f(*n) for n in nrm]))
            mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
        tile, off = 1.0, (zlib.crc32(str(prim.GetPath()).encode()) % 997) / 997.0
        rel = prim.GetRelationship("material:binding")
        if rel and rel.GetTargets():
            m = stage.GetPrimAtPath(rel.GetTargets()[0])
            if m and m.IsValid():
                tile = float(m.GetCustomDataByKey("exowatt:tile_m") or 1.0)
        pv = UsdGeom.PrimvarsAPI(prim).CreatePrimvar(
            "st", Sdf.ValueTypeNames.TexCoord2fArray,
            UsdGeom.Tokens.faceVarying if tn == "Cylinder" else UsdGeom.Tokens.vertex)
        pv.Set(Vt.Vec2fArray([Gf.Vec2f(a / tile + off, b / tile + 0.37 * off) for a, b in st]))
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; zs = [p[2] for p in pts]
        mesh.CreateExtentAttr(Vt.Vec3fArray([Gf.Vec3f(min(xs), min(ys), min(zs)), Gf.Vec3f(max(xs), max(ys), max(zs))]))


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
