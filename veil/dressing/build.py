"""Build a lab dressing layer (veil/dressing/layers/<name>/): dressing.usda + textures/, from the pinned lab tree (which
visual prims carry which render material) and the CC0 source maps (ambientCG, fetched once into a cache).

    /data/jane-hegemon/orbsrc/orb-venv/bin/python -m veil.dressing.build --lab /data/jane-hegemon/lab/cb81121 \
        [--name p4a] [--src-cache /data/jane-hegemon/cache/ambientcg]

Needs pxr (usd-core), numpy and PIL (the Orb venv has all three). Deterministic: fixed seeds, fixed source maps.
What it authors, and only this (veil/dressing/__init__.py has the rules; check.py proves them on the composed stage):

1. Render materials (OmniPBR, textures projected in world space, so no UVs are needed on the lab's primitive visuals)
   bound to VISUAL prims only, for the surfaces the bench cameras see most:
   - the bench top (black phenolic resin): mottling, haze and dust, fine scratches, smudges, a few faint beaker
     rings away from the work area, a strip of blue tape with a marker label at the front corner;
   - the furnace case (white powder coat): fine orange peel, grime low and near the door, handling marks, slight heat
     tint at the top front; on its sides an inventory tag and a strip of masking tape with a marker note;
   - the black power unit case (molded plastic): streaks, scuffs and dust;
   - the braided cable sleeve and the grey ceramic disc: grime.
   Task objects (dish, ball, boat), robots, lights, cameras and anything a condition changes are never touched.
2. Render-only fixtures on the wall behind the bench, outside the arms' reach and behind everything the cameras
   need (no physics schema of any kind): a power strip with plugged cords running down behind the bench, a conduit
   run with a junction box and receptacle, a glove-box dispenser and a laminated sheet taped to the wall.

Every number is a real-lab number (sizes of the fixtures, colours of the materials), chosen before any canary.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC_CACHE = Path("/data/jane-hegemon/cache/ambientcg")
ACG = ("SurfaceImperfections013", "SurfaceImperfections014", "SurfaceImperfections015", "SurfaceImperfections016",
       "Fingerprints002", "Fingerprints009", "Plastic006")
N = 2048

# lab frame (z up, metres). The P4a cell: bench_mobile_3 top x [-2.968, -2.202] y [-0.344, 1.484] z 0.865; the west wall
# x = -3.019; the furnace case x [-3.01, -2.12] y [0.666, 1.444] z [0.865, 1.75]; dish ~(-2.44, 0.13), boat ~(-2.24, 0.37)
WALL_X = -3.019
BENCH_Z = 0.8650

# ------------------------------------------------------------------------------------------------ texture helpers


def _np():
    import numpy as np

    return np


def _load(name: str, kind: str, cache: Path, n: int = N):
    """A source map (grey, float 0..1) resized to n x n."""
    from PIL import Image

    np = _np()
    f = next((cache / name).glob(f"*_{kind}.jpg"))
    im = Image.open(f).convert("L").resize((n, n), Image.LANCZOS)
    return np.asarray(im, np.float32) / 255.0


def _norm(a, lo=2, hi=98):
    np = _np()
    a0, a1 = np.percentile(a, lo), np.percentile(a, hi)
    return np.clip((a - a0) / max(a1 - a0, 1e-6), 0, 1)


def _field(rng, n, sigma):
    """Periodic gaussian-filtered noise, unit std (tileable)."""
    np = _np()
    w = rng.standard_normal((n, n))
    f = np.fft.fftfreq(n)
    fy, fx = np.meshgrid(f, f, indexing="ij")
    g = np.exp(-2 * (np.pi ** 2) * ((fx * sigma) ** 2 + (fy * sigma) ** 2))
    out = np.real(np.fft.ifft2(np.fft.fft2(w) * g))
    return out / (out.std() or 1.0)


def _blur(a, sigma):
    np = _np()
    n = a.shape[0]
    f = np.fft.fftfreq(n)
    fy, fx = np.meshgrid(f, f, indexing="ij")
    g = np.exp(-2 * (np.pi ** 2) * ((fx * sigma) ** 2 + (fy * sigma) ** 2))
    return np.real(np.fft.ifft2(np.fft.fft2(a) * g))


def _scratches(rng, n, count, length_px, width=1.0, bias_deg=None, spread_deg=180.0, region=None):
    """Fine scratch mask (0..1), wrapping: short gently curved strokes; region = (r0, r1, c0, c1) pixel bounds."""
    np = _np()
    m = np.zeros((n, n), np.float32)
    for _ in range(count):
        if region:
            r0, r1, c0, c1 = region
            y0, x0 = rng.uniform(r0, r1), rng.uniform(c0, c1)
        else:
            y0, x0 = rng.uniform(0, n, 2)
        ang = math.radians((bias_deg if bias_deg is not None else 0) + rng.uniform(-spread_deg / 2, spread_deg / 2))
        L = rng.uniform(*length_px)
        curv = rng.uniform(-0.6, 0.6) / max(L, 1)
        k = int(L * 2)
        t = np.linspace(0, L, k)
        a = ang + curv * t
        xs = x0 + np.cumsum(np.cos(a)) * (L / k)
        ys = y0 + np.cumsum(np.sin(a)) * (L / k)
        inten = rng.uniform(0.3, 1.0) * np.clip(np.sin(np.pi * t / L) * 1.6, 0, 1)
        for dw in np.arange(-(width - 1) / 2, (width - 1) / 2 + 0.01, 1.0) if width > 1 else [0.0]:
            xi = (xs + dw * -np.sin(a)).astype(int) % n
            yi = (ys + dw * np.cos(a)).astype(int) % n
            np.maximum.at(m, (yi, xi), inten.astype(np.float32))
    return np.clip(_blur(m, 0.6) * 1.8, 0, 1)


def _ring(n, cy, cx, r_px, w_px, broken_rng=None):
    np = _np()
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    dy = (yy - cy + n / 2) % n - n / 2
    dx = (xx - cx + n / 2) % n - n / 2
    d = np.sqrt(dy * dy + dx * dx)
    ring = np.exp(-((d - r_px) ** 2) / (2 * (w_px / 2) ** 2))
    fill = np.clip(1 - d / r_px, 0, 1) ** 0.5 * 0.25 * (d < r_px)
    out = ring + fill
    if broken_rng is not None:
        th = np.arctan2(dy, dx)
        mod = 0.55 + 0.45 * np.cos(th * broken_rng.integers(1, 4) + broken_rng.uniform(0, 6.28))
        out = out * mod
    return out


def _srgb(lin):
    np = _np()
    lin = np.clip(lin, 0, 1)
    return np.where(lin <= 0.0031308, lin * 12.92, 1.055 * np.power(lin, 1 / 2.4) - 0.055)


def _save_rgb(lin_rgb, path: Path, q=92):
    from PIL import Image

    np = _np()
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray((_srgb(lin_rgb) * 255 + 0.5).astype(np.uint8), "RGB").save(path, quality=q, optimize=True,
                                                                               subsampling=0)


def _save_grey(a, path: Path, q=92):
    from PIL import Image

    np = _np()
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8), "L").save(path, quality=q, optimize=True)


class Tile:
    """World-projected texture tile: OmniPBR project_uvw + world space -> u = a * scale, v = b * scale, where (a, b) is
    (x, y) on +-z faces, (x, z) on +-y faces, (y, z) on +-x faces (measured on the box, probe test4). Pixel row = (1 -
    frac(v)) * N, column = frac(u) * N."""

    def __init__(self, metres: float, n: int = N):
        self.m, self.n = float(metres), n

    @property
    def scale(self) -> float:
        return 1.0 / self.m

    def px(self, a: float, b: float):
        u, v = (a / self.m) % 1.0, (b / self.m) % 1.0
        return (1.0 - v) * self.n, u * self.n   # (row, col)

    def mpp(self) -> float:
        return self.m / self.n


def _text_patch(text_lines, size_px, bg, fg, font_px, rot=0.0, hand=True, seed=0):
    """A small RGBA patch with marker-style text (Pillow; DejaVu Sans)."""
    from PIL import Image, ImageDraw, ImageFont

    np = _np()
    rng = np.random.default_rng(seed)
    W, H = size_px
    im = Image.new("RGBA", (W, H), bg)
    d = ImageDraw.Draw(im)
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if not hand
                              else "/usr/share/fonts/truetype/freefont/FreeSansBoldOblique.ttf", font_px)
    y = int(H * 0.12)
    for ln in text_lines:
        x = int(W * 0.06 + rng.uniform(0, W * 0.04))
        d.text((x, y), ln, font=font, fill=fg)
        y += int(font_px * 1.25)
    if rot:
        im = im.rotate(rot, resample=Image.BICUBIC, expand=False)
    return im


def _paste(lin_rgb, rough, patch, row, col, rough_val=None, alpha_scale=1.0):
    """Composite an RGBA sRGB patch (PIL) centred at (row, col) into a linear texture (wrapping)."""
    np = _np()
    p = np.asarray(patch, np.float32) / 255.0
    rgb = np.where(p[..., :3] <= 0.04045, p[..., :3] / 12.92, ((p[..., :3] + 0.055) / 1.055) ** 2.4)
    a = p[..., 3:4] * alpha_scale
    h, w = p.shape[:2]
    n = lin_rgb.shape[0]
    rr = (np.arange(h) + int(row - h / 2)) % n
    cc = (np.arange(w) + int(col - w / 2)) % n
    sub = lin_rgb[np.ix_(rr, cc)]
    lin_rgb[np.ix_(rr, cc)] = sub * (1 - a) + rgb * a
    if rough is not None and rough_val is not None:
        rs = rough[np.ix_(rr, cc)]
        rough[np.ix_(rr, cc)] = rs * (1 - a[..., 0]) + rough_val * a[..., 0]


# ------------------------------------------------------------------------------------------------ the textures


def bench_top(out: Path, cache: Path) -> dict:
    """Black phenolic resin bench top, ~1 mm / px over a 2 m tile."""
    np = _np()
    rng = np.random.default_rng(4401)
    T = Tile(2.0)
    n = T.n
    mott = _norm(_field(rng, n, 70.0) * 0.7 + (_load("SurfaceImperfections016", "Color", cache) - 0.5) * 2.0 * 0.3)
    dust = _norm(_load("SurfaceImperfections015", "Opacity", cache)) ** 1.6
    grime = _norm(_load("SurfaceImperfections013", "Opacity", cache)) ** 2.2
    fp = _norm(_load("Fingerprints009", "Roughness", cache))
    base = np.array([0.0195, 0.0195, 0.021], np.float32)   # the lab's phenolic is 0.022; wear and haze add the rest
    alb = base[None, None, :] * (0.88 + 0.24 * mott[..., None])
    rough = 0.50 + 0.10 * (mott - 0.5)
    # a cleaner, more worn work area in front (towards the arms) and haze/dust towards the wall and the bench ends
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    x_of_col = lambda c: (np.floor(-2.968 / T.m) + c / n) * T.m  # noqa: E731  (the tile containing the bench)
    xw = x_of_col(xx)
    back = np.clip((-2.55 - xw) / 0.35, 0, 1)   # 0 in front, 1 at the wall edge
    dustm = dust * (0.35 + 0.65 * back)
    alb += (0.018 * dustm)[..., None] * np.array([1.0, 0.98, 0.94])
    rough += 0.22 * dustm
    alb += (0.008 * grime)[..., None]
    rough += 0.10 * grime
    # handling smudges: glossier, a touch lighter
    rough -= 0.16 * fp * (1 - 0.5 * back)
    alb += (0.004 * fp)[..., None]
    # fine scratches, mostly in the work area (front half), wiping direction roughly along y (image rows)
    r0, c0 = T.px(-2.20, 1.5)
    r1, c1 = T.px(-2.62, -0.40)
    reg = (min(r0, r1) - 400, max(r0, r1) + 400, min(c0, c1), max(c0, c1))
    sc = _scratches(rng, n, 300, (20, 160), bias_deg=90, spread_deg=70, region=reg)
    sc = np.maximum(sc, _scratches(rng, n, 160, (8, 60)))
    alb += (0.016 * sc)[..., None]
    rough += 0.15 * sc
    # faint beaker / bottle rings, away from the dish, the boat and their reach paths
    for (x, y, d_mm, w_mm, s) in ((-2.86, 0.46, 72, 3.0, 0.55), (-2.74, 0.60, 58, 2.5, 0.45), (-2.30, -0.24, 64, 2.5, 0.5),
                                   (-2.90, -0.12, 90, 3.5, 0.35)):
        r, c = T.px(x, y)
        ring = _ring(n, r, c, d_mm / 2 / (T.mpp() * 1000), w_mm / (T.mpp() * 1000), rng)
        alb += (0.018 * s * ring)[..., None] * np.array([1.0, 0.97, 0.9])
        rough += 0.12 * s * ring
    # blue painter's tape with a marker label at the front south corner (never a bench number: the work orders name
    # the bench), and an older torn strip of masking tape further north
    tape = _text_patch(["Al2O3"], (150, 44), (46, 96, 168, 235), (20, 20, 24, 255), 26, rot=0, seed=3)
    r, c = T.px(-2.232, -0.235)
    _paste(alb, rough, tape.rotate(90, expand=True), r, c, rough_val=0.62)   # reads upright from the robot's side
    old = _text_patch([""], (60, 30), (212, 196, 150, 200), (0, 0, 0, 0), 10, seed=5)
    r, c = T.px(-2.215, 1.30)
    _paste(alb, rough, old.rotate(93, expand=True), r, c, rough_val=0.7, alpha_scale=0.8)
    _save_rgb(alb, out / "bench_top_albedo.jpg")
    _save_grey(np.clip(rough, 0.05, 1), out / "bench_top_rough.jpg")
    return {"tile_m": T.m}


def furnace(out: Path, cache: Path) -> dict:
    """White powder-coated furnace case (two maps: all faces; the sides add the tag and the tape)."""
    np = _np()
    rng = np.random.default_rng(4402)
    T = Tile(2.0)
    n = T.n
    peel = _field(rng, n, 1.6) * 0.6 + _field(rng, n, 5.0) * 0.4
    grime = _norm(_load("SurfaceImperfections014", "Color", cache))
    smear = _norm(_load("SurfaceImperfections016", "Opacity", cache)) ** 2
    fp = _norm(_load("Fingerprints002", "Opacity", cache))
    base = np.array([0.78, 0.77, 0.72], np.float32)   # a white powder coat a few years in a lab (not paper white)
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    # rows = b (z on the sides) and columns = a (x on the sides): the tile containing the case
    z = (np.floor(1.75 / T.m) + 1 - yy / n) * T.m
    x = (np.floor(-3.01 / T.m) + xx / n) * T.m
    low = np.clip((1.10 - z) / 0.25, 0, 1)                      # grime near the bench top
    front = np.clip((x + 2.32) / 0.20, 0, 1)                    # near the door side
    hand = front * np.exp(-((z - 1.30) ** 2) / (2 * 0.18 ** 2))
    top = np.clip((z - 1.55) / 0.2, 0, 1) * np.clip((x + 2.6) / 0.4, 0, 1)
    shade = 1.0 - 0.02 * peel - 0.12 * grime * (0.3 + 0.7 * low) - 0.10 * smear * (0.3 + low) - 0.10 * fp * hand
    alb = base[None, None, :] * shade[..., None]
    tint = np.array([1.0, 0.975, 0.91], np.float32)
    alb = alb * (1 - 0.6 * top[..., None]) + alb * tint * (0.6 * top[..., None])
    rough = 0.46 + 0.03 * peel + 0.10 * grime * low - 0.10 * fp * hand
    _save_rgb(alb, out / "furnace_albedo.jpg")
    _save_grey(np.clip(rough, 0.05, 1), out / "furnace_rough.jpg")
    # the south side (the -y face: u = -x, v = z, measured on the box, probe cal1; a patch is mirrored to read right
    # from outside): an inventory tag low on the panel, a hot-surface triangle, masking tape with a marker note
    from PIL import ImageOps

    tag = _inventory_tag(seed=7)
    r, c = T.px(2.74, 1.06)
    _paste(alb, rough, ImageOps.mirror(tag), r, c, rough_val=0.30)
    r, c = T.px(2.45, 1.20)
    _paste(alb, rough, ImageOps.mirror(_hot_triangle()), r, c, rough_val=0.35)
    note = _text_patch(["SP 1100", "ramp 5/min"], (230, 70), (214, 200, 160, 240), (25, 25, 60, 255), 20, rot=1.5, seed=11)
    r, c = T.px(2.62, 1.32)
    _paste(alb, rough, ImageOps.mirror(note), r, c, rough_val=0.75)
    _side_panel(alb, rough, T, rng)
    _save_rgb(alb, out / "furnace_side_albedo.jpg")
    _save_grey(np.clip(rough, 0.05, 1), out / "furnace_side_rough.jpg")
    return {"tile_m": T.m}


def _side_panel(alb, rough, T, rng) -> None:
    """Iteration 2: what a tube furnace's side panel has (the -y face: a = -x, b = z): the seam between the control
    bezel and the side panel, ventilation louvres low on the panel with heat tint above them, four panel screws, and a
    rating plate near the back. Drawn into the side map only (no geometry)."""
    np = _np()
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    n = T.n
    mpp = T.mpp()
    # the seam: a 2 mm dark gap at x = -2.30 from the bench top to the case top
    r_top, c = T.px(2.30, 1.745)
    r_bot, _ = T.px(2.30, 0.866)
    c0 = int(c)
    rr = np.arange(int(r_top), int(r_bot))
    for dc, k in ((0, 0.45), (1, 0.55), (2, 0.85)):
        alb[rr % n, (c0 + dc) % n] *= k
    rough[rr % n, c0 % n] = 0.8
    # louvres: 3 rows x 9 slots, 45 x 7 mm, 25 mm pitch, low on the panel towards the back (x -2.95..-2.45)
    for row in range(3):
        for col in range(9):
            a0 = 2.47 + col * 0.055
            z0 = 0.93 + row * 0.025
            r0, c1 = T.px(a0, z0 + 0.007)
            r1, c2 = T.px(a0 + 0.045, z0)
            r0, r1, c1, c2 = int(r0), int(r1), int(c1), int(c2)
            alb[r0:r1, c1:c2] *= 0.10                       # the dark slot
            alb[r1:r1 + 2, c1:c2] *= 1.08                   # the lit lower lip
            alb[r0 - 2:r0, c1:c2] *= 0.75                   # the shadowed upper lip
            rough[r0:r1, c1:c2] = 0.9
    # heat tint and dust above the louvres
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    rc, cc = T.px(2.70, 1.05)
    tint = np.exp(-(((yy - rc) * mpp) ** 2) / (2 * 0.07 ** 2) - (((xx - cc) * mpp) ** 2) / (2 * 0.20 ** 2))
    alb *= (1 - 0.10 * tint[..., None] * np.array([0.2, 0.6, 1.4], np.float32))
    # four panel screws (6 mm pan heads)
    for a0, z0 in ((2.33, 0.89), (2.33, 1.72), (2.985, 0.89), (2.985, 1.72)):
        r, c = T.px(a0, z0)
        d = np.sqrt((yy - r) ** 2 + (xx - c) ** 2) * mpp * 1000
        m = (d < 3.0).astype(np.float32)
        alb *= (1 - 0.55 * m)[..., None]
        alb += (0.15 * ((d > 0.8) & (d < 1.6) & (yy < r)).astype(np.float32))[..., None]
        rough[d < 3.0] = 0.3
    # the rating plate: brushed aluminium 90 x 55 mm, black print (read from outside: mirrored on this face)
    S = 4
    W, H = 90 * S, 55 * S
    im = Image.new("RGBA", (W, H), (178, 180, 182, 255))
    d = ImageDraw.Draw(im)
    fb = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 6 * S)
    fs = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 4 * S)
    d.text((5 * S, 4 * S), "TUBE FURNACE", font=fb, fill=(20, 20, 22, 255))
    for i, ln in enumerate(["Model  TF 12/65/550", "Max temp  1200 C", "230 V~  50/60 Hz  3.1 kW", "S/N  21-0473-07   2021"]):
        d.text((5 * S, (15 + i * 9) * S), ln, font=fs, fill=(25, 25, 28, 255))
    plate = im.resize((int(90 / (mpp * 1000)), int(55 / (mpp * 1000))), Image.LANCZOS)
    r, c = T.px(2.90, 1.02)
    _paste(alb, rough, ImageOps.mirror(plate), r, c, rough_val=0.35)


def wall(out: Path, cache: Path) -> dict:
    """Iteration 2: the west wall as the scan of the real lab shows it - painted gypsum board, eggshell latex over a
    roller stipple; a taped joint every 1.22 m (4 ft boards), screw pops on the 16 in studs, a grey contact band and
    scuffs where carts and cords rub at bench height, a few patches of old tape residue. The mean albedo stays the lab's
    wall_west constant, so the room's brightness does not change. 4 m tile (2 mm / px): (a, b) = (y, z) on this +x face."""
    np = _np()
    rng = np.random.default_rng(4406)
    T = Tile(4.0)
    n = T.n
    mpp = T.mpp()
    base = np.array([0.43415365, 0.43965718, 0.4072402], np.float32)
    stip = _field(rng, n, 0.7)
    broad = _field(rng, n, 120.0)
    grime = _norm(_load("SurfaceImperfections014", "Color", cache))
    smear = _norm(_load("SurfaceImperfections016", "Opacity", cache)) ** 2
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    z = (1.0 - yy / n) * T.m                  # rows: b = z (0 at the bottom row of the tile)
    y = (xx / n) * T.m                        # columns: a = y (mod 4 m)
    shade = 1.0 + 0.012 * stip + 0.025 * broad - 0.05 * (grime - 0.5)
    rough = 0.86 + 0.03 * stip
    # taped joints: vertical every 1.22 m, horizontal at 1.22 m; a 15 cm feathered band, a touch smoother and lighter
    dj = np.abs(((y + 0.31) % 1.2192) - 0.6096) - 0.6096
    jv = np.exp(-(dj ** 2) / (2 * 0.05 ** 2))
    jh = np.exp(-((z - 1.2192) ** 2) / (2 * 0.05 ** 2))
    shade += 0.012 * np.maximum(jv, jh)
    rough -= 0.06 * np.maximum(jv, jh)
    # screw pops: every 0.406 m along the studs, every 0.30 m up; most invisible, some show
    for ys in np.arange(0.10, 4.0, 0.4064):
        for zs in np.arange(0.25, 3.5, 0.30):
            if rng.uniform() < 0.35:
                r, c = T.px(ys + rng.uniform(-0.004, 0.004), zs + rng.uniform(-0.01, 0.01))
                d = np.sqrt((yy - r) ** 2 + (xx - c) ** 2) * mpp * 1000
                shade -= 0.05 * rng.uniform(0.4, 1.0) * np.exp(-(d ** 2) / (2 * 3.0 ** 2))
    # the contact band behind the bench (z 0.87-1.02): grey grime and horizontal scuffs; dust collects at the bench line
    band = np.clip((1.02 - z) / 0.10, 0, 1) * np.clip((z - 0.80) / 0.03, 0, 1)
    shade -= 0.10 * band * (0.4 + 0.6 * smear) + 0.05 * band * grime
    sc = _scratches(rng, n, 260, (15, 90), bias_deg=0, spread_deg=20)
    scuff = sc * np.clip((1.10 - z) / 0.15, 0, 1) * np.clip((z - 0.82) / 0.03, 0, 1)
    shade -= 0.20 * scuff
    rough -= 0.10 * scuff
    alb = base[None, None, :] * shade[..., None]
    # old tape residue: yellowed rectangles where notes were taped up and pulled off
    for (ys, zs, w, h) in ((0.42, 1.48, 0.06, 0.018), (-0.30, 1.30, 0.05, 0.016), (0.95, 1.40, 0.07, 0.02),
                           (-0.62, 1.55, 0.05, 0.018), (0.20, 1.62, 0.045, 0.016)):
        r, c = T.px(ys % T.m, zs)
        hh, ww = int(h / mpp), int(w / mpp)
        m = np.zeros((n, n), np.float32)
        rr = (np.arange(hh) + int(r - hh / 2)) % n
        cc = (np.arange(ww) + int(c - ww / 2)) % n
        m[np.ix_(rr, cc)] = 1.0
        m = np.clip(_blur(m, 1.5) * (0.6 + 0.4 * _norm(_field(rng, n, 2.0))), 0, 1)
        alb *= (1 - 0.10 * m[..., None] * np.array([0.6, 0.8, 1.6], np.float32))
        rough -= 0.25 * m
    _save_rgb(alb, out / "wall_albedo.jpg")
    _save_grey(np.clip(rough, 0.05, 1), out / "wall_rough.jpg")
    return {"tile_m": T.m}


def _hot_triangle():
    """An ISO 7010 W017 hot-surface sticker, 100 mm (drawn at 4x, reduced to 1 mm / px)."""
    from PIL import Image, ImageDraw

    S = 400
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    tri = [(S / 2, 18), (S - 12, S - 40), (12, S - 40)]
    d.polygon(tri, fill=(20, 20, 20, 255))
    inner = [(S / 2, 58), (S - 52, S - 62), (52, S - 62)]
    d.polygon(inner, fill=(250, 200, 0, 255))
    for k in range(3):   # the heat waves over a hot surface
        x = S / 2 - 50 + 50 * k
        d.line([(x, 260), (x - 10, 220), (x + 8, 185), (x - 6, 150)], fill=(20, 20, 20, 255), width=14)
    d.rectangle([S / 2 - 90, 280, S / 2 + 90, 296], fill=(20, 20, 20, 255))
    return im.resize((100, 100), Image.LANCZOS)


def _inventory_tag(seed=0):
    """A metallised polyester asset tag (50 x 25 mm at 1 mm/px -> 50 x 25 px; drawn at 4x and reduced)."""
    from PIL import Image, ImageDraw, ImageFont

    np = _np()
    rng = np.random.default_rng(seed)
    W, H = 200, 100
    im = Image.new("RGBA", (W, H), (196, 198, 200, 255))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16)
    d.text((10, 6), "EXOWATT  ASSET", font=f, fill=(30, 30, 34, 255))
    x = 12
    while x < W - 12:
        w = int(rng.integers(1, 4)) * 2
        d.rectangle([x, 34, x + w - 1, 74], fill=(25, 25, 28, 255))
        x += w + int(rng.integers(1, 4)) * 2
    d.text((60, 78), "EXW-01742", font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14),
           fill=(30, 30, 34, 255))
    return im.resize((50, 25), Image.LANCZOS)


def black_case(out: Path, cache: Path) -> dict:
    """Molded black plastic (the power unit case): streaks, scuffs, dust on the top."""
    np = _np()
    rng = np.random.default_rng(4403)
    T = Tile(1.0, 1024)
    n = T.n
    streak = _norm(_load("Plastic006", "Roughness", cache, n))
    col = _norm(_load("Plastic006", "Color", cache, n))
    scuff = _norm(_load("SurfaceImperfections013", "Opacity", cache, n)) ** 1.8
    dust = _norm(_load("SurfaceImperfections015", "Opacity", cache, n)) ** 2
    base = np.array([0.0123, 0.0130, 0.0152], np.float32)
    alb = base[None, None, :] * (0.9 + 0.2 * col[..., None]) + (0.010 * scuff + 0.010 * dust)[..., None]
    rough = 0.70 + 0.10 * (streak - 0.5) - 0.10 * scuff + 0.10 * dust
    sc = _scratches(rng, n, 120, (6, 40))
    alb += (0.012 * sc)[..., None]
    _save_rgb(alb, out / "black_case_albedo.jpg")
    _save_grey(np.clip(rough, 0.05, 1), out / "black_case_rough.jpg")
    return {"tile_m": T.m}


def grime_tex(out: Path, cache: Path, name: str, base, rough0: float, amount: float, seed: int, metres: float = 0.5) -> dict:
    np = _np()
    T = Tile(metres, 1024)
    g = _norm(_load("SurfaceImperfections014", "Color", cache, T.n))
    s = _norm(_load("SurfaceImperfections016", "Opacity", cache, T.n)) ** 2
    rng = np.random.default_rng(seed)
    alb = np.array(base, np.float32)[None, None, :] * (1 - amount * (0.6 * g + 0.6 * s)[..., None]) \
        * (1 + 0.02 * _field(rng, T.n, 3.0))[..., None]
    rough = rough0 + 0.1 * g
    _save_rgb(alb, out / f"{name}_albedo.jpg")
    _save_grey(np.clip(rough, 0.05, 1), out / f"{name}_rough.jpg")
    return {"tile_m": T.m}


# ------------------------------------------------------------------------------------------------ decal textures


def power_strip_face(out: Path) -> None:
    """The power strip's face (330 x 45 mm): six NEMA 5-15 receptacles, a lit red rocker switch, a moulded rating text."""
    from PIL import Image, ImageDraw, ImageFont

    S = 4   # px per mm
    W, H = 330 * S, 45 * S
    im = Image.new("RGB", (W, H), (214, 213, 206))
    d = ImageDraw.Draw(im)
    for k in range(6):
        cx = (40 + k * 42) * S
        d.rounded_rectangle([cx - 15 * S, 6 * S, cx + 15 * S, 39 * S], radius=4 * S, fill=(205, 204, 197),
                            outline=(176, 175, 168), width=S)
        for dx in (-6, 6):
            d.rectangle([cx + dx * S - S, 12 * S, cx + dx * S + S, 23 * S], fill=(28, 27, 26))
        d.ellipse([cx - 3 * S, 27 * S, cx + 3 * S, 34 * S], fill=(28, 27, 26))
    d.rounded_rectangle([297 * S, 10 * S, 323 * S, 35 * S], radius=3 * S, fill=(150, 22, 18), outline=(90, 12, 10), width=S)
    d.text((300 * S, 38 * S), "15A 125V", font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 3 * S),
           fill=(170, 169, 162))
    out.mkdir(parents=True, exist_ok=True)
    im.resize((W // 2, H // 2), Image.LANCZOS).save(out / "power_strip_face.jpg", quality=92)


def receptacle_plate(out: Path) -> None:
    """A raised galvanised cover on a 4-in square box with a duplex receptacle (102 x 102 mm)."""
    from PIL import Image, ImageDraw

    S = 4
    W = 102 * S
    im = Image.new("RGB", (W, W), (150, 152, 152))
    d = ImageDraw.Draw(im)
    for y in range(0, W, 3):
        d.line([(0, y), (W, y)], fill=(144 + (y * 7) % 11, 146 + (y * 7) % 11, 146 + (y * 7) % 11))
    d.rounded_rectangle([30 * S, 12 * S, 72 * S, 90 * S], radius=6 * S, fill=(222, 218, 205))
    for cy in (32, 70):
        d.rounded_rectangle([36 * S, (cy - 13) * S, 66 * S, (cy + 13) * S], radius=5 * S, fill=(214, 210, 197),
                            outline=(186, 182, 170), width=S)
        for dx in (-6, 6):
            d.rectangle([(51 + dx) * S - S, (cy - 8) * S, (51 + dx) * S + S, (cy + 2) * S], fill=(30, 29, 27))
        d.ellipse([48 * S, (cy + 4) * S, 54 * S, (cy + 10) * S], fill=(30, 29, 27))
    d.ellipse([49 * S, 49 * S, 53 * S, 53 * S], fill=(120, 120, 118))
    im.resize((W // 2, W // 2), Image.LANCZOS).save(out / "receptacle_plate.jpg", quality=92)


def glove_box_face(out: Path) -> None:
    """The front of a box of nitrile exam gloves (240 x 125 mm) with its oval opening and a glove cuff showing."""
    from PIL import Image, ImageDraw, ImageFont

    S = 4
    W, H = 240 * S, 125 * S
    im = Image.new("RGB", (W, H), (34, 92, 168))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 22 * S], fill=(245, 246, 248))
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 11 * S)
    d.text((8 * S, 5 * S), "NITRILE EXAM GLOVES", font=f, fill=(34, 92, 168))
    d.text((200 * S, 3 * S), "M", font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 15 * S),
           fill=(34, 92, 168))
    d.ellipse([70 * S, 40 * S, 170 * S, 100 * S], fill=(18, 40, 78))
    d.chord([86 * S, 46 * S, 150 * S, 112 * S], 180, 360, fill=(120, 168, 222))
    d.text((8 * S, 106 * S), "100 gloves  powder-free  ambidextrous", font=ImageFont.truetype(
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 6 * S), fill=(230, 236, 245))
    im.resize((W // 2, H // 2), Image.LANCZOS).save(out / "glove_box_face.jpg", quality=92)


def first_aid_face(out: Path) -> None:
    """The door of a wall-mounted plastic first-aid cabinet (280 x 220 mm), as on the real lab's west wall (scan)."""
    from PIL import Image, ImageDraw, ImageFont

    S = 4
    W, H = 280 * S, 220 * S
    im = Image.new("RGB", (W, H), (232, 230, 226))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([6 * S, 6 * S, 274 * S, 214 * S], radius=10 * S, outline=(205, 203, 199), width=2 * S)
    d.rectangle([20 * S, 70 * S, 260 * S, 132 * S], fill=(196, 28, 32))
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 30 * S)
    d.text((38 * S, 80 * S), "FIRST AID", font=f, fill=(250, 250, 250))
    for cx in (60, 220):
        d.rectangle([(cx - 6) * S, 22 * S, (cx + 6) * S, 58 * S], fill=(196, 28, 32))
        d.rectangle([(cx - 18) * S, 34 * S, (cx + 18) * S, 46 * S], fill=(196, 28, 32))
    d.text((24 * S, 150 * S), "Restock monthly - see log inside", font=ImageFont.truetype(
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 9 * S), fill=(90, 90, 92))
    d.rounded_rectangle([118 * S, 176 * S, 162 * S, 200 * S], radius=4 * S, fill=(214, 212, 208), outline=(170, 168, 164),
                        width=S)
    im.resize((W // 2, H // 2), Image.LANCZOS).save(out / "first_aid_face.jpg", quality=92)


def log_sheet(out: Path) -> None:
    """A furnace log sheet in a sheet protector (A4 portrait), filled in by hand over a few weeks."""
    from PIL import Image, ImageDraw, ImageFont

    np = _np()
    rng = np.random.default_rng(4410)
    S = 4
    W, H = 210 * S, 297 * S
    im = Image.new("RGB", (W, H), (238, 237, 232))
    d = ImageDraw.Draw(im)
    fb = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 8 * S)
    fs = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 4 * S)
    fh = ImageFont.truetype("/usr/share/fonts/truetype/freefont/FreeSansBoldOblique.ttf", 5 * S)
    d.text((14 * S, 12 * S), "FURNACE LOG  -  CWF 13/65", font=fb, fill=(20, 20, 22))
    cols = [14, 44, 104, 150, 196]
    heads = ["Date", "Sample / boat", "Program", "Init."]
    y0 = 30
    for i, h in enumerate(heads):
        d.text(((cols[i] + 2) * S, (y0 + 2) * S), h, font=fs, fill=(20, 20, 22))
    for r in range(22):
        y = (y0 + 10 + r * 11) * S
        d.line([(14 * S, y), (196 * S, y)], fill=(90, 90, 92), width=max(1, S // 2))
    for c in cols:
        d.line([(c * S, y0 * S), (c * S, (y0 + 10 + 21 * 11) * S)], fill=(90, 90, 92), width=max(1, S // 2))
    rows = [("10/27", "A-112 boat 2", "1100 / 2h", "MR"), ("10/29", "A-115", "900 / 1h", "JT"), ("11/03", "D57 batch", "1100 / 2h", "MR"),
            ("11/05", "A-118 boat 1", "1200 / 30m", "SK"), ("11/10", "A-121", "1100 / 2h", "MR"), ("11/12", "D57 batch", "1100 / 2h", "JT"),
            ("11/14", "A-124 boat 3", "950 / 1h", "SK")]
    for r, row in enumerate(rows):
        y = (y0 + 12 + (r + 1) * 11) * S
        for i, txt in enumerate(row):
            d.text(((cols[i] + 3 + rng.uniform(-1, 1)) * S, y + rng.uniform(-1, 1) * S), txt, font=fh,
                   fill=(30, 40, 110) if r % 3 else (25, 25, 28))
    im = im.rotate(0.8, resample=Image.BICUBIC, fillcolor=(238, 237, 232))
    im.resize((W // 2, H // 2), Image.LANCZOS).save(out / "log_sheet.jpg", quality=90)


# ------------------------------------------------------------------------------------------------ meshes


def _tube(points, radius: float, n: int = 12):
    """A closed tube (smooth normals) along a polyline: (points, counts, indices, normals)."""
    np = _np()
    P = np.asarray(points, float)
    T = np.gradient(P, axis=0)
    T /= np.linalg.norm(T, axis=1, keepdims=True)
    ref = np.array([0.0, 0.0, 1.0]) if abs(T[0][2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    pts, nrm = [], []
    Nv = np.cross(T[0], ref)
    Nv /= np.linalg.norm(Nv)
    for i in range(len(P)):
        Nv = Nv - T[i] * (Nv @ T[i])
        Nv /= np.linalg.norm(Nv)
        B = np.cross(T[i], Nv)
        for k in range(n):
            a = 2 * math.pi * k / n
            d = math.cos(a) * Nv + math.sin(a) * B
            pts.append(P[i] + radius * d)
            nrm.append(d)
    idx, cnt, fn = [], [], []
    for i in range(len(P) - 1):
        for k in range(n):
            a, b = i * n + k, i * n + (k + 1) % n
            c, e = (i + 1) * n + (k + 1) % n, (i + 1) * n + k
            idx += [a, b, c, e]
            cnt.append(4)
            fn += [nrm[a], nrm[b], nrm[c], nrm[e]]
    for end, sgn in ((0, -1), (len(P) - 1, 1)):   # flat end caps
        ring = [end * n + k for k in range(n)]
        idx += ring if sgn > 0 else ring[::-1]
        cnt.append(n)
        fn += [list(sgn * T[end])] * n
    return [list(map(float, p)) for p in pts], cnt, idx, [list(map(float, v)) for v in fn]


def _catmull(ctrl, per: int = 8):
    np = _np()
    C = np.asarray(ctrl, float)
    C = np.vstack([C[0], C, C[-1]])
    out = []
    for i in range(1, len(C) - 2):
        p0, p1, p2, p3 = C[i - 1], C[i], C[i + 1], C[i + 2]
        for t in np.linspace(0, 1, per, endpoint=False):
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    out.append(C[-2])
    return out


def _rbox(size, r):
    from tasks.kit.build import _rbox_mesh

    return _rbox_mesh(size, r)


# ------------------------------------------------------------------------------------------------ the layer

FIXTURES_NOTE = ("render-only fixtures on the west wall behind bench_mobile_3 (no physics schema), outside the arms' "
                 "reach (x <= -2.93 m; the gripper never passes x -2.62 m in P4a) and behind everything the cameras need")


def targets(lab: Path) -> dict:
    """{material key: [visual prim paths]} from the pinned lab tree's P4a stage: every non-collider prim bound (direct
    binding) to the lab material each dressing material replaces."""
    from pxr import Usd, UsdPhysics

    st = Usd.Stage.Open(str(lab / "robots" / "stages" / "lab_boat_fill.usda"))
    E = "/World/Lab/Equipment"
    want = {
        "bench_top": [f"{E}/bench_mobile_3/Looks/phenolic_black"],
        "furnace_side": [f"{E}/furnace_carbolite/Looks/case_white"],
        "black_case": [f"{E}/power_unit_black_case/Looks/c_1d1e21_plastic_matte_0_80_0_00"],
        "braid": [f"{E}/braided_cable_bundle_on_bench_mobile_3/Looks/c_cfd0d0_fabric_0_55_0_00",
                  f"{E}/braided_cable_bundle_on_bench_mobile_3/Looks/c_a9abac_fabric_0_55_0_00"],
        "ceramic_disc": [f"{E}/gray_disc_with_rod/Looks/c_a09d99_ceramic_0_75_0_00"],
        "wall": ["/World/Lab/Looks/wall_west"],   # iteration 2: the west wall's visual mesh (its collider is separate)
    }
    inv = {m: k for k, ms in want.items() for m in ms}
    out: dict = {k: [] for k in want}
    for p in st.Traverse():
        rel = p.GetRelationship("material:binding")
        if not rel or not rel.GetTargets():
            continue
        k = inv.get(str(rel.GetTargets()[0]))
        if not k:
            continue
        if p.HasAPI(UsdPhysics.CollisionAPI) or any(q.HasAPI(UsdPhysics.CollisionAPI) for q in Usd.PrimRange(p)):
            raise SystemExit(f"refused: {p.GetPath()} has a collider (a visual-only layer never rebinds it)")
        out[k].append(str(p.GetPath()))
    # the furnace: the two side panels get the side map (tag + tape), every other case_white visual the plain one
    sides = [p for p in out["furnace_side"] if p.endswith(("/v_side_l", "/v_side_r"))]
    out["furnace"] = [p for p in out["furnace_side"] if p not in sides]
    out["furnace_side"] = sides
    return out


def _omnipbr(st, name: str, albedo: str | None, rough: str | None, scale: float, *, tint=(1, 1, 1), color=None,
             roughness=0.5, metallic=0.0, world=True, project=True):
    from pxr import Sdf, UsdShade

    m = UsdShade.Material.Define(st, f"/World/Dressing/Looks/{name}")
    sh = UsdShade.Shader.Define(st, f"/World/Dressing/Looks/{name}/Shader")
    sh.SetSourceAsset(Sdf.AssetPath("OmniPBR.mdl"), "mdl")
    sh.SetSourceAssetSubIdentifier("OmniPBR", "mdl")
    if albedo:
        a = sh.CreateInput("diffuse_texture", Sdf.ValueTypeNames.Asset)
        a.Set(Sdf.AssetPath(f"./textures/{albedo}"))
        a.GetAttr().SetMetadata("colorSpace", "sRGB")
        sh.CreateInput("diffuse_tint", Sdf.ValueTypeNames.Color3f).Set(tuple(map(float, tint)))
    if color is not None:
        sh.CreateInput("diffuse_color_constant", Sdf.ValueTypeNames.Color3f).Set(tuple(map(float, color)))
    if rough:
        r = sh.CreateInput("reflectionroughness_texture", Sdf.ValueTypeNames.Asset)
        r.Set(Sdf.AssetPath(f"./textures/{rough}"))
        r.GetAttr().SetMetadata("colorSpace", "raw")
        sh.CreateInput("reflection_roughness_texture_influence", Sdf.ValueTypeNames.Float).Set(1.0)
    sh.CreateInput("reflection_roughness_constant", Sdf.ValueTypeNames.Float).Set(float(roughness))
    sh.CreateInput("metallic_constant", Sdf.ValueTypeNames.Float).Set(float(metallic))
    if project:
        sh.CreateInput("project_uvw", Sdf.ValueTypeNames.Bool).Set(True)
        sh.CreateInput("world_or_object", Sdf.ValueTypeNames.Bool).Set(bool(world))
        sh.CreateInput("texture_scale", Sdf.ValueTypeNames.Float2).Set((float(scale), float(scale)))
    out = sh.CreateOutput("out", Sdf.ValueTypeNames.Token)
    for k in ("surface", "displacement", "volume"):
        m.CreateOutput(f"mdl:{k}", Sdf.ValueTypeNames.Token).ConnectToSource(out)
    # the preview fallback (Storm, any non-RTX viewer): the mean colour
    pv = UsdShade.Shader.Define(st, f"/World/Dressing/Looks/{name}/Preview")
    pv.CreateIdAttr("UsdPreviewSurface")
    pv.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(tuple(map(float, color if color is not None else tint)))
    pv.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(float(roughness))
    m.CreateSurfaceOutput().ConnectToSource(pv.ConnectableAPI(), "surface")
    return m


def _mesh(st, path: str, pts, cnt, idx, nrm=None, st_uv=None, material=None, xform=None):
    from pxr import Gf, Sdf, UsdGeom, UsdShade

    m = UsdGeom.Mesh.Define(st, path)
    m.CreatePointsAttr([Gf.Vec3f(*p) for p in pts])
    m.CreateFaceVertexCountsAttr(list(cnt))
    m.CreateFaceVertexIndicesAttr(list(idx))
    m.CreateSubdivisionSchemeAttr("none")
    if nrm is not None:
        m.CreateNormalsAttr([Gf.Vec3f(*v) for v in nrm])
        m.SetNormalsInterpolation("faceVarying" if len(nrm) == len(idx) else "vertex")
    if st_uv is not None:
        pv = UsdGeom.PrimvarsAPI(m).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray,
                                                  UsdGeom.Tokens.faceVarying if len(st_uv) == len(idx) else UsdGeom.Tokens.vertex)
        pv.Set([Gf.Vec2f(*u) for u in st_uv])
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    m.CreateExtentAttr([Gf.Vec3f(*lo), Gf.Vec3f(*hi)])
    if material is not None:
        UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(material)
    if xform:
        x = UsdGeom.Xformable(m)
        x.AddTranslateOp().Set(Gf.Vec3d(*xform.get("t", (0, 0, 0))))
        if "rx" in xform:
            x.AddRotateXOp().Set(float(xform["rx"]))
    return m


def _quad_x(x, y0, y1, z0, z1):
    """A quad facing +x (UV 0..1, u along +y, v along +z)."""
    pts = [(x, y0, z0), (x, y1, z0), (x, y1, z1), (x, y0, z1)]
    return pts, [4], [0, 1, 2, 3], [(1, 0, 0)] * 4, [(0, 0), (1, 0), (1, 1), (0, 1)]


def _box_at(size, r, centre):
    pts, idx, cnt, nrm, st_uv = _rbox(size, r)
    return [(p[0] + centre[0], p[1] + centre[1], p[2] + centre[2]) for p in pts], cnt, idx, nrm


def fixtures(st, looks: dict) -> list[str]:
    """The wall fixtures. Returns their prim paths."""
    from pxr import UsdGeom

    np = _np()
    root = "/World/Dressing/Fixtures"
    UsdGeom.Xform.Define(st, root)
    made = []
    W = WALL_X
    # power strip: 330 x 45 x 40 mm, 25 mm above the bench top, along the wall
    ps_c = (W + 0.0205, -0.135, BENCH_Z + 0.120)
    p, c, i, n = _box_at((0.040, 0.330, 0.045), 0.006, ps_c)
    made.append(_mesh(st, f"{root}/power_strip", p, c, i, n, material=looks["strip_body"]).GetPath())
    q = _quad_x(W + 0.0412, ps_c[1] - 0.165, ps_c[1] + 0.165, ps_c[2] - 0.0225, ps_c[2] + 0.0225)
    made.append(_mesh(st, f"{root}/power_strip_face", *q[:4], st_uv=q[4], material=looks["strip_face"]).GetPath())
    # plugs in receptacles 1, 2 and 4 (y of receptacle k = strip's -y end + 40 + 42 k mm), cords down behind the bench
    y_end = ps_c[1] - 0.165
    for k, (col, sag, drop_y) in enumerate(((0.035, 0.05, -0.02), (0.040, 0.07, 0.03), (0.030, 0.06, 0.06))):
        rk = (0, 1, 3)[k]
        y = y_end + 0.040 + 0.042 * rk
        pc = (W + 0.041 + 0.016, y, ps_c[2] - 0.002)
        p, c, i, n = _box_at((0.032, 0.024, 0.034), 0.004, pc)
        made.append(_mesh(st, f"{root}/plug{k}", p, c, i, n, material=looks["plug"]).GetPath())
        ctrl = [(pc[0] + 0.014, y, pc[2] - 0.01), (pc[0] + 0.02, y + drop_y * 0.3, pc[2] - 0.05 - sag * 0.4),
                (W + 0.035, y + drop_y * 0.7, BENCH_Z + 0.02), (W + 0.024, y + drop_y, BENCH_Z - 0.06), (W + 0.02, y + drop_y, BENCH_Z - 0.30)]
        pts = _catmull(ctrl, 10)
        tp, tc, ti, tn = _tube(pts, 0.0035 if k != 1 else 0.003, 10)
        made.append(_mesh(st, f"{root}/cord{k}", tp, tc, ti, tn, material=looks["cord_black" if k != 2 else "cord_grey"]).GetPath())
    # the strip's own cord from its south end, down into the gap
    ctrl = [(W + 0.02, ps_c[1] - 0.168, ps_c[2]), (W + 0.018, ps_c[1] - 0.19, ps_c[2] - 0.03),
            (W + 0.017, ps_c[1] - 0.20, BENCH_Z), (W + 0.016, ps_c[1] - 0.20, BENCH_Z - 0.3)]
    tp, tc, ti, tn = _tube(_catmull(ctrl, 10), 0.004, 10)
    made.append(_mesh(st, f"{root}/strip_cord", tp, tc, ti, tn, material=looks["cord_grey"]).GetPath())
    # a 4-in square box with a duplex receptacle cover, fed by 3/4-in EMT running up to the wall cap, with straps
    jb_c = (W + 0.027, 0.50, BENCH_Z + 0.150)
    p, c, i, n = _box_at((0.054, 0.102, 0.102), 0.004, jb_c)
    made.append(_mesh(st, f"{root}/junction_box", p, c, i, n, material=looks["galv"]).GetPath())
    q = _quad_x(W + 0.0545, jb_c[1] - 0.051, jb_c[1] + 0.051, jb_c[2] - 0.051, jb_c[2] + 0.051)
    made.append(_mesh(st, f"{root}/receptacle_plate", *q[:4], st_uv=q[4], material=looks["plate"]).GetPath())
    emt = [(W + 0.0147, 0.50, jb_c[2] + 0.051 + z) for z in np.linspace(0, 3.55 - (jb_c[2] + 0.051), 24)]
    tp, tc, ti, tn = _tube(emt, 0.0117, 16)
    made.append(_mesh(st, f"{root}/conduit", tp, tc, ti, tn, material=looks["galv"]).GetPath())
    for k, z in enumerate((1.45, 2.40, 3.30)):
        p, c, i, n = _box_at((0.028, 0.040, 0.016), 0.003, (W + 0.0147, 0.50, z))
        made.append(_mesh(st, f"{root}/strap{k}", p, c, i, n, material=looks["galv"]).GetPath())
    # a box of nitrile gloves in a wall dispenser, south of the bench end
    gb_c = (W + 0.0345, -0.44, BENCH_Z + 0.200)
    p, c, i, n = _box_at((0.065, 0.240, 0.125), 0.002, gb_c)
    made.append(_mesh(st, f"{root}/glove_box", p, c, i, n, material=looks["glove_box"]).GetPath())
    q = _quad_x(W + 0.0675, gb_c[1] - 0.12, gb_c[1] + 0.12, gb_c[2] - 0.0625, gb_c[2] + 0.0625)
    made.append(_mesh(st, f"{root}/glove_box_face", *q[:4], st_uv=q[4], material=looks["glove_face"]).GetPath())
    for k, dz in enumerate((-0.07, 0.07)):   # the dispenser's two wire rails
        rail = [(W + 0.04, gb_c[1] - 0.13 + t * 0.26, gb_c[2] + dz) for t in np.linspace(0, 1, 6)]
        tp, tc, ti, tn = _tube(rail, 0.0025, 8)
        made.append(_mesh(st, f"{root}/dispenser_rail{k}", tp, tc, ti, tn, material=looks["chrome"]).GetPath())
    # the furnace log in a sheet protector, taped to the wall above the strip (four pieces of masking tape)
    ls = (W + 0.0015, 0.155, BENCH_Z + 0.345)
    q = _quad_x(ls[0], ls[1] - 0.105, ls[1] + 0.105, ls[2] - 0.1485, ls[2] + 0.1485)
    made.append(_mesh(st, f"{root}/log_sheet", *q[:4], st_uv=q[4], material=looks["sheet"]).GetPath())
    for k, (dy, dz) in enumerate(((-1, 1), (1, 1), (-1, -1), (1, -1))):
        cy, cz = ls[1] + dy * 0.100, ls[2] + dz * 0.143
        q = _quad_x(W + 0.0022, cy - 0.022, cy + 0.022, cz - 0.009, cz + 0.009)
        made.append(_mesh(st, f"{root}/tape{k}", *q[:4], st_uv=q[4], material=looks["tape"]).GetPath())
    # iteration 2: a wall-mounted first-aid cabinet above the power strip, as on the real lab's west wall (scan)
    fa_c = (W + 0.0375, -0.12, BENCH_Z + 0.445)
    p, c, i, n = _box_at((0.075, 0.280, 0.220), 0.010, fa_c)
    made.append(_mesh(st, f"{root}/first_aid", p, c, i, n, material=looks["first_aid_body"]).GetPath())
    q = _quad_x(W + 0.0753, fa_c[1] - 0.137, fa_c[1] + 0.137, fa_c[2] - 0.107, fa_c[2] + 0.107)
    made.append(_mesh(st, f"{root}/first_aid_face", *q[:4], st_uv=q[4], material=looks["first_aid_face"]).GetPath())
    # and a coiled patch cable hung on a screw hook between the log sheet and the conduit (as the scan's cable loops)
    hk = (W + 0.012, 0.37, BENCH_Z + 0.560)
    p, c, i, n = _box_at((0.024, 0.008, 0.008), 0.002, hk)
    made.append(_mesh(st, f"{root}/hook", p, c, i, n, material=looks["galv"]).GetPath())
    for k in range(4):
        ry, rz = 0.050 + 0.004 * k, 0.115 + 0.006 * k
        th = np.linspace(0, 2 * np.pi, 49)
        loop = [(W + 0.016 + 0.005 * k + 0.003 * math.sin(2 * a), hk[1] + 0.006 * k - 0.004 + ry * math.sin(a),
                 hk[2] - rz + rz * math.cos(a)) for a in th]
        tp, tc, ti, tn = _tube(loop, 0.0028, 8)
        made.append(_mesh(st, f"{root}/coil{k}", tp, tc, ti, tn, material=looks["cord_blue"]).GetPath())
    tail = _catmull([(W + 0.02, hk[1] + 0.04, hk[2] - 0.22), (W + 0.025, hk[1] + 0.06, hk[2] - 0.30),
                     (W + 0.03, hk[1] + 0.05, hk[2] - 0.38)], 8)
    tp, tc, ti, tn = _tube(tail, 0.0028, 8)
    made.append(_mesh(st, f"{root}/coil_tail", tp, tc, ti, tn, material=looks["cord_blue"]).GetPath())
    return [str(p) for p in made]


def build(lab: Path, name: str = "p4a", cache: Path = SRC_CACHE, out_base: Path | None = None) -> Path:
    from pxr import Sdf, Usd

    out = (out_base or (HERE / "layers")) / name
    tex = out / "textures"
    tex.mkdir(parents=True, exist_ok=True)
    for f in tex.glob("*"):
        f.unlink()
    info = {"bench_top": bench_top(tex, cache), "furnace": furnace(tex, cache), "black_case": black_case(tex, cache),
            "braid": grime_tex(tex, cache, "braid", (0.60, 0.61, 0.61), 0.60, 0.30, 4404, 0.5),
            "ceramic_disc": grime_tex(tex, cache, "ceramic_disc", (0.35, 0.34, 0.32), 0.75, 0.20, 4405, 0.5)}
    info["wall"] = wall(tex, cache)
    power_strip_face(tex)
    first_aid_face(tex)
    receptacle_plate(tex)
    glove_box_face(tex)
    log_sheet(tex)
    tg = targets(lab)
    lay = Sdf.Layer.CreateAnonymous(".usda")
    st = Usd.Stage.Open(lay)
    world = st.OverridePrim("/World")
    st.SetDefaultPrim(world)
    lay.documentation = ("Lab dressing (veil.dressing, D48): visual-only. Render materials on visual prims and "
                         "render-only fixtures; no physics schema, collider, mass, joint, light or camera opinion. "
                         "Generated by veil/dressing/build.py - do not hand-edit.")
    from pxr import UsdGeom
    UsdGeom.Scope.Define(st, "/World/Dressing")
    UsdGeom.Scope.Define(st, "/World/Dressing/Looks")
    L = {
        "bench_top": _omnipbr(st, "bench_top", "bench_top_albedo.jpg", "bench_top_rough.jpg", 1 / info["bench_top"]["tile_m"],
                              roughness=0.5, color=(0.026, 0.026, 0.028)),
        "furnace": _omnipbr(st, "furnace_case", "furnace_albedo.jpg", "furnace_rough.jpg", 1 / info["furnace"]["tile_m"],
                            roughness=0.46, color=(0.8, 0.79, 0.75)),
        "furnace_side": _omnipbr(st, "furnace_side", "furnace_side_albedo.jpg", "furnace_side_rough.jpg",
                                 1 / info["furnace"]["tile_m"], roughness=0.46, color=(0.8, 0.79, 0.75)),
        "black_case": _omnipbr(st, "black_case", "black_case_albedo.jpg", "black_case_rough.jpg", 1 / info["black_case"]["tile_m"],
                               roughness=0.7, color=(0.0123, 0.013, 0.0152)),
        "braid": _omnipbr(st, "braid", "braid_albedo.jpg", "braid_rough.jpg", 1 / info["braid"]["tile_m"], roughness=0.6,
                          color=(0.6, 0.61, 0.61)),
        "ceramic_disc": _omnipbr(st, "ceramic_disc", "ceramic_disc_albedo.jpg", "ceramic_disc_rough.jpg",
                                 1 / info["ceramic_disc"]["tile_m"], roughness=0.75, color=(0.35, 0.34, 0.32)),
        "wall": _omnipbr(st, "wall_west", "wall_albedo.jpg", "wall_rough.jpg", 1 / info["wall"]["tile_m"], roughness=0.88,
                         color=(0.43415365, 0.43965718, 0.4072402)),
        # fixtures (UV'd decals and plain materials, no projection)
        "strip_body": _omnipbr(st, "strip_body", None, None, 1, color=(0.66, 0.655, 0.62), roughness=0.42, project=False),
        "strip_face": _omnipbr(st, "strip_face", "power_strip_face.jpg", None, 1, roughness=0.42, project=False),
        "plug": _omnipbr(st, "plug", None, None, 1, color=(0.02, 0.02, 0.022), roughness=0.55, project=False),
        "cord_black": _omnipbr(st, "cord_black", None, None, 1, color=(0.018, 0.018, 0.019), roughness=0.5, project=False),
        "cord_grey": _omnipbr(st, "cord_grey", None, None, 1, color=(0.30, 0.30, 0.29), roughness=0.55, project=False),
        "galv": _omnipbr(st, "galvanised", None, None, 1, color=(0.42, 0.43, 0.43), roughness=0.38, metallic=0.85, project=False),
        "plate": _omnipbr(st, "receptacle_plate", "receptacle_plate.jpg", None, 1, roughness=0.4, metallic=0.3, project=False),
        "glove_box": _omnipbr(st, "glove_box", None, None, 1, color=(0.02, 0.10, 0.38), roughness=0.7, project=False),
        "glove_face": _omnipbr(st, "glove_face", "glove_box_face.jpg", None, 1, roughness=0.7, project=False),
        "chrome": _omnipbr(st, "chrome", None, None, 1, color=(0.6, 0.6, 0.6), roughness=0.2, metallic=1.0, project=False),
        "sheet": _omnipbr(st, "log_sheet", "log_sheet.jpg", None, 1, roughness=0.18, project=False),
        "tape": _omnipbr(st, "masking_tape", None, None, 1, color=(0.62, 0.55, 0.38), roughness=0.75, project=False),
        "first_aid_body": _omnipbr(st, "first_aid_body", None, None, 1, color=(0.78, 0.77, 0.75), roughness=0.45, project=False),
        "first_aid_face": _omnipbr(st, "first_aid_face", "first_aid_face.jpg", None, 1, roughness=0.45, project=False),
        "cord_blue": _omnipbr(st, "cord_blue", None, None, 1, color=(0.03, 0.10, 0.30), roughness=0.5, project=False),
    }
    bound = {}
    for key, paths in tg.items():
        for p in paths:
            st.OverridePrim(p).CreateRelationship("material:binding", custom=False).SetTargets([L[key].GetPath()])
            bound[p] = key
    made = fixtures(st, L)
    world.SetCustomDataByKey("exowatt:dressing", {"rebound_visuals": len(bound), "fixtures": len(made),
                                                  "fixtures_note": FIXTURES_NOTE})
    for path in ("/World",):   # Define() makes missing ancestors `def`: the lab's prims only ever get `over`
        lay.GetPrimAtPath(path).specifier = Sdf.SpecifierOver
    lay.Export(str(out / "dressing.usda"))
    (out / "README.md").write_text(_readme(name, bound, made))
    from veil import dressing as VD

    print(json.dumps({"layer": VD.layer_id(name, out.parent), "rebound": len(bound), "fixtures": len(made),
                      "bytes": sum(f.stat().st_size for f in out.rglob("*") if f.is_file())}))
    return out


def _readme(name, bound, made) -> str:
    rows = "\n".join(f"| `{p}` | {k} |" for p, k in sorted(bound.items()))
    fx = "\n".join(f"- `{p}`" for p in made)
    return f"""# Lab dressing layer `{name}` (generated by veil/dressing/build.py; not part of the layer id)

Visual-only (D48). Sources: ambientCG CC0 maps (SurfaceImperfections013-016, Fingerprints002/009, Plastic006),
procedural scratches / rings / orange peel, decal art drawn with Pillow (DejaVu fonts). Not tuned on any canary.

## Rebound visual prims ({len(bound)})

| prim | dressing material |
|---|---|
{rows}

## Render-only fixtures ({len(made)})

{fx}
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", required=True)
    ap.add_argument("--name", default="p4a")
    ap.add_argument("--src-cache", default=str(SRC_CACHE))
    a = ap.parse_args(argv)
    build(Path(a.lab), a.name, Path(a.src_cache))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
