"""Kit realism iteration 2 (D55): the station around the robot cell, as working rooms have it.

A robot cell in a working room is marked on the floor (50 mm yellow tape around it), has its waste bin and the next
cartons or totes standing on the floor beside it, a cord protector carrying its power from the wall, and on the wall
nearest to it the station's paperwork and supplies: a clipboard with the shift log, a whiteboard with the day's notes,
a first-aid cabinet, a glove-box dispenser, a paper-towel dispenser and a wall-mounted power strip with plugged cords
hanging down. Everything stays render-only under /World/Dressing and follows the placement rules (tasks.kit.realism.build
Geo.ok: low items under the work surfaces only clear the robot's base; everything else out of reach, off every setting
prim, out of the hero view and of sun shadows on the bench).
"""
from __future__ import annotations

import math

from .build import Geo, Looks, _hex, _lin, label_img, notice_img
from .room import _pt, _size, _wall_frame, room_rect


def _np():
    import numpy as np

    return np


def work_z(an: dict) -> float:
    """The work surfaces' height: the lowest task prop's bottom (props rest on them), else 0.75 m."""
    zs = [b[0][2] for k, b in an["keep"].items() if k.startswith("/World/Props/")]
    return min(zs) if zs else 0.75


def cell_rect(an: dict) -> tuple[float, float, float, float]:
    """The robot cell's floor rectangle: every setting prim and prop within 1.0 m of the bench origin (its work tables)
    and the bench itself, grown by 0.25 m, clipped to the floor."""
    x0, y0, x1, y1 = -0.55, -0.6, 0.6, 0.6
    for k, (lo, hi) in an["keep"].items():
        if not k.startswith("/World/"):
            continue
        nx = 0.0 if lo[0] <= 0 <= hi[0] else min(abs(lo[0]), abs(hi[0]))
        ny = 0.0 if lo[1] <= 0 <= hi[1] else min(abs(lo[1]), abs(hi[1]))
        if math.hypot(nx, ny) < 1.0 and hi[2] > 0.3 and (hi[0] - lo[0]) < 3.0 and (hi[1] - lo[1]) < 3.0:
            x0, y0, x1, y1 = min(x0, lo[0]), min(y0, lo[1]), max(x1, hi[0]), max(y1, hi[1])
    fx0, fy0, fx1, fy1 = room_rect(an)
    return max(x0 - 0.25, fx0 + 0.1), max(y0 - 0.25, fy0 + 0.1), min(x1 + 0.25, fx1 - 0.1), min(y1 + 0.25, fy1 - 0.1)


def floor_tape(G: Geo, L: Looks, an: dict) -> dict:
    """50 mm yellow floor-marking tape around the robot cell, 4 mm over the floor (a decal: under tables too)."""
    if not an["floor"]:
        return {"tape": 0}
    z = an["floor"]["hi"][2] + 0.004
    x0, y0, x1, y1 = cell_rect(an)
    tape = L.surface("plastic", _lin(_hex("#d9a514")), 0.45)
    w = 0.05
    n = 0
    for (cx, cy, sx, sy) in (((x0 + x1) / 2, y0, x1 - x0 + w, w), ((x0 + x1) / 2, y1, x1 - x0 + w, w),
                             (x0, (y0 + y1) / 2, w, y1 - y0 - w), (x1, (y0 + y1) / 2, w, y1 - y0 - w)):
        G.box("floor_tape", (sx, sy, 0.0015), (cx, cy, z), tape, group="Station", check=False)
        n += 1
    return {"tape": n, "rect": [round(v, 2) for v in (x0, y0, x1, y1)]}


def floor_items(G: Geo, L: Looks, an: dict, site: dict) -> dict:
    """Beside the cell, on the floor (low: tops under the work surfaces - 0.25 m): a waste bin with its liner, a stack of
    the site's cartons or totes, and a cord protector from the cell's edge towards the nearest wall."""
    wz = work_z(an)
    G.floor_z = wz - 0.25
    x0, y0, x1, y1 = cell_rect(an)
    out = {"bin": False, "stack": False, "cord_cover": False}
    if G.floor_z < 0.35:
        return out
    binm = L.surface("plastic", _lin(_hex("#3b5f8a" if site.get("shelving") != "timber" else "#3a3a3c")), 0.5)
    liner = L.surface("plastic", _lin(_hex("#1c1d1f")), 0.35)
    # candidate spots just outside the tape, along its sides
    cands = []
    for t in (0.2, 0.5, 0.8):
        cands += [(x0 + t * (x1 - x0), y0 - 0.32), (x0 + t * (x1 - x0), y1 + 0.32), (x0 - 0.32, y0 + t * (y1 - y0)),
                  (x1 + 0.32, y0 + t * (y1 - y0))]
    hb = min(0.5, G.floor_z - 0.03)    # the liner's rim (+0.025) stays under floor_z too
    for (cx, cy) in cands:
        if G.cyl("waste_bin", 0.17, hb, (cx, cy, hb / 2 + 0.002), binm, group="Station") is not None:
            G.cyl("bin_liner", 0.165, 0.03, (cx, cy, hb + 0.01), liner, group="Station", check=False)
            out["bin"] = True
            break
    prod = (site.get("products") or ["carton"])[0]
    carton = prod in ("carton", "carton_small", "pastry_box", "sample_box", "case", "instrument", "book", "binder", "job_tray")
    mat = L.surface("cardboard", _lin(_hex("#b48a5a")), 0.8) if carton else L.surface("plastic", _lin(_hex("#2f4f8a")), 0.5)
    h1 = min(0.28, (G.floor_z - 0.02) / 2)
    for (cx, cy) in reversed(cands):
        if G.fits((0.52, 0.42, 2 * h1 + 0.01), (cx, cy, h1 + 0.005)):
            G.box("floor_stack", (0.50, 0.40, h1), (cx, cy, h1 / 2 + 0.002), mat, group="Station")
            G.box("floor_stack", (0.46, 0.36, h1), (cx + 0.01, cy - 0.01, 1.5 * h1 + 0.004), mat, yaw_deg=4, group="Station", check=False)
            G.quad("stack_label", (cx, cy, h1 * 0.6), "-x" if cx > 0 else "+x", 0.10, 0.07,
                   L.decal("lab_floor", label_img(["RCVD 11/16", "QTY 12", "STOCK"], seed=77)), group="Station", check=False)
            out["stack"] = True
            break
    # the cord protector: from the cell's side towards the nearest floor edge, flat (8 mm), yellow-and-black
    fx0, fy0, fx1, fy1 = room_rect(an)
    cover = L.surface("rubber", _lin(_hex("#c99a12")), 0.6)
    for side in ("-y", "+y"):
        y_start = y0 if side == "-y" else y1
        y_end = fy0 + 0.15 if side == "-y" else fy1 - 0.15
        length = abs(y_end - y_start)
        if length < 0.5:
            continue
        cy = (y_start + y_end) / 2
        cx = x0 + 0.35
        if G.box("cord_cover", (0.11, length, 0.012), (cx, cy, an["floor"]["hi"][2] + 0.008), cover, group="Station") is not None:
            out["cord_cover"] = True
            break
    return out


def _whiteboard_img(site: dict):
    from PIL import Image, ImageDraw, ImageFont

    np = _np()
    rng = np.random.default_rng(55)
    W, H = 900, 600
    im = Image.new("RGB", (W, H), (236, 238, 236))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype("/usr/share/fonts/truetype/freefont/FreeSansBoldOblique.ttf", 38)
    lines = [ln for (_t, ls) in (site.get("notices") or [])[:2] for ln in ls][:6] or ["Clean as you go"]
    y = 40
    cols = [(30, 50, 140), (20, 20, 20), (170, 30, 30)]
    for i, ln in enumerate(lines):
        d.text((40 + int(rng.integers(0, 30)), y), ln, font=f, fill=cols[i % 3])
        y += 80
    for _ in range(6):   # ghosts of erased writing
        x, yy = int(rng.integers(0, W - 200)), int(rng.integers(0, H - 40))
        d.line([(x, yy), (x + int(rng.integers(80, 300)), yy + int(rng.integers(-10, 10)))], fill=(205, 208, 206), width=6)
    return im


def wall_extras(G: Geo, L: Looks, walls: list, site: dict) -> dict:
    """The station's paperwork and supplies on the walls nearest to the cell (closest first): clipboard with the shift
    log, whiteboard, first-aid cabinet, glove-box dispenser, paper-towel dispenser, power strip with plugged cords."""
    placed = {}
    if not walls:
        return placed
    white = L.surface("coated", _lin(_hex("#e9e8e3")), 0.4)
    grey = L.surface("coated", _lin(_hex("#8d9195")), 0.45)
    black = L.surface("rubber", _lin(_hex("#1b1b1c")), 0.6)
    board = L.surface("plywood", _lin(_hex("#9b7b55")), 0.7)
    log = L.decal("shift_log", notice_img("SHIFT LOG", ["Date   Time   Initials   Note", "____   ____   ____   ________",
                                                        "____   ____   ____   ________", "____   ____   ____   ________"],
                                          band=(70, 70, 74)))
    wb = L.decal("whiteboard", _whiteboard_img(site))
    aid = L.decal("first_aid", _first_aid_img())
    items = [  # (name, size along wall, depth, height, centre z)
        ("clipboard", 0.24, 0.03, 0.33, 1.35), ("whiteboard", 0.90, 0.02, 0.60, 1.55), ("first_aid", 0.36, 0.12, 0.42, 1.55),
        ("gloves", 0.42, 0.10, 0.28, 1.25), ("towels", 0.30, 0.12, 0.34, 1.30), ("power_strip", 0.45, 0.045, 0.06, 1.05),
    ]
    order = sorted(walls, key=lambda w: abs(w["face"]))
    for name, wa, dep, hh, zc in items:
        done = False
        for w in order:
            if done:
                break
            side, face, lo, hi = w["side"], w["face"], w["lo"], w["hi"]
            if w["z1"] < zc + hh / 2 + 0.05 or w["z0"] > 0.05:
                continue
            G.ignore = set(w.get("prims") or ())
            _, nax, _, _ = _wall_frame(side, face)
            for f in (0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9):
                a = lo + f * (hi - lo)
                zz = zc + (0.4 if name == "power_strip" else 0.0)    # a power strip's cords need the room below it
                if not G.fits(_size(side, wa + 0.06, dep + 0.02, hh + (0.8 if name == "power_strip" else 0.06)),
                              _pt(side, face, a, zc - (0.4 if name == "power_strip" else 0.0), (dep + 0.02) / 2)):
                    continue
                G.boxes.append(G._aabb(_size(side, wa + 0.06, dep + 0.02, hh + (0.8 if name == "power_strip" else 0.06)),
                                       _pt(side, face, a, zc - (0.4 if name == "power_strip" else 0.0), (dep + 0.02) / 2)))
                if name == "clipboard":
                    G.box("clipboard", _size(side, wa, 0.006, hh), _pt(side, face, a, zc, 0.003), board, group="Station", check=False)
                    G.quad("clip_sheet", _pt(side, face, a, zc - 0.015, 0.0065), nax, wa - 0.03, hh - 0.06, log, group="Station", check=False)
                    G.box("clip", _size(side, 0.09, 0.012, 0.025), _pt(side, face, a, zc + hh / 2 - 0.02, 0.012), grey, group="Station", check=False)
                elif name == "whiteboard":
                    G.box("wb_frame", _size(side, wa, dep, hh), _pt(side, face, a, zc, dep / 2), grey, group="Station", check=False)
                    G.quad("wb_face", _pt(side, face, a, zc, dep + 0.001), nax, wa - 0.03, hh - 0.03, wb, group="Station", check=False)
                    G.box("wb_tray", _size(side, wa * 0.5, 0.05, 0.015), _pt(side, face, a, zc - hh / 2 - 0.01, 0.03), grey, group="Station", check=False)
                elif name == "first_aid":
                    G.box("aid_box", _size(side, wa, dep, hh), _pt(side, face, a, zc, dep / 2), white, group="Station", check=False)
                    G.quad("aid_face", _pt(side, face, a, zc, dep + 0.001), nax, wa - 0.02, hh - 0.02, aid, group="Station", check=False)
                elif name == "gloves":
                    G.box("glove_rack", _size(side, wa, dep, hh), _pt(side, face, a, zc, dep / 2), white, group="Station", check=False)
                    for k, col in enumerate(("#3b5fb0", "#6b4fa0", "#3b5fb0")):
                        G.box("glove_box", _size(side, wa / 3 - 0.02, dep - 0.02, hh - 0.04),
                              _pt(side, face, a - wa / 3 + k * wa / 3, zc, dep / 2 + 0.005),
                              L.surface("cardboard", _lin(_hex(col)), 0.7), group="Station", check=False)
                elif name == "towels":
                    G.box("towel_disp", _size(side, wa, dep, hh), _pt(side, face, a, zc, dep / 2), grey, group="Station", check=False)
                    G.box("towel_sheet", _size(side, 0.2, 0.004, 0.10), _pt(side, face, a, zc - hh / 2 - 0.045, dep * 0.6),
                          L.surface("cardboard", _lin(_hex("#d8d2c4")), 0.9), group="Station", check=False)
                elif name == "power_strip":
                    G.box("power_strip", _size(side, wa, dep, hh), _pt(side, face, a, zc, dep / 2), white, group="Station", check=False)
                    for k in range(3):
                        da = -wa / 2 + 0.08 + k * 0.12
                        G.box("plug", _size(side, 0.035, 0.035, 0.045), _pt(side, face, a + da, zc, dep + 0.017), black, group="Station", check=False)
                        drop = 0.55 + 0.12 * k
                        G.cyl("cord", 0.0035, drop, _pt(side, face, a + da, zc - drop / 2, dep + 0.02), black, group="Station", check=False)
                placed[name] = side
                done = True
                break
    G.ignore = set()
    return placed


def _first_aid_img():
    from PIL import Image, ImageDraw, ImageFont

    W, H = 360, 420
    im = Image.new("RGB", (W, H), (240, 240, 236))
    d = ImageDraw.Draw(im)
    d.rectangle([W // 2 - 70, 80, W // 2 + 70, 280], fill=(22, 140, 70))
    d.rectangle([W // 2 - 22, 110, W // 2 + 22, 250], fill=(250, 250, 250))
    d.rectangle([W // 2 - 52, 158, W // 2 + 52, 202], fill=(250, 250, 250))
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 34)
    t = "FIRST AID"
    d.text(((W - d.textlength(t, font=f)) / 2, 310), t, font=f, fill=(22, 140, 70))
    return im
