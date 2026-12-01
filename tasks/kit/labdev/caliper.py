"""digital_caliper in a stand (kit scene): the lab's Uline H-7352 0-153 mm digital caliper (lab asset README), its beam held
in a bench stand (F04 tier B), the specimen set on the stand plate between the outside jaws, the slider slid by hand.

What a task author calls (task.json):
    "labdev": [{"device": "digital_caliper", "at": [x, y, z_deck + stand height], "yaw_deg": 0,
                "start": {"slide": 0.080},                  # jaws open 80 mm at start (slider body pose)
                "stand": {"plate_h": 0.020}}]               # optional: the stand plate under caliper and specimen
    gt_cfg check: {"name": "measured", "kind": "labdev_caliper", "object": "cube_a", "truth_mm": 50.0, "tol_mm": 0.2}
Routine side (machine.list "digital_caliper"): joint slide (m, 0 = jaws closed .. 0.153); state reading_mm (0.01 mm),
zero_mm, power; affordances slider/aff_slider (pinch the 38 x 16 mm housing from above, slide along the beam: the
asset's +X opens; ~1.0 N Coulomb slide friction), slider/aff_thumb_roller, body/aff_measure (the specimen's place site
between the outside jaws: jaw face x = 0, 24 mm off the beam edge, jaw mid-plane 3.25 mm above the plate).
The stand: the caliper's body is welded to the world where it lies (tasks.kit.labdev.common); a static plate (default
20 mm) under it and under the specimen place, top = the caliper's base (z = at[2]). The reading: the slide's joint
coordinate (a pose, not a contact report: no scene-coupled read-out, no guard needed), minus zero, 0.01 mm.
Limits (honest): the jaw blades are 3.5 mm tall (1.5-5.0 mm above the plate): the specimen's lower edge is measured;
the slider (52 g) against a specimen >= 5.2 g (mass ratio <= 10: every L13 specimen); the jaw parts are 0.9-3.5 mm
thick (the asset's real geometry, jointed, never stacked loose: reported, not refused); hand-held use is not this
module (tier C: droop 7-15 deg, thumb method 0/3 on real friction, lab-robots).
"""
from __future__ import annotations

import math

import numpy as np

DEVICE = "digital_caliper"
STAND = {"plate_h": 0.020, "x": [-0.060, 0.240], "y": [-0.095, 0.045]}   # asset frame (m): plate under caliper + place
SLIDER_MASS_KG = 0.0521
TOUCHING = {"slider": ["body", 0.03, 0.29, 0.38]}   # 50 mm cube 0.29-0.38 kg, IFB piece light (>= 0.03 kg)
MEASURE_Y = -0.024
JAW_DEPTH_M = 0.024
# the slide's presliding distance (behaviour input exowatt:slide_presliding_m; the lab asset's 1 mm estimate springs the
# slider back 0.15-0.37 mm when the closing push is let go; 0.1 mm keeps it within 0.01-0.06 mm, L12 world 480 and 960,
# research/L13/tasks/labdev.md): applied unless the task's "state" sets it. A real caliper's gib does not spring back.
DEFAULT_STATE = {"slide_presliding_m": 0.0001}


def author_extra(stage, s: dict, facts: dict) -> None:
    """The stand plate: a static box under the caliper's footprint and the specimen's place (asset frame), top at 0."""
    from pxr import Gf, UsdGeom, UsdPhysics  # noqa: PLC0415

    st = {**STAND, **(s.get("stand") or {})}
    h = float(st["plate_h"])
    if h < 0.010:
        raise ValueError("labdev caliper stand: plate_h >= 10 mm (no part thinner than 10 mm)")
    x0, x1 = (float(v) for v in st["x"])
    y0, y1 = (float(v) for v in st["y"])
    path = f"/World/Devices/{s['device']}_at/stand_plate"
    cube = UsdGeom.Cube.Define(stage, path)
    cube.CreateSizeAttr(1.0)
    xf = UsdGeom.Xformable(cube)
    xf.AddTranslateOp().Set(Gf.Vec3d((x0 + x1) / 2, (y0 + y1) / 2, -h / 2))
    xf.AddScaleOp().Set(Gf.Vec3f(x1 - x0, y1 - y0, h))
    cube.CreateDisplayColorAttr([Gf.Vec3f(0.42, 0.44, 0.46)])
    UsdPhysics.CollisionAPI.Apply(cube.GetPrim())
    cube.GetPrim().SetCustomDataByKey("exowatt", {"notes": "labdev caliper stand plate (static, anodised aluminium "
                                                           "look); the caliper's body is welded where it lies"})


AFF_MEASURE = (0.0, -0.024)     # asset frame (m): the fixed jaw face at the place site
AFF_BEAM = (0.150, 0.008)       # asset frame (m): the beam grasp site


def measure_frame(p_measure, p_beam):
    """Stage 4x4 of the caliper's measuring frame (origin = body/aff_measure, +X along the beam toward the open end,
    +Z up), from the two body affordance ORIGINS (an affordance frame's own rotation is its approach direction)."""
    pm, pb = np.asarray(p_measure, float), np.asarray(p_beam, float)
    d = pb - pm
    yaw = math.atan2(d[1], d[0]) - math.atan2(AFF_BEAM[1] - AFF_MEASURE[1], AFF_BEAM[0] - AFF_MEASURE[0])
    c, s = math.cos(yaw), math.sin(yaw)
    T = np.eye(4)
    T[:3, :3] = [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]
    T[:3, 3] = pm
    return T


def between_jaws(T_obj, T_measure, opening_m: float, half_y: float = 0.035, dz: tuple = (-0.01, 0.10)) -> bool:
    """The specimen's origin between the jaw faces (x in (0, opening)) beside the jaws (|y| <= half_y), on the plate;
    T_measure from measure_frame."""
    d = np.linalg.inv(np.asarray(T_measure, float)) @ np.asarray(T_obj, float)[:, 3]
    return 0.0 < float(d[0]) < float(opening_m) and abs(float(d[1])) <= half_y and dz[0] <= float(d[2]) <= dz[1]


def reading_ok(state: dict, opening_m, truth_mm: float, tol_mm: float) -> tuple[bool, dict]:
    r = state.get("reading_mm")
    ok = r is not None and bool(state.get("power", True)) and abs(float(r) - float(truth_mm)) <= float(tol_mm)
    return ok, {"reading_mm": r, "truth_mm": truth_mm, "err_mm": None if r is None else round(float(r) - float(truth_mm), 3),
                "slide_mm": None if opening_m is None else round(1000 * float(opening_m), 3), "zero_mm": state.get("zero_mm")}


def gt_ok(m: dict, c: dict, pose, cache: dict):
    """labdev_caliper: the display equals the specimen's true dimension (c.truth_mm, the world's) within tol_mm (0.2), the
    specimen between the jaws, the display zeroed at closed jaws (|zero_mm| <= tol unless c.zero_any)."""
    st = m.get("state") or {}
    q = (m.get("joints") or {}).get("slide")
    ok, nums = reading_ok(st, q, float(c["truth_mm"]), float(c.get("tol_mm", 0.2)))
    if not c.get("zero_any"):
        ok = ok and abs(float(st.get("zero_mm") or 0.0)) <= float(c.get("tol_mm", 0.2))
    S_W = cache.get("_S_W")
    affs = m.get("affordances") or {}
    am, ab = affs.get("body/aff_measure"), affs.get("body/aff_beam")
    if c.get("object"):
        if pose is not None and S_W is not None and am is not None and ab is not None and q is not None:
            Sw = np.asarray(S_W, float)
            T_meas = measure_frame((Sw @ np.asarray(am["T_world"], float))[:3, 3], (Sw @ np.asarray(ab["T_world"], float))[:3, 3])
            nums["between_jaws"] = between_jaws(pose(c["object"])[0], T_meas, float(q))
            ok = ok and nums["between_jaws"]
        else:
            nums["between_jaws"] = "unread"
            ok = False
    return ok, nums
