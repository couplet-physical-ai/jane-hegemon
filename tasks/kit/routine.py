"""The kit's generic scripted routine: pick a boxed item at A, place it at B, on lab_autonomy's primitives.

Built on robots/lab_autonomy (physical-ai-lab, the pinned lab tree): Transfer's robot models, collision map (the
episode stage's static setting, rasterized from USD), RRT planner, straight-line moves, capacity checks, park and the
Executor; perception's deprojection and plane fit. Only the object model changes: a cuboid item (an item-master size,
as a warehouse system knows it) instead of a sphere. Ground truth is never read here (tasks/kit/gt.py scores).

    task.json "routine": "tasks.kit.routine:PickPlace" (or a task's subclass), "routine_cfg": {
      "target": {"name", "size": [x, y, z] m (as it stands), "mass", "mu"},     # the item master record
      "pick":  {"center": [x, y], "half": [hx, hy], "surface_z"},                # taught regions, stage frame
      "place": {"center": [x, y], "half": [hx, hy], "surface_z", "drop_clear": 0.015},
      "grip_depth": 0.03, "retries": 2, "wide_m": 0.06, "look_height": 0.30}

The routine (the teacher): park; top-camera look at the pick region -> cuboids (connected height-map blobs, top face
PCA); the item = the blob matching the item master; the arm with a reachable grasp + release; open, pre-grasp (8 cm up,
planned round the other items), straight descent, force close (the lab's _GripJob), lift; transport (planned, item
attached to the hand for collision), straight descent into the place region, release, retreat, park; verify with the
top camera (an item-sized blob inside the place region). Its challenge handling, which the mainline withholds:
- look again: the item not seen by the top camera (hidden behind another item, partly outside the taught region) ->
  a wrist-camera look straight down over the pick region, widened by wide_m;
- regrasp: a grasp that missed / an item dropped -> re-perceive, approach from the other side, once more.
`withhold(report)` (the Jev supervisor's mainline, tasks.kit.register) switches both off; a decision after a failed
attempt (`on_decision`) turns the matching one back on for the next attempt: REPLAN_TO_OBSERVED -> look again,
REGRASP -> regrasp. No limits anywhere: nothing clamps a joint, a speed or the workspace.
"""
from __future__ import annotations

import importlib
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy import ndimage

from lab_autonomy import perception as P
from lab_autonomy.capacity import GRIPPER, grip_check
from lab_autonomy.executor import StepResult
from lab_autonomy.transfer import PAD_X, TIP_BELOW_TCP, Scene, Transfer, _pose, _rot_down
from openyam_bench.geometry import Pose

log = logging.getLogger("tasks.kit.routine")


@dataclass
class Cuboid:
    center: np.ndarray        # world xyz of the top face centre
    major: float              # top-face extents (m)
    minor: float
    height: float             # top above the support
    yaw: float                # major axis direction (rad, world)
    cells: int
    region: str = ""
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"c": np.round(self.center, 4).tolist(), "major": round(self.major, 4), "minor": round(self.minor, 4),
                "h": round(self.height, 4), "yaw_deg": round(math.degrees(self.yaw), 1), "cells": self.cells}


def _import(ref: str):
    mod, _, attr = ref.partition(":")
    return getattr(importlib.import_module(mod), attr)


class PickPlace(Transfer):
    HM_RES = 0.004

    def __init__(self, bench, meta: dict, *, stage_path, seed: int = 0, task_dir: Path | None = None):
        rc = meta["routine_cfg"]
        tg = rc["target"]
        size = [float(v) for v in tg["size"]]
        cfg = {"densetone": {"prop": tg["name"], "diameter": min(size[:2]), "mass": float(tg["mass"]), "mu": float(tg.get("mu", 0.5))},
               "stage": str(stage_path), "retries": int(rc.get("retries", 2)), "routine_cfg": rc}
        self.meta, self.rc, self.seed, self.task_dir = meta, rc, int(seed), task_dir
        self.size = np.asarray(size, float)
        self.obstacles: list[Cuboid] = []
        self.held = None
        self.mainline = False
        self.report_fn = None
        self.next_action = None
        self.withheld_fired: list[dict] = []
        self.kit = None
        # the collision map: the static setting AND the props this routine never moves (an arriving tote, stock on a
        # lower shelf) at this shift's poses (the episode stage carries the layout); the item and anything the routine
        # may move (routine_cfg "movable") are perceived instead
        movable = [tg["name"], *rc.get("movable", [])]
        super().__init__(bench, cfg, stage_path=stage_path, env_exclude=tuple(f"/World/Props/{m}" for m in movable),
                         env_region=rc.get("env_region"))
        self.gt_fn = _import(meta["gt"])

    # ------------------------------------------------------------------ hooks (tasks.kit.register)
    def setup(self, kit: dict) -> None:
        self.kit = kit

    def withhold(self, report) -> list[str]:
        """The mainline: the routine's challenge handling withheld (the supervisor's decision may restore it)."""
        self.mainline, self.report_fn = True, report
        return ["kit:look_again", "kit:regrasp"]

    def on_decision(self, act: dict, verdict: dict) -> dict:
        self.next_action = (act or {}).get("action")
        return {"next": self.next_action}

    def _allowed(self, branch: str, reason: str) -> bool:
        """A challenge branch runs in the teacher, or in the mainline when the last decision asked for it; otherwise it
        is reported as withheld and does not run."""
        if not self.mainline:
            return True
        want = {"look_again": ("REPLAN_TO_OBSERVED",), "regrasp": ("REGRASP", "REPLAN_TO_OBSERVED")}[branch]
        if self.next_action in want:
            return True
        self.withheld_fired.append({"id": f"kit:{branch}", "reason": reason})
        if self.report_fn is not None:
            try:
                self.report_fn(f"kit:{branch}", reason)
            except Exception:  # noqa: BLE001
                pass
        return False

    # ------------------------------------------------------------------ frames
    def to_world(self, xyz) -> np.ndarray:
        return (self.world_T_stage @ np.array([float(xyz[0]), float(xyz[1]), float(xyz[2]), 1.0]))[:3]

    def region(self, key: str, widen: float = 0.0) -> dict:
        r = self.rc[key]
        c = self.to_world([r["center"][0], r["center"][1], r["surface_z"]])
        return {"c": c[:2], "half": np.asarray(r["half"], float) + widen, "z": float(c[2]), "key": key}

    # ------------------------------------------------------------------ perception
    def cuboids(self, fr, reg: dict, cam: str) -> list[Cuboid]:
        pts, _ = P.deproject(fr)
        c, h, z0 = reg["c"], reg["half"], reg["z"]
        m = (np.abs(pts[:, 0] - c[0]) < h[0]) & (np.abs(pts[:, 1] - c[1]) < h[1]) & (pts[:, 2] > z0 - 0.03) & (pts[:, 2] < z0 + 0.45)
        sp = pts[m]
        if len(sp) < 50:
            return []
        sup = sp[np.abs(sp[:, 2] - z0) < 0.012]
        pl = P.fit_plane(sup, rng=np.random.default_rng(int(self.ex.t * 1000) % 2**31 if self.ex else 0)) if len(sup) >= 80 else None
        zs = float(pl.z_at) if pl is not None and abs(pl.z_at - z0) < 0.012 else z0
        above = sp[sp[:, 2] > zs + 0.008]
        if len(above) < 20:
            return []
        lo = c - h
        n = np.ceil(2 * h / self.HM_RES).astype(int) + 1
        k = np.floor((above[:, :2] - lo) / self.HM_RES).astype(int)
        ok = (k[:, 0] >= 0) & (k[:, 1] >= 0) & (k[:, 0] < n[0]) & (k[:, 1] < n[1])
        k, zz = k[ok], above[ok, 2]
        hm = np.full(n, -np.inf)
        np.maximum.at(hm, (k[:, 0], k[:, 1]), zz)
        occ = np.isfinite(hm)
        # split at height steps: a cell whose 3x3 neighbourhood spans more than 2 cm (an item's edge, a vertical face
        # seen obliquely, the gap between a tall item and a low one behind it) is not part of any top
        hz = np.where(occ, hm, np.nan)
        big = ndimage.maximum_filter(np.where(occ, hm, -np.inf), size=3, mode="constant", cval=-np.inf)
        small = -ndimage.maximum_filter(np.where(occ, -hm, -np.inf), size=3, mode="constant", cval=-np.inf)
        edge = occ & ((big - small) > 0.02)
        del hz
        lab, nl = ndimage.label(occ & ~edge, structure=np.ones((3, 3)))
        out = []
        for i in range(1, nl + 1):
            cells = np.argwhere(lab == i)
            if len(cells) < 12:
                continue
            hz = hm[cells[:, 0], cells[:, 1]]
            top = float(np.percentile(hz, 95))
            tf = cells[hz > top - 0.012]
            if len(tf) < 12:
                continue
            xy = lo + (tf + 0.5) * self.HM_RES
            mu = xy.mean(axis=0)
            cov = np.cov((xy - mu).T) if len(xy) > 2 else np.eye(2)
            w, v = np.linalg.eigh(cov)
            ax = v[:, 1]
            yaw = math.atan2(ax[1], ax[0])
            R = np.array([[math.cos(yaw), -math.sin(yaw)], [math.sin(yaw), math.cos(yaw)]])
            loc = (xy - mu) @ R
            mn, mx = loc.min(axis=0) - self.HM_RES / 2, loc.max(axis=0) + self.HM_RES / 2
            mid = (mn + mx) / 2
            cen = mu + R @ mid
            ext = mx - mn
            out.append(Cuboid(np.array([cen[0], cen[1], top]), float(ext[0]), float(ext[1]), float(top - zs), yaw, int(len(cells)),
                              region=reg["key"], extra={"camera": cam, "support_z": zs}))
        self.note("perceive_cuboids", camera=cam, region=reg["key"], support_z=round(zs, 4), cuboids=[o.as_dict() for o in out])
        return out

    def match(self, c: Cuboid) -> float:
        """How far a perceived cuboid is from the item master (m; inf = not the item). The item may stand on any face."""
        best = math.inf
        s = self.size
        for hk in range(3):
            hgt = s[hk]
            rest = sorted([s[j] for j in range(3) if j != hk], reverse=True)
            if abs(c.height - hgt) > 0.018:
                continue
            # extents no larger than the item's (+ 2 cm: an oblique view adds a face edge), and the top face seen well
            # enough to grasp on: at least 70 % of each extent (a sliver behind another item is only "partly seen")
            if c.major > rest[0] + 0.02 or c.minor > rest[1] + 0.02:
                continue
            if c.major * c.minor < 0.75 * rest[0] * rest[1] or c.minor < 0.6 * rest[1]:
                c.extra["partial"] = True
                continue
            d = abs(c.height - hgt) + 0.5 * (abs(c.major - rest[0]) + abs(c.minor - rest[1]))
            best = min(best, d)
        return best

    def look(self, key: str, *, widen: float = 0.0) -> tuple[list[Cuboid], Cuboid | None]:
        fr = self.read_fresh("top")
        cs = self.cuboids(fr, self.region(key, widen), "top")
        return cs, self.pick_item(cs)

    def pick_item(self, cs: list[Cuboid]) -> Cuboid | None:
        sc = [(self.match(c), c) for c in cs]
        sc = [x for x in sc if math.isfinite(x[0])]
        if not sc:
            return None
        sc.sort(key=lambda x: x[0])
        return sc[0][1]

    def partial(self, cs: list[Cuboid]) -> Cuboid | None:
        """A blob at the item's height whose top face is only partly seen (behind another item, at a region edge)."""
        ps = [c for c in cs if c.extra.get("partial")]
        return max(ps, key=lambda c: c.cells) if ps else None

    def look_behind(self, cs: list[Cuboid], wide: float) -> tuple[list[Cuboid], Cuboid | None]:
        """Look again with a wrist camera from straight above: first where a partly seen item is, then behind each item
        taller than the item (the side away from the pole camera), then over the pick region."""
        cam = np.asarray(self.desc.cameras["top"].mount_pose[:2], float)
        targets = []
        pt = self.partial(cs)
        if pt is not None:
            targets.append(pt.center[:2])
        for c in sorted(self.items_only(cs), key=lambda c: -c.height):
            if c.height > float(self.size.min()) + 0.03:
                d = c.center[:2] - cam
                targets.append(c.center[:2] + 0.09 * d / max(1e-6, float(np.linalg.norm(d))))
        reg = self.region("pick", wide)
        targets.append(reg["c"])
        for t in targets[:3]:
            cs2, it = self.wrist_look("pick", wide, np.asarray(t, float))
            if it is not None:
                return cs2, it
        return [], None

    def wrist_look(self, key: str, widen: float, near: np.ndarray | None = None) -> tuple[list[Cuboid], Cuboid | None]:
        reg = self.region(key, widen)
        target = np.array([reg["c"][0], reg["c"][1], reg["z"]]) if near is None else np.array([near[0], near[1], reg["z"]])
        height = float(self.rc.get("look_height", 0.30))
        sides = sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - target[1]))
        for side in sides:
            q0 = getattr(self.bench.refresh(), side).q
            poses = [self.tcp_for_cam_look(target, height, yaw) for yaw in np.radians([180, 150, 210, 120, 240, 90, 270, 0])]
            q, _ = self.ik_any(side, poses, q0, **self._ck(side))
            if q is None:
                continue
            self.caption("look again: wrist camera over the pick spot", cam=f"wrist_{side[0]}")
            r = self.plan_and_go(side, q, label="look again")
            if not r.ok:
                continue
            self.ex.settle(0.2)
            fr = self.read_fresh(f"wrist_{side[0]}")
            cs = self.cuboids(fr, reg, f"wrist_{side[0]}")
            self.park()
            return cs, self.pick_item(cs)
        self.note("look_unreachable", region=key)
        return [], None

    # ------------------------------------------------------------------ collision context
    def _spheres(self, c: Cuboid, pad: float = 0.004):
        """Cuboid as spheres (world): radius half its minor top extent, along its major axis and its height."""
        r = max(0.012, min(c.minor, c.major) / 2) + pad
        ax = np.array([math.cos(c.yaw), math.sin(c.yaw), 0.0])
        if c.minor > c.major:
            ax = np.array([-ax[1], ax[0], 0.0])
        L = max(c.major, c.minor)
        ns = max(1, int(math.ceil(L / r)))
        nz = max(1, int(math.ceil(c.height / r)))
        cs = []
        for i in range(ns):
            xy = c.center[:2] + ax[:2] * ((i + 0.5) / ns - 0.5) * L
            for j in range(nz):
                cs.append([xy[0], xy[1], c.center[2] - (j + 0.5) * c.height / nz])
        return np.asarray(cs, float), np.full(len(cs), r)

    def _ck(self, side: str, *, holding: bool = False, avoid_balls: bool = True, finger_q: float | None = None) -> dict:
        kw = {"other_spheres": self._other_spheres(side)}
        if holding and self.held is not None:
            kw["attached"] = self.held
        if avoid_balls and self.obstacles:
            C, R = zip(*[self._spheres(o) for o in self.obstacles])
            kw["dynamic"] = (np.concatenate(C), np.concatenate(R))
        if finger_q is not None:
            kw["finger_q"] = finger_q
        return kw

    def _attach(self, it: Cuboid, g: float) -> None:
        """The held item in the TCP frame (x ahead, y across the fingers, z down): spheres through its volume."""
        h = it.height
        r = max(0.012, it.minor / 2)
        zc = TIP_BELOW_TCP + h / 2 - g
        L = it.major
        ns = max(1, int(math.ceil(L / r)))
        nz = max(1, int(math.ceil(h / r)))
        C = [[PAD_X + ((i + 0.5) / ns - 0.5) * L, 0.0, zc + ((j + 0.5) / nz - 0.5) * h] for i in range(ns) for j in range(nz)]
        self.held = (np.asarray(C, float), np.full(len(C), r))
        self.r = r

    # ------------------------------------------------------------------ grasp / release geometry
    def grip_depth(self, it: Cuboid) -> float:
        return float(min(self.rc.get("grip_depth", 0.03), 0.6 * it.height))

    def grasp_poses(self, it: Cuboid, flip: bool = False) -> list[tuple[Pose, float]]:
        """Top-down grasps: fingers closing across the minor top extent, the item PAD_X ahead of the TCP."""
        yaw0 = it.yaw if it.major >= it.minor else it.yaw + math.pi / 2
        g = self.grip_depth(it)
        out = []
        for dy in ((math.pi, 0.0) if flip else (0.0, math.pi)):
            for tw in (0.0, math.radians(8), -math.radians(8)):
                y = yaw0 + dy + tw
                R = _rot_down(y)
                p = np.array([it.center[0], it.center[1], it.center[2] - g + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
                out.append((_pose(R, p), y))
        return out

    def open_q(self, it: Cuboid) -> float:
        return float(min(GRIPPER.max_opening_per_finger, min(it.minor, it.major) / 2 + 0.012))

    def release_poses(self, it: Cuboid, key: str = "place") -> list[tuple[Pose, float]]:
        reg = self.region(key)
        clear = float(self.rc[key].get("drop_clear", 0.015))
        g = self.grip_depth(it)
        z_tips = reg["z"] + clear + it.height - g
        spots = [reg["c"]] + [reg["c"] + np.array(d) for d in ((0.03, 0.0), (-0.03, 0.0))]
        out = []
        for s in spots:
            for yd in range(0, 360, 45):
                y = math.radians(yd)
                R = _rot_down(y)
                p = np.array([s[0], s[1], z_tips + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
                out.append((_pose(R, p), y))
        return out

    def plan_grasp(self, side: str, it: Cuboid, flip: bool = False):
        q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
        oq = self.open_q(it)
        ck = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
        ck.pop("dynamic", None)
        for pose, yaw in self.grasp_poses(it, flip):
            q = self.planners[side].ik(pose, q0, collision_kwargs=ck)
            if q is None:
                continue
            for dz in (0.08, 0.05):
                pre = pose.translated(dz=dz)
                for sd in (q, self.home):
                    qp = self.planners[side].ik(pre, sd, collision_kwargs=self._ck(side, finger_q=oq), restarts=4)
                    if qp is not None:
                        return pose, q, pre, qp, yaw
        return None

    def plan_release(self, side: str, it: Cuboid, q_from, key: str = "place"):
        ck = {**self._ck(side, holding=True), "ignore_env": "fingers"}
        seeds = [np.asarray(q_from, float), np.asarray(self.home, float)]
        for pose, yaw in self.release_poses(it, key):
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
                        return pose, q, pre, qp, yaw
        return None

    def choose_arm(self, it: Cuboid, flip: bool = False, key: str = "place"):
        sides = sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - it.center[1]))
        for side in sides:
            gp = self.plan_grasp(side, it, flip)
            if gp is None:
                continue
            g = self.grip_depth(it)
            self._attach(it, g)
            rp = self.plan_release(side, it, gp[1], key)
            self.held = None
            if rp is not None:
                return side, gp
            self.note("release_unreachable", side=side)
        return None, None

    MAX_ITEM_H = 0.35

    def items_only(self, cs: list[Cuboid]) -> list[Cuboid]:
        """Perceived blobs that can be items (the shelf posts, uprights and walls are in the collision map already)."""
        return [c for c in cs if c.height <= self.MAX_ITEM_H and c.major <= 0.40]

    # ------------------------------------------------------------------ clearing the way
    def blockers(self, xy, cs: list[Cuboid], min_h: float) -> list[Cuboid]:
        """Taller items standing between the bench and ``xy`` (robot side, within 15 cm in front and 7 cm aside)."""
        out = []
        for c in cs:
            d = np.asarray(xy[:2], float) - c.center[:2]
            if c.height >= min_h and 0.0 < d[0] < 0.15 and abs(d[1]) < 0.07 and c.height <= self.MAX_ITEM_H:
                out.append(c)
        return sorted(out, key=lambda c: -c.center[0])

    def plan_push(self, b: Cuboid, away_from_y: float):
        """A sideways push of ``b`` along the support: closed fingers beside it, low (below the height where it would
        tip: half its width / friction), then a straight slide. Returns (side, pose, d) or None."""
        d = np.array([0.0, 1.0 if b.center[1] >= away_from_y else -1.0, 0.0])
        half_y = 0.5 * (abs(b.major * math.sin(b.yaw)) + abs(b.minor * math.cos(b.yaw)))
        zs = b.center[2] - b.height
        sides = sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - (b.center[1] - d[1] * 0.1)))
        for side in sides:
            q0 = np.asarray(self.home, float)
            for h_push in (0.035, 0.06):
                for clear in (0.045, 0.06):
                    start = np.array([b.center[0], b.center[1] - d[1] * (half_y + clear), zs + h_push + TIP_BELOW_TCP])
                    for yawd in (90.0, -90.0, 0.0, 180.0):
                        pose = _pose(_rot_down(math.radians(yawd)), start)
                        ck = {**self._ck(side, finger_q=0.0), "ignore_env": "fingers"}
                        qc = self.planners[side].ik(pose, q0, collision_kwargs=ck, restarts=3)
                        if qc is None:
                            continue
                        end = pose.translated(dy=float(d[1]) * 0.14)
                        qe = self.planners[side].ik(end, qc, collision_kwargs=ck, restarts=3)
                        if qe is None:
                            continue
                        return side, pose, d
        return None

    def push_aside(self, b: Cuboid, away_from_y: float, dist: float = 0.14) -> StepResult:
        """Slide a blocking item sideways along the support, the way a picker clears the front of a shelf."""
        saved = self.obstacles
        self.obstacles = [o for o in saved if np.linalg.norm(o.center[:2] - b.center[:2]) > 0.06]
        try:
            pp = self.plan_push(b, away_from_y)
            if pp is None:
                return StepResult(False, "the front item cannot be slid aside (no reachable push)")
            side, pose, d = pp
            self.note("push_aside", side=side, item=b.as_dict(), dir_y=float(d[1]), dist=dist)
            self.caption("clear the front: slide the front item aside", cam=f"wrist_{side[0]}")
            self.ex.gripper(side, 0.0, max_time=0.6)
            pre = pose.translated(dz=0.10)
            qp = None
            for dz in (0.10, 0.07, 0.05):
                qp = self.planners[side].ik(pose.translated(dz=dz), self.home, collision_kwargs=self._ck(side, finger_q=0.0), restarts=3)
                if qp is not None:
                    pre = pose.translated(dz=dz)
                    break
            if qp is None:
                return StepResult(False, "the front item cannot be slid aside (no approach from above)")
            r = self.plan_and_go(side, qp, label="pre-push", ck=self._ck(side, finger_q=0.0))
            if not r.ok:
                return r
            ck_l = {**self._ck(side, finger_q=0.0), "ignore_env": "fingers"}
            ck_l.pop("dynamic", None)
            r = self.linear(side, pose, label="down beside the item", ck=ck_l)
            if r.ok:
                r = self.linear(side, pose.translated(dy=float(d[1]) * dist), label="push", ck=ck_l)
            up = self.models[side].tcp_pose(np.asarray(getattr(self.bench.refresh(), side).q, float)).translated(dz=0.08)
            self.linear(side, up, label="up from the push", ck=ck_l)
            self.park()
            return r if r.ok else StepResult(False, f"push failed: {r.reason}")
        finally:
            self.obstacles = saved

    def move_aside(self, b: Cuboid) -> StepResult:
        """Pick a blocking item and set it down in the task's `aside` region (same shelf, out of the way)."""
        if "aside" not in self.rc:
            return StepResult(False, "nowhere to set the front item down")
        saved = self.obstacles
        self.obstacles = [o for o in saved if np.linalg.norm(o.center[:2] - b.center[:2]) > 0.06]
        try:
            side, gp = self.choose_arm(b, key="aside")
            if side is None:
                return StepResult(False, "the front item cannot be moved aside (no grasp and release)")
            self.note("move_aside", side=side, item=b.as_dict())
            r = self.pick_item_step(side, b, gp)
            if not r.ok:
                self.park()
                return r
            r = self.place_item_step(side, b, "aside")
            if not r.ok:
                self.ex.gripper(side, self.open_q(b), max_time=0.8)
                self.held = None
            self.park()
            return r
        finally:
            self.obstacles = saved

    # ------------------------------------------------------------------ the steps
    def pick_item_step(self, side: str, it: Cuboid, gp) -> StepResult:
        pose, q, pre, qp, yaw = gp
        oq = self.open_q(it)
        self.caption("grasp: approach", cam=f"wrist_{side[0]}")
        self.ex.gripper(side, oq, max_time=0.8)
        r = self.plan_and_go(side, qp, label="pre-grasp", ck=self._ck(side, finger_q=oq))
        if not r.ok:
            return r
        ck_d = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
        ck_d.pop("dynamic", None)
        r = self.linear(side, pose, label="descend", ck=ck_d)
        if not r.ok:
            return r
        self.ex.settle(0.1)
        half = min(it.minor, it.major) / 2
        self.caption("grasp: close")
        gr = self.ex.gripper(side, max(0.0, half - 0.004), torque=GRIPPER.feedforward_torque, max_time=2.5, speed=0.02)
        pos = float(gr.info.get("position", 0.0))
        gc = grip_check(self.mass, self.mu, torque=abs(float(gr.info.get("effort", GRIPPER.feedforward_torque))))
        self.note("close", side=side, finger=round(pos, 4), expect=round(half, 4), squeeze_N=round(gc["squeeze_N"], 2),
                  required_N=round(gc["required_N"], 2))
        if pos < half - 0.007:
            self.ex.gripper(side, oq, max_time=0.6)
            self.linear(side, pre, label="retreat (missed)", ck=ck_d)
            return StepResult(False, f"grasp missed: fingers closed to {2e3 * pos:.0f} mm (item {2e3 * half:.0f} mm)")
        self._attach(it, self.grip_depth(it))
        ck_l = {**self._ck(side, holding=True), "ignore_env": "fingers"}
        ck_l.pop("dynamic", None)
        self.caption("lift")
        r = self.linear(side, pose.translated(dz=0.10), holding=True, label="lift", ck=ck_l, stroke=True)
        if not r.ok:   # a straight 10 cm can leave the arm's dexterous range: 4 cm straight, then a planned move up
            r = self.linear(side, pose.translated(dz=0.04), holding=True, label="lift (short)", ck=ck_l, stroke=True)
            if r.ok:
                ck_u = self._ck(side, holding=True)
                for dz in (0.10, 0.07):
                    qu = self.planners[side].ik(pose.translated(dz=dz), np.asarray(getattr(self.bench.refresh(), side).q, float),
                                                collision_kwargs=ck_u, restarts=4)
                    if qu is not None:
                        r = self.plan_and_go(side, qu, holding=True, label="lift (planned)", ck=ck_u)
                        break
        g2 = float(getattr(self.bench.refresh(), side).gripper.position)
        if g2 < half - 0.007:
            self.ex.gripper(side, oq, max_time=0.6)
            self.held = None
            return StepResult(False, f"item slipped out on the lift (fingers {2e3 * g2:.0f} mm)")
        if not r.ok:
            return r
        return StepResult(True, "", info={"yaw": yaw, "finger": g2})

    def place_item_step(self, side: str, it: Cuboid, key: str = "place") -> StepResult:
        q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
        rp = self.plan_release(side, it, q0, key)
        if rp is None:
            return StepResult(False, f"no collision-free release pose in the {key} region")
        pose, q, pre, qp, yaw = rp
        self.caption("transport", cam=f"wrist_{side[0]}")
        r = self.plan_and_go(side, qp, holding=True, label="transport")
        if not r.ok:
            return r
        ck_d = {**self._ck(side, holding=True), "ignore_env": "fingers"}
        ck_d.pop("dynamic", None)
        r = self.linear(side, pose, holding=True, label="descend to release", ck=ck_d, stroke=True, contact_tail=0.02)
        if not r.ok:
            return r
        self.ex.settle(0.1)
        self.caption("release")
        oq = self.open_q(it)
        self.ex.gripper(side, oq, max_time=0.8)
        self.ex.settle(0.3)
        self.held = None
        ck_r = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
        ck_r.pop("dynamic", None)
        self.linear(side, pre, label="retreat", ck=ck_r, stroke=True)
        return StepResult(True, "")

    def verify_place(self) -> tuple[bool, Cuboid | None]:
        cs, it = self.look("place")
        return it is not None, it

    def run(self, ex) -> dict:
        self.ex = ex
        self.events = []
        self.scene = Scene()
        self.obstacles, self.held = [], None
        retries = 1 if self.mainline else int(self.cfg.get("retries", 2))
        wide = float(self.rc.get("wide_m", 0.06))
        action, self.next_action = self.next_action, None
        verdict = {"success": False, "reason": "", "attempts": 0}
        self.park()
        flip = action in ("REGRASP",)
        for attempt in range(1, retries + 1):
            verdict["attempts"] = attempt
            cs, it = self.look("pick")
            if it is None:
                pt = self.partial(cs)
                why = ("item only partly seen at the pick spot (something in front of it)" if pt is not None
                       else "item not seen at the pick spot by the pole camera")
                if not self._allowed("look_again", why):
                    verdict["reason"] = why
                    break
                bl = self.blockers(pt.center, cs, pt.height + 0.02) if pt is not None else []
                if bl:   # the item is behind something taller: slide that aside, then look again
                    self.obstacles = self.items_only([c for c in cs if c is not pt])
                    for b in bl[:2]:
                        r = self.push_aside(b, pt.center[1])
                        if not r.ok:
                            verdict["reason"] = r.reason
                            break
                    if verdict["reason"]:
                        break
                    cs, it = self.look("pick")
                if it is None:
                    csw, it = self.look("pick", widen=wide)   # the pole camera over a wider region first
                    if it is not None:
                        cs = csw
                if it is None:
                    cs2, it = self.look_behind(cs, wide)
                    if it is None:
                        verdict["reason"] = "item not found at the pick spot (pole and wrist camera)"
                        break
                    cs = cs2 + [c for c in cs if np.linalg.norm(c.center[:2] - it.center[:2]) > 0.06]
            self.obstacles = self.items_only([c for c in cs if c is not it and np.linalg.norm(c.center[:2] - it.center[:2]) > 0.02])
            self.note("plan_task", attempt=attempt, item=it.as_dict(), others=[o.as_dict() for o in self.obstacles])
            side, gp = self.choose_arm(it, flip)
            if side is None:
                bl = self.blockers(it.center, self.obstacles, it.height + 0.02)
                if bl and self._allowed("look_again", "the item is behind a taller item"):
                    for b in bl[:2]:
                        r = self.push_aside(b, it.center[1])
                        if not r.ok:
                            verdict["reason"] = r.reason
                            break
                    cs, it2 = self.look("pick")
                    it = it2 or it
                    self.obstacles = self.items_only([c for c in cs if c is not it and np.linalg.norm(c.center[:2] - it.center[:2]) > 0.02])
                    side, gp = self.choose_arm(it, flip)
            if side is None:
                verdict["reason"] = verdict["reason"] or "no arm reaches both a grasp and a release"
                if self._allowed("regrasp", verdict["reason"]):
                    flip = not flip
                    side, gp = self.choose_arm(it, flip)
                if side is None:
                    break
            verdict["reason"] = ""
            verdict["arm"] = side
            r = self.pick_item_step(side, it, gp)
            if not r.ok:
                self.note("pick_failed", reason=r.reason)
                verdict["reason"] = r.reason
                self.held = None
                self.park()
                if attempt < retries and self._allowed("regrasp", r.reason):
                    flip = not flip
                    continue
                break
            r = self.place_item_step(side, it)
            if not r.ok:
                self.note("place_failed", reason=r.reason)
                verdict["reason"] = r.reason
                self.ex.gripper(side, self.open_q(it), max_time=0.8)
                self.held = None
                self.park()
                break
            self.park()
            ok, got = self.verify_place()
            self.note("verify", ok=ok, item=None if got is None else got.as_dict())
            if ok:
                verdict = {"success": True, "reason": "", "arm": side, "attempts": attempt}
                break
            verdict["reason"] = "placement not verified (pole camera)"
            if attempt < retries and self._allowed("regrasp", verdict["reason"]):
                continue
            break
        verdict["withheld_fired"] = list(self.withheld_fired)
        return verdict

    # ------------------------------------------------------------------ ground truth (scoring only)
    def score(self) -> dict:
        return self.gt_fn(self.bench, self.meta, self.kit)
