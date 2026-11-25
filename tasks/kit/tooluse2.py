"""Tool use, lineage 11 (D99 family 5, era2-l11h-f5): challenges whose decision is REGRASP only.

Why a second module. Lineage 10's seed wins family 5 at 0.99 with help off: both tool challenges of tasks/kit/tooluse.py
(`kit:find_tool`, `kit:reach_behind`) are restored by REPLAN_TO_OBSERVED, the second rung of the fast layer's
unknown-cause ladder (RETRY_STAGE -> REPLAN_TO_OBSERVED -> GIVE_UP), so the fast layer settles them without a decision.
tooluse.py stays exactly as it is (lineage 10's tasks import it); the lineage-11 challenges live here and follow
inhand2.py's rule (a check made from what the pole camera sees BEFORE the robot moves, one fixed sentence with none of
the fast layer's failure keywords, never latched, restored by REGRASP only, the recovery a real motion of the family).

Routine `make_tooluse_l11()` -> ToolUseL11 (a tooluse.ToolUse; everything of the old teacher unchanged):
- routine_cfg tool.`turn` {strip: {center, half, surface_z} (the rest's whole length, where a tool laid back either way
  round lies), say (the stop sentence), sign (+1 / -1: which way the head swings while the tool is turned; default -1),
  steps (default 6), lift_m (default 0.10), probe [s0, s1] (default [0.06, 0.16])}: before the tool is taken, the pole
  camera finds its grip post on the rest's strip and reads which way its shaft runs (the depth points at the shaft's
  height in two corridors along the shaft's line, one each side of the post: the head's side has the long shaft, the
  other side only the short tail; `head_side`). The tool lying on its rest the wrong way round (its head toward the
  robot) is the challenge `kit:turn_tool` (REGRASP only): take it by the grip post, lift it, turn it half round about
  the vertical through the point half way between where its post is and where it belongs (`turn_poses`: the head swings
  on the `sign` side), set it down on its rest the right way round and let go; then the job as usual (take it again).
- routine_cfg `part_end` {say, band_rgb, board_rgb (the part's dark printed edge band on its top face and its board),
  front_yaw_deg (stage frame: where the printed side must face, e.g. 180 = toward the robot), tol_deg (default 45)}: the
  part must end with its printed side toward `front_yaw_deg` (the referee's `face_up` with `toward`). Before the stroke
  the pole camera reads, from the brightness of the part's top face, on which side its dark band lies (`band_side`); a
  part lying with its printed side turned away (more than `tol_deg`) is the challenge `kit:turn_part` (REGRASP only):
  the stroke as usual, then the part, now within reach, is taken top-down, turned in the hand by the yaw that brings its
  printed side to the front (a half turn or a quarter turn) and set down where it was. A part already in its place but
  turned is checked and turned the same way (a re-run never latches).
No limits anywhere: the turns are position-controlled straight lines, items held only by the pads' squeeze.
"""
from __future__ import annotations

import math

TURN_TOOL_SAY = "the tool lies on its rest the wrong way round with its head toward the front of the deck"
TURN_PART_SAY = "the box lies with its printed side turned away from the front of the deck"
BRANCHES2 = {"turn_tool": ("REGRASP",), "turn_part": ("REGRASP",)}


def _wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


def head_side(pts, post_xy, v, z_sup: float, *, s0: float = 0.06, s1: float = 0.16, lat: float = 0.02,
              zlo: float = 0.05, zhi: float = 0.10) -> tuple[int, int]:
    """Depth points (N x 3, world) at the shaft's height in the corridor along +v and along -v from the post's centre
    (s0..s1 m out, within `lat` of the line, zlo..zhi above the support) -> (count along +v, count along -v)."""
    import numpy as np   # noqa: PLC0415
    p = np.asarray(pts, float)
    if p.size == 0:
        return 0, 0
    v = np.asarray(v, float)[:2]
    v = v / max(1e-9, float(np.linalg.norm(v)))
    w = np.array([-v[1], v[0]])
    d = p[:, :2] - np.asarray(post_xy, float)[:2]
    s = d @ v
    q = np.abs(d @ w)
    zr = (p[:, 2] > z_sup + zlo) & (p[:, 2] < z_sup + zhi) & (q < lat)
    return int(np.count_nonzero(zr & (s > s0) & (s < s1))), int(np.count_nonzero(zr & (s < -s0) & (s > -s1)))


def band_side(top_pts, band_rgb=None, board_rgb=None, min_n: int = 8, min_contrast: float = 40.0, min_off: float = 0.012):
    """Top-face points (N x 5: x, y, r, g, b; world) -> the unit direction (world xy) from the top face's centre to its
    dark printed band, or None. The band is told by brightness, not hue: a bright room washes a printed colour out
    toward the board's (the skylight store renders an orange end as 247, 238, 213) but a dark print stays dark. Points
    darker than half way between the face's 5th and 95th brightness percentiles are the band's; it needs `min_n` of
    them, a contrast of `min_contrast` (8-bit), and a centroid at least `min_off` m off the face's centre.
    (band_rgb / board_rgb: kept for the record, unused.)"""
    import numpy as np   # noqa: PLC0415
    p = np.asarray(top_pts, float) if top_pts is not None else np.zeros((0, 5))
    if p.ndim != 2 or p.shape[0] < 2 * min_n or p.shape[1] < 5:
        return None
    luma = p[:, 2:5] @ np.array([0.2126, 0.7152, 0.0722])
    lo, hi = np.percentile(luma, 5), np.percentile(luma, 95)
    if hi - lo < min_contrast:
        return None
    band = luma < (lo + hi) / 2
    if band.sum() < min_n or (~band).sum() < min_n:
        return None
    d = p[band, :2].mean(axis=0) - p[:, :2].mean(axis=0)
    n = float(np.linalg.norm(d))
    return None if n < min_off else d / n


def band_side_box(top_pts, center, yaw: float, min_n: int = 8, min_contrast: float = 40.0, edge: float = 0.3,
                  ratio: float = 1.5):
    """As band_side, but read against the box's own sides (part_end.read = "sides"): the top face's dark points are
    counted in the outer `edge` share of each of its four sides (box axes from the pole camera's cuboid yaw); the side
    holding the most of them, by `ratio` over the next, is the printed side -> its outward unit normal (world xy), or
    None. A few dark points elsewhere (mixed pixels at the face's rim, a shadow) cannot tilt the answer."""
    import numpy as np   # noqa: PLC0415
    p = np.asarray(top_pts, float) if top_pts is not None else np.zeros((0, 5))
    if p.ndim != 2 or p.shape[0] < 2 * min_n or p.shape[1] < 5:
        return None
    luma = p[:, 2:5] @ np.array([0.2126, 0.7152, 0.0722])
    lo, hi = np.percentile(luma, 5), np.percentile(luma, 95)
    if hi - lo < min_contrast:
        return None
    dark = luma < (lo + hi) / 2
    if dark.sum() < min_n:
        return None
    u = np.array([math.cos(yaw), math.sin(yaw)])
    w = np.array([-u[1], u[0]])
    d = p[:, :2] - np.asarray(center, float)[:2]
    a, b = d @ u, d @ w
    ha, hb = max(1e-3, float(np.percentile(np.abs(a), 98))), max(1e-3, float(np.percentile(np.abs(b), 98)))
    sides = {(1, 0): a > (1 - 2 * edge) * ha, (-1, 0): a < -(1 - 2 * edge) * ha,
             (0, 1): b > (1 - 2 * edge) * hb, (0, -1): b < -(1 - 2 * edge) * hb}
    cnt = {k: int(np.count_nonzero(dark & m)) for k, m in sides.items()}
    order = sorted(cnt, key=cnt.get, reverse=True)
    if cnt[order[0]] < min_n or cnt[order[0]] < ratio * max(1, cnt[order[1]]):
        return None
    k = order[0]
    n = k[0] * u + k[1] * w
    return n / float(np.linalg.norm(n))


def part_turn(d, front, tol_deg: float = 45.0):
    """The yaw (rad) that turns the printed side's direction d (world xy) onto `front` (world xy), or 0.0 when it is
    already within `tol_deg`. Snapped to a quarter turn (a box's sides)."""
    a = _wrap(math.atan2(front[1], front[0]) - math.atan2(d[1], d[0]))
    if abs(a) <= math.radians(tol_deg):
        return 0.0
    return _wrap(round(a / (math.pi / 2)) * (math.pi / 2))


def turn_angle(u_from, u_to, sign: int) -> float:
    """The signed yaw (rad) that turns direction u_from onto u_to, the way `sign` asks when the two are about opposite
    (within 20 degrees of a half turn), else the short way."""
    a = _wrap(math.atan2(u_to[1], u_to[0]) - math.atan2(u_from[1], u_from[0]))
    if abs(abs(a) - math.pi) < math.radians(20):
        a = abs(a) if sign > 0 else -abs(a)
    return a


def turn_poses(T_from, T_to, sign: int = -1, steps: int = 6, lift: float = 0.10) -> list:
    """Tool frames (4x4, world; origin = the post top's centre, x = the head's direction, z up) of the turn: up `lift`
    above T_from, then `steps` equal yaw steps about the vertical through the fixed point of the planar motion that maps
    T_from's post onto T_to's (a half turn: half way between them), ending `lift` above T_to; the set-down is T_to."""
    import numpy as np   # noqa: PLC0415
    A, B = np.asarray(T_from, float), np.asarray(T_to, float)
    phi = turn_angle(A[:2, 0], B[:2, 0], sign)
    a, b = A[:2, 3], B[:2, 3]
    c_, s_ = math.cos(phi), math.sin(phi)
    R = np.array([[c_, -s_], [s_, c_]])
    M = np.eye(2) - R
    if abs(np.linalg.det(M)) < 1e-6:     # no turn: a straight carry
        ctr = None
    else:
        ctr = np.linalg.solve(M, b - R @ a)
    z0 = float(A[2, 3]) + lift
    z1 = float(B[2, 3]) + lift
    out = []
    for k in range(0, steps + 1):
        f = k / steps
        ph = phi * f
        ck, sk = math.cos(ph), math.sin(ph)
        Rk = np.array([[ck, -sk], [sk, ck]])
        p = a + (b - a) * f if ctr is None else ctr + Rk @ (a - ctr)
        T = np.eye(4)
        T[:2, :2] = Rk @ A[:2, :2]
        T[2, 2] = 1.0
        T[:2, 3] = p
        T[2, 3] = z0 + (z1 - z0) * f
        out.append(T)
    return out


def make_tooluse_l11():
    """The routine class (built lazily: tasks.kit.routine needs the lab tree)."""
    import numpy as np   # noqa: PLC0415
    from lab_autonomy import perception as P   # noqa: PLC0415
    from lab_autonomy.executor import StepResult   # noqa: PLC0415

    from .inhand2 import _withheld   # noqa: PLC0415
    from .routine import TIP_BELOW_TCP, PAD_X, _pose, _rot_down   # noqa: PLC0415
    from .tooluse import make_tooluse   # noqa: PLC0415

    Base = make_tooluse()

    class ToolUseL11(Base):
        """tooluse.ToolUse + the lineage-11 challenge `kit:turn_tool` (see the module doc)."""

        def turn_cfg(self) -> dict:
            tt = self.tc().get("turn")
            return dict(tt) if isinstance(tt, dict) else {}

        def pe_cfg(self) -> dict:
            pe = self.rc.get("part_end")
            return dict(pe) if isinstance(pe, dict) else {}

        def wants_top_pts(self) -> bool:
            return bool(self.pe_cfg()) or super().wants_top_pts()

        def withhold(self, report) -> list[str]:
            return (super().withhold(report) + (["kit:turn_tool"] if self.turn_cfg() else [])
                    + (["kit:turn_part"] if self.pe_cfg() else []))

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch in BRANCHES2:
                return _withheld(self, branch, reason, BRANCHES2[branch])
            return super()._allowed(branch, reason)

        # ---------------------------------------------------------------- which way the tool lies
        def head_dir(self, post) -> tuple[np.ndarray | None, dict]:
            """The head's direction (world, unit) from the depth points along the post's shaft line, or None."""
            tt = self.turn_cfg()
            ax = post.yaw if post.major >= post.minor else post.yaw + math.pi / 2    # the post's long top edge
            v = np.array([math.cos(ax + math.pi / 2), math.sin(ax + math.pi / 2), 0.0])
            pts, _ = P.deproject(self.read_fresh("top"))
            zs = float(post.extra.get("support_z", post.center[2] - post.height))
            s0, s1 = (float(x) for x in tt.get("probe", (0.06, 0.16)))
            n_p, n_m = head_side(pts, post.center[:2], v, zs, s0=s0, s1=s1)
            info = {"plus": n_p, "minus": n_m, "v_deg": round(math.degrees(math.atan2(v[1], v[0])), 1)}
            if max(n_p, n_m) < 25 or max(n_p, n_m) < 3 * max(1, min(n_p, n_m)):
                return None, info
            return (v if n_p > n_m else -v), info

        def check_turn(self) -> str:
            """The tool's lie on its rest, read before anything else is planned (it is the first thing a person sees):
            reversed -> the challenge (withheld: its sentence; restored / teacher: turned round here). '' = go on."""
            tt = self.turn_cfg()
            if not tt:
                return ""
            t = self.tc()
            post = self._post_in(self._region_of(tt["strip"], "tool_strip"))
            if post is None:
                return ""
            u, info = self.head_dir(post)
            u0 = self._stage_dir(float(t["home"].get("yaw_deg", 0.0)))
            self.note("tool_lie", post=post.as_dict(), **info,
                      head_dir_deg=None if u is None else round(math.degrees(math.atan2(u[1], u[0])), 1))
            if u is None or float(np.dot(u, u0)) > 0.0:
                return ""
            why = str(tt.get("say") or TURN_TOOL_SAY)
            if not self._allowed("turn_tool", why):
                return why
            r = self.turn_tool(post, u)
            self.note("turn_tool", ok=r.ok, reason=r.reason)
            return "" if r.ok else r.reason

        def tool_job(self, part, others: list) -> StepResult:
            why = self.check_turn()
            if why:
                return StepResult(False, why)
            return super().tool_job(part, others)

        def find_tool(self):
            why = self.check_turn()   # normally already done by tool_job (then the tool lies right: nothing here)
            if why:
                return None, None, why
            return super().find_tool()

        # ---------------------------------------------------------------- the recovery: turn it half round on its rest
        def turn_tool(self, post, u) -> StepResult:
            t, tt = self.tc(), self.turn_cfg()
            h = t["home"]
            T_G0 = self._T(np.asarray(post.center, float), u)
            hz = self.to_world([h["center"][0], h["center"][1], h["surface_z"] + float(t["post"][2]) + 0.004])
            T_set = self._T(hz, self._stage_dir(float(h.get("yaw_deg", 0.0))))
            poses = turn_poses(T_G0, T_set, int(tt.get("sign", -1)), int(tt.get("steps", 6)), float(tt.get("lift_m", 0.10)))
            pay = float(t.get("mass", 0.15))
            self._as_tool()
            self._tool_width = float(t["post"][1])
            try:
                side = gp = Ttg = None
                for s in sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - post.center[1])):
                    g = self.plan_grasp(s, post)
                    if g is None:
                        self.note("turn_grasp_unreachable", side=s)
                        continue
                    Tt = np.linalg.inv(g[0].matrix) @ T_G0
                    q, ok = g[1], True
                    for k, T_k in enumerate(poses + [T_set]):
                        q = self.planners[s].ik(self.tcp_for(T_k, Tt), q, collision_kwargs=self._ck_tool(s), restarts=3)
                        if q is None:
                            self.note("turn_pose_unreachable", side=s, at=k)
                            ok = False
                            break
                    if ok:
                        side, gp, Ttg = s, g, Tt
                        break
                if side is None:
                    return StepResult(False, "the tool cannot be taken up and turned round from where it lies")
                self.obstacles = []
                self.caption("turn the tool round on its rest", cam=f"wrist_{side[0]}")
                r = self.pick_item_step(side, post, gp)
                if not r.ok:
                    self.park()
                    return StepResult(False, f"tool: {r.reason}")
                self.held = None
                ck = self._ck_tool(side)
                cur = self._tcp_now(side)
                up = self.tcp_for(poses[0], Ttg)
                if up.position[2] > cur.position[2] + 0.005:
                    r = self.linear(side, cur.translated(dz=float(up.position[2] - cur.position[2])), label="turn: up", ck=ck,
                                    stroke=True, payload=pay)
                    if not r.ok:
                        return self._abort_tool(side, r.reason)
                for k, T_k in enumerate(poses[1:], 1):
                    r = self.linear(side, self.tcp_for(T_k, Ttg), label=f"turn: step {k}", ck=ck, stroke=True, payload=pay)
                    if not r.ok:
                        return self._abort_tool(side, r.reason)
                r = self.linear(side, self.tcp_for(T_set, Ttg), label="turn: set down", ck=ck, payload=pay)
                self.ex.settle(0.2)
                oq = float(min(0.05, float(t["post"][1]) / 2 + 0.012))
                self.ex.gripper(side, oq, max_time=0.8)
                self.ex.settle(0.3)
                self.linear(side, self._tcp_now(side).translated(dz=0.08), label="turn: retreat", ck=self._ck_tool(side, oq))
                self.park()
                return r
            finally:
                self._tool_width = None
                self._as_part()

        # ---------------------------------------------------------------- the part's printed side (routine_cfg part_end)
        def part_yaw(self, it) -> float | None:
            """The yaw that brings the part's printed side to the front (0.0: it faces the front), None: not read."""
            pe = self.pe_cfg()
            tp = it.extra.get("top_pts")
            if pe.get("read") == "sides":   # lineage-11 T852 on: which of the box's four sides carries the dark band
                d = band_side_box(tp, it.center[:2], it.yaw)
            else:
                d = band_side(tp, pe["band_rgb"], pe["board_rgb"])
            if d is None:
                info = {}
                if tp is not None and len(tp):
                    tp = np.asarray(tp, float)
                    c = tp[:, 2:5] / np.maximum(1e-6, tp[:, 2:5].sum(axis=1, keepdims=True))
                    info = {"n": int(len(tp)), "rgb_mean": np.round(tp[:, 2:5].mean(axis=0), 1).tolist(),
                            "chroma_p10": np.round(np.percentile(c, 10, axis=0), 3).tolist(),
                            "chroma_p90": np.round(np.percentile(c, 90, axis=0), 3).tolist()}
                self.note("printed_side", read=False, item=it.as_dict(), top_pts=tp is not None, **info)
                return None
            front = self._stage_dir(float(pe.get("front_yaw_deg", 180.0)))
            a = part_turn(d, front[:2], float(pe.get("tol_deg", 45.0)))
            self.note("printed_side", read=True, dir_deg=round(math.degrees(math.atan2(d[1], d[0])), 1),
                      turn_deg=round(math.degrees(a), 1))
            return a

        def run_step(self, action) -> dict:
            pe = self.pe_cfg()
            if not pe:
                return super().run_step(action)
            why = str(pe.get("say") or TURN_PART_SAY)
            verdict = {"success": False, "reason": "", "attempts": 1}
            if pe.get("at") == "pick":
                return self.run_turn_first(action, why)
            done, got = self.verify_place()
            if not done:   # before anything moves: which way the part's printed side faces where it lies
                _, it = self.look("pick")
                a = None if it is None else self.part_yaw(it)
                if a and not self._allowed("turn_part", why):
                    verdict["reason"] = why
                    return verdict
                verdict = super().run_step(action)
                if not verdict.get("success"):
                    return verdict
                done, got = self.verify_place()
            if got is None:
                return verdict if done else {**verdict, "success": False, "reason": "the part is not in its place (pole camera)"}
            a = self.part_yaw(got)
            if not a:
                return {**verdict, "success": True, "reason": ""}
            if not self._allowed("turn_part", why):
                return {**verdict, "success": False, "reason": why}
            r = self.turn_part(got, a)
            self.note("turn_part", ok=r.ok, reason=r.reason)
            if not r.ok:
                return {**verdict, "success": False, "reason": r.reason}
            done, got = self.verify_place()
            a = None if got is None else self.part_yaw(got)
            ok = bool(done and got is not None and a == 0.0)
            return {**verdict, "success": ok, "reason": "" if ok else why}

        def run_turn_first(self, action, why: str) -> dict:
            """part_end.at = "pick" (a push: the place is beyond reach): the part is turned where it lies BEFORE the
            stroke (the challenge `kit:turn_part`, REGRASP only), then the job as usual; the printed side is read again
            where it ends (a part already in its place, turned, cannot be reached: reported, never retried here)."""
            done, got = self.verify_place()
            if not done:
                _, it = self.look("pick")
                a = None if it is None else self.part_yaw(it)
                if a:
                    if not self._allowed("turn_part", why):
                        return {"success": False, "reason": why, "attempts": 1}
                    r = self.turn_part(it, a, key="pick")
                    self.note("turn_part", ok=r.ok, reason=r.reason, at="pick")
                    if not r.ok:
                        return {"success": False, "reason": r.reason, "attempts": 1}
                verdict = super().run_step(action)
                if not verdict.get("success"):
                    return verdict
                done, got = self.verify_place()
            if got is None:
                return {"success": bool(done), "reason": "" if done else "the part is not in its place (pole camera)", "attempts": 1}
            a = self.part_yaw(got)
            ok = bool(done and a == 0.0)
            return {"success": ok, "reason": "" if ok else why, "attempts": 1}

        def turn_part(self, it, a: float, key: str = "place") -> StepResult:
            """Take the part top-down where it stands, turn it in the hand by `a` (rad) and set it down on the same spot."""
            self.obstacles = []
            for side in sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - it.center[1])):
                gp = self.plan_grasp(side, it)
                if gp is None:
                    self.note("turn_part_grasp_unreachable", side=side)
                    continue
                g = self.grip_depth(it)
                self._attach(it, g)
                rp = self.plan_turned_release(side, it, gp[1], gp[4] + a, key)
                self.held = None
                if rp is None:
                    self.note("turn_part_release_unreachable", side=side)
                    continue
                self.caption("turn the box round where it stands", cam=f"wrist_{side[0]}")
                r = self.pick_item_step(side, it, gp)
                if not r.ok:
                    self.held = None
                    self.park()
                    return r
                q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
                rp = self.plan_turned_release(side, it, q0, gp[4] + a, key) or rp
                pose, q, pre, qp, yaw = rp
                r = self.plan_and_go(side, qp, holding=True, label="turn: carry")
                if r.ok:
                    ck_d = {**self._ck(side, holding=True), "ignore_env": "fingers"}
                    ck_d.pop("dynamic", None)
                    r = self.linear(side, pose, holding=True, label="turn: set down", ck=ck_d, stroke=True, contact_tail=0.02)
                self.ex.settle(0.1)
                oq = self.open_q(it)
                self.ex.gripper(side, oq, max_time=0.8)
                self.ex.settle(0.3)
                self.held = None
                ck_r = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
                ck_r.pop("dynamic", None)
                self.linear(side, pre, label="turn: retreat", ck=ck_r, stroke=True)
                self.park()
                return r
            return StepResult(False, "the box cannot be taken up and turned round where it stands")

        def plan_turned_release(self, side: str, it, q_from, yaw: float, key: str = "place"):
            """Release poses on the part's own spot with the hand at `yaw` (+- 8 degrees), as place_item_step's
            (`key`: the region whose surface the part stands on)."""
            reg = self.region(key)
            clear = float((self.rc.get(key) or {}).get("drop_clear", self.rc["place"].get("drop_clear", 0.015)))
            g = self.grip_depth(it)
            z_tips = reg["z"] + clear + it.height - g
            ck = {**self._ck(side, holding=True), "ignore_env": "fingers"}
            seeds = [np.asarray(q_from, float), np.asarray(self.home, float)]
            for tw in (0.0, math.radians(8), -math.radians(8)):
                y = yaw + tw
                R = _rot_down(y)
                p = np.array([it.center[0], it.center[1], z_tips + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
                pose = _pose(R, p)
                q = None
                for sd in seeds:
                    q = self.planners[side].ik(pose, sd, collision_kwargs=ck, restarts=3)
                    if q is not None:
                        break
                if q is None:
                    continue
                for dz in (0.08, 0.05):
                    pre = pose.translated(dz=dz)
                    for sd in (q, self.home):
                        qp = self.planners[side].ik(pre, sd, collision_kwargs=self._ck(side, holding=True), restarts=4)
                        if qp is not None:
                            return pose, q, pre, qp, y
            return None

    return ToolUseL11


def __getattr__(name):   # tasks.kit.tooluse2:ToolUseL11 (lazy: the lab tree only on the box)
    if name == "ToolUseL11":
        cls = make_tooluse_l11()
        globals()["ToolUseL11"] = cls
        return cls
    raise AttributeError(name)
