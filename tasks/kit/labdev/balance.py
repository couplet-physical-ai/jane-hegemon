"""bench_scale_ne in a kit scene: the lab's Sartorius Entris II BCA1203I-1S (1200 g x 1 mg; lab asset README).

What a task author calls (task.json):
    "labdev": [{"device": "bench_scale_ne", "at": [x, y, z_deck], "yaw_deg": 180,      # display / keys toward the robot
                "start": {"door_top_slide": -0.12}}]                                     # optional: top door open at start
    gt_cfg check: {"name": "weighed", "kind": "labdev_balance", "objects": ["cube_a"], "truth_g": 312.4,
                   "tol_g": 0.05, "stable": true, "doors_closed": true}                 # reading vs the world's truth
    gt_cfg check: {"name": "tared", "kind": "labdev_state", "machine": "bench_scale_ne", "attr": "tare_g",
                   "min": 41.9, "max": 42.1}                                             # a container tared
Routine side (machine.list "bench_scale_ne": state reading_g / stable / doors_closed / tare_g / power, joints, and
the affordance frames): door grips `door_l/aff_grip_l`, `door_r/aff_grip_r`, `door_top/aff_top_handle` (slide along the
asset's -X to open: side doors 150 mm, top door 120 mm, ~1 N Coulomb rail friction), place site `pan/aff_pan`
(120 mm pan), keys `key_tare/aff_key_tare`, `key_onoff/aff_key_onoff` (press down 0.5 mm, ~1.6-1.7 N).
The reading: the pan's real contact force (PhysX contact report, 1 s mean, 1 mg) under the live pan guard (lab
robots/lab_autonomy/wrist_guard.py PanGuard, tolerance l12-world/wristguard-tolerance.md 2.1): beyond its tolerance
the reading answered is |g| x the USD masses of the bodies resting on the pan alone (read-out only).
Limits (honest): 1200 g capacity (stem bottoms at -2 mm, ~1.43 kg); mass ratio with the 226 g pan: loads >= 23 g
(ratio <= 10); the doors' friction needs the behaviour stepped (MachinesPlugin does); a slammed top door can slide a
closed side door ~1-9 mm (lab README); keys are 0.5 mm stand-ins for the real touch keys.
"""
from __future__ import annotations

import math

import numpy as np

DEVICE = "bench_scale_ne"
PAN_RADIUS_M = 0.060
PAN_MASS_KG = 0.2258
MIN_LOAD_KG = PAN_MASS_KG / 10.0   # the mass-ratio rule against the pan (<= 10)
CAPACITY_G = 1200.0
# moving link -> what it touches in use (the welded body is static: no ratio); masses kg (probe loads for the pan)
TOUCHING = {"pan": [0.026, 0.1, 0.3, 0.6, 1.0, 1.2], "door_l": ["body"], "door_r": ["body"], "door_top": ["body"],
            "key_tare": ["body"], "key_onoff": ["body"]}


def on_pan(T_obj, T_pan, radius: float = PAN_RADIUS_M, dz: tuple = (-0.005, 0.15)) -> bool:
    """The object's origin over the pan disc (stage frame 4x4s; T_pan = the aff_pan frame: only its ORIGIN is used, the
    pan top centre, with the stage's own up axis: an affordance frame's rotation is its approach, not the pan's)."""
    d = np.asarray(T_obj, float)[:3, 3] - np.asarray(T_pan, float)[:3, 3]
    return math.hypot(float(d[0]), float(d[1])) <= radius and dz[0] <= float(d[2]) <= dz[1]


def reading_ok(state: dict, truth_g: float, tol_g: float, stable: bool, doors_closed: bool) -> tuple[bool, dict]:
    r = state.get("reading_g")
    ok = r is not None and abs(float(r) - float(truth_g)) <= float(tol_g)
    ok = ok and bool(state.get("power", True))
    if stable:
        ok = ok and bool(state.get("stable"))
    if doors_closed:
        ok = ok and bool(state.get("doors_closed"))
    return ok, {"reading_g": r, "truth_g": truth_g, "err_g": None if r is None else round(float(r) - float(truth_g), 4),
                "stable": state.get("stable"), "doors_closed": state.get("doors_closed"), "tare_g": state.get("tare_g")}


def gt_ok(m: dict, c: dict, pose, cache: dict):
    """labdev_balance: every named object rests over the pan, and the displayed reading equals the world's truth
    (c.truth_g = the objects' true masses, minus a tare if the check names one) within tol_g; stable / doors as asked."""
    st = m.get("state") or {}
    ok, nums = reading_ok(st, float(c["truth_g"]), float(c.get("tol_g", 0.05)), bool(c.get("stable", True)),
                          bool(c.get("doors_closed", True)))
    S_W = cache.get("_S_W")
    aff = (m.get("affordances") or {}).get("pan/aff_pan") or (m.get("affordances") or {}).get("aff_pan")
    if pose is not None and S_W is not None and aff is not None:
        T_pan = np.asarray(S_W, float) @ np.asarray(aff["T_world"], float)
        where = {o: on_pan(pose(o)[0], T_pan) for o in c.get("objects") or []}
        nums["on_pan"] = where
        ok = ok and all(where.values())
    elif c.get("objects"):
        nums["on_pan"] = "unread"
        ok = False
    return ok, nums
