"""The kit's generic referee: success from simulator ground truth only (prop poses and velocities from the server).

    task.json "gt": "tasks.kit.gt:score", "gt_cfg": {"checks": [
        {"name": "item_in_tote", "kind": "in_region", "object": "sku_carton",
         "region": {"center": [x, y, z], "half": [hx, hy, hz], "yaw_deg": 0, "frame": null | "<prop>"}},
        {"name": "item_upright", "kind": "upright", "object": "sku_carton", "max_tilt_deg": 20},
        {"name": "item_at_rest", "kind": "at_rest", "object": "sku_carton"},
        {"name": "item_released", "kind": "released", "object": "sku_carton"},
        {"name": "front_item_on_shelf", "kind": "in_region", "object": "bulk_carton", "region": {...}}]}

Kinds (all in the task's stage frame: Z up, metres):
- in_region: the object's origin inside an oriented box (centre, half sizes, yaw; `frame` = another prop whose current
  pose carries the region, e.g. a tote that arrived at an offset);
- upright: the object's +Z within max_tilt_deg of the world's;
- at_rest: linear speed < 2 cm/s and angular < 0.5 rad/s (GPU contact jitter on a resting carton is ~0.3 cm/s);
- released: the object is not held: its origin is more than 4 cm from both fingertip centres, or both grippers open
  wider than the item would leave them;
- left_start: the object is more than min_m (5 cm) from where the layout put it;
- not_moved: within tol_m (3 cm) of it;
- (any kind) conditions: [..] limits a check to those conditions (an object absent in the others);
- joint: a named joint of an articulated prop within [min, max] (doors; tasks.kit.articulated's drawers and lids: the
  `machine` = its articulated `id`, the `joint` its joint name), read from the server's machine list;
- face_up (tasks.kit.inhand): the object's local `axis` within max_tilt_deg of world up (a marked face up), or of the
  stage direction `toward` when given (a marked end facing out); `either`: the axis or its opposite;
- in_slot (tasks.kit.labhandle): the object seated upright in one of `slots` (a vial in a rack cell);
- wiped / pieces_in / pieces_out (tasks.kit.wiping, D99 family 6): the share of a marked region wiped (the server's
  world.wiped coverage from the contact trace above a force), loose pieces inside / left in a region;
- tool_home (tasks.kit.tooluse): a hand tool back on its rest: its origin in `region` (centre, half), its yaw within
  yaw_tol_deg of yaw_deg, flat, at rest and released (the fingers measured at `grip_at`, its handle, in its frame);
- labdev_state / labdev_balance / labdev_furnace_run / labdev_caliper (tasks.kit.labdev, L13 lot L3): a lab device's
  world state (machine.list: its behaviour's state model, joints, affordances) against the check, a reading against the
  world's truth;
- not_lifted: the object was never lifted: its highest point over the episode (the origin's stage z, sampled at 10 Hz by
  the referee's own monitor, tasks.kit.register; without a monitor, its z now) at most max_rise_m (5 mm) above where
  the layout put it (a slide: pushed along its support, never carried).
success = every check True. score() returns {"success", "checks": [[name, bool], ...] (judge's order = the task's
subtask order), "objects": {name: [x, y, z, qw, qx, qy, qz]}}; never read by any policy.
"""
from __future__ import annotations

import math

import numpy as np


def _stage_pose(bench, S_W, name: str):
    ps = bench.world[name]
    T = ps.pose.matrix if hasattr(ps.pose, "matrix") else None
    if T is None:
        from openyam_bench.geometry import Pose

        T = Pose.from_list(ps.pose.to_list()).matrix
    return S_W @ np.asarray(T, float), ps


def _yaw(T) -> float:
    return math.atan2(T[1, 0], T[0, 0])


def _in_region(p, reg: dict, frame_T=None) -> bool:
    c = np.asarray(reg["center"], float)
    half = np.asarray(reg["half"], float)
    yaw = math.radians(float(reg.get("yaw_deg") or 0.0))
    Rz = np.array([[math.cos(yaw), -math.sin(yaw), 0], [math.sin(yaw), math.cos(yaw), 0], [0, 0, 1.0]])
    if frame_T is not None:   # region given in the frame of a prop (its current pose)
        R = frame_T[:3, :3] @ Rz
        o = frame_T[:3, :3] @ c + frame_T[:3, 3]
    else:
        R, o = Rz, c
    loc = R.T @ (np.asarray(p, float) - o)
    return bool(np.all(np.abs(loc) <= half))


def _released(bench, p_world, opening_min: float) -> bool:
    st = bench.refresh() if hasattr(bench, "refresh") else bench.state
    far, opened = True, True
    try:
        from lab_autonomy.robot_model import ArmModel  # noqa: F401 - TCP from the server state below
    except Exception:  # noqa: BLE001
        pass
    for side in ("left", "right"):
        a = getattr(st, side)
        opened &= float(a.gripper.position) >= opening_min
        tcp = getattr(a, "tcp", None) or getattr(a, "ee_pose", None)
        if tcp is not None:
            tp = np.asarray(tcp.position, float)
            far &= float(np.linalg.norm(tp - p_world)) > 0.04 + 0.03
    return bool(far or opened)


def tracked(meta: dict) -> list[str]:
    """The objects whose height the referee's monitor follows over the episode (the not_lifted checks')."""
    return sorted({c["object"] for c in (meta.get("gt_cfg") or {}).get("checks") or [] if c.get("kind") == "not_lifted"})


def score(bench, meta: dict, kit: dict | None = None, track: dict | None = None) -> dict:
    """`track` = {object: highest stage z over the episode} from the referee's monitor (not_lifted checks only)."""
    from openyam_bench.geometry import Pose

    S_W = Pose.from_list(bench.description.stage_from_world).matrix
    checks = []
    objs = {}
    cache = {}

    def pose(name):
        if name not in cache:
            cache[name] = _stage_pose(bench, S_W, name)
        return cache[name]

    for c in (meta.get("gt_cfg") or {}).get("checks") or []:
        name, kind, obj = c["name"], c["kind"], c.get("object")
        if c.get("conditions") and (kit or {}).get("condition") not in c["conditions"]:
            continue   # a check of one condition's objects only (a prop absent in the others)
        try:
            T, ps = pose(obj) if obj else (None, None)
            if T is not None:
                q = Pose.from_matrix(T).to_list()
                objs[obj] = [round(float(v), 5) for v in q]
            if kind == "in_region":
                fT = pose(c["region"]["frame"])[0] if c["region"].get("frame") else None
                ok = _in_region(T[:3, 3], c["region"], fT)
            elif kind == "upright":
                ok = float(T[2, 2]) >= math.cos(math.radians(float(c.get("max_tilt_deg", 20))))
            elif kind == "at_rest":
                ok = float(np.linalg.norm(ps.linear_velocity)) < float(c.get("max_v", 0.02)) and \
                    float(np.linalg.norm(ps.angular_velocity)) < float(c.get("max_w", 0.5))
            elif kind == "released":
                ok = _released(bench, np.asarray(ps.pose.position, float), float(c.get("opening_min", 0.03)))
            elif kind == "left_start":
                ref = np.asarray(((kit or {}).get("layout", {}).get("items", {}).get(obj) or {}).get("at") or c["at"], float)
                ok = float(np.linalg.norm(T[:3, 3] - ref)) > float(c.get("min_m", 0.05))
            elif kind == "not_moved":
                ref = np.asarray(((kit or {}).get("layout", {}).get("items", {}).get(obj) or {}).get("at") or c["at"], float)
                ok = float(np.linalg.norm(T[:3, 3] - ref)) <= float(c.get("tol_m", 0.03))
            elif kind == "joint":
                ok = _joint_ok(bench, c)
            elif kind == "face_up":   # D99 family 7 (tasks.kit.inhand)
                from .inhand import face_up_ok   # noqa: PLC0415
                ok = face_up_ok(T, c["axis"], float(c.get("max_tilt_deg", 15)), c.get("toward"), bool(c.get("either")))
            elif kind == "in_slot":   # D99 family 8 (tasks.kit.labhandle)
                from .labhandle import in_slot_ok   # noqa: PLC0415
                ok = in_slot_ok(T, c)
            elif kind in _ERA2_KINDS:   # D99 families 2 and 4 (tasks.kit.particles / tasks.kit.deformable): server GT
                ok, nums = _era2_check(bench, c, cache)
                objs.setdefault("_era2", {})[name] = nums
            elif kind == "wiped":   # D99 family 6 (tasks.kit.wiping): coverage from the contact trace
                from .wiping import wiped_ok   # noqa: PLC0415
                ok, info = wiped_ok(bench, c)
                objs.setdefault("_wiped", {})[name] = info
            elif kind in ("pieces_in", "pieces_out"):   # D99 family 6 (tasks.kit.wiping): loose pieces swept
                from .wiping import count_in   # noqa: PLC0415
                k, n = count_in(bench, S_W, c)
                objs.setdefault("_pieces", {})[name] = [k, n]
                if kind == "pieces_in":
                    need = int(c["min_count"]) if c.get("min_count") is not None else math.ceil(float(c.get("min_frac", 1.0)) * n)
                    ok = n > 0 and k >= need
                else:
                    ok = k <= int(c.get("max_count", 0))
            elif kind == "tool_home":   # D99 family 5 (tasks.kit.tooluse): the tool back on its rest, let go
                from .tooluse import tool_home_ok   # noqa: PLC0415
                g = np.asarray(T, float) @ np.array([*map(float, c.get("grip_at", [0.0, 0.0, 0.09])), 1.0])
                ok = tool_home_ok(T, ps, c, _released(bench, (np.linalg.inv(S_W) @ g)[:3], float(c.get("opening_min", 0.03))))
            elif kind.startswith("labdev_"):   # L13 lot L3 (tasks.kit.labdev): the lab devices' world state vs truth
                from . import labdev as LD   # noqa: PLC0415
                cache.setdefault("_S_W", S_W)
                ok, nums = LD.gt_ok(bench, c, cache, lambda n: pose(n))
                objs.setdefault("_labdev", {})[name] = nums
            elif kind == "not_lifted":
                ref = np.asarray(((kit or {}).get("layout", {}).get("items", {}).get(obj) or {}).get("at") or c["at"], float)
                zmax = max(float(T[2, 3]), float((track or {}).get(obj, -math.inf)))
                ok = zmax - float(ref[2]) <= float(c.get("max_rise_m", 0.005))
            else:
                raise ValueError(f"unknown check kind {kind!r}")
        except Exception as e:  # noqa: BLE001 - an unreadable check fails (recorded)
            ok = False
            objs.setdefault("_errors", {})[name] = repr(e)
        checks.append([name, bool(ok)])
    return {"success": bool(checks) and all(v for _, v in checks), "checks": checks, "objects": objs}


_ERA2_KINDS = ("mass_in_vessel", "mass_delivered", "spill_below", "cloth_in_region", "draped_off", "hung_on", "fold",
               "cable_seated")


def _era2_check(bench, c: dict, cache: dict):
    if c["kind"] in ("mass_in_vessel", "mass_delivered", "spill_below"):
        from .particles import gt_ok   # noqa: PLC0415
    else:
        from .deformable import gt_ok   # noqa: PLC0415
    return gt_ok(bench, c, cache.setdefault("_era2", {}))


def _joint_ok(bench, c: dict) -> bool:
    ms = bench._l.run(bench.aio._t.request("machine.list"))
    m = next(x for x in ms if x["id"] == c["machine"])
    v = float((m.get("joints") or {})[c["joint"]])
    return (c.get("min") is None or v >= float(c["min"])) and (c.get("max") is None or v <= float(c["max"]))
