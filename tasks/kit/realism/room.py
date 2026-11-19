"""The rest of the room for kit realism level 2 (D55): walls, ceiling, fixtures, wall services, signs, shelving and
products. Render-only meshes under /World/Dressing, placed by tasks.kit.realism.build.Geo's rules (nothing below 2.2 m
within 1.3 m of the bench or 0.1 m of an existing item)."""
from __future__ import annotations

import math

from .build import Geo, Looks, _cct_rgb, _hex, _lin, label_img, notice_img, sign_img

WALL_T = 0.10


def _np():
    import numpy as np

    return np


def daylight(an: dict) -> bool:
    return any(L["type"] in ("DomeLight", "DistantLight") for L in an["lights"])


def room_rect(an: dict):
    f = an["floor"]
    if not f:
        return (-4.0, -3.0, 4.0, 3.0)
    return (f["lo"][0], f["lo"][1], f["hi"][0], f["hi"][1])


def _covered(an: dict, side: str, rect) -> float:
    """How much of a side of the floor the setting's own opaque walls on that side already close (0..1)."""
    x0, y0, x1, y1 = rect
    span = (y1 - y0) if side in ("+x", "-x") else (x1 - x0)
    cov = sorted((w["lo"], w["hi"]) for w in an["walls"] if w["side"] == side and abs(w["face"]) > 0.8)
    tot, cur = 0.0, None
    for a, b in cov:
        if cur is None or a > cur[1]:
            if cur:
                tot += cur[1] - cur[0]
            cur = [a, b]
        else:
            cur[1] = max(cur[1], b)
    if cur:
        tot += cur[1] - cur[0]
    return tot / max(span, 1e-6)


def floor_sheet(G: Geo, L: Looks, an: dict, site: dict, floor_info: dict) -> None:
    """A visual-only floor sheet 2 mm over the site floor (the floor box is a collider and is never rebound)."""
    f = an["floor"]
    if not f:
        return
    x0, y0, x1, y1 = f["lo"][0], f["lo"][1], f["hi"][0], f["hi"][1]
    z = f["hi"][2] + 0.002
    mat = L.surface(site["floor"], floor_info["color"], max(0.35, floor_info["roughness"]))
    P = [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
    G.mesh("floor_sheet", P, [4], [0, 1, 2, 3], [(0, 0, 1)] * 4, None, mat, group="Floor")


def walls_and_ceiling(G: Geo, L: Looks, an: dict, site: dict) -> dict:
    """Walls on the open sides of the site floor and a ceiling, for settings lit by their own fixtures. -> the added
    walls {side: (inner face coordinate, span lo, span hi)} and the ceiling height (or None)."""
    out = {"walls": {}, "ceiling": None}
    if daylight(an) or not site.get("wall"):
        return out
    rect = room_rect(an)
    x0, y0, x1, y1 = rect
    H = float(site["height"])
    top_items = max([b[1][2] for k, b in an["keep"].items() if k.startswith("/World/")] + [0.0])
    top_lights = max([L_["at"][2] for L_ in an["lights"] if L_["type"] in ("RectLight", "DiskLight", "SphereLight")] + [0.0])
    H = max(H, top_lights + 0.12, min(top_items + 0.15, 4.5))
    wc = _lin(_hex(site.get("wall_color", "#d8d4c8")))
    wmat = L.surface(site["wall"], wc, 0.85)
    base = L.surface("rubber", _lin(_hex("#3a3b3d")), 0.6)
    n0 = len(G.boxes)
    for side in ("+x", "-x", "+y", "-y"):
        if _covered(an, side, rect) >= 0.6:
            continue
        if side in ("+x", "-x"):
            x = x1 if side == "+x" else x0
            c = (x + (WALL_T / 2 if side == "+x" else -WALL_T / 2), (y0 + y1) / 2, H / 2)
            G.box(f"wall{side}", (WALL_T, y1 - y0 + 2 * WALL_T, H), c, wmat, r=0.0, group="Walls", check=False)
            xi = x - (0.006 if side == "+x" else -0.006)
            G.box(f"cove{side}", (0.012, y1 - y0, 0.10), (xi, (y0 + y1) / 2, 0.052), base, r=0.002, group="Walls", check=False)
            out["walls"][side] = {"prim": None, "side": side, "face": x, "lo": y0, "hi": y1, "z0": 0.0, "z1": H}
        else:
            y = y1 if side == "+y" else y0
            c = ((x0 + x1) / 2, y + (WALL_T / 2 if side == "+y" else -WALL_T / 2), H / 2)
            G.box(f"wall{side}", (x1 - x0 + 2 * WALL_T, WALL_T, H), c, wmat, r=0.0, group="Walls", check=False)
            yi = y - (0.006 if side == "+y" else -0.006)
            G.box(f"cove{side}", (x1 - x0, 0.012, 0.10), ((x0 + x1) / 2, yi, 0.052), base, r=0.002, group="Walls", check=False)
            out["walls"][side] = {"prim": None, "side": side, "face": y, "lo": x0, "hi": x1, "z0": 0.0, "z1": H}
    del G.boxes[n0:]   # the room's own shell: wall-mounted and wall-standing items go against it, not 0.1 m off it
    if site.get("ceiling"):
        cc = _lin(_hex(site.get("ceiling_color", "#e9e8e2")))
        cmat = L.surface(site["ceiling"], cc, 0.9)
        P = [(x0, y1, H), (x1, y1, H), (x1, y0, H), (x0, y0, H)]
        G.mesh("ceiling", P, [4], [0, 1, 2, 3], [(0, 0, -1)] * 4, None, cmat, group="Ceiling")
        out["ceiling"] = H
    return out


def fixtures(G: Geo, L: Looks, an: dict, site: dict, ceiling: float | None) -> list[dict]:
    """A housing with an emissive diffuser on each of the rig's rect / disk lights (sized to it, above its emitting
    plane, so it never blocks it), and in a ceiling the site's fixture grid between them. The rig is not changed."""
    made = []
    kind = site.get("fixture") or "batten"
    body = L.surface("coated", _lin(_hex("#e8e8e4")), 0.4)
    for Lt in an["lights"]:
        x, y, z = Lt["at"]
        if Lt["type"] not in ("RectLight", "DiskLight") or Lt.get("rot"):
            continue
        if z < 2.0:   # a task lamp low over the bench: never a housing near the cameras' view
            continue
        col = _cct_rgb(Lt.get("cct"))
        nits = float(Lt["intensity"])
        em = L.plain(f"diffuser_{Lt['name']}", (0.9, 0.9, 0.9), 0.3, emissive=(col, nits))
        if Lt["type"] == "RectLight":
            w, h = Lt.get("width", 0.6), Lt.get("height", 0.6)
            G.box(f"fixture_{Lt['name']}", (w + 0.05, h + 0.05, 0.06), (x, y, z + 0.035), body, r=0.004, group="Fixtures",
                  check=False)
            G.quad(f"diffuser_{Lt['name']}", (x, y, z + 0.004), "-z", w, h, em, group="Fixtures", check=False)
        else:
            r = Lt.get("radius", 0.1)
            G.cyl(f"fixture_{Lt['name']}", r + 0.02, 0.06, (x, y, z + 0.035), body, group="Fixtures", check=False)
            G.cyl(f"diffuser_{Lt['name']}", r, 0.002, (x, y, z + 0.004), em, group="Fixtures", check=False)
        made.append({"light": Lt["name"], "nits": nits})
    if ceiling is None or kind == "none":
        return made
    rect = room_rect(an)
    x0, y0, x1, y1 = rect
    rig = [L_ for L_ in an["lights"] if L_["type"] in ("RectLight", "DiskLight")]
    ref = max([L_["intensity"] for L_ in rig] + [0.0]) or 3000.0
    col = _cct_rgb(next((L_.get("cct") for L_ in rig if L_.get("cct")), 4000))
    em = L.plain("diffuser_grid", (0.9, 0.9, 0.9), 0.3, emissive=(col, min(ref, 6000.0)))
    size = {"troffer": (0.6, 1.2), "panel": (0.6, 0.6), "batten": (1.2, 0.1), "vapour": (1.25, 0.12), "highbay": (0.4, 0.4)}[kind]
    step = {"troffer": (2.4, 2.4), "panel": (2.4, 2.4), "batten": (2.4, 1.8), "vapour": (2.2, 1.8), "highbay": (3.0, 3.0)}[kind]
    nx, ny = max(1, int((x1 - x0) // step[0])), max(1, int((y1 - y0) // step[1]))
    for i in range(nx):
        for j in range(ny):
            cx = x0 + (i + 0.5) * (x1 - x0) / nx
            cy = y0 + (j + 0.5) * (y1 - y0) / ny
            if any(math.hypot(cx - L_["at"][0], cy - L_["at"][1]) < 1.2 for L_ in rig):
                continue
            w, h = size
            if kind in ("troffer", "panel"):
                G.box("troffer_frame", (w + 0.03, h + 0.03, 0.02), (cx, cy, ceiling - 0.004), body, r=0.002, group="Fixtures",
                      check=False)
                G.quad("troffer_lens", (cx, cy, ceiling - 0.0145), "-z", w, h, em, group="Fixtures", check=False)
            else:
                G.box("batten_body", (w + 0.04, h + 0.04, 0.07), (cx, cy, ceiling - 0.04), body, r=0.006, group="Fixtures",
                      check=False)
                G.quad("batten_lens", (cx, cy, ceiling - 0.0755), "-z", w, h, em, group="Fixtures", check=False)
                if site.get("ceiling") == "deck":   # hung on chains/rods from the deck
                    pass
            made.append({"grid": [round(cx, 2), round(cy, 2)]})
    return made


def _wall_frame(side: str, at: float):
    """For an added wall: (inner face coordinate, normal axis, along-axis index, sign towards the room)."""
    if side == "+x":
        return at, "-x", 1, -1.0
    if side == "-x":
        return at, "+x", 1, 1.0
    if side == "+y":
        return at, "-y", 0, -1.0
    return at, "+y", 0, 1.0


def _pt(side, face, along, z, off):
    """A point `off` metres into the room from an added wall's inner face, at `along` on the wall, height z."""
    _, _, ax, sg = _wall_frame(side, face)
    if ax == 1:
        return (face + sg * off, along, z)
    return (along, face + sg * off, z)


def _size(side, w_along, depth, h):
    _, _, ax, _ = _wall_frame(side, 0)
    return (depth, w_along, h) if ax == 1 else (w_along, depth, h)


def wall_services(G: Geo, L: Looks, walls: list, site: dict, ceiling: float | None, notices: list) -> dict:
    """On every opaque wall facing the bench (the setting's own and the added ones): receptacles on conduit, a fire
    extinguisher with its sign, a notice board with the site's notices, a cable tray under the ceiling; on one wall a
    door (frame, kick plate, lever, vision panel, sign) with an exit sign over it and a switch. Each item only where the
    placement rules allow (a wall prim is not an obstacle to what is mounted on it)."""
    placed = {"door": None, "notices": 0, "receptacles": 0, "extinguishers": 0, "trays": 0}
    if not walls:
        return placed
    galv = L.surface("stainless", _lin(_hex("#9a9d9f")), 0.4, 0.8)
    door_mat = L.surface("coated", _lin(_hex("#6d7479")), 0.45)
    frame_mat = L.surface("coated", _lin(_hex("#4a4f53")), 0.45)
    steel = L.surface("stainless", _lin(_hex("#b4b7b9")), 0.3, 0.9)
    glass = L.plain("vision_glass", _lin(_hex("#20262a")), 0.05, 0.0)
    red = L.surface("coated", _lin(_hex("#b3221c")), 0.35)
    black = L.surface("rubber", _lin(_hex("#1b1b1c")), 0.6)
    cork = L.surface("speckle", _lin(_hex("#b08f62")), 0.85)
    cove = L.surface("rubber", _lin(_hex("#34363a")), 0.55)
    plate = L.decal("recept_plate", _receptacle())
    ext_sign = L.decal("ext_sign", sign_img("FIRE", 200, 250, (190, 25, 25), (250, 250, 250), "EXTINGUISHER"))
    k_not = 0
    order = sorted(walls, key=lambda w: (bool(w.get("prims")), -(w["hi"] - w["lo"])))
    for w in order:
        side, face, lo, hi = w["side"], w["face"], w["lo"], w["hi"]
        top = min(w["z1"], ceiling or 9.0)
        G.ignore = set(w.get("prims") or ())
        _, nax, _, _ = _wall_frame(side, face)
        tag = f"{side.strip('+-')}{int(abs(face) * 10)}"
        # the door: the first wall with room for it, at 1/4 or 3/4 of its length
        if placed["door"] is None and top >= 2.5:
            for f in (0.25, 0.75, 0.5):
                along = lo + f * (hi - lo)
                if not G.fits(_size(side, 1.10, 0.12, 2.25), _pt(side, face, along, 1.125, 0.06)):
                    continue
                G.boxes.append(G._aabb(_size(side, 1.10, 0.12, 2.25), _pt(side, face, along, 1.125, 0.06)))
                G.box("door_frame_l", _size(side, 0.05, 0.03, 2.15), _pt(side, face, along - 0.475, 1.075, 0.015), frame_mat, check=False)
                G.box("door_frame_r", _size(side, 0.05, 0.03, 2.15), _pt(side, face, along + 0.475, 1.075, 0.015), frame_mat, check=False)
                G.box("door_frame_t", _size(side, 1.0, 0.03, 0.05), _pt(side, face, along, 2.125, 0.015), frame_mat, check=False)
                G.box("door_leaf", _size(side, 0.9, 0.045, 2.10), _pt(side, face, along, 1.05, 0.0225), door_mat, check=False)
                G.box("kick_plate", _size(side, 0.86, 0.002, 0.25), _pt(side, face, along, 0.135, 0.046), steel, r=0.0, check=False)
                G.box("vision_panel", _size(side, 0.12, 0.004, 0.62), _pt(side, face, along + 0.25, 1.45, 0.046), glass, r=0.0, check=False)
                G.box("lever", _size(side, 0.13, 0.05, 0.02), _pt(side, face, along - 0.33, 1.02, 0.07), steel, check=False)
                G.box("lever_rose", _size(side, 0.06, 0.012, 0.06), _pt(side, face, along - 0.37, 1.02, 0.052), steel, check=False)
                title = notices[0][0] if notices else "STAFF ONLY"
                G.quad("door_sign", _pt(side, face, along, 1.62, 0.0465), nax, 0.25, 0.08,
                       L.decal("door_sign", sign_img(title.split(" - ")[0][:22], 250, 80, (40, 44, 48), (240, 240, 236))), check=False)
                if top >= 2.6:
                    G.box("exit_sign", _size(side, 0.32, 0.06, 0.20), _pt(side, face, along, 2.42, 0.03),
                          L.plain("exit_body", _lin(_hex("#e8e8e4")), 0.4), check=False)
                    G.quad("exit_face", _pt(side, face, along, 2.42, 0.0605), nax, 0.30, 0.18,
                           L.decal("exit_face", sign_img("EXIT", 300, 180, (245, 245, 240), (200, 20, 20)),
                                   emissive=((1.0, 0.95, 0.95), 120.0)), check=False)
                if G.fits(_size(side, 0.07, 0.012, 0.115), _pt(side, face, along + 0.62, 1.22, 0.006)):
                    G.box("switch", _size(side, 0.07, 0.012, 0.115), _pt(side, face, along + 0.62, 1.22, 0.006),
                          L.plain("switch_plate", _lin(_hex("#ecebe6")), 0.35))
                placed["door"] = side
                break
        # receptacles: one per ~1.8 m of wall, at 0.45 m (or 1.1 m over a bench / shelf), the first free spot of each
        # segment; conduit up to the tray / under the wall's top
        n = max(1, int((hi - lo) // 1.8))
        ctop = min(top - 0.40, 2.8)
        for i in range(n):
            seg0 = lo + i * (hi - lo) / n
            cands = [(seg0 + (k + 0.5) * (hi - lo) / n / 6, z) for z in (0.45, 1.10) for k in (2, 3, 1, 4, 0, 5)]
            for a, z in cands:
                if G.box("recept_box", _size(side, 0.11, 0.055, 0.11), _pt(side, face, a, z, 0.0275), galv) is None:
                    continue
                G.quad("recept_plate", _pt(side, face, a, z, 0.0555), nax, 0.10, 0.10, plate, check=False)
                ch = ctop - (z + 0.055)
                if ch > 0.4 and G.fits(_size(side, 0.022, 0.022, ch), _pt(side, face, a, (z + 0.055 + ctop) / 2, 0.013)):
                    G.box("conduit", _size(side, 0.022, 0.022, ch), _pt(side, face, a, (z + 0.055 + ctop) / 2, 0.013), galv, r=0.008)
                placed["receptacles"] += 1
                break
        if ceiling and top >= ceiling - 0.05:
            if G.box("cable_tray", _size(side, hi - lo - 0.4, 0.30, 0.06), _pt(side, face, (lo + hi) / 2, top - 0.40, 0.17), galv,
                     r=0.002) is not None:
                for c in range(3):
                    G.box("tray_cable", _size(side, hi - lo - 0.5, 0.012, 0.012), _pt(side, face, (lo + hi) / 2, top - 0.36, 0.08 + 0.05 * c),
                          black if c != 1 else L.plain("cable_blue", _lin(_hex("#1f4f8a")), 0.5), r=0.005, check=False)
                placed["trays"] += 1
        # vinyl cove base along the wall where nothing stands against it (sites with a wall finish)
        if site.get("wall") and w["z0"] <= 0.05:
            k = int((hi - lo) // 0.6)
            for i in range(k):
                a = lo + (i + 0.5) * (hi - lo) / k
                G.box("cove", _size(side, (hi - lo) / k + 0.002, 0.008, 0.10), _pt(side, face, a, 0.052, 0.004), cove)
        # the fire extinguisher, its sign above
        for f in (0.8, 0.2, 0.6, 0.9, 0.1, 0.7, 0.3, 0.5):
            a = lo + f * (hi - lo)
            if top >= 2.0 and G.fits((0.24, 0.24, 1.0), _pt(side, face, a, 1.35, 0.10)) and \
                    G.cyl("extinguisher", 0.068, 0.40, _pt(side, face, a, 1.02, 0.095), red) is not None:
                G.boxes.append(G._aabb((0.24, 0.24, 1.0), _pt(side, face, a, 1.35, 0.10)))
                G.sphere("ext_shoulder", 0.068, _pt(side, face, a, 1.22, 0.095), red, scale=(1.0, 1.0, 0.45))
                G.cyl("ext_neck", 0.02, 0.05, _pt(side, face, a, 1.265, 0.095), steel, check=False)
                G.box("ext_valve", _size(side, 0.05, 0.035, 0.04), _pt(side, face, a, 1.30, 0.095), black, check=False)
                G.box("ext_lever", _size(side, 0.12, 0.022, 0.012), _pt(side, face, a + 0.03, 1.335, 0.095), black, check=False)
                G.box("ext_handle", _size(side, 0.11, 0.022, 0.012), _pt(side, face, a + 0.025, 1.315, 0.095), black, check=False)
                G.cyl("ext_hose", 0.008, 0.30, _pt(side, face, a - 0.075, 1.12, 0.11), black, check=False)
                G.quad("ext_label", _pt(side, face, a, 1.0, 0.095 + 0.0685), nax, 0.08, 0.12,
                       L.decal("ext_label", label_img(["ABC  DRY CHEMICAL", "5 LB  UL RATED", "INSPECT MONTHLY"], 80, 120, seed=11,
                                                      barcode=False)), check=False)
                G.box("ext_bracket", _size(side, 0.05, 0.03, 0.18), _pt(side, face, a, 1.18, 0.015), black, check=False)
                G.quad("ext_sign", _pt(side, face, a, 1.75, 0.003), nax, 0.20, 0.25, ext_sign, check=False)
                G.boxes.append(G._aabb((0.25, 0.25, 0.3), _pt(side, face, a, 1.75, 0.0)))
                placed["extinguishers"] += 1
                break
        # the notice board with the site's notices
        if k_not < 2 and notices and top >= 1.8:
            for f in (0.38, 0.62, 0.15, 0.85, 0.5, 0.25, 0.75):
                a = lo + f * (hi - lo)
                if G.box("notice_board", _size(side, 0.90, 0.02, 0.60), _pt(side, face, a, 1.45, 0.01), cork) is None:
                    continue
                for j, (title, lines) in enumerate(notices[:2]):
                    img = notice_img(title, lines, band=((30, 60, 120) if j == 0 else (150, 40, 30)))
                    G.quad("notice", _pt(side, face, a - 0.2 + 0.4 * j, 1.45 + (0.02 if j else -0.01), 0.0205), nax, 0.21, 0.297,
                           L.decal(f"notice_{j}", img), check=False)
                    placed["notices"] += 1
                k_not += 1
                break
    G.ignore = set()
    return placed


def _receptacle():
    from PIL import Image, ImageDraw

    S = 4
    W = 100 * S
    im = Image.new("RGB", (W, W), (232, 230, 222))
    d = ImageDraw.Draw(im)
    for cy in (30, 70):
        d.rounded_rectangle([32 * S, (cy - 14) * S, 68 * S, (cy + 14) * S], radius=5 * S, fill=(222, 220, 210),
                            outline=(190, 188, 178), width=S)
        for dx in (-7, 7):
            d.rectangle([(50 + dx) * S - S, (cy - 9) * S, (50 + dx) * S + S, (cy + 2) * S], fill=(30, 29, 27))
        d.ellipse([47 * S, (cy + 4) * S, 53 * S, (cy + 10) * S], fill=(30, 29, 27))
    return im
