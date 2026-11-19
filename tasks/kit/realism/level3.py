"""Kit realism, dressing level 3 (D66): real edges, open racks, edge wear and grime, labels, over level 2.

A task opts in with `"dressing_level": 3` in task.json (level 2's `realism` block stays: level 3 goes over the level-2
layer, which is unchanged). `python3 -m tasks.kit.realism.level3 <TID>` writes `tasks/<TID>/isaac/realism3.usda` (+ its
printed decals in `isaac/realism3/`), pins its sha256 in task.json `scene_sha256.realism3` and records the key it was
built with in `realism.l3_key`. `tasks.kit.stage` sublayers it over the level-2 layer ONLY when the episode's kit
params carry that key as `dressing` (exam key `tasks_kit.dressing`, stage/round.py): level 3 enters an exam only through
that key value; a level-3 task without it is refused, never silently run at another level.

The key is `kit3-<sha8>`: sha256 over this file. Any change to how level 3 is made is a new key value.

What the layer does, the same for every task that opts in (from what the objects of a working room look like, never
tuned on a canary):

1. **Real edges.** Every box-shaped visual mesh of the setting (the kit's Orb boxes: a unit cube, sharp or with a
   small round, scaled) gets a rounded edge of radius r = 25 % of its smallest side, between
   0.8 mm and 4 mm (folded sheet, moulded plastic, sanded timber and carton edges), with smooth normals, so its edges
   catch the light as real edges do. The mesh keeps its prim, transform, extent (the unit cube) and texture
   coordinates (each face's own planar map, refitted); only the corners are rounded inside the same box. Prims under
   3 mm (labels, print, tape) keep their geometry.
2. **Solid blocks that hide their contents are opened.** A setting box that holds other setting visuals well inside
   it (at least two, every one more than 2 cm inside its faces: the boxed stock of a tall rack, the bottles of a
   fridge) is a rack or cabinet drawn as a solid block, and real ones show what they hold. Its mesh becomes the
   furniture it stands for: back, sides, top and bottom panels 18 mm thick, and on the side that faces the bench a
   front frame 40 mm wide (a 70 mm kick rail at the bottom) around an opening: the contents show. Same prim, same
   material, inside the same box. It gets no labels (its faces are now the opening).
3. **Edge wear and grime (setting only).** On the setting's surfaces, the rounded edge shows wear: its colour moves
   15 % toward a mid grey (scuffed dark finishes lighten, light ones darken) and it is rougher; on faces wider than
   8 cm, two bands along every edge are darker (x 0.80 within 3 % of the face's middle side, 6-50 mm; x 0.90 within
   10 %, 15-150 mm), the grime that collects at edges, corners and wall bases. Same textures as level 2 (the band and
   edge materials are level 2's material with another tint).
4. **What the robot works with is untouched.** The task items (/World/Props) and every setting prim whose box
   overlaps a work region of task.json routine_cfg (the pick, place, aside, check regions: the deck or mat, the tote or
   tray, grown 2 cm) keep their geometry and materials exactly: the kit's routine finds items by depth in those
   regions and tells them apart by the colour of their top face.
5. **Labels on the station.** Printed stickers on the setting's own vertical faces that face the robot, within 2.5 m
   of the bench: every carton-sized box (each side 8-60 cm: stock, sample boxes, parts boxes) gets a part label (a
   white label with a part number, a barcode, quantity and lot) on the face toward the robot, as stock in a real
   store or lab is labelled; about one other face in three that is big enough gets an asset tag with a barcode, a
   calibration or inspection sticker, a maintenance tag, blue painter's tape with a marker note (never a skin-like
   tone: the hand monitor) or a small warning triangle. At most 40 a task, nearest the bench first (10 cm steps),
   0.4 mm proud of the face, outside every work region of task.json routine_cfg (grown 6 cm). They are flat: an arm
   passing a face touches the face first. All printed words pass the Veil lint at build time.
6. **Visual only.** The layer authors only render geometry (points, normals, face lists, texture coordinates, extent)
   on collider-free visual meshes, GeomSubsets with render material bindings under them, and render-only decals and
   materials under /World/Dressing. `python3 -m tasks.kit.realism.check <TID>` proves it on the composed stage: every
   collider, physics prim, physics material, collider transform, light and task-item rigid body is identical between
   level 1 and level 3, and so is everything under /World/Props; every changed attribute is a render-geometry
   attribute of a setting visual mesh with no collider.

Needs pxr, numpy, PIL (the Orb venv): the CLI re-executes itself under ORB_PYTHON when the current python has no pxr.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import zlib
from pathlib import Path

from . import DECAL_T, ORB_PYTHON, ROOT

HERE = Path(__file__).resolve().parent
LAYER3 = "isaac/realism3.usda"
BAKED3 = "isaac/realism3"
KEY_FILES = ("level3.py",)
LOOKS3 = "/World/Dressing/Looks3"
DECALS3 = "/World/Dressing/Labels3"

R_FRAC, R_MIN, R_MAX = 0.25, 0.0008, 0.004       # edge radius: 25 % of the smallest side, 0.8-4 mm
EDGE_MIX, EDGE_GREY, EDGE_ROUGH = 0.15, 0.30, 0.10
BAND = ((0.03, 0.006, 0.05, 0.80), (0.10, 0.015, 0.15, 0.90))   # (fraction of the middle side, min, max, tint)
BAND_MIN_SIDE = 0.08                             # m: bands only on prims whose middle side is at least this
DECAL_OFF = 0.0004                               # m: decal standoff from its face
REGION_MARGIN = 0.06                             # m: decals keep this clear of every work region
WORK_MARGIN = 0.02                               # m: setting prims overlapping a work region grown by this are untouched
MAX_DECALS = 40
CARTON = (0.08, 0.6)                             # m: every side of a carton-sized box
PANEL_T, FRAME_W, KICK_H = 0.018, 0.04, 0.07         # m: an opened block's panels, front frame and kick rail
INSIDE_M = 0.02                                  # m: its contents are at least this far inside every face
OPEN_MIN_VOL = 0.05                              # m^3: furniture-sized blocks only


def key() -> str:
    """The level-3 dressing key, `kit3-<sha8>` over this module's source (the exam's `tasks_kit.dressing` value)."""
    h = hashlib.sha256()
    for f in KEY_FILES:
        h.update(f.encode())
        h.update(hashlib.sha256((HERE / f).read_bytes()).digest())
    return "kit3-" + h.hexdigest()[:8]


def realism3_sha(task_dir: Path) -> str | None:
    """sha256 over the level-3 layer and its printed decals; None if there is no layer."""
    task_dir = Path(task_dir)
    layer = task_dir / LAYER3
    if not layer.exists():
        return None
    h = hashlib.sha256()
    for p in [layer, *sorted((task_dir / BAKED3).glob("*.jpg"))]:
        h.update(p.name.encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def _np():
    import numpy as np

    return np


# ------------------------------------------------------------------------------------------------ 1. rounded boxes
def box_frame(points):
    """(centre, half sizes) of a kit box mesh's points in its own frame, or None when the points are not a box (every
    point within 10 % of the box's surface, 24 points (a sharp box) or the Orb round box's 216)."""
    np = _np()
    p = np.asarray(points, float)
    if len(p) not in (24, 216):
        return None
    lo, hi = p.min(0), p.max(0)
    c, h = (lo + hi) / 2, (hi - lo) / 2
    if (h <= 0).any():
        return None
    q = np.abs(p - c) / h
    if (q.max(1) < 0.90).any():
        return None
    return c, h


def _breaks(h: float, r: float, bands: list) -> list:
    """Grid break points along one axis of a face (metres from the centre): the edge arc (0 and 45 deg on each face:
    two segments to the quarter round, smooth normals), then the grime bands that fit inside the flat part."""
    flat = h - r
    pts = {h, flat}
    for w in bands:
        if flat - w > 0.01:
            pts.add(flat - w)
    out = sorted(pts | {-v for v in pts})
    return out


def rounded_box(hm, r: float, bands: list):
    """A box of half sizes hm (metres) with edge radius r. -> (points, normals, face counts, face indices, per-face
    (axis, sign), per-face class: 0 = flat, 1 = edge arc, 2.. = band k (innermost first))."""
    np = _np()
    hm = np.asarray(hm, float)
    flat = hm - r
    pts, nrm, idx, fdir, fcls = [], [], [], [], []
    for a in range(3):
        u, v = {0: (1, 2), 1: (2, 0), 2: (0, 1)}[a]
        for s in (1.0, -1.0):
            ua, va = (u, v) if s > 0 else (v, u)
            bu, bv = _breaks(hm[ua], r, bands), _breaks(hm[va], r, bands)
            base = len(pts)
            for y in bv:
                for x in bu:
                    P = np.zeros(3)
                    P[a], P[ua], P[va] = s * hm[a], x, y
                    inner = np.clip(P, -flat, flat)
                    d = P - inner
                    n = d / np.linalg.norm(d)
                    pts.append(inner + r * n)
                    nrm.append(n)
            nu = len(bu)
            for j in range(len(bv) - 1):
                for i in range(nu - 1):
                    k = base + j * nu + i
                    idx += [k, k + 1, k + 1 + nu, k + nu]
                    fdir.append((a, s))
                    xc, yc = (bu[i] + bu[i + 1]) / 2, (bv[j] + bv[j + 1]) / 2
                    du, dv = abs(xc) - flat[ua], abs(yc) - flat[va]
                    if du > 0 or dv > 0:
                        fcls.append(1)
                        continue
                    c = 0
                    for b, w in enumerate(bands):
                        if du > -w or dv > -w:
                            c = 2 + b
                            break
                    fcls.append(c)
    return np.asarray(pts), np.asarray(nrm), [4] * (len(idx) // 4), idx, fdir, fcls


def _slab_faces(lo, hi):
    """The six outward quads of an axis-aligned slab [lo, hi] (metres): (points, normals, per-face (axis, sign))."""
    P, N, D = [], [], []
    for a in range(3):
        u, v = {0: (1, 2), 1: (2, 0), 2: (0, 1)}[a]
        for sg in (1.0, -1.0):
            ua, va = (u, v) if sg > 0 else (v, u)
            for (x, y) in ((0, 0), (1, 0), (1, 1), (0, 1)):
                q = [0.0, 0.0, 0.0]
                q[a] = hi[a] if sg > 0 else lo[a]
                q[ua] = hi[ua] if x else lo[ua]
                q[va] = hi[va] if y else lo[va]
                P.append(q)
                n = [0.0, 0.0, 0.0]
                n[a] = sg
                N.append(n)
            D.append((a, sg))
    return P, N, D


def open_box(hm, a: int, sg: float):
    """A block of half sizes hm (metres) as the open furniture it stands for (module doc 2), open on its local axis a
    side sg. -> (points, normals, face counts, face indices, per-face (axis, sign))."""
    np = _np()
    h = np.asarray(hm, float)
    b = 1 - a
    T, F = min(PANEL_T, h[a] / 3, h[b] / 3), min(FRAME_W, h[b] / 3)
    K = min(KICK_H, h[2] / 3)
    slabs = []

    def slab(ra, rb, rz):
        lo, hi = [0.0] * 3, [0.0] * 3
        lo[a], hi[a] = ra
        lo[b], hi[b] = rb
        lo[2], hi[2] = rz
        slabs.append((lo, hi))

    far = (-h[a], -h[a] + T) if sg > 0 else (h[a] - T, h[a])
    near = (h[a] - T, h[a]) if sg > 0 else (-h[a], -h[a] + T)
    full_a, full_b, full_z = (-h[a], h[a]), (-h[b], h[b]), (-h[2], h[2])
    slab(far, full_b, full_z)                                        # back
    slab(full_a, (-h[b], -h[b] + T), full_z)                         # sides
    slab(full_a, (h[b] - T, h[b]), full_z)
    slab(full_a, full_b, (h[2] - T, h[2]))                           # top
    slab(full_a, full_b, (-h[2], -h[2] + T))                         # bottom
    slab(near, (-h[b], -h[b] + F), full_z)                           # front frame: stiles, top rail, kick rail
    slab(near, (h[b] - F, h[b]), full_z)
    slab(near, full_b, (h[2] - F, h[2]))
    slab(near, full_b, (-h[2], -h[2] + K))
    P, N, D = [], [], []
    for lo, hi in slabs:
        p, n, d = _slab_faces(lo, hi)
        P += p
        N += n
        D += d
    cnt = [4] * len(D)
    return np.asarray(P), np.asarray(N), cnt, list(range(4 * len(D))), D


def _st_maps(points, normals, st):
    """Each face direction's planar texture map of the original mesh, fitted (least squares, affine in the local
    point): {(axis, sign): 4 x 2 matrix}."""
    np = _np()
    P = np.asarray(points, float)
    N = np.asarray(normals, float) if normals is not None and len(normals) == len(points) else None
    S = np.asarray(st, float)
    out = {}
    if N is None or len(S) != len(P):
        return out
    for a in range(3):
        for s in (1.0, -1.0):
            m = N[:, a] * s > 0.9
            if m.sum() < 3:
                continue
            A = np.c_[P[m], np.ones(m.sum())]
            out[(a, s)] = np.linalg.lstsq(A, S[m], rcond=None)[0]
    return out


def radius(dims) -> float:
    return float(min(R_MAX, max(R_MIN, R_FRAC * min(dims))))


def bands_for(dims) -> list:
    mid = sorted(dims)[1]
    if mid < BAND_MIN_SIDE:
        return []
    return [min(mx, max(mn, f * mid)) for (f, mn, mx, _t) in BAND]


# ------------------------------------------------------------------------------------------------ 2. materials
class Looks3:
    """Edge and band variants of a prim's bound material (an OmniPBR from level 2: the same maps, another tint; a
    kit UsdPreviewSurface with a plain colour: the same, another colour) and the decal materials."""

    def __init__(self, stage, tdir: Path):
        self.st, self.tdir = stage, tdir
        self.cache: dict = {}
        self.baked: list = []

    def _copy_inputs(self, src, dst, skip=()):
        for i in src.GetInputs():
            n = i.GetBaseName()
            if n in skip:
                continue
            v = i.Get()
            if v is None:
                continue
            o = dst.CreateInput(n, i.GetTypeName())
            o.Set(v)
            cs = i.GetAttr().GetMetadata("colorSpace")
            if cs:
                o.GetAttr().SetMetadata("colorSpace", cs)

    def variant(self, mat_path: str, kind: str, f: float):
        """kind 'edge' (worn: f = mix toward grey) or 'band' (grime: f = tint factor). None when the material is not
        one this layer can vary (a textured UsdPreviewSurface, MDL other than OmniPBR)."""
        from pxr import Sdf, UsdShade

        k = (mat_path, kind, f)
        if k in self.cache:
            return self.cache[k]
        mat = UsdShade.Material(self.st.GetPrimAtPath(mat_path))
        out = None
        if mat:
            name = f"{Path(mat_path).name}_{kind}{int(round(f * 100)):02d}"
            path = f"{LOOKS3}/{name}"
            sh = UsdShade.Shader(self.st.GetPrimAtPath(f"{mat_path}/Shader"))
            src_id = sh.GetIdAttr().Get() if sh else None
            if sh and sh.GetSourceAsset("mdl") and str(sh.GetSourceAsset("mdl").path).endswith("OmniPBR.mdl"):
                m = UsdShade.Material.Define(self.st, path)
                ns = UsdShade.Shader.Define(self.st, f"{path}/Shader")
                ns.SetSourceAsset(Sdf.AssetPath("OmniPBR.mdl"), "mdl")
                ns.SetSourceAssetSubIdentifier("OmniPBR", "mdl")
                self._copy_inputs(sh, ns)
                tint = sh.GetInput("diffuse_tint").Get() if sh.GetInput("diffuse_tint") else None
                col = sh.GetInput("diffuse_color_constant").Get() if sh.GetInput("diffuse_color_constant") else None
                rough = sh.GetInput("reflection_roughness_constant").Get() if sh.GetInput("reflection_roughness_constant") else None
                if kind == "edge":
                    if tint is not None:
                        ns.CreateInput("diffuse_tint", Sdf.ValueTypeNames.Color3f).Set(
                            tuple(float((1 - f) * t + f * 2 * EDGE_GREY) for t in tint))
                    if col is not None:
                        ns.CreateInput("diffuse_color_constant", Sdf.ValueTypeNames.Color3f).Set(
                            tuple(float((1 - f) * c + f * EDGE_GREY) for c in col))
                    ns.CreateInput("reflection_roughness_constant", Sdf.ValueTypeNames.Float).Set(
                        float(min(1.0, (rough if rough is not None else 0.5) + EDGE_ROUGH)))
                else:
                    if tint is not None:
                        ns.CreateInput("diffuse_tint", Sdf.ValueTypeNames.Color3f).Set(tuple(float(f * t) for t in tint))
                    if col is not None:
                        ns.CreateInput("diffuse_color_constant", Sdf.ValueTypeNames.Color3f).Set(tuple(float(f * c) for c in col))
                o = ns.CreateOutput("out", Sdf.ValueTypeNames.Token)
                for kk in ("surface", "displacement", "volume"):
                    m.CreateOutput(f"mdl:{kk}", Sdf.ValueTypeNames.Token).ConnectToSource(o)
                out = m
            elif sh and src_id == "UsdPreviewSurface" and not self.st.GetPrimAtPath(f"{mat_path}/tex").IsValid():
                dc = sh.GetInput("diffuseColor")
                col = dc.Get() if dc else None
                if col is not None and not (dc.HasConnectedSource() if hasattr(dc, "HasConnectedSource") else False):
                    m = UsdShade.Material.Define(self.st, path)
                    ns = UsdShade.Shader.Define(self.st, f"{path}/Shader")
                    ns.CreateIdAttr("UsdPreviewSurface")
                    self._copy_inputs(sh, ns)
                    if kind == "edge":
                        c2 = tuple(float((1 - f) * c + f * EDGE_GREY) for c in col)
                        r0 = sh.GetInput("roughness").Get() if sh.GetInput("roughness") else 0.5
                        ns.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(float(min(1.0, (r0 or 0.5) + EDGE_ROUGH)))
                    else:
                        c2 = tuple(float(f * c) for c in col)
                    ns.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(c2)
                    m.CreateSurfaceOutput().ConnectToSource(ns.ConnectableAPI(), "surface")
                    out = m
        self.cache[k] = out
        return out

    def decal(self, name: str, img, roughness=0.5):
        from pxr import Sdf, UsdShade

        path = f"{LOOKS3}/l_{name}"
        if path in self.cache:
            return self.cache[path]
        f = self.tdir / BAKED3 / f"l_{name}.jpg"
        img.convert("RGB").save(f, quality=90)
        self.baked.append(f)
        m = UsdShade.Material.Define(self.st, path)
        sh = UsdShade.Shader.Define(self.st, f"{path}/Shader")
        sh.SetSourceAsset(Sdf.AssetPath("OmniPBR.mdl"), "mdl")
        sh.SetSourceAssetSubIdentifier("OmniPBR", "mdl")
        a = sh.CreateInput("diffuse_texture", Sdf.ValueTypeNames.Asset)
        a.Set(Sdf.AssetPath(f"./realism3/{f.name}"))
        a.GetAttr().SetMetadata("colorSpace", "sRGB")
        sh.CreateInput("reflection_roughness_constant", Sdf.ValueTypeNames.Float).Set(float(roughness))
        o = sh.CreateOutput("out", Sdf.ValueTypeNames.Token)
        for kk in ("surface", "displacement", "volume"):
            m.CreateOutput(f"mdl:{kk}", Sdf.ValueTypeNames.Token).ConnectToSource(o)
        pv = UsdShade.Shader.Define(self.st, f"{path}/Preview")
        pv.CreateIdAttr("UsdPreviewSurface")
        pv.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set((0.8, 0.8, 0.8))
        m.CreateSurfaceOutput().ConnectToSource(pv.ConnectableAPI(), "surface")
        self.cache[path] = m
        return m


def _xf_scale(prim):
    """The prim's own xformOp:scale (1, 1, 1 when none)."""
    from pxr import UsdGeom

    for op in UsdGeom.Xformable(prim).GetOrderedXformOps():
        if op.GetOpType() == UsdGeom.XformOp.TypeScale:
            return [abs(float(v)) for v in op.Get()]
    return [1.0, 1.0, 1.0]


def bevel(stage, prim, looks: Looks3 | None, wear: bool, open_side: tuple | None = None) -> dict | None:
    """Round a kit box mesh's edges in place (render geometry only); with `wear`, edge and band GeomSubsets bound to
    variants of its material; with `open_side` (local axis, sign), the block is opened instead (open_box, no subsets).
    -> a report row, or None when the prim is not a box or is too thin."""
    from pxr import Gf, Sdf, UsdGeom, UsdShade, Vt

    np = _np()
    mesh = UsdGeom.Mesh(prim)
    pts = mesh.GetPointsAttr().Get()
    if pts is None:
        return None
    nrm0 = mesh.GetNormalsAttr().Get()
    pv = UsdGeom.PrimvarsAPI(prim).GetPrimvar("st")
    st0 = pv.Get() if pv and pv.HasValue() else None
    st_interp = pv.GetInterpolation() if st0 is not None else None
    fr = box_frame(pts)
    if fr is None:
        return None
    c, h = fr
    s = np.asarray(_xf_scale(prim), float)
    hm = h * s                                   # half sizes in metres
    dims = 2 * hm
    if min(dims) < DECAL_T:
        return None
    r = radius(dims)
    bands = bands_for(dims) if wear and open_side is None else []
    if open_side is not None:
        P, N, cnt, idx, fdir = open_box(hm, *open_side)
        fcls = [0] * len(cnt)
    else:
        P, N, cnt, idx, fdir, fcls = rounded_box(hm, r, bands)
    Pl = c + P / s                               # back to the prim's own (unscaled) frame
    Nl = N * s
    Nl /= np.linalg.norm(Nl, axis=1, keepdims=True)
    o = stage.OverridePrim(prim.GetPath())
    m = UsdGeom.Mesh(o)
    m.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(*map(float, p)) for p in Pl]))
    m.CreateNormalsAttr(Vt.Vec3fArray([Gf.Vec3f(*map(float, n)) for n in Nl]))
    m.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    m.CreateFaceVertexCountsAttr(Vt.IntArray(cnt))
    m.CreateFaceVertexIndicesAttr(Vt.IntArray(idx))
    lo, hi = Pl.min(0), Pl.max(0)
    m.CreateExtentAttr(Vt.Vec3fArray([Gf.Vec3f(*map(float, lo)), Gf.Vec3f(*map(float, hi))]))
    if st0 is not None:
        maps = _st_maps(pts, nrm0, st0)
        if st_interp == UsdGeom.Tokens.vertex and len(maps) == 6:
            # each new vertex takes the map of the face it was made on
            vdir = [None] * len(Pl)
            for f, (a, sg) in enumerate(fdir):
                for k in idx[4 * f:4 * f + 4]:
                    vdir[k] = (a, sg)
            uv = [tuple(float(x) for x in np.r_[Pl[k], 1.0] @ maps[vdir[k]]) for k in range(len(Pl))]
            npv = UsdGeom.PrimvarsAPI(o).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex)
            npv.Set(Vt.Vec2fArray([Gf.Vec2f(*u) for u in uv]))
        else:
            # a map this layer cannot refit: drop to a constant (the material then shows its mean)
            npv = UsdGeom.PrimvarsAPI(o).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.constant)
            npv.Set(Vt.Vec2fArray([Gf.Vec2f(0.5, 0.5)]))
    row = {"r_mm": round(r * 1e3, 2), "faces": len(cnt), "bands": len(bands), "subsets": [], "opened": open_side is not None}
    if wear and looks is not None:
        rel = prim.GetRelationship("material:binding")
        tg = rel.GetTargets() if rel else []
        if tg:
            groups = {"edge": [f for f, k in enumerate(fcls) if k == 1]}
            for b in range(len(bands)):
                groups[f"band{b}"] = [f for f, k in enumerate(fcls) if k == 2 + b]
            for g, faces in groups.items():
                if not faces:
                    continue
                mat = looks.variant(str(tg[0]), "edge" if g == "edge" else "band",
                                    EDGE_MIX if g == "edge" else BAND[int(g[-1])][3])
                if mat is None:
                    continue
                sub = UsdGeom.Subset.CreateGeomSubset(m, f"wear3_{g}", UsdGeom.Tokens.face, Vt.IntArray(faces),
                                                      UsdShade.Tokens.materialBind, UsdGeom.Tokens.nonOverlapping)
                UsdShade.MaterialBindingAPI.Apply(sub.GetPrim()).Bind(mat)
                row["subsets"].append(g)
    return row


# ------------------------------------------------------------------------------------------------ 4. labels
LABEL_TEXT = {
    "asset": ["ASSET No.", "PROPERTY OF FACILITIES"],
    "cal": ["CALIBRATED", "NEXT DUE"],
    "insp": ["INSPECTED", "BY"],
    "tag": ["MAINT", "WO"],
    "tape": ["SPARE", "KEEP CLEAR", "BIN 3", "RETURN TO RACK", "LEFT", "RIGHT", "NEW", "USED"],
    "carton": ["PART No.", "QTY", "LOT"],
}


def _lint(texts: list[str]) -> list[str]:
    sys.path.insert(0, str(ROOT.parent))
    from veil import core as V

    return [f"{t!r}: {v}" for t in texts for v in V.lint(t, "realism")]


def _font(px, bold=True):
    from PIL import ImageFont

    return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold
                              else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", max(6, int(px)))


def _grime(img, rng, amount=0.10):
    """Handling dirt on a printed label: a soft blotchy darkening and a few scuffs."""
    np = _np()
    from PIL import Image, ImageFilter

    a = np.asarray(img.convert("RGB"), np.float32)
    h, w = a.shape[:2]
    n = Image.fromarray((rng.random((max(2, h // 12), max(2, w // 12))) * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC)
    n = np.asarray(n.filter(ImageFilter.GaussianBlur(max(1, w // 40))), np.float32) / 255
    a = a * (1 - amount * n[..., None])
    for _ in range(int(rng.integers(1, 4))):
        y, x0 = int(rng.integers(0, h)), int(rng.integers(0, w))
        a[max(0, y - 1):y + 1, x0:min(w, x0 + int(rng.integers(w // 8, w // 3)))] *= 0.9
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def label_img(kind: str, rng, px_per_mm: float = 8.0, big: bool = True):
    """(PIL image, width m, height m) of one sticker."""
    from PIL import Image, ImageDraw

    if kind == "carton":
        w, h = (100, 70) if big else (70, 50)
        im = Image.new("RGB", (int(w * px_per_mm), int(h * px_per_mm)), (246, 246, 242))
        d = ImageDraw.Draw(im)
        W, H = im.size
        d.text((W * 0.05, H * 0.05), f"PART No. {int(rng.integers(100, 999))}-{int(rng.integers(1000, 9999))}",
               fill=(15, 15, 18), font=_font(H * 0.14))
        x = W * 0.05
        while x < W * 0.9:
            bw = float(rng.choice([1.0, 1.0, 2.0, 3.0])) * W / 300
            d.rectangle([x, H * 0.3, x + bw, H * 0.68], fill=(10, 10, 12))
            x += bw + float(rng.choice([1.0, 2.0])) * W / 300
        d.text((W * 0.05, H * 0.74), f"QTY {int(rng.choice([1, 5, 10, 12, 20, 25]))}   LOT {int(rng.integers(2600, 2699))}",
               fill=(25, 25, 25), font=_font(H * 0.13, False))
    elif kind == "asset":
        w, h = 50, 25
        im = Image.new("RGB", (int(w * px_per_mm), int(h * px_per_mm)), (196, 199, 201))   # foil-look grey
        d = ImageDraw.Draw(im)
        W, H = im.size
        d.text((W * 0.06, H * 0.06), "PROPERTY OF FACILITIES", fill=(20, 20, 22), font=_font(H * 0.13))
        num = f"{int(rng.integers(10000, 99999))}"
        d.text((W * 0.06, H * 0.24), f"ASSET No. {num}", fill=(20, 20, 22), font=_font(H * 0.15))
        x = W * 0.06
        while x < W * 0.94:
            bw = float(rng.choice([1.0, 1.0, 2.0, 3.0])) * W / 260
            d.rectangle([x, H * 0.48, x + bw, H * 0.9], fill=(15, 15, 18))
            x += bw + float(rng.choice([1.0, 2.0])) * W / 260
    elif kind == "cal":
        w, h = 30, 20
        im = Image.new("RGB", (int(w * px_per_mm), int(h * px_per_mm)), (245, 245, 238))
        d = ImageDraw.Draw(im)
        W, H = im.size
        d.rectangle([0, 0, W, H * 0.3], fill=(40, 130, 70))
        d.text((W * 0.06, H * 0.04), "CALIBRATED", fill=(255, 255, 255), font=_font(H * 0.2))
        d.text((W * 0.06, H * 0.38), f"DATE  {int(rng.integers(1, 12)):02d}/26", fill=(25, 25, 25), font=_font(H * 0.16, False))
        d.text((W * 0.06, H * 0.64), f"NEXT DUE  {int(rng.integers(1, 12)):02d}/27", fill=(25, 25, 25), font=_font(H * 0.16, False))
    elif kind == "insp":
        w, h = 25, 25
        im = Image.new("RGB", (int(w * px_per_mm), int(h * px_per_mm)), (250, 214, 40))
        d = ImageDraw.Draw(im)
        W, H = im.size
        d.ellipse([W * 0.04, H * 0.04, W * 0.96, H * 0.96], outline=(30, 30, 30), width=max(1, W // 60))
        d.text((W * 0.18, H * 0.3), "INSPECTED", fill=(30, 30, 30), font=_font(H * 0.11))
        d.text((W * 0.3, H * 0.52), f"{int(rng.integers(1, 12)):02d} / 26", fill=(30, 30, 30), font=_font(H * 0.13, False))
    elif kind == "tag":
        w, h = 40, 22
        im = Image.new("RGB", (int(w * px_per_mm), int(h * px_per_mm)), (238, 236, 228))
        d = ImageDraw.Draw(im)
        W, H = im.size
        d.rectangle([0, 0, W * 0.2, H], fill=(30, 80, 150))
        d.text((W * 0.25, H * 0.08), "MAINT", fill=(30, 80, 150), font=_font(H * 0.22))
        d.text((W * 0.25, H * 0.45), f"WO {int(rng.integers(1000, 9999))}", fill=(40, 40, 40), font=_font(H * 0.18, False))
        d.text((W * 0.25, H * 0.72), f"{int(rng.integers(1, 28)):02d}.{int(rng.integers(1, 12)):02d}", fill=(70, 70, 140),
               font=_font(H * 0.16, False))
    elif kind == "tape":
        w, h = float(rng.choice([60, 75, 90])), 19
        im = Image.new("RGB", (int(w * px_per_mm), int(h * px_per_mm)), (62, 118, 186))   # blue painter's tape
        d = ImageDraw.Draw(im)
        W, H = im.size
        txt = str(rng.choice(LABEL_TEXT["tape"]))
        d.text((W * 0.08, H * 0.18), txt, fill=(12, 14, 22), font=_font(H * 0.5))
    else:   # warn: a small yellow triangle, black border and mark
        w, h = 30, 26
        im = Image.new("RGB", (int(w * px_per_mm), int(h * px_per_mm)), (245, 245, 240))
        d = ImageDraw.Draw(im)
        W, H = im.size
        d.polygon([(W * 0.5, H * 0.04), (W * 0.97, H * 0.96), (W * 0.03, H * 0.96)], fill=(20, 20, 20))
        d.polygon([(W * 0.5, H * 0.17), (W * 0.86, H * 0.89), (W * 0.14, H * 0.89)], fill=(250, 205, 30))
        d.rectangle([W * 0.47, H * 0.38, W * 0.53, H * 0.68], fill=(20, 20, 20))
        d.rectangle([W * 0.47, H * 0.74, W * 0.53, H * 0.81], fill=(20, 20, 20))
    return _grime(im, rng), w / 1000.0, h / 1000.0


def regions(task: dict, margin: float = REGION_MARGIN) -> list:
    """Every work region of routine_cfg (dicts with center and half) as a world box grown by `margin`, from 0.3 m
    below its surface to 0.35 m above."""
    out = []

    def walk(o):
        if isinstance(o, dict):
            if "center" in o and "half" in o:
                cx, cy = o["center"][:2]
                hx, hy = o["half"][:2]
                z = float(o.get("surface_z") or 0.75)
                out.append(([cx - hx - margin, cy - hy - margin, z - 0.3], [cx + hx + margin, cy + hy + margin, z + 0.35]))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(task.get("routine_cfg") or {})
    return out


def _overlap(lo, hi, a, b, m=0.0):
    return all(lo[i] < b[i] + m and hi[i] > a[i] - m for i in range(3))


def labels(stage, looks: Looks3, task: dict, cands: list, rng) -> list:
    """Stickers on vertical setting faces facing the robot (see the module doc). cands: [(prim path, world matrix,
    centre, half sizes)] of the bevelled setting boxes."""
    from pxr import Gf, Sdf, UsdGeom, UsdShade

    np = _np()
    regs = regions(task)
    bench = np.asarray(((task.get("bench") or {}).get("at") or [0.0, 0.0])[:2], float)
    made, boxes = [], []
    faces = []
    for path, M, c, hm in cands:
        R = np.asarray([[M[i][j] for j in range(3)] for i in range(3)], float)      # row-vector: world = local @ R
        T = np.asarray([M[3][j] for j in range(3)], float)
        for a in (0, 1):
            for sg in (1.0, -1.0):
                n_loc = np.zeros(3)
                n_loc[a] = sg
                n_w = n_loc @ R
                n_w /= np.linalg.norm(n_w)
                if abs(n_w[2]) > 0.2:
                    continue
                fc = np.array(c, float)
                fc[a] += sg * hm[a]
                cw = fc @ R + T
                to_robot = (bench - cw[:2]) / (np.linalg.norm(bench - cw[:2]) or 1.0)
                if float(np.dot(n_w[:2], to_robot)) < 0.5:
                    continue
                ua = 1 - a                              # the face's horizontal axis (local), z its vertical
                faces.append((path, R, T, fc, a, sg, ua, hm, n_w))
    # nearest the bench first (where the robot's cameras look), then a fixed shuffle
    def dist(i):
        path, R, T, fc, a, sg, ua, hm, n_w = faces[i]
        return round(float(np.linalg.norm((fc @ R + T)[:2] - bench)), 1)
    order = sorted(range(len(faces)), key=lambda i: (dist(i), zlib.crc32(f"{faces[i][0]}{faces[i][4]}{faces[i][5]}".encode())))
    kinds = ["asset", "cal", "insp", "tag", "tape", "warn"]
    for i in order:
        if len(made) >= MAX_DECALS:
            break
        path, R, T, fc, a, sg, ua, hm, n_w = faces[i]
        carton = all(CARTON[0] <= 2 * v <= CARTON[1] for v in hm)
        if not carton and zlib.crc32(f"pick{path}{a}{sg}".encode()) % 3:
            continue
        kind = "carton" if carton else kinds[zlib.crc32(f"kind{path}{a}{sg}".encode()) % len(kinds)]
        fw, fh = 2 * hm[1 - a], 2 * hm[2]
        img, w, h = label_img(kind, rng, big=fw >= 0.13 and fh >= 0.1)
        # the face's size in metres along its horizontal (local ua) and vertical (local z) axes
        wu = np.eye(3)[ua] @ R
        wz = np.eye(3)[2] @ R
        lu, lz = np.linalg.norm(wu), np.linalg.norm(wz)
        face_w, face_h = 2 * hm[ua] * lu, 2 * hm[2] * lz
        if face_w < w + 0.02 or face_h < h + 0.02:
            continue
        uw, zw = wu / lu, wz / lz
        if abs(zw[2]) < 0.9:
            continue
        # place: a deterministic spot in the face, upper half preferred
        fu = (zlib.crc32(f"u{path}{a}{sg}".encode()) % 1000) / 1000.0
        fz = 0.35 + 0.5 * (zlib.crc32(f"z{path}{a}{sg}".encode()) % 1000) / 1000.0
        cw = fc @ R + T
        off_u = (fu - 0.5) * (face_w - w - 0.02)
        off_z = (fz - 0.5) * (face_h - h - 0.02)
        centre = cw + uw * off_u + zw * off_z + n_w * DECAL_OFF
        # the quad faces outward: its u axis is the horizontal that makes (u, z, n) right-handed
        u_dir = np.cross(zw, n_w)
        u_dir /= np.linalg.norm(u_dir)
        tilt = math.radians(float((zlib.crc32(f"t{path}".encode()) % 7) - 3) * (1.0 if kind in ("tape", "asset") else 0.5))
        zt = zw * math.cos(tilt) + u_dir * math.sin(tilt)
        ut = np.cross(zt, n_w)
        ut /= np.linalg.norm(ut)
        P = [centre - ut * w / 2 - zt * h / 2, centre + ut * w / 2 - zt * h / 2, centre + ut * w / 2 + zt * h / 2,
             centre - ut * w / 2 + zt * h / 2]
        lo = [min(p[k] for p in P) - 0.002 for k in range(3)]
        hi = [max(p[k] for p in P) + 0.002 for k in range(3)]
        if any(_overlap(lo, hi, ra, rb) for ra, rb in regs) or any(_overlap(lo, hi, ba, bb, 0.01) for ba, bb in boxes):
            continue
        boxes.append((lo, hi))
        name = f"{kind}_{len(made):02d}"
        mat = looks.decal(name, img, roughness=0.35 if kind in ("asset", "cal", "tag") else 0.55)
        mp = f"{DECALS3}/{name}"
        m = UsdGeom.Mesh.Define(stage, mp)
        m.CreatePointsAttr([Gf.Vec3f(*map(float, p)) for p in P])
        m.CreateFaceVertexCountsAttr([4])
        m.CreateFaceVertexIndicesAttr([0, 1, 2, 3])
        m.CreateNormalsAttr([Gf.Vec3f(*map(float, n_w))] * 4)
        m.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
        m.CreateSubdivisionSchemeAttr("none")
        UsdGeom.PrimvarsAPI(m).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex).Set(
            [Gf.Vec2f(0, 0), Gf.Vec2f(1, 0), Gf.Vec2f(1, 1), Gf.Vec2f(0, 1)])
        m.CreateExtentAttr([Gf.Vec3f(*map(float, lo)), Gf.Vec3f(*map(float, hi))])
        UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(mat)
        made.append({"prim": mp, "on": path, "kind": kind, "at": [round(float(v), 3) for v in centre]})
    return made


# ------------------------------------------------------------------------------------------------ the layer
def _skip(path: str) -> bool:
    p = path.lower()
    return p.startswith("/world/setting/dressing") or any(k in p for k in ("grey_card", "gray_card", "greycard", "graycard"))


def containers(vis: list, xc, bench_xy) -> dict:
    """The blocks to open (module doc 2): {prim: (local axis, sign) of the side that faces the bench}. vis: [(prim,
    world lo, world hi)] of the setting's collider-free visual meshes."""
    np = _np()
    out = {}
    for q, lo, hi in vis:
        pts = q.GetAttribute("points").Get()
        if pts is None or box_frame(pts) is None or float(np.prod(hi - lo)) < OPEN_MIN_VOL:
            continue
        inside = [1 for p, a, b in vis if p is not q and (a >= lo + INSIDE_M).all() and (b <= hi - INSIDE_M).all()]
        if len(inside) < 2:
            continue
        M = np.asarray(xc.GetLocalToWorldTransform(q), float)
        c = (lo + hi) / 2
        to_b = np.r_[bench_xy - c[:2], 0.0]
        to_b /= np.linalg.norm(to_b) or 1.0
        best = None
        for ax in (0, 1):
            d = M[ax, :3] / (np.linalg.norm(M[ax, :3]) or 1.0)
            for sg in (1.0, -1.0):
                k = float(np.dot(sg * d, to_b))
                if best is None or k > best[0]:
                    best = (k, ax, sg)
        out[q] = (best[1], best[2])
    return out


def build_task(tdir: Path) -> dict:
    """Write tasks/<TID>/isaac/realism3.usda (+ isaac/realism3/*.jpg) over the setting and level-2 layers. -> report."""
    import shutil

    from pxr import Sdf, Usd, UsdGeom, UsdPhysics

    np = _np()
    tdir = Path(tdir)
    task = json.loads((tdir / "task.json").read_text())
    if not (tdir / "isaac" / "realism.usda").exists():
        raise SystemExit(f"{tdir.name}: level 3 goes over the level-2 layer (python3 -m tasks.kit.realism.build {tdir.name})")
    bad = _lint([t for v in LABEL_TEXT.values() for t in v] + ["PROPERTY OF FACILITIES", "ASSET No.", "CALIBRATED", "DATE",
                                                               "NEXT DUE", "INSPECTED", "MAINT", "WO"])
    if bad:
        raise SystemExit(f"realism level 3: Veil lint refuses the label text: {bad[:5]}")
    setting = (tdir / "isaac" / "setting.usda").resolve()
    l2 = (tdir / "isaac" / "realism.usda").resolve()
    out = (tdir / LAYER3).resolve()
    if (tdir / BAKED3).exists():
        shutil.rmtree(tdir / BAKED3)
    (tdir / BAKED3).mkdir(parents=True)
    if out.exists():
        out.unlink()
    lay = Sdf.Layer.CreateNew(str(out))
    root = Sdf.Layer.CreateAnonymous(".usda")
    root.subLayerPaths = [str(out), str(l2), str(setting)]
    st = Usd.Stage.Open(root)
    st.SetEditTarget(Usd.EditTarget(lay))
    looks = Looks3(st, tdir)
    xc = UsdGeom.XformCache(Usd.TimeCode.Default())
    rep = {"tid": task["id"], "key": key(), "setting": 0, "subsets": 0, "skipped": 0, "work_untouched": 0}
    cands = []
    bb = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    work = regions(task, WORK_MARGIN)
    top = st.GetPrimAtPath("/World/Setting")
    bxy = np.asarray(((task.get("bench") or {}).get("at") or [0.0, 0.0])[:2], float)
    vis = []
    for q in (Usd.PrimRange(top) if top else []):
        if q.GetTypeName() != "Mesh" or q.HasAPI(UsdPhysics.CollisionAPI) or _skip(str(q.GetPath())):
            continue
        if any(c.HasAPI(UsdPhysics.CollisionAPI) for c in Usd.PrimRange(q)):
            continue
        r = bb.ComputeWorldBound(q).ComputeAlignedRange()
        if r.IsEmpty():
            continue
        vis.append((q, np.asarray(r.GetMin(), float), np.asarray(r.GetMax(), float)))
    opens = containers(vis, xc, bxy)
    rep["opened"] = sorted(str(q.GetPath()) for q in opens)
    for q, lo_w, hi_w in vis:
        if any(_overlap(list(lo_w), list(hi_w), a, b) for a, b in work):
            rep["work_untouched"] += 1
            continue
        row = bevel(st, q, looks, True, opens.get(q))
        if row is None:
            rep["skipped"] += 1
            continue
        rep["setting"] += 1
        rep["subsets"] += len(row["subsets"])
        if row["opened"]:
            continue
        pts = np.asarray(UsdGeom.Mesh(q).GetPointsAttr().Get(), float)
        lo, hi = pts.min(0), pts.max(0)
        s = np.asarray(_xf_scale(q), float)
        # the local frame without the scale (the scale op is the last op of the kit's meshes)
        Ms = Gf_unscale(xc.GetLocalToWorldTransform(q), s)
        cands.append((str(q.GetPath()), Ms, (lo + hi) / 2 * s, (hi - lo) / 2 * s))
    rng = np.random.default_rng(6503)
    # the station: no wall-like prim (tall and wide), nothing farther than 2.5 m from the bench
    station = [c for c in cands if not (c[3][2] * 2 >= 1.2 and max(c[3][0], c[3][1]) * 2 >= 0.9)
               and np.linalg.norm(np.asarray(c[1][3][:2], float) - bxy) < 2.5]
    rep["labels"] = labels(st, looks, task, station, rng)
    lay.documentation = (f"{task['id']} kit realism level 3 (tasks.kit.realism.level3, D66, key {key()}): rounded edges "
                         "on the kit's box meshes (render geometry only), edge wear and grime subsets on the setting, "
                         "printed labels under /World/Dressing/Labels3")
    lay.Save()
    rep["sha256"] = hashlib.sha256(out.read_bytes()).hexdigest()
    rep["bytes"] = out.stat().st_size
    return rep


def Gf_unscale(M, s):
    """The 4x4 local-to-world matrix (row-vector, Gf) with the prim's own scale divided out of its rows."""
    return [[float(M[i][j]) / (s[i] if i < 3 else 1.0) for j in range(4)] for i in range(4)]


def pin(tdir: Path, rep: dict) -> None:
    """task.json scene_sha256.realism3 = the layer + its decals; realism.l3_key = the key it was built with."""
    tdir = Path(tdir)
    tj = tdir / "task.json"
    task = json.loads(tj.read_text())
    task.setdefault("scene_sha256", {})["realism3"] = realism3_sha(tdir)
    task.setdefault("realism", {})["l3_key"] = rep["key"]
    tj.write_text(json.dumps(task, indent=1, ensure_ascii=False) + "\n")


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("tids", nargs="*")
    ap.add_argument("--tasks-root", default=str(ROOT))
    ap.add_argument("--no-pin", action="store_true")
    ap.add_argument("--key", action="store_true", help="print the level-3 key and exit")
    a = ap.parse_args(argv)
    if a.key:
        print(key())
        return 0
    try:
        import pxr  # noqa: F401
    except ImportError:
        if os.path.exists(ORB_PYTHON) and os.path.realpath(sys.executable) != os.path.realpath(ORB_PYTHON):
            os.execv(ORB_PYTHON, [ORB_PYTHON, "-m", "tasks.kit.realism.level3", *(argv or sys.argv[1:])])
        raise
    for t in a.tids:
        td = Path(a.tasks_root) / t
        rep = build_task(td)
        if not a.no_pin:
            pin(td, rep)
        print(json.dumps({k: v if k != "labels" else len(v) for k, v in rep.items()}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
