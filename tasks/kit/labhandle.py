"""Precise lab handling for the task kit (D99 family 8: vials into a rack at about 1 mm clearance).

- `rack_orb(...)` (authoring): the Orb `part` text of a vial rack: a base plate and a grid of square cells whose inner
  size is the vial's diameter + 2 x clearance, the walls topped by 45-degree ridges (square bars turned 45 degrees about
  their length, diagonal = the wall): the chamfered lead-in a moulded block has, so a vial up to (pitch - diameter) / 2
  off a cell's centre is guided in by contact, never by a script. A 4 mm wall gave +-3 mm of capture: the pole camera's
  oblique view puts a 20 mm vial's centre 2.5-3.5 mm off (a vial task, v1: every vial landed on a ridge and fell); 10 mm walls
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
- `PrecisePickPlace` (routine_cfg `precise`: {widen, max_shift_m}): before the grasp, a wrist-camera look straight down
  over the item (the pole camera's oblique view puts a 20 mm item's centre 2-4 mm off, which a +-4 mm lead-in or a
  +-3 mm centring cannot absorb); the grasp is then centred on what the wrist camera saw. It is the family's basic
  motion, so it runs in the mainline too (D99 step-1 addendum 2: never withhold the basic skill); `withheld: true` makes
  it a look-again branch instead. Multi-step tasks: each step keeps its own chosen cell (`use_step`); `verify_colour: true` checks a place
  for the step's item by its colour as well as its shape (sorting look-alikes); `cell: true` checks a rack cell by height (a tube in it
  stands taller than the ring of wall tops), for the leftover and the seat check;
  `recentre: {tol_m, max, gain}` re-places an item on a flat place (a balance pan) until the wrist camera sees it centred.
- `keyed_slot_orb(...)` (authoring): a holder with ONE chamfered slot for a ribbed cassette (a box with a full-height
  rib on one end face): the slot is the body + clearance with a notch for the rib at its +x end, so the cassette goes in
  one way round only (turned end for end, the rib meets the slot's end wall and it stands proud). `keyed_slot_center`
  gives the body's seated centre (the gt slot) and the perceived top-face centre (body + rib) the release aims at.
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


def keyed_slot_orb(name: str, center, floor_z: float, length: float, width: float, depth: float, key_len: float,
                   key_w: float, clear: float = 0.001, wall: float = 0.010, color: str = "#f2f1ec", base: float = 0.004,
                   ridge: bool = True, comment: str = "", key_clear: float | None = None,
                   key_clear_l: float | None = None, clear_l: float | None = None) -> str:
    """Orb part text of a one-slot keyed holder (absolute stage coordinates, slot along +x, the key notch at +x; instance
    at [0, 0, 0], body = "static"). center: the slot's body centre (where the cassette body's centre seats); floor_z: the
    slot's floor (the base plate's top). Every wall and ridge is a box collider; ridges as rack_orb (45-degree bars whose
    diagonal is the wall's thickness: a chamfered mouth)."""
    cx, cy = float(center[0]), float(center[1])
    Lc, Wc = length + 2 * (clear if clear_l is None else float(clear_l)), width + 2 * clear   # clear_l: play along the
    # slot (keep 2 x clear_l < key_len, or a cassette turned end for end fits)
    kc = clear if key_clear is None else float(key_clear)   # the notch's own clearance round the rib (keep the notch
    # narrower than the body, or a cassette turned end for end slides its body into it)
    nl, nw = key_len + (kc if key_clear_l is None else float(key_clear_l)), key_w + 2 * kc   # a longer notch: play along
    # the slot (a cassette turned end for end is still stopped: its body is wider than the notch)
    x0, x1 = -Lc / 2 - wall, Lc / 2 + nl + wall
    walls = [  # (x0, x1, y0, y1, along) local to the body centre
        (x0, x1, Wc / 2, Wc / 2 + wall, "x"), (x0, x1, -Wc / 2 - wall, -Wc / 2, "x"),
        (x0, -Lc / 2, -Wc / 2, Wc / 2, "y"), (Lc / 2 + nl, x1, -Wc / 2, Wc / 2, "y"),
        (Lc / 2, Lc / 2 + nl, nw / 2, Wc / 2, "x"), (Lc / 2, Lc / 2 + nl, -Wc / 2, -nw / 2, "x")]
    L = []

    def box(s, a, rpy=None):
        r = f" rpy = [{rpy[0]}, {rpy[1]}, {rpy[2]}] deg" if rpy else ""
        g = f'size = [{s[0]:.5f}, {s[1]:.5f}, {s[2]:.5f}] m at = [{a[0]:.5f}, {a[1]:.5f}, {a[2]:.5f}] m' + r
        L.append(f'  visual "box" {{ {g} color = "{color}" }}')
        L.append(f'  collision "box" {{ {g} }}')

    box([x1 - x0, Wc + 2 * wall, base], [cx + (x0 + x1) / 2, cy, floor_z - base / 2])
    for (a0, a1, b0, b1, along) in walls:
        sx, sy = a1 - a0, b1 - b0
        ax, ay = cx + (a0 + a1) / 2, cy + (b0 + b1) / 2
        box([sx, sy, depth], [ax, ay, floor_z + depth / 2])
        if ridge:
            if along == "x":
                rs = sy / math.sqrt(2.0)
                box([sx, rs, rs], [ax, ay, floor_z + depth], rpy=(45, 0, 0))
            else:
                rs = sx / math.sqrt(2.0)
                box([rs, sy, rs], [ax, ay, floor_z + depth], rpy=(0, 45, 0))
    head = f"# {comment}\n" if comment else ""
    return head + f'part "{name}" {{\n  mu_static = 0.35  mu_dynamic = 0.3  restitution = 0.05\n' + "\n".join(L) + "\n}\n"


def keyed_slot_center(center, key_len: float) -> tuple[list[float], list[float]]:
    """(the body's seated centre = the gt slot, the body + rib top face's centre = the release target), slot along +x."""
    cx, cy = float(center[0]), float(center[1])
    return [round(cx, 5), round(cy, 5)], [round(cx + key_len / 2, 5), round(cy, 5)]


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


_PRECISE: list = []


def _precise_class():
    if _PRECISE:
        return _PRECISE[0]
    from tasks.kit.routine import PickPlace   # noqa: PLC0415 - box side (lab_autonomy)

    class PrecisePickPlace(PickPlace):
        """The kit's pick and place with a wrist look straight down over the item before the grasp (routine_cfg
        `precise`); everything else is PickPlace."""

        def use_step(self, i: int) -> None:
            """A new step starts without the last step's chosen position (PickPlace keeps `spot` across steps, so a
            later step's done-before check looked at the earlier step's cell): each step keeps its own."""
            mem = self.__dict__.setdefault("_step_spots", {})
            cur = self.steps.index(self.cur) if self.cur in self.steps else None
            if cur is not None:
                mem[cur] = self.spot
            self.spot = mem.get(i)
            super().use_step(i)

        def place_occupant(self):
            """precise.cell (a sorting task): a tube of ANOTHER step's colour standing in this step's cell -> (it, that
            step), so PickPlace's relocate moves it to its own rack first (a look-again branch: withheld in the
            mainline); else PickPlace's shape-only look."""
            import numpy as np   # noqa: PLC0415
            from tasks.kit.routine import _chroma   # noqa: PLC0415

            pc = self.rc.get("precise") or {}
            if not pc.get("cell") or "place_check" not in self.cur or not self.cur["target"].get("colour"):
                return super().place_occupant()
            tall, _ = self._cell_tall(colour=False)
            reg = self.region("place_check")
            refs = {k: _chroma(v) for k, v in self.rc["colours"].items()}
            i0 = self.steps.index(self.cur)
            for c in tall:
                if float(np.linalg.norm(np.asarray(c.center[:2]) - np.asarray(reg["c"]))) > 0.008 or c.extra.get("rgb") is None:
                    continue
                ch = _chroma(np.asarray(c.extra["rgb"], float))
                cls = min(refs, key=lambda k: float(np.linalg.norm(ch - refs[k])))
                for j, st in enumerate(self.steps):
                    if j != i0 and st["target"].get("colour") == cls:
                        self.note("cell_occupant", colour=cls, step=j, item=c.as_dict())
                        return c, j
            return None, None

        def _cell_tall(self, colour: bool = True):
            """precise.cell: the blobs in `place_check` standing as tall as the item (a rack cell: the ring of wall tops
            around an empty cell is a lower blob, a tube in it a taller one; no footprint test, the pole camera sees a
            racked tube's top only partly). -> (blobs, the one nearest the cell's centre within 8 mm, or None)."""
            import numpy as np   # noqa: PLC0415

            saved, self._no_colour = getattr(self, "_no_colour", False), True
            try:   # (cuboids() records each blob's top colour regardless)
                reg = self.region("place_check")
                cs = self.cuboids(self.read_fresh("top"), reg, "top")
            finally:
                self._no_colour = saved
            h = float(self.size[2])
            tall = [c for c in cs if c.height >= h - 0.012 and c.height <= h + 0.02]
            want = self.cur["target"].get("colour") if colour and (self.rc.get("precise") or {}).get("verify_colour") else None
            if want:   # a sorting task: only this step's colour counts as its item (nearest reference chroma)
                from tasks.kit.routine import _chroma   # noqa: PLC0415

                refs = {k: _chroma(v) for k, v in self.rc["colours"].items()}
                keep = []
                for c in tall:
                    v = c.extra.get("rgb")
                    if v is None:
                        continue
                    ch = _chroma(np.asarray(v, float))
                    if min(refs, key=lambda k: float(np.linalg.norm(ch - refs[k]))) == want:
                        keep.append(c)
                tall = keep
            near = sorted(tall, key=lambda c: float(np.linalg.norm(np.asarray(c.center[:2]) - np.asarray(reg["c"]))))
            best = near[0] if near and float(np.linalg.norm(np.asarray(near[0].center[:2]) - np.asarray(reg["c"]))) <= 0.008 else None
            return tall, best

        def place_leftover(self):
            if not (self.rc.get("precise") or {}).get("cell"):
                return super().place_leftover()
            if not (self.cur.get("place") or {}).get("clear") or "place_check" not in self.cur and "place_check" not in self.rc:
                return None
            _, c = self._cell_tall()
            return c

        def verify_place(self):
            """routine_cfg precise.verify_colour: the place is checked for THIS item by its colour too (a sorting task: a
            look-alike of another colour in the cell is not this step done); else PickPlace's shape-only check."""
            rc_ = (self.rc.get("precise") or {}).get("recentre")
            if rc_ and not getattr(self, "_recentring", False):
                self.recentre(rc_)
                c = getattr(self, "_rc_seen", None)   # the wrist camera's straight-down look is the check here
                return c is not None, c
            if (self.rc.get("precise") or {}).get("cell"):
                _, c = self._cell_tall()
                self.note("cell_check", seated=c is not None, item=None if c is None else c.as_dict())
                return c is not None, c
            if not (self.rc.get("precise") or {}).get("verify_colour") or not self.cur["target"].get("colour"):
                return super().verify_place()
            cs, it = self.look("place_check" if "place_check" in self.cur else "place")
            return it is not None, it

        def recentre(self, cfg: dict) -> None:
            """precise.recentre {tol_m, max}: centring on a flat place with no lead-in (a balance pan). The wrist camera
            looks straight down over the place; an item more than tol_m off its centre is lifted again and set down
            again, centred anew (`gain` > 0 also takes a share of the seen offset off the release; 0 by default: on one task the
            offset did not repeat between grasps, 2-5 mm either way)."""
            import numpy as np   # noqa: PLC0415

            self._recentring = True
            try:
                base = self.spot
                corr = np.zeros(2)
                self._rc_seen = None
                n = int(cfg.get("max", 2))
                for k in range(n + 1):
                    self.spot = base
                    reg = self.region("place_check" if "place_check" in self.cur else "place")
                    cs, _ = self.wrist_look("place_check" if "place_check" in self.cur else "place", 0.0)
                    cand = [c for c in cs if math.isfinite(self.match(c))]
                    if not cand:
                        self.note("recentre", step=k, seen=False)
                        break
                    c = min(cand, key=lambda c: float(np.linalg.norm(np.asarray(c.center[:2]) - reg["c"])))
                    d = np.asarray(c.center[:2], float) - np.asarray(reg["c"], float)
                    self.note("recentre", step=k, off_mm=[round(1e3 * float(v), 1) for v in d], item=c.as_dict())
                    self._rc_seen = c
                    if float(np.linalg.norm(d)) <= float(cfg.get("tol_m", 0.0015)) or float(np.linalg.norm(d)) > 0.04 or k == n:
                        break
                    corr = corr - float(cfg.get("gain", 0.0)) * d   # each re-grasp is centred anew: the offset is mostly not repeated
                    th = -self._stage_yaw()   # world offset -> stage offset (the regions are in the stage frame)
                    cs_, sn_ = math.cos(th), math.sin(th)
                    sc = np.array([cs_ * corr[0] - sn_ * corr[1], sn_ * corr[0] + cs_ * corr[1]])
                    b0 = (self.cur.get("place") or self.rc["place"])["center"] if base is None else base
                    self.obstacles = []
                    side, gp = super().choose_arm(c)
                    if side is None:
                        self.note("recentre", step=k, regrasp=False)
                        break
                    self.caption("centre it: lift and set it down again, the offset taken off")
                    r = self.pick_item_step(side, c, gp)
                    if not r.ok:
                        self.park()
                        break
                    self.spot = [float(b0[0]) + float(sc[0]), float(b0[1]) + float(sc[1])]
                    r = self.place_item_step(side, c)
                    if not r.ok:
                        self.ex.gripper(side, self.open_q(c), max_time=0.8)
                        self.held = None
                    self.park()
                self.spot = base
            finally:
                self._recentring = False

        def plan_and_go(self, side, q_goal, **kw):
            """precise.settle_s: the arm holds still that long at the pre-release pose after the transport, before the
            descent into the cell (a tube task: a tube held by its top 20 mm sometimes wedged tilted in the cell mouth; whether
            a swing after the move causes it was not measured: this is a plain pause, off unless asked)."""
            r = super().plan_and_go(side, q_goal, **kw)
            s = float((self.rc.get("precise") or {}).get("settle_s") or 0.0)
            if s > 0 and kw.get("label") == "transport" and getattr(r, "ok", False):
                self.ex.settle(s)
            return r

        def choose_arm(self, it, flip: bool = False, key: str = "place"):
            pc = self.rc.get("precise")
            if pc and key == "place" and getattr(it, "region", "") == "pick" and getattr(self, "_refined", None) is not it:
                self.refine(it, pc)
            return super().choose_arm(it, flip, key)

        def refine(self, it, pc: dict) -> None:
            import numpy as np   # noqa: PLC0415

            self._refined = it
            if pc.get("withheld") and not self._allowed("look_again", "the item's centre is seen only obliquely by the pole camera"):
                return
            cs, _ = self.wrist_look("pick", float(pc.get("widen", 0.03)), np.asarray(it.center[:2], float))
            best = None
            for c in cs:
                if not math.isfinite(self.match(c)):
                    continue
                d = float(np.linalg.norm(np.asarray(c.center[:2]) - np.asarray(it.center[:2])))
                if d <= float(pc.get("max_shift_m", 0.015)) and (best is None or d < best[0]):
                    best = (d, c)
            if best is None:
                self.note("precise_look", found=False, pole=it.as_dict())
                return
            c = best[1]
            self.note("precise_look", found=True, shift_mm=round(1e3 * best[0], 1), pole=it.as_dict(), wrist=c.as_dict())
            it.center = np.asarray(c.center, float)
            it.yaw, it.major, it.minor = c.yaw, c.major, c.minor

    _PRECISE.append(PrecisePickPlace)
    return PrecisePickPlace


def __getattr__(name: str):   # lazy: the authoring side imports this module without lab_autonomy
    if name == "PrecisePickPlace":
        return _precise_class()
    raise AttributeError(name)
