"""Kit realism, dressing level 4: the room's light and real carton meshes, over level 3.

A task opts in with `"dressing_level": 4` in task.json (levels 2 and 3 stay as built: level 4 goes over the level-3
layer). `python3 -m tasks.kit.realism.level4 <TID>` writes `tasks/<TID>/isaac/realism4.usda`, pins its sha256 in
task.json `scene_sha256.realism4` and records the key it was built with in `realism.l4_key` (and the parts, `l4_parts`).
`tasks.kit.stage` sublayers it over the level-3 layer ONLY when the episode's kit params carry that key as `dressing`
(the exam key `tasks_kit.dressing`); a level-4 task without it is refused, never run at another level.

The key is `kit4-<sha8>`: sha256 over this file, level3.py (the layer under it) and assets4/manifest.json (which pins
the sha256 of every asset file; `verify_assets` refuses a file that does not match). Any change is a new key value.

What level 4 does, the same for every task that opts in (from what lit rooms and stock look like, never tuned on a
canary):

**Light** (part `light`):
1. **The room around the cell (image-based light).** The setting's dome light (Orb's near-black `ambient`, 0.03 nit)
   becomes a photographed room of the task's kind of site (a Poly Haven CC0 indoor HDRI per site profile,
   SITE_HDRI), so reflections and the light from beyond the modelled room come from a real room. Its brightness is
   not chosen by eye: it is the light the task's own rig would leave on that room's surfaces, L = rho x E / pi with
   E = the rig's total lumens (the Orb lights' `exowatt:lumens`, i.e. what the task's lighting text specifies) over the
   area of the room's surfaces (the setting's bounding box: floor, ceiling and walls; at least 2.6 m high) and
   rho = 0.3 (a working room's mean reflectance); the HDRI is normalised to mean luminance 1 and its own tint is
   neutralised, so it carries the rig's colour (the lumen-weighted mean colour temperature, in mired). A night or
   after-hours scene therefore gets a dark surround, a lit hall a lit one.
2. **Light sources keep their spec.** Every fixture the lighting text names is already an area light at the fixture's
   size (troffers and strips RectLights, high-bays DiskLights; only a sun is a DistantLight and a heat lamp's bulb a
   SphereLight), so their soft shadows and inverse-square falloff are the fixture's; level 4 never changes their
   intensity, colour temperature, size or place (the task's lighting text is the spec).
3. **Per episode, the variation real fixtures have** (tasks.kit.stage, from the seed; `seed_light_overs`): every
   light except the dome gets an exposure offset of N(0, 0.06) stops, clipped to +-0.12 (about +-9 %), and a
   colour-temperature offset of N(0, 4) mired, clipped to +-8 (at 4000 K: +-130 K; LED binning is wider), as a
   colour multiplier (`inputs:color`), so the text's levels and temperatures hold within a fixture's tolerance.
4. **Light transport** (tasks.kit.stage, the episode root's renderSettings): the RTX settings D54 chose for the lab
   (indirect diffuse light, ambient occlusion, sampled area-light shadows, reflections, translucency, 6/8 bounces,
   DLAA instead of DLSS performance), RENDER below; only keys veil.lighting allows. No exposure, tone mapping or
   auto-exposure key: the cameras keep the lab's frozen settings.

**Meshes** (part `meshes`):
5. **Real cartons.** Cartons are the commonest kind of item in the kit's tasks (task.json `objects`; then bins and
   totes, cases, parts). Their render geometry becomes a library carton (Isaac 6.1 warehouse cartons A, B, D: chamfered
   edges, flap seams, photographed board with print, tape and scuffs; assets4/manifest.json has sources, sha256s and
   licences), fitted to the box it replaces: centred, the same up axis, its bounding box the box's own (task items:
   exactly, and stock likewise, so level 3's labels stay flat on their faces), so what the cameras show is what the
   robot touches.
   - Task items (`objects` whose text says carton, kraft, corrugated, cardboard or printed board): the item's body
     mesh only (the visual whose size is its collider's); its band, labels and print stay. Kraft and corrugated
     cartons get the photographed board tinted to the item's colour; printed board gets only the board's fine detail
     (fibre, scuffs, crushed edges) under the item's colour and print.
   - Setting stock: every box-shaped setting visual that the scene source (scene.orb) calls a box, carton or stock,
     with every side 4-60 cm, outside every work region: the photographed carton, kraft-coloured ones as photographed
     (tinted to their colour), others as their colour with the carton's print and wear.
6. **No two neighbours alike.** Stock cartons whose boxes are within 3 cm of each other never share the same carton
   and turn; each also gets its own tint (+-6 % brightness): rows of stock are not copies.
7. **Visual only.** Only render geometry (points, normals, face lists, texture coordinates, extent) and material
   bindings of collider-free meshes change, and level 3's wear subsets on a replaced mesh are deactivated (they index
   the old faces). Every collider, rigid body, mass, physics material and transform is untouched.
   `python3 -m tasks.kit.realism.check <TID>` proves it on the composed episode stages, checks the fit (each axis
   within max(5 mm, 5 %), centred, same up axis) and the neighbour rule.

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

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets4"
LAYER4 = "isaac/realism4.usda"
KEY_FILES = ("level4.py", "level3.py", "assets4/manifest.json")
LOOKS4 = "/World/Dressing/Looks4"
ASSET_REL = "../../kit/realism/assets4"           # from tasks/<TID>/isaac/
PARTS = ("light", "meshes")

# 1. the room around the cell
SITE_HDRI = {   # site profile (tasks/kit/realism/sites.py) -> Poly Haven indoor HDRI (assets4/prep.py fetches it)
    "workshop": "machine_shop_02",
    "bakery": "newman_cafeteria",
    "cold_room": "small_empty_room_3",
}
RHO = 0.30                 # a working room's mean reflectance
MIN_ROOM_H = 2.6           # m
# 3. per episode
EXP_SD, EXP_MAX = 0.06, 0.12          # stops
MIRED_SD, MIRED_MAX = 4.0, 8.0        # mired
# 4. light transport (veil/lighting/layers/p4a/render.json, D54)
RENDER = {
    "rtx:ambientOcclusion:enabled": True,
    "rtx:directLighting:sampledLighting:enabled": True,
    "rtx:indirectDiffuse:enabled": True,
    "rtx:post:aa:op": 4,
    "rtx:post:dlss:execMode": 2,
    "rtx:reflections:enabled": True,
    "rtx:rtpt:maxBounces": 6,
    "rtx:rtpt:maxSpecularAndTransmissionBounces": 8,
    "rtx:translucency:enabled": True,
}
# 5./6. cartons
CARTONS = ("A", "B", "D")
ITEM_WORDS = re.compile(r"\b(carton|kraft|corrugated|cardboard|printed board|paperboard)\b", re.I)
BOARD_WORDS = re.compile(r"\bprinted board\b|\bboard\b", re.I)
STOCK_WORDS = re.compile(r"\b(box|boxes|boxed|carton|cartons|stock|parcel|parcels)\b", re.I)
NOT_STOCK = re.compile(r"\b(junction|fuse|tool ?box|light|lamp|sign|panel|cabinet|socket|switch|ballast|dispenser|"
                       r"drawer|tote|tray|bin|crate|basket|lid|handle|liner|deck|shelf|rack|frame|beam|post)\b", re.I)
STOCK_SIDES = (0.04, 0.60)            # m
NEIGHBOUR_GAP = 0.03                  # m
TINT_JITTER = 0.06
FIT_TOL_M, FIT_TOL_FRAC = 0.005, 0.05
WORK_MARGIN = 0.02                    # as level 3: setting prims overlapping a work region grown by this are untouched
CARTON_ROUGH = 0.82
CARTON_BUMP = 0.6


def key() -> str:
    """The level-4 dressing key, `kit4-<sha8>` (an exam's `tasks_kit.dressing` value)."""
    h = hashlib.sha256()
    for f in KEY_FILES:
        h.update(f.encode())
        h.update(hashlib.sha256((HERE / f).read_bytes()).digest())
    return "kit4-" + h.hexdigest()[:8]


def task_key(task: dict) -> str | None:
    """The dressing key a level-3 or level-4 task was built with (the value its cells must carry), else None."""
    lvl = int(task.get("dressing_level") or 1)
    r = task.get("realism") or {}
    return r.get("l4_key") if lvl >= 4 else r.get("l3_key") if lvl == 3 else None


def realism4_sha(task_dir: Path) -> str | None:
    p = Path(task_dir) / LAYER4
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def manifest() -> dict:
    return json.loads((ASSETS / "manifest.json").read_text())


def verify_assets() -> list[str]:
    """Asset files whose bytes do not match the manifest (empty = all good)."""
    bad = []
    for r in manifest()["files"]:
        p = ASSETS / r["file"]
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != r["sha256"]:
            bad.append(r["file"])
    return bad


def _np():
    import numpy as np

    return np


# ------------------------------------------------------------------------------------------------ colour
def _cmf(lam):
    """CIE 1931 2-degree colour matching functions, the multi-lobe fit of Wyman, Sloan and Shirley (2013)."""
    def g(x, mu, s1, s2):
        t = (x - mu) / (s1 if x < mu else s2)
        return math.exp(-0.5 * t * t)
    x = 1.056 * g(lam, 599.8, 37.9, 31.0) + 0.362 * g(lam, 442.0, 16.0, 26.7) - 0.065 * g(lam, 501.1, 20.4, 26.2)
    y = 0.821 * g(lam, 568.8, 46.9, 40.5) + 0.286 * g(lam, 530.9, 16.3, 31.1)
    z = 1.217 * g(lam, 437.0, 11.8, 36.0) + 0.681 * g(lam, 459.0, 26.0, 13.8)
    return x, y, z


def blackbody_rgb(t_k: float) -> tuple[float, float, float]:
    """Linear sRGB (D65 primaries) of a blackbody at t_k kelvin, scaled to luminance 1."""
    X = Y = Z = 0.0
    for lam in range(380, 781, 5):
        l_m = lam * 1e-9
        b = 1.0 / (l_m ** 5 * (math.exp(1.4387769e-2 / (l_m * t_k)) - 1.0))
        x, y, z = _cmf(lam)
        X, Y, Z = X + b * x, Y + b * y, Z + b * z
    X, Z = X / Y, Z / Y
    r = 3.2406 * X - 1.5372 - 0.4986 * Z
    g = -0.9689 * X + 1.8758 + 0.0415 * Z
    bl = 0.0557 * X - 0.2040 + 1.0570 * Z
    return r, g, bl


def mired_tint(t_k: float, d_mired: float) -> tuple[float, float, float]:
    """The colour multiplier that moves a light at t_k by d_mired along the blackbody locus (luminance kept)."""
    t2 = 1e6 / (1e6 / t_k + d_mired)
    a, b = blackbody_rgb(t_k), blackbody_rgb(t2)
    m = [max(0.0, b[i] / a[i]) if a[i] > 1e-6 else 1.0 for i in range(3)]
    y = 0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2]
    return tuple(round(v / y, 5) for v in m)


# ------------------------------------------------------------------------------------------------ per episode (stage)
LIGHT_RE = re.compile(r'def (\w+)Light "([^"]+)"[^{]*\{(.*?)\n        \}', re.S)


def seed_light_overs(setting_text: str, seed: int) -> dict:
    """{light name: {"exposure": stops, "color": (r, g, b)}} for the episode's seed (module doc 3). The dome is left
    as the layer sets it."""
    out = {}
    for typ, name, body in LIGHT_RE.findall(setting_text):
        if typ == "Dome":
            continue
        ct = re.search(r"float inputs:colorTemperature = ([0-9.eE+-]+)", body)
        en = re.search(r"bool inputs:enableColorTemperature = (\d)", body)
        col = re.search(r"color3f inputs:color = \(([^)]*)\)", body)
        base = tuple(float(v) for v in col.group(1).split(",")) if col else (1.0, 1.0, 1.0)
        r = random.Random(f"kit4:{seed}:{name}")
        e = max(-EXP_MAX, min(EXP_MAX, r.gauss(0.0, EXP_SD)))
        dm = max(-MIRED_MAX, min(MIRED_MAX, r.gauss(0.0, MIRED_SD)))
        t = float(ct.group(1)) if (ct and en and en.group(1) == "1") else 6500.0
        m = mired_tint(t, dm)
        out[name] = {"exposure": round(e, 4), "color": tuple(round(base[i] * m[i], 5) for i in range(3)),
                     "d_mired": round(dm, 3)}
    return out


def render_settings() -> dict:
    """RENDER, checked against veil.lighting's allowlist (no exposure, tone mapping or auto exposure)."""
    from veil.lighting import render_key_ok   # noqa: PLC0415

    bad = [k for k in RENDER if not render_key_ok(k)]
    if bad:
        raise ValueError(f"level 4 render settings not allowed: {bad}")
    return dict(RENDER)


# ------------------------------------------------------------------------------------------------ the layer: light
def _lumens(prim) -> float:
    a = prim.GetAttribute("exowatt:lumens")
    if a and a.Get() is not None:
        return float(a.Get())
    i = prim.GetAttribute("inputs:intensity").Get() or 0.0
    t = prim.GetTypeName()
    if t == "RectLight":
        area = (prim.GetAttribute("inputs:width").Get() or 1.0) * (prim.GetAttribute("inputs:height").Get() or 1.0)
    elif t == "DiskLight":
        area = math.pi * (prim.GetAttribute("inputs:radius").Get() or 0.5) ** 2
    elif t == "SphereLight":
        area = 4 * math.pi * (prim.GetAttribute("inputs:radius").Get() or 0.5) ** 2
    else:
        return 0.0
    return float(i) * area * math.pi


def light_layer(st, task: dict) -> dict:
    """Module doc 1-2 on the edit target. -> report."""
    from pxr import Sdf, Usd, UsdGeom, UsdLux

    np = _np()
    site = (task.get("realism") or {}).get("site")
    hdri = SITE_HDRI.get(site)
    if not hdri:
        raise SystemExit(f"{task['id']}: no level-4 HDRI for site {site!r} (add it to SITE_HDRI and assets4/prep.py)")
    row = next((r for r in manifest()["files"] if r["file"] == f"hdri/{hdri}_1k.hdr"), None)
    if row is None:
        raise SystemExit(f"{task['id']}: assets4 has no hdri/{hdri}_1k.hdr (run assets4/prep.py)")
    lights = [p for p in st.Traverse() if p.IsA(UsdLux.BoundableLightBase) or p.IsA(UsdLux.NonboundableLightBase)]
    rig = [p for p in lights if p.GetTypeName() != "DomeLight"]
    lm = [_lumens(p) for p in rig]
    cct = []
    for p in rig:
        en = p.GetAttribute("inputs:enableColorTemperature").Get()
        cct.append(float(p.GetAttribute("inputs:colorTemperature").Get() or 6500.0) if en else 6500.0)
    total = float(sum(lm))
    t_mean = 1e6 / (sum(m * 1e6 / t for m, t in zip(lm, cct)) / total) if total > 0 else 4000.0
    bb = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    r = bb.ComputeWorldBound(st.GetPrimAtPath("/World/Setting")).ComputeAlignedRange()
    w, d, h = (np.asarray(r.GetMax()) - np.asarray(r.GetMin())).tolist()
    h = max(h, MIN_ROOM_H)
    area = 2 * (w * d + w * h + d * h)
    lum = RHO * (total / area) / math.pi
    mrgb, my = row["mean_rgb"], row["mean_luminance"]
    tint = tuple(round(my / max(1e-6, c), 5) for c in mrgb)
    rep = {"hdri": hdri, "rig_lumens": round(total, 1), "room_m": [round(w, 2), round(d, 2), round(h, 2)],
           "dome_nits": round(lum, 4), "dome_cct": round(t_mean, 1), "domes": []}
    for p in lights:
        t = p.GetTypeName()
        if t == "DomeLight":
            p.CreateAttribute("inputs:texture:file", Sdf.ValueTypeNames.Asset).Set(
                Sdf.AssetPath(f"{ASSET_REL}/hdri/{hdri}_1k.hdr"))
            p.CreateAttribute("inputs:texture:format", Sdf.ValueTypeNames.Token).Set("latlong")
            p.CreateAttribute("inputs:intensity", Sdf.ValueTypeNames.Float).Set(float(round(lum / my, 5)))
            p.CreateAttribute("inputs:colorTemperature", Sdf.ValueTypeNames.Float).Set(float(round(t_mean, 1)))
            p.CreateAttribute("inputs:enableColorTemperature", Sdf.ValueTypeNames.Bool).Set(True)
            p.CreateAttribute("inputs:color", Sdf.ValueTypeNames.Color3f).Set(tint)
            rep["domes"].append(str(p.GetPath()))
    return rep


# ------------------------------------------------------------------------------------------------ the layer: meshes
def orb_comments(tdir: Path) -> dict:
    """{(part name, statement index): (comment, size, shape)} from scene.orb: the k-th visual/collision statement of a part is
    the setting prim <part>/visual_k or collision_k (tasks.kit.build's numbering)."""
    out, part, k = {}, None, 0
    src = Path(tdir) / "scene.orb"
    if not src.exists():
        return out
    for line in src.read_text().splitlines():
        m = re.match(r'part "([^"]+)"\s*\{', line)
        if m:
            part, k = m.group(1), 0
            continue
        if part is None:
            continue
        if line.startswith("}"):
            part = None
            continue
        m = re.match(r'\s*(visual|collision)\s+"([^"]*)"', line)
        if not m:
            continue
        com = line.split("#", 1)[1].strip() if "#" in line else ""
        sz = re.search(r"size\s*=\s*\[([^\]]+)\]\s*m", line)
        size = [float(v) for v in sz.group(1).split(",")] if sz else None
        out[(part, k)] = (com, size, m.group(2))
        k += 1
    return out


def _protos() -> dict:
    return json.loads((ASSETS / "cartons" / "protos.json").read_text())


def _lin_colour(st, prim):
    """The linear RGB colour of a prim's bound render material (OmniPBR's diffuse_color_constant, a kit
    UsdPreviewSurface's diffuseColor or texture scale), or None."""
    from pxr import UsdShade

    from .build import _shader_info

    m, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
    if not m:
        return None
    sh = UsdShade.Shader(st.GetPrimAtPath(f"{m.GetPath()}/Shader"))
    if sh and sh.GetInput("diffuse_color_constant") and sh.GetInput("diffuse_color_constant").Get() is not None:
        return tuple(float(v) for v in sh.GetInput("diffuse_color_constant").Get())
    return tuple(_shader_info(st, str(m.GetPath()))["color"])


def _kraft(c) -> bool:
    """A kraft-board colour (linear RGB): warm (r >= g >= b), moderately saturated, mid value."""
    r, g, b = c
    return r >= g >= b and r > 0.08 and 0.25 <= (r - b) / r <= 0.85 and r <= 0.75


class Looks4:
    """Carton materials (OmniPBR) under /World/Dressing/Looks4: a carton's maps, a tint, the board's roughness."""

    def __init__(self, st):
        self.st, self.cache = st, {}
        self.tex_mean = {}
        for k in CARTONS:
            from PIL import Image

            np = _np()
            a = np.asarray(Image.open(ASSETS / "cartons" / f"{k}_albedo.jpg").convert("RGB"), float) / 255.0
            lin = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
            self.tex_mean[k] = lin.reshape(-1, 3).mean(0)

    def carton(self, proto: str, kind: str, colour, jitter: float = 1.0):
        """kind: albedo (the photographed board, tinted from its mean colour to `colour`), detail (`colour` with the
        board's print and wear), board (`colour` with the board's fine detail only)."""
        from pxr import Sdf, UsdShade

        c = [max(0.0, float(v)) * jitter for v in colour]
        if kind == "albedo":
            tint = [min(1.6, c[i] / max(1e-3, self.tex_mean[proto][i])) for i in range(3)]
        else:
            tint = [min(1.9, 2.0 * v) for v in c]
        tint = tuple(round(v, 3) for v in tint)
        name = f"c{proto}_{kind}_{int(tint[0] * 1000):04d}_{int(tint[1] * 1000):04d}_{int(tint[2] * 1000):04d}"
        path = f"{LOOKS4}/{name}"
        if path in self.cache:
            return self.cache[path]
        m = UsdShade.Material.Define(self.st, path)
        sh = UsdShade.Shader.Define(self.st, f"{path}/Shader")
        sh.SetSourceAsset(Sdf.AssetPath("OmniPBR.mdl"), "mdl")
        sh.SetSourceAssetSubIdentifier("OmniPBR", "mdl")

        def tex(inp, f, cs):
            a = sh.CreateInput(inp, Sdf.ValueTypeNames.Asset)
            a.Set(Sdf.AssetPath(f"{ASSET_REL}/cartons/{proto}_{f}.jpg"))
            a.GetAttr().SetMetadata("colorSpace", cs)

        tex("diffuse_texture", kind, "sRGB")
        sh.CreateInput("diffuse_tint", Sdf.ValueTypeNames.Color3f).Set(tint)
        sh.CreateInput("diffuse_color_constant", Sdf.ValueTypeNames.Color3f).Set(tuple(round(v, 4) for v in c))
        tex("reflectionroughness_texture", "rough", "raw")
        sh.CreateInput("reflection_roughness_texture_influence", Sdf.ValueTypeNames.Float).Set(0.5)
        sh.CreateInput("reflection_roughness_constant", Sdf.ValueTypeNames.Float).Set(CARTON_ROUGH)
        sh.CreateInput("metallic_constant", Sdf.ValueTypeNames.Float).Set(0.0)
        tex("normalmap_texture", "normal", "raw")
        sh.CreateInput("bump_factor", Sdf.ValueTypeNames.Float).Set(CARTON_BUMP)
        o = sh.CreateOutput("out", Sdf.ValueTypeNames.Token)
        for kk in ("surface", "displacement", "volume"):
            m.CreateOutput(f"mdl:{kk}", Sdf.ValueTypeNames.Token).ConnectToSource(o)
        self.cache[path] = m
        return m


def carton_geometry(proto: dict, flip: bool, shrink=(1.0, 1.0, 1.0)):
    """(points, normals, counts, indices, st) of a carton prototype in the unit cube [-0.5, 0.5]^3 (Z up): turned
    180 deg about Z when `flip`, shrunk per axis (<= 1). Every point stays inside the unit cube."""
    np = _np()
    P = np.asarray(proto["points"], float)
    N = np.asarray(proto["normals"], float)
    if flip:
        P[:, :2] *= -1
        N[:, :2] *= -1
    P = P * np.asarray(shrink, float)
    tris = [i for t in proto["tris"] for i in t]
    return P, N, [3] * len(proto["tris"]), tris, np.asarray(proto["st"], float)


def set_carton(prim, proto: dict, flip: bool, shrink, material) -> None:
    """Replace a collider-free visual mesh's render geometry with a carton (module doc 5) and bind its material;
    deactivate level 3's subsets under it (they index the old faces)."""
    from pxr import Gf, Sdf, UsdGeom, UsdShade

    P, N, cnt, idx, st_ = carton_geometry(proto, flip, shrink)
    m = UsdGeom.Mesh(prim)
    m.CreatePointsAttr([Gf.Vec3f(*map(float, p)) for p in P])
    m.CreateNormalsAttr([Gf.Vec3f(*map(float, n)) for n in N])
    m.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    m.CreateFaceVertexCountsAttr(cnt)
    m.CreateFaceVertexIndicesAttr(idx)
    pv = UsdGeom.PrimvarsAPI(m).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex)
    pv.Set([Gf.Vec2f(*map(float, t)) for t in st_])
    m.CreateExtentAttr([Gf.Vec3f(*map(float, P.min(0))), Gf.Vec3f(*map(float, P.max(0)))])
    UsdShade.MaterialBindingAPI.Apply(prim).Bind(material)
    for c in prim.GetChildren():
        if c.GetTypeName() == "GeomSubset":
            c.SetActive(False)


def _parse_objects(task: dict) -> dict:
    """{prop prim name: object text} from task.json objects ("(v:x) name: text")."""
    out = {}
    for o in task.get("objects") or []:
        m = re.match(r"\s*(?:\([^)]*\)\s*)?([^:]+):\s*(.*)", o)
        if m:
            out[re.sub(r"[^A-Za-z0-9]+", "_", m.group(1).strip().lower()).strip("_")] = m.group(2)
    return out


def _box_mesh(prim):
    from .level3 import box_frame

    pts = prim.GetAttribute("points").Get()
    return pts is not None and box_frame(pts) is not None


def _dims_mm(text: str):
    m = re.search(r"(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)\s*mm", text)
    return sorted(float(v) / 1000 for v in m.groups()) if m else None


def item_text(prop, objs: dict) -> str | None:
    """The task.json object text of a prop: by name (equal, or one ends with the other's words), else by its
    collider's size (the text's "a x b x c mm" within 2 mm)."""
    from pxr import UsdPhysics

    n = prop.GetName()
    hits = [t for k, t in objs.items() if k == n or k.endswith("_" + n) or n.endswith("_" + k)]
    if len(hits) == 1:
        return hits[0]
    cols = [c for c in prop.GetChildren() if c.HasAPI(UsdPhysics.CollisionAPI) and c.GetTypeName() == "Cube"]
    if len(cols) == 1:
        s = sorted(abs(float(v)) for v in cols[0].GetAttribute("xformOp:scale").Get())
        hits = [t for t in objs.values() if _dims_mm(t) and all(abs(a - b) <= 0.002 for a, b in zip(_dims_mm(t), s))]
        if len(hits) == 1:
            return hits[0]
    return None


def item_body(prop):
    """The prop's body mesh: its biggest collider-free box-shaped visual mesh that lies inside its one cube collider
    (within 1 mm) and fills at least half of it, or None. Its own box is what the carton is fitted to."""
    from pxr import UsdPhysics

    cols = [c for c in prop.GetChildren() if c.HasAPI(UsdPhysics.CollisionAPI)]
    if len(cols) != 1 or cols[0].GetTypeName() != "Cube":
        return None
    cs = [abs(float(v)) for v in cols[0].GetAttribute("xformOp:scale").Get()]
    ct = [float(v) for v in (cols[0].GetAttribute("xformOp:translate").Get() or (0, 0, 0))]
    best = None
    for v in prop.GetChildren():
        if v.GetTypeName() != "Mesh" or v.HasAPI(UsdPhysics.CollisionAPI) or not _box_mesh(v):
            continue
        s, t = v.GetAttribute("xformOp:scale").Get(), v.GetAttribute("xformOp:translate").Get() or (0, 0, 0)
        o = v.GetAttribute("xformOp:orient").Get()
        if s is None or (o is not None and abs(abs(float(o.GetReal())) - 1.0) > 1e-6):
            continue
        s = [abs(float(x)) for x in s]
        inside = all(abs(float(t[i]) - ct[i]) + s[i] / 2 <= cs[i] / 2 + 0.001 for i in range(3))
        vol = s[0] * s[1] * s[2]
        if inside and vol >= 0.5 * cs[0] * cs[1] * cs[2] and (best is None or vol > best[0]):
            best = (vol, v)
    return best[1] if best else None


def mesh_layer(st, task: dict, tdir: Path) -> dict:
    """Module doc 5-6 on the edit target. -> report."""
    from pxr import Usd, UsdGeom, UsdPhysics

    from .level3 import _overlap, _skip, regions

    np = _np()
    protos = _protos()
    looks = Looks4(st)
    rep = {"items": [], "stock": 0, "stock_skipped_work": 0, "neighbour_pairs": 0, "neighbour_same": 0}
    # task items
    objs = _parse_objects(task)
    props = st.GetPrimAtPath("/World/Props")
    for prop in sorted(props.GetChildren() if props else [], key=lambda p: p.GetName()):
        name, text = prop.GetName(), item_text(prop, objs)
        if not text or not ITEM_WORDS.search(text):
            continue
        body = item_body(prop)
        if body is None:
            rep["items"].append({"item": name, "skipped": "no single-cube body"})
            continue
        col = _lin_colour(st, body) or (0.5, 0.5, 0.5)
        kind = "board" if BOARD_WORDS.search(text) and not re.search(r"kraft|corrugated|cardboard", text, re.I) else (
            "albedo" if _kraft(col) else "detail")
        h = int(hashlib.sha256(f"{task['id']}:{name}".encode()).hexdigest(), 16)
        proto = CARTONS[h % len(CARTONS)]
        flip = bool((h >> 8) & 1)
        set_carton(body, protos[proto], flip, (1.0, 1.0, 1.0), looks.carton(proto, kind, col))
        rep["items"].append({"item": name, "prim": str(body.GetPath()), "proto": proto, "flip": flip, "kind": kind})
    # setting stock
    com = orb_comments(tdir)
    work = regions(task, WORK_MARGIN)
    bb = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    stock = []
    top = st.GetPrimAtPath("/World/Setting")
    for q in (Usd.PrimRange(top) if top else []):
        if q.GetTypeName() != "Mesh" or q.HasAPI(UsdPhysics.CollisionAPI) or _skip(str(q.GetPath())):
            continue
        m = re.match(r"/World/Setting/([^/]+)/visual_(\d+)$", str(q.GetPath()))
        if not m:
            continue
        c, size, shape = com.get((m.group(1), int(m.group(2))), ("", None, None))
        s = q.GetAttribute("xformOp:scale").Get()
        if s is None or size is None or shape != "box" or not STOCK_WORDS.search(c) or NOT_STOCK.search(c):
            continue
        if any(abs(abs(float(s[i])) - size[i]) > 1e-6 for i in range(3)):
            continue                                            # the scene source and the layer disagree: leave it
        if not all(STOCK_SIDES[0] <= abs(float(v)) <= STOCK_SIDES[1] for v in s):
            continue
        r = bb.ComputeWorldBound(q).ComputeAlignedRange()
        lo, hi = np.asarray(r.GetMin(), float), np.asarray(r.GetMax(), float)
        if any(_overlap(list(lo), list(hi), a, b) for a, b in work):
            rep["stock_skipped_work"] += 1
            continue
        stock.append((q, lo, hi))
    stock.sort(key=lambda x: (round(float(x[1][2]), 3), round(float(x[1][0]), 3), round(float(x[1][1]), 3)))
    rng = random.Random(f"kit4:{task['id']}:stock")
    combos = [(p, f) for p in CARTONS for f in (False, True)]
    chosen = {}
    nb = {}
    for i, (q, lo, hi) in enumerate(stock):
        nb[i] = [j for j, (_, a, b) in enumerate(stock) if j != i and (np.maximum(lo, a) - np.minimum(hi, b) <= NEIGHBOUR_GAP).all()]
    for i, (q, lo, hi) in enumerate(stock):
        taken = {chosen[j] for j in nb[i] if j in chosen}
        free = [c for c in combos if c not in taken] or combos
        chosen[i] = free[rng.randrange(len(free))]
        proto, flip = chosen[i]
        col = _lin_colour(st, q) or (0.5, 0.5, 0.5)
        kind = "albedo" if _kraft(col) else "detail"
        jit = 1.0 + rng.uniform(-TINT_JITTER, TINT_JITTER)
        set_carton(q, protos[proto], flip, (1.0, 1.0, 1.0), looks.carton(proto, kind, col, jit))
        q.SetCustomDataByKey("exowatt:kit4", {"proto": proto, "flip": int(flip)})
        rep["stock"] += 1
    for i in nb:
        for j in nb[i]:
            if j > i:
                rep["neighbour_pairs"] += 1
                rep["neighbour_same"] += int(chosen[i] == chosen[j])
    return rep


# ------------------------------------------------------------------------------------------------ build
def build_task(tdir: Path, parts=PARTS) -> dict:
    """Write tasks/<TID>/isaac/realism4.usda over the setting, level-2 and level-3 layers. -> report."""
    from pxr import Sdf, Usd

    tdir = Path(tdir)
    task = json.loads((tdir / "task.json").read_text())
    for p in ("realism.usda", "realism3.usda"):
        if not (tdir / "isaac" / p).exists():
            raise SystemExit(f"{tdir.name}: level 4 goes over the level-2 and level-3 layers (isaac/{p} missing)")
    bad = verify_assets()
    if bad:
        raise SystemExit(f"level 4: assets do not match assets4/manifest.json: {bad[:5]}")
    parts = tuple(p for p in PARTS if p in parts)
    if not parts:
        raise SystemExit("level 4: no parts")
    out = (tdir / LAYER4).resolve()
    if out.exists():
        out.unlink()
    lay = Sdf.Layer.CreateNew(str(out))
    root = Sdf.Layer.CreateAnonymous(".usda")
    root.subLayerPaths = [str(out), str((tdir / "isaac" / "realism3.usda").resolve()),
                          str((tdir / "isaac" / "realism.usda").resolve()), str((tdir / "isaac" / "setting.usda").resolve())]
    st = Usd.Stage.Open(root)
    st.SetEditTarget(Usd.EditTarget(lay))
    rep = {"tid": task["id"], "key": key(), "parts": list(parts)}
    if "light" in parts:
        rep["light"] = light_layer(st, task)
    if "meshes" in parts:
        rep["meshes"] = mesh_layer(st, task, tdir)
    lay.documentation = (f"{task['id']} kit realism level 4 (tasks.kit.realism.level4, key {key()}, parts "
                         f"{'+'.join(parts)}): the room's image-based light, library carton meshes on cartons; render only")
    lay.Save()
    rep["sha256"] = realism4_sha(tdir)
    rep["bytes"] = out.stat().st_size
    return rep


def pin(tdir: Path, rep: dict) -> None:
    tj = Path(tdir) / "task.json"
    task = json.loads(tj.read_text())
    task.setdefault("scene_sha256", {})["realism4"] = rep["sha256"]
    r = task.setdefault("realism", {})
    r["l4_key"] = rep["key"]
    r["l4_parts"] = rep["parts"]
    tj.write_text(json.dumps(task, indent=1, ensure_ascii=False) + "\n")


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("tids", nargs="*")
    ap.add_argument("--tasks-root", default=str(ROOT))
    ap.add_argument("--parts", default=",".join(PARTS), help="light,meshes (an ablation builds one)")
    ap.add_argument("--no-pin", action="store_true")
    ap.add_argument("--key", action="store_true", help="print the level-4 key and exit")
    a = ap.parse_args(argv)
    if a.key:
        print(key())
        return 0
    try:
        import pxr  # noqa: F401
    except ImportError:
        if os.path.exists(ORB_PYTHON) and os.path.realpath(sys.executable) != os.path.realpath(ORB_PYTHON):
            os.execv(ORB_PYTHON, [ORB_PYTHON, "-m", "tasks.kit.realism.level4", *(argv or sys.argv[1:])])
        raise
    for t in a.tids:
        td = Path(a.tasks_root) / t
        rep = build_task(td, tuple(a.parts.split(",")))
        if not a.no_pin:
            pin(td, rep)
        print(json.dumps(rep, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
