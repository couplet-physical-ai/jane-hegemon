"""Materials-lab measuring and disposition parts for the L13 suite (lot L2, jh-l13-suite-l2; families.md F01, F02,
F06, F10, F28, F29, F30-A and chain 2). Authoring builders (Orb `part` text, pure Python) plus the pure judge
helpers the tier-A tasks need. Furnaces, shelves, racks, probe stands and setters are lot L1's
`tasks/kit/matlab_parts.py` (read-only here); the chain referee is lot L0's `tasks/kit/chainjudge.py`.

What is here:
- `cube(...)`: a dense refractory test cube (50 mm class; 2.3-3.0 g/cm3 -> 0.29-0.38 kg) as boxes with mass props,
  optionally CHIPPED (one top corner missing: a real notch in the collision boxes, a fresh pale fracture face in the
  visuals, so the pole camera sees it) and with a job tag patch on its top face (the colour the work order names).
  An oversize cube is just a larger `side` (2-3 mm over nominal: it cannot seat in the GO slot).
- `gonogo_gauge_orb(...)`: a GO / NO-GO slot gauge block (C134-style dimensional check, families.md F02; replaces
  calipers in tier A): a square GO pocket of inner = nominal + `clear` (total clearance) with the kit rack's
  45-degree chamfer ridges (+-6 mm capture with 10 mm walls, tasks.kit.labhandle), and beside it a NO-GO pocket of
  inner = nominal - `nogo_under` that no in-tolerance cube enters. Every wall is a box collider. `gauge_pockets()`
  gives the pockets' centres and floors (the gt `slots`).
- `tray_orb(...)`: an open tray or bin (reject tray, FAIL / PASS / RETEST bins, debris bin): floor + four walls,
  with a printed label card on the front wall (looks only). `tray_region()` = its gt `in_region`.
- `tag(...)` / `tag_rail_orb(...)`: a rigid plastic tag (the proxy for a printed label or a marker's writing,
  families.md F06) and a rail of chamfered tag slots (the tag dispenser is the same rail with the tags standing in
  it at the start). `rail_slots()` = the slot centres (the gt `in_slot` slots, the routine's `spots`).
- `jack_strip_orb(...)`: a logger's jack strip (fitted pockets for rigid connector plugs, F10; the lead cable is
  drawn only, never simulated) and `plug(...)`.
- Judge helpers (pure): `fits(side, inner, margin)` = the gauge truth; `seated_ok(pose7, pocket)` = a body seated in
  a pocket; `dwell(trace, obj, pocket, min_s)` = the first time a body has stayed seated >= min_s on a 0.2 s trace;
  `chain2_truth(specimens, nominal, clear)` = per cube its disposition (staged / reject / fail / fired) and its rack
  and tag assignment; `tag_record_ok(...)` = a tier-A record (value tag in the record slot) against the truth.

Honest physics (families.md 0 / common brief): measuring is a FIT, not a reading (the go / no-go slot is a real
gauge class); a chip is geometry present from the start (no fracture); tags and plugs are rigid; nothing here
heats, clamps, limits or stops anything (D103: no limits anywhere).
"""
from __future__ import annotations

import math
import re

from .tooluse import _box, mass_props

DENSE_REFRACTORY = 2600.0      # kg/m3 (alumina-silicate dense brick class, 2.3-3.0; reference data)
ABS = 1050.0
FRESH = "#d9d2c3"              # a fresh fracture face of a fired refractory (pale, slightly warm)


# ------------------------------------------------------------------------------------------------ specimens
def cube(*, side: float = 0.050, density: float = DENSE_REFRACTORY, chip: float = 0.0, color: str = "#b9a48a",
         tag_rgb: str | None = None, tag_number: int | None = None, mark_face: bool = True) -> dict:
    """A test cube in its own frame (origin at its geometric centre, z up). chip > 0: the top corner at (+x, +y) is
    missing, a `chip`-sized cube (8-15 mm reads clearly in the pole camera). Collision = 1 box (whole) or 3 boxes
    (chipped: lower slab, the upper slab without the corner strip, the strip without the corner), all >= 10 mm.
    tag_rgb: the job tag patch on the top face (a printed adhesive tag: looks only); tag_number: tick marks."""
    s, h = float(side), float(side) / 2
    c = float(chip)
    if c < 0 or c >= s / 2:
        raise ValueError(f"chip {c} outside [0, side/2)")
    if c and c < 0.008:
        raise ValueError("a chip under 8 mm is not visible to the pole camera (and makes a < 10 mm collider)")
    b = []
    if not c:
        b.append(_box([s, s, s], [0, 0, 0], color, density, cm="dense refractory cube"))
    else:
        b.append(_box([s, s, s - c], [0, 0, -c / 2], color, density, cm="cube body below the chip"))
        b.append(_box([s - c, s, c], [-c / 2, 0, h - c / 2], color, density, cm="top slab (x side of the chip)"))
        b.append(_box([c, s - c, c], [h - c / 2, -c / 2, h - c / 2], color, density, cm="top strip beside the chip"))
        # the notch's fresh fracture faces (looks only, flush with the notch walls)
        b.append(_box([0.0006, c, c], [h - c - 0.0003 + 0.0006, h - c / 2, h - c / 2], FRESH, collide=False, cm="fracture face"))
        b.append(_box([c, 0.0006, c], [h - c / 2, h - c - 0.0003 + 0.0006, h - c / 2], FRESH, collide=False, cm=""))
        b.append(_box([c, c, 0.0006], [h - c / 2, h - c / 2, h - c - 0.0003 + 0.0006], FRESH, collide=False, cm=""))
    if tag_rgb:
        tw = min(0.026, s - 2 * c - 0.01) if c else 0.026
        b.append(_box([tw, tw * 0.62, 0.0006], [-0.004 if c else 0.0, -0.004 if c else 0.0, h + 0.0003], tag_rgb,
                      collide=False, cm="job tag"))
        for k in range(int(tag_number or 0)):
            b.append(_box([0.0025, 0.008, 0.0004], [-0.012 + 0.005 * k, -0.004, h + 0.0008], "#151515", collide=False,
                          cm="tag number" if k == 0 else ""))
    if mark_face:   # the cast face's scribe (a short line on the -x face: a real specimen's orientation mark)
        b.append(_box([0.0005, 0.018, 0.0025], [-h - 0.00025, 0, -h + 0.008], "#3a3632", collide=False, cm="scribe"))
    g = {"boxes": b, "side": s, "chip": c, "tag_rgb": tag_rgb}
    g.update(mass_props(b))
    return g


# ------------------------------------------------------------------------------------------------ Orb helpers
def _fmt(v) -> str:
    return f"[{v[0]:.5f}, {v[1]:.5f}, {v[2]:.5f}]"


class _Part:
    def __init__(self):
        self.L: list[str] = []

    def box(self, size, at, color, coll=True, rpy=None, cm=""):
        r = f" rpy = [{rpy[0]}, {rpy[1]}, {rpy[2]}] deg" if rpy else ""
        g = f"size = {_fmt(size)} m at = {_fmt(at)} m{r}"
        self.L.append(f'  visual "box" {{ {g} color = "{color}" }}' + (f"   # {cm}" if cm else ""))
        if coll:
            self.L.append(f'  collision "box" {{ {g} }}')

    def text(self, name: str, comment: str = "", mu=(0.45, 0.4)) -> str:
        head = f"# {comment}\n" if comment else ""
        return (head + f'part "{name}" {{\n  mu_static = {mu[0]}  mu_dynamic = {mu[1]}  restitution = 0.05\n'
                + "\n".join(self.L) + "\n}\n")


def _rot(cx, cy, yaw_deg, lx, ly):
    t = math.radians(yaw_deg)
    return cx + math.cos(t) * lx - math.sin(t) * ly, cy + math.sin(t) * lx + math.cos(t) * ly


def _pocket(P: _Part, cx, cy, floor_z, inner, wall, depth, color, ridge=True):
    """Four walls (+ ridges) round a square pocket of side `inner` centred at (cx, cy), axis-aligned."""
    o = inner / 2 + wall / 2
    L = inner + 2 * wall
    rs = wall / math.sqrt(2.0)
    zw = floor_z + depth / 2
    for sx in (-1, 1):   # walls across x (along y)
        P.box([wall, L, depth], [cx + sx * o, cy, zw], color)
        if ridge:
            P.box([rs, L, rs], [cx + sx * o, cy, floor_z + depth], color, rpy=(0, 45, 0))
    for sy in (-1, 1):   # walls across y (along x), between the x walls
        P.box([inner, wall, depth], [cx, cy + sy * o, zw], color)
        if ridge:
            P.box([inner, rs, rs], [cx, cy + sy * o, floor_z + depth], color, rpy=(45, 0, 0))


def gauge_pockets(center, *, nominal: float = 0.050, clear: float = 0.0025, nogo_under: float = 0.004,
                  wall: float = 0.010, gap: float = 0.020, floor_z: float, nogo: bool = True) -> dict:
    """The gauge's pockets (stage frame; the block's long axis along y, GO pocket at +y): {"go": {center, floor_z,
    inner}, "nogo": {...} | None}. center = the block's centre."""
    cx, cy = float(center[0]), float(center[1])
    gi = nominal + clear
    ni = nominal - nogo_under
    if not nogo:
        return {"go": {"center": [round(cx, 5), round(cy, 5)], "floor_z": floor_z, "inner": gi}, "nogo": None}
    span = gi + ni + 4 * wall + gap
    y_go = cy + span / 2 - (gi / 2 + wall)
    y_ng = cy - span / 2 + (ni / 2 + wall)
    return {"go": {"center": [round(cx, 5), round(y_go, 5)], "floor_z": floor_z, "inner": gi},
            "nogo": {"center": [round(cx, 5), round(y_ng, 5)], "floor_z": floor_z, "inner": ni}}


def gonogo_gauge_orb(name: str, center, floor_z: float, *, nominal: float = 0.050, clear: float = 0.0025,
                     nogo_under: float = 0.004, depth: float = 0.015, wall: float = 0.010, gap: float = 0.020,
                     base: float = 0.012, color: str = "#8c939a", nogo: bool = True, comment: str = "") -> str:
    """Orb part of a go / no-go slot gauge block (absolute stage coordinates; instance at [0, 0, 0], static).
    floor_z: the pockets' floor (the base plate's top; the plate's underside = the support). The GO pocket's label
    is a green band, the NO-GO pocket's a red band (looks only). Depth 15 mm keeps a 50 mm cube's top 35 mm proud
    of the walls (the fingers grip above the ridges)."""
    pk = gauge_pockets(center, nominal=nominal, clear=clear, nogo_under=nogo_under, wall=wall, gap=gap,
                       floor_z=floor_z, nogo=nogo)
    P = _Part()
    cx, cy = float(center[0]), float(center[1])
    gi = pk["go"]["inner"]
    X = gi + 2 * wall
    if nogo:
        y0 = pk["nogo"]["center"][1] - pk["nogo"]["inner"] / 2 - wall
        y1 = pk["go"]["center"][1] + gi / 2 + wall
    else:
        y0, y1 = cy - X / 2, cy + X / 2
    P.box([X, y1 - y0, base], [cx, (y0 + y1) / 2, floor_z - base / 2], color, cm="gauge block base (ground steel)")
    _pocket(P, pk["go"]["center"][0], pk["go"]["center"][1], floor_z, gi, wall, depth, color)
    P.box([0.0006, gi * 0.8, 0.006], [cx - X / 2 - 0.0003, pk["go"]["center"][1], floor_z + depth * 0.5], "#2f8a3e",
          coll=False, cm="GO band")
    if nogo:
        ni = pk["nogo"]["inner"]
        _pocket(P, pk["nogo"]["center"][0], pk["nogo"]["center"][1], floor_z, ni, wall, depth, color)
        P.box([0.0006, ni * 0.8, 0.006], [cx - X / 2 - 0.0003, pk["nogo"]["center"][1], floor_z + depth * 0.5],
              "#b8322a", coll=False, cm="NO-GO band")
        # the web between the pockets (a solid block: nothing seats there)
        yw0 = pk["nogo"]["center"][1] + pk["nogo"]["inner"] / 2 + wall
        yw1 = pk["go"]["center"][1] - gi / 2 - wall
        if yw1 - yw0 > 0.001:
            P.box([X, yw1 - yw0, depth], [cx, (yw0 + yw1) / 2, floor_z + depth / 2], color, cm="web")
    return P.text(name, comment or f"{name}: go / no-go slot gauge (GO {gi * 1000:.1f} mm)", mu=(0.3, 0.25))


def tray_orb(name: str, center, floor_z: float, inner, *, wall_h: float = 0.030, wall_t: float = 0.010,
             base: float = 0.006, yaw_deg: float = 0.0, color: str = "#5b6167", label_rgb: str | None = None,
             comment: str = "") -> str:
    """Orb part of an open tray / bin (absolute coordinates; static). inner = [x, y] inside; floor_z = its floor top.
    Walls 10 mm (no thin stacked part), 30 mm high by default (a 50 mm cube stands 20 mm proud for the release).
    label_rgb: a printed card on the -x (robot-facing) wall (REJECT red, FAIL red, PASS green, RETEST amber)."""
    cx, cy = float(center[0]), float(center[1])
    ix, iy = float(inner[0]), float(inner[1])
    P = _Part()
    X, Y = ix + 2 * wall_t, iy + 2 * wall_t
    rpy = (0, 0, yaw_deg) if yaw_deg else None

    def at(lx, ly, z):
        x, y = _rot(cx, cy, yaw_deg, lx, ly)
        return [x, y, z]

    P.box([X, Y, base], at(0, 0, floor_z - base / 2), color, rpy=rpy, cm="tray floor")
    zw = floor_z + wall_h / 2
    for s in (-1, 1):
        P.box([wall_t, Y, wall_h], at(s * (ix / 2 + wall_t / 2), 0, zw), color, rpy=rpy)
        P.box([ix, wall_t, wall_h], at(0, s * (iy / 2 + wall_t / 2), zw), color, rpy=rpy)
    if label_rgb:
        P.box([0.0006, min(0.06, iy * 0.6), 0.016], at(-X / 2 - 0.0003, 0, floor_z + wall_h * 0.5), "#f2f1ec",
              coll=False, rpy=rpy, cm="label card")
        P.box([0.0004, min(0.05, iy * 0.5), 0.005], at(-X / 2 - 0.0007, 0, floor_z + wall_h * 0.5 + 0.002), label_rgb,
              coll=False, rpy=rpy, cm="label band")
    return P.text(name, comment or f"{name}: open tray {ix * 1000:.0f} x {iy * 1000:.0f} mm")


def tray_region(center, floor_z: float, inner, *, margin: float = 0.0, z_half: float = 0.04) -> dict:
    """The gt / routine region of a tray's inside (axis-aligned trays): an item's centre anywhere inside it."""
    return {"center": [float(center[0]), float(center[1]), round(floor_z + z_half, 5)],
            "half": [round(float(inner[0]) / 2 - margin, 5), round(float(inner[1]) / 2 - margin, 5), z_half],
            "surface_z": round(floor_z, 5)}


def tag(*, w: float = 0.030, t: float = 0.010, h: float = 0.045, rgb: str = "#f2c230", number: int = 0,
        body: str = "#f2f1ec") -> dict:
    """A rigid ABS tag standing on its edge (own frame, origin at the centre): a coloured top band (the job colour)
    and `number` tick marks on both broad faces (looks only). 10 mm thick (no part thinner than 10 mm), ~13 g."""
    b = [_box([w, t, h], [0, 0, 0], body, ABS, cm="tag (ABS)"),
         _box([w, t + 0.0008, 0.012], [0, 0, h / 2 - 0.006], rgb, collide=False, cm="colour band")]
    for k in range(int(number)):
        for s in (-1, 1):
            b.append(_box([0.003, 0.0004, 0.012], [-0.008 + 0.006 * k, s * (t / 2 + 0.0002), -0.004], "#151515",
                          collide=False, cm="number" if (k == 0 and s == 1) else ""))
    g = {"boxes": b, "size": [w, t, h], "rgb": rgb, "number": number}
    g.update(mass_props(b))
    return g


def _turn90(txt: str, cx: float, cy: float) -> str:
    """Turn an Orb part built at the origin by +90 deg about z and move it to (cx, cy): box sizes swap x / y, positions
    (x, y) -> (-y, x), and 45-degree ridge turns about x / y swap axes (a square bar's 45-degree turn is symmetric)."""
    def box(m):
        sx, sy, sz = (float(v) for v in m.group(1).split(","))
        ax, ay, az = (float(v) for v in m.group(2).split(","))
        rest = m.group(3)
        rest = re.sub(r"rpy = \[(\S+), (\S+), (\S+)\] deg", lambda r: f"rpy = [{r.group(2)}, {r.group(1)}, {r.group(3)}] deg", rest)
        return f"size = [{sy:.5f}, {sx:.5f}, {sz:.5f}] m at = [{cx - ay:.5f}, {cy + ax:.5f}, {az:.5f}] m{rest}"
    return re.sub(r"size = \[([^\]]+)\] m at = \[([^\]]+)\] m((?: rpy = \[[^\]]+\] deg)?)", box, txt)


def rail_slots(center, n: int, pitch: float, *, yaw_deg: float = 0.0) -> list[list[float]]:
    """Slot centres of a rail (n slots along the rail's local y, +y first), stage frame."""
    cx, cy = float(center[0]), float(center[1])
    out = []
    for k in range(n):
        ly = ((n - 1) / 2 - k) * pitch
        x, y = _rot(cx, cy, yaw_deg, 0.0, ly)
        out.append([round(x, 5), round(y, 5)])
    return out


def tag_rail_orb(name: str, center, floor_z: float, n: int, *, tag_w: float = 0.030, tag_t: float = 0.010,
                 clear: float = 0.0015, depth: float = 0.015, wall: float = 0.010, base: float = 0.008,
                 color: str = "#3d4247", comment: str = "", along: str = "y", clear_w: float | None = None) -> str:
    """Orb part of a tag rail: n chamfered slots in a row along y (each tag_t + 2 clear along x, tag_w + 2 clear along
    y), 10 mm walls with 45-degree ridges (+-5 mm capture). Absolute coordinates; static. The tag dispenser is the same
    rail (the tags stand in it at the start). along="x": the same rail turned 90 degrees (slots along x, slot 0 at -x = rail_slots(..., yaw_deg=90); a
    tag then stands with its broad faces toward +-y)."""
    if along == "x":
        t = tag_rail_orb(name, [0.0, 0.0], floor_z, n, tag_w=tag_w, tag_t=tag_t, clear=clear, depth=depth, wall=wall,
                         base=base, color=color, comment=comment, clear_w=clear_w)
        return _turn90(t, float(center[0]), float(center[1]))
    cw = clear if clear_w is None else clear_w   # clear_w: the play along the rail (the tag's width), clear: across it
    ix, iy = tag_t + 2 * clear, tag_w + 2 * cw
    pitch = iy + wall
    cx, cy = float(center[0]), float(center[1])
    P = _Part()
    X, Y = ix + 2 * wall, n * pitch + wall
    P.box([X, Y, base], [cx, cy, floor_z - base / 2], color, cm="rail base (anodised)")
    rs = wall / math.sqrt(2.0)
    zw = floor_z + depth / 2
    for s in (-1, 1):   # the two long walls (along y)
        P.box([wall, Y, depth], [cx + s * (ix / 2 + wall / 2), cy, zw], color)
        P.box([rs, Y, rs], [cx + s * (ix / 2 + wall / 2), cy, floor_z + depth], color, rpy=(0, 45, 0))
    for k in range(n + 1):   # the cross walls
        y = cy + (k - n / 2) * pitch
        P.box([ix, wall, depth], [cx, y, zw], color)
        P.box([ix, rs, rs], [cx, y, floor_z + depth], color, rpy=(45, 0, 0))
    for k, (sx, sy) in enumerate(rail_slots(center, n, pitch)):   # slot numbers on the robot-facing wall
        for j in range(k + 1):
            P.box([0.0004, 0.002, 0.006], [cx - X / 2 - 0.0002, sy - 0.004 * k / 2 + 0.004 * j, floor_z + depth * 0.5],
                  "#f2f1ec", coll=False, cm="slot number" if j == 0 else "")
    return P.text(name, comment or f"{name}: tag rail, {n} slots, pitch {pitch * 1000:.0f} mm")


def rail_pitch(tag_w: float = 0.030, clear: float = 0.0015, wall: float = 0.010) -> float:
    return tag_w + 2 * clear + wall


def plug(*, w: float = 0.020, t: float = 0.014, h: float = 0.040, rgb: str = "#d9a21b", number: int = 0) -> dict:
    """A rigid thermocouple connector plug (mini type-K body, enlarged to the kit's grasp scale; a named proxy): the
    lower 15 mm is the pin block that seats in a jack pocket, the top carries the channel colour."""
    return tag(w=w, t=t, h=h, rgb=rgb, number=number, body="#e8e4da")


def jack_strip_orb(name: str, center, floor_z: float, n: int, *, plug_w: float = 0.020, plug_t: float = 0.014,
                   clear: float = 0.0015, depth: float = 0.015, wall: float = 0.010, colors: list[str] | None = None,
                   comment: str = "", base: float = 0.008, clear_w: float | None = None) -> str:
    """A logger's jack strip: the tag rail's geometry sized for plugs, a colour dot per channel on its front wall.
    base: the strip's base under floor_z (a taller base = the strip on a riser)."""
    txt = tag_rail_orb(name, center, floor_z, n, tag_w=plug_w, tag_t=plug_t, clear=clear, depth=depth, wall=wall, base=base, clear_w=clear_w,
                       color="#26292d", comment=comment or f"{name}: logger jack strip, {n} channels (leads drawn only)")
    if colors:
        P = _Part()
        pitch = rail_pitch(plug_w, clear if clear_w is None else clear_w, wall)
        X = plug_t + 2 * clear + 2 * wall
        for (sx, sy), col in zip(rail_slots(center, n, pitch), colors):
            P.box([0.0006, 0.008, 0.008], [float(center[0]) - X / 2 - 0.0003, sy, floor_z + depth + 0.006], col,
                  coll=False, cm="channel colour")
        txt = txt.rstrip()[:-1] + "\n".join(P.L) + "\n}\n"
    return txt


# ------------------------------------------------------------------------------------------------ judge helpers (pure)
def fits(side: float, inner: float, margin: float = 0.0005) -> bool:
    """Gauge truth: a square body of `side` seats in a square pocket of `inner` (with `margin` of real play: rigid
    contact at zero play is not a seat)."""
    return float(side) + float(margin) <= float(inner)


def _quat_R(q):
    w, x, y, z = q
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]


def seated_ok(pose7, pocket: dict, height: float, *, tol_xy: float = 0.004, tol_z: float = 0.003,
              max_tilt_deg: float = 5.0) -> bool:
    """A body (origin at its centre; pose7 = [x, y, z, qw, qx, qy, qz], stage frame) seated in a pocket {center,
    floor_z}: centre within tol_xy of the pocket's, centre height = floor + height/2 within tol_z, tilt <= max."""
    x, y, z = (float(v) for v in pose7[:3])
    R = _quat_R([float(v) for v in pose7[3:7]])
    if R[2][2] < math.cos(math.radians(max_tilt_deg)):
        return False
    c = pocket["center"]
    if math.hypot(x - float(c[0]), y - float(c[1])) > tol_xy:
        return False
    return abs(z - (float(pocket["floor_z"]) + height / 2)) <= tol_z


def dwell(trace: list[dict], obj: str, pocket: dict, height: float, min_s: float = 1.0, after_t: float = 0.0,
          **tol) -> float | None:
    """The time (s) at which `obj` has stayed seated in `pocket` for >= min_s, on a family-9 trace ([{t, obj: {name:
    pose7}}]), counting only samples at or after after_t; None if never. The latch time is the END of the dwell."""
    run0 = None
    for snap in trace or []:
        t = float(snap.get("t", 0.0))
        if t < after_t:
            continue
        p = (snap.get("obj") or {}).get(obj)
        if p is not None and seated_ok(p, pocket, height, **tol):
            run0 = t if run0 is None else run0
            if t - run0 >= min_s - 1e-9:
                return t
        else:
            run0 = None
    return None


def chain2_truth(specimens: dict, *, go_inner: float, job_rgb: str, margin: float = 0.0005) -> dict:
    """Chain 2's truth from the package's specimens {name: {"side", "chip", "tag_rgb", "absent"?}}: per job cube its
    path: "reject" (chipped: R2), "fail" (does not fit the GO slot: R3-R5, never fired), "fire" (gauged, fired,
    racked, tagged). Decoys (another tag colour) are "decoy" (never moved). Fired cubes in name order take the
    hearth spots / rack cells / tag slots in order (the judge accepts any free one; the order is the teacher's)."""
    out = {"cubes": {}, "fired": [], "rejects": [], "fails": [], "decoys": []}
    for name in sorted(specimens):
        s = specimens[name]
        if s.get("absent"):
            continue
        if s.get("tag_rgb") != job_rgb:
            path = "decoy"
            out["decoys"].append(name)
        elif float(s.get("chip") or 0) > 0:
            path = "reject"
            out["rejects"].append(name)
        elif not fits(float(s["side"]), go_inner, margin):
            path = "fail"
            out["fails"].append(name)
        else:
            path = "fire"
            out["fired"].append(name)
        out["cubes"][name] = path
    return out


def tag_record_ok(record_slots: dict, truth: dict) -> dict:
    """A tier-A record (families.md F30-A): value tags sitting in record slots, {slot: tag_name | None} read from the
    world, against the truth {slot: tag_name}. Passes when every truth slot holds its tag and no other slot holds a
    tag that the truth puts elsewhere. Returns {ok, wrong: [slot...], missing: [slot...]}."""
    wrong, missing = [], []
    for slot, want in truth.items():
        got = record_slots.get(slot)
        if got is None:
            missing.append(slot)
        elif got != want:
            wrong.append(slot)
    placed = {v: k for k, v in truth.items()}
    for slot, got in record_slots.items():
        if got is not None and slot not in truth and got in placed:
            wrong.append(slot)
    return {"ok": not wrong and not missing, "wrong": sorted(wrong), "missing": sorted(missing)}


def which_slot(pose7, slots: list[list[float]], tol_xy: float = 0.006) -> int | None:
    """Index of the slot whose centre a body's centre is within tol_xy of, else None (the record reader)."""
    x, y = float(pose7[0]), float(pose7[1])
    best = None
    for i, s in enumerate(slots):
        d = math.hypot(x - float(s[0]), y - float(s[1]))
        if d <= tol_xy and (best is None or d < best[1]):
            best = (i, d)
    return None if best is None else best[0]


# ------------------------------------------------------------------------------------------------ teacher (box side)
def make_wait():
    """A chain stage that waits for a machine (the furnace program, a cool-down): the arms parked, `routine_cfg.wait`
    {"s": seconds of sim time, "say": caption}, in 1 s settles (real sim time, never skipped: idling costs its true
    time; families.md section 3). The work order states the longest program of the band, so the teacher waits it out;
    the judge decides from its own state model whether the run was valid. Nothing is stopped or limited."""
    from .routine import PickPlace   # noqa: PLC0415 - the lab tree (box side)

    class Wait(PickPlace):
        def run(self, ex) -> dict:
            self.ex = ex
            self.events = []
            self.next_action = None
            w = (self.rc.get("wait") or {})
            s = float(w.get("s", 30.0))
            self.park()
            self.caption(w.get("say") or "wait for the program to end")
            t = 0.0
            while t < s - 1e-9:
                d = min(1.0, s - t)
                ex.settle(d)
                t += d
            self.note("waited", s=round(t, 2))
            return {"success": True, "reason": "", "attempts": 1, "withheld_fired": list(self.withheld_fired)}

    return Wait


# ------------------------------------------------------------------------------------------------ referee by condition
def goals_for(meta: dict, condition: str | None) -> dict:
    """The task meta with gt_cfg.goals replaced by gt_cfg.goals_by_condition[condition] when that is given (a
    single-stage task whose truth differs by condition: in a go / no-go task's v:oversize the cube cannot seat and its
    place is the FAIL tray). The condition is the layout's truth (the cell's own), never the routine's claim. Pure."""
    gc = (meta or {}).get("gt_cfg") or {}
    alt = (gc.get("goals_by_condition") or {}).get(condition or "")
    if not alt:
        return meta
    return {**meta, "gt_cfg": {**gc, "goals": alt}}


def score_by_condition(bench, meta: dict, kit: dict | None = None, track: dict | None = None) -> dict:
    """task gt.py's `score`: lot L0's chainjudge on the goals of the cell's condition (goals_for)."""
    from .chainjudge import score   # noqa: PLC0415
    return score(bench, goals_for(meta, (kit or {}).get("condition")), kit, track)
