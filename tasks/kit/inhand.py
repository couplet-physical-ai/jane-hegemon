"""In-hand reorienting for the task kit (D99 family 7: turn an item so a given face is up, with the parallel grippers).

The motion is the kit's pivot (tasks/kit/routine.py `reorient`, D58: grasp across the item near its marked end, turn the
grasp pose about the item's bottom edge, which stays on the support, until it stands; then the normal pick and place).
In the pick-and-place family that pivot is a withheld recovery; here it IS the task, so:

- `ReorientUp` (routine): PickPlace whose `reorient` branch is part of the mainline (never withheld: the work order asks
  for it), everything else unchanged (look again, regrasp stay the usual withheld recoveries). routine_cfg: as any kit
  task with `reorient` ({axis?, top_rgb, grip_from_top?, steps?}); the nominal layout lays the item on its side.
- gt kind `face_up` (tasks.kit.gt dispatches here): the object's local `axis` (the marked face's outward normal in the
  item's frame, e.g. [0, 0, 1] for a printed end that is its +Z end) within `max_tilt_deg` of world up:

      {"name": "label_end_up", "kind": "face_up", "object": "spray_box", "axis": [0, 0, 1], "max_tilt_deg": 15}

- `FlipOver` (routine, era2-f7-known): set a printed box label up, by pivots against the support (real contact; a
  pivot is stopped past the box's balance and gravity finishes the turn; nothing is attached or moved by script).
  - A box standing on an end (its length vertical): the pole camera reads which way its label faces (its side toward
    the camera, self-referenced: the face's typical brightness against its own brightest parts, the label face's light
    print or the plain face's board, both under the same light; split from the task's own label / plain colours,
    `label_split`); one arm grasps it top-down across
    its width at its top and turns that grasp about the box's bottom edge, the way that brings the label up, to
    `tip_deg` (40; it balances at atan(h/L)), lets go: it falls flat label up (`tip_plan`, `do_pivot`). Then the
    normal pick and place.
  - A box lying label side down (routine_cfg flip `lying_flip`: true): two pivots (`flip_plan`: stand it on an end by the kit's pivot geometry stopped at
    `stand_deg`, then tip it on over); on the wire-rack deck this is out of reach (offline IK: the stand-up reaches
    only one task's band, and the box would then land off the deck's front), so no task uses it yet.
  - Challenges (withheld in the mainline; the supervisor's decision restores them): `kit:turn_round` (REGRASP: the
    label faces a way the box cannot be tipped from where it stands, so lift it 2 cm by its top, turn it half round
    about its vertical, set it down, then tip it) and `kit:clear_landing` (REPLAN_TO_OBSERVED: an item lies where the
    box would land, so move it into the `aside` region first, the kit's move_aside).
  routine_cfg `flip`: {label_rgb, plain_rgb, lying_flip? (false), steps? (9), tip_deg? (40), top_grip? (0.03), turn_grip? (0.05),
  turn_lift? (0.02), stand_deg? (80), grip_from_top? (0.035), back_m? (0.07)}; target.size [L, w, h] as it lies label
  up (L its length, w the width the fingers close across (<= ~76 mm), h its thickness), faces [2]; `aside` region for
  clear_landing. gt: `face_up` on the label's normal (the box frame's +Z).

Not built yet (honest list): regrasp in the air, a two-arm handover (one arm passes the item to the other turned by
the handover), and a pivot against a fixture; each needs its own primitive in the controls layer and its own teacher.
No limits anywhere.
"""
from __future__ import annotations

import math

from .colour import srgb_to_linear

# The label read's validity bound: the label panel must return at most half the board's light in every colour channel
# (k <= 0.5, split sqrt(k) <= 0.71), else the faces cannot be told apart by brightness (tools/fliplint.py checks it).
LABEL_K_MAX = 0.5


def label_split(label_rgb, plain_rgb) -> float | None:
    """FlipOver's label read threshold (lineage 12, jh-l12-flipsplit), from the task's own authored colours (sRGB bytes,
    decoded as the lineage-12 world renders them). The read is self-referenced: the side toward the camera, its typical
    (median) pixel against its own brightest (95th percentile) pixels, in decoded camera values, in three height bands
    (face_contrast), so the room's light on that side (its level, its colour, its fall-off toward the deck) cancels.
    The label face's brightest parts are its light print (product name, logo; the board's white) and its typical pixel
    the label panel, which returns at most k = max over channels of label_c / plain_c of the board's light, whatever
    colour the light is; the plain face's typical pixel is its own board (ratio 1). The split is the geometric
    midpoint, sqrt(k). None when k > LABEL_K_MAX (the label is not at least twice as dark as the board in every
    channel): the read cannot tell the faces apart and says so."""
    try:
        lab = [srgb_to_linear(float(c) / 255.0) for c in label_rgb[:3]]
        pla = [srgb_to_linear(float(c) / 255.0) for c in plain_rgb[:3]]
    except (TypeError, ValueError, IndexError):
        return None
    if len(lab) != 3 or len(pla) != 3 or min(pla) <= 0.0:
        return None
    k = max(a / b for a, b in zip(lab, pla))
    if not k <= LABEL_K_MAX:
        return None
    return math.sqrt(max(k, 1e-6))


def face_contrast(rgb, z=None) -> tuple[float, float, float]:
    """The side's typical brightness against its own brightest parts (label_split): (q, median, 95th percentile) of the
    pixels' mean decoded value (rgb: (N, 3) 8-bit sRGB camera values). With the points' heights `z`, the face is cut into
    three equal height bands (the room's light on it falls off toward the deck) and q is the median of the bands'
    median / 95th percentile; without, the whole face's."""
    import numpy as np   # noqa: PLC0415 - box side
    v = np.asarray(rgb, float) / 255.0
    lin = np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4).mean(axis=1)
    p50, p95 = (float(x) for x in np.percentile(lin, [50, 95]))
    q = p50 / max(p95, 1e-9)
    if z is not None and len(lin) >= 30:
        z = np.asarray(z, float)
        e = np.linspace(float(z.min()), float(z.max()) + 1e-9, 4)
        qs = []
        for a, b in zip(e[:-1], e[1:]):
            m = (z >= a) & (z < b)
            if int(m.sum()) >= 10:
                b50, b95 = np.percentile(lin[m], [50, 95])
                qs.append(float(b50) / max(float(b95), 1e-9))
        if len(qs) == 3:
            q = float(np.median(qs))
    return q, p50, p95


def face_up_ok(T, axis, max_tilt_deg: float = 15.0, toward=None, either: bool = False) -> bool:
    """T: the object's 4x4 pose (stage frame, Z up); axis: the face normal in the object's frame. `toward` (optional, a
    stage-frame direction, default up [0, 0, 1]): the face must point that way instead (a marked end facing out).
    `either`: the axis or its opposite (an item standing on either long edge)."""
    import numpy as np   # noqa: PLC0415 - box side (the referee)
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    up = np.asarray(T, float)[:3, :3] @ a
    d = np.asarray(toward if toward is not None else [0.0, 0.0, 1.0], float)
    c = float(up @ (d / np.linalg.norm(d)))
    return bool((abs(c) if either else c) >= math.cos(math.radians(float(max_tilt_deg))))


def make_reorient_up():
    from .routine import PickPlace   # noqa: PLC0415 - the lab tree (box side)

    class ReorientUp(PickPlace):
        """The pivot is the task's own skill: never withheld (see the module doc)."""

        def withhold(self, report) -> list[str]:
            ids = super().withhold(report)
            return [i for i in ids if i != "kit:reorient"]

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch == "reorient":
                return True
            return super()._allowed(branch, reason)

    return ReorientUp


def _allowed_new(rt, branch: str, reason: str, want=("REGRASP", "REPLAN_TO_OBSERVED")) -> bool:
    """PickPlace._allowed for a branch the kit's table does not list (a family-7 skill withheld in the mainline): it runs
    in the teacher, or in the mainline when the decision asked for one of `want`; else it is reported as withheld."""
    if not rt.mainline:
        return True
    if rt.next_action in want:
        return True
    if (rt.kit or {}).get("restore_branch") and getattr(rt, "cur_action", None) in want:
        return True
    rt.withheld_fired.append({"id": f"kit:{branch}", "reason": reason})
    if rt.report_fn is not None:
        try:
            rt.report_fn(f"kit:{branch}", reason)
        except Exception:  # noqa: BLE001
            pass
    return False


def make_turn_yaw():
    """TurnYaw: turn an item about the vertical so its marked end faces a given way in its place (routine_cfg `turn`).

    routine_cfg `turn`: {end_rgb (the marked end's colour, seen on the item's top face), end_yaw_deg (the stage
    direction the marked end must point in the place, e.g. 180 = toward the robot), tol_deg (default 40: a marked end
    already within this of end_yaw_deg needs no turn), relay_say}; routine_cfg `relay` (optional, a region): the challenge. The item lies on its `faces` face; its
    length is its longest dimension; the marked end is read from the colour of the two end bands of its top face
    (PickPlace.top_end, the reorient cue's code).

    The teacher picks it top-down across its width (hand along its length), turns it in the hand about the vertical while
    carrying it (the wrist) and sets it down with the marked end toward end_yaw_deg: the release yaw follows from the
    grasp's own yaw (held_yaw_off) and which end is marked. The turn is the mainline (the family's basic skill, D99 note
    6). The challenge (`relay` configured): the item lies outside the turn's reach band, so no hand can both pick it
    and set it down turned; the recovery moves it within reach first (a hand picks it and sets it down in the `relay`
    region), then the turn. It is withheld in the mainline as `kit:relay` (the robot stops before the pick with
    "<relay_say>"; a plain re-run stops the same way); REGRASP or REPLAN_TO_OBSERVED restores it under
    `tasks_kit.restore_branch`. No limits: the wrist turns as far as the turn needs."""
    from .routine import PAD_X, TIP_BELOW_TCP, PickPlace, _pose, _rot_down   # noqa: PLC0415 - the lab tree (box side)
    import numpy as np   # noqa: PLC0415

    class TurnYaw(PickPlace):
        def tu_cfg(self) -> dict | None:
            tu = self.rc.get("turn")
            return tu if isinstance(tu, dict) and tu else None

        def ro_cfg(self) -> dict | None:   # the top face's points and colours (the marked end's cue) are kept
            tu = self.tu_cfg()
            return {"top_rgb": tu["end_rgb"]} if tu else super().ro_cfg()

        def lying(self, cs):   # never "lying on its side": it lies flat by design
            return None if self.tu_cfg() else super().lying(cs)

        def withhold(self, report) -> list[str]:
            ids = super().withhold(report)
            if self.tu_cfg():
                ids = [i for i in ids if i != "kit:reorient"] + (["kit:relay"] if "relay" in self.rc else [])
            return ids

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch == "relay":
                return _allowed_new(self, branch, reason)
            return super()._allowed(branch, reason)

        @staticmethod
        def axis_yaw(it) -> float:
            return float(it.yaw if it.major >= it.minor else it.yaw + math.pi / 2)

        def marked(self, it) -> dict:
            """-> {rel: the marked end's angle from the item's perceived length axis (0 or pi), dir (world yaw), known}."""
            a = self.axis_yaw(it)
            e = np.array([math.cos(a), math.sin(a), 0.0])
            sgn, top = self.top_end(it, e, float(max(self.size)), {"top_rgb": self.tu_cfg()["end_rgb"]})
            rel = 0.0 if sgn > 0 else math.pi
            return {"rel": rel, "dir": a + rel, "known": bool(top.get("known")), "top": top}

        def end_yaw(self) -> float:
            return math.radians(float(self.tu_cfg()["end_yaw_deg"])) + self._stage_yaw()

        @staticmethod
        def _wrap(a: float) -> float:
            return (a + math.pi) % (2 * math.pi) - math.pi

        def run_step(self, action) -> dict:
            tu = self.tu_cfg()
            self._turn_ok = bool(tu)
            if tu and self.sl_cfg() is None and self.in_cfg() is None:
                cs, it = self.look("pick")
                if it is not None:
                    mk = self.marked(it)
                    off = abs(self._wrap(mk["dir"] - self.end_yaw()))
                    self.note("turn_check", item=it.as_dict(), marked=mk["top"], end_dir_deg=round(math.degrees(mk["dir"]), 1),
                              off_deg=round(math.degrees(off), 1))
                    if off > math.radians(float(tu.get("tol_deg", 40))):
                        self.caption("turn it round in the hand on the way to its place")
                    if "relay" in self.rc:   # the challenge: from where it lies no hand can both pick it and set it down
                        # turned (the turn's reach band): the other hand moves it within reach first (withheld: kit:relay)
                        self.obstacles = self.items_only([c for c in cs if c is not it and np.linalg.norm(c.center[:2] - it.center[:2]) > 0.02])
                        side, _ = self.choose_arm(it)
                        if side is None:
                            why = str(tu.get("relay_say") or "no hand can pick the item and set it down turned from where it lies")
                            if not self._allowed("relay", why):
                                return {"success": False, "reason": why, "attempts": 1}
                            self.caption("move it within reach first")
                            r = self.move_aside(it, key="relay")
                            self.note("relay", ok=r.ok, reason=r.reason)
                            if not r.ok:
                                return {"success": False, "reason": r.reason, "attempts": 1}
            return super().run_step(action)

        def choose_arm(self, it, flip: bool = False, key: str = "place"):
            if not (self.tu_cfg() and getattr(self, "_turn_ok", False) and key == "place"):
                self._turn_rel = None
                return super().choose_arm(it, flip, key)
            mk = self.marked(it)
            self._turn_rel = mk["rel"]
            self.note("turn_plan", end_dir_deg=round(math.degrees(mk["dir"]), 1), known=mk["known"],
                      turn_deg=round(math.degrees(self._wrap(self.end_yaw() - mk["dir"])), 1))
            sides = sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - it.center[1]))
            for side in sides:
                for fl in (flip, not flip):   # either way round in the hand: the release yaw follows the grasp's
                    gp = self.plan_grasp(side, it, fl)
                    if gp is None:
                        continue
                    self.held_yaw_off = gp[4] - self.axis_yaw(it)
                    self._attach(it, self.grip_depth(it))
                    rp = self.plan_release(side, it, gp[1], key)
                    self.held = None
                    if rp is not None:
                        return side, gp
                    self.note("release_unreachable", side=side, flip=fl)
            return None, None

        def release_poses(self, it, key: str = "place"):
            if getattr(self, "_turn_rel", None) is None or key != "place":
                return super().release_poses(it, key)
            reg = self.region(key)
            clear = float((self.cur.get(key) or self.rc[key]).get("drop_clear", 0.015))
            g = self.grip_depth(it)
            z_tips = reg["z"] + clear + it.height - g
            dx = min(0.03, float(reg["half"][0]))
            spots = [reg["c"]] + [reg["c"] + np.array(d) for d in ((dx, 0.0), (-dx, 0.0))]
            y0 = self.end_yaw() - self._turn_rel + float(getattr(self, "held_yaw_off", 0.0))
            out = []
            for s in spots:
                for dy in (0.0, math.radians(6), -math.radians(6)):
                    R = _rot_down(y0 + dy)
                    p = np.array([s[0], s[1], z_tips + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
                    out.append((_pose(R, p), y0 + dy))
            return out

    return TurnYaw


def make_handover():
    """Handover: one arm passes a flat item to the other turned a quarter turn about its length (routine_cfg `handover`).

    The item lies flat (its smallest dimension up) and must end standing on a long edge in a slot (a divider, a file
    slot) that takes it only that way. With a parallel two-finger hand that cannot be done by one hand: across its
    length it is too long for the fingers, and a hand that holds it across its width and rolls it puts a finger under
    it. So the giver picks it top-down across its width at its middle (the kit's own grasp), lifts it to the handover
    point and rolls its hand a quarter turn about the item's length (its fingers then clamp the item's two long edges,
    the closing axis vertical, so gravity loads the pads square and the item cannot swing). The taker comes down from
    above on the free half, closes across the item's thickness, the giver opens and backs out sideways, and the taker
    lowers the item on edge into the slot and lets go. Nothing is attached: every hold is the fingers' own contact.

    routine_cfg `handover`: {giver ("left"), taker ("right"), hold_at [x, y, z] (stage: the item's centre at the handover),
    slot {center [x, y], surface_z, yaw_deg (the slot's long axis), drop_clear (0.006), half [hx, hy] (the look)},
    taker_from_mid (0.05: where along the item the taker closes, from its middle, away from the giver's fingers),
    taker_depth (0.022: the taker's fingertips below the item's top edge), steps (6: the roll's straight moves),
    relay_say}. The handover is the mainline (the family's basic skill, D99 note 6). The challenge (routine_cfg `relay`,
    a region): the item lies where no handover can be planned from (the giver cannot pick it up for it); the recovery
    has a hand move it within reach first (set down in the `relay` region), then the handover. It is withheld in the
    mainline as `kit:relay` (the robot stops before the pick; a plain re-run stops the same way); REGRASP or
    REPLAN_TO_OBSERVED restores it under `tasks_kit.restore_branch`. No limits anywhere."""
    from .routine import GRIPPER, PAD_X, TIP_BELOW_TCP, Cuboid, PickPlace, StepResult, _pose, _rot_down   # noqa: PLC0415
    import numpy as np   # noqa: PLC0415

    class Handover(PickPlace):
        def ho_cfg(self) -> dict | None:
            ho = self.rc.get("handover")
            return ho if isinstance(ho, dict) and ho else None

        def withhold(self, report) -> list[str]:
            ids = super().withhold(report)
            return ids + ["kit:relay"] if (self.ho_cfg() and "relay" in self.rc) else ids

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch == "relay":
                return _allowed_new(self, branch, reason)
            return super()._allowed(branch, reason)

        # -------------------------------------------------------------- geometry
        @staticmethod
        def _wrap(a: float) -> float:
            return (a + math.pi) % (2 * math.pi) - math.pi

        def dims(self):
            s = sorted((float(v) for v in self.size), reverse=True)
            return s[0], s[1], s[2]            # length, width, thickness

        def slot_region(self, widen: float = 0.0) -> dict:
            sl = self.ho_cfg()["slot"]
            c = self.to_world([sl["center"][0], sl["center"][1], sl["surface_z"]])
            return {"c": c[:2], "half": np.asarray(sl.get("half", [0.14, 0.06]), float) + widen, "z": float(c[2]),
                    "key": "slot"}

        def _ck_with(self, side: str, other_q, other_finger: float, *, finger_q=None, attached=None, env_fingers=False):
            other = "right" if side == "left" else "left"
            c, r, _ = self.models[other].spheres_world(np.asarray(other_q, float), float(other_finger))
            kw = {"other_spheres": (c, r)}
            if finger_q is not None:
                kw["finger_q"] = finger_q
            if attached is not None:
                kw["attached"] = attached
            if env_fingers:
                kw["ignore_env"] = "fingers"
            return kw

        @staticmethod
        def _held_spheres(L: float, across: float, down: float, g: float, along0: float = 0.0):
            """An item held in the TCP frame (x ahead along its length, y across the fingers, z down): spheres through
            its volume; `along0` = where its middle sits along the hand's x from the pads."""
            r = max(0.012, across / 2)
            zc = TIP_BELOW_TCP + down / 2 - g
            ns = max(1, int(math.ceil(L / r)))
            nz = max(1, int(math.ceil(down / r)))
            C = [[PAD_X + along0 + ((i + 0.5) / ns - 0.5) * L, 0.0, zc + ((j + 0.5) / nz - 0.5) * down]
                 for i in range(ns) for j in range(nz)]
            return np.asarray(C, float), np.full(len(C), r)

        def plan_handover(self, it):
            """IK only: the giver's grasp (the kit's), its handover pose and roll, the taker's grasp and the release in
            the slot. -> dict or None."""
            ho = self.ho_cfg()
            n = int(ho.get("steps", 6))
            holds = [self.to_world(np.asarray(ho["hold_at"], float) + np.asarray(d, float))
                     for d in ([0, 0, 0], [0, 0, 0.04], [-0.04, 0, 0], [0, -0.04, 0], [0, 0.04, 0], [0.04, 0, 0.04])]
            for hold in holds:
                p = self._plan_handover_at(it, ho, hold, n)
                if p is not None:
                    return p
            return None

        def _plan_handover_at(self, it, ho, hold, n):
            L, W, H = self.dims()
            giver, taker = ho.get("giver", "left"), ho.get("taker", "right")
            a = float(it.yaw if it.major >= it.minor else it.yaw + math.pi / 2)
            oq_g = self.open_q(it)
            g_g = self.grip_depth(it)
            td = float(ho.get("taker_depth", 0.022))
            oq_t = float(min(GRIPPER.max_opening_per_finger, H / 2 + 0.012))
            sl = ho["slot"]
            sreg = self.slot_region()
            s_yaw = math.radians(float(sl.get("yaw_deg", 0.0))) + self._stage_yaw()
            clear = float(sl.get("drop_clear", 0.006))
            home_g = np.asarray(self.home, float)
            for flip in (False, True):
                gp = self.plan_grasp(giver, it, flip)
                if gp is None:
                    continue
                pose, qg, pre, qp, yaw = gp
                # the hand may also turn the item about the vertical on the way up (a rigid hold): the hold yaw is the
                # grasp's, else the nearest of the slot's two (the item's length along the slot)
                sy0 = math.radians(float(ho["slot"].get("yaw_deg", 0.0))) + self._stage_yaw()
                hys = [yaw] + sorted((sy0, sy0 + math.pi), key=lambda v: abs(self._wrap(v - yaw)))
                for hy in hys:
                    u = np.array([math.cos(hy), math.sin(hy), 0.0])     # the giver's hand x = along the item
                    Rh = _rot_down(hy)
                    # the item's middle sits PAD_X ahead of the TCP at the pads' height
                    hp = _pose(Rh, hold - Rh[:, 2] * (TIP_BELOW_TCP + H / 2 - g_g) - Rh[:, 0] * PAD_X)
                    att_g = self._held_spheres(L * 0.5, W, H, g_g)   # only the middle of it near the pads (the rest swept below)
                    ck_hold = {**self._ck(giver, holding=False), "attached": att_g}
                    ck_hold.pop("dynamic", None)
                    q_hp = self.planners[giver].ik(hp, qp, collision_kwargs=ck_hold, restarts=4)
                    if q_hp is None:
                        self.note("handover_unreachable", stage="hold pose", flip=flip)
                        continue
                    base_y = float(self.desc.arms[giver].base_pose[1])
                    for th in (math.pi / 2, -math.pi / 2):
                        arc, q, ok = [], q_hp, True
                        for k in range(1, n + 1):
                            pk = self._about(hp, hold, u, th * k / n)
                            q = self.planners[giver].ik(pk, q, collision_kwargs={k2: v for k2, v in ck_hold.items() if k2 != "attached"},
                                                        restarts=4)
                            if q is None:
                                ok = False
                                break
                            arc.append((pk, q))
                        if not ok:
                            continue
                        end, q_end = arc[-1]
                        appr = end.matrix[:3, 2]
                        if (appr[1] * (hold[1] - base_y)) <= 0.0:   # the giver's hand must end on its own side of the item
                            continue
                        # the taker: top-down on the free half, across the thickness, hand x along the item
                        for sgn in (1.0, -1.0):
                            tp = hold + u * sgn * float(ho.get("taker_from_mid", 0.05))
                            top = hold[2] + W / 2
                            for ty in (hy, hy + math.pi):
                                Rt = _rot_down(ty)
                                pt = np.array([tp[0], tp[1], top - td + TIP_BELOW_TCP]) - Rt[:, 0] * PAD_X
                                tg = _pose(Rt, pt)
                                ck_t = self._ck_with(taker, q_end, W / 2, finger_q=oq_t, env_fingers=True)
                                # the last few cm are next to the giver's fingers: the arm-arm check is left to the pre-grasp
                                q_tg = self.planners[taker].ik(tg, home_g, collision_kwargs={k2: v for k2, v in ck_t.items()
                                                                                             if k2 != "other_spheres"}, restarts=6)
                                if q_tg is None:
                                    continue
                                tpre = tg.translated(dz=0.07)
                                q_tpre = self.planners[taker].ik(tpre, q_tg, collision_kwargs=self._ck_with(taker, q_end, W / 2, finger_q=oq_t),
                                                                 restarts=4)
                                if q_tpre is None:
                                    continue
                                # the giver backs out along its approach (sideways), fingers open
                                gb = _pose(end.matrix[:3, :3], end.matrix[:3, 3] - appr * 0.08)
                                q_gb = self.planners[giver].ik(gb, q_end, collision_kwargs={"finger_q": oq_g, "ignore_env": "fingers"}, restarts=4)
                                if q_gb is None:
                                    continue
                                # release in the slot: the item's middle over the slot centre, its length along the slot
                                # (the taker's hand x points along the item; its middle is -sgn*taker_from_mid along it)
                                att_t = self._held_spheres(L, H, W, td, along0=-sgn * float(ho.get("taker_from_mid", 0.05)) * (1 if ty == hy else -1))
                                rel = None
                                for ry in (s_yaw, s_yaw + math.pi):
                                    Rr = _rot_down(ry)
                                    ex = Rr[:, 0]
                                    # where the pads go so that the item's middle lands on the slot centre
                                    mid_off = -sgn * float(ho.get("taker_from_mid", 0.05)) * (1 if ty == hy else -1)
                                    pc = np.array([sreg["c"][0], sreg["c"][1], sreg["z"] + clear + W - td + TIP_BELOW_TCP]) - ex * mid_off
                                    rp = _pose(Rr, pc - ex * PAD_X)
                                    ckr = {**self._ck(taker), "attached": att_t, "ignore_env": "fingers"}
                                    ckr.pop("dynamic", None)
                                    ckr.pop("other_spheres", None)
                                    q_r = self.planners[taker].ik(rp, q_tpre, collision_kwargs=ckr, restarts=6)
                                    if q_r is None:
                                        continue
                                    rpre = rp.translated(dz=0.08)
                                    q_rpre = self.planners[taker].ik(rpre, q_r, collision_kwargs={k2: v for k2, v in ckr.items() if k2 != "ignore_env"},
                                                                     restarts=4)
                                    if q_rpre is None:
                                        continue
                                    rel = (rp, q_r, rpre, q_rpre, ry)
                                    break
                                if rel is None:
                                    continue
                                return {"giver": giver, "taker": taker, "gp": gp, "hp": hp, "q_hp": q_hp, "arc": arc,
                                        "q_end": q_end, "th": th, "tg": tg, "q_tg": q_tg, "tpre": tpre, "q_tpre": q_tpre,
                                        "gb": gb, "q_gb": q_gb, "rel": rel, "oq_g": oq_g, "oq_t": oq_t, "att_g": att_g,
                                        "att_t": att_t, "H": H, "W": W, "L": L, "td": td}
            return None

        # -------------------------------------------------------------- the motion
        def handover(self, it, p=None) -> StepResult:
            p = p if p is not None else self.plan_handover(it)
            self.note("handover_plan", item=it.as_dict(), ok=p is not None,
                      plan=None if p is None else {"giver": p["giver"], "taker": p["taker"], "roll_deg": round(math.degrees(p["th"]), 1),
                                                   "release_yaw_deg": round(math.degrees(p["rel"][4]), 1)})
            if p is None:
                return StepResult(False, "no reachable handover (giver grasp, roll, taker grasp and slot release)")
            gv, tk = p["giver"], p["taker"]
            # 1. the giver picks it (the kit's pick: approach, descend, close, lift)
            r = self.pick_item_step(gv, it, p["gp"])
            if not r.ok:
                self.held = None
                return r
            self.held = p["att_g"]
            ck_hold = {**self._ck(gv, holding=True), "attached": p["att_g"]}
            ck_hold.pop("dynamic", None)
            self.caption("carry it up to hand it over", cam=f"wrist_{gv[0]}")
            r = self.plan_and_go(gv, p["q_hp"], holding=True, label="to the handover", ck=ck_hold)
            if not r.ok:
                return self._abort(gv, p, r.reason)
            self.caption("roll it a quarter turn in the hand")
            ck_roll = {**ck_hold, "ignore_env": "fingers"}
            for k, (pk, qk) in enumerate(p["arc"]):
                r = self.linear(gv, pk, holding=True, label=f"roll {k + 1}/{len(p['arc'])}", ck=ck_roll, stroke=True)
                if not r.ok:   # a straight line through a wrist singularity jumps: the planned joint goal of this step
                    # (held in the air, nothing touches the item, so the path between two roll steps is free)
                    r = self.plan_and_go(gv, qk, holding=True, label=f"roll {k + 1}/{len(p['arc'])} (joint)", ck=ck_hold)
                if not r.ok:
                    return self._abort(gv, p, r.reason)
            self.ex.settle(0.3)
            # 2. the taker comes down on the free half and closes across the thickness
            self.caption("the other hand takes it", cam=f"wrist_{tk[0]}")
            self.ex.gripper(tk, p["oq_t"], max_time=0.8)
            ck_t = {**self._ck(tk, finger_q=p["oq_t"])}
            ck_t.pop("dynamic", None)
            r = self.plan_and_go(tk, p["q_tpre"], label="to take it", ck=ck_t)
            if not r.ok:
                return self._abort(gv, p, r.reason)
            ck_td = {"finger_q": p["oq_t"], "ignore_env": "fingers"}
            r = self.linear(tk, p["tg"], label="descend to take it", ck=ck_td)
            if not r.ok and "joint jump" in str(getattr(self.planners[tk], "last_status", "")):
                r = self.plan_and_go(tk, p["q_tg"], label="descend to take it (joint)", ck=ck_td)
            if not r.ok:
                self.linear(tk, p["tpre"], label="back up", ck=ck_td)
                self.park_side(tk)
                return self._abort(gv, p, r.reason)
            self.ex.settle(0.1)
            half = p["H"] / 2
            gr = self.ex.gripper(tk, max(0.0, half - self.GRIP_PRELOAD), torque=GRIPPER.feedforward_torque, max_time=2.5, speed=0.02)
            pos = float(gr.info.get("position", 0.0))
            self.note("close", side=tk, finger=round(pos, 4), expect=round(half, 4), handover=True)
            if pos < half - self.GRIP_PRELOAD - 0.002:
                self.ex.gripper(tk, p["oq_t"], max_time=0.6)
                self.linear(tk, p["tpre"], label="back up (missed)", ck=ck_td)
                self.park_side(tk)
                return self._abort(gv, p, f"the taking hand missed: fingers closed to {2e3 * pos:.0f} mm (item {2e3 * half:.0f} mm)")
            # 3. the giver lets go and backs out sideways
            self.caption("let go with the first hand")
            self.ex.gripper(gv, p["oq_g"], max_time=0.8)
            self.ex.settle(0.3)
            self.linear(gv, p["gb"], label="first hand out", ck={"finger_q": p["oq_g"], "ignore_env": "fingers"}, stroke=True)
            self.park_side(gv)
            g2 = float(getattr(self.bench.refresh(), tk).gripper.position)
            try:   # how the item hangs in the taking hand (the pole camera over the handover point; a note only)
                hc = np.asarray(p["hp"].matrix[:3, 3], float)
                reg = {"c": hc[:2], "half": np.array([0.16, 0.16]), "z": float(self.region("pick")["z"]), "key": "handover"}
                self.note("held_look", seen=[c.as_dict() for c in self.cuboids(self.read_fresh("top"), reg, "top")][:4])
            except Exception as e:  # noqa: BLE001
                self.note("held_look", error=repr(e)[:120])
            if g2 < half - 0.007:
                self.ex.gripper(tk, p["oq_t"], max_time=0.6)
                self.held = None
                self.park_side(tk)
                return StepResult(False, f"the item slipped out of the taking hand (fingers {2e3 * g2:.0f} mm)")
            # 4. the taker lowers it on edge into the slot
            self.held = p["att_t"]
            rp, q_r, rpre, q_rpre, _ = p["rel"]
            ckr = {**self._ck(tk, holding=True), "attached": p["att_t"]}
            ckr.pop("dynamic", None)
            self.caption("lower it on its edge into the slot", cam=f"wrist_{tk[0]}")
            r = self.plan_and_go(tk, q_rpre, holding=True, label="to the slot", ck=ckr)
            if not r.ok:
                return self._drop(tk, p, r.reason)
            r = self.linear(tk, rp, holding=True, label="down into the slot", ck={**ckr, "ignore_env": "fingers"}, stroke=True,
                            contact_tail=0.02)
            if not r.ok:
                return self._drop(tk, p, r.reason)
            self.ex.settle(0.1)
            self.caption("release")
            self.ex.gripper(tk, p["oq_t"], max_time=0.8)
            self.ex.settle(0.3)
            self.held = None
            self.linear(tk, rpre, label="retreat", ck={"finger_q": p["oq_t"], "ignore_env": "fingers"}, stroke=True)
            self.park()
            return StepResult(True, "")

        def park_side(self, side: str) -> None:
            r = self.plan_and_go(side, self.home, label=f"park {side}")
            if not r.ok:
                self.note("park_failed", side=side, reason=r.reason)

        def _abort(self, gv: str, p: dict, why: str) -> StepResult:
            """The handover failed before the taker held it: the giver sets it back down where it is (opens low)."""
            self.ex.gripper(gv, p["oq_g"], max_time=0.8)
            self.held = None
            self.park()
            return StepResult(False, f"handover failed: {why}")

        def _drop(self, tk: str, p: dict, why: str) -> StepResult:
            self.ex.gripper(tk, p["oq_t"], max_time=0.8)
            self.held = None
            self.park()
            return StepResult(False, f"could not lower it into the slot: {why}")

        def verify_slot(self):
            """The item standing on its long edge in the slot: a blob in the slot region as high as its width (+-8 mm)."""
            L, W, H = self.dims()
            fr = self.read_fresh("top")
            cs = self.cuboids(fr, self.slot_region(), "top")
            got = None
            for c in cs:
                if abs(c.height - W) <= 0.012 and c.major <= L + 0.03 and c.major >= 0.6 * L and c.minor <= H + 0.03:
                    got = c
                    break
            self.note("verify_slot", ok=got is not None, seen=[c.as_dict() for c in cs][:6])
            return got is not None, got

        def run_step(self, action) -> dict:
            ho = self.ho_cfg()
            if not ho:
                return super().run_step(action)
            retries = 1 if self.mainline else int(self.cfg.get("retries", 2))
            verdict = {"success": False, "reason": "", "attempts": 0}
            for attempt in range(1, retries + 1):
                verdict["attempts"] = attempt
                cs, it = self.look("pick")
                if it is None:
                    ok, got = self.verify_slot()
                    if ok:
                        return {"success": True, "reason": "", "attempts": attempt}
                    verdict["reason"] = "item not seen at the pick spot by the pole camera"
                    break
                self.obstacles = self.items_only([c for c in cs if c is not it and np.linalg.norm(c.center[:2] - it.center[:2]) > 0.02])
                p = self.plan_handover(it)
                if p is None and "relay" in self.rc:   # the challenge: outside the handover's reach band
                    why = str(ho.get("relay_say") or "the item lies where the handing hand cannot pick it up for the handover")
                    if not self._allowed("relay", why):
                        verdict["reason"] = why
                        break
                    self.caption("move it within reach first")
                    r = self.move_aside(it, key="relay")
                    self.note("relay", ok=r.ok, reason=r.reason)
                    if not r.ok:
                        verdict["reason"] = r.reason
                        self.held = None
                        continue
                    cs, it = self.look("pick")
                    if it is None:
                        verdict["reason"] = "item not seen at the pick spot by the pole camera"
                        continue
                    self.obstacles = self.items_only([c for c in cs if c is not it and np.linalg.norm(c.center[:2] - it.center[:2]) > 0.02])
                    p = None
                r = self.handover(it, p)
                if not r.ok:
                    verdict["reason"] = r.reason
                    self.held = None
                    continue
                ok, got = self.verify_slot()
                if ok:
                    return {"success": True, "reason": "", "attempts": attempt, "arm": ho.get("taker", "right")}
                verdict["reason"] = "the item is not standing in the slot (pole camera)"
            return verdict

    return Handover


def make_flip_over():
    import numpy as np   # noqa: PLC0415 - box side
    from lab_autonomy import perception as P   # noqa: PLC0415
    from lab_autonomy.capacity import GRIPPER   # noqa: PLC0415
    from lab_autonomy.executor import StepResult   # noqa: PLC0415
    from lab_autonomy.transfer import PAD_X, TIP_BELOW_TCP, _pose, _rot_down   # noqa: PLC0415

    from .routine import Cuboid, PickPlace, _chroma   # noqa: PLC0415

    class FlipOver(PickPlace):
        """Label side down -> label side up by two pivots against the support (see the module doc)."""

        BRANCHES = {"turn_round": ("REGRASP",), "clear_landing": ("REPLAN_TO_OBSERVED",)}

        def fl_cfg(self) -> dict:
            return dict(self.rc.get("flip") or {})

        def withhold(self, report) -> list[str]:
            """The mainline: the box's own motion (stand / tip it over label up, the pick and place) runs; the
            challenge recoveries are withheld: kit:turn_round (the label faces the way it cannot be tipped: lift the
            standing box, turn it half round, set it down) and kit:clear_landing (something lies where it would land:
            move that aside first)."""
            return super().withhold(report) + ["kit:turn_round", "kit:clear_landing"]

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch not in self.BRANCHES:
                return super()._allowed(branch, reason)
            if not self.mainline:
                return True
            want = self.BRANCHES[branch]
            if self.next_action in want:
                return True
            if (self.kit or {}).get("restore_branch") and getattr(self, "cur_action", None) in want:
                return True
            self.withheld_fired.append({"id": f"kit:{branch}", "reason": reason})
            if self.report_fn is not None:
                try:
                    self.report_fn(f"kit:{branch}", reason)
                except Exception:  # noqa: BLE001
                    pass
            return False

        def ro_cfg(self):   # the kit's pivot (pivot 1) reads its settings here while a flip runs
            if getattr(self, "_flipping", False):
                fl = self.fl_cfg()
                return {"steps": int(fl.get("steps", 9)), "grip_from_top": float(fl.get("grip_from_top", 0.035))}
            return super().ro_cfg()

        def _dims(self):
            L, w, h = (float(v) for v in self.size)
            return L, w, h

        def face_state(self, it) -> str:
            """Which big face is up: 'label' | 'plain' | 'unknown' (the top face's mean colour against the two faces'
            colours, as chromaticity so the room's light shifts both alike)."""
            fl = self.fl_cfg()
            v = it.extra.get("rgb")
            if v is None or fl.get("label_rgb") is None or fl.get("plain_rgb") is None:
                return "unknown"
            ch = _chroma(np.asarray(v, float))
            dl = float(np.linalg.norm(ch - _chroma(fl["label_rgb"])))
            dp = float(np.linalg.norm(ch - _chroma(fl["plain_rgb"])))
            st = "label" if dl < dp else "plain"
            self.note("face_up_read", rgb=v, d_label=round(dl, 4), d_plain=round(dp, 4), state=st)
            return st

        def standing(self, cs, near=None):
            """The box stood on an end: a blob as high as its length whose top is its end face (w x h, +2.5 cm for
            the oblique view), nearest `near` (within 8 cm) when given."""
            L, w, h = self._dims()
            best = None
            for c in cs or []:
                if abs(c.height - L) > 0.02 or c.major > max(w, h) + 0.025 or c.minor < min(w, h) - 0.02:
                    continue
                d = 0.0 if near is None else float(np.linalg.norm(c.center[:2] - np.asarray(near[:2], float)))
                if near is not None and d > 0.08:
                    continue
                if best is None or d < best[0]:
                    best = (d, c)
            return None if best is None else best[1]

        def pivot_plan(self, gxy, z_tips: float, u, B, deg: float, label: str, sides=None):
            """One pivot (IK only, offline-checkable): a top-down grasp across the box's width w (hand x along +-u,
            the pads centred on `gxy`, their tips at `z_tips`), turned about the support edge through B along u x z by
            `deg` degrees in `steps` straight-line moves (the kit's pivot, D58, stopped where gravity finishes the
            turn), then the open hand backs out along its approach and up. -> dict or None (`pivot_why` says why)."""
            fl = self.fl_cfg()
            L, w, h = self._dims()
            u = np.asarray(u, float)
            u = u / max(1e-9, float(np.linalg.norm(u)))
            oq = float(min(GRIPPER.max_opening_per_finger, w / 2 + 0.012))
            n = int(fl.get("steps", 9))
            back = float(fl.get("back_m", 0.07))
            axis = np.cross(u, np.array([0.0, 0.0, 1.0]))
            B = np.asarray(B, float)
            sides = sides or sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - gxy[1]))
            self.pivot_why = getattr(self, "pivot_why", [])
            for side in sides:
                pl = self.planners[side]
                q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
                ckg = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
                ckg.pop("dynamic", None)
                for sgn in (1, -1):
                    Rg = _rot_down(math.atan2(sgn * u[1], sgn * u[0]))
                    grasp = _pose(Rg, np.array([gxy[0], gxy[1], z_tips + TIP_BELOW_TCP]) - Rg[:, 0] * PAD_X)
                    qg = None
                    for sd in (q0, self.home):
                        qg = pl.ik(grasp, sd, collision_kwargs=ckg, restarts=4)
                        if qg is not None:
                            break
                    if qg is None:
                        self.pivot_why.append(f"{label} {side}{sgn:+d}: grasp")
                        continue
                    pre = qp = None
                    for dz in (0.08, 0.05):
                        for sd in (qg, self.home):
                            qp = pl.ik(grasp.translated(dz=dz), sd, collision_kwargs=self._ck(side, finger_q=oq), restarts=4)
                            if qp is not None:
                                pre = grasp.translated(dz=dz)
                                break
                        if qp is not None:
                            break
                    if qp is None:
                        self.pivot_why.append(f"{label} {side}{sgn:+d}: pre")
                        continue
                    arc, q, ok = [], qg, True
                    for k in range(1, n + 1):
                        pk = self._about(grasp, B, axis, math.radians(deg) * k / n)
                        q = pl.ik(pk, q, collision_kwargs=ckg, restarts=4)
                        if q is None:
                            ok = False
                            break
                        arc.append(pk)
                    if not ok:
                        self.pivot_why.append(f"{label} {side}{sgn:+d}: arc {len(arc) + 1}/{n}")
                        continue
                    end = arc[-1]
                    appr = end.matrix[:3, 2]
                    out = _pose(end.matrix[:3, :3], end.matrix[:3, 3] - appr * back)
                    if pl.ik(out, q, collision_kwargs=ckg, restarts=4) is None:
                        self.pivot_why.append(f"{label} {side}{sgn:+d}: out")
                        continue
                    return {"side": side, "sgn": sgn, "grasp": grasp, "q_grasp": qg, "pre": pre, "q_pre": qp, "arc": arc,
                            "out": out, "up": out.translated(dz=0.05), "open_q": oq, "half": w / 2,
                            "pivot": [round(float(v), 4) for v in B], "deg": deg}
            return None

        def stand_plan(self, cxy, zsup: float, u):
            """Pivot 1: the box lying flat (centre `cxy`) is raised by its +u end about its -u end's bottom edge until
            gravity stands it on that end (`stand_deg`, default 80; it balances at atan(L/h)). -> (plan, standing
            footprint centre xy)."""
            fl = self.fl_cfg()
            L, w, h = self._dims()
            u = np.asarray(u, float)
            g = float(min(h / 2 + 0.004, h - 0.012))
            dtop = float(fl.get("grip_from_top", 0.035))
            B = np.array([cxy[0] - u[0] * L / 2, cxy[1] - u[1] * L / 2, zsup])
            gxy = np.asarray(cxy[:2], float) + u[:2] * (L / 2 - dtop)
            p = self.pivot_plan(gxy, zsup + h - g, u, B, float(fl.get("stand_deg", 80.0)), "stand")
            return p, B[:2] - u[:2] * h / 2

        def tip_plan(self, sxy, zsup: float, u):
            """Pivot 2: the box standing on an end (footprint centre `sxy`, its label facing +u) is grasped top-down
            across its width at its top and turned the same way about its bottom edge on the -u side past its
            balance (`tip_deg`, default 40; it balances at atan(h/L)); let go, it falls on over onto the face opposite
            its label, so it lands label up. -> (plan, lying centre xy)."""
            fl = self.fl_cfg()
            L, w, h = self._dims()
            u = np.asarray(u, float)
            B = np.array([sxy[0] - u[0] * h / 2, sxy[1] - u[1] * h / 2, zsup])
            p = self.pivot_plan(np.asarray(sxy[:2], float), zsup + L - float(fl.get("top_grip", 0.03)), u, B,
                                float(fl.get("tip_deg", 40.0)), "tip")
            return p, B[:2] - u[:2] * L / 2

        def lie_ok(self, cxy, u) -> bool:
            """Where the box will land flat: on the deck's taught pick region and clear of the place (tray) region."""
            L, w, h = self._dims()
            u = np.asarray(u, float)
            a = np.array([-u[1], u[0]])
            corners = [np.asarray(cxy[:2]) + su * u[:2] * L / 2 + sa * a * w / 2 for su in (-1, 1) for sa in (-1, 1)]
            pk, pc = self.region("pick"), self.region("place")
            thalf = np.asarray(pc["half"], float) + np.array([0.09, 0.09])
            for c in corners:
                if np.any(np.abs(c - np.asarray(pk["c"])) > np.asarray(pk["half"])):
                    return False
            lo, hi = np.min(corners, axis=0), np.max(corners, axis=0)
            if np.all(hi > np.asarray(pc["c"]) - thalf) and np.all(lo < np.asarray(pc["c"]) + thalf):
                return False
            return True

        def flip_plan(self, it):
            """Which end to raise (the box tumbles toward the other end) and the two pivots' arms, where both pivots,
            the landing spot and the pick and place after them work. -> dict or None."""
            L, w, h = self._dims()
            e = np.array([math.cos(it.yaw), math.sin(it.yaw), 0.0])
            if it.minor > it.major:
                e = np.array([-e[1], e[0], 0.0])
            zsup = float(it.extra.get("support_z", it.center[2] - it.height))
            tried = []
            self.pivot_why = []
            for u in (e, -e):
                p1, sxy = self.stand_plan(it.center[:2], zsup, u)
                if p1 is None:
                    tried.append("stand")
                    continue
                p2, lxy = self.tip_plan(sxy, zsup, u)
                if p2 is None:
                    tried.append("tip")
                    continue
                if not self.lie_ok(lxy, u):
                    tried.append("landing")
                    continue
                lie = Cuboid(np.array([lxy[0], lxy[1], zsup + h]), L, w, h, float(math.atan2(u[1], u[0])), 500)
                side, _ = self.choose_arm(lie)
                if side is None:
                    tried.append("pick after")
                    continue
                return {"u": u, "p1": p1, "p2": p2, "stand_xy": sxy, "lie_xy": lxy, "zsup": zsup}
            self.note("flip_unreachable", tried=tried, why=list(self.pivot_why))
            return None

        def do_pivot(self, p, cs, near, what: str) -> StepResult:
            """Run one pivot plan: open, pre-grasp (planned round the other items), straight down, force close,
            the turn, let go (gravity finishes the turn), back out, up, park."""
            side, oq = p["side"], p["open_q"]
            self.obstacles = self.items_only([o for o in cs if np.linalg.norm(o.center[:2] - np.asarray(near[:2])) > 0.09])
            self.ex.gripper(side, oq, max_time=0.8)
            r = self.plan_and_go(side, p["q_pre"], label=f"pre-grasp ({what})", ck=self._ck(side, finger_q=oq))
            if not r.ok:
                return r
            ck_d = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
            ck_d.pop("dynamic", None)
            r = self.linear(side, p["grasp"], label="descend", ck=ck_d)
            if not r.ok:
                return r
            self.ex.settle(0.1)
            half = p["half"]
            gr = self.ex.gripper(side, max(0.0, half - self.GRIP_PRELOAD), torque=GRIPPER.feedforward_torque, max_time=2.5,
                                 speed=0.02)
            pos = float(gr.info.get("position", 0.0))
            self.note("close", side=side, finger=round(pos, 4), expect=round(half, 4), pivot=what)
            if pos < half - self.GRIP_PRELOAD - 0.002:
                self.ex.gripper(side, oq, max_time=0.6)
                self.linear(side, p["pre"], label="retreat (missed)", ck=ck_d)
                self.park()
                return StepResult(False, f"grasp missed ({what}): fingers closed to {2e3 * pos:.0f} mm (box {2e3 * half:.0f} mm)")
            for k, pk in enumerate(p["arc"]):
                r = self.linear(side, pk, label=f"{what} {k + 1}/{len(p['arc'])}", ck=ck_d)
                if not r.ok:
                    self.ex.gripper(side, oq, max_time=0.8)
                    self.held = None
                    self.park()
                    return StepResult(False, f"could not {what} the box: {r.reason}")
            self.ex.settle(0.15)
            self.caption("let go")
            self.ex.gripper(side, oq, max_time=0.8)
            self.ex.settle(0.6)
            self.held = None
            self.linear(side, p["out"], label="hand out", ck=ck_d, stroke=True)
            self.linear(side, p["up"], label="up", ck=ck_d, stroke=True)
            self.park()
            return StepResult(True, "", info={"side": side})

        def flip_over(self, it, cs) -> StepResult:
            plan = self.flip_plan(it)
            self.note("flip_plan", item=it.as_dict(), plan=None if plan is None else {
                "u": [round(float(v), 3) for v in plan["u"]], "stand_arm": plan["p1"]["side"], "tip_arm": plan["p2"]["side"],
                "stand_xy": [round(float(v), 4) for v in plan["stand_xy"]], "lie_xy": [round(float(v), 4) for v in plan["lie_xy"]]})
            if plan is None:
                return StepResult(False, "the box cannot be turned over where it lies (no reachable pair of pivots)")
            self._flip_u = plan["u"]
            self.caption("the box lies label side down: stand it on one end", cam=f"wrist_{plan['p1']['side'][0]}")
            r = self.do_pivot(plan["p1"], cs, it.center, "stand up")
            if not r.ok:
                return r
            return self.tip_from_standing(None, plan["stand_xy"], plan["zsup"])

        def label_dir(self, st):
            """Which way the label of a box standing on an end faces, read by the pole camera: the box's vertical face
            toward the camera (its footprint axis nearest the camera's direction, at the item master's half extent),
            seen obliquely: its typical pixel against its own brightest pixels (face_contrast), split at the task's
            label_split (the label face is the dark panel under light print, the plain face its own board). -> unit
            vector (world, level) of the label's normal, or None."""
            fl = self.fl_cfg()
            L, w, h = self._dims()
            fr = self.read_fresh("top")
            pts, rgb = P.deproject(fr)
            if rgb is None or len(rgb) != len(pts):
                return None
            rgb = np.asarray(rgb, float)
            cxy = np.asarray(st.center[:2], float)
            cam = np.asarray(self.desc.cameras["top"].mount_pose[:2], float)
            dc = cam - cxy
            dc = dc / max(1e-9, float(np.linalg.norm(dc)))
            ax = [np.array([math.cos(st.yaw), math.sin(st.yaw)]), np.array([-math.sin(st.yaw), math.cos(st.yaw)])]
            k = int(np.argmax([abs(float(a @ dc)) for a in ax]))
            n = ax[k] * (1.0 if float(ax[k] @ dc) > 0 else -1.0)   # the footprint axis toward the camera
            lat = ax[1 - k]
            zsup = float(st.extra.get("support_z", st.center[2] - st.height))
            d = pts[:, :2] - cxy
            along, side = d @ n, d @ lat
            half = h / 2
            m = ((along > half - 0.015) & (along < half + 0.03) & (np.abs(side) < w / 2 - 0.012)
                 & (pts[:, 2] > zsup + 0.025) & (pts[:, 2] < zsup + L - 0.03))
            if int(m.sum()) < 25:
                self.note("label_dir", seen=int(m.sum()), state="unknown")
                return None
            v = rgb[m].mean(axis=0)
            # lineage 12 (jh-l12-flipsplit): self-referenced. The side's typical pixel against its own brightest pixels
            # (the label face: the dark panel under its light print; the plain face: its own board), both lit by the
            # same light, split from the task's own label / plain colours. The old read (the side against the box's
            # top end, lit by the key light instead of the room, at a hand-set per-task split) is logged only.
            top = st.extra.get("rgb")
            ratio = float(np.mean(v)) / max(1.0, float(np.mean(top))) if top is not None else float(np.mean(v)) / 255.0
            q, p50, p95 = face_contrast(rgb[m], pts[m, 2])
            split = label_split(fl.get("label_rgb") or (), fl.get("plain_rgb") or ())
            if split is None:
                self.note("label_dir", seen=int(m.sum()), rgb=[round(float(x), 1) for x in v], side_p50_p95=round(q, 4),
                          state="unknown", why="the label is not darker than the board in every colour")
                return None
            toward = q < split
            self.note("label_dir", seen=int(m.sum()), rgb=[round(float(x), 1) for x in v], top_rgb=top,
                      side_top_lum=round(ratio, 4), side_p50_p95=round(q, 4), p50=round(p50, 5), p95=round(p95, 5),
                      split=round(split, 4), state="toward the camera" if toward else "away from the camera")
            u = n if toward else -n
            return np.array([u[0], u[1], 0.0])

        def turn_plan(self, st, deg: float = 180.0):
            """Lift the standing box a little by its top (top-down, across its width), turn it `deg` about its own
            vertical axis in 15-degree straight-line steps, set it down: IK only. -> dict or None."""
            fl = self.fl_cfg()
            L, w, h = self._dims()
            zsup = float(st.extra.get("support_z", st.center[2] - st.height))
            gxy = np.asarray(st.center[:2], float)
            yaw = st.yaw if st.major >= st.minor else st.yaw + math.pi / 2   # fingers across the larger top extent's normal
            oq = float(min(GRIPPER.max_opening_per_finger, w / 2 + 0.012))
            lift = float(fl.get("turn_lift", 0.02))
            k = max(2, int(round(abs(deg) / 15.0)))
            sides = sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - gxy[1]))
            for side in sides:
                pl = self.planners[side]
                q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
                ckg = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
                ckg.pop("dynamic", None)
                for y0 in (yaw + math.pi / 2, yaw - math.pi / 2):   # hand x across the width w: fingers close on w
                    for sgn in (1, -1):
                        Rg = _rot_down(y0)
                        grasp = _pose(Rg, np.array([gxy[0], gxy[1], zsup + L - float(fl.get("turn_grip", 0.05)) + TIP_BELOW_TCP])
                                      - Rg[:, 0] * PAD_X)
                        qg = pl.ik(grasp, q0, collision_kwargs=ckg, restarts=4)
                        if qg is None:
                            qg = pl.ik(grasp, self.home, collision_kwargs=ckg, restarts=4)
                        if qg is None:
                            continue
                        pre = grasp.translated(dz=0.06)
                        qp = pl.ik(pre, qg, collision_kwargs=self._ck(side, finger_q=oq), restarts=4)
                        if qp is None:
                            continue
                        up = grasp.translated(dz=lift)
                        steps, q, ok = [], pl.ik(up, qg, collision_kwargs=ckg, restarts=4), True
                        if q is None:
                            continue
                        Bz = np.array([gxy[0], gxy[1], 0.0])
                        for i in range(1, k + 1):
                            pk = self._about(up, Bz, np.array([0.0, 0.0, 1.0]), sgn * math.radians(deg) * i / k)
                            q = pl.ik(pk, q, collision_kwargs=ckg, restarts=4)
                            if q is None:
                                ok = False
                                break
                            steps.append(pk)
                        if not ok:
                            continue
                        down = steps[-1].translated(dz=-lift + 0.002)
                        if pl.ik(down, q, collision_kwargs=ckg, restarts=4) is None:
                            continue
                        return {"side": side, "grasp": grasp, "pre": pre, "q_pre": qp, "up": up, "turn": steps, "down": down,
                                "out": down.translated(dz=0.07), "open_q": oq, "half": w / 2}
            return None

        def turn_round(self, st, cs) -> StepResult:
            """The recovery (withheld in the mainline): the label faces the way the box cannot be tipped over from
            here, so lift it a little by its top, turn it half round, set it down where it stood."""
            p = self.turn_plan(st)
            self.note("turn_plan", item=st.as_dict(), side=None if p is None else p["side"])
            if p is None:
                return StepResult(False, "the standing box cannot be lifted and turned round (no reachable grasp)")
            side, oq = p["side"], p["open_q"]
            self.obstacles = self.items_only([o for o in cs if np.linalg.norm(o.center[:2] - st.center[:2]) > 0.09])
            self.caption("turn the box round so its label faces the other way", cam=f"wrist_{side[0]}")
            self.ex.gripper(side, oq, max_time=0.8)
            r = self.plan_and_go(side, p["q_pre"], label="pre-grasp (turn round)", ck=self._ck(side, finger_q=oq))
            if not r.ok:
                return r
            ck_d = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
            ck_d.pop("dynamic", None)
            r = self.linear(side, p["grasp"], label="descend", ck=ck_d)
            if not r.ok:
                return r
            self.ex.settle(0.1)
            half = p["half"]
            gr = self.ex.gripper(side, max(0.0, half - self.GRIP_PRELOAD), torque=GRIPPER.feedforward_torque, max_time=2.5,
                                 speed=0.02)
            pos = float(gr.info.get("position", 0.0))
            self.note("close", side=side, finger=round(pos, 4), expect=round(half, 4), turn=True)
            if pos < half - self.GRIP_PRELOAD - 0.002:
                self.ex.gripper(side, oq, max_time=0.6)
                self.linear(side, p["pre"], label="retreat (missed)", ck=ck_d)
                self.park()
                return StepResult(False, f"grasp missed (turn round): fingers closed to {2e3 * pos:.0f} mm")
            for k, pk in enumerate([p["up"], *p["turn"], p["down"]]):
                r = self.linear(side, pk, label=f"turn round {k + 1}", ck=ck_d)
                if not r.ok:   # near a wrist singularity: the same pose by a joint move from here
                    q = self.planners[side].ik(pk, np.asarray(getattr(self.bench.refresh(), side).q, float),
                                               collision_kwargs=ck_d, restarts=4)
                    if q is not None:
                        r = self.plan_and_go(side, q, label=f"turn round {k + 1} (joint move)", ck=ck_d)
                if not r.ok:
                    self.ex.gripper(side, oq, max_time=0.8)
                    self.park()
                    return StepResult(False, f"could not turn the box round: {r.reason}")
            self.ex.settle(0.15)
            self.ex.gripper(side, oq, max_time=0.8)
            self.ex.settle(0.3)
            self.linear(side, p["out"], label="up", ck=ck_d, stroke=True)
            self.park()
            return StepResult(True, "", info={"side": side})

        def landing_blockers(self, lxy, u, cs, st) -> list:
            """Perceived items where the box would land flat (its footprint + 1.5 cm)."""
            L, w, h = self._dims()
            u = np.asarray(u, float)[:2]
            a = np.array([-u[1], u[0]])
            out = []
            for c in self.items_only(cs or []):
                if c is st or np.linalg.norm(c.center[:2] - st.center[:2]) < 0.03:
                    continue
                d = c.center[:2] - np.asarray(lxy[:2], float)
                r = 0.5 * max(c.major, c.minor)
                if abs(float(d @ u)) < L / 2 + r + 0.015 and abs(float(d @ a)) < w / 2 + r + 0.015:
                    out.append(c)
            return out

        def lay_down(self, st, cs):
            """A box standing on an end -> lying label up: read which way the label faces and tip it over the way that
            brings the label up (pivot past balance, gravity lays it flat). Challenges:
            the label faces a way it cannot be tipped from here (kit:turn_round), something lies where it would land
            (kit:clear_landing). -> (StepResult, stopped_by_a_withheld_branch)."""
            zsup = float(st.extra.get("support_z", st.center[2] - st.height))
            u = self.label_dir(st)
            if u is None:
                return StepResult(False, "cannot see which way the label of the standing box faces"), False
            sxy = np.asarray(st.center[:2], float)
            p2, lxy = self.tip_plan(sxy, zsup, u)
            if p2 is None or not self.lie_ok(lxy, u):
                why = "the label faces a way the box cannot be tipped over from here"
                if not self._allowed("turn_round", why):
                    return StepResult(False, why), True
                r = self.turn_round(st, cs)
                if not r.ok:
                    return r, False
                cs, _ = self.look("pick")
                st = self.standing(cs, near=sxy)
                if st is None:
                    return StepResult(False, "the box did not stay standing after the turn"), False
                u = self.label_dir(st)
                if u is None:
                    return StepResult(False, "cannot see which way the label of the standing box faces"), False
                sxy = np.asarray(st.center[:2], float)
                p2, lxy = self.tip_plan(sxy, zsup, u)
                if p2 is None or not self.lie_ok(lxy, u):
                    return StepResult(False, "the box cannot be tipped over label up from here"), False
            bl = self.landing_blockers(lxy, u, cs, st)
            if bl:
                why = "something lies where the box would land"
                self.note("landing_blocked", items=[b.as_dict() for b in bl])
                if not self._allowed("clear_landing", why):
                    return StepResult(False, why), True
                for b in bl:
                    r = self.move_aside(b, key="aside")
                    if not r.ok:
                        return r, False
                cs, _ = self.look("pick")
                st = self.standing(cs, near=sxy) or st
            self.note("tip_plan", item=st.as_dict(), plan={"side": p2["side"], "lie_xy": [round(float(v), 4) for v in lxy]})
            self.caption("grasp it at the top and tip it over label side up", cam=f"wrist_{p2['side'][0]}")
            return self.do_pivot(p2, cs, sxy, "tip over"), False

        def tip_from_standing(self, u, near, zsup) -> StepResult:
            cs2, _ = self.look("pick")
            st = self.standing(cs2, near=near)
            if st is None:
                return StepResult(False, "the box did not stay standing on its end")
            if u is None:
                u = self.label_dir(st)
                if u is None:
                    return StepResult(False, "cannot see which way the label of the standing box faces")
            sxy = np.asarray(st.center[:2], float)
            p2, lxy = self.tip_plan(sxy, zsup, u)
            self.note("tip_plan", item=st.as_dict(), plan=None if p2 is None else {"side": p2["side"], "lie_xy": [round(float(v), 4) for v in lxy]})
            if p2 is None:
                return StepResult(False, "the box standing on its end cannot be tipped over (no reachable grasp and turn)")
            self.caption("regrasp from the top and tip it over onto its other face", cam=f"wrist_{p2['side'][0]}")
            return self.do_pivot(p2, cs2, sxy, "tip over")

        def run_step(self, action) -> dict:
            if not getattr(self, "_flip_done", False):
                tries = 1 if self.mainline else int(self.rc.get("retries", 2))
                self._flipping = True
                try:
                    for k in range(tries):
                        cs, it = self.look("pick")
                        if it is None:   # standing on an end (as found, or a flip left half way): tip it over label up
                            st = self.standing(cs)
                            if st is None:
                                break
                            r, stop = self.lay_down(st, cs)
                            if stop:
                                self._flip_done = True
                                return {"success": False, "reason": r.reason, "attempts": k + 1,
                                        "withheld_fired": list(self.withheld_fired)}
                            if not r.ok:
                                self.note("flip_failed", reason=r.reason, attempt=k + 1)
                                self.held = None
                            continue
                        if not self.fl_cfg().get("lying_flip", False) or self.face_state(it) != "plain":
                            break
                        r = self.flip_over(it, cs)
                        if not r.ok:
                            self.note("flip_failed", reason=r.reason, attempt=k + 1)
                            self.held = None
                finally:
                    self._flipping = False
                self._flip_done = True
            return super().run_step(action)

    return FlipOver


def __getattr__(name):   # tasks.kit.inhand:ReorientUp / TurnYaw / Handover / FlipOver (lazy: the lab tree only on the box)
    mk = {"ReorientUp": make_reorient_up, "TurnYaw": make_turn_yaw, "Handover": make_handover,
          "FlipOver": make_flip_over}.get(name)
    if mk is not None:
        cls = mk()
        globals()[name] = cls
        return cls
    raise AttributeError(name)
