"""Precise lab handling for the task kit (D99 family 8: vials into a rack at about 1 mm clearance).

- `rack_orb(...)` (authoring): the Orb `part` text of a vial rack: a base plate and a grid of square cells whose inner
  size is the vial's diameter + 2 x clearance, the walls topped by 45-degree ridges (square bars turned 45 degrees about
  their length, diagonal = the wall): the chamfered lead-in a moulded block has, so a vial up to (pitch - diameter) / 2
  off a cell's centre is guided in by contact, never by a script. A 4 mm wall gave +-3 mm of capture: the pole camera's
  oblique view puts a 20 mm vial's centre 2.5-3.5 mm off (T981 v1: every vial landed on a ridge and fell); 10 mm walls
  (32 mm pitch) give +-6 mm. Every wall and ridge is a collider (boxes: exact, no mesh approximation). `rack_cells(...)` gives the cell
  centres in the same frame (the place `spots`, the gt `slots`).
- gt kind `in_slot` (tasks.kit.gt dispatches here): the object seated in one of `slots` ([x, y] stage frame): its
  origin within `tol_xy` of a slot's centre, its origin `height/2` above `floor_z` within `tol_z`, its +Z within
  `max_tilt_deg` of up:

      {"name": "vial_seated", "kind": "in_slot", "object": "vial", "slots": [[x, y], ...], "floor_z": 0.792,
       "height": 0.06, "tol_xy": 0.003, "tol_z": 0.003, "max_tilt_deg": 6}

- The teacher is the kit's PickPlace with `place.spots` = the cells in order (the first free one), `hm_res` 0.002, a
  grasp on the top 6 mm (`grip_depth`: the fingers stay above racked neighbours' tops) and a release target 4 mm into
  the cell (`drop_clear` = depth - 4 mm; the descent's 20 mm contact tail may take it further down).
Not built yet (honest list): weighing on the balance (lab_autonomy.balance is the lab's own P2 routine on a lab-equip
balance with its behaviour model; a kit wrapper for a task stage needs that asset in the setting and its tare/read
protocol), dosing (particles, step 3), caps and septa. No limits anywhere.
"""
from __future__ import annotations

import math


def rack_cells(center, rows: int, cols: int, pitch: float, yaw_deg: float = 0.0) -> list[list[float]]:
    """Cell centres (stage x, y), row by row from the robot's side (rows along x, columns along y, +y first)."""
    cx, cy = float(center[0]), float(center[1])
    th = math.radians(yaw_deg)
    ct, st = math.cos(th), math.sin(th)
    out = []
    for r in range(rows):
        for k in range(cols):
            lx, ly = (r - (rows - 1) / 2) * pitch, ((cols - 1) / 2 - k) * pitch
            out.append([round(cx + ct * lx - st * ly, 5), round(cy + st * lx + ct * ly, 5)])
    return out


def rack_orb(name: str, center, floor_z: float, rows: int, cols: int, inner: float, wall: float, depth: float,
             color: str = "#f2f1ec", base: float = 0.004, ridge: bool = True, comment: str = "") -> str:
    """Orb part text of a cell rack (absolute stage coordinates; instance it at [0, 0, 0], body = "static").
    floor_z: the cells' floor (the base plate's top); the plate sits below it."""
    cx, cy = float(center[0]), float(center[1])
    pitch = inner + wall
    X = rows * pitch + wall
    Y = cols * pitch + wall
    zb = floor_z - base / 2
    zw = floor_z + depth / 2
    L = []
    box = lambda s, a, col=color, coll=True, rpy=None: (   # noqa: E731
        L.append(f'  visual "box" {{ size = [{s[0]:.5f}, {s[1]:.5f}, {s[2]:.5f}] m at = [{a[0]:.5f}, {a[1]:.5f}, {a[2]:.5f}] m'
                 + (f" rpy = [{rpy[0]}, {rpy[1]}, {rpy[2]}] deg" if rpy else "") + f' color = "{col}" }}')
        or (coll and L.append(f'  collision "box" {{ size = [{s[0]:.5f}, {s[1]:.5f}, {s[2]:.5f}] m at = [{a[0]:.5f}, {a[1]:.5f}, {a[2]:.5f}] m'
                              + (f" rpy = [{rpy[0]}, {rpy[1]}, {rpy[2]}] deg" if rpy else "") + " }")))
    box([X, Y, base], [cx, cy, zb])
    rs = wall / math.sqrt(2.0)   # a square bar turned 45 deg: its diagonal = the wall's thickness
    for r in range(rows + 1):    # walls across x (along y)
        x = cx + (r - rows / 2) * pitch
        box([wall, Y, depth], [x, cy, zw])
        if ridge:
            box([rs, Y, rs], [x, cy, floor_z + depth], rpy=(0, 45, 0))
    for k in range(cols + 1):    # walls across y (along x)
        y = cy + (k - cols / 2) * pitch
        box([X, wall, depth], [cx, y, zw])
        if ridge:
            box([X, rs, rs], [cx, y, floor_z + depth], rpy=(45, 0, 0))
    head = f"# {comment}\n" if comment else ""
    return head + f'part "{name}" {{\n  mu_static = 0.35  mu_dynamic = 0.3  restitution = 0.05\n' + "\n".join(L) + "\n}\n"


def in_slot_ok(T, c: dict) -> bool:
    import numpy as np   # noqa: PLC0415 - box side (the referee)
    T = np.asarray(T, float)
    p = T[:3, 3]
    zc = float(c["floor_z"]) + float(c["height"]) / 2
    if abs(p[2] - zc) > float(c.get("tol_z", 0.003)):
        return False
    if T[2, 2] < math.cos(math.radians(float(c.get("max_tilt_deg", 6)))):
        return False
    tol = float(c.get("tol_xy", 0.003))
    return any(math.hypot(p[0] - s[0], p[1] - s[1]) <= tol for s in c["slots"])
