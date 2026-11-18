"""Shelving along the room's walls and the site's products on it (kit realism level 2, D55). Procedural meshes with the
same worn photo materials, printed labels on cartons, spines on books."""
from __future__ import annotations

import math

from .build import Geo, Looks, _hex, _lin, book_spines, label_img, panel_img
from .room import _pt, _size, _wall_frame

UNIT_W = 1.20
DEPTH = {"steel": 0.45, "wire": 0.46, "timber": 0.50, "rack": 0.50}
LEVELS = {"steel": (0.15, 0.62, 1.09, 1.56, 2.03), "wire": (0.20, 0.65, 1.10, 1.55), "timber": (0.25, 0.80, 1.35),
          "rack": (0.10, 0.70, 1.30, 1.90)}

PRODUCT_COLORS = {
    "carton": ["#b48a5a", "#a77d4f", "#c09468"], "carton_small": ["#f0efe8", "#e8e4d8", "#b48a5a", "#dfe6ee"],
    "tote": ["#2f4f8a", "#3d3f42", "#9a2a22", "#2a6a3e"], "parts_bin": ["#2f4f8a", "#c9a227", "#9a2a22"],
    "pot": ["#1d1d1e", "#2a2a2b", "#7a4a2f"], "tray": ["#1d1d1e"], "sack": ["#cdbf9e", "#d8d0bd", "#a69273"],
    "sample_box": ["#f3f3ef", "#e0e6ee", "#f1e8d0"], "jar": ["#d9dcd6", "#6b4a2b"], "binder": ["#2d4f86", "#1f1f21", "#8a2b26", "#2f6a43"],
    "greenware": ["#9c8f80", "#a89a8b", "#b9ad9d"], "bucket": ["#e8e7e2", "#2f4f8a"], "job_tray": ["#2f5fa8", "#d23b2c", "#2a8a4a", "#e0b324"],
    "pastry_box": ["#f4f1e8", "#efe6d2"], "sheet_pan": ["#b9bbbd"], "instrument": ["#3a3e42", "#d8d8d4"], "case": ["#1f2022", "#2b2d30", "#606366"],
    "book": [],
}


def _shelf_unit(G: Geo, L: Looks, side: str, face: float, a: float, kind: str, mats: dict) -> list | None:
    """One shelving unit (UNIT_W wide) against an added wall at `a` along it. -> [(level z, depth)] or None if refused."""
    D = DEPTH[kind]
    H = LEVELS[kind][-1] + 0.05 if kind != "timber" else 1.85
    if not G.fits(_size(side, UNIT_W, D + 0.02, H), _pt(side, face, a, H / 2, 0.02 + D / 2)):
        return None
    G.boxes.append(G._aabb(_size(side, UNIT_W, D + 0.02, H), _pt(side, face, a, H / 2, 0.02 + D / 2)))
    post = mats["post"]
    for da in (-UNIT_W / 2 + 0.02, UNIT_W / 2 - 0.02):
        for dd in (0.04, D - 0.0):
            G.box("upright", _size(side, 0.035, 0.035, H), _pt(side, face, a + da, H / 2, 0.02 + dd), post, r=0.003, check=False)
    levels = []
    for z in LEVELS[kind]:
        if kind == "wire":
            for k in range(9):
                G.box("wire", _size(side, UNIT_W - 0.04, 0.004, 0.004), _pt(side, face, a, z, 0.04 + k * (D - 0.04) / 8), post,
                      r=0.0015, check=False)
            for k in range(13):
                G.box("wire_x", _size(side, 0.004, D - 0.02, 0.004), _pt(side, face, a - UNIT_W / 2 + 0.03 + k * (UNIT_W - 0.06) / 12, z - 0.004,
                                                                             0.03 + D / 2), post, r=0.0015, check=False)
        else:
            G.box("shelf", _size(side, UNIT_W - 0.01, D, 0.025 if kind != "timber" else 0.019), _pt(side, face, a, z, 0.02 + D / 2),
                  mats["deck"], r=0.002, check=False)
            if kind == "steel":
                G.box("beam", _size(side, UNIT_W - 0.01, 0.006, 0.045), _pt(side, face, a, z - 0.01, 0.02 + D), post, r=0.002,
                      check=False)
        levels.append((z + (0.0125 if kind != "wire" else 0.004), D))
    return levels


def _carton(G, L, side, face, a, z, off, w, d, h, colhex, seed, labelled=True, tape=True):
    _, nax, _, sg = _wall_frame(side, face)
    m = L.surface("cardboard", _lin(_hex(colhex)), 0.8)
    G.box("carton", _size(side, w, d, h), _pt(side, face, a, z + h / 2, off + d / 2), m, r=0.004, check=False)
    if tape:
        G.box("tape", _size(side, 0.05, d + 0.002, 0.0015), _pt(side, face, a, z + h + 0.0007, off + d / 2),
              L.plain("tape", _lin(_hex("#b89a6a")), 0.25), r=0.0, check=False)
    if labelled and w >= 0.14 and h >= 0.09:
        lw, lh = min(0.10, w * 0.6), min(0.07, h * 0.6)
        G.quad("label", _pt(side, face, a + (w * 0.15), z + h * 0.55, off + d + 0.0012), nax, lw, lh,
               L.decal(f"lab_{seed % 6}", label_img(_label_text(seed), seed=seed)), check=False)


def _label_text(seed: int) -> list[str]:
    import random

    r = random.Random(seed)
    skus = ["SKU", "ITEM", "PART", "LOT"]
    return [f"{r.choice(skus)} {r.randint(10000, 99999)}-{r.choice('ABCDEFGH')}", f"QTY {r.choice([1, 2, 4, 6, 12, 24])}",
            f"{r.choice(['RCVD', 'PICK', 'STOCK'])} {r.randint(1, 12):02d}/{r.randint(1, 28):02d}"]


def _fill_level(G, L, side, face, a, z, D, kind: str, seed: int, mats: dict, clear_h: float):
    import random

    r = random.Random(seed)
    _, nax, _, _ = _wall_frame(side, face)
    x = a - UNIT_W / 2 + 0.05
    end = a + UNIT_W / 2 - 0.05
    cols = PRODUCT_COLORS.get(kind) or ["#888888"]
    if kind == "book":
        for (rgb, t, h, lab) in book_spines(60, seed):
            h = min(h, clear_h - 0.03)
            if x + t > end:
                break
            c = _lin(tuple(v / 255 for v in rgb))
            G.box("book", _size(side, t, 0.18 + r.uniform(-0.02, 0.03), h), _pt(side, face, x + t / 2, z + h / 2, 0.06 + 0.1),
                  L.surface("cardboard" if r.random() < 0.3 else "coated", c, 0.6), r=0.002, check=False)
            if lab and t > 0.03:
                G.quad("spine_label", _pt(side, face, x + t / 2, z + 0.03, 0.06 + 0.2 + 0.003), nax, t * 0.8, 0.025,
                       mats["paper"], check=False)
            x += t + (0.001 if r.random() < 0.85 else r.uniform(0.02, 0.08))
        return
    while x < end - 0.08:
        col = r.choice(cols)
        if kind in ("carton", "carton_small", "pastry_box", "sample_box"):
            w = r.uniform(0.25, 0.42) if kind == "carton" else r.uniform(0.12, 0.24)
            h = min(clear_h - 0.04, r.uniform(0.18, 0.32) if kind == "carton" else r.uniform(0.08, 0.16))
            d = min(D - 0.06, r.uniform(0.25, 0.40) if kind == "carton" else r.uniform(0.15, 0.30))
            if x + w > end:
                break
            stack = 2 if (kind != "carton" and clear_h > 2.3 * h and r.random() < 0.5) else 1
            for s in range(stack):
                _carton(G, L, side, face, x + w / 2, z + s * h, 0.04, w, d, h * 0.98, col if kind != "pastry_box" else "#f4f1e8",
                        seed * 31 + int(x * 100) + s, labelled=(kind != "pastry_box"), tape=(kind == "carton"))
            x += w + r.uniform(0.01, 0.05)
        elif kind in ("tote", "parts_bin", "job_tray", "bucket"):
            w = {"tote": 0.40, "parts_bin": 0.15, "job_tray": 0.22, "bucket": 0.30}[kind]
            h = min(clear_h - 0.04, {"tote": 0.25, "parts_bin": 0.12, "job_tray": 0.08, "bucket": 0.32}[kind])
            d = min(D - 0.06, {"tote": 0.30, "parts_bin": 0.28, "job_tray": 0.30, "bucket": 0.30}[kind])
            if x + w > end:
                break
            m = L.surface("plastic", _lin(_hex(col)), 0.5)
            if kind == "bucket":
                G.cyl("bucket", w / 2, h, _pt(side, face, x + w / 2, z + h / 2, 0.04 + w / 2), m, check=False)
            else:
                G.box(kind, _size(side, w, d, h), _pt(side, face, x + w / 2, z + h / 2, 0.04 + d / 2), m, r=0.01, check=False)
                G.quad("bin_label", _pt(side, face, x + w / 2, z + h * 0.6, 0.04 + d + 0.002), nax, w * 0.5, min(0.05, h * 0.4),
                       L.decal(f"lab_{seed % 6}", label_img(_label_text(seed + int(x * 100)), seed=seed)), check=False)
            x += w + r.uniform(0.01, 0.03)
        elif kind in ("pot", "greenware", "jar"):
            rad = {"pot": r.uniform(0.05, 0.09), "greenware": r.uniform(0.06, 0.12), "jar": r.uniform(0.04, 0.06)}[kind]
            h = min(clear_h - 0.04, rad * r.uniform(1.0, 1.8))
            if x + 2 * rad > end:
                break
            cls = {"pot": "plastic", "greenware": "concrete", "jar": "plastic"}[kind]
            G.cyl(kind, rad, h, _pt(side, face, x + rad, z + h / 2, 0.06 + rad), L.surface(cls, _lin(_hex(col)), 0.7), check=False)
            if kind == "pot":
                G.cyl("soil", rad * 0.9, 0.01, _pt(side, face, x + rad, z + h - 0.008, 0.06 + rad), mats["soil"], check=False)
            x += 2 * rad + r.uniform(0.01, 0.04)
        elif kind in ("sack",):
            w, h, d = r.uniform(0.35, 0.45), min(clear_h - 0.04, r.uniform(0.15, 0.22)), min(D - 0.06, 0.32)
            if x + w > end:
                break
            G.box("sack", _size(side, w, d, h), _pt(side, face, x + w / 2, z + h / 2, 0.04 + d / 2),
                  L.surface("fabric", _lin(_hex(col)), 0.9), r=min(0.05, h / 3), check=False)
            x += w + r.uniform(0.02, 0.06)
        elif kind in ("tray", "sheet_pan"):
            w, h, d = 0.40, 0.03, min(D - 0.06, 0.30)
            for s in range(r.randint(3, 8)):
                G.box(kind, _size(side, w, d, h * 0.8), _pt(side, face, x + w / 2, z + s * h + h / 2, 0.04 + d / 2),
                      L.surface("stainless" if kind == "sheet_pan" else "plastic", _lin(_hex(col)), 0.45,
                                0.8 if kind == "sheet_pan" else 0.0), r=0.004, check=False)
            x += w + 0.05
        elif kind == "binder":
            for k in range(r.randint(5, 10)):
                t = 0.055
                if x + t > end:
                    break
                c = r.choice(cols)
                G.box("binder", _size(side, t, 0.28, 0.31), _pt(side, face, x + t / 2, z + 0.155, 0.04 + 0.14),
                      L.surface("coated", _lin(_hex(c)), 0.5), r=0.004, check=False)
                G.quad("binder_label", _pt(side, face, x + t / 2, z + 0.2, 0.04 + 0.28 + 0.002), nax, 0.035, 0.07, mats["paper"],
                       check=False)
                x += t + 0.002
            x += 0.08
        elif kind == "instrument":
            w, h, d = 0.44, min(clear_h - 0.04, 0.14), min(D - 0.06, 0.38)
            if x + w > end:
                break
            G.box("instrument", _size(side, w, d, h), _pt(side, face, x + w / 2, z + h / 2, 0.04 + d / 2),
                  L.surface("coated", _lin(_hex("#3a3e42")), 0.45), r=0.006, check=False)
            G.quad("instrument_panel", _pt(side, face, x + w / 2, z + h / 2, 0.04 + d + 0.0012), nax, w - 0.01, h - 0.01,
                   L.decal(f"panel_{seed % 3}", panel_img(seed % 3)), check=False)
            x += w + 0.03
        elif kind == "case":
            w, h, d = r.uniform(0.30, 0.50), min(clear_h - 0.04, r.uniform(0.12, 0.22)), min(D - 0.06, r.uniform(0.25, 0.36))
            if x + w > end:
                break
            G.box("case", _size(side, w, d, h), _pt(side, face, x + w / 2, z + h / 2, 0.04 + d / 2),
                  L.surface("plastic", _lin(_hex(col)), 0.55), r=0.012, check=False)
            G.box("latch", _size(side, 0.04, 0.012, 0.03), _pt(side, face, x + w * 0.3, z + h * 0.6, 0.04 + d + 0.006),
                  mats["steel"], r=0.003, check=False)
            G.box("latch", _size(side, 0.04, 0.012, 0.03), _pt(side, face, x + w * 0.7, z + h * 0.6, 0.04 + d + 0.006),
                  mats["steel"], r=0.003, check=False)
            x += w + r.uniform(0.02, 0.05)
        else:
            x += 0.2


def shelving(G: Geo, L: Looks, walls: list, site: dict, an: dict) -> dict:
    """Shelving units along every wall that reaches the floor, wherever the rules allow, filled with the site's
    products."""
    kind = site.get("shelving") or "steel"
    mats = {
        "post": L.surface("coated", _lin(_hex("#5d6266" if kind == "steel" else "#8a6a48")), 0.45)
        if kind != "wire" else L.surface("stainless", _lin(_hex("#c4c6c8")), 0.25, 0.9),
        "deck": L.surface("coated" if kind == "steel" else "plywood", _lin(_hex("#6a6f73" if kind == "steel" else "#b08a5c")), 0.6),
        "paper": L.plain("paper", _lin(_hex("#f2f1ea")), 0.8),
        "soil": L.surface("speckle", _lin(_hex("#3a2c22")), 0.95),
        "steel": L.surface("stainless", _lin(_hex("#b4b7b9")), 0.3, 0.9),
    }
    units, filled = 0, 0
    products = site.get("products") or ["carton"]
    seed = 5501
    for w in sorted(walls, key=lambda w: (w["side"], w["face"])):
        if w["z0"] > 0.05 or w["z1"] < 1.9:
            continue
        side, face, lo, hi = w["side"], w["face"], w["lo"], w["hi"]
        G.ignore = set(w.get("prims") or ())
        a = lo + 0.15 + UNIT_W / 2
        while a + UNIT_W / 2 < hi - 0.15:
            levels = _shelf_unit(G, L, side, face, a, kind, mats)
            if levels is None:
                a += 0.3
                continue
            units += 1
            for i, (z, D) in enumerate(levels):
                clear = (levels[i + 1][0] - z) if i + 1 < len(levels) else 0.40
                _fill_level(G, L, side, face, a, z, D, products[(units + i) % len(products)], seed, mats, clear)
                seed += 7
                filled += 1
            a += UNIT_W + 0.02
    G.ignore = set()
    return {"units": units, "levels": filled}


def open_sides(an: dict) -> list:
    """Daylight settings (no walls added): virtual walls 0.3 m inside the floor's far side edges, so free-standing
    shelving can stand there (back to the open side), under the same rules."""
    from .room import room_rect

    x0, y0, x1, y1 = room_rect(an)
    return [{"prim": None, "side": "+y", "face": y1 - 0.3, "lo": x0 + 0.3, "hi": x1 - 0.3, "z0": 0.0, "z1": 2.4},
            {"prim": None, "side": "-y", "face": y0 + 0.3, "lo": x0 + 0.3, "hi": x1 - 0.3, "z0": 0.0, "z1": 2.4}]
