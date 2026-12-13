"""The family-1 teacher (insertion and assembly, D99): the kit's pick (tasks.kit.routine.PickPlace), then a
tight-tolerance insertion into a hole made of exact box colliders (tasks/kit/insertion.py).

    task.json "routine": "tasks.<TID>.routine:Routine" (a subclass of InsertFit), "routine_cfg": {..., "fit": {
      "part": [x, y, z], "clearance", "depth", "chamfer", "symmetry_deg",    # the Fit (tasks.kit.insertion.fit_of)
      "mouth": [x, y, z], "mouth_yaw_deg",                                     # the hole's mouth centre, stage frame
      "approach_m": 0.004,   # the part's leading face this far above the mouth before the held descent
      "enter_m": 0.0025,     # held descent ends this far below the mouth (inside the lead-in), then the loose release
      "loose_m": 0.0015,     # the fingers open this far past the part's faces: a loose guide while it drops in
      "follow_m": 0.022,     # the loose hand follows the part down this far before it opens
      "press_over_m": 0.0005,# the press goes this far past the seated top height
      "cam_tol_m": 0.004,    # the pole camera calls it seated within this of the seated top height
      "presses": 2,          # press again (deeper by press_step_m) when not seated (the "reseat" branch)
      "press_step_m": 0.001,
      "wrist_look": true, "wrist_hm_res": 0.001,   # the pick's wrist-camera refinement (centre and yaw)
      "hand_yaw_deg": null,  # release hand yaw preference (null: the grasp's, so the hand turns <= half the symmetry)
      "targets": {"<condition>": "<item>"}}}  # which prop is the part in a condition (default target.name)

The teacher, after the kit's pick (pole camera; the part's blobs merged; a wrist-camera look from straight above for
its centre and yaw; top-down across its faces; a grasp that closed on nothing is caught and retried):
1. carry the part over the mouth, squared to the hole (the pads square a small prism to the hand, so the release turns
   the hand to the nearest of the fit's symmetric yaws), its leading face `approach_m` above the mouth;
2. settle and correct: the measured TCP (forward kinematics of the measured joints) against the commanded one; the
   3-4 mm steady error of the arm under the load is commanded away (proprioception, the robot's own reading);
3. a slow straight held descent to `enter_m` below the mouth (inside the 3 mm lead-in), corrected again;
4. a loose release (`loose_m`): the part slides down through the lead-in, the loose fingers keep it upright across
   the pads, the hand follows it `follow_m` down, then opens;
5. press: the hand rises clear of the part's top, closes, and comes straight down on the part's top face to the
   seated top height + `press_over_m` (position only; nothing reads a force: see insertion.FORCE), then rises;
6. look: the pole camera over the mouth; seated when the part's top is within `cam_tol_m` of the seated top height.
   Otherwise (the reseat branch, withheld in the mainline as `kit:reseat`): press again `press_step_m` deeper, up to
   `presses` presses.
In the mainline (the Jev supervisor's), the wrist-camera look is itself withheld as `kit:look_again` when the pole
camera sees the part turned more than `turned_deg` (15) off the hole's axes (v:misaligned's challenge), so the
mainline then squares it from the pole camera's yaw alone; REPLAN_TO_OBSERVED restores it.
`fit.force` (opt-in, physical-ai-lab eb78b70+): the force-guided insertion (force_insert) replaces steps 3-4.
No limits anywhere: nothing clamps a joint, a speed, a force or the workspace.
"""
from __future__ import annotations

import math

import numpy as np

from lab_autonomy.executor import StepResult
from lab_autonomy.transfer import PAD_X, TIP_BELOW_TCP, _pose, _rot_down

from . import insertion as I
from .routine import Cuboid, PickPlace


class InsertFit(PickPlace):
    MIN_MINOR = 0.012   # a peg's top face (20 mm) is perceived 16-24 mm wide: the kit's 20 mm floor would drop it

    # ------------------------------------------------------------------ config
    def fit_cfg(self) -> dict | None:
        v = self.rc.get("fit")
        return v if isinstance(v, dict) else None

    def fit(self) -> I.Fit:
        return I.fit_of(self.fit_cfg())

    def setup(self, kit: dict) -> None:
        super().setup(kit)
        tg = (self.fit_cfg() or {}).get("targets") or {}
        cond = (kit or {}).get("condition")
        if cond in tg:   # the part of this condition (a tighter one): same item master, another prop
            self.steps[0] = {**self.steps[0], "target": {**self.steps[0]["target"], "name": tg[cond]}}
            self.use_step(0)

    def wants_top_pts(self) -> bool:
        return super().wants_top_pts() or bool((self.fit_cfg() or {}).get("key"))

    # ------------------------------------------------------------------ a keyed (polarised) part
    def key_cfg(self) -> dict | None:
        k = (self.fit_cfg() or {}).get("key")
        return k if isinstance(k, dict) else None

    def mouth_key_yaw(self) -> float:
        """World yaw of the direction from the hole's centre to its keyway."""
        fc = self.fit_cfg()
        end = int(self.key_cfg().get("end", 1))
        return self._stage_yaw() + math.radians(float(fc.get("mouth_yaw_deg", 0.0))) + (0.0 if end > 0 else math.pi)

    def read_key(self, c: Cuboid, wrist: bool) -> Cuboid:
        """Which end of the part carries the key rib: the end whose top band is the key mark's colour (`key.mark_rgb`, a
        latch moulded in a contrasting colour), read on the wrist camera's 1 mm top face (kit top_end, as reorient's top
        cue). Checking the mark is the look-again branch, withheld in the mainline: there the robot takes the part to
        stand the usual way round (its key toward the hole's keyway, the nearer end). Sets self.key_dir (world, unit,
        x-y) and returns the cuboid with its centre moved half the rib back onto the body's axis."""
        k = self.key_cfg()
        e = np.array([math.cos(c.yaw), math.sin(c.yaw), 0.0])
        mk = self.mouth_key_yaw()
        sgn = 1 if math.cos(c.yaw - mk) >= 0 else -1   # the usual way round: the key end nearer the keyway's side
        rec = {"assumed": True}
        if wrist and self._allowed("look_again", "the part's polarising key was not checked: it may stand the other "
                                                 "way round"):
            s2, rec = self.top_end(c, e, float(c.major), {"top_rgb": k.get("mark_rgb")})
            if rec.get("known"):
                sgn = s2
        self.key_dir = (sgn * e)[:2]
        # the wrist camera's top face includes the rib's top (smoke, two insertion tasks: the seen centre sat 0.8-1.9 mm toward
        # the key end, t/2 = 1.5-1.75 mm), so the body's centre is half the rib back from it
        t = float(k["t"]) if k.get("centre_shift", True) else 0.0
        cen = c.center.copy()
        cen[:2] = cen[:2] - 0.5 * t * self.key_dir
        self.note("key_read", key_yaw_deg=round(math.degrees(math.atan2(self.key_dir[1], self.key_dir[0])), 1),
                  keyway_yaw_deg=round(math.degrees(mk), 1), wrist=wrist, **rec)
        return Cuboid(cen, c.major, c.minor, c.height, c.yaw, c.cells, region=c.region, extra=c.extra)

    def withhold(self, report) -> list[str]:
        out = super().withhold(report)
        if self.fit_cfg() is not None and "kit:reseat" not in out:
            out.append("kit:reseat")
        return out

    def items_only(self, cs: list[Cuboid]) -> list[Cuboid]:
        return [c for c in cs if c.height <= self.MAX_ITEM_H and c.major <= 0.40 and c.minor >= self.MIN_MINOR
                and c.cells * self.HM_RES ** 2 >= 0.3 * c.major * c.minor]

    # ------------------------------------------------------------------ geometry (world frame)
    def mouth_world(self) -> np.ndarray:
        return self.to_world(self.fit_cfg()["mouth"])

    def seated_top_z(self) -> float:
        f = self.fit()
        return float(self.mouth_world()[2] + f.part[2] - f.depth)

    def _hand_pose(self, yaw: float, tips_z: float):
        """The hand straight down at `yaw`, its pads' centre over the hole axis, fingertips at tips_z."""
        c = self.mouth_world()
        R = _rot_down(yaw)
        p = np.array([c[0], c[1], tips_z + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
        return _pose(R, p)

    def _free_ck(self, side: str) -> dict:
        """Collision kwargs for moves in contact with the part and the fixture: the other arm only (the held part and
        the fingers go into the hole's mouth on purpose; the fixture is in the static map)."""
        return {"other_spheres": self._other_spheres(side), "ignore_env": "fingers"}

    def pick_item(self, cs: list[Cuboid]) -> Cuboid | None:
        """A small top face (a 20 mm pin at the pole camera's 2 mm cells) can come out as two or three blobs (the
        validation run: halves at y -6 and +6 mm of a pin at +0.6 mm; the kit took the larger half and the open
        fingers missed). Blobs at the item's height within its diagonal of the largest are one top face: its centre is
        the middle of their joint extent, its extents the item master's, its yaw the largest blob's."""
        if self.fit_cfg() is None:
            return super().pick_item(cs)
        hgt = float(self.size[2])
        cand = [c for c in cs if abs(c.height - hgt) <= max(0.006, min(0.018, 0.2 * hgt))]
        if not cand:
            return super().pick_item(cs)
        big = max(cand, key=lambda c: c.cells)
        diag = float(np.hypot(self.size[0], self.size[1]))
        grp = [c for c in cand if np.linalg.norm(c.center[:2] - big.center[:2]) <= diag]
        pts = []
        for c in grp:
            ax = np.array([math.cos(c.yaw), math.sin(c.yaw)])
            ay = np.array([-ax[1], ax[0]])
            for sx in (-0.5, 0.5):
                for sy in (-0.5, 0.5):
                    pts.append(c.center[:2] + sx * ax * c.major + sy * ay * c.minor)
        pts = np.asarray(pts)
        cen = (pts.min(axis=0) + pts.max(axis=0)) / 2
        top = float(max(c.center[2] for c in grp))
        m = Cuboid(np.array([cen[0], cen[1], top]), float(max(self.size[:2])), float(min(self.size[:2])), big.height,
                   big.yaw, int(sum(c.cells for c in grp)), region=big.region, extra={**big.extra, "merged": len(grp)})
        self.note("pick_merged", blobs=len(grp), item=m.as_dict())
        return m

    def look(self, key: str, *, widen: float = 0.0):
        """The pick look, refined: the pole camera sees a 20 mm top face obliquely (side cells, 2 mm cells), so its
        yaw can be 4-47 degrees off a square pin turned ~40 degrees (validation run, v:misaligned), and a square pin
        only enters its bore within 1.4 degrees. A wrist-camera look from straight above the found part at 1 mm cells
        (`fit.wrist_hm_res`) gives its top face's centre and yaw; the pole camera's other cuboids stay the obstacles."""
        cs, it = super().look(key, widen=widen)
        fc = self.fit_cfg()
        if key != "pick" or fc is None or it is None or getattr(self, "_in_wrist", False) or not fc.get("wrist_look", True):
            return cs, it
        # a part turned well off the hole's axes (v:misaligned) is the challenge: its closer look is the look-again
        # branch, withheld in the mainline (the supervisor's decision restores it); a part near square is looked at always
        sym = math.radians(min(180.0, float(self.fit().symmetry_deg)))   # a keyed part's outline: 180
        dev = abs((it.yaw - math.radians(float(fc.get("mouth_yaw_deg", 0.0))) + sym / 2) % sym - sym / 2)
        if math.degrees(dev) > float(fc.get("turned_deg", 15.0)) and \
                not self._allowed("look_again", "the part stands turned: from the pole camera its corners are uncertain"):
            return cs, (self.read_key(it, False) if self.key_cfg() else it)
        self._in_wrist, res0 = True, self.HM_RES
        try:
            self.HM_RES = float(fc.get("wrist_hm_res", 0.001))
            _, it2 = self.wrist_look("pick", 0.0, near=it.center)
        finally:
            self.HM_RES, self._in_wrist = res0, False
        if it2 is not None and np.linalg.norm(it2.center[:2] - it.center[:2]) < 0.02:
            self.note("wrist_refine", pole=it.as_dict(), wrist=it2.as_dict())
            return cs, (self.read_key(it2, True) if self.key_cfg() else it2)
        self.note("wrist_refine", pole=it.as_dict(), wrist=None if it2 is None else it2.as_dict(), used=False)
        return cs, (self.read_key(it, False) if self.key_cfg() else it)

    def release_poses(self, it: Cuboid, key: str = "place"):
        """The kit's release poses, the hand's yaws ordered nearest the yaw the hand had at the grasp first (or
        `fit.hand_yaw_deg` when set). A symmetric part is squared at any of its symmetry's yaws, so the hand turns at most
        half the symmetry (45 degrees for a square). The smoke runs: every release after a turn of <= 45 degrees put the
        pin within 0.5-2.5 mm of the axis and it went in; every one after a turn of 130-180 degrees left it 5-7 mm short
        in x, on the jig's top, where it fell over."""
        out = super().release_poses(it, key)
        fc = self.fit_cfg()
        if fc is None or key != "place":
            return out
        want = (math.radians(float(fc["hand_yaw_deg"])) if fc.get("hand_yaw_deg") is not None
                else float(getattr(self, "grasp_hand_yaw", 0.0)))
        kd = getattr(self, "key_dir", None)
        if self.key_cfg() and kd is not None:   # a keyed part goes down one way only: the hand yaw that turns its key
            # end onto the keyway (the part sits squared in the pads: its key end at 0 or 180 degrees to the hand's x)
            yg = float(getattr(self, "grasp_hand_yaw", 0.0))
            rel = round((math.atan2(kd[1], kd[0]) - yg) / math.pi) * math.pi
            yr = self.mouth_key_yaw() - rel
            keep = [py for py in out if abs((py[1] - yr + math.pi) % (2 * math.pi) - math.pi) < 0.3]
            self.note("key_release", hand_yaw_deg=round(math.degrees(yr), 1), turn_deg=round(math.degrees(
                (yr - yg + math.pi) % (2 * math.pi) - math.pi), 1), poses=len(keep))
            out = keep
        return sorted(out, key=lambda py: abs((py[1] - want + math.pi) % (2 * math.pi) - math.pi))

    def open_q(self, it: Cuboid) -> float:
        if self.fit_cfg() is None:
            return super().open_q(it)
        return float(min(0.05, self.true_width(it) / 2 + 0.016))   # 6 mm of top-face error still lands outside it

    def at_grasp(self, side: str, pose, ck: dict) -> None:
        """Before the fingers close on the part: the proprioceptive settle-and-correct (as over the hole). The arm's
        steady error at the grasp is otherwise carried into the hand as an offset of the part along the pads, and a part
        that is turned end for end on the way (a keyed part, v:flipped) brings it to the hole doubled (smoke, two insertion tasks:
        2-3 mm short in x at the grasp, the part then 2.3-4 mm off the hole's axis along its length)."""
        if self.fit_cfg() is not None and self.fit_cfg().get("grasp_correct", bool(self.key_cfg())):
            self._correct_xy(side, pose, "at the grasp", ck)

    def pick_item_step(self, side: str, it: Cuboid, gp) -> StepResult:
        self.grasp_hand_yaw = float(gp[4])
        r = super().pick_item_step(side, it, gp)
        if r.ok and self.fit_cfg() is not None:
            half = self.true_width(it) / 2
            fin = float(r.info.get("finger", half))
            if fin < half - 0.003:   # closed on nothing: the force close's target is the floor, so the kit's own
                # miss test (3 mm past it) cannot fire for a small part
                self.ex.gripper(side, self.open_q(it), max_time=0.6)
                self.held = None
                self.note("grasp_missed", finger=round(fin, 4), expect=round(half, 4))
                return StepResult(False, f"grasp missed: fingers closed to {2e3 * fin:.0f} mm (part {2e3 * half:.0f} mm)")
        if self.fit_cfg() is not None:
            # the two flat pads closing on a small prism square it to the fingers (the smoke run: a grasp twisted 8
            # degrees off a pin turned 44 degrees still closed to 10.2 mm on its 10.0 mm half width), so the part sits
            # at the hand's yaw (mod 180), not at the twist the kit assumes for a large box
            self.held_yaw_off = round(float(getattr(self, "held_yaw_off", 0.0)) / math.pi) * math.pi
        return r


    # ------------------------------------------------------------------ the insertion (replaces the kit's release)
    def place_item_step(self, side: str, it: Cuboid, key: str = "place") -> StepResult:
        fc = self.fit_cfg()
        if fc is None:
            return super().place_item_step(side, it, key)
        f = self.fit()
        g = self.grip_depth(it)
        q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
        rp = self.plan_release(side, it, q0, key)   # place.surface_z = the mouth, drop_clear = approach_m
        if rp is None:
            return StepResult(False, "no collision-free approach over the hole")
        pose, q, pre, qp, yaw = rp
        self.fit_yaw = yaw
        self.caption("transport", cam=f"wrist_{side[0]}")
        r = self.plan_and_go(side, qp, holding=True, label="transport")
        if not r.ok:
            return r
        ck_d = {**self._ck(side, holding=True), "ignore_env": "fingers"}
        ck_d.pop("dynamic", None)
        r = self.linear(side, pose, holding=True, label="descend over the hole", ck=ck_d, stroke=True, contact_tail=0.02)
        if not r.ok:
            return r
        self.ex.settle(0.15)
        off = self._correct_xy(side, pose, "over the hole", ck_d)
        if fc.get("force"):   # opt-in: the wrist force reading (physical-ai-lab eb78b70+, lab_autonomy.force_moves)
            if fc.get("force_lift_m"):   # start the guarded descent higher: where the part sits in the pads is known to
                # a few mm only (the GPU smoke: 4-5 mm lower than the grasp's plan), so from approach_m it may already
                # rest on the lead-in or the fixture's top
                pose = pose.translated(dz=float(fc["force_lift_m"]))
                self.linear(side, pose.translated(dx=float(off[0]), dy=float(off[1])), holding=True, label="lift a little",
                            ck=ck_d)
                self.ex.settle(0.15)
            if fc.get("force_miss_m"):   # a deliberate lateral miss along +x (exercises the spiral search; tests only)
                self.linear(side, pose.translated(dx=float(off[0]) + float(fc["force_miss_m"]), dy=float(off[1])),
                            holding=True, label="miss on purpose", ck=ck_d)
                self.ex.settle(0.15)
            fr = self.force_insert(side, it, fc)
            if fr is not None:
                return fr
        # 2. held descent into the chamfer: leading face from approach_m above to enter_m below the mouth
        mouth_z = float(self.mouth_world()[2])
        tips_in = mouth_z - float(fc.get("enter_m", 0.001)) + (f.part[2] - g)
        self.caption("into the hole")
        r = self.linear(side, self._hand_pose(yaw, tips_in).translated(dx=float(off[0]), dy=float(off[1])), holding=True,
                        label="held insertion", ck=self._free_ck(side))
        self.note("held_insertion", ok=r.ok, reason=r.reason, tips_target=round(tips_in, 4))
        self.ex.settle(0.15)
        off = off + self._correct_xy(side, self._hand_pose(yaw, tips_in).translated(dx=float(off[0]), dy=float(off[1])),
                                     "held insertion", self._free_ck(side))
        # 3. release into a loose guide: the fingers open only `loose_m` past the part's faces, so it slides down
        # through the lead-in upright (a 50 mm pin let go with 2.5 mm engaged tipped over in the smoke runs), and the
        # loose hand follows it down `follow_m`, then opens
        self.caption("release")
        oq = self.open_q(it)
        half = self.true_width(it) / 2
        self.ex.gripper(side, half + float(fc.get("loose_m", 0.0015)), max_time=0.6)
        self.ex.settle(0.4)
        r = self.linear(side, self._hand_pose(yaw, tips_in - float(fc.get("follow_m", 0.022))).translated(
                            dx=float(off[0]), dy=float(off[1])), label="guide it down",
                        ck=self._free_ck(side))
        self.ex.settle(0.3)
        self.ex.gripper(side, oq, max_time=0.8)
        self.ex.settle(0.3)
        self.held = None
        # 4. press
        return self.press(side, yaw, it, over=float(fc.get("press_over_m", 0.0005)))

    def grip_depth(self, it: Cuboid) -> float:
        """`fit.force` + `force_grip_depth_m`: the pads hold the part this far below its top (lower = a shorter lever for
        the edge load of a search); every other case: the kit's grip depth, unchanged."""
        fc = self.fit_cfg()
        if fc and fc.get("force") and fc.get("force_grip_depth_m") is not None:
            return float(min(float(fc["force_grip_depth_m"]), 0.9 * it.height))
        return super().grip_depth(it)

    def force_insert(self, side: str, it: Cuboid, fc: dict) -> StepResult | None:
        """The force-guided insertion (`fit.force`: true; the controls layer's force moves, lab_autonomy.force_moves).
        The part hangs over the mouth (`approach_m`, plus `force_lift_m` when set: where the part sits in the pads is
        known to a few mm only, so the guarded descent starts with the part clear of the fixture), still.
        1. `force_grip_torque` (N*m on the gripper motor, optional): squeeze the part harder first (the Anvil gripper
           takes up to 3 N*m; the pick closes at 0.8), so an edge load does not turn it in the pads.
        2. Tare the wrist. A guarded descent stops at `force_stop_n` on the reading low-passed at `guard_alpha` per
           frame for `guard_confirm` frames in a row (the 60 N stop reads every raw frame), over the approach + lift +
           the full depth + 1 mm. Where the hand stopped (the measured TCP, forward kinematics of the encoders) against
           where it would be with the part's leading face at the mouth: more than half the depth below = in the hole.
        3. Otherwise the part is on the lead-in or the fixture's top: a spiral search (press `spiral_force_n` along -z,
           spiral out to `spiral_radius_m` at `spiral_pitch_m` and `spiral_speed`, leaning `spiral_tilt_rad` toward the
           search direction; found when the hand sinks `spiral_drop_m` for 3 frames), then a loose release, the hand
           following the part down at most `follow_m` with its fingertips kept 3 mm over the fixture.
        4. The hand opens; the press and the look follow as in the position path.
        None = no force reading (an older lab tree): the position path runs instead. On a lab tree before the filtered
        stop (physical-ai-lab eb78b70) the guarded descent stops on a single frame. Numbers: insertion.FORCE."""
        try:
            from lab_autonomy import force_moves as FM   # noqa: PLC0415
        except ImportError:
            self.note("force_unavailable")
            return None
        f = self.fit()
        ex = self.ex
        t_start = ex.t
        down = (0.0, 0.0, -1.0)
        stop = float(fc.get("force_stop_n", 10.0))
        approach = float(fc.get("approach_m", 0.004))
        sensor = FM.sensor_for(ex)
        rec: dict = {}
        if fc.get("force_grip_torque"):
            gr = ex.gripper(side, 0.0, torque=float(fc["force_grip_torque"]), max_time=1.5)
            ex.settle(0.2)
            rec["squeeze"] = {"torque": float(fc["force_grip_torque"]), "finger_mm": round(1e3 * float(gr.info.get("finger", -1)), 2)
                              if isinstance(gr.info.get("finger"), (int, float)) else None}
        try:
            sensor.tare(ex, side)
        except Exception as e:  # noqa: BLE001 - no wrist reading on this server
            self.note("force_unavailable", why=repr(e)[:200])
            return None
        self.caption("into the hole, feeling for it")
        z0 = float(np.asarray(self.models[side].tcp_pose(np.asarray(getattr(self.bench.refresh(), side).q, float)).position)[2])
        gkw = dict(force=stop, speed=float(fc.get("guard_speed", 0.005)),
                   max_travel=approach + float(fc.get("force_lift_m", 0.0)) + f.depth + 0.001, tare=False,
                   sensor=sensor)
        try:
            g = FM.guarded_move(ex, side, down, confirm=int(fc.get("guard_confirm", 3)),
                                alpha=float(fc.get("guard_alpha", 0.5)), **gkw)
        except TypeError:   # a lab tree before the filtered stop
            g = FM.guarded_move(ex, side, down, **gkw)
        travel = float(g.info.get("travel", 0.0))
        z1 = float(np.asarray(self.models[side].tcp_pose(np.asarray(getattr(self.bench.refresh(), side).q, float)).position)[2])
        sink = z0 - z1
        rec["guard1"] = {"ok": g.ok, "reason": g.reason, "travel_mm": round(1e3 * travel, 2), "sink_mm": round(1e3 * sink, 2),
                         "force_n": round(float(g.info.get("force", 0.0)), 2),
                         "force_raw_n": round(float(g.info.get("force_raw", g.info.get("force", 0.0))), 2)}
        # where the hand stopped against where it would be with the part's leading face at the mouth (the grasp's plan):
        # more than half the depth below = the part went into the hole; else it stopped on the lead-in or the top
        z_mouth = float(self.mouth_world()[2]) + f.part[2] - self.grip_depth(it) + TIP_BELOW_TCP
        rec["guard1"]["below_mouth_mm"] = round(1e3 * (z_mouth - z1), 2)
        if g.ok and z_mouth - z1 < 0.5 * f.depth:   # stopped early: on the lead-in or the top: search for the hole
            sp = FM.spiral_search(ex, side, down, force=float(fc.get("spiral_force_n", 4.0)),
                                  pitch=float(fc.get("spiral_pitch_m", 0.0005)),
                                  max_radius=float(fc.get("spiral_radius_m", 0.004)),
                                  speed=float(fc.get("spiral_speed", 0.004)), tilt=float(fc.get("spiral_tilt_rad", 0.0)),
                                  drop=float(fc.get("spiral_drop_m", 0.0015)), tare=False, sensor=sensor)
            rec["spiral"] = {k: (round(float(v), 4) if isinstance(v, float) else v) for k, v in sp.info.items()
                             if k in ("found", "sink", "path_len", "force_mean", "force_std", "frames")}
            rec["spiral"]["offset_mm"] = [round(1e3 * float(v), 2) for v in sp.info.get("offset", [0, 0, 0])]
            rec["spiral"]["reason"] = sp.reason
        rec["t_s"] = round(ex.t - t_start, 2)
        self.note("force_insert", **rec)
        self.ex.settle(0.2)
        self.caption("release")
        if "spiral" in rec:   # the part found the hole's lead-in off the axis: a loose release lets the lead-in centre
            # it while the hand follows it down (as in the position path), its fingertips kept 3 mm over the fixture
            self.ex.gripper(side, self.true_width(it) / 2 + float(fc.get("loose_m", 0.0015)), max_time=0.6)
            self.ex.settle(0.4)
            q = np.asarray(getattr(self.bench.refresh(), side).q, float)
            tcp = self.models[side].tcp_pose(q)
            tips = float(np.asarray(tcp.position)[2]) - TIP_BELOW_TCP
            room = tips - (float(self.mouth_world()[2]) + 0.003)
            follow = max(0.0, min(float(fc.get("follow_m", 0.022)), room))
            if follow > 0.0005:
                self.linear(side, tcp.translated(dz=-follow), label="guide it down", ck=self._free_ck(side))
            self.ex.settle(0.3)
        self.ex.gripper(side, self.open_q(it), max_time=0.8)
        self.ex.settle(0.3)
        self.held = None
        return self.press(side, getattr(self, "fit_yaw", 0.0), it, over=float(fc.get("press_over_m", 0.0005)))

    def _correct_xy(self, side: str, target, label: str, ck: dict, tol: float = 0.0007) -> np.ndarray:
        """Proprioceptive settle-and-correct: the hand's measured TCP (forward kinematics of the measured joints)
        against the commanded one; a residual over `tol` in x-y is commanded away (twice at most). The joint servo's
        steady error under the load is the robot's own reading, not ground truth. Returns the x-y offset in use."""
        off = np.zeros(3)
        for k in range(3):
            q = np.asarray(getattr(self.bench.refresh(), side).q, float)
            act = np.asarray(self.models[side].tcp_pose(q).position, float)
            err = np.asarray(target.position, float) - act
            err[2] = 0.0
            self.note("xy_error", at=label, k=k, err_mm=[round(1e3 * float(v), 2) for v in err[:2]])
            if math.hypot(float(err[0]), float(err[1])) < tol or k == 2:
                break
            off = off + err
            r = self.linear(side, target.translated(dx=float(off[0]), dy=float(off[1])), holding=True,
                            label=f"{label}: correct", ck=ck)
            self.ex.settle(0.15)
            if not r.ok:
                break
        return off

    def press(self, side: str, yaw: float, it: Cuboid | None, over: float) -> StepResult:
        """Close the hand above the part's top and come straight down on it to the seated top height + `over`."""
        f = self.fit()
        oq = self.open_q(it) if it is not None else min(0.03, max(f.part[:2]) / 2 + 0.012)
        top_seated = self.seated_top_z()
        tcp = self.models[side].tcp_pose(np.asarray(getattr(self.bench.refresh(), side).q, float))
        clear_tips = top_seated + (f.depth + 0.010)   # above the part's top even if it sits at the mouth
        ck = self._free_ck(side)
        self.caption("press")
        r = self.linear(side, self._hand_pose(yaw, max(clear_tips, float(np.asarray(tcp.position)[2]) - TIP_BELOW_TCP)),
                        label="clear the part's top", ck=ck)
        if not r.ok:
            return r
        self.ex.gripper(side, 0.0, max_time=0.8)
        self.ex.settle(0.1)
        r = self.linear(side, self._hand_pose(yaw, top_seated - over), label="press", ck=ck)
        self.note("press", ok=r.ok, reason=r.reason, tips_target=round(top_seated - over, 4))
        self.ex.settle(0.3)
        r2 = self.linear(side, self._hand_pose(yaw, clear_tips + 0.03), label="up off the part", ck=ck)
        self.ex.gripper(side, oq, max_time=0.6)
        if not r2.ok:
            return r2
        return StepResult(True, "")

    # ------------------------------------------------------------------ check (pole camera over the mouth)
    def verify_place(self) -> tuple[bool, Cuboid | None]:
        fc = self.fit_cfg()
        if fc is None:
            return super().verify_place()
        f = self.fit()
        c = self.mouth_world()
        reg = {"c": c[:2], "half": np.asarray([f.hole[0] / 2 + f.wall + 0.012, f.hole[1] / 2 + f.wall + 0.012]),
               "z": float(c[2]), "key": "fit"}
        fr = self.read_fresh("top")
        cs = self.cuboids(fr, reg, "top")
        near = [x for x in cs if np.linalg.norm(x.center[:2] - c[:2]) < max(f.part[:2])]
        top = max(near, key=lambda x: x.center[2]) if near else None
        want = self.seated_top_z()
        ok = top is not None and abs(float(top.center[2]) - want) <= float(fc.get("cam_tol_m", 0.004))
        self.note("seat_check", ok=ok, top_z=None if top is None else round(float(top.center[2]), 4), want=round(want, 4))
        self.last_fit_top = top
        return ok, top

    def run_step(self, action) -> dict:
        verdict = super().run_step(action)
        fc = self.fit_cfg()
        if fc is None or verdict.get("success") or verdict.get("reason") != "placement not verified (pole camera)":
            return verdict
        # the reseat branch: the part stands proud of its seat -> press again, deeper each time
        top = getattr(self, "last_fit_top", None)
        if top is None:
            return verdict
        if not self._allowed("reseat", "the part is not seated in the hole"):
            verdict["reason"] = "the part is not seated in the hole"
            return verdict
        side = verdict.get("arm") or "right"
        yaw = getattr(self, "fit_yaw", math.radians(float(fc.get("mouth_yaw_deg", 0.0))))
        for k in range(int(fc.get("presses", 2))):
            r = self.press(side, yaw, None, over=float(fc.get("press_over_m", 0.0005)) + (k + 1) * float(fc.get("press_step_m", 0.001)))
            self.park()
            ok, got = self.verify_place()
            self.note("reseat_press", k=k, ok=ok, step_ok=r.ok)
            if ok:
                return {"success": True, "reason": "", "arm": side, "attempts": verdict.get("attempts", 1), "presses": k + 2}
        verdict["reason"] = "the part is not seated in the hole after pressing again"
        return verdict
