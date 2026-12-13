"""T883 stand the microfilm reel box in the scan cradle, barcode end to the reader (D99 family 8,
first-time, lineage 11 hardening). T882's records-store scene (never shown). A box standing a quarter turn off
(v:quarter, v:quarter_right) is set down in line and gripped again: withheld kit:regrip, restored by REGRASP only;
the half turn (v:reversed) is a held-out task's kit:reorient on the way.
(The keyed teacher is T988's, copied through T882; its notes follow.)
a held-out task's job in another held-out task's records store). The cradle's plain slot takes the box either way round; the reader at its
far end reads only the barcode end (blue flap). v:reversed stops before the grasp: the half turn is the withheld
kit:reorient.
(The teacher is T988's, tasks/T988/routine.py, copied; its notes follow.)
T988 seat the QC sample cassette in its keyed holder (D99 family 8). The kit's pick and place, plus the key: the
wrist camera over the cassette reads which end of its top carries the blue key cap (PickPlace.top_end, chromaticity of
the two end bands) and the release turns the hand so that end lands over the slot's notch (routine_cfg
keyed.key_yaw_deg); the release stops at the mouth (no contact tail: pushed on, a cassette pivots between the pads) and
the chamfers guide the last 26 mm.
Challenges, each a withheld branch in the mainline (the robot stops and reports; the decision may restore it):
- kit:reorient (v:turned): the cassette stands the wrong way round, so it must be turned more than a quarter round on
  the way; the mainline stops before the grasp.
- kit:look_again (v:occupied): a spent cassette is still seated in the holder; the kit's place_leftover / move_aside
  sets it on the table first (`place.clear`).
The plain placement, as a careful operator does it (all of it in the nominal mainline; era2-f8-ft-2, Nov 24): the arm's
steady error under load is read proprioceptively (forward kinematics of the measured joints against the commanded TCP)
and commanded away twice: at the grasp, with the open hand around the cassette before the fingers close (otherwise the
error, ~2.7 mm toward the robot on the final box, is carried into the hand as an offset of the cassette along the pads),
and over the holder's mouth before the descent (and again at the release height); each reading 0.3 s after the
last move (v2: a reading taken 0.15 s after a move chased the move's tail), and the last 3 cm into the mouth slowly (a
quarter of the contact caps; v2: the stroke speed overshot up to 7.6 mm toward the notch mid-descent in 6 of 24 cells of
the v1 final run, the kit's contact timing still 5.6 mm). Without it an unturned cassette came
down ~4 mm toward the notch end (the grasp and release errors add; a half turn makes them cancel), its far bottom edge
landed on the notch shoulder, the hand pushed it down, it pivoted in the pads and fell back rib end up against the near
wall. The check after the release merges the top-face blobs at the seated height (the pole camera splits a seated
cassette's 12 mm top face in two between the holder's walls) and says seated only when that top is level with the seated
height and nothing in the holder stands proud of it."""
import math

import numpy as np

from lab_autonomy.executor import StepResult
from lab_autonomy.capacity import CAPS, check_trajectory
from lab_autonomy.transfer import PAD_X, TIP_BELOW_TCP, _pose, _rot_down, smooth_path_time
from tasks.kit.routine import Cuboid, PickPlace


class _Keyed(PickPlace):
    def withhold(self, report):
        return list(dict.fromkeys(super().withhold(report) + ["kit:reorient"]))

    def _allowed(self, branch, reason):
        if branch == "regrasp" and getattr(self, "_turn_withheld", None):
            return False   # the stop is the withheld turn, reported once (kit:reorient)
        return super()._allowed(branch, reason)

    def ro_cfg(self):
        if getattr(self, "_key_look", False):   # only so cuboids() keeps the top face's coloured points
            return {}
        return super().ro_cfg()

    def cuboids(self, fr, reg, cam):
        self._key_look = True
        try:
            return super().cuboids(fr, reg, cam)
        finally:
            self._key_look = False

    def items_only(self, cs):
        # a 12 mm cassette is an item here (the kit's 20 mm floor is for cartons); nothing on this shelf is over 8 cm
        # (taller blobs in a wrist view are the arms themselves)
        return [c for c in cs if c.height <= 0.08 and c.major <= 0.40 and c.minor >= 0.008]

    def place_leftover(self):
        """A cassette still in the holder: a blob standing well above the holder's walls (> 45 mm over its floor)."""
        if not (self.cur.get("place") or {}).get("clear") or "place_check" not in self.cur:
            return None
        saved, self._no_colour = getattr(self, "_no_colour", False), True
        try:
            cs, _ = PickPlace.look(self, "place_check")
        finally:
            self._no_colour = saved
        left = [c for c in self.items_only(cs or []) if c.height > 0.045]
        return max(left, key=lambda c: c.cells) if left else None

    def grip_depth(self, it):
        if getattr(it, "region", None) == "place_check":   # a cassette seated in the holder: above the chamfers
            return float(self.rc["keyed"].get("grip_depth_seated", 0.016))
        return super().grip_depth(it)

    def look(self, key, *, widen=0.0):
        """The pick: the pole camera finds the cassette, then the wrist camera over it reads its centre, yaw and key end
        from close by (the pole camera's oblique view of a 12 mm top face is off by up to 7 mm along it)."""
        cs, it = super().look(key, widen=widen)
        if key == "pick" and it is None and not widen:   # the pole camera's oblique view of the 12 mm top face often
            # reads "partly seen": part of the plain pick here (nominal stays plain), never the withheld look-again
            pt = self.partial(cs)
            if pt is not None:
                cs2, it2 = self.wrist_look("pick", 0.0, near=pt.center)
                self.note("wrist_pick", found=it2 is not None, pole=pt.as_dict(), wrist=None if it2 is None else it2.as_dict())
                if it2 is not None:
                    return cs2, it2
            return cs, it
        if key == "pick" and it is not None:
            cs2, it2 = self.wrist_look("pick", 0.0, near=it.center)
            self.note("wrist_pick", found=it2 is not None, pole=it.as_dict(), wrist=None if it2 is None else it2.as_dict())
            if it2 is not None:
                return cs2, it2
        return cs, it

    @staticmethod
    def _major(it):
        return it.yaw if it.major >= it.minor else it.yaw + math.pi / 2

    def read_key(self, it):
        kc = self.rc["keyed"]
        ym = self._major(it)
        e = np.array([math.cos(ym), math.sin(ym), 0.0])
        sgn, rd = self.top_end(it, e, max(it.major, it.minor), {"top_rgb": kc["key_rgb"]})
        self.key_off = 0.0 if sgn > 0 else math.pi
        key_dir = ym + self.key_off
        turn = abs((key_dir - math.radians(float(kc["key_yaw_deg"])) + math.pi) % (2 * math.pi) - math.pi)
        self.note("key_end", sgn=sgn, major_yaw_deg=round(math.degrees(ym), 1), turn_deg=round(math.degrees(turn), 1), **rd)
        return turn

    def choose_arm(self, it, flip=False, key="place"):
        self._turn_withheld = None
        if key == "place" and getattr(it, "region", None) == "pick":
            turn = self.read_key(it)
            if turn > math.radians(float((self.rc.get('regrip') or {}).get('hi_deg', 100.0))):
                why = "the box stands the wrong way round for the scan cradle (its barcode end away from the reader)"
                if not self._allowed("reorient", why):
                    self._turn_withheld = why
                    return None, None
                self.note("turn_round", turn_deg=round(math.degrees(turn), 1))
        flips = (flip, not flip)
        if key == "place" and getattr(it, "region", None) == "pick":
            # the grasp way round that releases with the hand pointing back at the robot (TCP yaw ~ key yaw + 180 deg):
            # the release pose that seated 4 of 4 smoke cells (the other way round left the rib end on the notch wall)
            kc = self.rc["keyed"]
            dy = (math.pi - math.radians(float(kc["key_yaw_deg"])) + self.key_off + float(kc.get("release_yaw_deg", 180.0)) - 180.0) % (2 * math.pi)
            want = abs(dy - math.pi) < math.pi / 2   # dy ~ pi: plan_grasp(flip=True) tries dy = pi first
            flips = (want, not want)
        sides = sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - it.center[1]))
        for side in sides:
            for fl in flips:
                gp = self.plan_grasp(side, it, fl)
                if gp is None:
                    continue
                self.held_yaw_off = gp[4] - self._major(it)
                self._attach(it, self.grip_depth(it))
                rp = self.plan_release(side, it, gp[1], key)
                self.held = None
                if rp is not None:
                    if key == "place":
                        self.note("release_plan", side=side, flip=fl, grasp_yaw_deg=round(math.degrees(gp[4]), 1),
                                  release_yaw_deg=round(math.degrees(rp[4]), 1))
                    return side, gp
                self.note("release_unreachable", side=side, flip=fl)
        return None, None

    # ------------------------------------------------------------------ the arm's steady error (proprioception)
    def _correct_xy(self, side, target, label, ck, off0=None, tol=0.0007):
        """Settle, then the hand's measured TCP (forward kinematics of the measured joints) against the commanded
        `target`; a residual over `tol` in x-y is commanded away (twice at most). `off0`: the x-y offset already in the
        command. Returns the offset in use (the robot's own reading, never ground truth)."""
        off = np.zeros(3) if off0 is None else np.array(off0, float)
        for k in range(3):
            self.ex.settle(float(self.rc["keyed"].get("read_settle_s", 0.3)))   # a steady reading, not the move's tail
            q = np.asarray(getattr(self.bench.refresh(), side).q, float)
            act = np.asarray(self.models[side].tcp_pose(q).position, float)
            err = np.asarray(target.position, float) - act
            err[2] = 0.0
            self.note("xy_error", at=label, k=k, err_mm=[round(1e3 * float(v), 2) for v in err[:2]])
            if math.hypot(float(err[0]), float(err[1])) < tol or k == 2:
                break
            off = off + err
            r = self.linear(side, target.translated(dx=float(off[0]), dy=float(off[1])), holding=self.held is not None,
                            label=f"{label}: correct", ck=ck)
            if not r.ok:
                break
        return off

    def slow_linear(self, side, target, *, label, ck, scale=0.25):
        """A straight TCP line timed at `scale` of the contact caps (the kit's contact timing still ran the 3 cm into the
        mouth in 0.54 s and the hand overshot 5.6 mm toward the notch mid-descent, v2 smoke): the careful last few cm into
        a tight fit. Timing only: the same planner path, the same capacity check, nothing clamped."""
        q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
        pl = self.planners[side]
        path = pl.cartesian(q0, target, step=0.004, **ck)
        if path is None:
            self.note("linear_failed", label=label, side=side, status=getattr(pl, "last_status", ""))
            return StepResult(False, f"no straight-line path ({label})")
        traj = smooth_path_time(path, CAPS.vmax_slow * scale, CAPS.amax_slow * scale * scale)
        theta0 = self.ex.monitors[side].theta if self.ex else None
        rep = check_trajectory(self.models[side], traj, payload_mass=self.mass if self.held is not None else 0.0, theta0=theta0)
        self.note("linear", label=label, side=side, waypoints=len(path), duration=round(float(traj.duration), 2),
                  capacity_ok=rep.ok, timing=f"slow x{scale}")
        if not rep.ok:
            return StepResult(False, f"capacity check failed ({label}): {rep.detail}")
        return self.ex.follow(side, traj)

    def at_grasp(self, side, pose, ck):
        """The open hand around the cassette, before the fingers close: command the arm's steady error away, so the
        cassette sits in the pads where the release plans it."""
        self._correct_xy(side, pose, "at the grasp", ck)

    # ------------------------------------------------------------------ the check after the release
    def verify_place(self):
        """Seated: the cassette's top face (its blobs merged: the pole camera can split a 12 mm top face standing
        between the holder's walls) level with the seated height within 4 mm, at least 3/4 of its length along the
        slot, and nothing in the holder standing proud of it (a cassette leaning on a wall or riding a shoulder)."""
        self._no_colour = True
        try:
            cs, it = PickPlace.look(self, "place_check" if "place_check" in self.cur else "place")
        finally:
            self._no_colour = False
        H = float(self.size[2])
        tol = float(self.rc["keyed"].get("seated_tol_m", 0.004))
        blobs = [c for c in cs if c.cells >= 12]
        level = [c for c in blobs if abs(c.height - H) <= tol]
        proud = [c for c in blobs if c.height > H + tol]
        got = None
        if level and not proud:
            psi = math.radians(float(self.rc["keyed"]["key_yaw_deg"]))
            u = np.array([math.cos(psi), math.sin(psi)])
            w = np.array([-u[1], u[0]])
            lo, hi, a_lo, a_hi = [], [], [], []
            for c in level:
                ax = abs(math.cos(c.yaw - psi))
                half_u = 0.5 * (c.major * ax + c.minor * math.sqrt(max(0.0, 1 - ax * ax)))
                half_w = 0.5 * (c.minor * ax + c.major * math.sqrt(max(0.0, 1 - ax * ax)))
                s, t = float(c.center[:2] @ u), float(c.center[:2] @ w)
                lo.append(s - half_u), hi.append(s + half_u), a_lo.append(t - half_w), a_hi.append(t + half_w)
            L, Wd = max(hi) - min(lo), max(a_hi) - min(a_lo)
            size = sorted(self.size[:2], reverse=True)
            if L >= 0.75 * size[0] and Wd <= size[1] + 0.012:   # a top face read a few degrees off the slot's
                # axis projects up to ~21 mm across (2 seated cells of the v1 final run read 20.2 and 20.8 mm)
                mid = u * (max(hi) + min(lo)) / 2 + w * (max(a_hi) + min(a_lo)) / 2
                got = Cuboid(np.array([mid[0], mid[1], max(c.center[2] for c in level)]), float(L), float(Wd),
                             float(max(c.height for c in level)), psi, int(sum(c.cells for c in level)), region="place_check")
        self.note("seated_check", ok=got is not None, level=len(level), proud=[c.as_dict() for c in proud],
                  item=None if got is None else got.as_dict())
        return got is not None, got

    def run_step(self, action):
        v = super().run_step(action)
        if getattr(self, "_turn_withheld", None) and not v.get("success"):
            v["reason"] = self._turn_withheld
        return v

    def release_poses(self, it, key="place"):
        if key != "place":
            return super().release_poses(it, key)
        reg = self.region(key)
        pc = self.cur.get(key) or self.rc[key]
        clear = float(pc.get("drop_clear", 0.015))
        z_tips = reg["z"] + clear + it.height - self.grip_depth(it)
        psi = math.radians(float(self.rc["keyed"]["key_yaw_deg"]))
        y = psi + float(getattr(self, "held_yaw_off", 0.0)) - float(getattr(self, "key_off", 0.0))
        R = _rot_down(y)
        p = np.array([reg["c"][0], reg["c"][1], z_tips + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
        return [(_pose(R, p), y)]

    def place_item_step(self, side, it, key="place"):
        if key != "place":
            return super().place_item_step(side, it, key)
        q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
        rp = self.plan_release(side, it, q0, key)
        if rp is None:
            return StepResult(False, "no collision-free release pose over the holder")
        pose, q, pre, qp, yaw = rp
        self.caption("transport", cam=f"wrist_{side[0]}")
        r = self.plan_and_go(side, qp, holding=True, label="transport")
        if not r.ok:
            return r
        ck_d = {**self._ck(side, holding=True), "ignore_env": "fingers"}
        ck_d.pop("dynamic", None)
        # over the mouth (the cassette's bottom planned 3 cm above its release height, clear of the walls), settle and
        # command the arm's steady error away; descend with that correction; correct again at the release height
        over = pose.translated(dz=float(self.rc["keyed"].get("hover_m", 0.03)))
        r = self.linear(side, over, holding=True, label="over the mouth", ck=ck_d)
        if not r.ok:
            return r
        off = self._correct_xy(side, over, "over the mouth", ck_d)
        # the last 3 cm slowly (v1's stroke speed overshot up to 7.6 mm toward the notch mid-descent, the kit's contact
        # timing still 5.6 mm)
        r = self.slow_linear(side, pose.translated(dx=float(off[0]), dy=float(off[1])), label="descend into the mouth",
                             ck=ck_d, scale=float(self.rc["keyed"].get("descent_scale", 0.25)))
        if not r.ok:
            return r
        self._correct_xy(side, pose, "at the release", ck_d, off0=off)
        self.ex.settle(0.1)
        self.caption("release")
        oq = self.open_q(it)
        self.ex.gripper(side, oq, max_time=0.8)
        self.ex.settle(0.4)
        self.held = None
        ck_r = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
        ck_r.pop("dynamic", None)
        self.linear(side, pre, label="retreat", ck=ck_r, stroke=True)
        return StepResult(True, "")



# ============================================================================ T883: the quarter turn and the re-grip (era2-l11h-f8)
QUARTER_SAY = "the reel box stands across the cradle's line, its barcode end a quarter turn from the reader"


def _withheld(rt, branch, reason, want):
    """tasks.kit.inhand2's rule: the branch runs in the teacher, or in the mainline when the decision that started this
    attempt (or the next one) is in `want`; otherwise it is reported as withheld, every time it is reached (never latched)."""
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


class Routine(_Keyed):
    """T883: a box standing a quarter turn off is not carried turned into the cradle: it is set down in line where it
    stood and gripped afresh (routine_cfg `regrip` {say, lo_deg, hi_deg}, region `rest`). The mainline checks it before it
    moves and stops with one fixed sentence (withheld `kit:regrip`, restored by REGRASP only, never latched)."""

    def withhold(self, report):
        return list(dict.fromkeys(super().withhold(report) + ["kit:regrip"]))

    def _allowed(self, branch, reason):
        if branch == "regrip":
            return _withheld(self, branch, reason, ("REGRASP",))
        return super()._allowed(branch, reason)

    def rg_cfg(self):
        rg = self.rc.get("regrip")
        return dict(rg) if isinstance(rg, dict) else {}

    def quarter(self):
        """(cuboids, the box) when the box stands a quarter turn off the cradle's line (its barcode end between lo_deg and
        hi_deg from the reader's direction), else None. Read from the pick look (the wrist camera over the box)."""
        rg = self.rg_cfg()
        if not rg:
            return None
        cs, it = self.look("pick")
        if it is None:
            return None
        turn = self.read_key(it)
        q = math.radians(float(rg.get("lo_deg", 45.0))) < turn <= math.radians(float(rg.get("hi_deg", 135.0)))
        self.note("quarter_check", turn_deg=round(math.degrees(turn), 1), quarter=bool(q))
        return (cs, it) if q else None

    def run_step(self, action):
        q = self.quarter()
        if q is not None:
            why = str(self.rg_cfg().get("say") or QUARTER_SAY)
            if not self._allowed("regrip", why):
                return {"success": False, "reason": why, "attempts": 0}
            r = self.regrip(*q)
            self.note("regrip", ok=r.ok, reason=r.reason)
            if not r.ok:
                return {"success": False, "reason": r.reason, "attempts": 1}
        return super().run_step(action)

    # ------------------------------------------------------------------ the recovery: set it down in line, grip afresh
    def release_poses(self, it, key="place"):
        if key != "rest":
            return super().release_poses(it, key)
        reg = self.region("rest")
        pc = self.cur.get("rest") or self.rc["rest"]
        z_tips = reg["z"] + float(pc.get("drop_clear", 0.003)) + it.height - self.grip_depth(it)
        psi = math.radians(float(self.rc["keyed"]["key_yaw_deg"]))
        y = psi + float(getattr(self, "held_yaw_off", 0.0)) - float(getattr(self, "key_off", 0.0))
        R = _rot_down(y)
        p = np.array([reg["c"][0], reg["c"][1], z_tips + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
        return [(_pose(R, p), y)]

    def regrip(self, cs, it):
        """Pick the box up across its thickness, set it down standing at the rest spot (where it stood) with its barcode
        end toward the reader's direction, open, retreat, park. The plain pick that follows takes a fresh grip."""
        self.read_key(it)
        self.obstacles = self.items_only([o for o in cs if o is not it and np.linalg.norm(o.center[:2] - it.center[:2]) > 0.02])
        sides = sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - it.center[1]))
        for side in sides:
            for fl in (False, True):
                gp = self.plan_grasp(side, it, fl)
                if gp is None:
                    continue
                self.held_yaw_off = gp[4] - self._major(it)
                self._attach(it, self.grip_depth(it))
                rp = self.plan_release(side, it, gp[1], "rest")
                self.held = None
                if rp is None:
                    self.note("regrip_unreachable", side=side, flip=fl)
                    continue
                self.note("regrip_plan", side=side, flip=fl, grasp_yaw_deg=round(math.degrees(gp[4]), 1),
                          release_yaw_deg=round(math.degrees(rp[4]), 1))
                self.caption("set the box down in line and grip it again", cam=f"wrist_{side[0]}")
                r = self.pick_item_step(side, it, gp)
                if not r.ok:
                    self.held = None
                    self.park()
                    return r
                r = self.set_down(side, it, rp)
                if not r.ok:
                    self.ex.gripper(side, self.open_q(it), max_time=0.8)
                    self.held = None
                self.park()
                return r
        return StepResult(False, "the reel box cannot be set down in line from here (no grasp and release)")

    def set_down(self, side, it, rp):
        pose, q, pre, qp, yaw = rp
        r = self.plan_and_go(side, qp, holding=True, label="transport")
        if not r.ok:
            return r
        ck_d = {**self._ck(side, holding=True), "ignore_env": "fingers"}
        ck_d.pop("dynamic", None)
        r = self.linear(side, pose.translated(dz=float(self.rc["keyed"].get("hover_m", 0.03))), holding=True,
                        label="over the rest spot", ck=ck_d)
        if not r.ok:
            return r
        r = self.slow_linear(side, pose, label="set down in line", ck=ck_d,
                             scale=float(self.rc["keyed"].get("descent_scale", 0.25)))
        if not r.ok:
            return r
        self.ex.settle(0.1)
        self.caption("release")
        oq = self.open_q(it)
        self.ex.gripper(side, oq, max_time=0.8)
        self.ex.settle(0.4)
        self.held = None
        ck_r = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
        ck_r.pop("dynamic", None)
        self.linear(side, pre, label="retreat", ck=ck_r, stroke=True)
        return StepResult(True, "")
