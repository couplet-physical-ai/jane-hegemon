"""Era 2 family 1 (insertion and assembly, D99): tight-tolerance fits in the kit, on exact collision primitives.

Pegs, connectors and busbars go into holes, shrouds and slots where about 1 mm off fails. Screws (a helical joint) are
step 2's, with tool use.

**Colliders (why they stay honest at <= 1 mm).** Every fit is a rectangular moving part (the peg, the plug, the bar)
in a rectangular hole whose walls are exact box primitives: PhysX (GPU, PCM) and MuJoCo both collide boxes exactly,
so a 0.5 mm clearance is 0.5 mm in the solver. Nothing is a convex hull of a concave shape (a hull would fill the
hole). The 45-degree lead-in chamfer of the hole mouth is made of boxes too: per side, a lower wall (full thickness,
from the hole bottom up to the chamfer's foot), an upper wall (the wall minus the chamfer width, from the foot up to
the mouth) and a slab turned 45 degrees about the hole edge whose top face IS the chamfer plane. The union of the four
sides' material is exactly the material of a chamfered rectangular hole (the void of a chamfered hole is the
intersection of the half-spaces above each side's plane, so its material is the union of the regions below them), so
the corners mitre correctly with no hand-made corner pieces.

**Contact and rest offsets.** Every collider of a fit (the part and the socket) gets `physxCollision:contactOffset`
= 1 mm and `physxCollision:restOffset` = 0 (the lab's own setting for its small parts, e.g. densetone.usda): contacts
are generated within 1 mm and bodies rest touching, never held apart. The proof, with numbers, is
`tasks/kit/insertion_phys.py` (Isaac, the lab's GPU PhysicsScene) and `tasks/kit/insertion_mj.py` (MuJoCo).

**Ground truth (`kind: "inserted"`)**, from simulator state only, in the socket's frame:
- depth: how far the part's leading face is below the hole mouth (m), along the socket's axis;
- lateral: the part axis' offset from the hole axis; tilt: the part axis vs the socket's; yaw: about the axis,
  modulo the fit's symmetry (90 degrees square, 180 degrees rectangular);
- seated: depth >= the full insertion depth - seat_tol (default 1 mm), lateral <= clearance/2 + 0.5 mm,
  tilt <= max_tilt_deg (2), yaw <= yaw_tol_deg (3);
- at rest and released: the kit's own checks (tasks.kit.gt).
`score()` here is tasks.kit.gt.score plus that one kind; every other kind is the kit's, unchanged.

**The teacher** (`InsertFit` in insertion_routine.py, routine_cfg "fit"): the kit's pick refined by a wrist-camera look,
then the part squared to the hole and carried over the mouth, a proprioceptive settle-and-correct of the arm's steady
error, a slow held descent into the lead-in, a loose release that lets it slide in upright, a closed-finger press to
the seated height, retreat, look. Force: `FORCE` below says which cells need
wrist force/torque feedback and what stands in for it until the controls layer's force primitives land.

No limits anywhere: nothing here clamps a joint, a speed, a force or the workspace (guarded moves belong to the
controls layer, robots/lab_autonomy).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

CONTACT_OFFSET_M = 0.001   # the lab's small-part setting (assets/equipment/densetone/densetone.usda)
REST_OFFSET_M = 0.0


@dataclass(frozen=True)
class Fit:
    """A rectangular part in a rectangular hole. Sizes in metres; z is the insertion axis (down into the hole)."""
    name: str
    part: tuple[float, float, float]      # the moving part: x, y across the hole, z along the axis
    clearance: float                       # hole - part on each lateral axis (diametral); < 0 = interference
    depth: float                           # hole depth below the mouth (the chamfer included)
    chamfer: float = 0.002                 # 45-degree lead-in at the mouth (width = depth); 0 = a sharp edge
    wall: float = 0.008                    # wall thickness (> chamfer)
    base: float = 0.006                    # floor under the hole
    clearance_y: float | None = None       # a different clearance across y (a busbar slot), else `clearance`
    symmetry_deg: float = 90.0             # 90 square, 180 rectangular
    key: tuple | None = None               # a keyed fit (polarised): (end +1/-1, y, w, t, z0, clear), see Key

    @property
    def hole(self) -> tuple[float, float]:
        cy = self.clearance if self.clearance_y is None else self.clearance_y
        return (self.part[0] + self.clearance, self.part[1] + cy)

    def with_clearance(self, c: float, cy: float | None = None, chamfer: float | None = None) -> "Fit":
        return Fit(self.name, self.part, c, self.depth, self.chamfer if chamfer is None else chamfer, self.wall,
                   self.base, cy, self.symmetry_deg, self.key)


# A keyed (polarised) fit: a key rib on one END face of the part (the face across x at x = end * part_x / 2), off
# the centre line by `y`, `w` wide (y), standing `t` proud of the end face (x), from `z0` above the part's leading
# face up to its top (a rib that starts above the leading face lets the lead-in centre the body before the rib
# reaches the keyway). The socket has the matching keyway: a notch in that end wall, `t + clear` deep and `w + clear`
# wide, down to the hole's floor, no lead-in. Turned 180 degrees the rib sits on the wall top past the other end and
# the body stops ~z0 in: a keyed part goes in one way only (a real polarised connector). The rib and the notch are
# exact boxes too. Key tuple = (end, y, w, t, z0, clear), metres.
def key_rib_box(f: Fit) -> dict | None:
    """The rib's collider in the part frame (origin at the body's centre, z up = away from the leading face)."""
    if not f.key:
        return None
    end, y, w, t, z0, _ = f.key
    X, _, Z = f.part
    h = Z - z0
    return {"size": [t, w, h], "at": [end * (X / 2 + t / 2), y, Z / 2 - h / 2], "rpy_deg": [0, 0, 0], "role": "key_rib"}


def _keyway(f: Fit, boxes: list[dict]) -> list[dict]:
    """Cut the keyway notch into the socket's end wall at x = end * hole_x / 2: that side's boxes (wall, wall_top,
    chamfer slab, each spanning y) are split around the notch's y range, and a back wall closes the notch at depth
    t + clear. The floor (`base`) already spans it."""
    end, y, w, t, _, cl = f.key
    X, _ = f.hole
    n0, n1 = y - (w + cl) / 2, y + (w + cl) / 2
    out = []
    for bx in boxes:
        on_side = bx["role"] in ("wall", "wall_top", "chamfer") and bx["at"][1] == 0.0 and bx["at"][0] * end > 0
        if not on_side:
            out.append(bx)
            continue
        L = bx["size"][1]
        for lo, hi in ((-L / 2, n0), (n1, L / 2)):
            if hi - lo <= 1e-9:
                continue
            out.append({**bx, "size": [bx["size"][0], hi - lo, bx["size"][2]], "at": [bx["at"][0], (lo + hi) / 2, bx["at"][2]],
                        "role": bx["role"] + "_keyed"})
    back = f.wall - (t + cl)
    if back <= 0.001:
        raise ValueError(f"{f.name}: wall {f.wall} too thin for a keyway {t + cl} deep")
    out.append({"size": [back, n1 - n0, f.depth], "at": [end * (X / 2 + t + cl + back / 2), y, -f.depth / 2],
                "rpy_deg": [0, 0, 0], "role": "keyway_back"})
    return out


# the family's three reference fits (real sizes; clearances are the nominal sliding fits)
PEG = Fit("peg", (0.020, 0.020, 0.050), 0.0005, 0.025, chamfer=0.002)                 # square steel locating peg
CONNECTOR = Fit("connector", (0.030, 0.012, 0.028), 0.0004, 0.016, chamfer=0.0015,    # plug body into its shroud
                symmetry_deg=180.0)
BUSBAR = Fit("busbar", (0.080, 0.004, 0.015), 0.0012, 0.010, chamfer=0.0015,           # copper bar on edge in a
             clearance_y=0.0006, symmetry_deg=180.0, wall=0.006)                         # slotted support


def socket_boxes(f: Fit) -> list[dict]:
    """The hole's colliders, in the socket frame (origin at the mouth's centre, z up, the hole going down -z):
    [{"size": [x, y, z], "at": [x, y, z], "rpy_deg": [r, p, y], "role": ...}]. Exact boxes only."""
    X, Y = f.hole
    w, ch, D, b = f.wall, f.chamfer, f.depth, f.base
    if ch >= w:
        raise ValueError(f"{f.name}: chamfer {ch} must be thinner than the wall {w}")
    if ch >= D:
        raise ValueError(f"{f.name}: chamfer {ch} must be shallower than the hole {D}")
    out = [{"size": [X + 2 * w, Y + 2 * w, b], "at": [0.0, 0.0, -D - b / 2], "rpy_deg": [0, 0, 0], "role": "base"}]
    # per side: (outward normal axis, sign, half the hole across it, the edge's length along the other axis)
    for ax, s, h, L in (("x", 1, X / 2, Y + 2 * w), ("x", -1, X / 2, Y + 2 * w),
                        ("y", 1, Y / 2, X + 2 * w), ("y", -1, Y / 2, X + 2 * w)):
        def box(u_c, z_c, du, dz, rot=0.0, role=""):
            if ax == "x":
                return {"size": [du, L, dz], "at": [s * u_c, 0.0, z_c], "rpy_deg": [0, -s * rot, 0], "role": role}
            return {"size": [L, du, dz], "at": [0.0, s * u_c, z_c], "rpy_deg": [s * rot, 0, 0], "role": role}
        lo = D - ch
        out.append(box(h + w / 2, -ch - lo / 2, w, lo, role="wall"))
        if ch <= 0:
            out[-1] = box(h + w / 2, -D / 2, w, D, role="wall")
            continue
        out.append(box(h + ch + (w - ch) / 2, -ch / 2, w - ch, ch, role="wall_top"))
        # the chamfer slab: its top face on the plane through (h, -ch) and (h + ch, 0) (the outward 45-degree slope),
        # thickness t into the wall (covers the triangle under the plane: its far corner is ch / sqrt 2 deep)
        t = ch / math.sqrt(2) + 0.0005
        Ls = ch * math.sqrt(2)
        n = np.array([1.0, -1.0]) / math.sqrt(2)            # into the material, in (u, z)
        mid = np.array([h + ch / 2, -ch / 2]) + n * (t / 2)
        out.append(box(float(mid[0]), float(mid[1]), Ls, t, rot=45.0, role="chamfer"))
    return _keyway(f, out) if f.key else out


def _rot(rpy_deg) -> np.ndarray:
    r, p, y = (math.radians(float(v)) for v in rpy_deg)
    Rx = np.array([[1, 0, 0], [0, math.cos(r), -math.sin(r)], [0, math.sin(r), math.cos(r)]])
    Ry = np.array([[math.cos(p), 0, math.sin(p)], [0, 1, 0], [-math.sin(p), 0, math.cos(p)]])
    Rz = np.array([[math.cos(y), -math.sin(y), 0], [math.sin(y), math.cos(y), 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def solid_at(f: Fit, xyz) -> bool:
    """True when the socket frame point is inside the socket's material (the union of socket_boxes): for tests."""
    p = np.asarray(xyz, float)
    for bx in socket_boxes(f):
        R = _rot(bx["rpy_deg"])
        loc = R.T @ (p - np.asarray(bx["at"], float))
        if np.all(np.abs(loc) <= np.asarray(bx["size"]) / 2 + 1e-12):
            return True
    return False


def orb_socket(f: Fit, at, color: str, yaw_deg: float = 0.0, visual: bool = True, indent: str = "  ") -> str:
    """OrbLang lines (inside a static `part`) for the socket at `at` (the mouth's centre, part frame) turned yaw_deg
    about z: collision boxes and, unless visual=False, the same boxes as visuals."""
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    lines = []
    for bx in socket_boxes(f):
        x, y, z = bx["at"]
        p = [at[0] + c * x - s * y, at[1] + s * x + c * y, at[2] + z]
        Rb = _rot([0, 0, yaw_deg]) @ _rot(bx["rpy_deg"])
        rpy = rpy_of(Rb)
        geo = (f'size = [{_n(bx["size"][0])}, {_n(bx["size"][1])}, {_n(bx["size"][2])}] m '
               f'at = [{_n(p[0])}, {_n(p[1])}, {_n(p[2])}] m')
        if any(abs(v) > 1e-9 for v in rpy):
            geo += f' rpy = [{_n(rpy[0], 4)}, {_n(rpy[1], 4)}, {_n(rpy[2], 4)}] deg'
        tag = f"   # {f.name} socket {bx['role']}"
        if visual:
            lines.append(f'{indent}visual "box" {{ {geo} color = "{color}" }}{tag}')
        lines.append(f'{indent}collision "box" {{ {geo} }}')
    return "\n".join(lines)


def rpy_of(R: np.ndarray) -> list[float]:
    """XYZ (roll, pitch, yaw) degrees of R = Rz @ Ry @ Rx."""
    p = math.asin(max(-1.0, min(1.0, -R[2, 0])))
    r = math.atan2(R[2, 1], R[2, 2])
    y = math.atan2(R[1, 0], R[0, 0])
    return [math.degrees(r), math.degrees(p), math.degrees(y)]


def _n(v, nd: int = 5) -> str:
    s = f"{float(v):.{nd}f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


# ------------------------------------------------------------------------------------------------ build hook
def apply_contact(stage, items: list[str], contact_offset: float = CONTACT_OFFSET_M,
                  rest_offset: float = REST_OFFSET_M) -> int:
    """Author PhysxCollisionAPI contact/rest offsets on every collider under the named setting items and props (the
    fit's part and socket), and CCD on the parts' rigid bodies (insertion_phys run 3: CCD stops a 20 N slam of a 12 g
    part through a -0.5 mm fit). Called by tasks.kit.build only for a task with an `insertion` block (task.json
    {"insertion": {"items": [...]}}); every other task's setting layer is unchanged. Returns the collider count."""
    from pxr import Sdf, Usd, UsdPhysics

    n = 0
    for name in items:
        roots = [p for p in (f"/World/Setting/{name}", f"/World/Props/{name}") if stage.GetPrimAtPath(p).IsValid()]
        if not roots:
            raise SystemExit(f"insertion: no item {name}")
        for q in Usd.PrimRange(stage.GetPrimAtPath(roots[0])):
            if q.HasAPI(UsdPhysics.RigidBodyAPI):   # CCD on the part: a fast hit on the lead-in cannot step past it
                q.AddAppliedSchema("PhysxRigidBodyAPI")
                q.CreateAttribute("physxRigidBody:enableCCD", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
            if not q.HasAPI(UsdPhysics.CollisionAPI):
                continue
            q.AddAppliedSchema("PhysxCollisionAPI")
            q.CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float, custom=True).Set(float(contact_offset))
            q.CreateAttribute("physxCollision:restOffset", Sdf.ValueTypeNames.Float, custom=True).Set(float(rest_offset))
            n += 1
    return n


# ------------------------------------------------------------------------------------------------ ground truth
def fit_of(cfg: dict) -> Fit:
    """A Fit from a task.json block {"part": [x, y, z], "clearance", "depth", "chamfer", "clearance_y",
    "symmetry_deg", "wall", "base"}."""
    k = cfg.get("key")
    key = None if not k else (int(k.get("end", 1)), float(k["y"]), float(k["w"]), float(k["t"]), float(k.get("z0", 0.0)),
                              float(k.get("clear", 0.001)))
    return Fit(cfg.get("name", "fit"), tuple(float(v) for v in cfg["part"]), float(cfg["clearance"]),
               float(cfg["depth"]), float(cfg.get("chamfer", 0.002)), float(cfg.get("wall", 0.008)),
               float(cfg.get("base", 0.006)), None if cfg.get("clearance_y") is None else float(cfg["clearance_y"]),
               float(cfg.get("symmetry_deg", 360.0 if key else 90.0)), key)


def measure(f: Fit, T_part: np.ndarray, mouth_xyz, mouth_yaw_deg: float) -> dict:
    """The part's insertion state from its pose (4x4, stage frame, origin at its geometric centre, its local z along
    the fit's axis, either way up) and the socket mouth's pose (centre of the mouth, yaw about z)."""
    c, s = math.cos(math.radians(mouth_yaw_deg)), math.sin(math.radians(mouth_yaw_deg))
    Rs = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
    loc_R = Rs.T @ T_part[:3, :3]
    loc_p = Rs.T @ (T_part[:3, 3] - np.asarray(mouth_xyz, float))
    ax = loc_R[:, 2]
    if ax[2] < 0:
        ax = -ax
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, float(ax[2])))))
    bottom_z = loc_p[2] - abs(float(loc_R[2, 2])) * f.part[2] / 2 - 0.5 * (
        abs(float(loc_R[2, 0])) * f.part[0] + abs(float(loc_R[2, 1])) * f.part[1])
    yaw = math.degrees(math.atan2(loc_R[1, 0], loc_R[0, 0]))
    sym = f.symmetry_deg
    yaw_err = abs((yaw + sym / 2) % sym - sym / 2)
    return {"depth": float(-bottom_z), "lateral": float(math.hypot(loc_p[0], loc_p[1])),
            "dx": float(loc_p[0]), "dy": float(loc_p[1]), "tilt_deg": float(tilt), "yaw_err_deg": float(yaw_err)}


def entered(f: Fit, m: dict) -> bool:
    """In the hole past its chamfer: depth > chamfer + 1 mm, the axis inside the hole's half width, tilt < 30 degrees
    (a part that tipped over off the socket is not in it)."""
    return (m["depth"] > f.chamfer + 0.001 and abs(m["dx"]) < f.hole[0] / 2 and abs(m["dy"]) < f.hole[1] / 2
            and m["tilt_deg"] < 30.0)


def seated(f: Fit, m: dict, cfg: dict) -> bool:
    full = float(cfg.get("seat_depth", f.depth))
    return (m["depth"] >= full - float(cfg.get("seat_tol_m", 0.001))
            and m["lateral"] <= max(f.hole[0] - f.part[0], f.hole[1] - f.part[1]) / 2 + float(cfg.get("lat_tol_m", 0.0005))
            and m["tilt_deg"] <= float(cfg.get("max_tilt_deg", 2.0))
            and m["yaw_err_deg"] <= float(cfg.get("yaw_tol_deg", 3.0)))


def score(bench, meta: dict, kit: dict | None = None, track: dict | None = None) -> dict:
    """tasks.kit.gt.score plus the check kind "inserted" ({"name", "kind": "inserted", "object", "fit": "<routine_cfg
    fit key>" | {fit block}, "mouth": [x, y, z], "mouth_yaw_deg", "seat_tol_m", "max_tilt_deg", "yaw_tol_deg"}): the
    object seated in the hole. The measured depth, lateral offset, tilt and yaw error go to objects["_fit"]."""
    from openyam_bench.geometry import Pose

    from . import gt as G

    checks_all = (meta.get("gt_cfg") or {}).get("checks") or []
    plain = {**meta, "gt_cfg": {**(meta.get("gt_cfg") or {}), "checks": [c for c in checks_all if c.get("kind") != "inserted"]}}
    out = G.score(bench, plain, kit, track)
    got = dict(out["checks"])
    S_W = Pose.from_list(bench.description.stage_from_world).matrix
    fits = {}
    for c in checks_all:
        if c.get("kind") != "inserted":
            continue
        if c.get("conditions") and (kit or {}).get("condition") not in c["conditions"]:
            continue
        try:
            fc = c["fit"] if isinstance(c["fit"], dict) else (meta.get("routine_cfg") or {})["fit"]
            f = fit_of(fc)
            T, _ = G._stage_pose(bench, S_W, c["object"])
            m = measure(f, T, c.get("mouth") or fc["mouth"], float(c.get("mouth_yaw_deg", fc.get("mouth_yaw_deg", 0.0))))
            ok = seated(f, m, {**fc, **c})
            fits[c["name"]] = {k: round(v, 5) for k, v in m.items()}
        except Exception as e:  # noqa: BLE001 - an unreadable check fails (recorded)
            ok = False
            out["objects"].setdefault("_errors", {})[c["name"]] = repr(e)
        got[c["name"]] = bool(ok)
    # the task's own check order (the judge's subtask order)
    names = [c["name"] for c in checks_all if not (c.get("conditions") and (kit or {}).get("condition") not in c["conditions"])]
    checks = [[n, bool(got.get(n, False))] for n in names]
    if fits:
        out["objects"]["_fit"] = fits
    out["checks"] = checks
    out["success"] = bool(checks) and all(v for _, v in checks)
    return out


# ------------------------------------------------------------------------------------------------ force
FORCE = {
    "status": "opt-in (fit.force), off in T911 and every task (D99 note 5: force-searched fits are not in step 1)",
    "what": ("Wrist force/torque sensing and the guarded move / spiral search are physical-ai-lab eb78b70+ "
             "(lab_autonomy.force_moves, wrist.read). InsertFit.force_insert uses them when routine_cfg fit.force is "
             "true: an optional firmer squeeze (force_grip_torque), tare over the mouth (lifted force_lift_m clear of the "
             "fixture), a guarded descent stopping at force_stop_n on the low-passed reading for guard_confirm frames "
             "(lab a205e38+; an older tree stops on one frame), a spiral search (spiral_force_n, pitch, radius, speed, "
             "tilt) when the hand stopped less than half the depth below the mouth, a loose release, the press."),
    "world": ("Rigid finger pads make every pad contact bounce on the GPU world (40-70 N one-tick impulses every 4-5 "
              "ticks; the wrist reading swings 2-5 N per frame). physical-ai-lab 936e765: the cell's finger_pads variant "
              "'compliant' (k 3e4 N/m, c 250 N*s/m per contact point) brings the frame std to ~1.0 N at 5/10/20 N; a task "
              "selects it with task.json finger_pads: compliant (robots/docs/contact.md; docs/concepts/touch.md)."),
    "recommended": {"force": True, "force_lift_m": 0.016, "force_stop_n": 5.0, "guard_confirm": 3, "guard_alpha": 0.5,
                    "guard_speed": 0.005, "force_grip_torque": 1.6, "force_grip_depth_m": 0.038, "spiral_force_n": 4.0,
                    "spiral_pitch_m": 0.0007, "spiral_radius_m": 0.0065, "spiral_speed": 0.005, "spiral_drop_m": 0.001},
    "gpu_search": ('Nov 23 (era2-contact), T911 jig on the GPU world, compliant pads, the recommended config, a deliberate '
                   'miss along +x, 6 tries per cell: seated (found, false found) at 0.5 / 0.2 mm clearance: 2 mm 6/6 (4, 0) '
                   '/ 6/6 (6, 0); 3 mm 5/6 (6, 1) / 6/6 (4, 0); 4.5 mm 3/6 (2, 0) / 2/6 (3, 1); 4.5 mm with the hard-profile'
                   ' wrist faults 3/6 (3, 0); tilt 0.06 rad 2/3 (all 3 finds false: the lean itself sinks the hand 1.4-2.3 '
                   'mm). Guarded descent + search 11-33 s. No stop in free air (shortest descent 7.4 mm, to the jig); the 60'
                   ' N stop never acted. A failed 4.5 mm search: the spiral never sinks and the loose release leaves the pin'
                   ' on the jig top, where it falls over.'),
    "rigid_pads_same_controls": ("4.5 mm miss, 0.5 mm clearance: 5/6 seated, but 3 of the 5 slid in during the guarded "
                                 "descent (the hand sank 29 mm, ~12 mm past a firmly held pin): the bouncing rigid grip "
                                 "lets the part shift; a real rubber-padded grip does not, so the compliant-pad numbers "
                                 "are the faithful ones."),
    "gpu_smoke_before": ("Nov 23 (era2-insert), lab eb78b70, rigid pads, 10 N per-frame stop, 4 N spiral r 7 mm: from a "
                         "deliberate 4.5 mm miss 0/6 seated (10 N stop) and 2/6 (3 N stop); the edge-loaded part turned in "
                         "the two-pad grip; 3 of 6 low-threshold stops fired before the part touched the jig."),
    "cells_needing_force": {
        "nominal": "no: the 3 mm lead-in captures the residual position error (<= ~0.5 mm after the correction)",
        "v:misaligned": "no: squaring is a yaw correction at the release; the lead-in captures the rest",
        "v:tight": ("not in sim today (7/8 with position + proprioception); a real cell would use the guarded "
                    "descent and a search: a held part off-axis at 0.2 mm clearance wedges"),
        "a start outside the lead-in": ("works up to ~3 mm off (11/12 + 12/12 above); at 4.5 mm (1.25 mm past the lead-in) half the searches fail"),
    },
}
