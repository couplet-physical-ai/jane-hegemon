"""The family-1 teacher (insertion and assembly, D99): the kit's pick (tasks.kit.routine.PickPlace), then a
tight-tolerance insertion into a hole made of exact box colliders (tasks/kit/insertion.py).

    task.json "routine": "tasks.<TID>.routine:Routine" (a subclass of InsertFit), "routine_cfg": {..., "fit": {
      "part": [x, y, z], "clearance", "depth", "chamfer", "symmetry_deg",    # the Fit (tasks.kit.insertion.fit_of)
      "mouth": [x, y, z], "mouth_yaw_deg",                                     # the hole's mouth centre, stage frame
      "approach_m": 0.004,   # the part's leading face this far above the mouth before the held descent
      "enter_m": 0.001,      # held descent ends this far below the mouth (inside the chamfer), then release
      "press_over_m": 0.0005,# the press goes this far past the seated top height
      "cam_tol_m": 0.004,    # the pole camera calls it seated within this of the seated top height
      "presses": 2,          # press again (deeper by press_step_m) when not seated (the "reseat" branch)
      "press_step_m": 0.001,
      "targets": {"<condition>": "<item>"}}}  # which prop is the part in a condition (default target.name)

The teacher, after the kit's pick (top-down, across the part's faces):
1. carry the part over the mouth, squared to the hole (the release turned by the yaw the part sits at in the fingers:
   `place.item_yaw_deg`, both ways round), its leading face `approach_m` above the mouth;
2. a slow straight held descent to `enter_m` below the mouth: the leading face inside the chamfer, which takes up
   the position error left by perception and the arm (the chamfer is 1.5-2 mm wide);
3. release: the part drops into the hole under its own weight, guided by the chamfer;
4. press: the hand rises clear of the part's top, closes, and comes straight down on the part's top face to the
   seated top height + `press_over_m` (position only; nothing reads a force: see insertion.FORCE), then rises;
5. look: the pole camera over the mouth; seated when the part's top is within `cam_tol_m` of the seated top height.
   Otherwise (the reseat branch, withheld in the mainline as `kit:reseat`): press again `press_step_m` deeper, up to
   `presses` presses.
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

    def pick_item_step(self, side: str, it: Cuboid, gp) -> StepResult:
        r = super().pick_item_step(side, it, gp)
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
        # 2. held descent into the chamfer: leading face from approach_m above to enter_m below the mouth
        mouth_z = float(self.mouth_world()[2])
        tips_in = mouth_z - float(fc.get("enter_m", 0.001)) + (f.part[2] - g)
        self.caption("into the hole")
        r = self.linear(side, self._hand_pose(yaw, tips_in), holding=True, label="held insertion",
                        ck=self._free_ck(side))
        self.note("held_insertion", ok=r.ok, reason=r.reason, tips_target=round(tips_in, 4))
        self.ex.settle(0.15)
        # 3. release
        self.caption("release")
        oq = self.open_q(it)
        self.ex.gripper(side, oq, max_time=0.8)
        self.ex.settle(0.4)
        self.held = None
        # 4. press
        return self.press(side, yaw, it, over=float(fc.get("press_over_m", 0.0005)))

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
