"""Build a task's level-2 realism layer (tasks/<TID>/isaac/realism.usda + isaac/realism/*.jpg) and pin it in task.json.

    python3 -m tasks.kit.realism.build <TID> [<TID> ...]

The package doc (tasks/kit/realism/__init__.py) says what the layer does and the rules it keeps. Deterministic: the same
setting layer, task.json and class maps give the same bytes.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import zlib
from pathlib import Path

from . import (BAKED, CLASSES, DECAL_T, ITEM_MARGIN, KEEP_R, KEEP_Z, KIND_CLASS, LAYER, MIN_FACE, ORB_PYTHON, ROOT, TEX,
               _detail, _lin_to_srgb, _rough_map, _srgb_to_lin)
from .sites import profile

DRESS = "/World/Dressing"
BASE_R = 0.6           # m: iteration 2's low items keep this clear of the bench origin (the robot's lift base and cell)
LOOKS = f"{DRESS}/Looks"
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_H = "/usr/share/fonts/truetype/freefont/FreeSansBoldOblique.ttf"


def _np():
    import numpy as np

    return np


def _hex(c: str):
    h = c.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _lin(rgb):
    np = _np()
    return tuple(float(v) for v in _srgb_to_lin(np.asarray(rgb, np.float32)))


# ------------------------------------------------------------------------------------------------ geometry helpers
class Geo:
    """Collects render-only meshes (world coordinates baked into the points) and keeps the placement rules."""

    def __init__(self, stage, keepouts: dict, rng, sun=None):
        self.st, self.keep, self.rng, self.sun = stage, keepouts, rng, sun
        self.ignore: set = set()
        self.n = 0
        self.made: list[str] = []
        self.refused: list[str] = []
        self.boxes: list = []      # (lo, hi) of everything placed under the rules, so later items never overlap them
        self.floor_z = None        # iteration 2: the top below which an item counts as low (see ok)

    def ok(self, lo, hi) -> bool:
        """Placement rule: below KEEP_Z nothing within KEEP_R of the bench (horizontal distance of the box's nearest
        point to the bench origin), no overlap with an existing setting prim's box grown by ITEM_MARGIN (or with
        anything placed before), and in a sunlit setting no shadow of it on the bench region."""
        if lo[2] < KEEP_Z:
            nx = 0.0 if lo[0] <= 0 <= hi[0] else min(abs(lo[0]), abs(hi[0]))
            ny = 0.0 if lo[1] <= 0 <= hi[1] else min(abs(lo[1]), abs(hi[1]))
            # iteration 2: a low item (top under the work surfaces - 0.25 m) is below the arms' workspace; it only
            # keeps clear of the robot's own base (BASE_R)
            low = self.floor_z is not None and hi[2] <= self.floor_z
            if math.hypot(nx, ny) < (BASE_R if low else KEEP_R):
                return False
        for path, (a, b) in self.keep.items():
            if path in self.ignore:
                continue
            if all(lo[i] < b[i] + ITEM_MARGIN and hi[i] > a[i] - ITEM_MARGIN for i in range(3)):
                return False
        for (a, b) in self.boxes:
            if all(lo[i] < b[i] - 1e-4 and hi[i] > a[i] + 1e-4 for i in range(3)):
                return False
        if self.sun is not None and hi[2] > 0.76:
            dx, dy, dz = self.sun          # direction the light travels (dz < 0)
            for x in (lo[0], hi[0]):
                for y in (lo[1], hi[1]):
                    t = (hi[2] - 0.76) / max(-dz, 1e-3)
                    for f in (0.25, 0.5, 0.75, 1.0):
                        if math.hypot(x + f * t * dx, y + f * t * dy) < KEEP_R:
                            return False
        return True

    def fits(self, size, centre, yaw_deg=0.0) -> bool:
        lo, hi = self._aabb(size, centre, yaw_deg)
        return self.ok(lo, hi)

    @staticmethod
    def _aabb(size, centre, yaw_deg=0.0):
        c, s = abs(math.cos(math.radians(yaw_deg))), abs(math.sin(math.radians(yaw_deg)))
        hx = (c * size[0] + s * size[1]) / 2
        hy = (s * size[0] + c * size[1]) / 2
        hz = size[2] / 2
        return [centre[0] - hx, centre[1] - hy, centre[2] - hz], [centre[0] + hx, centre[1] + hy, centre[2] + hz]

    def mesh(self, name, pts, cnt, idx, nrm=None, st_uv=None, material=None, group="Room"):
        from pxr import Gf, Sdf, UsdGeom, UsdShade

        self.n += 1
        path = f"{DRESS}/{group}/{prim_name(name)}_{self.n:04d}"
        m = UsdGeom.Mesh.Define(self.st, path)
        m.CreatePointsAttr([Gf.Vec3f(*map(float, p)) for p in pts])
        m.CreateFaceVertexCountsAttr(list(cnt))
        m.CreateFaceVertexIndicesAttr(list(idx))
        m.CreateSubdivisionSchemeAttr("none")
        if nrm is not None:
            m.CreateNormalsAttr([Gf.Vec3f(*map(float, v)) for v in nrm])
            m.SetNormalsInterpolation("faceVarying" if len(nrm) == len(idx) else "vertex")
        if st_uv is not None:
            pv = UsdGeom.PrimvarsAPI(m).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray,
                                                      UsdGeom.Tokens.faceVarying if len(st_uv) == len(idx) else UsdGeom.Tokens.vertex)
            pv.Set([Gf.Vec2f(*map(float, u)) for u in st_uv])
        lo = [min(p[i] for p in pts) for i in range(3)]
        hi = [max(p[i] for p in pts) for i in range(3)]
        m.CreateExtentAttr([Gf.Vec3f(*lo), Gf.Vec3f(*hi)])
        if material is not None:
            UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(material)
        self.made.append(path)
        return m

    def _prim(self, typ, name, group, material):
        from pxr import UsdShade

        self.n += 1
        path = f"{DRESS}/{group}/{prim_name(name)}_{self.n:04d}"
        g = typ.Define(self.st, path)
        if material is not None:
            UsdShade.MaterialBindingAPI.Apply(g.GetPrim()).Bind(material)
        self.made.append(path)
        return g

    def box(self, name, size, centre, material, yaw_deg=0.0, r=None, group="Room", check=True):
        """A render-only box (a UsdGeom.Cube, size 1, scaled; the photo materials are world-projected, so no UVs)."""
        from pxr import Gf, UsdGeom

        lo, hi = self._aabb(size, centre, yaw_deg)
        if check and not self.ok(lo, hi):
            self.refused.append(name)
            return None
        self.boxes.append((lo, hi))
        g = self._prim(UsdGeom.Cube, name, group, material)
        g.CreateSizeAttr(1.0)
        g.AddTranslateOp().Set(Gf.Vec3d(*map(float, centre)))
        if yaw_deg:
            g.AddRotateZOp().Set(float(yaw_deg))
        g.AddScaleOp().Set(Gf.Vec3f(*map(float, size)))
        return g

    def cyl(self, name, radius, height, centre, material, axis="Z", group="Room", check=True, n=None):
        from pxr import Gf, UsdGeom

        h = {"X": (height, 2 * radius, 2 * radius), "Y": (2 * radius, height, 2 * radius), "Z": (2 * radius, 2 * radius, height)}[axis]
        lo, hi = self._aabb(h, centre)
        if check and not self.ok(lo, hi):
            self.refused.append(name)
            return None
        self.boxes.append((lo, hi))
        g = self._prim(UsdGeom.Cylinder, name, group, material)
        g.CreateRadiusAttr(float(radius))
        g.CreateHeightAttr(float(height))
        g.CreateAxisAttr(axis)
        g.CreateExtentAttr([Gf.Vec3f(-radius, -radius, -height / 2) if axis == "Z" else Gf.Vec3f(*[-v / 2 for v in h]),
                            Gf.Vec3f(radius, radius, height / 2) if axis == "Z" else Gf.Vec3f(*[v / 2 for v in h])])
        g.AddTranslateOp().Set(Gf.Vec3d(*map(float, centre)))
        return g

    def sphere(self, name, radius, centre, material, scale=(1.0, 1.0, 1.0), group="Room"):
        from pxr import Gf, UsdGeom

        g = self._prim(UsdGeom.Sphere, name, group, material)
        g.CreateRadiusAttr(float(radius))
        g.CreateExtentAttr([Gf.Vec3f(-radius, -radius, -radius), Gf.Vec3f(radius, radius, radius)])
        g.AddTranslateOp().Set(Gf.Vec3d(*map(float, centre)))
        g.AddScaleOp().Set(Gf.Vec3f(*map(float, scale)))
        return g

    def quad(self, name, centre, normal_axis, w, h, material, yaw_deg=0.0, group="Room", check=True):
        """A decal quad (UV 0..1) facing `normal_axis` ("+x", "-x", "+y", "-y", "-z"); w along the face's horizontal,
        h along its vertical (for -z: w along x, h along y)."""
        cx, cy, cz = centre
        hw, hh = w / 2, h / 2
        if normal_axis == "+x":
            P = [(cx, cy - hw, cz - hh), (cx, cy + hw, cz - hh), (cx, cy + hw, cz + hh), (cx, cy - hw, cz + hh)]
            nv = (1, 0, 0)
        elif normal_axis == "-x":
            P = [(cx, cy + hw, cz - hh), (cx, cy - hw, cz - hh), (cx, cy - hw, cz + hh), (cx, cy + hw, cz + hh)]
            nv = (-1, 0, 0)
        elif normal_axis == "+y":
            P = [(cx + hw, cy, cz - hh), (cx - hw, cy, cz - hh), (cx - hw, cy, cz + hh), (cx + hw, cy, cz + hh)]
            nv = (0, 1, 0)
        elif normal_axis == "-y":
            P = [(cx - hw, cy, cz - hh), (cx + hw, cy, cz - hh), (cx + hw, cy, cz + hh), (cx - hw, cy, cz + hh)]
            nv = (0, -1, 0)
        elif normal_axis == "-z":
            P = [(cx - hw, cy + hh, cz), (cx + hw, cy + hh, cz), (cx + hw, cy - hh, cz), (cx - hw, cy - hh, cz)]
            nv = (0, 0, -1)
        elif normal_axis == "+z":
            P = [(cx - hw, cy - hh, cz), (cx + hw, cy - hh, cz), (cx + hw, cy + hh, cz), (cx - hw, cy + hh, cz)]
            nv = (0, 0, 1)
        else:
            raise ValueError(normal_axis)
        if yaw_deg:
            c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
            P = [(cx + c * (p[0] - cx) - s * (p[1] - cy), cy + s * (p[0] - cx) + c * (p[1] - cy), p[2]) for p in P]
            nv = (c * nv[0] - s * nv[1], s * nv[0] + c * nv[1], nv[2])
        if check and not self.ok([min(p[i] for p in P) for i in range(3)], [max(p[i] for p in P) for i in range(3)]):
            self.refused.append(name)
            return None
        return self.mesh(name, P, [4], [0, 1, 2, 3], [nv] * 4, [(0, 0), (1, 0), (1, 1), (0, 1)], material, group)


def prim_name(name: str) -> str:
    """A valid USD prim name: a wall side's sign spelled out ('wall+x' -> 'wall_px', 'cove-y' -> 'cove_ny'), any other
    character outside [A-Za-z0-9_] -> '_'. Names that were already valid are unchanged (so are the layers built
    from them)."""
    return "".join(c if (c.isascii() and (c.isalnum() or c == "_")) else {"+": "_p", "-": "_n"}.get(c, "_") for c in name)


class Looks:
    """OmniPBR render materials under /World/Dressing/Looks (D48's form: world-projected maps on visual prims)."""

    def __init__(self, stage, tdir: Path, iteration: int = 1):
        self.st, self.tdir, self.iteration = stage, tdir, int(iteration or 1)
        self.cache: dict = {}
        self.baked: list[Path] = []
        (tdir / BAKED).mkdir(parents=True, exist_ok=True)

    def omnipbr(self, name, *, albedo=None, rough=None, normal=None, scale=1.0, color=(0.5, 0.5, 0.5), roughness=0.5,
                metallic=0.0, project=True, bump=1.0, emissive=None, tint=(1.0, 1.0, 1.0), rough_influence=1.0):
        from pxr import Sdf, UsdShade

        path = f"{LOOKS}/{name}"
        if path in self.cache:
            return self.cache[path]
        m = UsdShade.Material.Define(self.st, path)
        sh = UsdShade.Shader.Define(self.st, f"{path}/Shader")
        sh.SetSourceAsset(Sdf.AssetPath("OmniPBR.mdl"), "mdl")
        sh.SetSourceAssetSubIdentifier("OmniPBR", "mdl")
        if albedo:
            a = sh.CreateInput("diffuse_texture", Sdf.ValueTypeNames.Asset)
            a.Set(Sdf.AssetPath(albedo))
            a.GetAttr().SetMetadata("colorSpace", "sRGB")
            sh.CreateInput("diffuse_tint", Sdf.ValueTypeNames.Color3f).Set(tuple(map(float, tint)))
        sh.CreateInput("diffuse_color_constant", Sdf.ValueTypeNames.Color3f).Set(tuple(map(float, color)))
        if rough:
            r = sh.CreateInput("reflectionroughness_texture", Sdf.ValueTypeNames.Asset)
            r.Set(Sdf.AssetPath(rough))
            r.GetAttr().SetMetadata("colorSpace", "raw")
            sh.CreateInput("reflection_roughness_texture_influence", Sdf.ValueTypeNames.Float).Set(float(rough_influence))
        sh.CreateInput("reflection_roughness_constant", Sdf.ValueTypeNames.Float).Set(float(roughness))
        sh.CreateInput("metallic_constant", Sdf.ValueTypeNames.Float).Set(float(metallic))
        if normal:
            nm = sh.CreateInput("normalmap_texture", Sdf.ValueTypeNames.Asset)
            nm.Set(Sdf.AssetPath(normal))
            nm.GetAttr().SetMetadata("colorSpace", "raw")
            sh.CreateInput("bump_factor", Sdf.ValueTypeNames.Float).Set(float(bump))
        if emissive is not None:
            ecol, eint = emissive
            sh.CreateInput("enable_emission", Sdf.ValueTypeNames.Bool).Set(True)
            sh.CreateInput("emissive_color", Sdf.ValueTypeNames.Color3f).Set(tuple(map(float, ecol)))
            sh.CreateInput("emissive_intensity", Sdf.ValueTypeNames.Float).Set(float(eint))
        if project:
            sh.CreateInput("project_uvw", Sdf.ValueTypeNames.Bool).Set(True)
            sh.CreateInput("world_or_object", Sdf.ValueTypeNames.Bool).Set(True)
            sh.CreateInput("texture_scale", Sdf.ValueTypeNames.Float2).Set((float(scale), float(scale)))
        out = sh.CreateOutput("out", Sdf.ValueTypeNames.Token)
        for k in ("surface", "displacement", "volume"):
            m.CreateOutput(f"mdl:{k}", Sdf.ValueTypeNames.Token).ConnectToSource(out)
        pv = UsdShade.Shader.Define(self.st, f"{path}/Preview")
        pv.CreateIdAttr("UsdPreviewSurface")
        pv.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(tuple(map(float, color)))
        pv.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(float(roughness))
        m.CreateSurfaceOutput().ConnectToSource(pv.ConnectableAPI(), "surface")
        self.cache[path] = m
        return m

    def surface(self, cls: str, color_lin, roughness: float = None, metallic: float = 0.0):
        """A worn photo material of class `cls` whose mean colour is `color_lin` (linear RGB): the shared class detail
        map (mean 0.5) tinted by 2 x the colour, the class roughness map around the material's roughness, the class
        normal map; all world-projected at the class's tile size."""
        src, tile, _c, _ch, rspan, nstr, _w = CLASSES[cls]
        r0 = float(roughness if roughness is not None else 0.55)
        tint = tuple(round(2.0 * float(v), 4) for v in color_lin)
        key = f"{cls}_{int(tint[0] * 1e4):05d}_{int(tint[1] * 1e4):05d}_{int(tint[2] * 1e4):05d}_{int(r0 * 100):02d}_{int(metallic * 10)}"
        name = f"s_{key}"
        if f"{LOOKS}/{name}" in self.cache:
            return self.cache[f"{LOOKS}/{name}"]
        infl = 0.6
        const = min(1.0, max(0.0, (r0 - infl * 0.5) / (1 - infl)))
        T = "../../kit/realism/textures" + ("" if self.iteration < 2 else f"/v{self.iteration}")
        return self.omnipbr(name, albedo=f"{T}/{cls}_detail.jpg", rough=f"{T}/{cls}_rough.jpg", normal=f"{T}/{cls}_normal.jpg",
                            scale=1.0 / tile, color=tuple(float(v) for v in color_lin), tint=tint, roughness=const,
                            rough_influence=infl, metallic=metallic, bump=1.0)

    def decal(self, name: str, img, roughness=0.45, metallic=0.0, emissive=None):
        """A UV'd decal material (signs, labels, notices, panels) from a PIL image, baked into isaac/realism/."""
        f = self.tdir / BAKED / f"d_{name}.jpg"
        img.convert("RGB").save(f, quality=88)
        self.baked.append(f)
        return self.omnipbr(f"d_{name}", albedo=f"./realism/{f.name}", roughness=roughness, metallic=metallic,
                            project=False, emissive=emissive)

    def plain(self, name, color_lin, roughness=0.5, metallic=0.0, emissive=None):
        return self.omnipbr(f"p_{name}", color=color_lin, roughness=roughness, metallic=metallic, project=False,
                            emissive=emissive)


# ------------------------------------------------------------------------------------------------ reading the setting
def _bbox(cache, prim):
    r = cache.ComputeWorldBound(prim).ComputeAlignedRange()
    if r.IsEmpty():
        return None
    return [float(v) for v in r.GetMin()], [float(v) for v in r.GetMax()]


def _shader_info(stage, mat_path: str) -> dict:
    """(colour as linear RGB, roughness, metallic, texture kind) of a setting material (tasks.kit.build's form: a
    UsdPreviewSurface whose diffuse comes from a UsdUVTexture `tex` scaled by the colour, or a plain one)."""
    from pxr import UsdShade

    sh = UsdShade.Shader(stage.GetPrimAtPath(f"{mat_path}/Shader"))
    out = {"color": (0.5, 0.5, 0.5), "roughness": 0.55, "metallic": 0.0, "kind": "none", "opacity": 1.0}
    if not sh:
        return out
    tx = stage.GetPrimAtPath(f"{mat_path}/tex")
    if tx and tx.IsValid():
        t = UsdShade.Shader(tx)
        sc = t.GetInput("scale").Get()
        f = str(t.GetInput("file").Get().path)
        out["color"] = (float(sc[0]), float(sc[1]), float(sc[2]))
        out["kind"] = Path(f).stem
        b = t.GetInput("bias").Get()
        out["roughness"] = float(b[3] + sc[3] / 2) if b is not None else 0.55
    else:
        dc = sh.GetInput("diffuseColor")
        if dc and dc.Get() is not None:
            out["color"] = tuple(float(v) for v in dc.Get())
        ri = sh.GetInput("roughness")
        if ri and ri.Get() is not None:
            out["roughness"] = float(ri.Get())
    mi = sh.GetInput("metallic")
    if mi and mi.Get() is not None:
        out["metallic"] = float(mi.Get())
    op = sh.GetInput("opacity")
    if op and op.Get() is not None:
        out["opacity"] = float(op.Get())
    return out


_SMALL = ("clock", "book", "coffee", "extinguisher", "mug", "phone", "sign", "cup", "bottle", "can_", "tape")
_LARGE = ("rack", "shelf", "shelv", "cabinet", "desk", "table", "locker", "cart", "pallet", "door", "fridge")


def _dressing_size(asset: str, scale: float) -> tuple[float, float]:
    """A library dressing model's keep-out (half-width, height) from its name (the models are not resolved here)."""
    a = asset.lower()
    if any(k in a for k in _LARGE):
        r, h = 1.0, 2.3
    elif any(k in a for k in _SMALL):
        r, h = 0.3, 0.7
    else:
        r, h = 0.55, 1.4
    return r * max(scale, 1.0), h * max(scale, 1.0)


def analyse(stage, task: dict) -> dict:
    """The setting as the layer sees it: the site floor (the collider box), keep-outs (every visual and collider prim
    of the setting and every task prop, as world boxes; library dressing as a 0.7 m x 2.2 m column at its spot; the
    hero camera's line of sight as a chain of boxes), the visual surfaces with their materials, the opaque wall-like
    surfaces facing the bench, and the light rig."""
    from pxr import Usd, UsdGeom, UsdPhysics

    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render, UsdGeom.Tokens.guide])
    setting = stage.GetPrimAtPath("/World/Setting")
    floor, keep, walls, surfaces = None, {}, [], []
    infos: dict = {}
    for q in Usd.PrimRange(setting):
        if q.GetTypeName() not in ("Mesh", "Cube", "Cylinder", "Sphere", "Capsule", "Cone"):
            continue
        path = str(q.GetPath())
        if path.startswith("/World/Setting/dressing"):
            continue
        bb = _bbox(cache, q)
        if bb is None:
            continue
        lo, hi = bb
        d = [hi[i] - lo[i] for i in range(3)]
        coll = q.HasAPI(UsdPhysics.CollisionAPI)
        if coll and q.GetName() == "floor" and d[0] * d[1] >= 9.0 and hi[2] <= 0.01:
            floor = {"prim": path, "lo": lo, "hi": hi}
            continue
        if hi[2] <= 0.03 and d[0] * d[1] >= 4.0:      # a floor-level sheet (rug, mat, ground cover): not an obstacle
            pass
        else:
            keep[path] = bb
        if coll:
            continue
        rel = q.GetRelationship("material:binding")
        if not rel or not rel.GetTargets():
            continue
        mat = str(rel.GetTargets()[0])
        if mat not in infos:
            infos[mat] = _shader_info(stage, mat)
        surfaces.append({"prim": path, "lo": lo, "hi": hi, "dims": d, "material": mat})
        thin = min(d[0], d[1])
        if d[2] >= 1.2 and max(d[0], d[1]) >= 0.9 and thin <= 0.3 and infos[mat]["opacity"] >= 0.99 \
                and not any(k in path.lower() for k in ("glaz", "glass", "window", "pane")):
            axis = "x" if d[0] < d[1] else "y"
            c = (lo[0] + hi[0]) / 2 if axis == "x" else (lo[1] + hi[1]) / 2
            side = ("+" if c > 0 else "-") + axis
            face = (lo[0] if c > 0 else hi[0]) if axis == "x" else (lo[1] if c > 0 else hi[1])
            span = (lo[1], hi[1]) if axis == "x" else (lo[0], hi[0])
            walls.append({"prim": path, "side": side, "face": face, "lo": span[0], "hi": span[1], "z0": lo[2], "z1": hi[2]})
    for p in stage.GetPrimAtPath("/World/Props").GetChildren():
        bb = _bbox(cache, p)
        if bb:
            keep[str(p.GetPath())] = bb
    for k, dd in enumerate(task.get("dressing") or []):
        x, y, z = (list(dd.get("at") or [0, 0, 0]) + [0, 0, 0])[:3]
        r, h = _dressing_size(str(dd.get("asset") or ""), float(dd.get("scale") or 1.0))
        keep[f"dressing{k}"] = ([x - r, y - r, z - 0.05], [x + r, y + r, z + h])
    hero = task.get("hero") or {}
    if hero.get("eye") and hero.get("target"):
        e, t = hero["eye"], hero["target"]
        for k in range(11):
            f = k / 10
            c = [e[i] + f * (t[i] - e[i]) for i in range(3)]
            keep[f"hero{k}"] = ([c[0] - 0.25, c[1] - 0.25, c[2] - 0.25], [c[0] + 0.25, c[1] + 0.25, c[2] + 0.25])
    lights = []
    for p in stage.GetPrimAtPath("/World/Lights").GetChildren():
        t = p.GetTypeName()
        xf = UsdGeom.Xformable(p)
        at, rot = [0.0, 0.0, 0.0], None
        for op in xf.GetOrderedXformOps():
            if op.GetOpType() == UsdGeom.XformOp.TypeTranslate:
                at = [float(v) for v in op.Get()]
            elif op.GetOpType() == UsdGeom.XformOp.TypeRotateXYZ:
                rot = [float(v) for v in op.Get()]
        L = {"name": p.GetName(), "type": t, "at": at, "rot": rot, "intensity": float(p.GetAttribute("inputs:intensity").Get() or 0),
             "world": [list(map(float, r)) for r in xf.ComputeLocalToWorldTransform(Usd.TimeCode.Default())]}
        for a in ("width", "height", "radius"):
            v = p.GetAttribute(f"inputs:{a}")
            if v and v.HasValue():
                L[a] = float(v.Get())
        cct = p.GetAttribute("inputs:colorTemperature")
        en = p.GetAttribute("inputs:enableColorTemperature")
        L["cct"] = float(cct.Get()) if cct and cct.HasValue() and en and en.Get() else None
        lights.append(L)
    sun = None
    for L in lights:
        if L["type"] == "DistantLight":
            m = L["world"]                     # row-vector convention: the light shines along its local -Z
            d = [-m[2][0], -m[2][1], -m[2][2]]
            if d[2] < -0.05:
                sun = d
    return {"floor": floor, "keep": keep, "walls": walls, "surfaces": surfaces, "infos": infos, "lights": lights, "sun": sun}


def _cct_rgb(k: float | None):
    """Approximate linear RGB of a black body at k kelvin (normalised to max 1)."""
    if not k:
        return (1.0, 1.0, 1.0)
    t = k / 100.0
    r = 1.0 if t <= 66 else min(1.0, 1.292936 * (t - 60) ** -0.1332047592)
    g = (0.39008157 * math.log(t) - 0.63184144) if t <= 66 else 1.129890861 * (t - 60) ** -0.0755148492
    b = 1.0 if t >= 66 else (0.0 if t <= 19 else 0.5432067891 * math.log(t - 10) - 1.19625408)
    rgb = [max(0.0, min(1.0, v)) for v in (r, g, b)]
    lin = _lin(rgb)
    m = max(lin) or 1.0
    return tuple(v / m for v in lin)


# ------------------------------------------------------------------------------------------------ 1. surfaces
def classify(s: dict, info: dict, site: dict) -> str | None:
    """The material class of a visual surface, or None (it keeps its material): thin decals, small parts, glazing and
    flat-finish ("none") materials keep theirs."""
    d = s["dims"]
    faces = (d[0] * d[1], d[0] * d[2], d[1] * d[2])
    if min(d) < DECAL_T or max(faces) < MIN_FACE or info["opacity"] < 0.99 or info["kind"] == "none":
        return None
    cls = KIND_CLASS.get(info["kind"], "coated")
    col = info["color"]
    lum = 0.2126 * col[0] + 0.7152 * col[1] + 0.0722 * col[2]
    wall_like = d[2] >= 1.2 and max(d[0], d[1]) >= 0.9 and min(d[0], d[1]) <= 0.3
    if cls == "coated":
        if wall_like and info["metallic"] < 0.3:
            cls = site.get("wall") or "painted_wall"
            if cls == "panel" and info["metallic"] < 0.3 and lum < 0.3:
                cls = "painted_wall"
        elif s["lo"][2] >= KEEP_Z and d[2] < 0.2 and d[0] * d[1] >= 1.0:
            cls = site.get("ceiling") or "coated"
        elif info["metallic"] >= 0.5:
            cls = "stainless"
    elif cls == "plywood" and min(d) >= 0.025 and d[0] * d[1] >= 0.1 and d[2] <= 0.12:
        cls = "timber"                      # a thick horizontal top: butcher block / solid timber
    elif cls == "cardboard":
        cls = "cardboard" if (col[0] - col[2]) > 0.02 else "fabric"
    elif cls == "brushed" and info["metallic"] < 0.3:
        cls = "coated"
    if cls in ("ceiling_tile", "deck", "block", "panel") and not wall_like and not (s["lo"][2] >= KEEP_Z):
        cls = "coated"
    return cls


def surfaces(stage, looks: Looks, an: dict, site: dict) -> dict:
    """Rebind every large visual surface of the setting to its worn photo material (render binding only; the prim is
    never a collider: colliders are separate guide prims)."""
    rebound = {}
    for s in an["surfaces"]:
        info = an["infos"][s["material"]]
        cls = classify(s, info, site)
        if cls is None:
            continue
        met = info["metallic"] if cls in ("brushed", "stainless") else 0.0
        mat = looks.surface(cls, info["color"], info["roughness"], met)
        stage.OverridePrim(s["prim"]).CreateRelationship("material:binding", custom=False).SetTargets([mat.GetPath()])
        rebound[s["prim"]] = cls
    return rebound


# ------------------------------------------------------------------------------------------------ decal art
def _font(path, px):
    from PIL import ImageFont

    return ImageFont.truetype(path, max(6, int(px)))


def notice_img(title: str, lines: list[str], w_mm=210, h_mm=297, color=(250, 250, 246), band=(30, 60, 120), seed=0):
    from PIL import Image, ImageDraw

    S = 3
    W, H = w_mm * S, h_mm * S
    im = Image.new("RGB", (W, H), color)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, int(H * 0.16)], fill=band)
    fb = _font(FONT_B, H * 0.06)
    tw = d.textlength(title, font=fb)
    if tw > W * 0.9:
        fb = _font(FONT_B, H * 0.06 * W * 0.9 / tw)
    d.text((int(W * 0.05), int(H * 0.045)), title, font=fb, fill=(255, 255, 255))
    f = _font(FONT, H * 0.034)
    y = int(H * 0.22)
    for ln in lines:
        while d.textlength(ln, font=f) > W * 0.9 and len(ln) > 4:
            ln = ln[:-1]
        d.text((int(W * 0.06), y), ln, font=f, fill=(25, 25, 28))
        y += int(H * 0.07)
    d.rectangle([int(W * 0.06), int(H * 0.9), int(W * 0.5), int(H * 0.905)], fill=(120, 120, 124))
    return im


def sign_img(text: str, w_mm: int, h_mm: int, bg, fg, sub: str | None = None):
    from PIL import Image, ImageDraw

    S = 3
    W, H = w_mm * S, h_mm * S
    im = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(im)
    f = _font(FONT_B, H * (0.5 if not sub else 0.38))
    tw = d.textlength(text, font=f)
    if tw > W * 0.88:
        f = _font(FONT_B, H * (0.5 if not sub else 0.38) * W * 0.88 / tw)
        tw = d.textlength(text, font=f)
    d.text(((W - tw) / 2, H * (0.2 if not sub else 0.1)), text, font=f, fill=fg)
    if sub:
        fs = _font(FONT, H * 0.2)
        sw = d.textlength(sub, font=fs)
        d.text(((W - sw) / 2, H * 0.62), sub, font=fs, fill=fg)
    return im


def label_img(lines: list[str], w_mm=100, h_mm=70, seed=0, barcode=True):
    from PIL import Image, ImageDraw

    np = _np()
    rng = np.random.default_rng(seed)
    S = 4
    W, H = w_mm * S, h_mm * S
    im = Image.new("RGB", (W, H), (246, 245, 240))
    d = ImageDraw.Draw(im)
    f = _font(FONT_B, H * 0.13)
    fs = _font(FONT, H * 0.10)
    y = int(H * 0.06)
    for i, ln in enumerate(lines):
        d.text((int(W * 0.05), y), ln, font=f if i == 0 else fs, fill=(20, 20, 22))
        y += int(H * (0.17 if i == 0 else 0.13))
    if barcode:
        x = int(W * 0.06)
        while x < W * 0.94:
            bw = int(rng.integers(1, 4)) * S // 2 + 1
            d.rectangle([x, int(H * 0.66), x + bw - 1, int(H * 0.92)], fill=(15, 15, 15))
            x += bw + int(rng.integers(1, 4)) * S // 2
    return im


def panel_img(seed=0):
    """An instrument front panel: a small LCD, status LEDs, channel jacks, a brand-less model line."""
    from PIL import Image, ImageDraw

    np = _np()
    rng = np.random.default_rng(seed)
    S = 3
    W, H = 440 * S, 140 * S
    im = Image.new("RGB", (W, H), (58, 62, 66))
    d = ImageDraw.Draw(im)
    d.rectangle([20 * S, 20 * S, 150 * S, 70 * S], fill=(20, 60, 50))
    f = _font(FONT, 12 * S)
    d.text((26 * S, 28 * S), f"CH {int(rng.integers(1, 16)):02d}  {rng.uniform(3.2, 4.1):.3f} V", font=f, fill=(140, 230, 190))
    d.text((26 * S, 46 * S), f"{rng.uniform(0.2, 2.5):.2f} A  CC", font=f, fill=(140, 230, 190))
    for k in range(8):
        x = (180 + k * 30) * S
        on = rng.uniform() < 0.6
        d.ellipse([x, 30 * S, x + 8 * S, 38 * S], fill=(60, 210, 90) if on else (40, 60, 44))
        d.ellipse([x - 4 * S, 80 * S, x + 12 * S, 96 * S], fill=(200, 40, 40) if k % 2 else (30, 30, 30))
        d.ellipse([x, 84 * S, x + 8 * S, 92 * S], fill=(15, 15, 15))
    d.text((20 * S, 110 * S), "8-CH CELL CYCLER   5 V / 6 A", font=_font(FONT_B, 10 * S), fill=(200, 200, 200))
    return im


def book_spines(n: int, seed: int):
    """[(colour sRGB, thickness m, height m, has_label)] for a shelf of books."""
    np = _np()
    rng = np.random.default_rng(seed)
    pal = [(120, 30, 30), (30, 50, 100), (30, 80, 50), (180, 160, 120), (60, 60, 64), (200, 190, 170), (140, 90, 40),
           (90, 40, 80), (30, 30, 34), (170, 60, 40), (40, 100, 120), (220, 210, 190)]
    out = []
    for _ in range(n):
        c = pal[int(rng.integers(0, len(pal)))]
        out.append((c, float(rng.uniform(0.016, 0.045)),
                    float(rng.uniform(0.20, 0.29)), bool(rng.uniform() < 0.7)))
    return out


# ------------------------------------------------------------------------------------------------ the task's layer
FIXED_TEXT = ["EXIT", "FIRE", "EXTINGUISHER", "STAFF ONLY", "SKU", "ITEM", "PART", "LOT", "QTY", "RCVD", "PICK", "STOCK",
              "ABC  DRY CHEMICAL", "5 LB  UL RATED", "INSPECT MONTHLY", "8-CH CELL CYCLER   5 V / 6 A", "CH 01  3.500 V",
              "1.20 A  CC", "SHIFT LOG", "Date   Time   Initials   Note", "FIRST AID", "RCVD 11/16", "QTY 12"]


def _lint_text(site: dict) -> list[str]:
    """Every word the layer prints (notices, signs) through the Veil lint; a dirty word refuses the build."""
    sys.path.insert(0, str(ROOT.parent))
    from veil import core as V

    texts = [t for (t, lines) in site.get("notices", []) for t in [t, *lines]] + FIXED_TEXT
    return [f"{t!r}: {v}" for t in texts for v in V.lint(t, "realism")]


def wall_pieces(w: dict, keep: dict) -> set:
    """The setting prims that are part of a wall's surface (ribs, panels, trim strips): flush with its face (within
    5 cm), thinner than 3 cm in its normal, at least 1 m tall, inside its span. Posters and boards are shorter."""
    ax = 0 if w["side"].endswith("x") else 1
    out = set()
    for path, (lo, hi) in keep.items():
        if not path.startswith("/World/Setting/"):
            continue
        if hi[ax] - lo[ax] < 0.03 and min(abs(lo[ax] - w["face"]), abs(hi[ax] - w["face"])) < 0.05 \
                and hi[2] - lo[2] >= 1.0 and lo[1 - ax] >= w["lo"] - 0.05 and hi[1 - ax] <= w["hi"] + 0.05:
            out.add(path)
    return out


def merge_walls(walls: list, keep: dict | None = None) -> list:
    """Co-planar wall pieces (same side, faces within 0.2 m, overlapping spans: a wall and its panelling or trim) as one
    wall: the innermost face, the union of the spans and heights, every piece's prim (none of them an obstacle to what
    is mounted on the wall)."""
    out: list = []
    for w in sorted(walls, key=lambda w: (w["side"], abs(w["face"]))):
        w = {**w, "prims": {w["prim"]} if w.get("prim") else set()}
        for m in out:
            if m["side"] == w["side"] and abs(abs(m["face"]) - abs(w["face"])) < 0.2 and w["lo"] < m["hi"] and w["hi"] > m["lo"]:
                m["face"] = m["face"] if abs(m["face"]) <= abs(w["face"]) else w["face"]
                m["lo"], m["hi"] = min(m["lo"], w["lo"]), max(m["hi"], w["hi"])
                m["z0"], m["z1"] = min(m["z0"], w["z0"]), max(m["z1"], w["z1"])
                m["prims"] |= w["prims"]
                break
        else:
            out.append(w)
    for m in out:
        if keep:
            m["prims"] |= wall_pieces(m, keep)
    return out


def build_task(tdir: Path) -> dict:
    """Write tasks/<TID>/isaac/realism.usda (+ isaac/realism/*.jpg) from the committed setting layer. -> report."""
    import shutil

    from pxr import Sdf, Usd

    from .room import daylight, fixtures, floor_sheet, walls_and_ceiling, wall_services
    from .shelves import open_sides, shelving

    np = _np()
    tdir = Path(tdir)
    task = json.loads((tdir / "task.json").read_text())
    rz = task.get("realism") or {}
    if not rz.get("site"):
        raise SystemExit(f"{tdir.name}: task.json realism.site is required for dressing level 2")
    if any((c.get("lights") if isinstance(c, dict) else None) for c in ((task.get("layout") or {}).get("conditions") or {}).values()) \
            or (task.get("layout") or {}).get("lights"):
        raise SystemExit(f"{tdir.name}: a layout that overrides lights is not supported at dressing level 2 (fixtures)")
    site = profile(rz["site"])
    bad = _lint_text(site)
    if bad:
        raise SystemExit(f"realism: Veil lint refuses the site text: {bad[:5]}")
    setting = (tdir / "isaac" / "setting.usda").resolve()
    out = (tdir / LAYER).resolve()
    if (tdir / BAKED).exists():
        shutil.rmtree(tdir / BAKED)
    if out.exists():
        out.unlink()
    lay = Sdf.Layer.CreateNew(str(out))
    root = Sdf.Layer.CreateAnonymous(".usda")
    root.subLayerPaths = [str(out), str(setting)]
    st = Usd.Stage.Open(root)
    st.SetEditTarget(Usd.EditTarget(lay))
    an = analyse(st, task)
    rng = np.random.default_rng(5501)
    it = int(rz.get("iteration") or 1)
    G = Geo(st, an["keep"], rng, sun=an["sun"])
    L = Looks(st, tdir, it)
    rep = {"tid": task["id"], "site": rz["site"], "daylight": daylight(an), "sun": an["sun"]}
    if an["floor"]:
        rel = st.GetPrimAtPath(an["floor"]["prim"]).GetRelationship("material:binding")
        finfo = _shader_info(st, str(rel.GetTargets()[0])) if rel and rel.GetTargets() else {"color": (0.4, 0.4, 0.4), "roughness": 0.7}
        floor_sheet(G, L, an, site, finfo)
    rep["rebound"] = surfaces(st, L, an, site)
    wc = walls_and_ceiling(G, L, an, site)
    rep["added_walls"] = sorted(wc["walls"])
    rep["ceiling"] = wc["ceiling"]
    rep["fixtures"] = fixtures(G, L, an, site, wc["ceiling"])
    walls = merge_walls([w for w in an["walls"]] + list(wc["walls"].values()), an["keep"])
    rep["setting_walls"] = [f"{w['side']}@{w['face']:.2f}" for w in an["walls"]]
    rep["wall_services"] = wall_services(G, L, walls, site, wc["ceiling"], site.get("notices") or [])
    if it >= 2:   # iteration 2 (D55): the station around the robot cell
        from .station import floor_items, floor_tape, wall_extras

        rep["iteration"] = it
        rep["floor_tape"] = floor_tape(G, L, an)
        rep["floor_items"] = floor_items(G, L, an, site)
        rep["wall_extras"] = wall_extras(G, L, walls, site)
    rep["shelving"] = shelving(G, L, walls + (merge_walls(open_sides(an)) if daylight(an) else []), site, an)
    rep["added_prims"] = len(G.made)
    rep["refused"] = len(G.refused)
    lay.documentation = (f"{task['id']} kit realism level 2 (tasks.kit.realism, D55): visual-only overs (render material "
                         f"bindings) and render-only room dressing under /World/Dressing; site {rz['site']}")
    lay.Save()
    # normalise: Sdf writes the layer deterministically for the same authoring order; pin it
    rep["sha256"] = hashlib.sha256(out.read_bytes()).hexdigest()
    rep["baked"] = sorted(p.name for p in (tdir / BAKED).glob("*.jpg")) if (tdir / BAKED).exists() else []
    return rep


def maps_sha(iteration: int = 1) -> str:
    """sha256 over the shared class maps (tasks/kit/realism/textures[/v<i>]) a level-2 layer references."""
    from . import tex_dir

    h = hashlib.sha256()
    for p in sorted(tex_dir(iteration).glob("*.jpg")):
        h.update(p.name.encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def pin(tdir: Path, rep: dict) -> None:
    """task.json scene_sha256.realism = the layer + its baked maps (tasks.kit.realism_sha, checked by base_episode);
    scene_sha256.realism_maps = the shared class maps."""
    from .. import realism_sha

    tdir = Path(tdir)
    tj = tdir / "task.json"
    task = json.loads(tj.read_text())
    task.setdefault("scene_sha256", {})["realism"] = realism_sha(tdir)
    task["scene_sha256"]["realism_maps"] = maps_sha(int((task.get("realism") or {}).get("iteration") or 1))
    tj.write_text(json.dumps(task, indent=1, ensure_ascii=False) + "\n")


def main(argv=None) -> int:
    import argparse

    try:
        import pxr  # noqa: F401
    except ImportError:
        if os.path.exists(ORB_PYTHON) and os.path.realpath(sys.executable) != os.path.realpath(ORB_PYTHON):
            os.execv(ORB_PYTHON, [ORB_PYTHON, "-m", "tasks.kit.realism.build", *(argv or sys.argv[1:])])
        raise
    ap = argparse.ArgumentParser()
    ap.add_argument("tids", nargs="+")
    ap.add_argument("--tasks-root", default=str(ROOT))
    ap.add_argument("--no-pin", action="store_true")
    a = ap.parse_args(argv)
    for t in a.tids:
        td = Path(a.tasks_root) / t
        rep = build_task(td)
        if not a.no_pin:
            pin(td, rep)
        print(json.dumps({k: (v if k != "rebound" else {"n": len(v), "classes": sorted(set(v.values()))}) for k, v in rep.items()
                          if k not in ("baked",)}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
