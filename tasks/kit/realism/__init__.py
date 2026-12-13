"""Kit realism, dressing level 2 (D55): a visual-only layer that brings a task's setting up to the dressed lab's level.

A task opts in with `"dressing_level": 2` in task.json (absent or 1 = the kit's own dressing, byte-identical). For such a
task, `python3 -m tasks.kit.realism <TID>` writes `tasks/<TID>/isaac/realism.usda` (+ its baked maps in
`isaac/realism/`) from the task's committed setting layer and its site profile (`realism.site`, sites.py), and pins its
sha256 in task.json `scene_sha256.realism`. `tasks.kit.stage` sublayers it, strongest, over the setting layer.

What the layer does, the same for every task that opts in (designed from what real workrooms look like, never tuned on
a canary):

1. **Worn materials on every large surface.** Every visual prim of the setting with a face of at least 0.02 m^2 (floors,
   walls, benches, racks, boards, shelves, panels) gets a render material whose colour is its own colour (the mean is
   kept) times the detail of a photo-scanned CC0 material of its kind (ambientCG: concrete, painted block and plaster,
   plywood, butcher block, brushed and smudged steel, moulded plastic, rubber, cardboard, granite speckle, canvas), plus
   wear (grime, smears, fingerprints), a roughness map and a normal map (world-projected, so no UVs are needed). Kind:
   the finish the task already gives the surface (task.json `finishes` texture), its geometry (the floor, walls,
   ceilings) and the site profile.
   - The site floor is a collider (Orb's `site` floor box): it is never rebound. A visual-only floor sheet 2 mm above it
     carries the floor material instead.
   - Thin prims (labels, tape, print, < 3 mm) keep their own material.
2. **The rest of the room**, render-only meshes under /World/Dressing (no physics schema of any kind):
   - walls on every side of the site floor that the setting leaves open (only in a setting lit by its own fixtures: a
     daylight setting with a dome or distant light keeps its open sides, so no light is blocked), with a cove base,
     a door (frame, kick plate, lever, vision panel, sign), an exit sign, receptacles and conduit, a switch, a fire
     extinguisher with its sign, a notice board with the site's notices, a cable tray;
   - a ceiling (suspended tile, exposed deck or insulated panel, by site) in the same settings;
   - light fixtures: a housing with an emissive diffuser on every rect / disk light of the setting's own rig, sized to
     it (the light itself is untouched; the diffuser shows the luminance the light already has), and in a ceiling the
     site's fixture grid; the light rig, its intensities and colours are never changed;
   - shelving along the walls with the site's products (cartons with shipping labels, totes, books, pots, cases,
     instruments, sacks...), procedural meshes with the same photo materials and printed labels.
3. **Nothing in reach, nothing in a task view.** Below 2.2 m nothing is added within 1.3 m of the bench (horizontally)
   or within 0.10 m of any existing setting item, every task object and every work region included; above it only the
   ceiling and its fixtures. Everything the layer adds is farther from the cameras than the task region, so it can
   never occlude it.
4. **Visual only.** Overs author only `material:binding` on collider-free visual prims; added prims carry no physics,
   light or camera. `python3 -m tasks.kit.realism.check <TID>` proves it on the composed episode stage (veil.dressing
   check: every physics prim, collider transform and physics material identical between level 1 and level 2).

Sign and notice text is Veil-linted at build time (veil.core.lint); a dirty word refuses the build.
Needs pxr, numpy, PIL (the Orb venv): re-executes itself under ORB_PYTHON when the current python has no pxr.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEX = HERE / "textures"                      # shared class maps (detail, roughness, normal), committed
LAYER = "isaac/realism.usda"
BAKED = "isaac/realism"                      # per-task baked albedo / roughness maps (colour x class detail)
ROOT = HERE.parents[1]                       # tasks/
REPO = ROOT.parent
SRC_CACHE = Path(os.environ.get("JH_ACG_CACHE", "/data/jane-hegemon/cache/ambientcg"))
ORB_PYTHON = os.environ.get("ORB_PYTHON", "/data/jane-hegemon/orbsrc/orb-venv/bin/python")

KEEP_R = 1.30          # m: nothing below KEEP_Z within this horizontal radius of the bench (the robot's reach + margin)
KEEP_Z = 2.20          # m: above this only ceiling and fixtures
ITEM_MARGIN = 0.10     # m: clearance from every existing setting item's bounding box
MIN_FACE = 0.02        # m^2: a "large surface" has a face at least this big
DECAL_T = 0.003        # m: thinner prims are labels / tape / print: kept as they are


def level(task: dict) -> int:
    return int(task.get("dressing_level") or 1)


# ------------------------------------------------------------------------------------------------ the material classes
# class: (ambientCG source, metres per tile, detail contrast, chroma kept, roughness span, normal strength, wear)
CLASSES = {
    "concrete": ("Concrete034", 2.4, 1.35, 0.5, 0.25, 0.6, 0.8),
    "epoxy": ("Concrete034", 2.4, 0.55, 0.2, 0.15, 0.25, 0.5),
    "tile_floor": ("Tiles040", 2.44, 1.0, 0.25, 0.15, 0.5, 0.6),
    "quarry": ("Tiles110", 1.0, 0.9, 0.5, 0.2, 0.6, 0.7),
    "painted_wall": ("PaintedPlaster017", 2.0, 2.6, 0.2, 0.12, 0.5, 1.0),
    "block": ("PaintedPlaster017", 2.4, 2.2, 0.2, 0.12, 0.6, 0.9),     # + block coursing (0.4 x 0.2 m) drawn in
    "panel": ("Metal051A", 2.3, 1.6, 0.1, 0.10, 0.2, 0.9),             # insulated panel skin + 1.15 m seams, fine ribs
    "ceiling_tile": ("OfficeCeiling001", 3.66, 1.0, 0.1, 0.1, 0.5, 0.3),
    "deck": ("CorrugatedSteel007A", 2.0, 0.8, 0.0, 0.15, 0.7, 0.5),
    "plywood": ("Wood087", 1.2, 1.0, 0.5, 0.15, 0.4, 0.6),
    "timber": ("WoodFloor051", 1.5, 1.0, 0.5, 0.15, 0.5, 0.7),
    "brushed": ("Metal009", 0.6, 1.0, 0.0, 0.25, 0.3, 0.6),
    "stainless": ("Metal012", 1.0, 1.0, 0.0, 0.2, 0.2, 0.7),
    "coated": ("Plastic013A", 1.0, 2.0, 0.0, 0.15, 0.25, 0.8),          # powder coat, laminate, painted metal
    "plastic": ("Plastic010", 0.6, 1.5, 0.0, 0.15, 0.3, 0.7),
    "rubber": ("Rubber004", 0.6, 1.0, 0.0, 0.1, 0.5, 0.6),
    "cardboard": ("Cardboard004", 0.8, 1.0, 0.3, 0.1, 0.4, 0.5),
    "speckle": ("Granite005A", 0.6, 1.0, 0.3, 0.1, 0.4, 0.5),
    "fabric": ("Fabric030", 0.5, 1.2, 0.2, 0.1, 0.6, 0.6),
}
KIND_CLASS = {"wood": "plywood", "brushed": "brushed", "speckle": "speckle", "plastic": "plastic", "rubber": "rubber",
              "fibre": "cardboard", "grime": "coated"}
N_DETAIL = 512
N_NORMAL = 512


def _np():
    import numpy as np

    return np


def _srgb_to_lin(a):
    np = _np()
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def _lin_to_srgb(a):
    np = _np()
    a = np.clip(a, 0, 1)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(a, 1 / 2.4) - 0.055)


def _square(im, n):
    """A tileable source map as n x n: a 2:1 map is stacked to a square first (it tiles), never stretched."""
    from PIL import Image

    w, h = im.size
    if w != h:
        k = max(w, h) // min(w, h)
        big = Image.new(im.mode, (max(w, h), max(w, h)))
        for i in range(k):
            big.paste(im, (0, i * h) if w > h else (i * w, 0))
        im = big
    return im.resize((n, n), Image.LANCZOS)


def _src(name: str, kind: str, n: int):
    from PIL import Image

    f = next((SRC_CACHE / name).glob(f"*_{kind}.jpg"))
    return _square(Image.open(f), n)


def _blocks(n: int, tile_m: float):
    """Concrete-block coursing in a tile: 400 x 200 mm blocks, running bond, 10 mm tooled mortar joints. -> (joint mask
    0..1, per-block shade -1..1)."""
    np = _np()
    rng = np.random.default_rng(5501)
    px = n / tile_m
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32) / px      # metres (row = z, col = horizontal)
    course = np.floor(yy / 0.2)
    off = (course % 2) * 0.2
    col = np.floor((xx + off) / 0.4)
    dz = np.abs(yy - (course + 0.5) * 0.2) - 0.1 + 0.005
    dx = np.abs(((xx + off) % 0.4) - 0.2) - 0.2 + 0.005
    joint = np.clip(np.maximum(dz, dx) / 0.004 + 1.0, 0, 1)
    ncol, nrow = int(round(tile_m / 0.4)) + 2, int(round(tile_m / 0.2)) + 1
    shade_tab = rng.uniform(-1, 1, (nrow, ncol))
    shade = shade_tab[course.astype(int) % nrow, col.astype(int) % ncol]
    return joint.astype(np.float32), shade.astype(np.float32)


def _panel(n: int, tile_m: float):
    """Insulated wall panel: a vertical seam every 1.15 m (8 mm, shadowed) and shallow ribs every 0.10 m."""
    np = _np()
    px = n / tile_m
    xx = np.mgrid[0:n, 0:n][1].astype(np.float32) / px
    seam = np.clip(1.0 - np.abs(((xx + 0.575) % 1.15) - 0.575) / 0.006, 0, 1)
    rib = 0.25 * (0.5 + 0.5 * np.cos(2 * np.pi * xx / 0.10)) ** 8
    return (seam + rib).astype(np.float32)


WEAR = {1: {"smear": 0.16, "grime": 0.14, "mottle": 0.06, "streak": 0.12},
        # iteration 2 (D55): the wear a working room shows at the scale the bench cameras resolve (blotches, dirt,
        # streaks of 0.1-0.3 m): about twice iteration 1's, the class detail unchanged
        2: {"smear": 0.24, "grime": 0.26, "mottle": 0.13, "streak": 0.20}}


def tex_dir(iteration: int = 1) -> Path:
    return TEX if int(iteration or 1) < 2 else TEX / f"v{int(iteration)}"


def prep(out: Path = TEX, iteration: int = 1) -> dict:
    """The shared class maps from the CC0 sources (run once on the devbox; the outputs are committed):
    <class>_detail.jpg (RGB, linear detail x 0.5, sRGB-encoded: decode, x 2 = the multiplier, mean 1 per channel),
    <class>_rough.jpg (grey, 0.5 = the class's mean), <class>_normal.jpg (OpenGL tangent normals)."""
    np = _np()
    from PIL import Image

    out.mkdir(parents=True, exist_ok=True)
    smear = np.asarray(_src("SurfaceImperfections016", "Opacity", N_DETAIL).convert("L"), np.float32) / 255
    grime = np.asarray(_src("SurfaceImperfections014", "Color", N_DETAIL).convert("L"), np.float32) / 255
    fp = np.asarray(_src("Fingerprints002", "Opacity", N_DETAIL).convert("L"), np.float32) / 255

    def norm(a):
        lo, hi = np.percentile(a, 2), np.percentile(a, 98)
        return np.clip((a - lo) / max(hi - lo, 1e-6), 0, 1)

    streak = np.asarray(_src("SurfaceImperfections003", "Color", N_DETAIL).convert("L"), np.float32) / 255
    scratch = np.asarray(_src("SurfaceImperfections013", "Color", N_DETAIL).convert("L"), np.float32) / 255
    smear, grime, fp, streak, scratch = norm(smear) ** 2, norm(grime), norm(fp), norm(streak), norm(scratch) ** 2
    rng = np.random.default_rng(5501)
    f = np.fft.fftfreq(N_DETAIL)
    fy, fx = np.meshgrid(f, f, indexing="ij")
    mottle = np.real(np.fft.ifft2(np.fft.fft2(rng.standard_normal((N_DETAIL, N_DETAIL)))
                                  * np.exp(-2 * np.pi ** 2 * (fx ** 2 + fy ** 2) * (N_DETAIL / 10) ** 2)))
    mottle = (mottle / mottle.std()).astype(np.float32)          # periodic, ~1/10-tile blotches, unit std
    WALLS = ("painted_wall", "block", "panel")
    HARD = ("coated", "plastic", "stainless", "brushed", "timber", "plywood")
    info = {}
    for cls, (src, tile, contrast, chroma, rspan, nstr, wear) in sorted(CLASSES.items()):
        col = _srgb_to_lin(np.asarray(_src(src, "Color", N_DETAIL).convert("RGB"), np.float32) / 255)
        mean = col.reshape(-1, 3).mean(0)
        d = col / np.maximum(mean, 1e-4)
        lum = d.mean(-1, keepdims=True)
        d = lum + chroma * (d - lum)                                    # keep some of the source's hue variation
        d = 1.0 + contrast * (d - 1.0)
        W = WEAR[iteration]
        wmask = wear * (W["smear"] * smear + W["grime"] * (grime - 0.5) + W["mottle"] * mottle)
        if cls in ("brushed", "stainless", "coated", "plastic"):
            wmask = wmask + wear * 0.06 * fp
        if cls in WALLS:
            wmask = wmask + wear * W["streak"] * (streak - 0.4)
        d = d * (1.0 - wmask[..., None])
        if cls in HARD:
            d = d * (1.0 + wear * 0.35 * scratch)[..., None]
        rough = np.asarray(_src(src, "Roughness", N_DETAIL).convert("L"), np.float32) / 255
        rough = (norm(rough) - 0.5) * 0.7 + 0.25 * (smear - 0.3) * wear + 0.15 * (grime - 0.5) * wear + 0.1 * mottle * wear
        if cls in HARD:
            rough = rough + 0.3 * scratch * wear
        if cls in ("brushed", "stainless", "coated", "plastic"):
            rough = rough - 0.35 * fp * wear
        nrm = np.asarray(_src(src, "NormalGL", N_NORMAL).convert("RGB"), np.float32) / 255 * 2 - 1
        if cls == "panel":
            jn = _panel(N_DETAIL, tile)
            d = d * (1.0 - 0.12 * jn)[..., None]
            jn2 = _panel(N_NORMAL, tile)
            gy, gx = np.gradient(jn2)
            nrm[..., 0] += -5.0 * gx
        if cls == "block":
            joint, shade = _blocks(N_DETAIL, tile)
            d = d * (1.0 - 0.10 * joint)[..., None] * (1.0 + 0.025 * shade)[..., None]
            rough = rough + 0.15 * joint
            jn, _ = _blocks(N_NORMAL, tile)
            gy, gx = np.gradient(jn)
            nrm[..., 0] += -6.0 * gx
            nrm[..., 1] += 6.0 * gy
        d = d / d.reshape(-1, 3).mean(0)                                 # the mean stays the material's own colour
        nrm[..., :2] *= nstr
        nrm[..., 2] = np.maximum(nrm[..., 2], 0.05)
        nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True)
        Image.fromarray((_lin_to_srgb(np.clip(d * 0.5, 0, 1)) * 255 + 0.5).astype(np.uint8), "RGB").save(
            out / f"{cls}_detail.jpg", quality=90, subsampling=0)
        Image.fromarray((np.clip(0.5 + rspan * rough / 0.5, 0, 1) * 255 + 0.5).astype(np.uint8), "L").save(
            out / f"{cls}_rough.jpg", quality=90)
        Image.fromarray(((nrm * 0.5 + 0.5) * 255 + 0.5).astype(np.uint8), "RGB").save(out / f"{cls}_normal.jpg",
                                                                                       quality=88, subsampling=0)
        info[cls] = {"source": src, "tile_m": tile}
    (out / "SOURCES.json").write_text(json.dumps({"doc": "tasks.kit.realism class maps, generated by prep() from "
                                                         "ambientCG CC0 materials (ambientcg.com, CC0 1.0)", "classes": info},
                                                 indent=1, sort_keys=True) + "\n")
    return info


def _detail(cls: str, iteration: int = 1):
    np = _np()
    from PIL import Image

    a = np.asarray(Image.open(tex_dir(iteration) / f"{cls}_detail.jpg").convert("RGB"), np.float32) / 255
    return _srgb_to_lin(a) * 2.0


def _rough_map(cls: str):
    np = _np()
    from PIL import Image

    return np.asarray(Image.open(TEX / f"{cls}_rough.jpg").convert("L"), np.float32) / 255 - 0.5
