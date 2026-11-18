"""T401 mill cell: open the guard's sliding door, load a blank into the vise, close the door.

The kit's pick-and-place routine (tasks/kit/routine.py) for the blank, plus this station's door: the guard door is a
panel sliding along the top of the guard (rails with retaining lips and end stops, no joint), with a raised grip bar at
each end. The teacher finds the door by its grip bars with the pole camera and slides it with closed fingers against a
grip bar, the way an operator pushes it with a knuckle: open before the load, closed after it, each push checked by
looking again. Taught: the door closed, its near grip bar at the taught spot (`door_closed` region).

Challenge (v:ajar): the door was left half open, so its grip bar is not at the taught spot. The teacher looks over the
whole door track (`door_track`) and slides it from where it is; the mainline (withheld) stops when the bar is not where
it was taught. A door that stops short of the stop (a stiff push) is pushed again (the kit's `regrasp` branch).
No limits anywhere: the door's travel ends at physical stops in the guard, nothing clamps a joint, a speed or the
workspace.
"""

from __future__ import annotations

import math

import numpy as np

from lab_autonomy.transfer import TIP_BELOW_TCP, Scene, _pose, _rot_down
from tasks.kit.routine import Cuboid, PickPlace


class Routine(PickPlace):
    def door_bars(self, key: str) -> list[Cuboid]:
        """The door's grip bars seen by the pole camera in region `key` (support = the door's top face)."""
        fr = self.read_fresh("top")
        cs = self.cuboids(fr, self.region(key), "top")
        d = self.rc["door"]
        L, W, H = d["bar"]
        bars = [c for c in cs if abs(c.major - L) < 0.05 and c.minor < W + 0.02 and abs(c.height - H) < 0.012
                and abs(math.cos(c.yaw)) > 0.9]
        self.note("door_bars", region=key, bars=[b.as_dict() for b in bars])
        return sorted(bars, key=lambda c: c.center[1])

    def door_y(self, bars: list[Cuboid], which: str | None) -> float | None:
        """The door's centre (stage y) from its grip bars: the mean of the two, or one bar known to be the near (smallest
        y) or the far one; a single bar of unknown side counts only when one reading of it lies on the track."""
        d = self.rc["door"]
        if not bars:
            return None
        S_inv = np.linalg.inv(self.world_T_stage)
        ys = sorted(float((S_inv @ np.array([b.center[0], b.center[1], b.center[2], 1.0]))[1]) for b in bars)
        off = float(d["bar_offset"])
        if len(ys) >= 2:
            return 0.5 * (ys[0] + ys[-1])
        if which == "near":
            return ys[0] + off
        if which == "far":
            return ys[0] - off
        lo, hi = min(d["closed_y"], d["open_y"]) - 0.01, max(d["closed_y"], d["open_y"]) + 0.01
        fits = [y for y in (ys[0] + off, ys[0] - off) if lo <= y <= hi]
        return fits[0] if len(fits) == 1 else None

    def plan_door_push(self, bar: Cuboid, dy: float):
        """The longest reachable slide of the door toward dy (the whole way, else 70 / 50 / 35 % of it: an operator
        walks a heavy door over in two pushes too): (side, start pose, end pose, pre pose, slid) or None."""
        d = 1.0 if dy > 0 else -1.0
        half_w = 0.5 * min(bar.minor, bar.major)
        z = bar.center[2] - 0.6 * bar.height + TIP_BELOW_TCP
        sides = sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - bar.center[1]))
        for frac in (1.0, 0.7, 0.5, 0.35):
            for side in sides:
                for clear in (0.035, 0.05):
                    start = np.array([bar.center[0], bar.center[1] - d * (half_w + clear), z])
                    for yawd in (90.0, -90.0, 0.0, 180.0):
                        pose = _pose(_rot_down(math.radians(yawd)), start)
                        ck = {**self._ck(side, finger_q=0.0), "ignore_env": "fingers"}
                        qc = self.planners[side].ik(pose, self.home, collision_kwargs=ck, restarts=3)
                        if qc is None:
                            continue
                        slid = frac * abs(dy)
                        end = pose.translated(dy=d * (slid + clear - 0.006))
                        if self.planners[side].ik(end, qc, collision_kwargs=ck, restarts=3) is None:
                            continue
                        pre = pose.translated(dz=0.08)
                        if self.planners[side].ik(pre, self.home, collision_kwargs=self._ck(side, finger_q=0.0), restarts=3) is None:
                            continue
                        return side, pose, end, pre, d * slid
        return None

    def push_bar(self, bar: Cuboid, dy: float):
        """Slide the door toward dy with closed fingers against `bar`: down beside it, along y, up. Returns
        (StepResult, the planned slide in m)."""
        from lab_autonomy.executor import StepResult
        pp = self.plan_door_push(bar, dy)
        if pp is None:
            return StepResult(False, "the guard door cannot be reached to slide it (no reachable push)"), 0.0
        side, pose, end, pre, slid = pp
        ck = {**self._ck(side, finger_q=0.0), "ignore_env": "fingers"}
        self.note("door_push", side=side, bar=bar.as_dict(), dy=round(dy, 4), planned=round(slid, 4))
        self.caption("slide the guard door" + (" open" if dy > 0 else " closed"), cam=f"wrist_{side[0]}")
        self.ex.gripper(side, 0.0, max_time=0.6)
        qp = self.planners[side].ik(pre, self.home, collision_kwargs=self._ck(side, finger_q=0.0), restarts=3)
        r = self.plan_and_go(side, qp, label="over the door bar", ck=self._ck(side, finger_q=0.0))
        if r.ok:
            r = self.linear(side, pose, label="down beside the bar", ck=ck)
            if r.ok:
                r = self.linear(side, end, label="slide the door", ck=ck)
            up = self.models[side].tcp_pose(np.asarray(getattr(self.bench.refresh(), side).q, float)).translated(dz=0.08)
            self.linear(side, up, label="up from the door", ck=ck)
        self.park()
        return r, slid

    def door(self, want: str) -> str:
        """Bring the door to `want` ("open" | "closed"). Returns "" when done, else the failure reason. The door is
        looked for where it was taught (closed before the load, open after it), then at the other taught end (already
        there: nothing to do); anywhere else along its track is the challenge (look again)."""
        d = self.rc["door"]
        target = d["open_y"] if want == "open" else d["closed_y"]
        taught = d["closed_y"] if want == "open" else d["open_y"]
        key, which = ("door_closed", "far") if want == "open" else ("door_open", "near")
        bars = self.door_bars(key)
        y = self.door_y(bars, which)
        if y is None or abs(y - taught) > d["tol"]:
            done_key, done_which = ("door_open", "near") if want == "open" else ("door_closed", "far")
            yd = self.door_y(self.door_bars(done_key), done_which)
            if yd is not None and abs(yd - target) <= d["tol"]:
                return ""
            why = f"the guard door is not {'closed' if want == 'open' else 'open'} where it was taught"
            if not self._allowed("look_again", why):
                return why
            bars = self.door_bars("door_track")
            y = self.door_y(bars, None)
            if y is None:
                return "the guard door's grip bars are not seen"
        self.door_obs = []
        expect = None
        for push in range(5):
            if abs(y - target) <= d["tol"]:
                break
            if expect is not None and abs(y - expect) > d["tol"]:   # the last push did not move it as far as planned
                if not self._allowed("regrasp", "the guard door stopped short"):
                    return "the guard door stopped short"
            dy = target - y
            bar = bars[0] if dy > 0 else bars[-1]   # push the trailing bar toward the target
            r, slid = self.push_bar(bar, dy + math.copysign(d.get("overshoot", 0.006), dy))
            if not r.ok:
                return r.reason
            expect = y + slid if abs(slid) < abs(dy) else target
            bars = self.door_bars("door_track")
            y = self.door_y(bars, None)
            if y is None:
                return "the guard door's grip bars are not seen after the push"
        if abs(y - target) > d["tol"]:
            return "the guard door stopped short"
        return ""

    def _ck(self, side: str, **kw) -> dict:
        out = super()._ck(side, **kw)
        obs = getattr(self, "door_obs", None)
        if obs:
            C, R = zip(*[self._spheres(o) for o in obs])
            if "dynamic" in out:
                C = (out["dynamic"][0], *C)
                R = (out["dynamic"][1], *R)
            out["dynamic"] = (np.concatenate(C), np.concatenate(R))
        return out

    def run(self, ex) -> dict:
        self.ex = ex
        self.events = []
        self.scene = Scene()
        self.obstacles, self.held = [], None
        self.placed = {}
        self._gains = None
        action, self.next_action = self.next_action, None
        self.park()
        verdict = {"success": False, "reason": "", "attempts": 0}
        self.use_step(0)
        self.door_obs = []
        why = self.door("open")
        if why:
            verdict["reason"] = why
        else:
            done, got = self.verify_place()   # a blank an earlier attempt already loaded is not loaded twice
            if not done:
                verdict = self.run_step(action)
            else:
                verdict = {"success": True, "reason": "", "attempts": 0}
            if verdict.get("success"):
                self.door_obs = []
                why = self.door("closed")
                if why:
                    verdict = {"success": False, "reason": why, "attempts": verdict.get("attempts", 0)}
        verdict["withheld_fired"] = list(self.withheld_fired)
        return verdict
