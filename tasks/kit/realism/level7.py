"""Kit realism, dressing level 7 (lineage 10; D99 notes 10 and 11): worn, finished objects, over level 4.

A task opts in with `"dressing_level": 7` in task.json (levels 2, 3 and 4 stay as built: level 7 goes over the
level-4 layer, which is unchanged). `python3 -m tasks.kit.realism.level7 <TID>` writes `tasks/<TID>/isaac/realism7.usda`
(+ its printed labels in `isaac/realism7/`), pins its sha256 in task.json `scene_sha256.realism7` and records the key it
was built with in `realism.l7_key`. `tasks.kit.stage` sublayers it over the level-4 layer ONLY when the episode's kit
params carry that key as `dressing` (the exam key `tasks_kit.dressing`); a level-7 task without it is refused.

The key is `kit7-<sha8>`: sha256 over this file, level 4's key files (level4.py, level3.py, assets4/manifest.json) and
the photo maps it binds (textures/v2). Any change is a new key value. Fixed parameters, no per-task knobs.

Why (D99 note 10): levels 2 and 3 leave every object the robot works with, and every setting prim inside a work
region, with the kit's own flat material and machine-sharp box edges; level 4 replaces only cartons by photographed
cartons. So every object the kit builds that is not a carton (pins, inserts, jaws, plugs, drawers, cabinets, vials,
racks, jigs, trays, tools) is a perfect, evenly coloured solid. Real objects are not: they are made of a material with
a surface texture, their edges are rounded and worn by handling, dirt sits where it collects, and bought parts and
fixtures carry printed labels. Level 7 gives every such object those properties, the same rules for every object kind,
from what real parts are like (never tuned on a canary or its judge):

1. **Which objects.** Every collider-free visual prim under /World/Props (the task items) or /World/Setting (not the
   library dressing) that is still bound to a kit material (/World/SettingLooks: the kit's own plain or procedural
   finish) after levels 2-4. Prims thinner than 3 mm (labels, tape, print), transparent or emissive ones keep theirs.
2. **A real material at the part's own scale.** Each gets the photo-scanned CC0 material of its kind (the same
   ambientCG classes as level 2: brushed or stainless steel, powder coat or paint, moulded plastic, rubber, timber,
   board, cloth), with the handling wear level 2's maps already carry (smears, fingerprints, scratches, grime). The
   map is laid on the part in metres (per-face planar texture coordinates), at a tile size for parts (0.12-0.4 m per
   tile, PART_TILE) so its features land at the millimetre scale of real tool marks, scratches and fingerprints rather
   than the 0.1-0.3 m blotches of a wall. Each part gets its own offset into the map (from its prim path), so two
   copies of a part are not identical. **The mean colour of every face stays the part's own colour** (the map has mean
   1 and is multiplied by the colour, as level 2 and level 4's cartons do): what the kit's routine tells parts apart by
   (the colour of their top faces) is unchanged. Roughness varies over the surface around the part's own roughness,
   metallic is kept.
3. **Rounded, worn edges.** No made part has a mathematically sharp edge: machined edges are deburred, moulded
   plastic has radii, sheet metal is folded. Every box-shaped part is re-meshed with an edge radius of 12 % of its
   smallest side, between 0.4 and 2 mm (R_FRAC, R_MIN, R_MAX), inside its own box (the render mesh only; colliders are
   separate prims and never change), with smooth normals so the edge catches a highlight. The rounded edge is where
   handling and contact abrade a finish: it moves 18 % toward a mid grey and is rougher (paint and anodising wear
   through to a duller layer); on bare metal it is burnished instead (12 % brighter, a little smoother).
   Setting prims inside a work region that are not kit parts by material (the bench top, a fixture plate under a
   level-2 photo material: level 3 leaves everything in a work region untouched) get level 3's own rounded, worn edges
   and grime bands (level3.bevel, its radius rule): a bench or a jig in the work area is as handled as one outside it.
   The grey card (the teacher's colour reference) is never changed.
4. **Dirt where it collects.** On faces at least 8 cm wide, two bands along every edge are darker (x 0.85 within 3 %
   of the face's middle side, x 0.93 within 10 %), as level 3 does for the setting: grime collects at edges, corners
   and seams of fixtures, drawers and cabinets.
5. **Markings where real parts have them.** Fixtures, housings, cases and cabinets carry a printed part or asset
   label; bare small parts do not. A box-shaped part whose side face is at least 60 x 30 mm gets one printed label
   (part number, revision, lot, a barcode; the same generator as level 3's carton labels, scaled to the face, at most
   55 % of its width) on one side face (never the top face), 0.3 mm proud, as a child of the part's own prim parent so
   it moves with the part; a side face of 30-60 mm by 15-30 mm gets one in half of the parts (by prim path). A part
   whose largest side is under 60 mm (a pin, an insert, a cap) is a bare small part and gets none.
6. **The paperwork of the work.** A bench in use carries the paper and tape of the jobs done at it: every work
   surface (a collider-free setting top at a work region's height, at least 0.2 m^2, near the bench) gets one printed
   pick or parts sheet (A5, handled, ticked in pen) and one or two strips of marked painter's tape, lying flat on it
   (0.4-0.6 mm), outside every work region grown by 6 cm (level 3's REGION_MARGIN) and clear of everything standing on
   the top, under /World/Dressing/Bench7. Nothing is placed where the robot works.
7. **Visual only, deterministic.** The layer authors only render geometry (points, normals, face lists, texture
   coordinates, extent, subdivision scheme) on collider-free visual meshes, GeomSubsets with render material bindings,
   material bindings, and render-only label meshes and materials. Nothing with a physics schema is authored; every
   collider, rigid body, mass, joint, physics material and transform is untouched (`--check` proves it on the composed
   stage: level 4 vs level 7). Every choice is a function of the prim path and the part's own properties: the same
   build gives the same bytes.

Needs pxr, numpy, PIL (the Orb venv): the CLI re-executes itself under ORB_PYTHON when the current python has no pxr.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import zlib
from pathlib import Path

from . import CLASSES, DECAL_T, KIND_CLASS, ORB_PYTHON, ROOT, tex_dir

HERE = Path(__file__).resolve().parent
LAYER7 = "isaac/realism7.usda"
BAKED7 = "isaac/realism7"
LOOKS7 = "/World/Dressing/Looks7"
KEY_FILES = ("level7.py", "level4.py", "level3.py", "assets4/manifest.json")
TEX_ITER = 2                                      # level 2's iteration-2 maps (textures/v2)
TEX_REL = "../../kit/realism/textures/v2"         # from tasks/<TID>/isaac/
KIT_LOOKS = "/World/SettingLooks"

# 2. a part's material at its own scale (m per tile of the class map)
PART_TILE = {"brushed": 0.12, "stainless": 0.15, "coated": 0.25, "plastic": 0.15, "rubber": 0.12, "plywood": 0.4,
             "timber": 0.4, "cardboard": 0.3, "fabric": 0.2, "speckle": 0.3}
ROUGH_INFL = 0.6
# 3. edges
R_FRAC, R_MIN, R_MAX = 0.12, 0.0004, 0.002
EDGE_MIX, EDGE_GREY, EDGE_ROUGH = 0.18, 0.30, 0.12
BURNISH, BURNISH_ROUGH = 1.12, -0.05
# 4. grime bands: (fraction of the middle side, min m, max m, tint)
BANDS = ((0.03, 0.006, 0.05, 0.85), (0.10, 0.015, 0.15, 0.93))
BAND_MIN_SIDE = 0.08
# 5. labels
LABEL_FULL = (0.06, 0.03)          # side face w x h (m): always a label
LABEL_HALF = (0.03, 0.015)         # at least this: a label on one part in two
LABEL_MIN_PART = 0.06              # m: parts whose largest side is under this are bare small parts: no label
LABEL_MAX_FRAC = 0.55
LABEL_OFF = 0.0003
GPRIMS = ("Mesh", "Cube", "Cylinder", "Sphere", "Capsule", "Cone")


def _np():
    import numpy as np

    return np


def _maps_sha() -> str:
    h = hashlib.sha256()
    for f in sorted(tex_dir(TEX_ITER).glob("*.jpg")):
        h.update(f.name.encode())
        h.update(hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def key() -> str:
    """The level-7 dressing key, `kit7-<sha8>` (the exam's `tasks_kit.dressing` value)."""
    h = hashlib.sha256()
    for f in KEY_FILES:
        h.update(f.encode())
        h.update(hashlib.sha256((HERE / f).read_bytes()).digest())
    h.update(_maps_sha().encode())
    return "kit7-" + h.hexdigest()[:8]


def task_key(task: dict) -> str | None:
    """The dressing key a level-3 to -7 task was built with (the value its cells must carry), else None."""
    if int(task.get("dressing_level") or 1) == 7:
        return (task.get("realism") or {}).get("l7_key")
    from .level6 import task_key as k6   # noqa: PLC0415

    return k6(task)


def realism7_sha(task_dir: Path) -> str | None:
    """sha256 over the level-7 layer and its printed labels; None if there is no layer."""
    task_dir = Path(task_dir)
    layer = task_dir / LAYER7
    if not layer.exists():
        return None
    h = hashlib.sha256()
    for p in [layer, *sorted((task_dir / BAKED7).glob("*.jpg"))]:
        h.update(p.name.encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def _u(*parts) -> float:
    return zlib.crc32("|".join(map(str, parts)).encode()) / 2 ** 32


# ------------------------------------------------------------------------------------------------ classes
def part_class(info: dict, dims) -> str:
    """The physical material class of a kit part from its kit finish (texture kind), metallic and colour."""
    kind = info.get("kind") or "none"
    met = float(info.get("metallic") or 0.0)
    col = info.get("color") or (0.5, 0.5, 0.5)
    lum = 0.2126 * col[0] + 0.7152 * col[1] + 0.0722 * col[2]
    cls = KIND_CLASS.get(kind)
    if cls is None or kind == "grime":
        if met >= 0.5:
            cls = "stainless" if lum > 0.35 else "brushed"
        else:
            cls = "plastic" if max(dims) < 0.25 else "coated"
    if cls == "brushed" and met < 0.3:
        cls = "coated"
    if cls == "cardboard" and (col[0] - col[2]) <= 0.02:
        cls = "fabric"
    if cls not in PART_TILE:
        cls = "coated"
    return cls


class Looks7:
    """OmniPBR part materials (UV-mapped photo maps, mean = the part's colour) and their edge / band variants, and the
    label materials."""

    def __init__(self, stage, tdir: Path):
        self.st, self.tdir = stage, Path(tdir)
        self.cache: dict = {}
        self.baked: list = []
        (self.tdir / BAKED7).mkdir(parents=True, exist_ok=True)

    def part(self, cls: str, color_lin, roughness: float, metallic: float, variant: str = "", f: float = 1.0):
        from pxr import Sdf, UsdShade

        col = [float(v) for v in color_lin]
        r0 = float(roughness)
        if variant == "edge":
            if metallic >= 0.5:
                col = [min(1.0, c * BURNISH) for c in col]
                r0 = r0 + BURNISH_ROUGH
            else:
                col = [(1 - EDGE_MIX) * c + EDGE_MIX * EDGE_GREY for c in col]
                r0 = r0 + EDGE_ROUGH
        elif variant == "band":
            col = [f * c for c in col]
        r0 = min(1.0, max(0.05, r0))
        tint = tuple(round(2.0 * v, 4) for v in col)
        name = (f"p_{cls}_{int(tint[0] * 1e4):05d}_{int(tint[1] * 1e4):05d}_{int(tint[2] * 1e4):05d}"
                f"_{int(r0 * 100):02d}_{int(metallic * 10)}")
        path = f"{LOOKS7}/{name}"
        if path in self.cache:
            return self.cache[path]
        const = min(1.0, max(0.0, (r0 - ROUGH_INFL * 0.5) / (1 - ROUGH_INFL)))
        m = UsdShade.Material.Define(self.st, path)
        sh = UsdShade.Shader.Define(self.st, f"{path}/Shader")
        sh.SetSourceAsset(Sdf.AssetPath("OmniPBR.mdl"), "mdl")
        sh.SetSourceAssetSubIdentifier("OmniPBR", "mdl")
        for inp, file, cs in (("diffuse_texture", "detail", "sRGB"), ("reflectionroughness_texture", "rough", "raw"),
                              ("normalmap_texture", "normal", "raw")):
            a = sh.CreateInput(inp, Sdf.ValueTypeNames.Asset)
            a.Set(Sdf.AssetPath(f"{TEX_REL}/{cls}_{file}.jpg"))
            a.GetAttr().SetMetadata("colorSpace", cs)
        sh.CreateInput("diffuse_tint", Sdf.ValueTypeNames.Color3f).Set(tint)
        sh.CreateInput("diffuse_color_constant", Sdf.ValueTypeNames.Color3f).Set(tuple(col))
        sh.CreateInput("reflection_roughness_texture_influence", Sdf.ValueTypeNames.Float).Set(float(ROUGH_INFL))
        sh.CreateInput("reflection_roughness_constant", Sdf.ValueTypeNames.Float).Set(float(const))
        sh.CreateInput("metallic_constant", Sdf.ValueTypeNames.Float).Set(float(metallic))
        sh.CreateInput("bump_factor", Sdf.ValueTypeNames.Float).Set(1.0)
        out = sh.CreateOutput("out", Sdf.ValueTypeNames.Token)
        for k in ("surface", "displacement", "volume"):
            m.CreateOutput(f"mdl:{k}", Sdf.ValueTypeNames.Token).ConnectToSource(out)
        pv = UsdShade.Shader.Define(self.st, f"{path}/Preview")
        pv.CreateIdAttr("UsdPreviewSurface")
        pv.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(tuple(col))
        pv.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(float(r0))
        pv.CreateInput("metallic", Sdf.ValueTypeNames.Float).Set(float(metallic))
        m.CreateSurfaceOutput().ConnectToSource(pv.ConnectableAPI(), "surface")
        self.cache[path] = m
        return m

    def label(self, name: str, img, roughness=0.4):
        from pxr import Sdf, UsdShade

        path = f"{LOOKS7}/l_{name}"
        f = self.tdir / BAKED7 / f"l_{name}.jpg"
        img.convert("RGB").save(f, quality=90)
        self.baked.append(f)
        m = UsdShade.Material.Define(self.st, path)
        sh = UsdShade.Shader.Define(self.st, f"{path}/Shader")
        sh.SetSourceAsset(Sdf.AssetPath("OmniPBR.mdl"), "mdl")
        sh.SetSourceAssetSubIdentifier("OmniPBR", "mdl")
        a = sh.CreateInput("diffuse_texture", Sdf.ValueTypeNames.Asset)
        a.Set(Sdf.AssetPath(f"./realism7/{f.name}"))
        a.GetAttr().SetMetadata("colorSpace", "sRGB")
        sh.CreateInput("reflection_roughness_constant", Sdf.ValueTypeNames.Float).Set(float(roughness))
        o = sh.CreateOutput("out", Sdf.ValueTypeNames.Token)
        for kk in ("surface", "displacement", "volume"):
            m.CreateOutput(f"mdl:{kk}", Sdf.ValueTypeNames.Token).ConnectToSource(o)
        pv = UsdShade.Shader.Define(self.st, f"{path}/Preview")
        pv.CreateIdAttr("UsdPreviewSurface")
        pv.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set((0.8, 0.8, 0.8))
        m.CreateSurfaceOutput().ConnectToSource(pv.ConnectableAPI(), "surface")
        return m


# ------------------------------------------------------------------------------------------------ geometry
def radius(dims) -> float:
    return float(min(R_MAX, max(R_MIN, R_FRAC * min(dims))))


def bands_for(dims) -> list:
    mid = sorted(dims)[1]
    if mid < BAND_MIN_SIDE:
        return []
    return [min(mx, max(mn, f * mid)) for (f, mn, mx, _t) in BANDS]


def _face_st(Pm, cnt, idx, off):
    """Per-face-corner texture coordinates in metres (each face's dominant axis plane) + the part's map offset."""
    np = _np()
    uv, k = [], 0
    for n in cnt:
        ids = idx[k:k + n]
        q = Pm[ids]
        nrm = np.zeros(3)
        for i in range(n):           # Newell's normal
            a, b = q[i], q[(i + 1) % n]
            nrm += np.array([(a[1] - b[1]) * (a[2] + b[2]), (a[2] - b[2]) * (a[0] + b[0]), (a[0] - b[0]) * (a[1] + b[1])])
        ax = int(np.argmax(np.abs(nrm)))
        u, v = {0: (1, 2), 1: (0, 2), 2: (0, 1)}[ax]
        for p in q:
            uv.append((p[u] + off[0], p[v] + off[1]))
        k += n
    return uv


def _xf_scale(prim):
    from pxr import UsdGeom

    for op in UsdGeom.Xformable(prim).GetOrderedXformOps():
        if op.GetOpType() == UsdGeom.XformOp.TypeScale:
            return [abs(float(v)) for v in op.Get()]
    return [1.0, 1.0, 1.0]


def rework(stage, prim, looks: Looks7, info: dict) -> dict | None:
    """Rebind a kit part to its worn material at its own scale; a box part also gets rounded, worn edges and grime
    bands (render geometry and subsets only). -> report row."""
    from pxr import Gf, Sdf, UsdGeom, UsdShade, Vt

    from .level3 import box_frame, rounded_box   # noqa: PLC0415  (level 3's own geometry, unchanged)

    np = _np()
    path = str(prim.GetPath())
    s = np.asarray(_xf_scale(prim), float)
    off = (_u("ou", path) * 0.5, _u("ov", path) * 0.5)
    o = stage.OverridePrim(prim.GetPath())
    row = {"prim": path}
    if prim.GetTypeName() != "Mesh":
        cls = part_class(info, [0.05, 0.05, 0.05])
        tile = PART_TILE[cls]
        mat = looks.part(cls, info["color"], info["roughness"], info["metallic"])
        UsdShade.MaterialBindingAPI.Apply(o).Bind(mat)
        row.update({"class": cls, "kind": "gprim", "tile_m": tile})
        return row
    mesh = UsdGeom.Mesh(prim)
    pts = mesh.GetPointsAttr().Get()
    if pts is None or len(pts) == 0:
        return None
    P0 = np.asarray(pts, float)
    fr = box_frame(pts)
    if fr is not None:
        c, h = fr
        hm = h * s
        dims = 2 * hm
    else:
        dims = (P0.max(0) - P0.min(0)) * s
    if min(dims) < DECAL_T:
        return None
    cls = part_class(info, dims)
    tile = PART_TILE[cls]
    mat = looks.part(cls, info["color"], info["roughness"], info["metallic"])
    m = UsdGeom.Mesh(o)
    if fr is not None:
        r = radius(dims)
        bands = bands_for(dims)
        P, N, cnt, idx, fdir, fcls = rounded_box(hm, r, bands)
        Pl = c + P / s
        Nl = N * s
        Nl /= np.linalg.norm(Nl, axis=1, keepdims=True)
        m.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(*map(float, p)) for p in Pl]))
        m.CreateNormalsAttr(Vt.Vec3fArray([Gf.Vec3f(*map(float, n)) for n in Nl]))
        m.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
        m.CreateFaceVertexCountsAttr(Vt.IntArray(cnt))
        m.CreateFaceVertexIndicesAttr(Vt.IntArray(idx))
        m.CreateSubdivisionSchemeAttr("none")
        lo, hi = Pl.min(0), Pl.max(0)
        m.CreateExtentAttr(Vt.Vec3fArray([Gf.Vec3f(*map(float, lo)), Gf.Vec3f(*map(float, hi))]))
        uv = []
        for f, (a, sg) in enumerate(fdir):     # each face's own plane, in metres, from the box centre
            u, v = {0: (1, 2), 1: (0, 2), 2: (0, 1)}[a]
            for k in idx[4 * f:4 * f + 4]:
                uv.append((P[k][u] + off[0], P[k][v] + off[1]))
        row.update({"r_mm": round(r * 1e3, 2), "bands": len(bands), "faces": len(cnt)})
    else:
        cnt = list(mesh.GetFaceVertexCountsAttr().Get() or [])
        idx = list(mesh.GetFaceVertexIndicesAttr().Get() or [])
        uv = _face_st(P0 * s, cnt, idx, off)
        fcls, bands = None, []
        row.update({"r_mm": None, "faces": len(cnt)})
    uvt = [Gf.Vec2f(float(a) / tile, float(b) / tile) for a, b in uv]
    pv = UsdGeom.PrimvarsAPI(o).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.faceVarying)
    pv.Set(Vt.Vec2fArray(uvt))
    for old in UsdGeom.Subset.GetAllGeomSubsets(mesh):     # level 3's subsets index the old faces
        UsdGeom.Imageable(stage.OverridePrim(old.GetPrim().GetPath())).GetPrim().SetActive(False)
    UsdShade.MaterialBindingAPI.Apply(o).Bind(mat)
    subs = []
    if fcls is not None:
        groups = {"edge": [f for f, k in enumerate(fcls) if k == 1]}
        for b in range(len(bands)):
            groups[f"band{b}"] = [f for f, k in enumerate(fcls) if k == 2 + b]
        for g, faces in groups.items():
            if not faces:
                continue
            vm = (looks.part(cls, info["color"], info["roughness"], info["metallic"], "edge") if g == "edge" else
                  looks.part(cls, info["color"], info["roughness"], info["metallic"], "band", BANDS[int(g[-1])][3]))
            sub = UsdGeom.Subset.CreateGeomSubset(m, f"wear7_{g}", UsdGeom.Tokens.face, Vt.IntArray(faces),
                                                  UsdShade.Tokens.materialBind, UsdGeom.Tokens.nonOverlapping)
            UsdShade.MaterialBindingAPI.Apply(sub.GetPrim()).Bind(vm)
            subs.append(g)
    row.update({"class": cls, "tile_m": tile, "dims_mm": [round(float(d) * 1e3, 1) for d in dims], "subsets": subs,
                "box": fr is not None})
    if fr is not None:
        row["_box"] = (c, h, s)
    return row


# ------------------------------------------------------------------------------------------------ labels
def label(stage, looks: Looks7, prim, box, n: int, lint_texts: list) -> dict | None:
    """One printed label on a side face of a box part (module doc 5), a sibling mesh under the part's parent."""
    from pxr import Gf, Sdf, UsdGeom, UsdShade

    from .level3 import label_img   # noqa: PLC0415

    np = _np()
    path = str(prim.GetPath())
    c, h, s = box
    hm = h * s
    best = None
    for a in (0, 1):                 # side faces in the part's own frame (z is its up)
        for sg in (1.0, -1.0):
            fw, fh = 2 * hm[1 - a], 2 * hm[2]
            pick = _u("face", path, a, sg)
            if best is None or (fw * fh, pick) > best[0]:
                best = ((fw * fh, pick), a, sg, fw, fh)
    _, a, sg, fw, fh = best
    if max(2 * hm) < LABEL_MIN_PART:
        return None
    if fw >= LABEL_FULL[0] and fh >= LABEL_FULL[1]:
        pass
    elif fw >= LABEL_HALF[0] and fh >= LABEL_HALF[1] and _u("half", path) < 0.5:
        pass
    else:
        return None
    rng = np.random.default_rng(zlib.crc32(f"label|{path}".encode()))
    img, w, hh = label_img("carton", rng, big=fw >= 0.13 and fh >= 0.1)
    k = min(1.0, LABEL_MAX_FRAC * fw / w, 0.6 * fh / hh)
    w, hh = w * k, hh * k
    if w < 0.012:
        return None
    ua = 1 - a
    fu = (_u("lu", path) - 0.5) * max(0.0, fw - w - 0.004)
    fz = (_u("lz", path) - 0.5) * max(0.0, fh - hh - 0.004)
    # corners in metres in the part's box frame, then to its own (unscaled) frame, then to its parent's
    centre = np.zeros(3)
    centre[a] = sg * (hm[a] + LABEL_OFF)
    centre[ua] = fu
    centre[2] = fz
    u_dir = np.zeros(3)
    u_dir[ua] = sg if a == 0 else -sg
    z_dir = np.array([0.0, 0.0, 1.0])
    corners = [centre - u_dir * w / 2 - z_dir * hh / 2, centre + u_dir * w / 2 - z_dir * hh / 2,
               centre + u_dir * w / 2 + z_dir * hh / 2, centre - u_dir * w / 2 + z_dir * hh / 2]
    M = UsdGeom.Xformable(prim).GetLocalTransformation()
    Pp = [M.Transform(Gf.Vec3d(*map(float, c + q / s))) for q in corners]
    nl = np.zeros(3)
    nl[a] = sg
    nd = M.TransformDir(Gf.Vec3d(*map(float, nl / s)))
    nd = nd.GetNormalized()
    name = f"label7_{n:02d}"
    mat = looks.label(f"{n:02d}", img)
    mp = prim.GetParent().GetPath().AppendChild(name)
    m = UsdGeom.Mesh.Define(stage, mp)
    m.CreatePointsAttr([Gf.Vec3f(*p) for p in Pp])
    m.CreateFaceVertexCountsAttr([4])
    m.CreateFaceVertexIndicesAttr([0, 1, 2, 3])
    m.CreateNormalsAttr([Gf.Vec3f(*nd)] * 4)
    m.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    m.CreateSubdivisionSchemeAttr("none")
    UsdGeom.PrimvarsAPI(m).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex).Set(
        [Gf.Vec2f(0, 0), Gf.Vec2f(1, 0), Gf.Vec2f(1, 1), Gf.Vec2f(0, 1)])
    lo = [min(p[i] for p in Pp) for i in range(3)]
    hi = [max(p[i] for p in Pp) for i in range(3)]
    m.CreateExtentAttr([Gf.Vec3f(*lo), Gf.Vec3f(*hi)])
    UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(mat)
    return {"prim": str(mp), "on": path, "w_mm": round(w * 1e3, 1), "h_mm": round(hh * 1e3, 1)}


# ------------------------------------------------------------------------------------------------ the layer
def targets(st) -> list:
    """(prim, kit material info) of every collider-free visual still bound to a kit material (module doc 1)."""
    from pxr import Usd, UsdGeom, UsdPhysics, UsdShade

    from .build import _shader_info   # noqa: PLC0415

    out, infos = [], {}
    for root in ("/World/Props", "/World/Setting"):
        r = st.GetPrimAtPath(root)
        if not r:
            continue
        for q in Usd.PrimRange(r):
            p = str(q.GetPath())
            if _skip(p) or q.GetTypeName() not in GPRIMS:
                continue
            if q.HasAPI(UsdPhysics.CollisionAPI) or q.HasAPI(UsdPhysics.RigidBodyAPI):
                continue
            img = UsdGeom.Imageable(q)
            if img.GetPurposeAttr().Get() in (UsdGeom.Tokens.guide, UsdGeom.Tokens.proxy):
                continue
            if img.ComputeVisibility() == UsdGeom.Tokens.invisible:
                continue
            mat, _rel = UsdShade.MaterialBindingAPI(q).ComputeBoundMaterial()
            if not mat or not str(mat.GetPath()).startswith(KIT_LOOKS + "/"):
                continue
            mp = str(mat.GetPath())
            if mp not in infos:
                infos[mp] = _shader_info(st, mp)
                sh = UsdShade.Shader(st.GetPrimAtPath(f"{mp}/Shader"))
                em = sh.GetInput("emissiveColor") if sh else None
                ev = em.Get() if em else None
                infos[mp]["emissive"] = bool(ev is not None and max(ev) > 0.0)
            info = infos[mp]
            if info["opacity"] < 0.99 or info.get("emissive"):
                continue
            out.append((q, info))
    return out


def work_prims(st, task: dict, done: set) -> list:
    """Collider-free visual box meshes of the setting inside a work region (level 3 leaves them untouched) that this
    layer has not reworked as kit parts: they get level 3's own rounded, worn edges and grime bands (module doc 3-4)."""
    from pxr import Usd, UsdGeom, UsdPhysics

    from .level3 import WORK_MARGIN, _overlap, regions   # noqa: PLC0415

    np = _np()
    work = regions(task, WORK_MARGIN)
    top = st.GetPrimAtPath("/World/Setting")
    bb = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    out = []
    for q in (Usd.PrimRange(top) if top else []):
        p = str(q.GetPath())
        if q.GetTypeName() != "Mesh" or p in done or _skip(p) or q.HasAPI(UsdPhysics.CollisionAPI):
            continue
        if any(c.HasAPI(UsdPhysics.CollisionAPI) for c in Usd.PrimRange(q)):
            continue
        r = bb.ComputeWorldBound(q).ComputeAlignedRange()
        if r.IsEmpty():
            continue
        lo, hi = list(np.asarray(r.GetMin(), float)), list(np.asarray(r.GetMax(), float))
        if any(_overlap(lo, hi, a, b) for a, b in work):
            out.append(q)
    return out


def sheet_img(rng):
    """A printed parts list / pick sheet (A5, 148 x 210 mm), handled: (PIL image, w m, h m)."""
    from PIL import Image, ImageDraw

    from .level3 import _font, _grime   # noqa: PLC0415

    W, H = 592, 840
    im = Image.new("RGB", (W, H), (240, 239, 233))
    d = ImageDraw.Draw(im)
    d.text((W * 0.07, H * 0.04), str(rng.choice(["PARTS LIST", "PICK LIST", "JOB SHEET", "BENCH LOG"])),
           fill=(20, 20, 24), font=_font(H * 0.035))
    d.text((W * 0.07, H * 0.085), f"No. {int(rng.integers(10000, 99999))}   {int(rng.integers(1, 28)):02d}/"
           f"{int(rng.integers(1, 12)):02d}", fill=(40, 40, 44), font=_font(H * 0.022, False))
    y = H * 0.14
    d.line([(W * 0.07, y), (W * 0.93, y)], fill=(60, 60, 60), width=2)
    for _ in range(int(rng.integers(8, 15))):
        y += H * 0.048
        d.text((W * 0.07, y), f"{int(rng.integers(100, 999))}-{int(rng.integers(1000, 9999))}",
               fill=(30, 30, 34), font=_font(H * 0.022, False))
        d.text((W * 0.45, y), str(rng.choice(["BRKT", "PIN", "SEAL", "CLIP", "BOLT M6", "WASHER", "SPACER", "CAP",
                                               "INSERT", "BUSH", "NUT M8", "PLATE"])),
               fill=(30, 30, 34), font=_font(H * 0.022, False))
        d.text((W * 0.80, y), str(int(rng.choice([1, 2, 4, 6, 10, 12]))), fill=(30, 30, 34), font=_font(H * 0.022, False))
        if rng.random() < 0.6:   # a pen tick
            x0, y0 = W * 0.9, y + H * 0.012
            d.line([(x0, y0), (x0 + 8, y0 + 10), (x0 + 22, y0 - 10)], fill=(30, 50, 140), width=3)
        d.line([(W * 0.07, y + H * 0.04), (W * 0.93, y + H * 0.04)], fill=(190, 190, 190), width=1)
    return _grime(im, rng, 0.16), 0.148, 0.21


def bench_tops(st, task: dict) -> list:
    """(prim, lo, hi) of the work surfaces: collider-free visual meshes of the setting whose top is a work region's
    surface (within -3/+1 cm) and at least 0.2 m^2, within 1.5 m of the bench."""
    from pxr import Usd, UsdGeom, UsdPhysics

    from .level3 import regions   # noqa: PLC0415

    np = _np()
    zs = sorted({round(b[0][2] + 0.3, 4) for b in regions(task, 0.0)})
    top = st.GetPrimAtPath("/World/Setting")
    bb = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    bxy = np.asarray(((task.get("bench") or {}).get("at") or [0.0, 0.0])[:2], float)
    out = []
    for q in (Usd.PrimRange(top) if top else []):
        p = str(q.GetPath())
        if q.GetTypeName() != "Mesh" or _skip(p) or q.HasAPI(UsdPhysics.CollisionAPI):
            continue
        r = bb.ComputeWorldBound(q).ComputeAlignedRange()
        if r.IsEmpty():
            continue
        lo, hi = np.asarray(r.GetMin(), float), np.asarray(r.GetMax(), float)
        if (hi[0] - lo[0]) * (hi[1] - lo[1]) < 0.2 or not any(-0.03 <= hi[2] - z <= 0.01 for z in zs):
            continue
        cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
        if np.hypot(*(np.asarray([cx, cy]) - bxy)) > 1.5:
            continue
        out.append((q, lo, hi))
    return out


def bench_use(st, looks: Looks7, task: dict, n0: int, lint: list) -> list:
    """Module doc 7: the paperwork and tape of the work done at a bench, flat on its top outside the work areas."""
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade

    from .level3 import REGION_MARGIN, label_img, regions   # noqa: PLC0415

    np = _np()
    rng = np.random.default_rng(zlib.crc32(f"bench|{task['id']}".encode()))
    work = [(a, b) for a, b in regions(task, REGION_MARGIN)]
    bb = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    tops = bench_tops(st, task)
    occ = []                                   # xy boxes of whatever stands on a top (props, setting prims)
    for root in ("/World/Props", "/World/Setting"):
        r0 = st.GetPrimAtPath(root)
        for q in (Usd.PrimRange(r0) if r0 else []):
            if q.GetTypeName() not in GPRIMS or str(q.GetPath()).startswith("/World/Setting/dressing"):
                continue
            r = bb.ComputeWorldBound(q).ComputeAlignedRange()
            if not r.IsEmpty():
                occ.append((str(q.GetPath()), np.asarray(r.GetMin(), float), np.asarray(r.GetMax(), float)))
    made = []
    for q, lo, hi in tops:
        z = float(hi[2])
        others = [(a, b) for pth, a, b in occ if pth != str(q.GetPath()) and b[2] > z + 0.001 and a[2] < z + 0.4]
        items = [("sheet",) + sheet_img(rng)]
        for _ in range(int(rng.integers(1, 3))):
            img, w, h = label_img("tape", rng)
            items.append(("tape", img, w, h))
        for kind, img, w, h in items:
            for _try in range(60):
                yaw = float(rng.uniform(-12, 12)) if kind == "sheet" else float(rng.choice([0, 90]) + rng.uniform(-4, 4))
                c, sn = np.cos(np.radians(yaw)), np.sin(np.radians(yaw))
                hx, hy = (abs(c) * w + abs(sn) * h) / 2, (abs(sn) * w + abs(c) * h) / 2
                x = float(rng.uniform(lo[0] + 0.03 + hx, hi[0] - 0.03 - hx)) if hi[0] - lo[0] > 0.06 + 2 * hx else None
                y = float(rng.uniform(lo[1] + 0.03 + hy, hi[1] - 0.03 - hy)) if hi[1] - lo[1] > 0.06 + 2 * hy else None
                if x is None or y is None:
                    break
                a2, b2 = (x - hx, y - hy), (x + hx, y + hy)
                clash = any(a2[0] < b[0] and b2[0] > a[0] and a2[1] < b[1] and b2[1] > a[1] for a, b in work + others)
                clash |= any(a2[0] < b[0] + 0.01 and b2[0] > a[0] - 0.01 and a2[1] < b[1] + 0.01 and b2[1] > a[1] - 0.01
                             for _k, a, b in made)
                if clash:
                    continue
                n = n0 + len(made)
                zz = z + (0.0004 if kind == "sheet" else 0.0006)
                ux, uy = np.array([c, sn]) * w / 2, np.array([-sn, c]) * h / 2
                P = [(x - ux[0] - uy[0], y - ux[1] - uy[1]), (x + ux[0] - uy[0], y + ux[1] - uy[1]),
                     (x + ux[0] + uy[0], y + ux[1] + uy[1]), (x - ux[0] + uy[0], y - ux[1] + uy[1])]
                mat = looks.label(f"{n:02d}", img, 0.55 if kind == "sheet" else 0.4)
                m = UsdGeom.Mesh.Define(st, f"/World/Dressing/Bench7/use_{n:02d}")
                m.CreatePointsAttr([Gf.Vec3f(px, py, zz) for px, py in P])
                m.CreateFaceVertexCountsAttr([4])
                m.CreateFaceVertexIndicesAttr([0, 1, 2, 3])
                m.CreateNormalsAttr([Gf.Vec3f(0, 0, 1)] * 4)
                m.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
                m.CreateSubdivisionSchemeAttr("none")
                UsdGeom.PrimvarsAPI(m).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray,
                                                     UsdGeom.Tokens.vertex).Set(
                    [Gf.Vec2f(0, 0), Gf.Vec2f(1, 0), Gf.Vec2f(1, 1), Gf.Vec2f(0, 1)])
                m.CreateExtentAttr([Gf.Vec3f(x - hx, y - hy, zz), Gf.Vec3f(x + hx, y + hy, zz)])
                UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(mat)
                made.append((kind, (x - hx, y - hy), (x + hx, y + hy)))
                break
    return [{"kind": k, "lo": [round(v, 3) for v in a], "hi": [round(v, 3) for v in b]} for k, a, b in made]


def _skip(path: str) -> bool:
    """Library dressing and the grey card (the teacher's colour reference: never changed) are left as they are."""
    p = path.lower()
    return p.startswith("/world/setting/dressing") or any(k in p for k in ("grey_card", "gray_card", "greycard",
                                                                          "graycard"))


def build_task(tdir: Path) -> dict:
    """Write tasks/<TID>/isaac/realism7.usda (+ isaac/realism7/*.jpg) over the setting and level-2, -3, -4 layers."""
    import shutil

    from pxr import Sdf, Usd

    tdir = Path(tdir)
    task = json.loads((tdir / "task.json").read_text())
    for p in ("realism.usda", "realism3.usda", "realism4.usda"):
        if not (tdir / "isaac" / p).exists():
            raise SystemExit(f"{tdir.name}: level 7 goes over the level-2, -3 and -4 layers (isaac/{p} missing)")
    out = (tdir / LAYER7).resolve()
    if out.exists():
        out.unlink()
    if (tdir / BAKED7).exists():
        shutil.rmtree(tdir / BAKED7)
    lay = Sdf.Layer.CreateNew(str(out))
    root = Sdf.Layer.CreateAnonymous(".usda")
    root.subLayerPaths = [str(out)] + [str((tdir / "isaac" / p).resolve()) for p in
                                       ("realism4.usda", "realism3.usda", "realism.usda", "setting.usda")]
    st = Usd.Stage.Open(root)
    st.SetEditTarget(Usd.EditTarget(lay))
    looks = Looks7(st, tdir)
    rows, labels, lint = [], [], []
    for q, info in sorted(targets(st), key=lambda t: str(t[0].GetPath())):
        r = rework(st, q, looks, info)
        if r is None:
            continue
        box = r.pop("_box", None)
        if box is not None:
            lab = label(st, looks, q, box, len(labels), lint)
            if lab:
                labels.append(lab)
        rows.append(r)
    from .level3 import Looks3, bevel   # noqa: PLC0415  (level 3's own edges and wear, unchanged)

    l3 = Looks3(st, tdir)
    work = []
    for q in work_prims(st, task, {r["prim"] for r in rows}):
        r = bevel(st, q, l3, True)
        if r is not None:
            work.append({"prim": str(q.GetPath()), **r})
    use = bench_use(st, looks, task, len(labels), lint)
    lay.documentation = (f"{task['id']} kit realism level 7 (tasks.kit.realism.level7, key {key()}): worn, finished "
                         f"objects (part materials at their scale, rounded worn edges, grime bands, printed labels); "
                         f"render only")
    lay.Save()
    by = {}
    for r in rows:
        by[r["class"]] = by.get(r["class"], 0) + 1
    return {"tid": task["id"], "key": key(), "parts": len(rows), "classes": by, "labels": len(labels), "work": len(work), "bench_use": use,
            "props": sum(r["prim"].startswith("/World/Props") for r in rows), "rows": rows, "label_rows": labels,
            "sha256": realism7_sha(tdir), "bytes": out.stat().st_size}


def pin(tdir: Path, rep: dict, select: bool = False) -> None:
    tj = Path(tdir) / "task.json"
    task = json.loads(tj.read_text())
    task.setdefault("scene_sha256", {})["realism7"] = rep["sha256"]
    task.setdefault("realism", {})["l7_key"] = rep["key"]
    if select:
        task["dressing_level"] = 7
    tj.write_text(json.dumps(task, indent=1, ensure_ascii=False) + "\n")


# ------------------------------------------------------------------------------------------------ the check
RENDER_ATTRS = {"points", "normals", "faceVertexCounts", "faceVertexIndices", "extent", "primvars:st",
                "primvars:st:indices", "subdivisionScheme", "material:binding"}


def check(tdir: Path) -> dict:
    """Visual only (module doc 6): the composed level-4 and level-7 stacks of the task; every attribute of every prim
    present in level 4 is identical in level 7 except render geometry and material bindings of collider-free visual
    meshes; every prim level 7 adds is a material, a GeomSubset or a collider-free label mesh; nothing in the layer
    carries a physics schema."""
    from pxr import Sdf, Usd, UsdPhysics

    tdir = Path(tdir)
    base = [str((tdir / "isaac" / p).resolve()) for p in ("realism4.usda", "realism3.usda", "realism.usda", "setting.usda")]
    r4, r7 = Sdf.Layer.CreateAnonymous(".usda"), Sdf.Layer.CreateAnonymous(".usda")
    r4.subLayerPaths = base
    r7.subLayerPaths = [str((tdir / LAYER7).resolve())] + base
    s4, s7 = Usd.Stage.Open(r4), Usd.Stage.Open(r7)
    bad, changed, added = [], 0, 0
    phys = ("Physics", "Physx")
    for q in s4.Traverse():
        q7 = s7.GetPrimAtPath(q.GetPath())
        if not q7:
            bad.append(f"{q.GetPath()}: missing at level 7")
            continue
        if q.IsActive() != q7.IsActive() and q.GetTypeName() != "GeomSubset":
            bad.append(f"{q.GetPath()}: active changed")
        if sorted(q.GetAppliedSchemas()) != sorted(s for s in q7.GetAppliedSchemas()) and \
                [s for s in q7.GetAppliedSchemas() if s.startswith(phys)] != [s for s in q.GetAppliedSchemas() if s.startswith(phys)]:
            bad.append(f"{q.GetPath()}: physics schemas changed")
        for a in q.GetAttributes():
            n = a.GetName()
            b = q7.GetAttribute(n)
            v4, v7 = a.Get(), b.Get() if b else None
            if v4 != v7:
                if n in RENDER_ATTRS and not q.HasAPI(UsdPhysics.CollisionAPI) and q.GetTypeName() == "Mesh":
                    changed += 1
                    continue
                bad.append(f"{q.GetPath()}.{n} changed")
    for q in s7.Traverse():
        if s4.GetPrimAtPath(q.GetPath()):
            continue
        added += 1
        p = str(q.GetPath())
        if any(s.startswith(phys) for s in q.GetAppliedSchemas()):
            bad.append(f"{p}: new prim with a physics schema")
        if not (p.startswith(LOOKS7) or p.startswith("/World/Dressing/Looks3/") or q.GetTypeName() == "GeomSubset" or
                p == "/World/Dressing/Bench7" or (p.startswith("/World/Dressing/Bench7/use_") and q.GetTypeName() == "Mesh") or
                (q.GetTypeName() == "Mesh" and q.GetName().startswith("label7_"))):
            bad.append(f"{p}: unexpected new prim ({q.GetTypeName()})")
    return {"tid": tdir.name, "ok": not bad, "render_attrs_changed": changed, "prims_added": added, "bad": bad[:20]}


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("tids", nargs="*")
    ap.add_argument("--tasks-root", default=str(ROOT))
    ap.add_argument("--no-pin", action="store_true")
    ap.add_argument("--select", action="store_true", help="also set task.json dressing_level 7")
    ap.add_argument("--check", action="store_true", help="prove visual-only (level 4 vs level 7 composed)")
    ap.add_argument("--key", action="store_true", help="print the level-7 key and exit")
    a = ap.parse_args(argv)
    if a.key:
        print(key())
        return 0
    try:
        import pxr  # noqa: F401
    except ImportError:
        if os.path.exists(ORB_PYTHON) and os.path.realpath(sys.executable) != os.path.realpath(ORB_PYTHON):
            os.execv(ORB_PYTHON, [ORB_PYTHON, "-m", "tasks.kit.realism.level7", *(argv or sys.argv[1:])])
        raise
    rc = 0
    for t in a.tids:
        td = Path(a.tasks_root) / t
        if a.check:
            rep = check(td)
            rc |= 0 if rep["ok"] else 1
        else:
            rep = build_task(td)
            if not a.no_pin:
                pin(td, rep, a.select)
            rep = {k: v for k, v in rep.items() if k not in ("rows", "label_rows")}
        print(json.dumps(rep, default=str))
    return rc


if __name__ == "__main__":
    sys.exit(main())
