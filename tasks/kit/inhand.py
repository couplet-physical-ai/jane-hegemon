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

Not built yet (honest list): regrasp in the air, a two-arm handover (one arm passes the item to the other turned by
the handover), and a pivot against a fixture; each needs its own primitive in the controls layer and its own teacher.
No limits anywhere.
"""
from __future__ import annotations

import math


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
    already within this of end_yaw_deg needs no turn), say (the stop reason)}. The item lies on its `faces` face; its
    length is its longest dimension; the marked end is read from the colour of the two end bands of its top face
    (PickPlace.top_end, the reorient cue's code).

    The teacher picks it top-down across its width (hand along its length), turns it in the hand about the vertical while
    carrying it (the wrist) and sets it down with the marked end toward end_yaw_deg: the release yaw follows from the
    grasp's own yaw (held_yaw_off) and which end is marked. In the mainline the turn is withheld as `kit:turn` (the
    robot stops before the pick with the reason "<say>"); REGRASP or REPLAN_TO_OBSERVED restores it under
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
                ids = [i for i in ids if i != "kit:reorient"] + ["kit:turn"]
            return ids

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch == "turn":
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
            self._turn_ok = False
            if tu and self.sl_cfg() is None and self.in_cfg() is None:
                cs, it = self.look("pick")
                if it is not None:
                    mk = self.marked(it)
                    off = abs(self._wrap(mk["dir"] - self.end_yaw()))
                    self.note("turn_check", item=it.as_dict(), marked=mk["top"], end_dir_deg=round(math.degrees(mk["dir"]), 1),
                              off_deg=round(math.degrees(off), 1))
                    if off > math.radians(float(tu.get("tol_deg", 40))):
                        why = str(tu.get("say") or "the item's marked end faces the wrong way for its place")
                        if not self._allowed("turn", why):
                            return {"success": False, "reason": why, "attempts": 1}
                        self.caption("turn it round in the hand on the way to its place")
                self._turn_ok = True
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
    say (the stop reason)}. In the mainline the handover is withheld as `kit:handover` (the robot stops before the
    pick); REGRASP or REPLAN_TO_OBSERVED restores it under `tasks_kit.restore_branch`. No limits anywhere."""
    from .routine import GRIPPER, PAD_X, TIP_BELOW_TCP, Cuboid, PickPlace, StepResult, _pose, _rot_down   # noqa: PLC0415
    import numpy as np   # noqa: PLC0415

    class Handover(PickPlace):
        def ho_cfg(self) -> dict | None:
            ho = self.rc.get("handover")
            return ho if isinstance(ho, dict) and ho else None

        def withhold(self, report) -> list[str]:
            ids = super().withhold(report)
            return ids + ["kit:handover"] if self.ho_cfg() else ids

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch == "handover":
                return _allowed_new(self, branch, reason)
            return super()._allowed(branch, reason)

        # -------------------------------------------------------------- geometry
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
            L, W, H = self.dims()
            giver, taker = ho.get("giver", "left"), ho.get("taker", "right")
            n = int(ho.get("steps", 6))
            hold = self.to_world(ho["hold_at"])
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
                u = np.array([math.cos(yaw), math.sin(yaw), 0.0])     # the giver's hand x = along the item
                # the item's middle sits PAD_X ahead of the TCP at the pads' height: its centre = the pads' point
                d = hold - (pose.matrix[:3, 3] + pose.matrix[:3, 0] * PAD_X + pose.matrix[:3, 2] * (TIP_BELOW_TCP + H / 2 - g_g))
                hp = _pose(pose.matrix[:3, :3], pose.matrix[:3, 3] + d)
                att_g = self._held_spheres(L * 0.5, W, H, g_g)   # only the middle of it near the pads (the rest swept below)
                ck_hold = {**self._ck(giver, holding=False), "attached": att_g}
                ck_hold.pop("dynamic", None)
                q_hp = self.planners[giver].ik(hp, qp, collision_kwargs=ck_hold, restarts=4)
                if q_hp is None:
                    self.note("handover_unreachable", what="hold pose", flip=flip)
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
                        for ty in (yaw, yaw + math.pi):
                            Rt = _rot_down(ty)
                            pt = np.array([tp[0], tp[1], top - td + TIP_BELOW_TCP]) - Rt[:, 0] * PAD_X
                            tg = _pose(Rt, pt)
                            ck_t = self._ck_with(taker, q_end, 0.0, finger_q=oq_t, env_fingers=True)
                            # the last few cm are next to the giver's fingers: the arm-arm check is left to the pre-grasp
                            q_tg = self.planners[taker].ik(tg, home_g, collision_kwargs={k2: v for k2, v in ck_t.items()
                                                                                         if k2 != "other_spheres"}, restarts=6)
                            if q_tg is None:
                                continue
                            tpre = tg.translated(dz=0.07)
                            q_tpre = self.planners[taker].ik(tpre, q_tg, collision_kwargs=self._ck_with(taker, q_end, 0.0, finger_q=oq_t),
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
                            att_t = self._held_spheres(L, H, W, td, along0=-sgn * float(ho.get("taker_from_mid", 0.05)) * (1 if ty == yaw else -1))
                            rel = None
                            for ry in (s_yaw, s_yaw + math.pi):
                                Rr = _rot_down(ry)
                                ex = Rr[:, 0]
                                # where the pads go so that the item's middle lands on the slot centre
                                mid_off = -sgn * float(ho.get("taker_from_mid", 0.05)) * (1 if ty == yaw else -1)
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
        def handover(self, it) -> StepResult:
            p = self.plan_handover(it)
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
            for k, (pk, _) in enumerate(p["arc"]):
                r = self.linear(gv, pk, holding=True, label=f"roll {k + 1}/{len(p['arc'])}", ck=ck_roll, stroke=True)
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
                why = str(ho.get("say") or "the item lies flat and the slot takes it only standing on its long edge")
                if not self._allowed("handover", why):
                    verdict["reason"] = why
                    break
                self.obstacles = self.items_only([c for c in cs if c is not it and np.linalg.norm(c.center[:2] - it.center[:2]) > 0.02])
                r = self.handover(it)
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


def __getattr__(name):   # tasks.kit.inhand:ReorientUp / TurnYaw / Handover (lazy: the lab tree only on the box)
    mk = {"ReorientUp": make_reorient_up, "TurnYaw": make_turn_yaw, "Handover": make_handover}.get(name)
    if mk is not None:
        cls = mk()
        globals()[name] = cls
        return cls
    raise AttributeError(name)
