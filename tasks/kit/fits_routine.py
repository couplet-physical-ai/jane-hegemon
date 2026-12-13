"""The teachers of the first-time fit classes (tasks/kit/fits.py), on the kit's InsertFit (insertion_routine.py).

KeyedFit (routine_cfg "fit" with "key": {"w", "d", "lift"}, symmetry 360): a square part with a key rib on one face.
- Look: the kit's pick look and its wrist-camera refinement (straight above, 1 mm cells), then the rib: of the top
  face's four edges, the one whose points span the narrowest band across it is the rib's end (the rib is `key.w`
  wide, the body `part` wide). The part's yaw is then known over the full turn (the rib's direction) and its body
  centre (the top face's extent less the rib).
- Grasp: across the two flat faces either side of the rib (the pads never touch the rib), at the body centre.
- Release: the ONE hand yaw that puts the rib into the keyway (mouth_yaw_deg + the rib's angle in the hand); the hand
  turns up to 180 degrees on the carry. Then InsertFit's held descent, loose release, press and seat check.
- The seat check sees a part whose rib met the bore's top standing about `key.lift` proud: not seated, and the
  verdict says so (it went in turned).

SideFit (routine_cfg "fit" with "mouth_rpy_deg" turning the hole's axis horizontal, "part_axis": "x"): a part lying on
the deck pushed sideways into a receptacle on an upright panel.
- Grasp: top-down across the part's sides, near its back end (`back_grip_m` from it), the hand's x along the push.
- Carry the part to `approach_m` short of the mouth on the hole's axis, settle, correct the arm's steady error
  across the axis (y and z, from the measured joints), push straight in along the axis to the full depth +
  `push_over_m`, settle, open, back out along the axis, up.
- Seat check: the pole camera over the panel's front: the part's back end within `cam_tol_m` of where a seated part's
  back end is. If short (stopped on the lead-in), push again with the closed fingers on its back face (the reseat
  branch, withheld in the mainline).
No limits anywhere: nothing clamps a joint, a speed, a force or the workspace.
"""
from __future__ import annotations

import math

import numpy as np

from lab_autonomy.capacity import GRIPPER
from lab_autonomy.executor import StepResult
from lab_autonomy.transfer import PAD_X, TIP_BELOW_TCP, _pose, _rot_down

from . import insertion as I
from lab_autonomy import perception as RP
from .fits import own_key_free
from .insertion_routine import InsertFit
from .routine import Cuboid, PickPlace



def _wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


# ====================================================================================================== keyed
class KeyedFit(InsertFit):
    # This class's `fit.key` is its own rib block {w, d, lift, slot_w, slot_d}, not the insertion kit's keyed fit
    # {end, y, w, t, ...} (60a926b). The kit's keyed path (InsertFit.key_cfg, insertion.fit_of's key, the top-face points)
    # stays off here, exactly as when the step-1 records were made (kit before 60a926b): rib_cfg is this class's accessor.
    def rib_cfg(self) -> dict:
        return (self.fit_cfg() or {}).get("key") or {}

    def key_cfg(self) -> None:
        return None

    def wants_top_pts(self) -> bool:
        return PickPlace.wants_top_pts(self)

    def fit(self) -> I.Fit:
        return I.fit_of(own_key_free(self.fit_cfg()))

    def cuboids(self, fr, reg: dict, cam: str):
        self._last_frame = (fr, cam)
        return super().cuboids(fr, reg, cam)

    def read_key(self, it: Cuboid) -> Cuboid | None:
        """The rib's direction from the last look's points on the part's top face (see the module doc)."""
        fr, cam = getattr(self, "_last_frame", (None, None))
        if fr is None:
            return None
        pts, _ = RP.deproject(fr)
        top = float(it.center[2])
        body = float(self.fit().part[0])
        kc = self.rib_cfg()
        rib_d = float(kc.get("d", 0.005))
        m = (np.linalg.norm(pts[:, :2] - it.center[:2], axis=1) < body * 0.5 + rib_d + 0.01) & (np.abs(pts[:, 2] - top) < 0.004)
        xy = pts[m, :2]
        if len(xy) < 40:
            self.note("key_read", ok=False, n=int(len(xy)))
            return None
        mu = xy.mean(axis=0)
        best = None
        rows = []
        for k in range(4):
            th = it.yaw + k * math.pi / 2
            u = np.array([math.cos(th), math.sin(th)])
            v = np.array([-u[1], u[0]])
            pu, pv = (xy - mu) @ u, (xy - mu) @ v
            band = pu > pu.max() - min(0.004, 0.8 * rib_d)
            if band.sum() < 4:
                continue
            spread = float(np.percentile(pv[band], 95) - np.percentile(pv[band], 5))
            rows.append((round(math.degrees(_wrap(th)), 1), round(1e3 * spread, 1), int(band.sum())))
            if best is None or spread < best[0]:
                best = (spread, th, u, pu)
        if best is None:
            self.note("key_read", ok=False, rows=rows)
            return None
        spread, th, u, pu = best
        others = sorted(r[1] for r in rows)[1:] if len(rows) > 1 else [0]
        ok = spread < 0.7 * body and min(others) > 1e3 * (spread + 0.004)
        # the body's centre: along the rib axis from the points beside the rib only (the rib is key.w wide, so points
        # more than key.w / 2 + 1.5 mm off its line span exactly the body), across it from all points
        v = np.array([-u[1], u[0]])
        pv = (xy - mu) @ v
        side = np.abs(pv - float(np.median(pv))) > float(kc.get("w", 0.008)) / 2 + 0.0015
        if side.sum() >= 20:
            c_u = (float(np.percentile(pu[side], 98)) + float(np.percentile(pu[side], 2))) / 2
        else:
            c_u = (float(pu.max()) - rib_d + float(pu.min())) / 2
        c_v = (float(np.percentile(pv, 98)) + float(np.percentile(pv, 2))) / 2
        cen = mu + u * c_u + v * c_v
        self.note("key_read", ok=bool(ok), key_yaw_deg=round(math.degrees(_wrap(th)), 1), rows=rows, cam=cam)
        if not ok:
            return None
        return Cuboid(np.array([cen[0], cen[1], top]), body, body, it.height, _wrap(th), it.cells, region=it.region,
                      extra={**it.extra, "key_yaw": _wrap(th)})

    TURN_RESTORE = ("REPLAN_TO_OBSERVED", "REGRASP")

    def withhold(self, report) -> list[str]:
        out = super().withhold(report)
        if self.rib_cfg() and "kit:turn" not in out:
            out.append("kit:turn")
        return out

    def _allowed(self, branch: str, reason: str) -> bool:
        if branch != "turn":
            return super()._allowed(branch, reason)
        if not self.mainline:
            return True
        if self.next_action in self.TURN_RESTORE or ((self.kit or {}).get("restore_branch")
                                                     and getattr(self, "cur_action", None) in self.TURN_RESTORE):
            return True
        self.withheld_fired.append({"id": "kit:turn", "reason": reason})
        if self.report_fn is not None:
            try:
                self.report_fn("kit:turn", reason)
            except Exception:  # noqa: BLE001
                pass
        return False

    def mouth_look(self):
        """The part standing proud in the bore's mouth (it went in turned and stopped on its rib): its top face from
        the pole camera over the jig, then from the wrist camera straight above."""
        fc = self.fit_cfg()
        c = np.asarray(fc["mouth"], float)
        reg_cfg = {"center": [float(c[0]), float(c[1])], "half": [0.03, 0.03], "surface_z": float(c[2])}
        saved = self.cur.get("pick")
        self.cur["pick"] = reg_cfg
        try:
            fr = self.read_fresh("top")
            cs = self.cuboids(fr, self.region("pick"), "top")
            mw = self.mouth_world()
            near = [x for x in cs if np.linalg.norm(x.center[:2] - mw[:2]) < 0.015 and 0.015 < x.height < 0.048]
            if not near:
                self.note("mouth_look", found=False)
                return None
            it = max(near, key=lambda x: x.center[2])
            self._in_wrist, res0 = True, self.HM_RES
            try:
                self.HM_RES = float(fc.get("wrist_hm_res", 0.001))
                cs2, _ = self.wrist_look("pick", 0.0, near=it.center)
            finally:
                self.HM_RES, self._in_wrist = res0, False
            near2 = [x for x in cs2 if np.linalg.norm(x.center[:2] - mw[:2]) < 0.015 and 0.015 < x.height < 0.048]
            it2 = max(near2, key=lambda x: x.center[2]) if near2 else it
            kt = self.read_key(it2)
            self.note("mouth_look", found=True, key=kt is not None, item=it2.as_dict())
            return kt
        finally:
            if saved is None:
                self.cur.pop("pick", None)
            else:
                self.cur["pick"] = saved

    def look(self, key: str, *, widen: float = 0.0):
        cs, it = super().look(key, widen=widen)
        if key != "pick" or self.fit_cfg() is None or not self.rib_cfg():
            return cs, it
        kt = self.read_key(it) if it is not None else None
        if it is not None and kt is None and not getattr(self, "_in_wrist", False):   # the rib not read (the pole
            # camera, or a look that missed it): look from straight above
            self._in_wrist, res0 = True, self.HM_RES
            try:
                self.HM_RES = float(self.fit_cfg().get("wrist_hm_res", 0.001))
                _, it2 = self.wrist_look("pick", 0.0, near=it.center)
            finally:
                self.HM_RES, self._in_wrist = res0, False
            if it2 is not None:
                kt = self.read_key(it2)
        if it is None and not getattr(self, "_in_wrist", False):   # not on the deck: standing proud in the mouth?
            kt = self.mouth_look()
        if kt is None:
            return cs, None
        self.key_yaw = float(kt.extra["key_yaw"])
        # which way the rib goes in: into the keyway; the nearest square turn when the turn is withheld (the mainline
        # squares the part to the bore as for any square pin and does not turn it to its rib)
        M = math.radians(float(self.fit_cfg().get("mouth_yaw_deg", 0.0)))
        dev = _wrap(self.key_yaw - M)
        self.key_target = M
        if abs(dev) > math.radians(45) and not self._allowed("turn", "the pin's key rib does not face the keyway: it "
                                                                     "has to be turned to its rib before it goes in"):
            self.key_target = _wrap(M + round(dev / (math.pi / 2)) * (math.pi / 2))
        self.note("key_target", key_yaw_deg=round(math.degrees(self.key_yaw), 1),
                  target_deg=round(math.degrees(self.key_target), 1))
        return cs, kt

    def grasp_poses(self, it: Cuboid, flip: bool = False):
        """Across the faces either side of the rib: the hand's x along the rib axis (either way round), no twist (the
        pads square the part)."""
        if self.fit_cfg() is None or "key_yaw" not in it.extra:
            return super().grasp_poses(it, flip)
        g = self.grip_depth(it)
        out = []
        for dy in (0.0, math.pi):
            y = it.extra["key_yaw"] + dy
            R = _rot_down(y)
            p = np.array([it.center[0], it.center[1], it.center[2] - g + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
            out.append((_pose(R, p), y))
        return out   # the turn to the release is the same either way (mouth yaw - rib yaw)

    def pick_item_step(self, side: str, it: Cuboid, gp) -> StepResult:
        r = super().pick_item_step(side, it, gp)
        if "key_yaw" in it.extra:   # the rib's angle in the hand: hand yaw - rib yaw (0 or 180 degrees)
            self.held_yaw_off = round(_wrap(float(gp[4]) - float(it.extra["key_yaw"])) / math.pi) * math.pi
        return r

    def release_poses(self, it: Cuboid, key: str = "place"):
        out = super().release_poses(it, key)
        fc = self.fit_cfg()
        if fc is None or key != "place" or not self.rib_cfg():
            return out
        want = float(getattr(self, "key_target", math.radians(float(fc.get("mouth_yaw_deg", 0.0))))) + float(getattr(self, "held_yaw_off", 0.0))
        keep = [py for py in out if abs(_wrap(py[1] - want)) < math.radians(2)]
        self.note("keyed_release", hand_yaw_deg=round(math.degrees(_wrap(want)), 1), poses=len(keep))
        return keep

    def verify_place(self):
        ok, top = super().verify_place()
        if ok or top is None or not self.rib_cfg():
            return ok, top
        proud = float(top.center[2]) - self.seated_top_z()
        self.key_proud = proud
        return ok, top

    def run_step(self, action) -> dict:
        verdict = super().run_step(action)
        proud = getattr(self, "key_proud", None)
        if not verdict.get("success") and proud is not None and proud > 0.5 * float(self.rib_cfg().get("lift", 0.010)):
            verdict["reason"] = "the part stands proud of the bore on its key: it went in turned"
        return verdict


# ====================================================================================================== sideways
class SideFit(InsertFit):
    """A part lying on the deck pushed sideways into a receptacle with a horizontal axis (see the module doc).
    routine_cfg "fit": the Fit block (part = (across, across, along)), "mouth" (the mouth's centre, stage frame),
    "mouth_rpy_deg" (the socket frame: its +z out of the mouth), "part_axis": "x", "back_grip_m" (the pads' centre
    this far from the part's back end), "approach_m", "push_over_m" (the push goes this far past the floor; the arm's
    joint servo gives), "cam_tol_m", "presses"."""

    # ------------------------------------------------------------------ geometry
    def axis_in(self) -> np.ndarray:
        """The hole's axis into the hole (world frame)."""
        Rs = I._rot(self.fit_cfg().get("mouth_rpy_deg", (0, 0, 0)))
        a = self.to_world(np.asarray(self.fit_cfg()["mouth"]) + Rs @ np.array([0, 0, -1.0])) - self.mouth_world()
        return a / np.linalg.norm(a)

    def push_yaw(self) -> float:
        a = self.axis_in()
        return math.atan2(float(a[1]), float(a[0]))

    def L(self) -> float:
        return float(self.fit().part[2])

    def back_grip(self) -> float:
        return float(self.fit_cfg().get("back_grip_m", 0.010))

    def _push_pose(self, s: float, it: Cuboid | None = None):
        """The hand pushing: its x along the axis, the pads' centre on the axis line, the part's front face `s` past
        the mouth (s < 0: short of it), the fingertips `grip_depth` below the part's top."""
        f = self.fit()
        a = self.axis_in()
        c = self.mouth_world()
        pad = c + a * (s - (self.L() - self.back_grip()))
        g = self.grip_depth(it) if it is not None else float(self.rc.get("grip_depth", 0.008))
        # z_bias_m: the part rides this much lower in the two-pad grasp than the fingertip model puts it (the held
        # part's weight; measured with the referee's pose in the smoke runs: 0.4 mm), so the hand carries it this much higher
        tips_z = float(c[2]) + f.part[1] / 2 - g + float(self.fit_cfg().get("z_bias_m", 0.0))
        R = _rot_down(self.push_yaw())
        p = np.array([pad[0], pad[1], tips_z + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
        return _pose(R, p)

    # ------------------------------------------------------------------ grasp near the back end
    def grasp_poses(self, it: Cuboid, flip: bool = False):
        if self.fit_cfg() is None:
            return super().grasp_poses(it, flip)
        yaw0 = it.yaw if it.major >= it.minor else it.yaw + math.pi / 2
        g = self.grip_depth(it)
        py = self.push_yaw()
        out = []
        for dy in (0.0, math.pi):
            y = yaw0 + dy                     # the hand's x (and the part's front) along y
            u = np.array([math.cos(y), math.sin(y)])
            cen = it.center[:2] - u * (self.L() / 2 - self.back_grip())
            R = _rot_down(y)
            p = np.array([cen[0], cen[1], it.center[2] - g + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
            out.append((_pose(R, p), y, abs(_wrap(py - y))))
        out.sort(key=lambda x: x[2])          # the smaller turn to the push first
        return [(p, y) for p, y, _ in out]

    def pick_item_step(self, side: str, it: Cuboid, gp) -> StepResult:
        r = super().pick_item_step(side, it, gp)
        self.held_yaw_off = 0.0
        return r

    def plan_release(self, side: str, it: Cuboid, q_from, key: str = "place"):
        if self.fit_cfg() is None or key != "place":
            return super().plan_release(side, it, q_from, key)
        fc = self.fit_cfg()
        pose = self._push_pose(-float(fc.get("approach_m", 0.004)), it)
        pre = self._push_pose(-float(fc.get("pre_m", 0.03)), it)
        ck = {**self._ck(side, holding=True), "ignore_env": "fingers"}
        ck.pop("dynamic", None)
        for sd in (np.asarray(q_from, float), np.asarray(self.home, float)):
            q = self.planners[side].ik(pose, sd, collision_kwargs=self._free_ck(side), restarts=6)
            if q is None:
                self.note("side_ik", side=side, at="mouth", why=getattr(self.planners[side], "last_status", ""),
                          tcp=[round(float(v), 4) for v in np.asarray(pose.position)])
                continue
            for sd2 in (q, self.home):
                qp = self.planners[side].ik(pre, sd2, collision_kwargs=ck, restarts=6)
                if qp is not None:
                    return pose, q, pre, qp, self.push_yaw()
                self.note("side_ik", side=side, at="pre", why=getattr(self.planners[side], "last_status", ""))
        return None

    def _correct_cross(self, side: str, target, label: str, ck: dict, tol: float = 0.0007, off0=None) -> np.ndarray:
        """InsertFit._correct_xy across the axis: the measured TCP against the commanded one, the error across the
        hole's axis (horizontal across and vertical) commanded away, twice at most. Returns the offset in use."""
        a = self.axis_in()
        off = np.zeros(3) if off0 is None else np.asarray(off0, float).copy()
        settle = float((self.fit_cfg() or {}).get("settle_s", 0.6))
        gain = float((self.fit_cfg() or {}).get("correct_gain", 0.8))
        n = int((self.fit_cfg() or {}).get("corrections", 5))
        tol = float((self.fit_cfg() or {}).get("correct_tol_m", tol))
        for k in range(n):
            self.ex.settle(settle)
            q = np.asarray(getattr(self.bench.refresh(), side).q, float)
            act = np.asarray(self.models[side].tcp_pose(q).position, float)
            err = np.asarray(target.position, float) - act
            err = err - a * float(err @ a)
            self.note("cross_error", at=label, k=k, err_mm=[round(1e3 * float(v), 2) for v in err])
            if float(np.linalg.norm(err)) < tol or k == n - 1:
                break
            off = off + gain * err   # (InsertFit._correct_xy's update: the command moves by the residual against the target)
            r = self.linear(side, target.translated(dx=float(off[0]), dy=float(off[1]), dz=float(off[2])), holding=True,
                            label=f"{label}: correct", ck=ck)
            if not r.ok:
                break
        return off

    def place_item_step(self, side: str, it: Cuboid, key: str = "place") -> StepResult:
        fc = self.fit_cfg()
        if fc is None:
            return super().place_item_step(side, it, key)
        f = self.fit()
        q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
        rp = self.plan_release(side, it, q0, key)
        if rp is None:
            return StepResult(False, "no collision-free approach to the receptacle")
        pose, q, pre, qp, yaw = rp
        self.caption("transport", cam=f"wrist_{side[0]}")
        r = self.plan_and_go(side, qp, holding=True, label="transport")
        if not r.ok:
            return r
        ck = self._free_ck(side)
        self.ex.settle(0.15)
        off = self._correct_cross(side, pre, "in front of the receptacle", ck)
        r = self.linear(side, pose.translated(dx=float(off[0]), dy=float(off[1]), dz=float(off[2])), holding=True,
                        label="line up with the mouth", ck=ck)
        if not r.ok:
            return r
        self.ex.settle(0.15)
        off = self._correct_cross(side, pose, "at the mouth", ck, off0=off)
        self.caption("push it in")
        s_end = f.depth + float(fc.get("push_over_m", 0.002))
        if fc.get("held_depth_m") is not None:   # held only this far (the fingers stay clear of the housing's face),
            s_end = min(s_end, float(fc["held_depth_m"]))   # then let go and push it home from behind (below)
        # into the lead-in first, stop, settle and correct across the axis again (the arm's error while moving is
        # larger than at rest), then on along the axis
        s_mid = float(fc.get("lead_stop_m", f.chamfer * 0.6))
        mid = self._push_pose(s_mid, it)
        r = self.linear(side, mid.translated(dx=float(off[0]), dy=float(off[1]), dz=float(off[2])), holding=True,
                        label="into the lead-in", ck=ck)
        off = self._correct_cross(side, mid, "in the lead-in", ck, off0=off)
        tgt = self._push_pose(s_end, it).translated(dx=float(off[0]), dy=float(off[1]), dz=float(off[2]))
        r = self.linear(side, tgt, holding=True, label="push in along the axis", ck=ck)
        self.note("side_push", ok=r.ok, reason=r.reason)
        self.ex.settle(0.3)
        self.caption("release")
        self.ex.gripper(side, self.open_q(it), max_time=0.8)
        self.ex.settle(0.3)
        self.held = None
        a = self.axis_in()
        back = tgt.translated(dx=float(-a[0] * 0.035), dy=float(-a[1] * 0.035))
        r = self.linear(side, back, label="back out along the axis", ck=ck)
        r2 = self.linear(side, back.translated(dz=0.06), label="up", ck=ck)
        if not (r.ok and r2.ok):
            return r if not r.ok else r2
        if s_end < f.depth:   # home with the closed fingers on its back face
            r3 = self.push_back_face(side, s_end, 0)
            if not r3.ok:
                return r3
        return StepResult(True, "")

    # ------------------------------------------------------------------ check: the part's back end on the camera
    def back_end(self) -> float | None:
        """Where the pole camera sees the part's back end, as s (the front face's depth past the mouth it implies)."""
        f = self.fit()
        a = self.axis_in()
        c = self.mouth_world()
        fr = self.read_fresh("top")
        pts, _ = RP.deproject(fr)
        d = pts - c
        s_ax = d @ a
        cross = d - np.outer(s_ax, a)
        horiz = np.array([-a[1], a[0], 0.0])
        top = float(c[2]) + f.part[1] / 2
        m = ((np.abs(cross @ horiz) < f.part[0] / 2 - 0.002) & (s_ax < -0.003) & (s_ax > -self.L() - 0.06)
             & (pts[:, 2] - top < 0.004) & (pts[:, 2] - top > -float((self.fit_cfg() or {}).get("sag_band_m", 0.004))))
        if m.sum() < 10:
            self.note("side_check", seen=int(m.sum()))
            return None
        back = float(np.percentile(s_ax[m], 2))
        return back + self.L()

    def verify_place(self):
        fc = self.fit_cfg()
        if fc is None:
            return super().verify_place()
        s = self.back_end()
        ok = s is not None and abs(s - self.fit().depth) <= float(fc.get("cam_tol_m", 0.004))
        self.note("seat_check", ok=ok, front_depth=None if s is None else round(s, 4), want=round(self.fit().depth, 4))
        self.last_side_s = s
        return ok, None

    def run_step(self, action) -> dict:
        fc = self.fit_cfg()
        if fc is not None:   # the part already in the receptacle, short of home (left part-way in): push it home
            s0 = self.back_end()
            if s0 is not None and s0 > 0.003 and abs(s0 - self.fit().depth) > float(fc.get("cam_tol_m", 0.004)):
                self.note("side_found_short", front_depth=round(s0, 4))
                if self._allowed("reseat", "the plug is in the receptacle but not pushed home"):
                    side = "right" if self.mouth_world()[1] < 0 else "left"
                    for k in range(int(fc.get("presses", 2))):
                        r = self.reseat_held(side, s0)
                        self.park()
                        ok, _ = self.verify_place()
                        self.note("reseat_push", k=k, ok=ok, step_ok=r.ok)
                        if ok:
                            return {"success": True, "reason": "", "arm": side, "attempts": 1, "presses": k + 1}
                        s0 = getattr(self, "last_side_s", None)
                        if s0 is None:
                            break
                    return {"success": False, "reason": "the plug is not pushed home in the receptacle after pushing again",
                            "attempts": 1}
        verdict = PickPlace.run_step(self, action)   # the kit's step, not the vertical reseat
        if fc is None or verdict.get("success") or verdict.get("reason") != "placement not verified (pole camera)":
            return verdict
        s = getattr(self, "last_side_s", None)
        if s is None:
            return verdict
        if not self._allowed("reseat", "the part is not pushed home in the receptacle"):
            verdict["reason"] = "the part is not pushed home in the receptacle"
            return verdict
        side = verdict.get("arm") or "right"
        for k in range(int(fc.get("presses", 2))):
            r = self.push_back_face(side, s, k)
            self.park()
            ok, _ = self.verify_place()
            s = getattr(self, "last_side_s", s)
            self.note("reseat_push", k=k, ok=ok, step_ok=r.ok)
            if ok:
                return {"success": True, "reason": "", "arm": side, "attempts": verdict.get("attempts", 1), "presses": k + 1}
            if s is None:
                break
        verdict["reason"] = "the part is not pushed home in the receptacle after pushing again"
        return verdict

    FINGER_FRONT = 0.0245   # the closed fingers' front faces, hand x from the TCP (transfer.FINGER_X less its margin)

    def reseat_held(self, side: str, s_now: float) -> StepResult:
        """The part sticks out of the receptacle short of home: take hold of it across its sides near its back end
        (open, down over it, close), level it on the axis, push it home along the axis held, let go, back out."""
        f = self.fit()
        fc = self.fit_cfg()
        ck = self._free_ck(side)
        g = float(self.rc.get("grip_depth", 0.008))
        ow = float(fc.get("reseat_open_m", 0.016))
        pose = self._push_pose(s_now)
        self.caption("take hold of it", cam=f"wrist_{side[0]}")
        self.ex.gripper(side, ow, max_time=0.8)
        q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
        qp = self.planners[side].ik(pose.translated(dz=0.05), q0, collision_kwargs=self._ck(side, finger_q=ow), restarts=6)
        if qp is None:
            return StepResult(False, "cannot reach over the part in the receptacle")
        r = self.plan_and_go(side, qp, label="over the part", ck=self._ck(side, finger_q=ow))
        if not r.ok:
            return r
        r = self.linear(side, pose, label="down over it", ck=ck)
        if not r.ok:
            return r
        self.ex.settle(0.1)
        self.ex.gripper(side, 0.0, torque=GRIPPER.feedforward_torque, max_time=2.5, speed=0.02)
        self.ex.settle(0.2)
        self.note("reseat_grasp", finger=round(float(getattr(self.bench.refresh(), side).gripper.position), 4), g=g)
        off = self._correct_cross(side, pose, "holding it in the mouth", ck)
        tgt = self._push_pose(f.depth + float(fc.get("reseat_over_m", fc.get("push_over_m", 0.002)))).translated(
            dx=float(off[0]), dy=float(off[1]), dz=float(off[2]))
        self.caption("push it home")
        r = self.linear(side, tgt, holding=True, label="push it home along the axis", ck=ck)
        self.note("reseat_held_push", ok=r.ok, reason=r.reason)
        self.ex.settle(0.3)
        self.ex.gripper(side, ow, max_time=0.8)
        self.ex.settle(0.3)
        a = self.axis_in()
        back = tgt.translated(dx=float(-a[0] * 0.035), dy=float(-a[1] * 0.035))
        r = self.linear(side, back, label="back out along the axis", ck=ck)
        r2 = self.linear(side, back.translated(dz=0.06), label="up", ck=ck)
        return r if not r.ok else r2

    def push_back_face(self, side: str, s_now: float, k: int) -> StepResult:
        """The closed fingers on the part's back face, pushed along the axis to the seated back-end position."""
        f = self.fit()
        a = self.axis_in()
        c = self.mouth_world()
        R = _rot_down(self.push_yaw())
        tips_z = float(c[2]) - 0.002
        ck = self._free_ck(side)

        def at(s_front):   # the fingers' front faces on the part's back face when its front is s_front deep
            backp = c + a * (s_front - self.L())
            return _pose(R, np.array([backp[0], backp[1], tips_z + TIP_BELOW_TCP]) - R[:, 0] * self.FINGER_FRONT)
        self.caption("push it home")
        self.ex.gripper(side, 0.0, max_time=0.8)
        start = at(s_now - 0.02)
        q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
        q = self.planners[side].ik(start.translated(dz=0.05), q0, collision_kwargs=ck, restarts=4)
        if q is None:
            return StepResult(False, "cannot reach behind the part")
        r = self.plan_and_go(side, q, label="behind the part", ck=ck)
        if not r.ok:
            return r
        r = self.linear(side, start, label="down behind the part", ck=ck)
        if not r.ok:
            return r
        r = self.linear(side, at(f.depth + float(self.fit_cfg().get("push_over_m", 0.002)) + 0.001 * k), label="push home",
                        ck=ck)
        self.ex.settle(0.3)
        self.linear(side, at(s_now - 0.03), label="back off", ck=ck)
        self.linear(side, at(s_now - 0.03).translated(dz=0.06), label="up", ck=ck)
        return r


# ====================================================================================================== hung on a peg
class HangFit(SideFit):
    """A part with a through hole (its local y), standing on edge on the deck, hung on a peg that sticks out of an
    upright board, angled up (routine_cfg "fit": "peg_root", "peg_dir" (out of the board), "peg_len", "hole_center"
    (the part frame), "top_above_hole_m" (the part's top above the hole's centre), "pre_m", "approach_m", "engage_m",
    plus the Fit keys InsertFit reads).
    - Grasp: the kit's top-down grasp across the part's thickness at its top face's centre (the hole's axis is then
      the hand's y).
    - Carry it to `pre_m` outside the peg's tip with the hole's centre on the peg's axis line (hand y along the peg),
      correct the arm's steady error across the axis, slide it along the axis onto the peg to `engage_m` past the
      tip, open, lift straight up: it drops a few mm onto the peg and hangs.
    - Check: the pole camera sees the part's top over the peg, above anything the peg or a fallen part shows."""

    def peg(self):
        fc = self.fit_cfg()
        root = self.to_world(fc["peg_root"])
        d = np.asarray(fc["peg_dir"], float)
        d = d / np.linalg.norm(d)
        return root, d, float(fc["peg_len"])

    def axis_in(self) -> np.ndarray:
        return -self.peg()[1]

    def _hang_pose(self, s: float, it: Cuboid | None, yaw: float):
        """The hand with the hole's centre on the peg's axis `s` past its tip (s < 0: outside the tip)."""
        root, d, L = self.peg()
        H = root + d * (L - s)
        g = self.grip_depth(it) if it is not None else float(self.rc.get("grip_depth", 0.01))
        tips_z = float(H[2]) + float(self.fit_cfg()["top_above_hole_m"]) - g
        R = _rot_down(yaw)
        p = np.array([H[0], H[1], tips_z + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
        return _pose(R, p)

    def grasp_poses(self, it: Cuboid, flip: bool = False):
        return PickPlace.grasp_poses(self, it, flip)

    def hand_yaws(self) -> list[float]:
        """Hand yaws with the hand's y along the peg (either way round), the one nearest the grasp's first."""
        a = self.axis_in()
        base = math.atan2(float(a[1]), float(a[0])) + math.pi / 2   # _rot_down(y): hand y = (sin y, -cos y, 0)
        g = float(getattr(self, "grasp_hand_yaw", 0.0))
        return sorted((_wrap(base), _wrap(base + math.pi)), key=lambda y: abs(_wrap(y - g)))

    def pick_item_step(self, side: str, it: Cuboid, gp) -> StepResult:
        return InsertFit.pick_item_step(self, side, it, gp)

    def plan_release(self, side: str, it: Cuboid, q_from, key: str = "place"):
        if self.fit_cfg() is None or key != "place":
            return PickPlace.plan_release(self, side, it, q_from, key)
        fc = self.fit_cfg()
        ck = {**self._ck(side, holding=True), "ignore_env": "fingers"}
        ck.pop("dynamic", None)
        for yaw in self.hand_yaws():
            pose = self._hang_pose(-float(fc.get("approach_m", 0.008)), it, yaw)
            pre = self._hang_pose(-float(fc.get("pre_m", 0.025)), it, yaw)
            for sd in (np.asarray(q_from, float), np.asarray(self.home, float)):
                q = self.planners[side].ik(pose, sd, collision_kwargs=self._free_ck(side), restarts=3)
                if q is None:
                    continue
                for sd2 in (q, self.home):
                    qp = self.planners[side].ik(pre, sd2, collision_kwargs=ck, restarts=4)
                    if qp is not None:
                        return pose, q, pre, qp, yaw
        return None

    def place_item_step(self, side: str, it: Cuboid, key: str = "place") -> StepResult:
        fc = self.fit_cfg()
        if fc is None:
            return PickPlace.place_item_step(self, side, it, key)
        q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
        rp = self.plan_release(side, it, q0, key)
        if rp is None:
            return StepResult(False, "no collision-free approach to the peg")
        pose, q, pre, qp, yaw = rp
        self.caption("transport", cam=f"wrist_{side[0]}")
        r = self.plan_and_go(side, qp, holding=True, label="transport")
        if not r.ok:
            return r
        ck = self._free_ck(side)
        self.ex.settle(0.15)
        off = self._correct_cross(side, pre, "off the peg's tip", ck)
        r = self.linear(side, pose.translated(dx=float(off[0]), dy=float(off[1]), dz=float(off[2])), holding=True,
                        label="line the hole up with the peg", ck=ck)
        if not r.ok:
            return r
        self.ex.settle(0.15)
        off = self._correct_cross(side, pose, "at the peg's tip", ck, off0=off)
        self.caption("onto the peg")
        tgt = self._hang_pose(float(fc.get("engage_m", 0.03)), it, yaw).translated(dx=float(off[0]), dy=float(off[1]),
                                                                                   dz=float(off[2]))
        r = self.linear(side, tgt, holding=True, label="slide it onto the peg", ck=ck)
        self.note("hang_slide", ok=r.ok, reason=r.reason)
        self.ex.settle(0.2)
        self.caption("release")
        self.ex.gripper(side, self.open_q(it), max_time=0.8)
        self.ex.settle(0.4)
        self.held = None
        r2 = self.linear(side, tgt.translated(dz=0.07), label="up off the part", ck=ck)
        if not r2.ok:
            return r2
        return StepResult(True, "")

    def verify_place(self):
        fc = self.fit_cfg()
        if fc is None:
            return PickPlace.verify_place(self)
        root, d, L = self.peg()
        fr = self.read_fresh("top")
        pts, _ = RP.deproject(fr)
        # where the part's top hangs: over the peg between engage +- 25 mm, above the peg's highest point + 6 mm
        a = self.axis_in()
        rel = pts - root
        along = -(rel @ d)        # distance from the root toward... (negative outward); use the horizontal span
        horiz_out = np.array([d[0], d[1], 0.0])
        horiz_out /= np.linalg.norm(horiz_out)
        across = np.array([-horiz_out[1], horiz_out[0], 0.0])
        u = rel @ horiz_out
        peg_top = float(root[2]) + L * float(d[2]) + float(fc.get("peg_half", 0.006)) + 0.006
        m = (u > 0.004) & (u < L * float(horiz_out @ d) + 0.01) & (np.abs(rel @ across) < 0.03) & (pts[:, 2] > peg_top) \
            & (pts[:, 2] < peg_top + 0.06)
        ok = int(m.sum()) >= int(fc.get("check_points", 15))
        self.note("hang_check", ok=ok, points=int(m.sum()), above_z=round(peg_top, 4), along_unused=float(np.mean(along)) if len(along) else 0.0)
        return ok, None

    # ------------------------------------------------------------------ an old part on the peg: take it off first
    CLEAR_RESTORE = ("REPLAN_TO_OBSERVED", "REGRASP")

    def withhold(self, report) -> list[str]:
        out = super().withhold(report)
        if self.fit_cfg() is not None and self.fit_cfg().get("clear") and "kit:clear" not in out:
            out.append("kit:clear")
        return out

    def _allowed(self, branch: str, reason: str) -> bool:
        if branch != "clear":
            return super()._allowed(branch, reason)
        if not self.mainline:
            return True
        if self.next_action in self.CLEAR_RESTORE or ((self.kit or {}).get("restore_branch")
                                                      and getattr(self, "cur_action", None) in self.CLEAR_RESTORE):
            return True
        self.withheld_fired.append({"id": "kit:clear", "reason": reason})
        if self.report_fn is not None:
            try:
                self.report_fn("kit:clear", reason)
            except Exception:  # noqa: BLE001
                pass
        return False

    def peg_top_points(self) -> np.ndarray:
        """Points of anything hanging on the peg (above its highest point + 6 mm, over its length, within 3 cm of it)."""
        fc = self.fit_cfg()
        root, d, L = self.peg()
        fr = self.read_fresh("top")
        pts, _ = RP.deproject(fr)
        rel = pts - root
        ho = np.array([d[0], d[1], 0.0])
        ho /= np.linalg.norm(ho)
        across = np.array([-ho[1], ho[0], 0.0])
        u = rel @ ho
        peg_top = float(root[2]) + L * float(d[2]) + float(fc.get("peg_half", 0.006)) + 0.006
        m = (u > 0.004) & (u < L * float(ho @ d) + 0.01) & (np.abs(rel @ across) < 0.03) & (pts[:, 2] > peg_top) \
            & (pts[:, 2] < peg_top + 0.06)
        return pts[m]

    def clear_peg(self) -> StepResult:
        """Take the part that hangs on the peg off it: grasp its top across its thickness, lift it off the peg's top,
        slide it out along the peg past the tip, set it down in the `aside` region, open."""
        fc = self.fit_cfg()
        P = self.peg_top_points()
        if len(P) < int(fc.get("check_points", 15)):
            return StepResult(True, "")
        root, d, L = self.peg()
        top = float(np.percentile(P[:, 2], 90))
        cen = np.median(P[P[:, 2] > top - 0.004], axis=0) if (P[:, 2] > top - 0.004).sum() >= 5 else np.median(P, axis=0)
        g = float(self.rc.get("grip_depth", 0.01))
        ow = float(fc.get("clear_open_m", 0.024))
        side = "right" if float(root[1]) < 0 else "left"
        ck = self._free_ck(side)
        self.note("clear_seen", n=int(len(P)), top=round(top, 4), cen=[round(float(v), 4) for v in cen],
                  ext=[[round(float(v), 4) for v in P.min(0)], [round(float(v), 4) for v in P.max(0)]])
        self.caption("take the old one off the peg", cam=f"wrist_{side[0]}")
        for yaw in self.hand_yaws():
            R = _rot_down(yaw)
            grasp = _pose(R, np.array([cen[0], cen[1], top - g + TIP_BELOW_TCP]) - R[:, 0] * PAD_X)
            q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
            qp = self.planners[side].ik(grasp.translated(dz=0.05), q0, collision_kwargs=self._ck(side, finger_q=ow), restarts=6)
            if qp is None:
                continue
            self.ex.gripper(side, ow, max_time=0.8)
            r = self.plan_and_go(side, qp, label="over the old part", ck=self._ck(side, finger_q=ow))
            if not r.ok:
                continue
            r = self.linear(side, grasp, label="down to its top", ck=ck)
            if not r.ok:
                return r
            self.ex.settle(0.1)
            self.ex.gripper(side, 0.0, torque=GRIPPER.feedforward_torque, max_time=2.5, speed=0.02)
            self.ex.settle(0.2)
            fin = float(getattr(self.bench.refresh(), side).gripper.position)
            self.note("clear_grasp", finger=round(fin, 4), yaw_deg=round(math.degrees(yaw), 1),
                      tcp=[round(float(v), 4) for v in grasp.position])
            up = grasp.translated(dz=float(fc.get("clear_lift_m", 0.009)))
            self.linear(side, up, label="lift it off the peg's top", ck=ck)
            # slide it out along the peg's direction from wherever it hangs, past the tip
            P0 = np.asarray(up.position, float)
            t_now = float((P0 - root) @ d)
            off = d * max(0.0, (L + 0.03) - t_now)
            r = self.linear(side, up.translated(dx=float(off[0]), dy=float(off[1]), dz=float(off[2]) + 0.01),
                            label="slide it off the peg", ck=ck)
            self.note("clear_slide", ok=r.ok, reason=r.reason, t_from=round(t_now, 4))
            a = self.cur.get("aside") or self.rc.get("aside")
            if a:
                c = self.to_world([a["center"][0], a["center"][1], a["surface_z"]])
                tips = float(c[2]) + float(fc.get("clear_drop_m", 0.085)) - g + 0.006
                dn = _pose(R, np.array([c[0], c[1], tips + TIP_BELOW_TCP]) - R[:, 0] * PAD_X)
                qa = self.planners[side].ik(dn.translated(dz=0.05), np.asarray(getattr(self.bench.refresh(), side).q, float),
                                            collision_kwargs=self._ck(side), restarts=6)
                if qa is not None:
                    self.plan_and_go(side, qa, label="carry it aside", ck=self._ck(side))
                    self.linear(side, dn, label="down beside", ck=self._ck(side))
            self.ex.gripper(side, ow, max_time=0.8)
            self.ex.settle(0.3)
            self.park()
            left = self.peg_top_points()
            ok = len(left) < int(fc.get("check_points", 15))
            self.note("clear_check", ok=ok, points=int(len(left)))
            return StepResult(ok, "" if ok else "the old part is still on the peg")
        return StepResult(False, "cannot reach the old part on the peg")

    def run_step(self, action) -> dict:
        fc = self.fit_cfg()
        if fc is not None and fc.get("clear"):
            P = self.peg_top_points()
            if len(P) >= int(fc.get("check_points", 15)):
                self.note("peg_occupied", points=int(len(P)))
                if self._allowed("clear", "something already hangs on the peg: it has to come off first"):
                    r = self.clear_peg()
                    if not r.ok:
                        return {"success": False, "reason": r.reason, "attempts": 1}
        return PickPlace.run_step(self, action)
