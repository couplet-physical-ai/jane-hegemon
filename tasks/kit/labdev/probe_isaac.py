#!/usr/bin/env python3
"""L13 lot L3 device probe on the L12 world (box side, Isaac Sim python). MEASUREMENT ONLY: nothing here limits anything.

    python probe_isaac.py <device> --hz 480|960 --mode lab|l3 [--case <name>] [--value V] --out DIR

The lab's own equipment validator (lab tree assets/equipment/_lib/validate_isaac.py, imported as is) with its physics
scene switched to lineage 12's world: TGS, 480 (or 960 for the convergence pair) steps per second, 64 position
iterations (min = max, the L12 lab stage's PhysicsScene), GPU dynamics + GPU broadphase, 32 partitions, CCD, stabilization
off, patch friction, PCM. Modes:
- lab: the validator's whole suite (load, rest, mass, travel per joint, affordance pulls, the asset's own machine
  scenario) at that rate: the asset re-validated on the L12 world as the lab validated it at 240 Hz.
- l3: the asset as tasks.kit.labdev composes it (its body welded to the world; the caliper on its stand plate with its
  jaws opened by the slider's start pose), the behaviour stepped every physics step, the lab's live pan guard on
  (robots/ on PYTHONPATH), and this lot's scenario `case`:
    balance  weigh: zero, open top door, set a cube of --value kg on the pan, close, read; tare; read
    furnace  program: switch on, SP shortcut, timer 20 min at time scale 600, wait for End; lift the door by one handle,
             let go, hold drift
    caliper  measure: a cube of --value mm on the plate against the fixed jaw, slider pushed closed with a governed
             push (<= 0.05 m/s, then 1.6 N), read while held and after release
  Every step is scanned: the fastest asset link and specimen, non-finite poses (BLOW-UP SCAN), written to scan.
Writes DIR/<stem>.json (the validator's report; l3 adds checks.l3 with the scenario's numbers and the scan).
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path

A = sys.argv[1:]


def arg(name, default=None):
    return A[A.index(name) + 1] if name in A else default


DEVICE = A[0]
HZ = int(arg("--hz", "480"))
MODE = arg("--mode", "l3")
CASE = arg("--case", {"bench_scale_ne": "weigh", "furnace_carbolite": "program", "digital_caliper": "measure"}[DEVICE])
VALUE = float(arg("--value", "0") or 0)
OUT = arg("--out", ".")
LAB = Path(arg("--lab", os.environ.get("LAB_ROOT", str(Path.home() / "jh/lab/83bd936"))))
STEM = f"l12_{MODE}_{HZ}" + (f"_{CASE}_{VALUE:g}" if MODE == "l3" else "")
LIB = LAB / "assets" / "equipment" / "_lib"
sys.path.insert(0, str(LIB))
sys.path.insert(0, str(LAB / "robots"))
only = "load,rest,mass,travel,aff,machine" if MODE == "lab" else "load,rest,mass,machine"
sys.argv = [str(LIB / "validate_isaac.py"), DEVICE, "--gpu-full", "--out", OUT, "--stem", STEM, "--only", only]
import validate_isaac as VI  # noqa: E402  (parses sys.argv, starts the SimulationApp)
import numpy as np  # noqa: E402
from pxr import Gf, PhysxSchema, UsdGeom, UsdPhysics  # noqa: E402

VI.HZ, VI.DT = HZ, 1.0 / HZ
_build = VI.build_stage
SCAN = {"steps": 0, "nonfinite": 0, "max_link_v": 0.0, "max_link_v_at": None, "worst_link": None, "samples": 0,
        "v10_max": 0.0, "v10_at": None, "v10_body": None, "excursion_m": {}}
SPEED_MPS, FAR_M = 5.0, 3.0   # stage/blowupcheck.py
SPEC: dict = {}
PREV: dict = {}


def build_stage(anchor_body=None, edits=None):
    def edits2(st):
        if MODE == "l3":
            l3_edits(st)
        if edits:
            edits(st)
    st, info = _build(anchor_body, edits2)
    ps = PhysxSchema.PhysxSceneAPI(st.GetPrimAtPath("/World/PhysicsScene"))
    ps.CreateTimeStepsPerSecondAttr(HZ)
    ps.CreateMinPositionIterationCountAttr(64)
    ps.CreateMaxPositionIterationCountAttr(64)
    ps.CreateEnableStabilizationAttr(False)
    ps.CreateFrictionTypeAttr("patch")
    ps.CreateCollisionSystemAttr("PCM")
    ps.CreateEnableCCDAttr(True)
    ps.CreateGpuMaxNumPartitionsAttr(32)
    return st, info


VI.build_stage = build_stage


def l3_edits(st):
    """As tasks.kit.labdev composes the device: the caliper's stand plate and slider start opening; L3_STATE =
    "name=value,..." exowatt:* inputs written before the behaviour starts (labdev spec "state")."""
    root = st.GetPrimAtPath(f"/World/{DEVICE}")
    for kv in filter(None, os.environ.get("L3_STATE", "").split(",")):
        k, v = kv.split("=", 1)
        a = root.GetAttribute(f"exowatt:{k}")
        a.Set(type(a.Get())(float(v)) if a.Get() is not None else float(v))
    if DEVICE == "digital_caliper":
        plate = UsdGeom.Cube.Define(st, "/World/stand_plate")
        plate.CreateSizeAttr(1.0)
        x0, x1, y0, y1, h = -0.060, 0.240, -0.095, 0.045, 0.020
        zr = float(VI.usd_world_T(st.GetPrimAtPath(f"/World/{DEVICE}"))[2, 3])   # the caliper's base (asset z = 0)
        xf = UsdGeom.Xformable(plate)
        xf.AddTranslateOp().Set(Gf.Vec3d((x0 + x1) / 2, (y0 + y1) / 2, zr - h / 2))
        xf.AddScaleOp().Set(Gf.Vec3f(x1 - x0, y1 - y0, h))
        UsdPhysics.CollisionAPI.Apply(plate.GetPrim())
        sl = st.GetPrimAtPath(f"/World/{DEVICE}/slider")
        op = next(o for o in UsdGeom.Xformable(sl).GetOrderedXformOps() if o.GetOpType() == UsdGeom.XformOp.TypeTranslate)
        t = op.Get()
        op.Set(type(t)(t[0] + max(0.080, VALUE / 1000.0 + 0.030), t[1], t[2]))   # jaws open 30 mm past the specimen



def spawn_box(st, name, center, size, mass, mu=0.6):
    p = UsdGeom.Cube.Define(st, f"/World/{name}")
    p.CreateSizeAttr(1.0)
    xf = UsdGeom.Xformable(p)
    xf.AddTranslateOp().Set(Gf.Vec3d(*center))
    xf.AddScaleOp().Set(Gf.Vec3f(*size))
    pr = p.GetPrim()
    UsdPhysics.CollisionAPI.Apply(pr)
    UsdPhysics.RigidBodyAPI.Apply(pr)
    UsdPhysics.MassAPI.Apply(pr).CreateMassAttr(float(mass))
    pc = PhysxSchema.PhysxCollisionAPI.Apply(pr)
    pc.CreateContactOffsetAttr(0.001)
    pc.CreateRestOffsetAttr(0.0)
    from pxr import UsdShade  # noqa: PLC0415
    mat = UsdShade.Material.Define(st, f"/World/Looks/m_{name}")
    pm = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
    pm.CreateStaticFrictionAttr(mu)
    pm.CreateDynamicFrictionAttr(mu)
    pm.CreateRestitutionAttr(0.0)
    UsdShade.MaterialBindingAPI.Apply(pr).Bind(mat, UsdShade.Tokens.weakerThanDescendants, "physics")
    SPEC[name] = pr
    return pr


def pos_of(pr):
    """A spawned body's position from PhysX itself (USD may lag under GPU dynamics), else USD."""
    try:
        import omni.physx  # noqa: PLC0415
        r = omni.physx.get_physx_interface().get_rigidbody_transformation(str(pr.GetPath()))
        if r and r.get("ret_val", True) and r.get("position") is not None:
            return np.array([float(v) for v in r["position"]], float)
    except Exception:  # noqa: BLE001
        pass
    return np.array(VI.usd_world_T(pr)[:3, 3], float)


def scanned_step(sim, n, wrench=None):
    """sim.step one step at a time with the blow-up scan. Decisive (stage/blowupcheck.py's rules, as the L12 lanes
    apply them to props): a non-finite pose or velocity; a 10 Hz-sampled speed over SPEED_MPS 5.0; a body more than
    FAR_M 3.0 from where it started. Reported, not decisive: the fastest instantaneous link speed (a gram key pressed
    onto its stop moves m/s for a step) and each body's largest excursion from its start (mm)."""
    for _ in range(int(n)):
        sim.step(1, wrench=wrench)
        SCAN["steps"] += 1
        t = sim.t
        if sim.n:
            if not np.all(np.isfinite(sim.X)) or not np.all(np.isfinite(sim.V)):
                SCAN["nonfinite"] += 1
            v = VI.lin_speed(sim)
            i = int(np.argmax(v))
            if t > 0.2 and float(v[i]) > SCAN["max_link_v"]:
                SCAN["max_link_v"], SCAN["max_link_v_at"], SCAN["worst_link"] = float(v[i]), round(t, 4), sim.info.bodies[i]
        if SCAN["steps"] % max(1, HZ // 10) == 0:   # 10 Hz, as the lane's watch samples
            SCAN["samples"] += 1
            bodies = {}
            if sim.n:
                for k, b in enumerate(sim.info.bodies):
                    bodies[b] = np.array(sim.X[k, :3], float)
            for k, pr in SPEC.items():
                bodies[k] = pos_of(pr)
            for k, p in bodies.items():
                if not np.all(np.isfinite(p)):
                    SCAN["nonfinite"] += 1
                    continue
                P0.setdefault(k, p)
                exc = float(np.linalg.norm(p - P0[k]))
                if exc > SCAN["excursion_m"].get(k, 0.0):
                    SCAN["excursion_m"][k] = exc
                if k in PREV and t - SPEC_T0.get(k, 0.0) > 0.2:
                    dt = t - PREV[k][0]
                    vv = float(np.linalg.norm(p - PREV[k][1]) / dt) if dt > 0 else 0.0
                    if vv > SCAN["v10_max"]:
                        SCAN["v10_max"], SCAN["v10_at"], SCAN["v10_body"] = vv, round(t, 3), k
                PREV[k] = (t, p)


P0: dict = {}
SPEC_T0: dict = {}


def run(ctx, sim, seconds, wrench=None):
    scanned_step(sim, max(1, int(round(seconds * HZ))), wrench)


def press(ctx, sim, aff, force, seconds):
    a = ctx._aff(aff)
    R0 = sim.info.T0[sim.info.bodies[a.body]][:3, :3]

    def w(s, F, Tq):
        d = s.T(a.body)[:3, :3] @ R0.T @ a.action_asset
        s.add_force_at(F, Tq, a.body, float(force) * d, s.aff_world_T(a)[:3, 3])
    run(ctx, sim, seconds, w)


def root_T(ctx):
    return np.array(VI.usd_world_T(ctx.stage.GetPrimAtPath(ctx.root_path)))


# ------------------------------------------------------------------------------------------------ scenarios
def weigh(ctx, sim):
    m = VALUE or 0.3
    out = {}
    g = dict((ctx.stage.GetPrimAtPath(ctx.root_path).GetCustomDataByKey("exowatt") or {}).get("geometry", {}))
    run(ctx, sim, 1.5)
    out["zero_g"] = ctx.attr("reading_g")
    press(ctx, sim, "top_handle", 3.0, 1.0)
    out["top_door_q"] = ctx.joint_pos("door_top_slide")
    s = 0.040 if m <= 0.12 else 0.050
    R = root_T(ctx)
    c = R @ np.array([g["pan_xy"][0], g["pan_xy"][1], g["pan_top"] + s / 2 + 0.002, 1.0])
    spawn_box(ctx.stage, "load", c[:3].tolist(), (s, s, s), m)
    SPEC_T0["load"] = sim.t
    t_place = sim.t
    run(ctx, sim, 2.0)
    press(ctx, sim, "top_handle", -3.0, 1.2)
    t_st = None
    for _ in range(40):
        run(ctx, sim, 0.1)
        if t_st is None and ctx.attr("stable") and ctx.attr("doors_closed"):
            t_st = sim.t
    rd = ctx.attr("reading_g")
    out.update({"true_g": round(m * 1000, 3), "reading_g": rd, "err_g": None if rd is None else round(rd - m * 1000, 4),
                "stable": ctx.attr("stable"), "doors_closed": ctx.attr("doors_closed"),
                "s_place_to_stable": None if t_st is None else round(t_st - t_place, 3),
                "q_doors_mm": [round(1000 * ctx.joint_pos(j), 3) for j in ("door_l_slide", "door_r_slide", "door_top_slide")],
                "load_pos": pos_of(SPEC["load"]).round(5).tolist()})
    press(ctx, sim, "key_tare", 3.0, 0.3)
    run(ctx, sim, 2.5)
    out["after_tare_g"] = ctx.attr("reading_g")
    out["tare_g"] = ctx.attr("tare_g")
    out["pass"] = (rd is not None and abs(rd - m * 1000) <= 0.05 and bool(out["stable"]) and out["after_tare_g"] is not None and abs(out["after_tare_g"]) <= 0.005)
    return out


def program(ctx, sim):
    out = {}
    run(ctx, sim, 1.0)
    out["door_q_rest_mm"] = round(1000 * ctx.joint_pos("door_lift"), 3)
    R = root_T(ctx)
    hf = np.array(ctx.aff_world("hearth_front"))
    spawn_box(ctx.stage, "sample", (hf + np.array([0, 0, 0.026])).tolist(), (0.05, 0.05, 0.05), 0.30)
    SPEC_T0["sample"] = sim.t
    press(ctx, sim, "rocker/aff_on", 10.0, 0.4)
    run(ctx, sim, 0.3)
    out["power"] = ctx.attr("power")
    ctx.set_attr("time_scale", 600.0)
    ctx.set_attr("setpoint_c", 300.0)
    ctx.set_attr("timer_min", 20.0)
    run(ctx, sim, 0.2)
    ctx.set_attr("command", "timer_start")
    t0, t_end, states = sim.t, None, []
    for _ in range(300):
        run(ctx, sim, 0.1)
        st = ctx.attr("program_state")
        if not states or states[-1][1] != st:
            states.append((round(sim.t - t0, 2), st, ctx.attr("timer_state")))
        if st == "end":
            t_end = sim.t
            break
    out.update({"states": states, "s_to_end": None if t_end is None else round(t_end - t0, 2),
                "chamber_c": ctx.attr("chamber_temp_c"), "display": ctx.attr("display"),
                "door_q_end_mm": round(1000 * ctx.joint_pos("door_lift"), 3), "sample_pos": pos_of(SPEC["sample"]).round(5).tolist()})
    # one-corner lift of the 13.2 kg door: 30 N up on handle_l for 0.9 s, let go, 3 s hold
    press(ctx, sim, "door/aff_handle_l", 30.0, 0.9)
    q_rel = ctx.joint_pos("door_lift")
    run(ctx, sim, 0.5)
    q_05 = ctx.joint_pos("door_lift")
    run(ctx, sim, 3.0)
    q_end = ctx.joint_pos("door_lift")
    out.update({"door_at_release_mm": round(1000 * q_rel, 2), "door_0p5s_mm": round(1000 * q_05, 2),
                "door_hold_end_mm": round(1000 * q_end, 2), "hold_drift_mm": round(1000 * (q_end - q_05), 3),
                "door_open_flag": ctx.attr("door_open"), "heating_after_open": ctx.attr("heating")})
    out["pass"] = bool(out["power"]) and t_end is not None and q_end > 0.1 and abs(out["hold_drift_mm"]) < 2.0 \
        and out["door_open_flag"] is True and out["heating_after_open"] is False
    return out


def measure(ctx, sim):
    d = (VALUE or 50.0) / 1000.0
    out = {}
    run(ctx, sim, 0.5)
    out["slide_start_mm"] = round(1000 * ctx.joint_pos("slide"), 3)
    meas = np.array(ctx.aff_world("measure"))
    zb = float(root_T(ctx)[2, 3])                  # plate top = the caliper's base (world z)
    c = [meas[0] + d / 2 + 0.00005, -0.008 - d / 2 - 0.002, zb + d / 2 + 0.0005]   # set against the fixed jaw
    mass = min(0.38, 2400.0 * d ** 3)
    spawn_box(ctx.stage, "spec", c, (d, d, d), mass)
    SPEC_T0["spec"] = sim.t
    run(ctx, sim, 1.0)
    out["spec_mass_kg"] = round(mass, 4)
    a = ctx._aff("slider")
    R0 = sim.info.T0[sim.info.bodies[a.body]][:3, :3]
    jn = sim.info.joint_by_name("slide")
    st = {"qprev": sim.q(jn)}

    def governed(s, F, Tq):   # the probe's thumb: push toward closing; light once moving faster than 0.05 m/s
        q = s.q(jn)
        v = (q - st["qprev"]) * HZ
        st["qprev"] = q
        f = 1.6 if v > -0.05 else 0.8
        dvec = s.T(a.body)[:3, :3] @ R0.T @ np.array([-1.0, 0.0, 0.0])
        s.add_force_at(F, Tq, a.body, f * dvec, s.aff_world_T(a)[:3, 3])
    run(ctx, sim, 2.0, governed)
    out["held_reading_mm"] = ctx.attr("reading_mm")
    out["held_slide_mm"] = round(1000 * ctx.joint_pos("slide"), 4)
    run(ctx, sim, 1.0)
    out["released_reading_mm"] = ctx.attr("reading_mm")
    out["true_mm"] = round(d * 1000, 3)
    out["err_held_mm"] = None if out["held_reading_mm"] is None else round(out["held_reading_mm"] - d * 1000, 3)
    out["err_released_mm"] = None if out["released_reading_mm"] is None else round(out["released_reading_mm"] - d * 1000, 3)
    out["spec_pos"] = pos_of(SPEC["spec"]).round(5).tolist()
    out["pass"] = out["err_held_mm"] is not None and abs(out["err_held_mm"]) <= 0.2
    return out


SCEN = {"weigh": weigh, "program": program, "measure": measure}


def check_machine_l3(info, beh_cls, mod):
    sim = VI.Sim(info, anchor=True, behavior_cls=beh_cls, label=f"l3 {CASE}")
    out, probs = {}, []
    try:
        out = SCEN[CASE](sim.ctx, sim)
    except Exception:  # noqa: BLE001
        import traceback  # noqa: PLC0415
        probs.append("l3 scenario raised: " + traceback.format_exc(limit=5))
    try:
        from lab_autonomy import wrist_guard as WG  # noqa: PLC0415
        out["guard"] = {k: (dict(v) if isinstance(v, dict) else dict(getattr(v, "__dict__", {})) or str(v))
                        for k, v in getattr(WG, "INSTRUMENTS", {}).items()}
        out["guard_mode"] = WG.guard_mode()
    except Exception as e:  # noqa: BLE001
        out["guard"] = f"unavailable: {e!r}"
    blow = SCAN["nonfinite"] > 0 or SCAN["v10_max"] > SPEED_MPS or max(SCAN["excursion_m"].values() or [0.0]) > FAR_M
    SCAN["excursion_mm"] = {k: round(1000 * v, 2) for k, v in SCAN.pop("excursion_m").items()}
    out["scan"] = {**SCAN, "blowup": blow, "hz": HZ}
    ok = bool(out.get("pass")) and not blow and not probs
    VI.log(f"  l3 {CASE}: {'PASS' if ok else 'FAIL'} {json.dumps(VI.rnd(out, 5), default=str)}")
    beh = list(sim.behavior_errors)
    sim.close()
    res = {"status": VI.verdict(ok), "problems": probs + ([] if ok else ["l3 scenario failed or blew up"]),
           "checks": {"l3": VI.rnd(out, 5)}}
    return res, beh


if MODE == "l3":
    VI.check_machine = check_machine_l3
if __name__ == "__main__":
    t0 = time.time()
    try:
        report = VI.main()
    except Exception:  # noqa: BLE001
        import traceback  # noqa: PLC0415
        tb = traceback.format_exc()
        VI.log("HARNESS ERROR\n" + tb)
        VI.finish(dict(id=DEVICE, checks={}, errors=[tb]), code=2)
    report["l3_state"] = os.environ.get("L3_STATE", "")
    report["l12_world"] = {"hz": HZ, "position_iterations": 64, "gpu": True, "mode": MODE, "case": CASE, "value": VALUE,
                           "lab": str(LAB), "probe": "tasks/kit/labdev/probe_isaac.py"}
    VI.finish(report)
