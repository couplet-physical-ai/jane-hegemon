"""Shared materials-lab parts for the L13 suite (lot L1, jh-l13-suite-c1; families.md section 5.1): Orb builders for a
kit-built box furnace (side-hinged door, barrel bolt, hearth pocket, loading shelf), a cooling rack, a probe stand with
rigid probes, holed specimens, setters, bins / trays and a tag rail. Every apparatus is plain rigid boxes and plain
jointed bodies (tasks.kit.articulated joins them at build); nothing here is a lab equipment asset.

Pure Python (no lab tree): every builder returns a dict with
- "static": [box, ...]   boxes in the STAGE frame (metres; z up; +x forward from the bench; +y the left arm's side),
                         to be written into one static part (`orb_static_part`);
- "parts": {name: geom}  dynamic bodies, each in its own frame (origin = the body's geometric centre unless said),
                         written with `tasks.kit.tooluse.orb_part(name, geom)`; "at" = where the layout puts it;
- "articulated": [...]   task.json `articulated` entries (revolute / prismatic, damping, affordances, note);
- "info": {...}          the numbers a task's routine_cfg / gt_cfg needs (regions, mouths, closed poses, goals).

Interface for other lots (L2 reads this; ask on research/L13/tasks/BOARD.md before changing a signature):

    furnace(front_x, center_y, *, deck_z, width, height, depth, hinge="right", hearth_h, pocket=..., bolt=True)
    cooling_rack(center, *, deck_z, size, top_h, stops="back+ends")
    probe_stand(cells_xy, *, deck_z, cell, depth)          probe(name, *, sec, length, hub_color)
    holed_specimen(name, *, size, density, holes=[{"dy", "dx", "depth", "ring"}], clearance, chamfer, band_rgb)
    setter(name, *, size, density)      tray(center, *, deck_z, inner, wall_h, wall_t)      tag_rail(center, ...)

Honest physics (common brief): no heat transfer (temperature, program and cool-down are the chain judge's state model,
tasks/kit/chainjudge.py); drilling is a PROXY (holes are pre-made); a thermocouple is a PROXY (a rigid square ceramic
insulator body with a coloured hub; the lead cable is drawn only, never simulated). Stops are collision geometry; no
joint limits, no clamps, no workspace bounds anywhere (D103).
"""
from __future__ import annotations

import math

from .tooluse import ABS, AL, STEEL, WOOD, _box, mass_props   # noqa: F401

IFB = 800.0          # insulating firebrick class (kg/m3), the light end of the storage / refractory range
ALUMINA = 3900.0     # dense alumina ceramic
FIBREBOARD = 300.0
CARCASS = "#3d4247"  # furnace carcass (hammer-finish steel)
LINING = "#d9cfb8"   # IFB lining (cream)
HEARTH = "#c9b79a"
RING = {"red": "#b8322a", "yellow": "#e0b322", "blue": "#2f5fa8", "green": "#3a8a4a", "white": "#f2f2ee"}


def _r(v, n=5):
    return [round(float(x), n) for x in v]


# ------------------------------------------------------------------------------------------------ the box furnace
def furnace(front_x: float, center_y: float, *, deck_z: float, width: float = 0.20, height: float = 0.17,
            depth: float = 0.20, wall: float = 0.012, hinge: str = "right", hearth_h: float = 0.014,
            pocket: dict | None = None, door_t: float = 0.015, handle_proud: float = 0.072, bolt: bool = True,
            bolt_throw: float = 0.03, door_damping: float = 0.4, bolt_damping: float = 15.0,
            sill_h: float = 0.0, lintel: bool = True, bolt_z: float = 0.094, bolt_len: float = 0.07, bolt_knob=(0.026, 0.014), handle_from_hinge: float | None = None,
            bolt_gap: float = 0.002,
            prefix: str = "furnace") -> dict:
    """A bench box furnace built from kit parts: a steel carcass lined with IFB (static), its chamber open at the front
    (x = front_x), a hearth plate `hearth_h` above the deck with a pocket (two side guides + the back wall as the stop,
    so a part pushed in along +x comes to rest at a known place), a side-hinged door (a dynamic leaf on one revolute
    joint at the `hinge` side, handle bar `handle_proud` in front of the leaf) and a barrel bolt (a dynamic rod on a
    prismatic joint along y on the free-edge jamb: drawn toward the door = engaged, a stop at the free end).

    `sill_h`: the door's bottom edge stands this far above the deck (a static sill strip fills the front below it at
    the hearth's level), so low fixtures in front of the furnace (a loading shelf, cells, trays up to sill_h - 4 mm
    tall) stay clear of the door's swing.
    The roof is left off the chamber (the pole camera must see the hearth: a named stand-in; the carcass top is a rim).
    Returns the dict of the module doc; info: chamber box, hearth top z, pocket region and centre, door axis / closed
    handle / leaf geometry, bolt knob and engaged / free coordinates."""
    s = -1.0 if hinge == "right" else 1.0          # the hinge's side in y (right = -y)
    hy = center_y + s * width / 2                 # hinge line y
    fy = center_y - s * width / 2                 # free edge y
    z0 = deck_z
    hz = z0 + hearth_h                            # hearth top
    ztop = z0 + height
    back_x = front_x + depth
    st = []
    # carcass: bottom (= hearth slab), two sides, back, a top rim (front lintel + back + sides; no roof: see above)
    st.append(_box([depth, width + 2 * wall, hearth_h], [front_x + depth / 2, center_y, z0 + hearth_h / 2], HEARTH,
                   cm=f"{prefix} hearth slab"))
    for sy in (-1, 1):
        st.append(_box([depth, wall, height], [front_x + depth / 2, center_y + sy * (width / 2 + wall / 2), z0 + height / 2],
                       CARCASS, cm=f"{prefix} side wall"))
    st.append(_box([wall, width + 2 * wall, height], [back_x + wall / 2, center_y, z0 + height / 2], CARCASS,
                   cm=f"{prefix} back wall"))
    if lintel:   # (off: the pole camera's oblique view of the hearth is not cut by it)
        st.append(_box([0.03, width + 2 * wall, 0.02], [front_x + 0.015, center_y, ztop - 0.01], CARCASS,
                       cm=f"{prefix} lintel"))
    # lining looks (inside faces), a control panel on the free side's outer wall, a name plate
    for sy in (-1, 1):
        st.append(_box([depth - 0.01, 0.002, height - hearth_h - 0.02],
                       [front_x + depth / 2, center_y + sy * (width / 2 - 0.001), hz + (height - hearth_h - 0.02) / 2],
                       LINING, collide=False, cm=""))
    st.append(_box([0.002, width - 0.004, height - hearth_h - 0.02], [back_x - 0.001, center_y,
                   hz + (height - hearth_h - 0.02) / 2], LINING, collide=False, cm="lining"))
    st.append(_box([0.06, 0.003, 0.05], [front_x + 0.05, center_y - s * (width / 2 + wall + 0.0015), z0 + height * 0.65],
                   "#1b1d1f", collide=False, cm="controller fascia (looks)"))
    st.append(_box([0.012, 0.0008, 0.008], [front_x + 0.05, center_y - s * (width / 2 + wall + 0.0032), z0 + height * 0.72],
                   "#d23b2a", collide=False, cm="controller display (looks)"))
    # pocket: two guides on the hearth, the back wall is the stop
    pk = dict(pocket or {})
    p_w = float(pk.get("width", 0.115))           # between the guides (y)
    p_g = float(pk.get("guide", (0.008, 0.012)) [0]) if isinstance(pk.get("guide"), (list, tuple)) else 0.008
    g_h = float(pk.get("guide_h", 0.012))           # keep it below a tool head's bottom (support + clear_m)
    p_x0 = front_x + float(pk.get("from", 0.02))
    p_x1 = back_x
    for sy in (-1, 1):
        st.append(_box([p_x1 - p_x0, p_g, g_h], [(p_x0 + p_x1) / 2, center_y + sy * (p_w / 2 + p_g / 2), hz + g_h / 2],
                       "#a8977a", cm="hearth pocket guide"))
        # chamfer on the guide's front end (a 45 degree lead-in as a short angled box)
        st.append({**_box([0.012, p_g, g_h], [p_x0 - 0.004, center_y + sy * (p_w / 2 + p_g / 2 + 0.004), hz + g_h / 2],
                          "#a8977a", cm="pocket lead-in"), "rpy_deg": [0, 0, -sy * 45.0]})
    # door leaf (dynamic): frame with the origin at the leaf's centre; the leaf spans the opening + the jambs
    dw = width + 2 * wall
    dh = height - 0.002 - sill_h
    if sill_h > 0:
        st.append(_box([0.016, dw, hearth_h], [front_x - 0.008, center_y, z0 + hearth_h / 2], CARCASS,
                       cm=f"{prefix} door sill (front, at the hearth's level; the door's bottom edge clears it)"))
    leaf = [_box([door_t, dw, dh], [0, 0, 0], CARCASS, STEEL * 0.12, cm="door leaf (steel skin, IFB core)"),
            # the plug sits in the opening when shut: 2 mm clear of each side wall (dw - 0.02 = width + 4 mm put the shut
            # door 2 mm inside both walls at boot and stopped it at ~1 deg: the heat-treat chain's offline geometry check, Dec 2)
            _box([0.003, min(dw - 0.02, width - 0.004), dh - 0.02], [door_t / 2 + 0.0015, 0, 0], LINING, IFB * 0.2,
                 cm="door lining plug")]
    hx = -(door_t / 2 + handle_proud)             # handle bar's x in the leaf frame (toward the robot)
    bar_l = 0.10
    # the bar's centre along the leaf: `handle_from_hinge` from the hinge edge (default: near the free edge, 24 mm
    # clear of the engaged bolt rod)
    bar_y = (-s * (dw / 2 - 0.05 - bar_l / 2) if handle_from_hinge is None
             else s * (dw / 2 - float(handle_from_hinge)))
    leaf.append(_box([0.014, bar_l, 0.014], [hx + 0.007, bar_y, 0.004], "#c8ccd0", STEEL * 0.3, cm="handle bar (chrome)"))
    for k in (-1, 1):
        leaf.append(_box([handle_proud - door_t / 2 + 0.006, 0.010, 0.008],
                         [(hx + 0.014 - door_t / 2) / 2, bar_y + k * (bar_l / 2 - 0.005), 0.001], "#c8ccd0", STEEL * 0.3,
                         cm="handle post (low: under the bar's top)"))
    door_geom = {"boxes": leaf}
    door_geom.update(mass_props(leaf))
    door_at = [front_x - door_t / 2 - 0.001, center_y, z0 + sill_h + 0.001 + dh / 2]
    # the hinge axis on the leaf's FRONT face at its hinge-side edge (the leaf's back clears the carcass as it turns)
    axis_pt = [door_at[0] - door_t / 2, center_y + s * dw / 2, door_at[2]]
    handle_closed = [door_at[0] + hx, center_y + bar_y, door_at[2] + 0.004]
    parts = {f"{prefix}_door": {**door_geom, "at": _r(door_at)}}
    arts = [{"id": f"{prefix}_door", "body": f"{prefix}_door", "joint": "hinge", "type": "revolute",
             "anchor": _r(axis_pt), "dir": [0.0, 0.0, -s], "damping": door_damping,
             "affordances": {"handle": _r(handle_closed)},
             "note": "furnace door on two pin hinges: damping = the hinges' drag as a viscous term (estimate); closed "
                     "stop = the leaf's back on the carcass front edges; it swings free open (nothing stops it short "
                     "of the carcass side); no catch, detent, spring or joint limit"}]
    info = {"front_x": front_x, "center_y": center_y, "back_x": back_x, "hearth_z": hz, "height": height,
            "chamber": {"center": _r([front_x + depth / 2, center_y, hz + (height - hearth_h) / 2]),
                        "half": _r([depth / 2, width / 2, (height - hearth_h) / 2])},
            "pocket": {"x0": p_x0, "x1": p_x1, "width": p_w, "guide_h": g_h},
            "door": {"axis_pt": _r(axis_pt), "axis": [0.0, 0.0, -s], "closed_handle": _r(handle_closed),
                     "width": dw, "height": dh, "thick": door_t, "bottom_z": z0 + sill_h + 0.001, "leaf_dir": [0.0, -s, 0.0],
                     "outer": [-1.0, 0.0], "at": _r(door_at)}}
    if bolt:
        # barrel bolt on the free side, in front of the leaf: a rod along y that, drawn toward the hinge side by
        # `bolt_throw`, lies in front of the leaf's free edge (the leaf cannot swing open past it: collision only);
        # free, its end is 4 mm clear of the leaf's edge. A knob stands toward the robot on the rod's outer end.
        rod_l, rod_s = float(bolt_len), 0.012
        bz = z0 + float(bolt_z)                           # rod height above the deck (reach band)
        # just in front of the leaf, `bolt_gap` clear of its front face when shut. The leaf's free-edge front corner comes
        # toward the rod line by width x sin(angle) when the leaf is not fully home, so the gap sets the largest leaf
        # angle at which the rod can still be drawn (2 mm: 0.6 deg on a 194 mm leaf; make it match the task's shut band)
        bx = door_at[0] - door_t / 2 - float(bolt_gap) - rod_s / 2
        edge = center_y - s * dw / 2                       # the leaf's free edge (y)
        cy_free = edge - s * (0.004 + rod_l / 2)           # rod centre, free
        knob_l, knob_h = float(bolt_knob[0]), float(bolt_knob[1])   # the knob stands up out of the rod (the pole
        rod = [_box([rod_s, rod_l, rod_s], [0, 0, 0], "#9aa0a6", STEEL, cm="bolt rod"),   # camera's top band sees it)
               _box([knob_l, 0.012, knob_h], [-(rod_s / 2 + knob_l / 2) + 0.006, -s * (rod_l / 2 - 0.006),
                                              knob_h / 2 - rod_s / 2], "#2b2d30", STEEL * 0.4, cm="bolt knob (black)")]
        rg = {"boxes": rod}
        rg.update(mass_props(rod))
        far = cy_free - s * (rod_l / 2)                    # the rod's outer end (away from the door), free
        # the free stop: a low block at the rod's outer end (no guide straps: the prismatic joint holds the rod on its
        # line; nothing near the knob stands as high, so the pole camera's top band sees the knob alone)
        st.append(_box([0.020, 0.006, rod_s + 0.004], [bx, far - s * 0.004, bz], "#8a8f94", cm="bolt free stop"))
        st.append(_box([0.006, 0.030, rod_s + 0.004], [bx + rod_s / 2 + 0.004, far + s * 0.012, bz], "#8a8f94",
                       cm="bolt back plate (on the carcass side's front)"))
        free_at = [bx, cy_free, bz]
        knob_free = [bx - rod_s / 2 - knob_l / 2 + 0.006, cy_free - s * (rod_l / 2 - 0.006), bz + knob_h - rod_s / 2]
        engage_dir = [0.0, s, 0.0]
        parts[f"{prefix}_bolt"] = {**rg, "at": _r(free_at)}
        arts.append({"id": f"{prefix}_bolt", "body": f"{prefix}_bolt", "joint": "throw", "type": "prismatic",
                     "anchor": _r(free_at), "dir": engage_dir, "damping": bolt_damping,
                     "affordances": {"knob": _r(knob_free)},
                     "note": "barrel bolt: damping = the barrel's drag as a viscous term (estimate); free stop = the "
                             "rod's end on the stop block; engaged = the rod in front of the door leaf's free edge "
                             "(it stops the leaf opening by collision only); no spring, detent or joint limit"})
        info["bolt"] = {"free_at": _r(free_at), "knob_free": _r(knob_free), "dir": engage_dir, "throw": bolt_throw,
                        "knob": [knob_l, 0.012, knob_h],
                        "rod": [rod_s, rod_l, rod_s]}
    return {"static": st, "parts": parts, "articulated": arts, "info": info}


# ------------------------------------------------------------------------------------------------ rack / shelf
def cooling_rack(center, *, deck_z: float, size=(0.10, 0.13), top_h: float = 0.014, bars: int = 5,
                 bar_w: float = 0.008, stops: str = "back+ends", stop_h: float = 0.012, open_side: str = "+x",
                 bridge_to: float | None = None, solid: bool = False, name: str = "cooling rack") -> dict:
    """A cooling rack (and loading shelf): `bars` steel bars along x on two cross rails, top `top_h` above the deck
    (level with a furnace hearth), with stops as collision boxes: `ends` = two end rails across y (they locate a part
    along y), `back` = a stop rail on the side away from `open_side` (a part raked onto the rack comes to rest on it).
    The part sits on the bars; the gaps between bars are where hot air would go (looks; no heat transfer).
    `bridge_to` (x): a flat loading plate at the bars' top level from the rack's open side to that x (into a furnace's
    mouth), so a part pushed off the rack slides on without a gap."""
    cx, cy = float(center[0]), float(center[1])
    sx, sy = float(size[0]), float(size[1])
    z = deck_z + top_h
    st = []
    for k in (-1, 1):
        st.append(_box([sx, 0.010, top_h - 0.004], [cx, cy + k * (sy / 2 - 0.005), deck_z + (top_h - 0.004) / 2],
                       "#6b7075", cm=f"{name} cross rail"))
    if solid:
        st.append(_box([sx, sy, top_h - 0.0005], [cx, cy, deck_z + (top_h - 0.0005) / 2], "#5b6167",
                       cm=f"{name} top plate"))
    for i in range(bars):
        y = cy - sy / 2 + bar_w / 2 + i * (sy - bar_w) / max(1, bars - 1)
        st.append(_box([sx, bar_w, 0.004], [cx, y, z - 0.002], "#9aa0a6", collide=not solid, cm=f"{name} bar"))
    if "ends" in stops:
        for k in (-1, 1):
            st.append(_box([sx, 0.006, stop_h], [cx, cy + k * (sy / 2 + 0.003), z + stop_h / 2], "#6b7075",
                           cm=f"{name} end stop"))
    sgn = 1.0 if open_side == "+x" else -1.0
    if "back" in stops:
        st.append(_box([0.006, sy + 0.012, stop_h], [cx - sgn * (sx / 2 + 0.003), cy, z + stop_h / 2], "#6b7075",
                       cm=f"{name} back stop"))
    if bridge_to is not None:
        x0 = cx + sgn * sx / 2
        x1 = float(bridge_to)
        st.append(_box([abs(x1 - x0), sy, top_h], [(x0 + x1) / 2, cy, deck_z + top_h / 2], "#9aa0a6",
                       cm=f"{name} loading plate (bridge to the hearth)"))
    info = {"top_z": z, "center": [cx, cy], "size": [sx, sy], "inner_back_x": cx - sgn * sx / 2,
            "region": {"center": _r([cx, cy, z]), "half": _r([sx / 2, sy / 2, 0.03])}}
    return {"static": st, "parts": {}, "articulated": [], "info": info}


# ------------------------------------------------------------------------------------------------ probes and stand
def probe(name: str, *, sec: float = 0.020, length: float = 0.037, hub_h: float = 0.010, hub_color: str = RING["red"],
          density: float = ALUMINA * 0.4, tip_ch: float = 0.0) -> dict:
    """A rigid thermocouple probe PROXY: a square ceramic insulator body (`sec` square, `length` long, z = its axis,
    origin at its centre) with a coloured hub band on its top `hub_h` (the cold end the hand may hold) and a drawn lead
    stub (looks). Square so it seats in a pre-made square bore at the kit pin-in-jig's validated clearance."""
    if tip_ch > 0:
        # a 45 degree chamfered tip (`tip_ch` deep, the ground end of a ceramic insulator): the sheath stops tip_ch over the
        # foot; a core box (sec - 2 tip_ch square) and four 45 degree slabs (length sec - 2 tip_ch: mitred corners) fill
        # the tip; every slab lies inside the bevel planes (as tasks.kit.insertion.socket_boxes' chamfer slab, mirrored)
        z0 = -length / 2
        b = [_box([sec, sec, length - hub_h - tip_ch], [0, 0, (z0 + tip_ch + length / 2 - hub_h) / 2], "#ece6d8", density,
                  cm="ceramic insulator sheath"),
             _box([sec - 2 * tip_ch, sec - 2 * tip_ch, tip_ch], [0, 0, z0 + tip_ch / 2], "#ece6d8", density,
                  cm="ceramic insulator tip")]
        t = tip_ch / math.sqrt(2)
        Ls = tip_ch * math.sqrt(2)
        e = sec - 2 * tip_ch
        for k in (-1, 1):
            # the bevel segment from (k (sec/2 - ch), z0) to (k sec/2, z0 + ch); into the material: (-k, +1) / sqrt 2
            u = k * (sec / 2 - tip_ch / 2) - k * t / 2 / math.sqrt(2)
            z = z0 + tip_ch / 2 + t / 2 / math.sqrt(2)
            b.append({**_box([Ls, e, t], [u, 0, z], "#ece6d8", density, cm="ceramic insulator tip"), "rpy_deg": [0.0, -k * 45.0, 0.0]})
            b.append({**_box([e, Ls, t], [0, u, z], "#ece6d8", density, cm="ceramic insulator tip"), "rpy_deg": [k * 45.0, 0.0, 0.0]})
        b += [_box([sec, sec, hub_h], [0, 0, length / 2 - hub_h / 2], hub_color, density, cm="probe hub (cold end)")]
    else:
        b = [_box([sec, sec, length - hub_h], [0, 0, -hub_h / 2], "#ece6d8", density, cm="ceramic insulator sheath"),
             _box([sec, sec, hub_h], [0, 0, length / 2 - hub_h / 2], hub_color, density, cm="probe hub (cold end)")]
    b += [
          _box([0.004, 0.004, 0.003], [0, 0, length / 2 + 0.0015], "#c8a640", collide=False, cm="lead stub (drawn only)")]
    g = {"boxes": b, "sec": sec, "length": length, "hub_h": hub_h}
    g.update(mass_props(b))
    return g


def probe_stand(cells_xy, *, deck_z: float, cell: float = 0.0225, depth: float = 0.012, wall: float = 0.010,
                colors=None, name: str = "probe stand") -> dict:
    """A probe stand: a block with square cells (`cell` inner, `depth` deep, `wall` walls), one per probe, at the
    stage xy in `cells_xy`; each cell has a colour dot (the probe's ring colour) on its front. Static."""
    st = []
    for i, (x, y) in enumerate(cells_xy):
        x, y = float(x), float(y)
        o = cell / 2 + wall / 2
        st.append(_box([cell + 2 * wall, cell + 2 * wall, 0.004], [x, y, deck_z + 0.002], "#2b2d30", cm=f"{name} base"))
        for dx, dy, sx, sy in ((o, 0, wall, cell + 2 * wall), (-o, 0, wall, cell + 2 * wall),
                               (0, o, cell, wall), (0, -o, cell, wall)):
            st.append(_box([sx, sy, depth], [x + dx, y + dy, deck_z + 0.004 + depth / 2], "#3a3f44", cm=f"{name} wall"))
        if colors:
            st.append(_box([0.0008, 0.010, 0.006], [x - cell / 2 - wall - 0.0004, y, deck_z + 0.004 + depth * 0.6],
                           RING.get(colors[i], colors[i]), collide=False, cm="cell colour dot"))
    info = {"cells": [[float(x), float(y)] for x, y in cells_xy], "floor_z": deck_z + 0.004, "cell": cell,
            "depth": depth}
    return {"static": st, "parts": {}, "articulated": [], "info": info}


# ------------------------------------------------------------------------------------------------ specimens
def holed_specimen(name: str, *, size=(0.06, 0.11, 0.045), density: float = IFB, holes=(), clearance: float = 0.0005,
                   sec: float = 0.020, chamfer: float = 0.003, band_rgb: str | None = "#2f5fa8", band_end: int = 1,
                   color: str = "#e8dcc0", lead_in: bool = False) -> dict:
    """A rectangular test piece (x, y, z sizes; origin at its centre) with pre-made square bores in its top face (a
    PROXY for drilled holes: no material removal), each `sec + 2*clearance` square, `depth` deep, with a `chamfer`
    lead-in and a coloured depth ring (looks) at its mouth. holes: [{"dx", "dy", "depth", "ring"}]. The body is the
    exact solid as boxes (a bottom slab under the deepest bore, then strips around the bores). A colour band on one
    end face (`band_end` +1 = +y end) marks the end. Returns geom + info (bore mouths in the part frame)."""
    sx, sy, sz = (float(v) for v in size)
    if lead_in:
        return _holed_lead_in(name, (sx, sy, sz), density, holes, clearance, sec, chamfer, band_rgb, band_end, color)
    b = []
    bw = sec + 2 * clearance
    hs = sorted(holes, key=lambda h: float(h["dy"]))
    dmax = max([float(h["depth"]) for h in hs] or [0.0])
    zb = sz - dmax                       # bottom slab thickness under the deepest bore
    b.append(_box([sx, sy, zb], [0, 0, -sz / 2 + zb / 2], color, density, cm="specimen body"))
    # upper layer from zb to sz, split along y at the bore bands
    ytop = -sy / 2
    edges = []
    for h in hs:
        edges.append((float(h["dy"]) - bw / 2, float(h["dy"]) + bw / 2, h))
    cur = -sy / 2
    up = sz - zb
    zc = -sz / 2 + zb + up / 2
    for y0, y1, h in edges:
        if y0 - cur > 1e-6:
            b.append(_box([sx, y0 - cur, up], [0, (cur + y0) / 2, zc], color, density, cm="specimen body"))
        d = float(h["depth"])
        floor = up - d                   # material under this bore above the slab
        if floor > 1e-6:
            b.append(_box([bw, bw, floor], [float(h.get("dx", 0.0)), (y0 + y1) / 2, -sz / 2 + zb + floor / 2], color,
                          density, cm="specimen body"))
        dx = float(h.get("dx", 0.0))
        xl, xr = -sx / 2, sx / 2
        if dx - bw / 2 - xl > 1e-6:
            w = dx - bw / 2 - xl
            b.append(_box([w, bw, up], [xl + w / 2, (y0 + y1) / 2, zc], color, density, cm="specimen body"))
        if xr - (dx + bw / 2) > 1e-6:
            w = xr - (dx + bw / 2)
            b.append(_box([w, bw, up], [xr - w / 2, (y0 + y1) / 2, zc], color, density, cm="specimen body"))
        # depth ring (looks) and a chamfer suggestion (looks: the collision lead-in is the clearance + the hub's square)
        rc = RING.get(h.get("ring", "white"), h.get("ring", "#f2f2ee"))
        for k in (-1, 1):
            b.append(_box([bw + 2 * chamfer, chamfer, 0.0006], [dx, (y0 + y1) / 2 + k * (bw / 2 + chamfer / 2), sz / 2 + 0.0003],
                          rc, collide=False, cm="depth ring" if k < 0 else ""))
            b.append(_box([chamfer, bw, 0.0006], [dx + k * (bw / 2 + chamfer / 2), (y0 + y1) / 2, sz / 2 + 0.0003],
                          rc, collide=False, cm=""))
        cur = y1
    if sy / 2 - cur > 1e-6:
        b.append(_box([sx, sy / 2 - cur, up], [0, (cur + sy / 2) / 2, zc], color, density, cm="specimen body"))
    if band_rgb:
        b.append(_box([sx + 0.0006, 0.012, sz + 0.0006], [0, band_end * (sy / 2 - 0.006), 0], band_rgb, collide=False,
                      cm="end marking band"))
    g = {"boxes": b, "size": [sx, sy, sz],
         "mouths": [{"dx": float(h.get("dx", 0.0)), "dy": float(h["dy"]), "z": sz / 2, "depth": float(h["depth"]),
                     "ring": h.get("ring")} for h in hs],
         "bore": bw}
    g.update(mass_props(b))
    return g


def _holed_lead_in(name, size, density, holes, clearance, sec, chamfer, band_rgb, band_end, color) -> dict:
    """holed_specimen(lead_in=True): every bore is the kit's validated socket (tasks.kit.insertion.socket_boxes: walls,
    a 45 degree collision lead-in `chamfer` deep, the base under it), the sockets side by side along y (one row, dx = 0,
    equal depths), filler boxes for the rest of the body. Needs numpy (the insertion module)."""
    from .insertion import fit_of, socket_boxes   # noqa: PLC0415
    sx, sy, sz = size
    hs = sorted(holes, key=lambda h: float(h["dy"]))
    d = float(hs[0]["depth"])
    if any(abs(float(h["depth"]) - d) > 1e-9 or abs(float(h.get("dx", 0.0))) > 1e-9 for h in hs):
        raise ValueError("lead_in: one row of equal-depth bores at dx = 0")
    bw = sec + 2 * clearance
    pitch = min([float(b2["dy"]) - float(b1["dy"]) for b1, b2 in zip(hs, hs[1:])] or [sx])
    wall = min((pitch - bw) / 2, (sx - bw) / 2)
    if wall < chamfer + 0.001:
        raise ValueError(f"lead_in: bores too close for a {chamfer * 1000:.0f} mm lead-in (wall {wall * 1000:.1f} mm)")
    base = sz - d
    f = fit_of({"name": "bore", "part": [sec, sec, d + 0.01], "clearance": clearance, "depth": d, "chamfer": chamfer,
                "wall": wall, "base": base, "symmetry_deg": 90.0})
    b = []
    top = sz / 2
    for h in hs:
        for bx in socket_boxes(f):
            x, y, z = bx["at"]
            bb = _box(bx["size"], [x, float(h["dy"]) + y, top + z], color, density, cm="specimen bore " + bx["role"])
            if any(abs(v) > 1e-9 for v in bx["rpy_deg"]):
                bb["rpy_deg"] = [float(v) for v in bx["rpy_deg"]]
            b.append(bb)
        rc = RING.get(h.get("ring", "white"), h.get("ring", "#f2f2ee"))
        o = bw / 2 + chamfer + 0.0015
        for k in (-1, 1):
            b.append(_box([2 * o, 0.002, 0.0006], [0, float(h["dy"]) + k * (o - 0.001), top + 0.0003], rc, collide=False,
                          cm="depth ring"))
            b.append(_box([0.002, 2 * o, 0.0006], [k * (o - 0.001), float(h["dy"]), top + 0.0003], rc, collide=False,
                          cm=""))
    so = bw / 2 + wall                       # a socket's outer half width
    y0, y1 = float(hs[0]["dy"]) - so, float(hs[-1]["dy"]) + so
    if sx / 2 - so > 1e-6:                   # the long sides beside the socket row
        for k in (-1, 1):
            w = sx / 2 - so
            b.append(_box([w, y1 - y0, sz], [k * (so + w / 2), (y0 + y1) / 2, 0], color, density, cm="specimen body"))
    if y0 + sy / 2 > 1e-6:
        b.append(_box([sx, y0 + sy / 2, sz], [0, (-sy / 2 + y0) / 2, 0], color, density, cm="specimen body"))
    if sy / 2 - y1 > 1e-6:
        b.append(_box([sx, sy / 2 - y1, sz], [0, (y1 + sy / 2) / 2, 0], color, density, cm="specimen body"))
    if band_rgb:
        b.append(_box([sx + 0.0006, 0.012, sz + 0.0006], [0, band_end * (sy / 2 - 0.006), 0], band_rgb, collide=False,
                      cm="end marking band"))
    g = {"boxes": b, "size": [sx, sy, sz],
         "mouths": [{"dx": 0.0, "dy": float(h["dy"]), "z": sz / 2, "depth": d, "ring": h.get("ring")} for h in hs],
         "bore": bw, "lead_in": {"chamfer": chamfer, "wall": wall, "base": base}}
    g.update(mass_props(b))
    return g


def setter(name: str, *, size=(0.08, 0.08, 0.012), density: float = 2300.0, color: str = "#d8d2c4") -> dict:
    """A kiln setter tile (flat refractory plate a specimen stands on): one box, >= 10 mm thick (no thin stacked part)."""
    b = [_box(size, [0, 0, 0], color, density, cm="setter tile")]
    g = {"boxes": b, "size": [float(v) for v in size]}
    g.update(mass_props(b))
    return g


def tray(center, *, deck_z: float, inner=(0.10, 0.12), wall_h: float = 0.025, wall_t: float = 0.005,
         color: str = "#5b6167", label_rgb: str | None = None, name: str = "tray") -> dict:
    """A shallow static tray / bin (floor + four walls) with an optional label strip on its front wall (looks)."""
    cx, cy = float(center[0]), float(center[1])
    ix, iy = float(inner[0]), float(inner[1])
    st = [_box([ix + 2 * wall_t, iy + 2 * wall_t, 0.004], [cx, cy, deck_z + 0.002], color, cm=f"{name} floor")]
    for k in (-1, 1):
        st.append(_box([ix + 2 * wall_t, wall_t, wall_h], [cx, cy + k * (iy / 2 + wall_t / 2), deck_z + wall_h / 2], color,
                       cm=f"{name} wall"))
        st.append(_box([wall_t, iy, wall_h], [cx + k * (ix / 2 + wall_t / 2), cy, deck_z + wall_h / 2], color,
                       cm=f"{name} wall"))
    if label_rgb:
        st.append(_box([0.0008, iy * 0.6, wall_h * 0.6], [cx - ix / 2 - wall_t - 0.0004, cy, deck_z + wall_h * 0.5],
                       label_rgb, collide=False, cm=f"{name} label"))
    info = {"floor_z": deck_z + 0.004, "region": {"center": _r([cx, cy, deck_z + 0.004 + 0.03]),
                                                  "half": _r([ix / 2, iy / 2, 0.035])}}
    return {"static": st, "parts": {}, "articulated": [], "info": info}


def tag_rail(center, *, deck_z: float, length: float = 0.12, slot: float = 0.004, h: float = 0.03,
             name: str = "tag rail") -> dict:
    """A tag rail: two upright strips with a `slot` gap between them (a rigid tag >= 10 mm thick does not fit: tags
    for it are 3-4 mm PROXY plates; L2 decides). Static."""
    cx, cy = float(center[0]), float(center[1])
    st = []
    for k in (-1, 1):
        st.append(_box([0.006, length, h], [cx + k * (slot / 2 + 0.003), cy, deck_z + h / 2], "#8a8f94", cm=f"{name} strip"))
    info = {"slot_center": _r([cx, cy, deck_z + h]), "slot": slot, "length": length}
    return {"static": st, "parts": {}, "articulated": [], "info": info}


# ------------------------------------------------------------------------------------------------ Orb text
def orb_static_part(name: str, boxes: list[dict], *, mu=(0.55, 0.45), restitution: float = 0.05, comment: str = "") -> str:
    """One static Orb part of stage-frame boxes (instance it at [0, 0, 0] with body = "static")."""
    out = [f"# {comment}" if comment else f"# {name}", f'part "{name}" {{',
           f"  mu_static = {mu[0]}  mu_dynamic = {mu[1]}  restitution = {restitution}"]
    for b in boxes:
        s, a = b["size"], b["at"]
        rpy = b.get("rpy_deg")
        rp = f" rpy = [{rpy[0]:.1f}, {rpy[1]:.1f}, {rpy[2]:.1f}] deg" if rpy else ""
        out.append(f'  visual "box" {{ size = [{s[0]:.4f}, {s[1]:.4f}, {s[2]:.4f}] m at = [{a[0]:.4f}, {a[1]:.4f}, '
                   f'{a[2]:.4f}] m{rp} color = "{b["color"]}" }}' + (f"   # {b['cm']}" if b.get("cm") else ""))
        if b.get("collide", True):
            out.append(f'  collision "box" {{ size = [{s[0]:.4f}, {s[1]:.4f}, {s[2]:.4f}] m at = [{a[0]:.4f}, '
                       f'{a[1]:.4f}, {a[2]:.4f}] m{rp} }}')
    out.append("}")
    return "\n".join(out) + "\n"


def orb_part(name: str, g: dict, *, mu=(0.6, 0.5), restitution: float = 0.05, comment: str = "") -> str:
    """The Orb `part` text of a dynamic body (tasks.kit.tooluse.orb_part's format) with per-box `rpy_deg` (a socket's
    lead-in boxes are turned 45 degrees)."""
    I = g["inertia"]
    c = g["com"]
    out = [f"# {comment}" if comment else f"# {name}", f'part "{name}" {{',
           f"  mass = {g['mass']:.4f} kg  com = [{c[0]:.5f}, {c[1]:.5f}, {c[2]:.5f}] m  inertia = [{I[0]:.7f}, {I[1]:.7f}, "
           f"{I[2]:.7f}, {I[3]:.7f}, {I[4]:.7f}, {I[5]:.7f}] kg*m2",
           f"  mu_static = {mu[0]}  mu_dynamic = {mu[1]}  restitution = {restitution}"]
    for b in g["boxes"]:
        sz, a = b["size"], b["at"]
        rpy = b.get("rpy_deg")
        rp = f" rpy = [{rpy[0]:.3f}, {rpy[1]:.3f}, {rpy[2]:.3f}] deg" if rpy else ""
        geo = f"size = [{sz[0]:.5f}, {sz[1]:.5f}, {sz[2]:.5f}] m at = [{a[0]:.5f}, {a[1]:.5f}, {a[2]:.5f}] m{rp}"
        out.append(f'  visual "box" {{ {geo} color = "{b["color"]}" }}' + (f"   # {b['cm']}" if b.get("cm") else ""))
        if b.get("collide", True):
            out.append(f'  collision "box" {{ {geo} }}')
    out.append("}")
    return "\n".join(out) + "\n"


def merge(*builds: dict) -> dict:
    """Merge builder outputs (statics concatenated, parts / articulated joined, infos kept per builder in order)."""
    out = {"static": [], "parts": {}, "articulated": [], "info": []}
    for b in builds:
        out["static"] += b.get("static") or []
        out["parts"].update(b.get("parts") or {})
        out["articulated"] += b.get("articulated") or []
        out["info"].append(b.get("info") or {})
    return out


def hinge_handle(info: dict, angle_deg: float) -> list[float]:
    """Where a furnace door's handle is at `angle_deg` open (stage frame): the closed handle turned about the axis."""
    d = info["door"]
    ax, ay = d["axis_pt"][0], d["axis_pt"][1]
    hx, hy = d["closed_handle"][0] - ax, d["closed_handle"][1] - ay
    a = math.radians(angle_deg) * d["axis"][2]
    return _r([ax + hx * math.cos(a) - hy * math.sin(a), ay + hx * math.sin(a) + hy * math.cos(a), d["closed_handle"][2]])


def guide_plate(name: str = "guide_plate", *, host=(0.06, 0.11), hole_dy=(-0.036, 0.0, 0.036), sec: float = 0.020,
                clr: float = 0.0015, skirt_clr: float = 0.0015, thick: float = 0.010, straight: float = 0.002,
                lead_x: float = 0.008, lead_y: float = 0.005, skirt_h: float = 0.010, skirt_t: float = 0.003,
                skirt_flare_deg: float = 25.0, density: float = 2300.0, color: str = "#d8d2c4") -> dict:
    """A probe-seating guide plate (a drilled ceramic jig laid on a holed specimen's top for blind thermocouple bores;
    the heat-treat chain card's approved S5 aid): a `thick` slab with one square through-hole per bore (`sec + 2*clr` wide over
    the bottom `straight`, then a funnel `lead_x` (x sides) / `lead_y` (y sides, limited by the bore pitch) wide over
    the rest of the thickness), and a skirt round the specimen's top (`skirt_clr` clear each side, flared outward
    `skirt_flare_deg` so a plate set down a few mm off slides onto it). Origin: the slab's centre; the slab's bottom
    rests on the specimen's top. Rigid boxes only (rotated boxes for the slopes); >= 10 mm thick slab."""
    hx, hy = host[0] / 2 + skirt_clr + skirt_t, host[1] / 2 + skirt_clr + skirt_t   # outer half sizes
    b = []
    zb, zt = -thick / 2, thick / 2
    ho = sec / 2 + clr                     # the straight section's half opening
    zs = zb + straight                     # the funnel starts here
    fh = zt - zs                           # funnel height
    # bottom layer (the straight section): strips round the three square holes
    def strips(z0, z1, half_x, half_y, cm):
        hs = sorted(float(v) for v in hole_dy)
        h = z1 - z0
        zc = (z0 + z1) / 2
        y = -hy
        for dy in hs:
            if dy - half_y - y > 1e-6:
                b.append(_box([2 * hx, dy - half_y - y, h], [0, (y + dy - half_y) / 2, zc], color, density, cm=cm))
            w = hx - half_x
            for k in (-1, 1):
                b.append(_box([w, 2 * half_y, h], [k * (half_x + w / 2), dy, zc], color, density, cm=cm))
            y = dy + half_y
        if hy - y > 1e-6:
            b.append(_box([2 * hx, hy - y, h], [0, (y + hy) / 2, zc], color, density, cm=cm))
    strips(zb, zs, ho, ho, "guide plate body")
    strips(zs, zt, ho + lead_x, ho + lead_y, "guide plate body")
    # funnel slopes: one rotated box per side, its inner face from the straight opening's edge up to the funnel's rim
    t = 0.004
    for dy in hole_dy:
        for k in (-1, 1):
            # x sides (slope in x-z), lead_x over fh
            ang = math.atan2(fh, lead_x)
            L = math.hypot(lead_x, fh)
            mx, mz = k * (ho + lead_x / 2), zs + fh / 2
            nx, nz = k * math.sin(ang), -math.cos(ang)     # into the material (outward, down)
            b.append({**_box([t, 2 * ho, L], [mx + nx * t / 2, dy, mz + nz * t / 2], color, density, cm="guide plate funnel"),
                      "rpy_deg": [0.0, k * math.degrees(math.pi / 2 - ang), 0.0]})
            # y sides (slope in y-z), lead_y over fh
            ang = math.atan2(fh, lead_y)
            L = math.hypot(lead_y, fh)
            my = dy + k * (ho + lead_y / 2)
            ny, nz = k * math.sin(ang), -math.cos(ang)
            b.append({**_box([2 * ho, t, L], [0.0, my + ny * t / 2, mz + nz * t / 2], color, density, cm="guide plate funnel"),
                      "rpy_deg": [-k * math.degrees(math.pi / 2 - ang), 0.0, 0.0]})
    # skirt: four walls under the slab's rim, each tilted outward at its bottom (a flared lead-in onto the specimen)
    fl = math.radians(skirt_flare_deg)
    off = skirt_h / 2 * math.tan(fl)
    for k in (-1, 1):
        b.append({**_box([skirt_t, 2 * hy, skirt_h / math.cos(fl)], [k * (hx - skirt_t / 2 + off), 0.0, zb - skirt_h / 2],
                         color, density, cm="guide plate skirt"), "rpy_deg": [0.0, -k * skirt_flare_deg, 0.0]})
        b.append({**_box([2 * hx, skirt_t, skirt_h / math.cos(fl)], [0.0, k * (hy - skirt_t / 2 + off), zb - skirt_h / 2],
                         color, density, cm="guide plate skirt"), "rpy_deg": [k * skirt_flare_deg, 0.0, 0.0]})
    g = {"boxes": b, "size": [2 * hx, 2 * hy, thick + skirt_h],
         "holes": [{"dx": 0.0, "dy": float(v), "top_z": zt, "open": 2 * ho} for v in hole_dy],
         "skirt": {"h": skirt_h, "inner": [host[0] + 2 * skirt_clr, host[1] + 2 * skirt_clr]}}
    g.update(mass_props(b))
    return g
