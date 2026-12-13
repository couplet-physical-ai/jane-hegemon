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
- regrasp: a grasp that missed / an item dropped -> re-perceive, approach from the other side, once more;
- reorient (opt-in, routine_cfg "reorient"): the item lies on its side -> grasp it across near its top end and pivot it
  up on its bottom edge (the hand turning with it) until it stands; then the normal pick;
- unstack (opt-in, routine_cfg "unstack"): another item sits on top of the item -> take it off into the `aside` region
  (move_aside) first; then the normal pick;
- reslide (opt-in, routine_cfg "slide": the item is pushed along its support to a `to` region, no grasp): the item
  turned off its line, or stopped moving -> push at its rearmost corner to turn it back, or lift it over what stops it
  when it can be grasped; then the slide goes on.
- reseat (opt-in, routine_cfg "insert": the item is seated in a fitted dock, charger or tray pocket, the `place` region,
  with a tolerance check): the item hangs tilted on the dock's lip, or sits in it turned or off its seat -> lift it out,
  square it to the dock's pose (the release turned by the yaw it was seen at) and seat it again.
`withhold(report)` (the Jev supervisor's mainline, tasks.kit.register) switches them off; a decision after a failed
attempt (`on_decision`) turns the matching one back on for the next attempt: REPLAN_TO_OBSERVED -> look again,
REGRASP or REPLAN_TO_OBSERVED -> regrasp, reorient, reslide, reseat; REPLAN_TO_OBSERVED -> unstack. That restore needs the episode's `kit.restore_branch` (set by
stage/round.py exam_hooks under the exam key `tasks_kit.restore_branch`, lineage 4+): without it the decision is
consumed before the attempt and the branch stays withheld (lineage 3's behaviour, kept byte-for-byte).
No limits anywhere: nothing clamps a joint, a speed or the workspace.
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

from . import slide as SL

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


def _chroma(rgb) -> np.ndarray:
    v = np.asarray(rgb, float)
    return v / max(1e-6, float(v.sum()))


def _import(ref: str):
    mod, _, attr = ref.partition(":")
    return getattr(importlib.import_module(mod), attr)


class PickPlace(Transfer):
    HM_RES = 0.004

    def __init__(self, bench, meta: dict, *, stage_path, seed: int = 0, task_dir: Path | None = None):
        rc = meta["routine_cfg"]
        # one step (target / pick / place) or several in order (routine_cfg "steps": [{target, pick, place, ...}])
        self.steps = list(rc.get("steps") or [{k: rc[k] for k in ("target", "pick", "place", "place_check", "aside", "say")
                                                if k in rc}])
        self.cur = self.steps[0]
        tg = self.cur["target"]
        size = [float(v) for v in tg["size"]]
        cfg = {"densetone": {"prop": tg["name"], "diameter": min(size[:2]), "mass": float(tg["mass"]), "mu": float(tg.get("mu", 0.5))},
               "stage": str(stage_path), "retries": int(rc.get("retries", 2)), "routine_cfg": rc}
        self.meta, self.rc, self.seed, self.task_dir = meta, rc, int(seed), task_dir
        self.HM_RES = float(rc.get("hm_res", self.HM_RES))   # finer for small items (a tube's cap)
        self.spot = None
        self.size = np.asarray(size, float)
        self.obstacles: list[Cuboid] = []
        self.placed: dict = {}
        self.held = None
        self.mainline = False
        self.report_fn = None
        self.next_action = None
        self.withheld_fired: list[dict] = []
        self.kit = None
        # the collision map: the static setting AND the props this routine never moves (an arriving tote, stock on a
        # lower shelf) at this shift's poses (the episode stage carries the layout); the item and anything the routine
        # may move (routine_cfg "movable") are perceived instead
        movable = [*dict.fromkeys(st["target"]["name"] for st in self.steps), *rc.get("movable", [])]
        super().__init__(bench, cfg, stage_path=stage_path, env_exclude=tuple(f"/World/Props/{m}" for m in movable),
                         env_region=rc.get("env_region"))
        self.gt_fn = _import(meta["gt"])

    # ------------------------------------------------------------------ hooks (tasks.kit.register)
    def setup(self, kit: dict) -> None:
        self.kit = kit

    def withhold(self, report) -> list[str]:
        """The mainline: the routine's challenge handling withheld (the supervisor's decision may restore it)."""
        self.mainline, self.report_fn = True, report
        return (["kit:look_again", "kit:regrasp"] + (["kit:reorient"] if self.ro_cfg() is not None else [])
                + (["kit:unstack"] if self.us_cfg() is not None else []) + (["kit:reslide"] if self.any_slide() else [])
                + (["kit:reseat"] if self.in_cfg() is not None else []))

    def on_decision(self, act: dict, verdict: dict) -> dict:
        self.next_action = (act or {}).get("action")
        return {"next": self.next_action}

    def _allowed(self, branch: str, reason: str) -> bool:
        """A challenge branch runs in the teacher, or in the mainline when the last decision asked for it; otherwise it
        is reported as withheld and does not run."""
        if not self.mainline:
            return True
        want = {"look_again": ("REPLAN_TO_OBSERVED",), "regrasp": ("REGRASP", "REPLAN_TO_OBSERVED"),
                "reorient": ("REGRASP", "REPLAN_TO_OBSERVED"), "unstack": ("REPLAN_TO_OBSERVED",),
                "reslide": ("REPLAN_TO_OBSERVED", "REGRASP"), "reseat": ("REPLAN_TO_OBSERVED", "REGRASP")}[branch]
        if self.next_action in want:
            return True
        if (self.kit or {}).get("restore_branch") and getattr(self, "cur_action", None) in want:
            return True   # the decision that started this attempt (run() consumes next_action before the attempt)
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

    def use_step(self, i: int) -> None:
        """Make step i current: its item (size, mass, friction) and its pick / place / aside regions. Each step keeps
        its own chosen place position (`spot`): a later step's done-before look must not read the earlier step's cell."""
        mem = self.__dict__.setdefault("_step_spots", {})
        cur = getattr(self, "cur", None)
        k = next((j for j, s in enumerate(self.steps) if s is cur), None)
        if k is not None:
            mem[k] = getattr(self, "spot", None)
        self.spot = mem.get(i)
        self.cur = self.steps[i]
        tg = self.cur["target"]
        self.size = np.asarray([float(v) for v in tg["size"]], float)
        self.mass, self.mu = float(tg["mass"]), float(tg.get("mu", 0.5))
        self.cfg["densetone"] = {**self.cfg["densetone"], "prop": tg["name"], "mass": self.mass, "mu": self.mu,
                                 "diameter": float(min(self.size[:2]))}

    def region(self, key: str, widen: float = 0.0) -> dict:
        r = self.cur.get(key) or self.rc[key]
        if key in ("place", "place_check") and getattr(self, "spot", None) is not None:   # the chosen position
            r = {**r, "center": list(self.spot)}
        if r.get("on_item"):   # on top of an item an earlier step set down: centred where it was seen
            base = self.placed.get(r["on_item"])
            z = float(self.to_world([0.0, 0.0, r["surface_z"]])[2])
            if base is not None:
                return {"c": np.asarray(base.center[:2], float), "half": np.asarray(r["half"], float) + widen, "z": z,
                        "key": key}
            c = self.to_world([r["center"][0], r["center"][1], r["surface_z"]])
            return {"c": c[:2], "half": np.asarray(r["half"], float) + widen, "z": z, "key": key}
        c = self.to_world([r["center"][0], r["center"][1], r["surface_z"]])
        return {"c": c[:2], "half": np.asarray(r["half"], float) + widen, "z": float(c[2]), "key": key}

    # ------------------------------------------------------------------ perception
    def cuboids(self, fr, reg: dict, cam: str) -> list[Cuboid]:
        pts, rgb = P.deproject(fr)
        c, h, z0 = reg["c"], reg["half"], reg["z"]
        m = (np.abs(pts[:, 0] - c[0]) < h[0]) & (np.abs(pts[:, 1] - c[1]) < h[1]) & (pts[:, 2] > z0 - 0.03) & (pts[:, 2] < z0 + 0.45)
        sp = pts[m]
        srgb = np.asarray(rgb, float)[m] if rgb is not None and len(rgb) == len(pts) else None
        if len(sp) < 50:
            return []
        sup = sp[np.abs(sp[:, 2] - z0) < 0.012]
        pl = P.fit_plane(sup, rng=np.random.default_rng(int(self.ex.t * 1000) % 2**31 if self.ex else 0)) if len(sup) >= 80 else None
        zs = float(pl.z_at) if pl is not None and abs(pl.z_at - z0) < float(self.rc.get("support_tol", 0.012)) else z0
        am = sp[:, 2] > zs + 0.008
        above = sp[am]
        argb = srgb[am] if srgb is not None else None
        if len(above) < 20:
            return []
        lo = c - h
        n = np.ceil(2 * h / self.HM_RES).astype(int) + 1
        k = np.floor((above[:, :2] - lo) / self.HM_RES).astype(int)
        ok = (k[:, 0] >= 0) & (k[:, 1] >= 0) & (k[:, 0] < n[0]) & (k[:, 1] < n[1])
        k, zz = k[ok], above[ok, 2]
        krgb = argb[ok] if argb is not None else None
        kxy = above[ok, :2] if self.wants_top_pts() else None   # the top face's points (reorient's top-end cue)
        kid = k[:, 0] * n[1] + k[:, 1]
        hm = np.full(n, -np.inf)
        np.maximum.at(hm, (k[:, 0], k[:, 1]), zz)
        occ = np.isfinite(hm)
        # split at height steps: a cell whose 3x3 neighbourhood spans more than 2 cm (an item's edge, a vertical face
        # seen obliquely, the gap between a tall item and a low one behind it) is not part of any top
        hz = np.where(occ, hm, np.nan)
        big = ndimage.maximum_filter(np.where(occ, hm, -np.inf), size=3, mode="constant", cval=-np.inf)
        small = -ndimage.maximum_filter(np.where(occ, -hm, -np.inf), size=3, mode="constant", cval=-np.inf)
        edge = occ & ((big - small) > float(self.rc.get("edge_m", 0.02)))
        del hz
        lab, nl = ndimage.label(occ & ~edge, structure=np.ones((3, 3)))
        out = []
        for i in range(1, nl + 1):
            cells = np.argwhere(lab == i)
            if len(cells) < 12:
                continue
            hz = hm[cells[:, 0], cells[:, 1]]
            top = float(np.percentile(hz, 95))
            tf = cells[hz > top - float(self.rc.get("top_band", 0.012))]   # the top face (an oblique view adds side)
            if len(tf) < 12:
                continue
            xy = lo + (tf + 0.5) * self.HM_RES
            mu = xy.mean(axis=0)
            # the yaw of the smallest box around the top face (2 degree steps): a box's edges, robust to the few extra
            # cells an oblique view adds on one side (a principal axis is pulled toward them)
            d = xy - mu
            best = None
            for k in range(45):
                th = math.radians(2 * k)
                ct, st = math.cos(th), math.sin(th)
                u, w2 = d[:, 0] * ct + d[:, 1] * st, -d[:, 0] * st + d[:, 1] * ct
                area = (u.max() - u.min()) * (w2.max() - w2.min())
                if best is None or area < best[0]:
                    best = (area, th, u.max() - u.min(), w2.max() - w2.min())
            yaw = best[1] if best[2] >= best[3] else best[1] + math.pi / 2
            R = np.array([[math.cos(yaw), -math.sin(yaw)], [math.sin(yaw), math.cos(yaw)]])
            loc = (xy - mu) @ R
            mn, mx = loc.min(axis=0) - self.HM_RES / 2, loc.max(axis=0) + self.HM_RES / 2
            mid = (mn + mx) / 2
            cen = mu + R @ mid
            ext = mx - mn
            extra = {"camera": cam, "support_z": zs}
            if krgb is not None:   # the colour of its top face (points on its top cells, within 12 mm of the top)
                sel = np.isin(kid, tf[:, 0] * n[1] + tf[:, 1]) & (zz > top - float(self.rc.get("top_band", 0.012)))
                if sel.any():
                    extra["rgb"] = [round(float(v), 1) for v in krgb[sel].mean(axis=0)]
                if kxy is not None and sel.any():
                    extra["top_pts"] = np.c_[kxy[sel], krgb[sel]]
            out.append(Cuboid(np.array([cen[0], cen[1], top]), float(ext[0]), float(ext[1]), float(top - zs), yaw, int(len(cells)),
                              region=reg["key"], extra=extra))
        self.note("perceive_cuboids", camera=cam, region=reg["key"], support_z=round(zs, 4), cuboids=[o.as_dict() for o in out])
        return out

    def match(self, c: Cuboid) -> float:
        """How far a perceived cuboid is from the item master (m; inf = not the item). The item may stand on any face."""
        best = math.inf
        s = self.size
        faces = self.cur["target"].get("faces", (0, 1, 2))   # which dimension may stand up (a vial: only its height)
        for hk in faces:
            hgt = s[hk]
            rest = sorted([s[j] for j in range(3) if j != hk], reverse=True)
            if abs(c.height - hgt) > max(0.006, min(0.018, 0.2 * hgt)):
                continue
            # extents no larger than the item's (+ 2 cm: an oblique view adds a face edge), and the top face seen well
            # enough to grasp on: at least 70 % of each extent (a sliver behind another item is only "partly seen")
            if c.major > rest[0] + 0.02 or c.minor > rest[1] + 0.02:
                continue
            q = self.HM_RES   # the heightmap's cell: a small top face loses up to a cell on each extent
            if (c.major + q) * (c.minor + q) < 0.75 * rest[0] * rest[1] or c.minor + q < 0.6 * rest[1]:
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
        want = None if getattr(self, "_no_colour", False) else self.cur["target"].get("colour")
        if want:   # items alike but for their colour (caps): each classified by the nearest reference colour, the
            # ones of the order's class kept ("not:<c>" = any other class), the most typical first
            refs = {k: _chroma(v) for k, v in self.rc["colours"].items()}
            gains = self.colour_gains()
            neg = want.startswith("not:")
            cls_want = want[4:] if neg else want
            rows = []
            for _, c in sc:
                v = c.extra.get("rgb")
                if v is None:
                    continue
                ch = _chroma(np.asarray(v, float) * gains)
                d = {k: float(np.linalg.norm(ch - r)) for k, r in refs.items()}
                cls = min(d, key=d.get)
                rows.append((cls, d, c))
            self.note("colour_pick", want=want, gains=[round(float(g), 3) for g in gains],
                      cands=[{"rgb": c.extra.get("rgb"), "c": [round(float(x), 3) for x in c.center[:2]], "class": k,
                              "chroma": [round(float(x), 3) for x in _chroma(np.asarray(c.extra["rgb"], float) * gains)],
                              "d": {a: round(b, 4) for a, b in d.items()}} for k, d, c in rows])
            keep = [(d[cls_want] if not neg else -d[cls_want], c) for k, d, c in rows if (k != cls_want if neg else k == cls_want)]
            if not keep:
                return None
            keep.sort(key=lambda x: x[0])
            return keep[0][1]
        sc.sort(key=lambda x: x[0])
        return sc[0][1]

    def colour_gains(self) -> np.ndarray:
        """Per-channel gains that make the station's grey card neutral (the teacher's colour check, routine_cfg
        grey_card); [1, 1, 1] without a card or in the mainline (withheld: the robot trusts the raw colours)."""
        card = self.rc.get("grey_card")
        if not card:
            return np.ones(3)
        if getattr(self, "_gains", None) is not None:
            return self._gains
        if not self._allowed("look_again", "colours read under the room's light without the grey card check"):
            self._gains = np.ones(3)
            return self._gains
        fr = self.read_fresh("top")
        pts, rgb = P.deproject(fr)
        reg = self.region("grey_card")
        m = (np.abs(pts[:, 0] - reg["c"][0]) < reg["half"][0]) & (np.abs(pts[:, 1] - reg["c"][1]) < reg["half"][1]) & \
            (np.abs(pts[:, 2] - reg["z"]) < 0.01)
        if m.sum() < 20:
            self._gains = np.ones(3)
            return self._gains
        g = np.asarray(rgb, float)[m].mean(axis=0)
        self._gains = g.mean() / np.maximum(g, 1.0)
        self.note("grey_card", rgb=[round(float(v), 1) for v in g], gains=[round(float(v), 3) for v in self._gains])
        return self._gains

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
    GRIP_PRELOAD = 0.006

    def true_width(self, it: Cuboid) -> float:
        """The item's real width across the fingers. The fingers close across the perceived minor axis, which is the
        smaller of the two dimensions lying flat; which face it stands on is read from the perceived height. Sizes:
        the current item's (its allowed faces), else routine_cfg item_sizes (a front item moved aside). The pole
        camera sees a box obliquely, so the perceived extents are 5-15 mm wide: never used when a size is known."""
        cands = [(np.asarray(self.size, float), tuple(self.cur["target"].get("faces", (0, 1, 2))), 0.0)]
        cands += [(np.asarray(sz, float), (0, 1, 2), 0.004) for sz in (self.rc.get("item_sizes") or {}).values()]
        best = None
        for sz, faces, bias in cands:
            for hk in faces:
                err = abs(it.height - sz[hk]) + bias
                if best is None or err < best[0]:
                    best = (err, min(sz[j] for j in range(3) if j != hk))
        if best is None or best[0] > 0.02:
            return min(it.minor, it.major)
        return float(best[1])

    def grip_depth(self, it: Cuboid) -> float:
        return float(min(self.cur.get("grip_depth", self.rc.get("grip_depth", 0.03)), 0.6 * it.height))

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
        clear = float((self.cur.get(key) or self.rc[key]).get("drop_clear", 0.015))
        g = self.grip_depth(it)
        z_tips = reg["z"] + clear + it.height - g
        dx = min(0.03, float(reg["half"][0]))
        spots = [reg["c"]] + [reg["c"] + np.array(d) for d in ((dx, 0.0), (-dx, 0.0))]
        pc = self.cur.get(key) or self.rc[key]
        if pc.get("item_yaw_deg") is not None:   # the item must go down at this yaw (a cutout): the gripper turned by
            # the yaw the item sat at in the fingers (the grasp's twist), both ways round
            off = float(getattr(self, "held_yaw_off", 0.0))
            yaws = [math.radians(float(a)) + off + k * math.pi for a in pc["item_yaw_deg"] for k in (0, 1)]
        else:
            yaws = [math.radians(yd) for yd in range(0, 360, 45)]
        out = []
        for s in spots:
            for y in yaws:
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
        lo = float(self.rc.get("item_min_m", 0.02))   # opt-in: a task with thinner items (a 10 mm tag) lowers it
        return [c for c in cs if c.height <= self.MAX_ITEM_H and c.major <= 0.40 and c.minor >= lo
                and c.cells * self.HM_RES ** 2 >= 0.3 * c.major * c.minor]   # not a sparse ring (a bin's rim)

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

    def move_aside(self, b: Cuboid, key: str = "aside") -> StepResult:
        """Pick a blocking item and set it down in the task's `aside` region (same shelf, out of the way), or in the
        region `key` names."""
        if key not in self.rc and key not in self.cur:
            return StepResult(False, "nowhere to set the front item down")
        saved = self.obstacles
        self.obstacles = [o for o in saved if np.linalg.norm(o.center[:2] - b.center[:2]) > 0.06]
        try:
            side, gp = self.choose_arm(b, key=key)
            if side is None:
                return StepResult(False, "the front item cannot be moved aside (no grasp and release)")
            self.note("move_aside", side=side, item=b.as_dict())
            r = self.pick_item_step(side, b, gp)
            if not r.ok:
                self.park()
                return r
            r = self.place_item_step(side, b, key)
            if not r.ok:
                self.ex.gripper(side, self.open_q(b), max_time=0.8)
                self.held = None
            self.park()
            return r
        finally:
            self.obstacles = saved

    def place_leftover(self) -> Cuboid | None:
        """Anything left in the current step's place before the item goes in (the last unit still in a test nest,
        offcuts in an order tray): the largest item-like blob in `place_check`. Only for a place with `clear` (the
        region to set it in); None otherwise or when the place is empty."""
        if not (self.cur.get("place") or {}).get("clear") or "place_check" not in self.cur:
            return None
        saved, self._no_colour = getattr(self, "_no_colour", False), True
        try:
            cs, _ = self.look("place_check")
        finally:
            self._no_colour = saved
        left = [c for c in self.items_only(cs or []) if c.height > 0.008]
        return max(left, key=lambda c: c.cells) if left else None

    # ------------------------------------------------------------------ an item lying on its side (routine_cfg reorient)
    def wants_top_pts(self) -> bool:
        """Keep each cuboid's top-face points with their colours (extra top_pts): reorient's top-end cue (a subclass may
        ask for them too: insertion's key mark)."""
        return self.ro_cfg() is not None

    def ro_cfg(self) -> dict | None:
        """routine_cfg `reorient` (opt-in): its dict ({} or true = defaults), None when absent, null or false."""
        ro = self.rc.get("reorient")
        if ro is None or ro is False:
            return None
        return ro if isinstance(ro, dict) else {}

    def us_cfg(self) -> dict | None:
        """routine_cfg `unstack` (opt-in): its dict ({} or true = defaults), None when absent, null or false."""
        us = self.rc.get("unstack")
        if us is None or us is False:
            return None
        return us if isinstance(us, dict) else {}

    def stacked(self, cs: list[Cuboid]) -> dict | None:
        """Something stacked on the current item (opt-in, routine_cfg `unstack`): a perceived blob as high as the item's
        standing height plus the height of one of the items that may sit on it (`unstack.items`, default every
        routine_cfg item_sizes entry other than the item; within `tol_m`, 8 mm), whose top face is that item's footprint
        (+2 cm for the oblique view, at least 60 % seen). -> {cuboid (the top item, its known size, its perceived top
        centre and yaw), name} or None."""
        us = self.us_cfg()
        if us is None or not cs:
            return None
        sizes = {n: np.asarray(v, float) for n, v in (self.rc.get("item_sizes") or {}).items()
                 if n != self.cur["target"]["name"] and (not us.get("items") or n in us["items"])}
        tol = float(us.get("tol_m", 0.008))
        hs = [float(self.size[k]) for k in self.cur["target"].get("faces", (0, 1, 2))]
        q = self.HM_RES
        best = None
        for c in cs:
            for name, so in sizes.items():
                big, small = float(max(so[:2])), float(min(so[:2]))
                for h in hs:
                    d = abs(c.height - (h + float(so[2])))
                    if d > tol or c.major > big + 0.02 or c.minor > small + 0.02:
                        continue
                    if (c.major + q) * (c.minor + q) < 0.6 * big * small:
                        continue
                    if best is None or d < best[0]:
                        best = (d, c, name, so)
        if best is None:
            return None
        _, c, name, so = best
        top = Cuboid(np.asarray(c.center, float), float(max(so[:2])), float(min(so[:2])), float(so[2]), c.yaw, c.cells,
                     region=c.region, extra={"stacked": True})
        return {"cuboid": top, "name": name, "seen": c}

    def unstack(self, st: dict, cs: list[Cuboid]) -> StepResult:
        """Take what is stacked on the item off first (the teacher's recovery; withheld in the mainline): the existing
        move_aside into the task's `aside` region (`unstack.aside` names another region key)."""
        top, seen = st["cuboid"], st["seen"]
        self.obstacles = self.items_only([o for o in cs if o is not seen and np.linalg.norm(o.center[:2] - seen.center[:2]) > 0.06])
        self.note("unstack", item=top.as_dict(), name=st["name"])
        self.caption("something is on top of the item: take it off first")
        return self.move_aside(top, key=str((self.us_cfg() or {}).get("aside", "aside")))

    def lying(self, cs: list[Cuboid]) -> dict | None:
        """The current item lying on its side (opt-in, routine_cfg `reorient`): a perceived blob as high as one of the
        item's two other dimensions (within `tol_m`, 8 mm) and clearly not its standing height, whose top face is that
        pair's remaining dimension (the width) x the standing height (the length; longer than the width by >= 2 cm, so
        its direction is clear). `axis` "x" | "y" (optional): the item's axis it was tipped about ("x": it lies on its
        y dimension). -> {cuboid, width, length, axis (world unit vector along the length, toward the top end),
        top (the cue's reading)} or None."""
        ro = self.ro_cfg()
        if ro is None or not cs:
            return None
        s = self.size
        tol = float(ro.get("tol_m", 0.008))
        dims = {"x": (1,), "y": (0,)}.get(ro.get("axis"), (0, 1))
        q = self.HM_RES
        best = None
        for c in cs:
            if abs(c.height - s[2]) <= max(tol, 0.02):   # as high as it stands: not lying
                continue
            for hk in dims:
                if abs(c.height - s[hk]) > tol:
                    continue
                w, L = float(s[1 - hk]), float(s[2])
                if L < w + 0.02:
                    continue
                if c.major > L + 0.02 or c.minor > w + 0.02:
                    continue
                if (c.major + q) * (c.minor + q) < 0.75 * L * w or c.minor + q < 0.6 * w:
                    continue
                d = abs(c.height - s[hk]) + 0.5 * (abs(c.major - L) + abs(c.minor - w))
                if best is None or d < best[0]:
                    best = (d, c, w, L)
        if best is None:
            return None
        _, c, w, L = best
        e = np.array([math.cos(c.yaw), math.sin(c.yaw), 0.0])   # the major axis = the length
        sgn, top = self.top_end(c, e, L, ro)
        return {"cuboid": c, "width": w, "length": L, "axis": sgn * e, "top": top}

    @staticmethod
    def top_end(c: Cuboid, e: np.ndarray, L: float, ro: dict) -> tuple[int, dict]:
        """Which end of a lying item is its top: the end band (outer quarter of the length) whose colour is nearer the
        item master's top colour (`top_rgb`: a cap, a lid, a coloured end), compared as chromaticity so the room's
        light shifts both ends alike. -> (+1 toward e / -1, the reading). No cue or no points: +1, unknown."""
        pts = c.extra.get("top_pts")
        cue = ro.get("top_rgb")
        if cue is None or pts is None or len(pts) < 8:
            return 1, {"known": False}
        t = (pts[:, :2] - c.center[:2]) @ e[:2]
        ends = {1: pts[t > 0.25 * L, 2:5], -1: pts[t < -0.25 * L, 2:5]}
        if min(len(v) for v in ends.values()) < 3:
            return 1, {"known": False}
        ref = _chroma(cue)
        m = {k: v.mean(axis=0) for k, v in ends.items()}
        d = {k: float(np.linalg.norm(_chroma(v) - ref)) for k, v in m.items()}
        sgn = 1 if d[1] <= d[-1] else -1
        return sgn, {"known": True, "d_plus": round(d[1], 4), "d_minus": round(d[-1], 4),
                     "rgb_plus": [round(float(x), 1) for x in m[1]], "rgb_minus": [round(float(x), 1) for x in m[-1]]}

    @staticmethod
    def _about(pose, B: np.ndarray, axis: np.ndarray, th: float):
        """`pose` turned by `th` (rad) about the line through B along the unit vector `axis`."""
        a = np.asarray(axis, float)
        K = np.array([[0.0, -a[2], a[1]], [a[2], 0.0, -a[0]], [-a[1], a[0], 0.0]])
        Rth = np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * (K @ K)
        T = pose.matrix
        return _pose(Rth @ T[:3, :3], B + Rth @ (T[:3, 3] - B))

    def reorient_plan(self, ly: dict):
        """Arm and poses that stand a lying item up by pivoting it on its bottom edge (IK only, offline-checkable).

        The grasp is top-down across the item's width near its top end (`grip_from_top`, default 35 mm from the end),
        with the hand's x along the length (either way round). The stand-up then turns that grasp pose about the bottom
        end's lower edge, which stays on the support, by 90 degrees in `steps` (default 6) straight-line moves. The item
        keeps its pose in the fingers the whole way: the pinch and the support edge fix where it is, so the fingers
        never have to resist a turning slip. At 90 degrees the item stands on its bottom face where its bottom end lay,
        with the hand level and pointing along the item's former top-end direction; the open hand then goes straight up
        off the item's top (or back along its approach). -> dict or None."""
        ro = self.ro_cfg() or {}
        c, w, L, u = ly["cuboid"], ly["width"], ly["length"], np.asarray(ly["axis"], float)
        u = u / max(1e-9, float(np.linalg.norm(u)))
        h = float(c.height)
        zsup = float(c.center[2] - h)
        g = float(min(h / 2 + float(ro.get("grip_below_mid", 0.004)), h - 0.012))
        dtop = float(ro.get("grip_from_top", 0.035))
        oq = float(min(GRIPPER.max_opening_per_finger, w / 2 + 0.012))
        n = int(ro.get("steps", 6))
        B = np.array([c.center[0] - u[0] * L / 2, c.center[1] - u[1] * L / 2, zsup])   # the pivot edge's centre
        axis = np.cross(u, np.array([0.0, 0.0, 1.0]))                                  # turning about it raises the top
        Gxy = np.asarray(c.center[:2], float) + u[:2] * (L / 2 - dtop)
        sides = sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - c.center[1]))
        for side in sides:
            pl = self.planners[side]
            q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
            ckg = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
            ckg.pop("dynamic", None)
            for sgn in (1, -1):
                Rg = _rot_down(math.atan2(sgn * u[1], sgn * u[0]))
                pg = np.array([Gxy[0], Gxy[1], zsup + h - g + TIP_BELOW_TCP]) - Rg[:, 0] * PAD_X
                grasp = _pose(Rg, pg)
                qg = pl.ik(grasp, q0, collision_kwargs=ckg)
                if qg is None:
                    continue
                pre = qp = None
                for dz in (0.08, 0.05):
                    for sd in (qg, self.home):
                        qp = pl.ik(grasp.translated(dz=dz), sd, collision_kwargs=self._ck(side, finger_q=oq), restarts=4)
                        if qp is not None:
                            pre = grasp.translated(dz=dz)
                            break
                    if qp is not None:
                        break
                if qp is None:
                    continue
                arc, q, ok = [], qg, True
                for k in range(1, n + 1):
                    pk = self._about(grasp, B, axis, math.radians(90.0) * k / n)
                    q = pl.ik(pk, q, collision_kwargs=ckg, restarts=4)
                    if q is None:
                        ok = False
                        break
                    arc.append(pk)
                if not ok:
                    continue
                stand = arc[-1]
                appr = stand.matrix[:3, 2]                   # the hand's approach, level now
                # out: straight up (the open fingers slide off the item's top end), else back along the approach
                back = None
                for cand in (stand.translated(dz=dtop + 0.05), _pose(stand.matrix[:3, :3], stand.matrix[:3, 3] - appr * 0.07)):
                    if pl.ik(cand, q, collision_kwargs=ckg, restarts=4) is not None:
                        back = cand
                        break
                if back is None:
                    continue
                return {"side": side, "grasp": grasp, "q_grasp": qg, "pre": pre, "q_pre": qp, "g": g, "open_q": oq,
                        "half": w / 2, "arc": arc, "stand": stand, "back": back, "sgn": sgn,
                        "pivot": [round(float(v), 4) for v in B], "approach": [round(float(v), 3) for v in appr]}
        return None

    def reorient(self, ly: dict, cs: list[Cuboid]) -> StepResult:
        """Stand a tipped item back up (the teacher's recovery; withheld in the mainline): grasp it from above across
        its width near its top end, pivot it up on its bottom edge (the hand turning with it, the bottom end staying on
        the support), open, back the hand out, park. The normal pick then finds it standing."""
        c = ly["cuboid"]
        self.obstacles = self.items_only([o for o in cs if o is not c and np.linalg.norm(o.center[:2] - c.center[:2]) > 0.02])
        p = self.reorient_plan(ly)
        self.note("reorient_plan", item=c.as_dict(), top=ly["top"], width=ly["width"], length=ly["length"],
                  plan=None if p is None else {k: p[k] for k in ("side", "sgn", "g", "pivot", "approach")})
        if p is None:
            return StepResult(False, "the item lying on its side cannot be stood up (no reachable grasp and turn)")
        side, oq = p["side"], p["open_q"]
        self.caption("the item lies on its side: stand it up", cam=f"wrist_{side[0]}")
        self.ex.gripper(side, oq, max_time=0.8)
        r = self.plan_and_go(side, p["q_pre"], label="pre-grasp (lying item)", ck=self._ck(side, finger_q=oq))
        if not r.ok:
            return r
        ck_d = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
        ck_d.pop("dynamic", None)
        r = self.linear(side, p["grasp"], label="descend", ck=ck_d)
        if not r.ok:
            return r
        self.ex.settle(0.1)
        half = p["half"]
        gr = self.ex.gripper(side, max(0.0, half - self.GRIP_PRELOAD), torque=GRIPPER.feedforward_torque, max_time=2.5,
                             speed=0.02)
        pos = float(gr.info.get("position", 0.0))
        self.note("close", side=side, finger=round(pos, 4), expect=round(half, 4), lying=True)
        if pos < half - self.GRIP_PRELOAD - 0.002:
            self.ex.gripper(side, oq, max_time=0.6)
            self.linear(side, p["pre"], label="retreat (missed)", ck=ck_d)
            self.park()
            return StepResult(False, f"grasp missed: fingers closed to {2e3 * pos:.0f} mm (item {2e3 * half:.0f} mm)")
        self.caption("tip it up on its bottom edge")
        for k, pk in enumerate(p["arc"]):
            r = self.linear(side, pk, label=f"stand up {k + 1}/{len(p['arc'])}", ck=ck_d)
            if not r.ok:
                return self._drop_back(side, oq, r.reason)
        self.ex.settle(0.2)
        g2 = float(getattr(self.bench.refresh(), side).gripper.position)
        self.caption("release")
        self.ex.gripper(side, oq, max_time=0.8)
        self.ex.settle(0.3)
        self.held = None
        self.note("stood", side=side, finger_before_release=round(g2, 4))
        self.linear(side, p["back"], label="hand out", ck=ck_d, stroke=True)
        self.linear(side, p["back"].translated(dz=0.04), label="up", ck=ck_d, stroke=True)
        self.park()
        return StepResult(True, "", info={"side": side})

    def _drop_back(self, side: str, oq: float, why: str) -> StepResult:
        """A turn that failed half way: open where the hand is (the item drops back to the support), park."""
        self.ex.gripper(side, oq, max_time=0.8)
        self.held = None
        self.park()
        return StepResult(False, f"could not stand the item up: {why}")

    # ------------------------------------------------------------------ push an item along its support (routine_cfg slide)
    SLIDE_GAP = 0.015       # m between the leading finger face and the item before a push
    SLIDE_BACKOFF = 0.01    # m the hand backs off after a push, before the look
    # the hand's x from the push direction: the fingers' flat front face leads (tasks/kit/slide.py), turned up to 26 deg
    SLIDE_RELS = (0.0, 0.26, -0.26, 0.45, -0.45)
    SLIDE_COOL = (0.75, 0.45, 30.0)   # thermal state that sends the arm to park, the state it waits for, max wait (s)

    def sl_cfg(self) -> dict | None:
        """routine_cfg `slide` (opt-in; a step's own `slide` in a task with `steps`): None when absent or empty."""
        sl = self.cur.get("slide") if "steps" in self.rc else self.rc.get("slide")
        return sl if isinstance(sl, dict) and sl else None

    def any_slide(self) -> bool:
        return bool(self.rc.get("slide")) or any(isinstance(st, dict) and st.get("slide") for st in self.rc.get("steps") or [])

    def _stage_yaw(self) -> float:
        T = self.world_T_stage
        return math.atan2(float(T[1, 0]), float(T[0, 0]))

    def slide_to(self) -> dict:
        """The slide's `to` region in world: centre, half sizes, support z, the region's yaw (rad; its half sizes are along
        it), the item's required yaw (`yaw_deg`: its major axis, rad; None = keep the yaw it had when the slide began) and
        a fixed push direction (`dir_deg`, rad; None = toward the centre)."""
        sl = self.sl_cfg()
        to = sl["to"]
        z = float(to.get("surface_z", (self.cur.get("pick") or self.rc["pick"])["surface_z"]))
        c = self.to_world([to["center"][0], to["center"][1], z])
        sy = self._stage_yaw()
        ry = math.radians(float(to.get("box_yaw_deg", to.get("yaw_deg") or 0.0))) + sy
        want = None if to.get("yaw_deg") is None else math.radians(float(to["yaw_deg"])) + sy
        d = None if sl.get("dir_deg") is None else math.degrees(math.radians(float(sl["dir_deg"])) + sy)
        return {"c": (float(c[0]), float(c[1])), "half": [float(v) for v in to["half"]], "z": float(c[2]), "box_yaw": ry,
                "yaw": want, "dir_deg": d}

    def slide_region(self) -> dict:
        """Where the pole camera looks during a slide: the pick region and the `to` region with the item in it (+3 cm)."""
        p, to = self.region("pick"), self.slide_to()
        r = math.hypot(*to["half"]) + 0.5 * math.hypot(*sorted(self.size)[1:])   # the whole item when it is there
        lo = np.minimum(p["c"] - p["half"], np.asarray(to["c"]) - r) - 0.03
        hi = np.maximum(p["c"] + p["half"], np.asarray(to["c"]) + r) + 0.03
        return {"c": (lo + hi) / 2, "half": (hi - lo) / 2, "z": p["z"], "key": "slide"}

    def slide_look(self) -> tuple[list[Cuboid], Cuboid | None]:
        fr = self.read_fresh("top")
        cs = self.cuboids(fr, self.slide_region(), "top")
        return cs, self.pick_item(cs)

    def in_to(self, it: Cuboid) -> bool:
        to = self.slide_to()
        return SL.in_box(it.center[:2], to["c"], to["half"], to["box_yaw"])

    def verify_slide(self) -> tuple[bool, Cuboid | None]:
        """Is the item in its `to` region? The pole camera over the slide's regions."""
        self._no_colour = True
        try:
            cs, it = self.slide_look()
        finally:
            self._no_colour = False
        if it is not None:
            it = self._true(it, self.slide_u(it.center))
        return (it is not None and self.in_to(it)), it

    def _contact(self, it: Cuboid, u, rel: float, face: float, corner: bool, err: float):
        """The TCP's xy for the next push: on the line through the centre, or for a turn-back where the face's push
        turns the item back (tasks/kit/slide.py turn_contact)."""
        if not corner:
            return SL.contact_xy(it.center[:2], u, it.major, it.minor, it.yaw, face, self.SLIDE_GAP)
        hw = SL.FINGER_HALF_Y * abs(math.cos(rel)) + SL.FINGER_HALF_X * abs(math.sin(rel))
        return SL.turn_contact(it.center[:2], u, it.major, it.minor, it.yaw, face, self.SLIDE_GAP, err=err, half_w=hw)

    def _push_pose(self, xy, u, rel: float, ch: float, z: float):
        return _pose(_rot_down(math.atan2(u[1], u[0]) + rel), np.array([xy[0], xy[1], z + ch + TIP_BELOW_TCP]))

    def _push_ck(self, side: str) -> dict:
        ck = {**self._ck(side, finger_q=0.0), "ignore_env": "fingers"}
        ck.pop("dynamic", None)
        return ck

    def slide_plan(self, it: Cuboid, u, ch: float, to: dict, *, corner: bool = False, err: float = 0.0):
        """Arm and hand yaw for a push along u: the contact pose behind the item (behind its rearmost corner for a
        turn-back), a point above it to come down from, and the push's end (the item's centre at the region's centre)
        all reachable. The arm on the side the line starts from first. -> dict or None."""
        zs = float(it.center[2] - it.height)
        rem = max(0.0, SL.dot((to["c"][0] - it.center[0], to["c"][1] - it.center[1]), u))
        for_side = SL.contact_xy(it.center[:2], u, it.major, it.minor, it.yaw, SL.FINGER_HALF_X, self.SLIDE_GAP)
        sides = sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - for_side[1]))
        up = max(0.06, it.height - ch + 0.03)
        for side in sides:
            pl = self.planners[side]
            ck = self._push_ck(side)
            q0 = np.asarray(self.home, float)
            for rel in self.SLIDE_RELS:
                face = SL.face_offset(rel)
                xy = self._contact(it, u, rel, face, corner, err)
                if xy is None:
                    continue
                pose = self._push_pose(xy, u, rel, ch, zs)
                qc = pl.ik(pose, q0, collision_kwargs=ck, restarts=3)
                if qc is None:
                    continue
                end = pose.translated(dx=float(u[0]) * (rem + self.SLIDE_GAP), dy=float(u[1]) * (rem + self.SLIDE_GAP))
                if not corner and pl.ik(end, qc, collision_kwargs=ck, restarts=3) is None:
                    continue
                qa = pl.ik(pose.translated(dz=up), qc, collision_kwargs=self._ck(side, finger_q=0.0), restarts=3)
                if qa is None:
                    continue
                return {"side": side, "rel": rel, "face": face, "pose": pose, "q": qc, "above": pose.translated(dz=up),
                        "q_above": qa, "up": up}
        return None

    def _hand_out(self, side: str, up: float) -> None:
        """Straight up off the support (the closed hand behind the item), then park."""
        tcp = self.models[side].tcp_pose(np.asarray(getattr(self.bench.refresh(), side).q, float))
        r = self.linear(side, tcp.translated(dz=up), label="up from the push", ck=self._push_ck(side), stroke=True)
        if not r.ok:
            self._go_pose(side, tcp.translated(dz=up), "up from the push (planned)")
        self.park()

    def _go_pose(self, side: str, pose, label: str) -> StepResult:
        """A planned (joint-space) move to a pose: where a straight line would flip the wrist."""
        q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
        q = self.planners[side].ik(pose, q0, collision_kwargs=self._push_ck(side), restarts=4)
        if q is None:
            return StepResult(False, f"no reachable pose ({label})")
        return self.plan_and_go(side, q, label=label, ck=self._push_ck(side))

    def _cool(self, side: str) -> None:
        """The arm has held low, stretched push poses long enough to near its continuous torque rating (the controls
        layer's thermal state): park and wait for it to come down before the next push."""
        hi, lo, wait = self.SLIDE_COOL
        mon = (getattr(self.ex, "monitors", None) or {}).get(side) if self.ex is not None else None
        th = getattr(mon, "theta", None)
        if th is None or float(np.max(th)) < hi:
            return
        self.note("cool_down", side=side, theta=round(float(np.max(th)), 3))
        self.park()
        t = 0.0
        while t < wait and float(np.max(mon.theta)) > lo:
            self.ex.settle(1.0)
            t += 1.0

    def _engage(self, it: Cuboid, cs: list[Cuboid], u, ch: float, to: dict, corner: bool = False, err: float = 0.0):
        """Bring the closed hand down behind the item for a push along u. -> (plan, StepResult)."""
        self.obstacles = self.items_only([o for o in cs if o is not it and np.linalg.norm(o.center[:2] - it.center[:2]) > 0.02])
        p = self.slide_plan(it, u, ch, to, corner=corner, err=err)
        if p is None:
            return None, StepResult(False, "the item cannot be pushed from here (no reachable push)")
        side = p["side"]
        self.note("slide_engage", side=side, rel_deg=round(math.degrees(p["rel"])), corner=corner,
                  tcp=[round(float(v), 4) for v in p["pose"].position])
        self._cool(side)
        self.ex.gripper(side, 0.0, max_time=0.6)
        saved = self.obstacles
        self.obstacles = saved + [it]   # come down behind the item, never through it
        try:
            r = self.plan_and_go(side, p["q_above"], label="over the push start", ck=self._ck(side, finger_q=0.0))
        finally:
            self.obstacles = saved
        if not r.ok:   # the item's sphere model is generous: without it (the goal is above and behind the item)
            r = self.plan_and_go(side, p["q_above"], label="over the push start", ck=self._ck(side, finger_q=0.0))
        if not r.ok:
            return None, r
        r = self.linear(side, p["pose"], label="down behind the item", ck=self._push_ck(side))
        if not r.ok:
            self._hand_out(side, p["up"])
            return None, r
        return p, StepResult(True, "")

    def _push(self, p: dict, u, dist: float, label: str) -> StepResult:
        """From the contact pose: a straight push of `dist` past the gap along u, then back off for the look."""
        side = p["side"]
        g = self.SLIDE_GAP + dist
        end = p["pose"].translated(dx=float(u[0]) * g, dy=float(u[1]) * g)
        r = self.linear(side, end, label=label, ck=self._push_ck(side))
        self.ex.settle(0.3)   # the arm catches up with the end of the push before it backs off
        b = g - self.SLIDE_BACKOFF
        self.linear(side, p["pose"].translated(dx=float(u[0]) * b, dy=float(u[1]) * b), label="back off", ck=self._push_ck(side))
        return r

    def _reaim(self, p: dict, it: Cuboid, u, ch: float, corner: bool = False, err: float = 0.0) -> StepResult:
        """Move the engaged hand to the next contact pose (the push line through the item's centre again, or its
        rearmost corner), staying at the push height behind the item: straight when the move is short, else back (2 cm
        behind both the hand and the new contact), across, and in. Up and over only when that has no straight path."""
        side, rel = p["side"], p["rel"]
        zs = float(it.center[2] - it.height)
        xy = self._contact(it, u, rel, p["face"], corner, err)
        if xy is None:
            return StepResult(False, "no contact that turns the item back")
        pose = self._push_pose(xy, u, rel, ch, zs)
        cur = self.models[side].tcp_pose(np.asarray(getattr(self.bench.refresh(), side).q, float))
        ck = self._push_ck(side)
        d = (xy[0] - cur.position[0], xy[1] - cur.position[1])
        lat, fwd = SL.dot(d, SL.perp(u)), SL.dot(d, u)
        if abs(lat) <= 0.02:
            r = self.linear(side, pose, label="re-aim the push", ck=ck)
        else:
            back = min(0.0, fwd) - 0.02
            w1 = cur.translated(dx=float(u[0]) * back, dy=float(u[1]) * back)
            w2 = pose.translated(dx=float(u[0]) * (back - fwd), dy=float(u[1]) * (back - fwd))
            r = self.linear(side, w1, label="back to re-aim", ck=ck)
            if r.ok:
                r = self.linear(side, w2, label="across to the next contact", ck=ck)
            if r.ok:
                r = self.linear(side, pose, label="in behind the item", ck=ck)
            if not r.ok:
                self.note("reaim_over", reason=r.reason)
                r = self._go_pose(side, pose.translated(dz=p["up"]), "over the next contact")
                if r.ok:
                    r = self.linear(side, pose, label="down behind the item", ck=ck)
        if r.ok:
            p["pose"] = pose
        return r

    def run_slide(self, action) -> dict:
        """One slide step: find the item, push it into its `to` region, check (the teacher retries; the mainline stops)."""
        retries = 1 if self.mainline else int(self.cfg.get("retries", 2))
        wide = float(self.rc.get("wide_m", 0.06))
        verdict = {"success": False, "reason": "", "attempts": 0}
        for attempt in range(1, retries + 1):
            verdict["attempts"] = attempt
            cs, it = self.slide_look()
            if it is None:
                why = "item not seen at the pick spot by the pole camera"
                if not self._allowed("look_again", why):
                    verdict["reason"] = why
                    break
                cs, it = self.look("pick", widen=wide)
                if it is None:
                    cs, it = self.look_behind(cs, wide)
                if it is None:
                    verdict["reason"] = "item not found at the pick spot (pole and wrist camera)"
                    break
            r = self.slide(it, cs)
            if r.ok:
                ok, got = self.verify_slide()
                self.note("verify", ok=ok, item=None if got is None else got.as_dict())
                if ok:
                    verdict = {"success": True, "reason": "", "arm": (r.info or {}).get("side"), "attempts": attempt}
                    self.placed[self.cur["target"]["name"]] = got
                    break
                verdict["reason"] = "placement not verified (pole camera)"
            else:
                verdict["reason"] = r.reason
                if (r.info or {}).get("withheld"):
                    break
            if attempt >= retries or not self._allowed("regrasp", verdict["reason"]):
                break
        return verdict

    def _true(self, it: Cuboid | None, u=None) -> Cuboid | None:
        """A perceived item with the item master's footprint: its height and major-axis yaw as seen, its extents as known,
        and its centre placed from its leading edge along the push u (when given). The pole camera sees the leading edge
        clearly; the trailing part of the top face is hidden by the pushing hand (Isaac probe, Nov 19: the centroid of the
        visible top face ran up to 3 cm ahead of the item) or widened by the oblique view."""
        if it is None:
            return None
        s = self.size
        hk = min(self.cur["target"].get("faces", (0, 1, 2)), key=lambda k: abs(it.height - float(s[k])))
        a, b = sorted([float(s[j]) for j in range(3) if j != hk], reverse=True)
        c = np.asarray(it.center, float).copy()
        if u is not None and not it.extra.get("true"):
            d = SL.half_extent(it.major, it.minor, it.yaw, u) - SL.half_extent(a, b, it.yaw, u)
            c[:2] += np.asarray(u, float) * d
        return Cuboid(c, a, b, it.height, it.yaw, it.cells, region=it.region, extra={**it.extra, "true": True})

    def slide_u(self, c, to: dict | None = None):
        """The push direction from an item centre c: toward the `to` centre, or with a fixed `dir_deg` toward a point
        20 cm beyond it along that direction (so a sideways drift is steered out gently, never pushed square across)."""
        to = to or self.slide_to()
        if to["dir_deg"] is None:
            return SL.push_dir(c[:2], to["c"])
        d = SL.push_dir(c[:2], to["c"], to["dir_deg"])
        aim = (to["c"][0] + d[0] * 0.2, to["c"][1] + d[1] * 0.2)
        return SL.push_dir(c[:2], aim)

    def slide(self, it: Cuboid, cs: list[Cuboid]) -> StepResult:
        """Push the item along its support into the `to` region: the closed hand behind it on the line through its centre,
        pushes of `step_m` with a look between them, the contact point corrected so every push goes through the centre;
        stops when its centre is in the region. A snag (the item turned past `yaw_tol_deg`, or it stopped moving) stops
        the mainline (withheld `kit:reslide`); the teacher turns it back or lifts it over, then goes on."""
        sl = self.sl_cfg()
        to = self.slide_to()
        tol = math.radians(float(sl.get("yaw_tol_deg", 12.0)))
        step_m = float(sl.get("step_m", 0.03))
        max_steps = int(sl.get("max_steps", 12))
        ch = float(sl.get("contact_h", 0.4 * float(self.size[2])))
        it = self._true(it, self.slide_u(it.center, to))
        ref = to["yaw"] if to["yaw"] is not None else it.yaw
        det = SL.SnagDetector(tol)
        self._last_snag = None
        self._lost = 0.0   # how much of a push's hand travel did not move the item (the arm's give, the oblique view)
        err = SL.yaw_err(it.yaw, ref, it.major, it.minor)
        self.note("slide_start", item=it.as_dict(), to=[round(v, 4) for v in to["c"]], yaw_err_deg=round(math.degrees(err), 1),
                  contact_h=round(ch, 4))
        self.caption("slide the item into its place")
        p, pushes, moves, turns = None, 0, 0, 0
        while True:
            if self.in_to(it):
                if p is not None:
                    self._hand_out(p["side"], p["up"])
                return StepResult(True, "", info={"side": None if p is None else p["side"], "pushes": pushes})
            if pushes == 0 and turns == 0:
                snag = det.check(err)
                kind = "turned_start"
            else:
                snag = kind = self._last_snag
            if snag is not None:
                r = self.reslide(kind, it, cs, p, ref, ch, to)
                if not r.ok:
                    if p is not None and not (r.info or {}).get("hand_out"):
                        self._hand_out(p["side"], p["up"])
                    return r
                p, it, cs = r.info["plan"], self._true(r.info["item"], self.slide_u(r.info["item"].center, to)), r.info["cs"]
                turns += 1
                det.reset()
                self._last_snag = None
                if turns > 3:
                    if p is not None:
                        self._hand_out(p["side"], p["up"])
                    return StepResult(False, "the item keeps turning off its line")
                err = SL.yaw_err(it.yaw, ref, it.major, it.minor)
                continue
            if pushes >= max_steps or moves >= 2 * max_steps:
                if p is not None:
                    self._hand_out(p["side"], p["up"])
                return StepResult(False, f"the item did not reach its place in {pushes} pushes")
            moves += 1
            u = self.slide_u(it.center, to)
            rem = SL.dot((to["c"][0] - it.center[0], to["c"][1] - it.center[1]), u)
            step = min(step_m, max(0.006, rem))
            if p is None:
                p, r = self._engage(it, cs, u, ch, to)
                if p is None:
                    return r
            else:
                r = self._reaim(p, it, u, ch)
                if not r.ok:
                    self._hand_out(p["side"], p["up"])
                    p = None
                    continue
            mon = (getattr(self.ex, "monitors", None) or {}).get(p["side"])
            if getattr(mon, "theta", None) is not None and float(np.max(mon.theta)) >= self.SLIDE_COOL[0]:
                self._hand_out(p["side"], p["up"])   # rest the arm (thermal), then come down again
                self._cool(p["side"])
                p = None
                continue
            r = self._push(p, u, step + self._lost, f"push {pushes + 1}")
            if not r.ok:   # no straight push from here (IK): come down again, maybe with the other arm or hand yaw
                self.note("push_failed", reason=r.reason)
                self._hand_out(p["side"], p["up"])
                p = None
                continue
            pushes += 1
            c0 = np.asarray(it.center[:2], float)
            cs2, it2 = self.slide_look()
            if it2 is None:   # the arm hides it from the pole camera: the hand up out of the way, look again
                self._hand_out(p["side"], p["up"])
                p = None
                cs2, it2 = self.slide_look()
                if it2 is None:
                    return StepResult(False, "lost sight of the item while pushing it")
            cs, it = cs2, self._true(it2, u)
            prog = float(SL.dot(np.asarray(it.center[:2], float) - c0, u))
            err = SL.yaw_err(it.yaw, ref, it.major, it.minor)
            self._last_snag = det.check(err, prog, step)
            if prog > 0.003 and step >= 0.01:   # the next push makes up for what this one lost (never when stuck)
                self._lost = float(min(0.02, max(0.0, 0.5 * self._lost + 0.5 * (step + self._lost - prog))))
            self.note("pushed", n=pushes, step=round(step, 4), progress=round(prog, 4), yaw_err_deg=round(math.degrees(err), 1),
                      snag=self._last_snag, item=it.as_dict())

    _last_snag = None

    def reslide(self, kind: str, it: Cuboid, cs: list[Cuboid], p: dict | None, ref: float, ch: float, to: dict) -> StepResult:
        """A snag on the slide. The mainline stops (withheld `kit:reslide`); the teacher turns the item back square by
        pushing at its rearmost corner, or lifts it over what stops it when it can be grasped (`target.grasp` not false).
        -> StepResult(ok, info={plan, item, cs}) to go on with."""
        why = {"turned_start": "the item sits turned off the line it has to slide along",
               "turned": "the item turned while being pushed",
               "stuck": "the item stopped moving while being pushed"}[kind]
        self.note("slide_snag", kind=kind, item=it.as_dict())
        if not self._allowed("reslide", why):
            return StepResult(False, why, info={"withheld": True})
        if kind == "stuck":
            return self.lift_over(it, cs, p, ch, to)
        return self.turn_back(it, cs, p, ref, ch, to)

    def turn_back(self, it: Cuboid, cs: list[Cuboid], p: dict | None, ref: float, ch: float, to: dict) -> StepResult:
        """Push where the push turns the item back (its rearmost corner for a wide item, its long side for a long one:
        tasks/kit/slide.py turn_contact) in short pushes with a look between them, until its yaw is within half the
        tolerance of its reference or has swung past it."""
        sl = self.sl_cfg()
        tol = math.radians(float(sl.get("yaw_tol_deg", 12.0)))
        tstep = float(sl.get("turn_step_m", 0.03))
        self.caption("the item is turned: push its back corner to square it up")
        err0 = SL.yaw_err(it.yaw, ref, it.major, it.minor)
        it = self._true(it, self.slide_u(it.center, to))
        for k in range(int(sl.get("max_turn_pushes", 10))):
            err = SL.yaw_err(it.yaw, ref, it.major, it.minor)
            if abs(err) <= tol / 2 or err * err0 < 0:
                break
            u = self.slide_u(it.center, to)
            if p is None:
                p, r = self._engage(it, cs, u, ch, to, corner=True, err=err)
                if p is None:
                    return r
            else:
                r = self._reaim(p, it, u, ch, corner=True, err=err)
                if not r.ok:
                    self._hand_out(p["side"], p["up"])
                    return StepResult(False, f"could not turn the item back: {r.reason}", info={"hand_out": True})
            self._push(p, u, tstep + getattr(self, "_lost", 0.0), f"turn push {k + 1}")
            cs2, it2 = self.slide_look()
            if it2 is None:
                self._hand_out(p["side"], p["up"])
                p = None
                cs2, it2 = self.slide_look()
                if it2 is None:
                    return StepResult(False, "lost sight of the item while turning it", info={"hand_out": True})
            cs, it = cs2, self._true(it2, u)
            self.note("turned", n=k + 1, yaw_err_deg=round(math.degrees(SL.yaw_err(it.yaw, ref, it.major, it.minor)), 1),
                      item=it.as_dict())
        err = SL.yaw_err(it.yaw, ref, it.major, it.minor)
        if abs(err) > tol:
            if p is not None:
                self._hand_out(p["side"], p["up"])
            return StepResult(False, "could not turn the item back square", info={"hand_out": True})
        return StepResult(True, "", info={"plan": p, "item": it, "cs": cs})

    def lift_over(self, it: Cuboid, cs: list[Cuboid], p: dict | None, ch: float, to: dict) -> StepResult:
        """Lift the stuck item a little, carry it `over_m` (default: its depth along the push + 5 cm) on, set it down, go on
        pushing. Only for an item the hand can grasp (`target.grasp` not false)."""
        if p is not None:
            self._hand_out(p["side"], p["up"])
        if self.cur["target"].get("grasp") is False:
            return StepResult(False, "the item stopped moving and cannot be lifted over", info={"hand_out": True})
        sl = self.sl_cfg()
        u = self.slide_u(it.center, to)
        it = self._true(it, u)
        lift = float(sl.get("lift_m", 0.04))
        # what stops it (a lip, a strip) is lower than the lift and is carried over: not an obstacle for the carry
        self.obstacles = self.items_only([o for o in cs if o is not it and np.linalg.norm(o.center[:2] - it.center[:2]) > 0.02
                                          and o.height > lift - 0.01])
        over = float(sl.get("over_m", 2 * SL.half_extent(it.major, it.minor, it.yaw, u) + 0.05))
        dst = np.array([it.center[0] + u[0] * over, it.center[1] + u[1] * over, it.center[2] - it.height, 1.0])
        st = np.linalg.inv(self.world_T_stage) @ dst   # the set-down spot in the stage frame (regions are)
        saved = {k: self.cur.get(k) for k in ("lift_m", "slide_over")}
        self.cur["lift_m"] = lift
        self.cur["slide_over"] = {"center": [float(st[0]), float(st[1])], "half": [0.005, 0.005], "surface_z": float(st[2]),
                                  "drop_clear": 0.006}
        side = None
        try:
            side, gp = self.choose_arm(it, key="slide_over")   # a grasp and a set-down beyond what stops it
            if side is None:
                r = StepResult(False, "the stuck item cannot be grasped and set down past what stops it")
            else:
                self.caption("the item is stuck: lift it over")
                self.note("lift_over", side=side, over=round(over, 3))
                r = self.pick_item_step(side, it, gp)
                if r.ok:
                    r = self.place_item_step(side, it, "slide_over")
        finally:
            for k, v in saved.items():
                if v is None:
                    self.cur.pop(k, None)
                else:
                    self.cur[k] = v
        if not r.ok and self.held is not None and side is not None:
            self.ex.gripper(side, self.open_q(it), max_time=0.8)
        self.held = None
        self.park()
        if not r.ok:
            return StepResult(False, f"could not lift the item over: {r.reason}", info={"hand_out": True})
        cs2, it2 = self.slide_look()
        if it2 is None:
            return StepResult(False, "lost sight of the item after lifting it over", info={"hand_out": True})
        return StepResult(True, "", info={"plan": None, "item": it2, "cs": cs2})

    # ------------------------------------------------------------------ the steps
    def pick_item_step(self, side: str, it: Cuboid, gp) -> StepResult:
        pose, q, pre, qp, yaw = gp
        self.held_yaw_off = yaw - (it.yaw if it.major >= it.minor else it.yaw + math.pi / 2)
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
        self.at_grasp(side, pose, ck_d)
        half = self.true_width(it) / 2
        self.caption("grasp: close")
        # the target sits GRIP_PRELOAD inside the item's known width: the gripper law ramps its feed-forward down
        # within 3 mm of the target, so a target at the perceived (oblique, wider) width would barely squeeze
        gr = self.ex.gripper(side, max(0.0, half - self.GRIP_PRELOAD), torque=GRIPPER.feedforward_torque, max_time=2.5,
                             speed=0.02)
        pos = float(gr.info.get("position", 0.0))
        gc = grip_check(self.mass, self.mu, torque=abs(float(gr.info.get("effort", GRIPPER.feedforward_torque))))
        self.note("close", side=side, finger=round(pos, 4), expect=round(half, 4), squeeze_N=round(gc["squeeze_N"], 2),
                  required_N=round(gc["required_N"], 2))
        if pos < half - self.GRIP_PRELOAD - 0.002:
            self.ex.gripper(side, oq, max_time=0.6)
            self.linear(side, pre, label="retreat (missed)", ck=ck_d)
            return StepResult(False, f"grasp missed: fingers closed to {2e3 * pos:.0f} mm (item {2e3 * half:.0f} mm)")
        self._attach(it, self.grip_depth(it))
        ck_l = {**self._ck(side, holding=True), "ignore_env": "fingers"}
        ck_l.pop("dynamic", None)
        self.caption("lift")
        lift = float(self.cur.get("lift_m", self.rc.get("lift_m", 0.10)))
        r = self.linear(side, pose.translated(dz=lift), holding=True, label="lift", ck=ck_l, stroke=True)
        if not r.ok:   # straight up can leave the arm's dexterous range: up and back toward the bench
            r = self.linear(side, pose.translated(dx=-0.04, dz=lift), holding=True, label="lift (back)", ck=ck_l, stroke=True)
        if not r.ok:   # 4 cm straight, then a planned move up
            r = self.linear(side, pose.translated(dz=0.04), holding=True, label="lift (short)", ck=ck_l, stroke=True)
            if r.ok:
                ck_u = self._ck(side, holding=True)
                for dz in (lift, 0.07):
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

    def at_grasp(self, side: str, pose, ck: dict) -> None:
        """Hook: the hand open around the item at the grasp pose, before the fingers close (a subclass may correct
        the arm's steady error here; insertion). Nothing by default."""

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
        """Is the item in its place? The pole camera over the place region (or over `place_check`: the same spot seen
        from a lower support, e.g. the floor of a cutout the item sits down in). With routine_cfg `insert`: seated
        within its tolerance (seat_check)."""
        self._no_colour = True   # the placed item is known: its shape, not its colour under the place's light
        try:
            cs, it = self.look("place_check" if "place_check" in self.cur else "place")
        finally:
            self._no_colour = False
        if self.in_cfg() is not None:
            ok, why = self.seat_check(it)
            self.note("seat_check", ok=ok, why=why, item=None if it is None else it.as_dict())
            return ok, it
        return it is not None, it

    # ------------------------------------------------------------------ seat an item in a fitted dock (routine_cfg insert)
    def in_cfg(self) -> dict | None:
        """routine_cfg `insert` (opt-in; a step's own `insert` in a task with `steps`): its dict ({} or true = defaults),
        None when absent, null or false. Keys: `yaw_deg` (the dock's long axis in the stage frame, default the place
        region's item_yaw_deg[0] or 0), `seat_tol_m` (0.006: the item's top within this of its seated height),
        `pos_tol_m` (0.015: its centre within this of the dock's centre), `yaw_tol_deg` (8), `look_widen_m` (0: how far
        the dock look reaches past `place_check`)."""
        v = self.cur.get("insert") if "steps" in self.rc else self.rc.get("insert")
        if v is None or v is False:
            return None
        return v if isinstance(v, dict) else {}

    def dock_yaw(self) -> float:
        """The dock's long axis in world (rad)."""
        ic = self.in_cfg() or {}
        pl = self.cur.get("place") or self.rc["place"]
        y = ic.get("yaw_deg", (pl.get("item_yaw_deg") or [0.0])[0])
        return math.radians(float(y)) + self._stage_yaw()

    def seat_check(self, it: Cuboid | None) -> tuple[bool, str]:
        """The tolerance check (the pole camera over the dock, `place_check`): the item seen standing on its seat face at
        its seated height (within seat_tol_m), centred in the dock (pos_tol_m) and square to it (yaw_tol_deg, the item's
        long axis on the dock's, either way round). -> (seated, why not)."""
        if it is None:
            return False, "the item is not seen in the dock"
        ic = self.in_cfg() or {}
        s = self.size
        hk = min(self.cur["target"].get("faces", (0, 1, 2)), key=lambda k: abs(it.height - float(s[k])))
        dz = abs(it.height - float(s[hk]))
        if dz > float(ic.get("seat_tol_m", 0.006)):
            return False, f"its top is {1e3 * dz:.0f} mm off its seated height"
        reg = self.region("place_check" if "place_check" in self.cur else "place")
        d = float(np.linalg.norm(np.asarray(it.center[:2], float) - np.asarray(reg["c"], float)))
        if d > float(ic.get("pos_tol_m", 0.015)):
            return False, f"it sits {1e3 * d:.0f} mm off the dock's centre"
        yaw = it.yaw if it.major >= it.minor else it.yaw + math.pi / 2
        L, W = sorted([float(s[j]) for j in range(3) if j != hk], reverse=True)
        per = math.pi / 2 if L - W < 0.01 else math.pi   # a square footprint seats every quarter turn
        dy = abs((yaw - self.dock_yaw() + per / 2) % per - per / 2)
        if math.degrees(dy) > float(ic.get("yaw_tol_deg", 8.0)):
            return False, f"it is turned {math.degrees(dy):.0f} degrees to the dock"
        return True, ""

    def jammed(self, cs: list[Cuboid]) -> dict | None:
        """Something in the dock that is not seated: the item hanging tilted on the lip (a blob over the dock higher than
        the seated item by more than seat_tol_m, at most by 60 % of its long side, its seen top no bigger than the item's
        footprint + 4 cm and at least a third of it), or the item seen on its seat face but off the tolerance. -> {cuboid
        (the item's known footprint at the seen top, centre and yaw), seen, why} or None."""
        ic = self.in_cfg() or {}
        if not cs:
            return None
        s = self.size
        tol = float(ic.get("seat_tol_m", 0.006))
        hk = list(self.cur["target"].get("faces", (0, 1, 2)))[0]
        h = float(s[hk])
        L, W = sorted([float(s[j]) for j in range(3) if j != hk], reverse=True)
        q = self.HM_RES
        best = None
        for c in self.items_only(cs):
            if c.major > L + 0.04 or c.minor > W + 0.04 or (c.major + q) * (c.minor + q) < L * W / 3:
                continue
            dz = c.height - h
            if tol < dz <= 0.6 * L:
                why = f"it hangs on the dock's lip, its top {1e3 * dz:.0f} mm above its seat"
            elif abs(dz) <= tol:
                ok, why = self.seat_check(c)
                if ok:
                    continue
            else:
                continue
            if best is None or c.cells > best[1].cells:
                best = (why, c)
        if best is None:
            return None
        why, c = best
        top = Cuboid(np.asarray(c.center, float), L, W, h, c.yaw, c.cells, region=c.region, extra={**c.extra, "jam": True})
        return {"cuboid": top, "seen": c, "why": why}

    def dock_look(self) -> tuple[list[Cuboid], Cuboid | None]:
        """The pole camera over the dock (`place_check`), widened by insert `look_widen_m` (default 0): an item hanging
        on the lip reaches past the pocket, and a region cut at the pocket's walls would clip it to the pocket's shape."""
        self._no_colour = True
        try:
            return self.look("place_check" if "place_check" in self.cur else "place",
                             widen=float((self.in_cfg() or {}).get("look_widen_m", 0.0)))
        finally:
            self._no_colour = False

    def reseat(self, jam: dict, cs: list[Cuboid]) -> StepResult:
        """The teacher's recovery (withheld in the mainline): lift the item off the lip (a top-down grasp across its width
        at its seen top), square it to the dock (the release turned by the yaw it was held at, place item_yaw_deg) and
        seat it again; the tolerance check follows in run_insert."""
        it = jam["cuboid"]
        self.obstacles = self.items_only([o for o in cs if o is not jam["seen"]
                                          and np.linalg.norm(o.center[:2] - it.center[:2]) > 0.06])
        side, gp = self.choose_arm(it)
        if side is None:
            side, gp = self.choose_arm(it, True)
        self.note("reseat", item=it.as_dict(), why=jam["why"], side=side)
        if side is None:
            return StepResult(False, "the item on the dock's lip cannot be lifted and re-seated (no grasp and release)")
        self.caption("the item is not seated: lift it, square it to the dock, seat it again", cam=f"wrist_{side[0]}")
        r = self.pick_item_step(side, it, gp)
        if not r.ok:
            self.park()
            return r
        r = self.place_item_step(side, it)
        if not r.ok:
            self.ex.gripper(side, self.open_q(it), max_time=0.8)
            self.held = None
        self.park()
        return r if r.ok else StepResult(False, f"re-seat failed: {r.reason}")

    def run_insert(self, action) -> dict:
        """One insert step: look at the dock; seated -> done; something hanging on its lip or off its seat -> reseat
        (withheld in the mainline: the robot reports it and stops); an empty dock -> the normal pick and place into it
        (place item_yaw_deg squares it), then look again. The teacher acts up to `retries` times; the mainline once."""
        retries = 1 if self.mainline else int(self.cfg.get("retries", 2))
        verdict = {"success": False, "reason": "", "attempts": 0}
        acts = 0
        for _ in range(2 * retries + 2):
            cs, it = self.dock_look()
            ok, why_not = self.seat_check(it)
            self.note("dock_look", seated=ok, why=why_not, item=None if it is None else it.as_dict())
            if ok:
                verdict = {**verdict, "success": True, "reason": "", "attempts": max(acts, 1)}
                self.placed[self.cur["target"]["name"]] = it
                break
            jam = self.jammed(cs)
            if jam is not None:
                why = f"the item is not seated in the dock: {jam['why']}"
                if not self._allowed("reseat", why):
                    verdict["reason"] = why
                    break
                if acts >= retries:
                    verdict["reason"] = why
                    break
                acts += 1
                verdict["attempts"] = acts
                r = self.reseat(jam, cs)
                if not r.ok:
                    verdict["reason"] = r.reason
                continue
            if acts >= retries:
                verdict["reason"] = verdict["reason"] or "the item is not seated in the dock"
                break
            acts += 1
            verdict["attempts"] = acts
            self._inserting = True
            try:
                v = self.run_step(action)
            finally:
                self._inserting = False
            action = None
            if v.get("arm"):
                verdict["arm"] = v["arm"]
            if not v.get("success"):
                verdict["reason"] = v.get("reason") or ""
                if v.get("reason") != "placement not verified (pole camera)" and self.held is None and \
                        self.withheld_fired and self.withheld_fired[-1]["reason"] == v.get("reason"):
                    break   # a withheld branch stopped the pick (the mainline): nothing more to do
        return verdict

    def place_occupant(self) -> tuple[Cuboid | None, int | None]:
        """Something else in the current step's place (another step's item left there): (blob, its step) or (None,
        None). Only for steps with a `place_check` region (a cutout, a slot: one item per place)."""
        if "place_check" not in self.cur:
            return None, None
        i0 = self.steps.index(self.cur)
        cs, it = self.look("place_check")
        if it is not None:
            return None, None
        for c in self.items_only(cs) if cs else []:
            for j in range(len(self.steps)):
                if j == i0:
                    continue
                self.use_step(j)
                m = self.match(c)
                self.use_step(i0)
                if math.isfinite(m):
                    return c, j
        return None, None

    def relocate(self, occ: Cuboid, j: int) -> StepResult:
        """Move another step's item out of the current place into its own (step j's place)."""
        i0 = self.steps.index(self.cur)
        self.use_step(j)
        try:
            self.obstacles = []
            side, gp = self.choose_arm(occ)
            if side is None:
                return StepResult(False, "the part in the way cannot be moved to its own place (no grasp and release)")
            self.note("relocate", side=side, item=occ.as_dict(), to_step=j)
            self.caption(f"clear the place: {self.cur.get('say') or 'move the other part to its own place'}")
            r = self.pick_item_step(side, occ, gp)
            if not r.ok:
                self.park()
                return r
            r = self.place_item_step(side, occ)
            if not r.ok:
                self.ex.gripper(side, self.open_q(occ), max_time=0.8)
                self.held = None
            self.park()
            ok, got = self.verify_place()
            if ok:
                self.placed[self.cur["target"]["name"]] = got
            return r
        finally:
            self.use_step(i0)

    def run(self, ex) -> dict:
        self.ex = ex
        self.events = []
        self.scene = Scene()
        self.obstacles, self.held = [], None
        self.placed = {}
        self._gains = None
        action, self.next_action = self.next_action, None
        self.cur_action = action   # read by _allowed only under kit.restore_branch
        self.park()
        verdict = {"success": False, "reason": "", "attempts": 0}
        for i in range(len(self.steps)):
            self.use_step(i)
            if len(self.steps) > 1:
                # a step an earlier run already finished is not done twice
                done, got = self.verify_slide() if self.sl_cfg() is not None else self.verify_place()
                if done:
                    self.placed[self.cur["target"]["name"]] = got
                    self.note("step_done_before", step=i, item=self.cur["target"]["name"])
                    continue
                self.caption(f"next: {self.cur.get('say') or 'the next item'}")
            verdict = self.run_step(action)
            verdict["step"] = i
            action = None
            if not verdict.get("success"):
                break
        verdict["withheld_fired"] = list(self.withheld_fired)
        return verdict

    def run_step(self, action) -> dict:
        """One item: find it, grasp it, carry it, set it down in its place, check (the current step's regions)."""
        if self.sl_cfg() is not None:   # opt-in: push the item along its support, no grasp
            return self.run_slide(action)
        if self.in_cfg() is not None and not getattr(self, "_inserting", False):   # opt-in: seat it in a fitted dock
            return self.run_insert(action)
        retries = 1 if self.mainline else int(self.cfg.get("retries", 2))
        wide = float(self.rc.get("wide_m", 0.06))
        verdict = {"success": False, "reason": "", "attempts": 0}
        flip = action in ("REGRASP",)
        self.spot = None
        spots = (self.cur.get("place") or {}).get("spots")
        if spots:   # several positions (a rack's row): the first free one; an unexpected occupant of the first is
            # the challenge (withheld in the mainline: the robot does not notice and stops)
            chosen = None
            for k, sp in enumerate(spots):
                self.spot = sp
                cs_sp, mine = self.look("place_check")
                other = self.cur["place"].get("spots_any") and self.items_only([c for c in cs_sp if c.height > 0.01])
                if mine is None and not other:   # spots_any: anything in it takes the position (another order's parcel)
                    chosen = sp
                    break
                self.note("position_taken", position=k)
                if k == 0 and not self._allowed("look_again", "the first position is taken"):
                    verdict["reason"] = "the first position is taken"
                    return verdict
            if chosen is None:
                verdict["reason"] = "no free position"
                return verdict
            self.spot = chosen
        left = self.place_leftover()
        if left is not None:   # something is still in the place: set it in the `clear` region first (withheld in the
            # mainline: the robot does not notice and stops)
            why = "the place is not empty"
            if not self._allowed("look_again", why):
                verdict["reason"] = why
                return verdict
            self.note("place_leftover", item=left.as_dict())
            self.caption("clear the place first")
            r = self.move_aside(left, key=self.cur["place"]["clear"])
            if not r.ok:
                verdict["reason"] = r.reason
                return verdict
        occ, j = self.place_occupant()
        if occ is not None:   # the place is taken by another part: move that one to its own place first
            why = "the place for this part is taken by another part"
            if not self._allowed("look_again", why):
                verdict["reason"] = why
                return verdict
            r = self.relocate(occ, j)
            if not r.ok:
                verdict["reason"] = r.reason
                return verdict
        for attempt in range(1, retries + 1):
            verdict["attempts"] = attempt
            cs, it = self.look("pick")
            st = self.stacked(cs) if self.us_cfg() is not None else None
            if st is not None:   # something sits on the item: take it off first (withheld in the mainline: it stops)
                why = "something is stacked on the item"
                if not self._allowed("unstack", why):
                    verdict["reason"] = why
                    break
                r = self.unstack(st, cs)
                if not r.ok:
                    verdict["reason"] = r.reason
                    self.held = None
                    if attempt < retries:
                        continue
                    break
                cs, it = self.look("pick")
            ly = self.lying(cs) if it is None and self.ro_cfg() is not None else None
            if ly is not None:   # the item lies on its side: stand it up first (withheld in the mainline: it stops)
                why = "the item is lying on its side"
                if not self._allowed("reorient", why):
                    verdict["reason"] = why
                    break
                r = self.reorient(ly, cs)
                if not r.ok:
                    verdict["reason"] = r.reason
                    self.held = None
                    if attempt < retries:
                        continue
                    break
                cs, it = self.look("pick")
            if it is None:
                pt = self.partial(cs)
                why = ("item only partly seen at the pick spot (something in front of it)" if pt is not None
                       else "item not seen at the pick spot by the pole camera")
                if not self._allowed("look_again", why):
                    verdict["reason"] = why
                    break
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
                self.placed[self.cur["target"]["name"]] = got
                break
            verdict["reason"] = "placement not verified (pole camera)"
            if getattr(self, "_inserting", False):   # insert: the dock look decides what happens next (run_insert)
                break
            if attempt < retries and self._allowed("regrasp", verdict["reason"]):
                continue
            break
        return verdict

    # ------------------------------------------------------------------ ground truth (scoring only)
    def score(self) -> dict:
        track = getattr(self, "_gt_track", None)   # the referee's own monitor (tasks.kit.register), never read here
        if track is not None:
            return self.gt_fn(self.bench, self.meta, self.kit, track=track)
        return self.gt_fn(self.bench, self.meta, self.kit)
