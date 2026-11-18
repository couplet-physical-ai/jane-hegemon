"""T402 back-of-store pegboard: take the blister pack standing in the shipper and hang it on its pegboard hook.

On the kit's routine (tasks/kit/routine.py: Transfer's planners, the kit's top-down grasp and close) with this
station's own steps. The pack stands upright in a divider slot of an open shipper on the stock cart, the hang hole up
and the blister toward the robot (the way it hangs). The teacher finds the pack by its card's top edge (the highest
thing in the shipper: pole camera, depth only), grasps the card's top edge beside the hang hole (fingers across the
card), carries it to the hook with the hole in line with the hook's prong, slides it straight on along the prong,
lowers it onto the prong, opens and backs off. Checked by looking at the hook: the card's top edge hanging there.

Challenge (v:moved): the shipper was left further along the cart than where the station was taught to find it, so the
pack is not in the taught spot; the teacher looks over the whole cart top (the pick region widened by wide_m), the
mainline (withheld) stops: pack not seen. No limits anywhere: nothing clamps a joint, a speed or the workspace.
"""

from __future__ import annotations

import math

import numpy as np

from lab_autonomy import perception as P
from lab_autonomy.executor import StepResult
from lab_autonomy.transfer import PAD_X, Scene
from tasks.kit.routine import Cuboid, PickPlace


class Routine(PickPlace):
    def find_pack(self, widen: float = 0.0) -> Cuboid | None:
        """The card's top edge in the pick region (+ widen): the points above the shipper's walls and the blister."""
        pk = self.rc["pack"]
        reg = self.region("pick", widen)
        fr = self.read_fresh("top")
        pts, _ = P.deproject(fr)
        c, h, z0 = reg["c"], reg["half"], reg["z"]
        m = (np.abs(pts[:, 0] - c[0]) < h[0]) & (np.abs(pts[:, 1] - c[1]) < h[1]) & \
            (pts[:, 2] > z0 + pk["edge_above"]) & (pts[:, 2] < z0 + pk["height"] + 0.03)
        top = pts[m]
        if len(top) < 30:
            self.note("pack_seen", region="pick", widen=widen, n=int(len(top)))
            return None
        zt = float(np.percentile(top[:, 2], 90))
        e = top[top[:, 2] > zt - 0.012]
        y0, y1 = np.percentile(e[:, 1], [2, 98])
        width = float(y1 - y0)
        xc = float(np.median(e[:, 0]))
        self.note("pack_seen", region="pick", widen=widen, n=int(len(top)), x=round(xc, 4), y=[round(float(y0), 4), round(float(y1), 4)],
                  z_top=round(zt, 4))
        if abs(width - pk["width"]) > 0.03:
            return None
        yc = 0.5 * float(y0 + y1)
        if width > pk["width"] + 0.006:   # something else touches the edge's line: the card's own 100 mm span is the densest
            ys = np.sort(e[:, 1])
            starts = np.arange(float(y0), float(y1) - pk["width"] + 1e-9, 0.002)
            if len(starts):
                cnt = np.searchsorted(ys, starts + pk["width"]) - np.searchsorted(ys, starts)
                best = starts[cnt >= cnt.max() - 1]
                yc = float(np.median(best)) + 0.5 * pk["width"]
                width = pk["width"]
                self.note("pack_span", y_center=round(yc, 4))
        return Cuboid(center=np.array([xc, yc, zt]), major=width, minor=pk["card"], height=pk["height"],
                      yaw=math.pi / 2, cells=int(len(e)), region="pick")

    def true_width(self, it: Cuboid) -> float:
        return float(self.rc["pack"]["card"])

    def open_q(self, it: Cuboid) -> float:
        return float(self.rc["pack"].get("open_q", 0.014))

    def attach_card(self, pose, strip: Cuboid, card: Cuboid) -> None:
        """The held pack in the TCP frame: spheres over the whole card and its blister (the grasp is beside the hole)."""
        pk = self.rc["pack"]
        Rm = np.asarray(pose.rotation, float)
        tcp = np.asarray(pose.position, float)
        pts = []
        for fy in np.linspace(-0.5, 0.5, 6):
            for fz in np.linspace(0.22, 1.0, 6):   # below the fingertips: the fingers hold the top edge
                pts.append([card.center[0] - pk["blister_x"] * (fz > pk["blister_from"]), card.center[1] + fy * pk["width"],
                            card.center[2] - fz * pk["height"]])
        P_w = np.asarray(pts, float)
        local = (P_w - tcp) @ Rm   # world -> TCP frame
        self.held = (local, np.full(len(local), 0.013))

    def hook_poses(self, pose, card: Cuboid):
        """The TCP poses that hang the pack held at grasp `pose`: A (the hole in line with the prong, approach_m short of
        its tip), B (slid on), C (lowered onto the prong), D (up off the pack), E (back from the board)."""
        hk = self.rc["hook"]
        tip = self.to_world([hk["tip_x"], hk["y"], hk["z"]])
        hole0 = np.array([card.center[0], card.center[1], card.center[2] - self.rc["pack"]["hole_below_top"]])
        A = pose.translated(dx=float(tip[0] - hole0[0] - hk["approach_m"]), dy=float(tip[1] - hole0[1]), dz=float(tip[2] - hole0[2]))
        B = A.translated(dx=hk["approach_m"] + float(hk["insert_m"]))
        C = B.translated(dz=-hk["drop_m"])
        return A, B, C, C.translated(dz=0.05), C.translated(dz=0.05, dx=-0.10)

    def hook_reachable(self, side: str, pose, card: Cuboid, q_seed) -> bool:
        """Can this arm, holding the pack as grasped at `pose`, reach the approach pose and the slid-on pose?"""
        A, B, C, _, _ = self.hook_poses(pose, card)
        ck = self._ck(side, finger_q=0.003)   # the fingers closed on the card
        qa = self.planners[side].ik(A, q_seed, collision_kwargs=ck, restarts=4)
        if qa is None:
            qa = self.planners[side].ik(A, np.asarray(self.home, float), collision_kwargs=ck, restarts=4)
        if qa is None:
            return False
        ck_i = {**ck, "ignore_env": "fingers"}
        return self.planners[side].ik(C, qa, collision_kwargs=ck_i, restarts=2) is not None

    def hang(self, side: str, pose, card: Cuboid) -> StepResult:
        """Carry the held pack to the hook and slide it on (the grasp `pose` and the card as seen before the grasp)."""
        hk = self.rc["hook"]
        A, B, C, D, E = self.hook_poses(pose, card)
        ck_h = self._ck(side, holding=True, finger_q=0.003)
        q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
        qa = None
        for ck_a in (ck_h, self._ck(side, finger_q=0.003)):   # the card's own outline, then the arm alone (the pack hangs in open air)
            for sd in (q0, np.asarray(self.home, float)):
                qa = self.planners[side].ik(A, sd, collision_kwargs=ck_a, restarts=4)
                if qa is not None:
                    break
            if qa is not None:
                if ck_a is not ck_h:
                    self.note("hook_approach", held_outline=False)
                    ck_h = ck_a
                break
        if qa is None:   # put the pack back in its slot rather than carry it round
            ck_d = {**self._ck(side), "ignore_env": "fingers"}
            self.linear(side, pose, label="back into the slot", ck=ck_d)
            self.ex.gripper(side, self.open_q(card), max_time=0.8)
            self.linear(side, pose.translated(dz=0.08), label="up from the slot", ck=ck_d)
            self.park()
            self.held = None
            return StepResult(False, "the hook cannot be reached with the pack (no approach pose)")
        self.caption("carry the pack to its hook", cam=f"wrist_{side[0]}")
        r = self.plan_and_go(side, qa, holding=True, label="to the hook", ck=ck_h)
        if not r.ok:
            return r
        self.held = None   # the hole goes round the prong: the pack's own outline is not checked from here
        ck_i = {**self._ck(side, finger_q=0.003), "ignore_env": "fingers"}
        ck_i.pop("dynamic", None)
        self.caption("slide the pack onto the hook")
        r = self.linear(side, B, label="onto the hook", ck=ck_i)
        if r.ok:
            r = self.linear(side, C, label="down onto the prong", ck=ck_i)
        self.ex.settle(0.1)
        self.ex.gripper(side, self.open_q(card), max_time=0.8)
        self.ex.settle(0.3)
        self.linear(side, D, label="up off the pack", ck=ck_i)
        self.linear(side, E, label="back from the board", ck=ck_i)
        self.park()
        self.held = None
        return r if r.ok else StepResult(False, f"could not slide the pack onto the hook: {r.reason}")

    def hanging(self) -> bool:
        """Is a pack hanging on the hook? Pole camera points on a card face / blister under the prong, in front of the
        board (nothing is there while the hook is empty)."""
        hk = self.rc["hook"]
        fr = self.read_fresh("top")
        pts, _ = P.deproject(fr)
        lo = self.to_world([hk["tip_x"], hk["y"] - 0.045, hk["z"] - 0.12])
        hi = self.to_world([hk["board_x"] - 0.04, hk["y"] + 0.045, hk["z"] - 0.02])
        m = np.all((pts >= lo) & (pts <= hi), axis=1)
        n = int(m.sum())
        self.note("hang_check", n=n)
        return n >= int(hk.get("seen_min", 25))

    def run_step(self, action) -> dict:
        retries = 1 if self.mainline else int(self.cfg.get("retries", 2))
        wide = float(self.rc.get("wide_m", 0.08))
        verdict = {"success": False, "reason": "", "attempts": 0}
        flip = action in ("REGRASP",)
        pk = self.rc["pack"]
        for attempt in range(1, retries + 1):
            verdict["attempts"] = attempt
            if self.hanging():
                return {"success": True, "reason": "", "attempts": attempt}
            card = self.find_pack()
            if card is None:
                why = "pack not seen in the shipper where it was taught (pole camera)"
                if not self._allowed("look_again", why):
                    verdict["reason"] = why
                    break
                card = self.find_pack(widen=wide)
                if card is None:
                    verdict["reason"] = "pack not found on the cart (pole camera)"
                    break
            self.obstacles = []
            # grasp beside the hang hole: a strip of the card's top edge, off the hole toward the robot's left
            off = float(pk["grip_off_y"])
            strip = Cuboid(center=card.center + np.array([0.0, off, 0.0]), major=0.03, minor=pk["card"], height=pk["height"],
                           yaw=math.pi / 2, cells=card.cells, region="pick")
            self.note("plan_task", attempt=attempt, item=card.as_dict(), grip=strip.as_dict())
            gp, side = None, None
            sides = sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - self.rc["hook"]["y"]))
            for s_ in sides:   # a grasp from which the same arm can also hang the pack (either way round)
                for fl in (flip, not flip):
                    g = self.plan_grasp(s_, strip, fl)
                    if g is None:
                        continue
                    if gp is None:
                        gp, side = g, s_
                    if self.hook_reachable(s_, g[0], card, g[1]):
                        gp, side = g, s_
                        break
                else:
                    continue
                break
            self.note("grasp_choice", side=side, yaw_deg=None if gp is None else round(math.degrees(gp[4]), 1))
            if gp is None:
                verdict["reason"] = "no arm reaches a grasp on the pack's top edge"
                if attempt < retries and self._allowed("regrasp", verdict["reason"]):
                    flip = not flip
                    continue
                break
            verdict["arm"] = side
            r = self.pick_item_step(side, strip, gp)
            if not r.ok:
                verdict["reason"] = r.reason
                self.held = None
                self.park()
                if attempt < retries and self._allowed("regrasp", r.reason):
                    flip = not flip
                    continue
                break
            self.attach_card(gp[0], strip, card)
            r = self.hang(side, gp[0], card)
            if not r.ok:
                verdict["reason"] = r.reason
                if attempt < retries and self._allowed("regrasp", r.reason):
                    continue
                break
            self.ex.settle(2.0)   # let the pack stop swinging before checking it hangs
            if self.hanging():
                return {"success": True, "reason": "", "attempts": attempt, "arm": side}
            verdict["reason"] = "the pack is not hanging on the hook (pole camera)"
            if not (attempt < retries and self._allowed("regrasp", verdict["reason"])):
                break
        return verdict

    def run(self, ex) -> dict:
        self.ex = ex
        self.events = []
        self.scene = Scene()
        self.obstacles, self.held = [], None
        self.placed = {}
        self._gains = None
        action, self.next_action = self.next_action, None
        self.park()
        self.use_step(0)
        verdict = self.run_step(action)
        verdict["withheld_fired"] = list(self.withheld_fired)
        return verdict
