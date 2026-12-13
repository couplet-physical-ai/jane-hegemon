"""data.multiscene.rec: the multi-scene set's box hook (hooks ["data.multiscene.rec:make_hook"], spec key `ms`).

One episode of a P4a train seed under the lab dressing, or of a dropped first-time task on a seed of the multi-scene
block, run by the scripted routine with every branch on (the teacher: no supervisor, no Jane). The hook never moves the
robot and never changes the world except through the person's hand (below); it records:

- frames: the three bench cameras exactly as the robot's helpers get them (the raw read, then the lineage's camera
  model, veil.camera usb-v1, keyed like floor.hook: "<scenario>|<seed>", frame index = round(30 x policy time)), every
  `frame_every`-th executor frame (default 10: 3 Hz), each saved as Jane's shift logs save them (crystal._log_frames:
  longest side 256 px, PIL's default resize, JPEG quality 88) under `ms/frames/<k>_<cam>.jpg`;
- the hand skill's episode (floor/vlaio.py): bench14 state every `vla_every`-th frame (default 2: 15 Hz), action =
  the next row's state (as recorded shifts), 96 px images on the labelled frames (obs every 5th row);
- ground truth from the simulator at every labelled frame (`ms/labels.jsonl`): the tracked props' poses (stage
  frame), both TCPs and gripper openings, the person's hand pose and how much of it the top camera sees (hand and
  forearm sample points projected with the camera's own K and pose, occlusion tested on its depth image), the item's
  `where` (gripper / source / target / bench / unseen), `placed`, `upright` (tasks with an upright check), and the
  routine's stage (its caption, scrubbed by veil.core.scrub_text, plus a coarse step word).

The person's hand (spec ms.hand): the chaos hand body of the lab's person conditions (learning/chaos/v2/ops_hand.py,
authored into the stage by data.multiscene.batch), driven with `chaos.hand_go`: at seed-drawn times it appears beside
the station on the person's side (the far side of the bench from the robot), reaches in over the item, the target or
the path between them, holds 1.5-3.5 s at 8-18 cm above it, and withdraws. No hand plan comes within 15 cm of a TCP
when it is planned. P4a person conditions (v2:hand_*) bring the lab's own hand plans; the hook only observes them.

Nothing here limits, clamps or rate-limits the robot or the simulation (the operator's rule).
"""
from __future__ import annotations

import json
import logging
import math
import re
import time
from pathlib import Path

log = logging.getLogger("jh.msrec")

EXECUTOR_HZ = 30
HAND_PATH = "/World/Chaos/hand"
PARK = (0.0, 0.0, -30.0)
QPARK = (0.0, 0.0, 0.0, 1.0)
CAMS = ("top", "wrist_l", "wrist_r")
REGION = {"air": "gripper", "dish": "source", "boat": "target", "boat_rim": "target", "bench": "bench",
          "floor": "unseen"}
STEP_WORDS = (("look", ("look", "scan", "find", "locat", "search", "check", "verif", "inspect")),
              ("reach", ("reach", "approach", "move to", "go to", "over the", "above")),
              ("grasp", ("grasp", "grip", "pick", "close", "grab")),
              ("lift", ("lift", "raise")),
              ("carry", ("carry", "transport", "transfer", "bring", "move the")),
              ("place", ("place", "put", "set", "lower", "insert", "hang", "stack", "slide", "push")),
              ("release", ("release", "open", "let go", "drop")),
              ("retreat", ("retreat", "back off", "clear", "park", "home", "return")))
DEFAULTS = {"frame_every": 10, "vla_every": 2, "px": 256, "vla_px": 96, "jpeg_q": 88, "vla_q": 90,
            "cams": list(CAMS), "hand_min_frac": 0.10, "hand_min_pts": 8}


def make_hook(spec: dict):
    return MsRecorder(spec)


def step_word(caption: str) -> str | None:
    """A coarse step word for the routine's caption (None when nothing matches)."""
    c = (caption or "").lower()
    for word, keys in STEP_WORDS:
        if any(k in c for k in keys):
            return word
    return None


def _np():
    import numpy as np  # noqa: PLC0415 - box side only
    return np


def quat_wxyz_R(q):
    np = _np()
    w, x, y, z = (float(v) for v in q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def R_quat_xyzw(R):
    """Rotation matrix -> quaternion (x, y, z, w), w >= 0."""
    np = _np()
    R = np.asarray(R, float)
    t = float(np.trace(R))
    if t > 0:
        s = math.sqrt(t + 1.0) * 2
        w, x, y, z = 0.25 * s, (R[2, 1] - R[1, 2]) / s, (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s
    else:
        i = int(np.argmax(np.diag(R)))
        if i == 0:
            s = math.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2
            w, x, y, z = (R[2, 1] - R[1, 2]) / s, 0.25 * s, (R[0, 1] + R[1, 0]) / s, (R[0, 2] + R[2, 0]) / s
        elif i == 1:
            s = math.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2
            w, x, y, z = (R[0, 2] - R[2, 0]) / s, (R[0, 1] + R[1, 0]) / s, 0.25 * s, (R[1, 2] + R[2, 1]) / s
        else:
            s = math.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2
            w, x, y, z = (R[1, 0] - R[0, 1]) / s, (R[0, 2] + R[2, 0]) / s, (R[1, 2] + R[2, 1]) / s, 0.25 * s
    q = np.array([x, y, z, w], float)
    q /= np.linalg.norm(q)
    return q if q[3] >= 0 else -q


def hand_quat(fwd, yaw_deg: float = 0.0):
    """The hand's orientation (x, y, z, w) for a palm-down reach: fingers (+x) toward the robot (-fwd, turned by
    yaw_deg about the vertical), back of the hand (+z) up. The forearm then rises toward the person."""
    np = _np()
    f = np.asarray(fwd, float).copy()
    f[2] = 0.0
    f /= max(float(np.linalg.norm(f)), 1e-9)
    a = math.radians(yaw_deg)
    xd = -f
    xd = np.array([xd[0] * math.cos(a) - xd[1] * math.sin(a), xd[0] * math.sin(a) + xd[1] * math.cos(a), 0.0])
    z = np.array([0.0, 0.0, 1.0])
    y = np.cross(z, xd)
    return R_quat_xyzw(np.stack([xd, y, z], axis=1))


def plan_visit(anchor, fwd, lat, rng, tcps=(), clear_m: float = 0.15) -> dict | None:
    """One reach-in: waypoint rows [dt, x, y, z, qx, qy, qz, qw, teleport] (relative times) from PARK to an entry pose
    on the person's side, in to a hover point above `anchor`, a short hold (with a 2 cm drift), out, back to PARK.
    `fwd`: the bench's forward unit vector (robot -> person), `lat`: robot-left; `rng`: numpy Generator. None when no
    hover point is `clear_m` from every TCP."""
    np = _np()
    f = np.asarray(fwd, float)
    f[2] = 0.0
    f /= max(float(np.linalg.norm(f)), 1e-9)
    l = np.asarray(lat, float)
    a = np.asarray(anchor, float)
    up = float(rng.uniform(0.08, 0.18))
    side = float(rng.uniform(-0.08, 0.08))
    out = float(rng.uniform(0.02, 0.10))
    hover = None
    for extra in (0.0, 0.05, 0.10, 0.15, 0.20):
        h = a + f * (out + extra) + l * side + np.array([0.0, 0.0, up])
        if all(float(np.linalg.norm(h - np.asarray(t, float))) >= clear_m for t in tcps):
            hover = h
            break
    if hover is None:
        return None
    q = hand_quat(f, float(rng.uniform(-30.0, 30.0)))
    entry = hover + f * 0.32 + np.array([0.0, 0.0, 0.20])
    drift = hover + l * float(rng.uniform(-0.02, 0.02)) + f * float(rng.uniform(-0.02, 0.02))
    v = 0.45
    t_in = max(0.6, 1.875 * float(np.linalg.norm(hover - entry)) / v)
    hold = float(rng.uniform(1.5, 3.5))
    rows = [[0.0, *PARK, *QPARK, 0.0], [0.05, *entry, *q, 1.0]]
    t = 0.05 + t_in
    rows.append([t, *hover, *q, 0.0])
    t += hold
    rows.append([t, *drift, *q, 0.0])
    t += t_in
    rows.append([t, *entry, *q, 0.0])
    t += 0.05
    rows.append([t, *PARK, *QPARK, 1.0])
    return {"rows": [[round(float(x), 5) for x in r] for r in rows], "t_end": round(t, 3), "hover": hover.round(4).tolist(),
            "hold_s": round(hold, 3), "up_m": round(up, 3)}


def visible_frac(points_world, cam_pose_T, K, width: int, height: int, depth=None, tol: float = 0.02) -> tuple[int, float]:
    """(n visible, fraction) of 3D points (world frame, N x 3) in a pinhole camera (pose = camera optical frame in the
    world, ROS optical: +z forward); with `depth` (H x W metres to the image plane) a point counts only when it is not
    behind the depth surface by more than `tol`."""
    np = _np()
    P = np.asarray(points_world, float)
    if P.size == 0:
        return 0, 0.0
    T = np.asarray(cam_pose_T, float)
    Rc, tc = T[:3, :3], T[:3, 3]
    pc = (P - tc) @ Rc          # world -> camera: R^T (p - t)
    z = pc[:, 2]
    ok = z > 0.02
    u = K[0, 0] * pc[:, 0] / np.where(ok, z, 1) + K[0, 2]
    v = K[1, 1] * pc[:, 1] / np.where(ok, z, 1) + K[1, 2]
    ok &= (u >= 0) & (u < width) & (v >= 0) & (v < height)
    if depth is not None and ok.any():
        d = np.asarray(depth, float)
        ui = np.clip(u[ok].astype(int), 0, d.shape[1] - 1)
        vi = np.clip(v[ok].astype(int), 0, d.shape[0] - 1)
        dz = d[vi, ui]
        vis = np.zeros_like(ok)
        vis[np.where(ok)[0]] = ~np.isfinite(dz) | (z[ok] <= dz + tol)
        ok = vis
    n = int(ok.sum())
    return n, n / float(len(P))


def hand_label(n_vis: int, frac: float, min_frac: float, min_pts: int) -> str | None:
    """yes: at least min_pts points and min_frac of the hand + forearm visible; no: nothing visible; else no label."""
    if n_vis >= min_pts and frac >= min_frac:
        return "yes"
    if n_vis == 0:
        return "no"
    return None


def kit_regions(meta: dict, item: str, condition: str | None = None) -> dict:
    """The kit task's regions for the item under `condition`: target = its gt_cfg in_region checks (stage frame),
    upright = its upright check's max tilt (or None). A check limited to other conditions is left out (tasks.kit.gt)."""
    checks = [c for c in (meta.get("gt_cfg") or {}).get("checks") or []
              if not c.get("conditions") or condition is None or condition in c["conditions"]]
    tg = [c for c in checks if c.get("kind") == "in_region" and c.get("object") == item]
    up = [c for c in checks if c.get("kind") == "upright" and c.get("object") == item]
    return {"target": [c["region"] for c in tg], "upright_deg": float(up[0].get("max_tilt_deg", 20)) if up else None}


def hero_item(meta: dict) -> str | None:
    t = ((meta.get("routine_cfg") or {}).get("target") or {}).get("name")
    if t:
        return t
    for c in (meta.get("gt_cfg") or {}).get("checks") or []:
        if c.get("kind") == "in_region" and c.get("object"):
            return c["object"]
    return None


def in_region(p, reg: dict, frame_T=None, pad: float = 0.0) -> bool:
    np = _np()
    c = np.asarray(reg["center"], float)
    half = np.asarray(reg["half"], float) + pad
    yaw = math.radians(float(reg.get("yaw_deg") or 0.0))
    Rz = np.array([[math.cos(yaw), -math.sin(yaw), 0], [math.sin(yaw), math.cos(yaw), 0], [0, 0, 1.0]])
    if frame_T is not None:
        R = frame_T[:3, :3] @ Rz
        o = frame_T[:3, :3] @ c + frame_T[:3, 3]
    else:
        R, o = Rz, c
    loc = R.T @ (np.asarray(p, float) - o)
    return bool(np.all(np.abs(loc) <= half))


def kit_where(p, start, lifted_m: float, near_tcp_m: float, regions: dict, frame_T: dict, in_view: bool | None,
              v_mm_s: float | None) -> tuple[str, str | None]:
    """(where, placed) of a kit item from its stage pose. gripper: lifted >= 2 cm above where it started and within
    8 cm of a TCP; target: inside a target region (3 cm pad); source: within 3 cm of its start, not lifted; bench:
    resting anywhere else; unseen: not in the top camera's view, or fell more than 30 cm. placed: yes iff inside every
    target region exactly and still (< 5 mm/s), and not held."""
    np = _np()
    p = np.asarray(p, float)
    held = lifted_m >= 0.02 and near_tcp_m <= 0.08
    regs = regions.get("target") or []
    frames = [frame_T.get(r.get("frame")) if r.get("frame") else None for r in regs]
    inside = bool(regs) and all(in_region(p, r, f) for r, f in zip(regs, frames))
    near_t = bool(regs) and any(in_region(p, r, f, pad=0.03) for r, f in zip(regs, frames))
    placed = None
    if regs and v_mm_s is not None:
        placed = "yes" if inside and not held and v_mm_s < 5.0 else "no"
    if in_view is False or lifted_m < -0.30:
        return "unseen", placed
    if held:
        return "gripper", "no"
    if near_t:
        return "target", placed
    if start is not None and float(np.linalg.norm(p - np.asarray(start, float))) <= 0.03:
        return "source", placed
    return "bench", placed


def tilt_deg(M) -> float:
    """The angle (deg) between a pose's +Z (4x4 or 3x3 rotation) and the stage's vertical."""
    import numpy as np  # noqa: PLC0415
    R = np.asarray(M, float)[:3, :3]
    return math.degrees(math.acos(max(-1.0, min(1.0, float(R[2, 2])))))


# ------------------------------------------------------------------------------------------------------ the hook
class MsRecorder:
    name = "msrec"

    def __init__(self, spec: dict):
        self.spec = spec
        ms = dict(spec.get("ms") or {})
        self.cfg = {**DEFAULTS, **(ms.get("record") or {})}
        self.hand_cfg = ms.get("hand") or None
        self.kind = ms.get("kind") or ("p4a" if spec.get("task") == "P4a" else "kit")
        self.scenario = ms.get("scenario") or ""
        self.condition = (self.scenario.split("/") + ["", ""])[1] or None
        self.seed = int(spec.get("seed") or 0)
        self.cam_key = f"{self.scenario}|{self.seed}"
        self.out = Path(spec.get("out") or ".") / "ms"
        self.bench = self.stask = self.ctx = None
        self.n = 0
        self.k = 0
        self.rows_state: list = []
        self.obs_rows: list = []
        self.vla_imgs = {c: [] for c in self.cfg["cams"]}
        self.labels: list = []
        self.errors: dict = {}
        self.visits: list = []
        self.hand_events: list = []
        self._hand_ok = None
        self._last_item = None
        self._t_wall0 = time.time()
        self._hand_pts = None
        self.S_W = None
        self.meta = ms.get("task_meta") or {}
        self.item = ms.get("item")
        self.track = list(ms.get("track") or [])
        self.start = {}
        self._rng = None

    # ----------------------------------------------------------------------------------------- helpers
    def _err(self, where: str, e) -> None:
        if where not in self.errors:
            log.warning("msrec %s: %r", where, e)
            self.errors[where] = repr(e)[:300]

    def _req(self, op: str, **args):
        from learning.chaos.v2 import req  # noqa: PLC0415
        return req(self.bench, op, **args)

    def _pose_stage(self, name: str):
        """(position (3,), quaternion [qx, qy, qz, qw] (the wire order), speed mm/s or None, the 4x4 pose) of a world
        prop in the stage frame."""
        np = _np()
        ps = self.bench.world[name]
        T = ps.pose.matrix if hasattr(ps.pose, "matrix") else None
        if T is None:
            from openyam_bench.geometry import Pose  # noqa: PLC0415
            T = Pose.from_list(ps.pose.to_list()).matrix
        M = self.S_W @ np.asarray(T, float)
        from openyam_bench.geometry import Pose  # noqa: PLC0415
        q = Pose.from_matrix(M).to_list()   # [x y z qx qy qz qw] (openyam_bench's wire order)
        v = None
        try:
            v = float(np.linalg.norm(np.asarray(ps.linear_velocity, float))) * 1000.0
        except Exception:  # noqa: BLE001
            pass
        return M[:3, 3].copy(), list(q[3:7]), v, M

    # ----------------------------------------------------------------------------------------- hook API
    def on_start(self, ctx, bench, stask):
        np = _np()
        self.ctx, self.bench, self.stask = ctx, bench, stask
        try:
            from openyam_bench.geometry import Pose  # noqa: PLC0415
            self.S_W = Pose.from_list(bench.description.stage_from_world).matrix
        except Exception as e:  # noqa: BLE001
            self._err("stage_from_world", e)
            self.S_W = np.eye(4)
        self._rng = np.random.default_rng([self.seed, 880])
        if self.hand_cfg:
            n = int(self.hand_cfg.get("visits", 2))
            t = float(self._rng.uniform(*self.hand_cfg.get("first_s", (3.0, 10.0))))
            for _ in range(n):
                self.visits.append({"t": round(t, 3), "state": "due", "tries": 0})
                t += float(self._rng.uniform(*self.hand_cfg.get("gap_s", (10.0, 28.0))))
        try:
            from learning.chaos.v2 import ops_hand as H  # noqa: PLC0415
            self._hand_pts = np.asarray(H.sample_points(0.02), float)
        except Exception as e:  # noqa: BLE001
            self._err("hand points", e)

    def before_policy(self, ctx, ex, stask):
        for name in self.track:
            try:
                self.start[name] = self._pose_stage(name)[0]
            except Exception as e:  # noqa: BLE001
                self._err(f"start pose {name}", e)
        return None

    def on_frame(self, ctx, ex, t):
        t0 = getattr(ctx, "t0", None)
        if t0 is None or self.bench is None:
            return None
        tr = float(t) - float(t0)
        self.n += 1
        if self.hand_cfg:
            try:
                self._hand_tick(tr)
            except Exception as e:  # noqa: BLE001 - the hand never stops the episode
                self._err("hand", e)
        if (self.n - 1) % int(self.cfg["vla_every"]) == 0:
            try:
                self.rows_state.append(self._state14())
            except Exception as e:  # noqa: BLE001
                self._err("state", e)
                return None
            if (self.n - 1) % int(self.cfg["frame_every"]) == 0:
                try:
                    self._labelled_frame(ex, tr)
                except Exception as e:  # noqa: BLE001
                    self._err("frame", e)
        return None

    def after_policy(self, ctx, ex, stask):
        try:
            if self.hand_cfg and self._hand_ok:
                self._req("chaos.hand_park")
        except Exception as e:  # noqa: BLE001
            self._err("park", e)
        try:
            return self._write()
        except Exception as e:  # noqa: BLE001
            self._err("write", e)
            return {"error": repr(e)[:300]}

    # ----------------------------------------------------------------------------------------- the person's hand
    def _hand_tick(self, tr: float) -> None:
        due = [v for v in self.visits if v["state"] == "due" and tr >= v["t"]]
        if not due:
            return
        v = due[0]
        if any(x["state"] == "active" and tr < x["t_end"] for x in self.visits):
            v["t"] = tr + 1.0
            return
        for x in self.visits:
            if x["state"] == "active" and tr >= x["t_end"]:
                x["state"] = "done"
        poll = self._req("chaos.hand_poll", bodies=[])
        if self._hand_ok is None:
            self._hand_ok = poll.get("hand") is not None
            if not self._hand_ok:
                self._err("hand body", poll.get("hand_error") or "no hand body in the stage")
        if not self._hand_ok:
            v["state"] = "skipped"
            return
        b = poll.get("bench") or {}
        tcps = [t for k, t in (poll.get("tcp") or {}).items() if k in ("left", "right")]
        anchors = self._anchors()
        if not anchors or "f" not in b:
            v["state"] = "skipped"
            return
        a = anchors[int(self._rng.integers(len(anchors)))]
        plan = plan_visit(a, b["f"], b["l"], self._rng, tcps)
        if plan is None:
            v["tries"] += 1
            if v["tries"] >= 8:
                v["state"] = "skipped"
            else:
                v["t"] = tr + 0.5
            return
        res = self._req("chaos.hand_go", traj=plan["rows"], tag=f"ms{len(self.hand_events)}")
        v.update(state="active", t_start=round(tr, 3), t_end=round(tr + plan["t_end"], 3), hover=plan["hover"],
                 hold_s=plan["hold_s"], up_m=plan["up_m"])
        self.hand_events.append({"t": round(tr, 3), "event": "go", "t_end": plan["t_end"],
                                 "peak_mps": (res or {}).get("peak_mps")})

    def _anchors(self) -> list:
        np = _np()
        out = []
        if self.kind == "p4a":
            for name in ("densetone", "sample_dish"):
                try:
                    out.append(self._pose_stage(name)[0])
                except Exception:  # noqa: BLE001
                    pass
            tr = getattr(self.ctx, "trace", None) or []
            if not out and tr and tr[-1].get("lab"):
                out.append(np.asarray(tr[-1]["lab"], float))
            if len(out) == 2:
                out.append((out[0] + out[1]) / 2)
            return out
        item = None
        if self.item:
            try:
                item = self._pose_stage(self.item)[0]
                out.append(item)
            except Exception:  # noqa: BLE001
                pass
        for r in kit_regions(self.meta, self.item, self.condition).get("target") or []:
            if not r.get("frame"):
                c = np.asarray(r["center"], float)
                out.append(c)
                if item is not None:
                    out.append((item + c) / 2)
                break
        return out

    # ----------------------------------------------------------------------------------------- recording
    def _state14(self) -> list:
        st = self.bench.refresh()
        out = []
        for side in ("left", "right"):
            a = getattr(st, side)
            out.append(float(a.gripper.position))
            out += [float(x) for x in list(a.q)[:6]]
        return out

    def _tcps(self) -> dict:
        np = _np()
        out = {}
        st = self.bench.state
        for side in ("left", "right"):
            try:
                a = getattr(st, side)
                tcp = getattr(a, "tcp", None) or getattr(a, "ee_pose", None)
                pw = np.asarray(tcp.position if hasattr(tcp, "position") else np.asarray(tcp)[:3, 3], float)
                out[side] = (self.S_W @ np.array([*pw, 1.0]))[:3]
            except Exception as e:  # noqa: BLE001
                self._err("tcp", e)
        return out

    def _labelled_frame(self, ex, tr: float) -> None:
        np = _np()
        from PIL import Image  # noqa: PLC0415

        from veil.camera import apply as cam_apply  # noqa: PLC0415
        from veil.core import scrub_text  # noqa: PLC0415

        from floor import vlaio  # noqa: PLC0415

        idx = int(round(tr * EXECUTOR_HZ))
        raws, top = {}, None
        need_depth = self.hand_cfg is not None or self.kind == "p4a"
        for c in self.cfg["cams"]:
            if c not in self.bench.cameras.names:
                continue
            fr = self.bench.cameras[c].read(depth=(c == "top" and need_depth), encoding="raw")
            raws[c] = fr
            if c == "top":
                top = fr
        if any(c not in raws for c in self.cfg["cams"]):
            self._err("cams", f"missing {sorted(set(self.cfg['cams']) - set(raws))}")
            return
        k = self.k
        self.k += 1
        (self.out / "frames").mkdir(parents=True, exist_ok=True)
        names = {}
        for c, fr in raws.items():
            rgb = cam_apply(np.asarray(fr.rgb)[..., :3], c, self.cam_key, idx)
            a = np.asarray(rgb)[..., :3].astype(np.uint8)
            self.vla_imgs[c].append(vlaio.encode_jpeg(vlaio.resize(a, int(self.cfg["vla_px"])), int(self.cfg["vla_q"])))
            im = Image.fromarray(a)
            s = float(self.cfg["px"]) / max(im.size)
            if s < 1:
                im = im.resize((max(1, int(im.size[0] * s)), max(1, int(im.size[1] * s))))
            name = f"{k:05d}_{c}.jpg"
            im.save(self.out / "frames" / name, quality=int(self.cfg["jpeg_q"]))
            names[c] = f"frames/{name}"
        self.obs_rows.append(len(self.rows_state) - 1)
        cap = ""
        try:
            cap = (ex.capture.overlay or {}).get("caption", "") if ex.capture is not None else ""
        except Exception:  # noqa: BLE001
            cap = ""
        stage = scrub_text(str(cap or ""))[:240]
        lab = {"k": k, "t": round(tr, 3), "row": len(self.rows_state) - 1, "frames": names, "stage": stage,
               "step": step_word(stage)}
        tcps = self._tcps()
        lab["tcp"] = {s: p.round(4).tolist() for s, p in tcps.items()}
        try:
            st = self.bench.state
            lab["grip"] = {s: round(float(getattr(st, s).gripper.position), 4) for s in ("left", "right")}
        except Exception:  # noqa: BLE001
            pass
        # the person's hand: pose + visibility in the top camera
        try:
            self._hand_label(lab, top)
        except Exception as e:  # noqa: BLE001
            self._err("hand label", e)
        # the item and the props
        try:
            if self.kind == "p4a":
                self._p4a_gt(lab, top)
            else:
                self._kit_gt(lab, top, tcps)
        except Exception as e:  # noqa: BLE001
            self._err("gt", e)
        self.labels.append(lab)

    def _hand_label(self, lab: dict, top) -> None:
        np = _np()
        hand = None
        if self._hand_ok is not False:
            try:
                poll = self._req("chaos.hand_poll", bodies=[])
                hand = poll.get("hand")
                for e in poll.get("events") or []:
                    self.hand_events.append({"t_sim": e.get("t"), **{k: v for k, v in e.items() if k in ("event", "tag")}})
                if self._hand_ok is None:
                    self._hand_ok = hand is not None
            except Exception as e:  # noqa: BLE001
                self._err("hand poll", e)
        if hand is None:
            lab.update(hand="no", hand_vis=0.0, hand_pts=0, hand_pose=None)   # no hand body in this scene at all
            return
        p, q = np.asarray(hand[:3], float), np.asarray(hand[3:7], float)
        lab["hand_pose"] = [round(float(x), 4) for x in hand[:7]]
        if p[2] < -10.0 or self._hand_pts is None or top is None:
            lab.update(hand="no" if p[2] < -10.0 else None, hand_vis=0.0, hand_pts=0)
            return
        x, y, z, w = q
        R = quat_wxyz_R((w, x, y, z))
        pts_stage = self._hand_pts @ R.T + p
        W_S = np.linalg.inv(self.S_W)
        pts_world = pts_stage @ W_S[:3, :3].T + W_S[:3, 3]
        dep = getattr(top, "depth", None)
        T = top.pose.matrix if hasattr(top.pose, "matrix") else None
        if T is None:
            from openyam_bench.geometry import Pose  # noqa: PLC0415
            T = Pose.from_list(top.pose.to_list()).matrix
        K = np.asarray(top.K, float)
        h, wd = np.asarray(top.rgb).shape[:2]
        n, frac = visible_frac(pts_world, np.asarray(T, float), K, wd, h, dep)
        lab.update(hand=hand_label(n, frac, float(self.cfg["hand_min_frac"]), int(self.cfg["hand_min_pts"])),
                   hand_vis=round(frac, 4), hand_pts=n)

    def _in_view(self, p_stage, top) -> bool | None:
        np = _np()
        if top is None:
            return None
        W_S = np.linalg.inv(self.S_W)
        pw = (W_S @ np.array([*p_stage, 1.0]))[:3]
        T = top.pose.matrix if hasattr(top.pose, "matrix") else None
        if T is None:
            from openyam_bench.geometry import Pose  # noqa: PLC0415
            T = Pose.from_list(top.pose.to_list()).matrix
        h, wd = np.asarray(top.rgb).shape[:2]
        n, _ = visible_frac(pw[None], np.asarray(T, float), np.asarray(top.K, float), wd, h, None)
        return n > 0

    def _p4a_gt(self, lab: dict, top) -> None:
        tr = getattr(self.ctx, "trace", None) or []
        if not tr:
            return
        e = tr[-1]
        lab["trace_t"] = e.get("t")
        reg = e.get("region")
        lab["region"] = reg
        if e.get("p") is None:
            lab.update(where="unseen", placed=None)
            return
        if reg not in REGION:
            return
        placed = "no"
        if reg == "boat":
            prev = [x for x in tr if float(e["t"]) - 0.35 <= float(x["t"]) <= float(e["t"]) - 0.05 and x.get("p")]
            if prev:
                np = _np()
                d = float(np.linalg.norm(np.asarray(e["p"], float) - np.asarray(prev[0]["p"], float)))
                dt = max(1e-3, float(e["t"]) - float(prev[0]["t"]))
                placed = "yes" if d * 1000.0 / dt < 5.0 else "no"
            else:
                placed = None
        lab.update(where=REGION[reg], placed=placed, item_p=[round(float(v), 4) for v in (e.get("lab") or e["p"])])

    def _kit_gt(self, lab: dict, top, tcps: dict) -> None:
        np = _np()
        if not self.item:
            return
        objs, frames = {}, {}
        for name in self.track:
            try:
                p, q, v, M = self._pose_stage(name)
                objs[name] = [round(float(x), 4) for x in (*p, *q)]
                frames[name] = M
            except Exception as e:  # noqa: BLE001
                self._err(f"pose {name}", e)
        lab["objects"] = objs
        if self.item not in objs:
            return
        p, q, v, M = self._pose_stage(self.item)
        start = self.start.get(self.item)
        lifted = float(p[2] - start[2]) if start is not None else 0.0
        near = min([float(np.linalg.norm(p - t)) for t in tcps.values()] or [9.0])
        regs = kit_regions(self.meta, self.item, self.condition)
        where, placed = kit_where(p, start, lifted, near, regs, frames, self._in_view(p, top), v)
        lab.update(where=where, placed=placed, item_v_mm_s=None if v is None else round(v, 1))
        if regs.get("upright_deg") is not None:
            tl = tilt_deg(M)
            lab["tilt_deg"] = round(tl, 1)
            lab["upright"] = "yes" if tl <= regs["upright_deg"] else ("no" if tl >= 45.0 else None)

    def _write(self) -> dict:
        np = _np()
        from floor import vlaio  # noqa: PLC0415

        self.out.mkdir(parents=True, exist_ok=True)
        with open(self.out / "labels.jsonl", "w") as f:
            for r in self.labels:
                f.write(json.dumps(r, sort_keys=True) + "\n")
        info = {"frames": len(self.labels), "rows": len(self.rows_state), "obs": len(self.obs_rows),
                "hand_visits": [{k: v for k, v in x.items()} for x in self.visits],
                "hand_events": self.hand_events[-50:], "hand_body": self._hand_ok, "errors": self.errors,
                "wall_s": round(time.time() - self._t_wall0, 1)}
        if len(self.rows_state) >= 2 and self.obs_rows and all(len(v) == len(self.obs_rows) for v in self.vla_imgs.values()):
            st = np.asarray(self.rows_state, dtype=np.float32)
            act = np.vstack([st[1:], st[-1:]])
            meta = {"source": "multiscene", "task": self.spec.get("task"), "scenario": self.scenario, "seed": self.seed,
                    "split": "train", "hz": EXECUTOR_HZ // int(self.cfg["vla_every"]), "px": int(self.cfg["vla_px"]),
                    "rows": int(len(st)), "obs": len(self.obs_rows)}
            vlaio.write_episode(self.out / "episode.npz", meta, st, act, self.vla_imgs, list(self.obs_rows))
            info["episode"] = "ms/episode.npz"
        (self.out / "info.json").write_text(json.dumps(info, indent=1, sort_keys=True, default=str))
        return {k: v for k, v in info.items() if k in ("frames", "rows", "obs", "hand_body", "errors", "wall_s")}
