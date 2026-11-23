"""Tool-use physics check (Isaac, box side, D99 family 5): are the couplings a screwdriver and spring tongs need real
physics in the GPU PhysX world the lanes run?

    source ~/isaaclab3/env.sh; cd <lab tree>; PYTHONPATH=<bundle> python -m tasks.kit.tooluse_phys --lab <lab tree> \
        --out result.json [--seconds 2.0]

One stage with the lab's own /World/PhysicsScene copied verbatim (GPU dynamics, TGS, 240 Hz: tasks.kit.stage.lab_parts,
what every episode stage carries) and a static floor. Steps PhysX directly (simulate / fetch_results), no rendering, no
limits anywhere (no joint limits, no clamps; the only stops are geometry, and these cases have none).

Screw cases (a screw = a carrier on a prismatic joint along the screw's axis + the screw on a revolute joint about the
same axis on the carrier, coupled by PhysX's rack-and-pinion joint `PhysxPhysicsRackAndPinionJoint`, the coupling the
lab's steel cabinet uses for its lock cam (assets/equipment/cabinet_tall_1, validated on GPU in Isaac 6.1); the ratio
is authored in degrees per metre, the Kit parser's unit): a torque ramp on the screw's head (a screwdriver turning it)
and an axial force on it with no torque (a hand pushing). Measured: the turn (deg), the advance (mm), their ratio vs
the pitch, and whether the coupling holds (advance / turn within 2 % of pitch / 360). An uncoupled screw (no
rack-and-pinion) is the control: it turns without advancing.

Tongs cases: two steel leaves (separate rigid bodies) on one revolute joint at the back with a return spring (a joint
drive: stiffness only, target = the open angle) as maximal coordinates, and the same as an articulation (the leaves as
links). The leaves rest open; a squeeze (two equal and opposite forces on the grip pads, 0 -> F over 0.5 s, held, then
released) closes them; release lets them reopen. Measured: the opening angle at rest, at the squeeze's end, and 1 s
after release. (The lab's GPU notes: stiffness-0 damping-only drives on maximal joints are ignored on GPU; a stiffness
drive is what is checked here.)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))

from tasks.kit.stage import lab_parts  # noqa: E402

PITCH = 0.0015          # m per turn (an M8-ish wood/machine screw)
SCREW_CASES = [          # name, coupled, torque (N m), axial force (N), expect (gravity off on the screw: a vertical
    # screw without thread friction would just fall down its own axis; the first run, Nov 23, did exactly that)
    ("screw coupled, 0.002 N m turn", True, 0.002, 0.0, "advance"),
    ("screw coupled, 0.01 N m turn", True, 0.01, 0.0, "advance"),
    ("screw coupled, 1 N push, no turn", True, 0.0, -1.0, "backdrive"),
    ("screw uncoupled (control), 0.002 N m turn", False, 0.002, 0.0, "turn only"),
]
TONGS_CASES = [          # name, articulation, squeeze N, stiffness N m / rad (expected squeezed opening 12 - F 0.4 L / k)
    ("tongs maximal joint, spring 0.5 N m/rad, 1 N squeeze", False, 1.0, 0.5),
    ("tongs articulation, spring 0.5 N m/rad, 1 N squeeze", True, 1.0, 0.5),
]
SETTLE_S, RAMP_S, HOLD_S = 0.3, 0.5, 0.7


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=float, default=2.5)
    a = ap.parse_args()
    cld, phys = lab_parts(Path(a.lab))
    txt = ("#usda 1.0\n(\n    defaultPrim = \"World\"\n    kilogramsPerUnit = 1\n    metersPerUnit = 1\n"
           "    upAxis = \"Z\"\n)\n\ndef Xform \"World\"\n{\n    " + phys + "\n}\n")
    tmp = Path(tempfile.mkdtemp(prefix="toolphys_")) / "stage.usda"
    tmp.write_text(txt)

    from isaacsim import SimulationApp  # noqa: PLC0415
    app = SimulationApp({"headless": True})
    import numpy as np  # noqa: PLC0415
    import omni.physx  # noqa: PLC0415
    import omni.usd  # noqa: PLC0415
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics  # noqa: PLC0415

    ctx = omni.usd.get_context()
    ctx.open_stage(str(tmp))
    for _ in range(20):
        app.update()
    st = ctx.get_stage()
    sc = st.GetPrimAtPath("/World/PhysicsScene")
    scene = {n: (sc.GetAttribute(n).Get() if sc.GetAttribute(n) else None) for n in (
        "physxScene:enableGPUDynamics", "physxScene:broadphaseType", "physxScene:solverType", "physxScene:timeStepsPerSecond")}

    def body(path, at, size, mass, collide=True):
        x = UsdGeom.Xform.Define(st, path)
        x.AddTranslateOp().Set(Gf.Vec3d(*[float(v) for v in at]))
        x.AddOrientOp().Set(Gf.Quatf(1.0, 0.0, 0.0, 0.0))
        p = x.GetPrim()
        UsdPhysics.RigidBodyAPI.Apply(p)
        ma = UsdPhysics.MassAPI.Apply(p)
        ma.CreateMassAttr(float(mass))
        sx, sy, sz = (float(v) for v in size)
        ma.CreateCenterOfMassAttr(Gf.Vec3f(0.0, 0.0, 0.0))
        ma.CreateDiagonalInertiaAttr(Gf.Vec3f(mass * (sy * sy + sz * sz) / 12, mass * (sx * sx + sz * sz) / 12,
                                              mass * (sx * sx + sy * sy) / 12))
        c = UsdGeom.Cube.Define(st, f"{path}/c")
        c.CreateSizeAttr(1.0)
        UsdGeom.Xformable(c.GetPrim()).AddScaleOp().Set(Gf.Vec3f(*[float(v) for v in size]))
        if collide:
            UsdPhysics.CollisionAPI.Apply(c.GetPrim())
        return p

    def force_api(p, force=(0, 0, 0), torque=(0, 0, 0)):
        p.AddAppliedSchema("PhysxForceAPI")
        p.CreateAttribute("physxForce:force", Sdf.ValueTypeNames.Float3, custom=True).Set(Gf.Vec3f(*force))
        p.CreateAttribute("physxForce:torque", Sdf.ValueTypeNames.Float3, custom=True).Set(Gf.Vec3f(*torque))
        p.CreateAttribute("physxForce:worldFrameEnabled", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
        p.CreateAttribute("physxForce:mode", Sdf.ValueTypeNames.Token, custom=True).Set("force")
        p.CreateAttribute("physxForce:forceEnabled", Sdf.ValueTypeNames.Bool, custom=True).Set(True)

    def joint(kind, path, b0, b1, pos0, pos1, axis="Z"):
        J = (UsdPhysics.PrismaticJoint if kind == "prismatic" else UsdPhysics.RevoluteJoint).Define(st, path)
        J.CreateAxisAttr(axis)
        if b0:
            J.CreateBody0Rel().SetTargets([Sdf.Path(b0)])
        J.CreateBody1Rel().SetTargets([Sdf.Path(b1)])
        J.CreateLocalPos0Attr(Gf.Vec3f(*pos0))
        J.CreateLocalPos1Attr(Gf.Vec3f(*pos1))
        J.CreateLocalRot0Attr(Gf.Quatf(1, 0, 0, 0))
        J.CreateLocalRot1Attr(Gf.Quatf(1, 0, 0, 0))
        return J

    floor = UsdGeom.Cube.Define(st, "/World/floor")
    floor.CreateSizeAttr(1.0)
    fx = UsdGeom.Xformable(floor.GetPrim())
    fx.AddTranslateOp().Set(Gf.Vec3d(1.0, 0.0, -0.05))
    fx.AddScaleOp().Set(Gf.Vec3f(6.0, 3.0, 0.1))
    UsdPhysics.CollisionAPI.Apply(floor.GetPrim())

    screws = []
    for k, (name, coupled, tq, fz, expect) in enumerate(SCREW_CASES):
        x = 0.25 * k
        root = f"/World/screw_{k}"
        UsdGeom.Xform.Define(st, root)
        car = body(f"{root}/carrier", (x, 0, 0.3), (0.01, 0.01, 0.01), 0.005, collide=False)
        scr = body(f"{root}/screw", (x, 0, 0.3), (0.02, 0.02, 0.06), 0.05, collide=False)   # screw + driver bit and handle
        for bp in (car, scr):
            bp.AddAppliedSchema("PhysxRigidBodyAPI")
            bp.CreateAttribute("physxRigidBody:disableGravity", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
        joint("prismatic", f"{root}/slide", None, f"{root}/carrier", (x, 0, 0.3), (0, 0, 0))
        joint("revolute", f"{root}/turn", f"{root}/carrier", f"{root}/screw", (0, 0, 0), (0, 0, 0))
        if coupled:
            p = st.DefinePrim(f"{root}/thread", "PhysxPhysicsRackAndPinionJoint")
            p.CreateRelationship("physics:body0").SetTargets([Sdf.Path(f"{root}/screw")])
            p.CreateRelationship("physics:body1").SetTargets([Sdf.Path(f"{root}/carrier")])
            p.CreateRelationship("physics:hinge").SetTargets([Sdf.Path(f"{root}/turn")])
            p.CreateRelationship("physics:prismatic").SetTargets([Sdf.Path(f"{root}/slide")])
            p.CreateAttribute("physics:ratio", Sdf.ValueTypeNames.Float).Set(float(360.0 / PITCH))   # deg per m
            p.CreateAttribute("physics:jointEnabled", Sdf.ValueTypeNames.Bool).Set(True)
            p.CreateAttribute("physics:localPos0", Sdf.ValueTypeNames.Point3f).Set(Gf.Vec3f(0, 0, 0))
            p.CreateAttribute("physics:localPos1", Sdf.ValueTypeNames.Point3f).Set(Gf.Vec3f(0, 0, 0))
            p.CreateAttribute("physics:localRot0", Sdf.ValueTypeNames.Quatf).Set(Gf.Quatf(1, 0, 0, 0))
            p.CreateAttribute("physics:localRot1", Sdf.ValueTypeNames.Quatf).Set(Gf.Quatf(1, 0, 0, 0))
        force_api(scr)
        screws.append({"name": name, "coupled": coupled, "tq": tq, "fz": fz, "expect": expect, "screw": f"{root}/screw",
                       "carrier": f"{root}/carrier"})

    tongs = []
    L = 0.16
    OPEN = 12.0
    for k, (name, artic, F, kst) in enumerate(TONGS_CASES):
        y = 0.5 + 0.3 * k
        root = f"/World/tongs_{k}"
        UsdGeom.Xform.Define(st, root)
        if artic:
            UsdPhysics.ArticulationRootAPI.Apply(st.GetPrimAtPath(root))
        legs = []
        for nm, deg in (("leaf_a", 0.0), ("leaf_b", OPEN)):
            x = UsdGeom.Xform.Define(st, f"{root}/{nm}")          # body origin AT the hinge; the leaf runs along +x
            x.AddTranslateOp().Set(Gf.Vec3d(0.0, y, 0.3))
            h = math.radians(deg) / 2
            x.AddOrientOp().Set(Gf.Quatf(math.cos(h), 0.0, 0.0, math.sin(h)))
            p = x.GetPrim()
            UsdPhysics.RigidBodyAPI.Apply(p)
            ma = UsdPhysics.MassAPI.Apply(p)
            ma.CreateMassAttr(0.045)
            ma.CreateCenterOfMassAttr(Gf.Vec3f(L / 2, 0.0, 0.0))
            ma.CreateDiagonalInertiaAttr(Gf.Vec3f(0.045 * (0.012 ** 2 + 0.003 ** 2) / 12, 0.045 * L * L / 12, 0.045 * L * L / 12))
            c = UsdGeom.Cube.Define(st, f"{root}/{nm}/c")
            c.CreateSizeAttr(1.0)
            cx = UsdGeom.Xformable(c.GetPrim())
            cx.AddTranslateOp().Set(Gf.Vec3d(L / 2, 0.0, 0.0))
            cx.AddScaleOp().Set(Gf.Vec3f(L, 0.012, 0.003))
            force_api(p)
            legs.append(p)
        J = UsdPhysics.RevoluteJoint.Define(st, f"{root}/hinge")
        J.CreateAxisAttr("Z")
        J.CreateBody0Rel().SetTargets([Sdf.Path(f"{root}/leaf_a")])
        J.CreateBody1Rel().SetTargets([Sdf.Path(f"{root}/leaf_b")])
        J.CreateLocalPos0Attr(Gf.Vec3f(0, 0, 0))
        J.CreateLocalPos1Attr(Gf.Vec3f(0, 0, 0))
        J.CreateLocalRot0Attr(Gf.Quatf(1, 0, 0, 0))
        h = math.radians(-OPEN) / 2
        J.CreateLocalRot1Attr(Gf.Quatf(math.cos(h), 0.0, 0.0, math.sin(h)))   # joint angle 0 = the leaves 12 deg open
        drv = UsdPhysics.DriveAPI.Apply(J.GetPrim(), "angular")
        drv.CreateTypeAttr("force")
        drv.CreateStiffnessAttr(float(kst * math.pi / 180.0))     # N m per degree in USD
        drv.CreateDampingAttr(float(0.002 * math.pi / 180.0))
        drv.CreateTargetPositionAttr(0.0)
        tongs.append({"name": name, "artic": artic, "F": F, "k": kst, "a": f"{root}/leaf_a", "b": f"{root}/leaf_b",
                      "expect_squeezed_deg": round(OPEN - math.degrees(F * 0.4 * L / kst), 2)})
    for _ in range(5):
        app.update()

    def pose(path):
        return np.array(UsdGeom.Xformable(st.GetPrimAtPath(path)).ComputeLocalToWorldTransform(Usd.TimeCode.Default()), float).T

    hz = int(scene["physxScene:timeStepsPerSecond"] or 60)
    dt = 1.0 / hz
    simi = omni.physx.get_physx_simulation_interface()
    simi.attach_stage(ctx.get_stage_id())
    n = int(round(a.seconds * hz))
    s0 = {c["name"]: (pose(c["screw"]), pose(c["carrier"])) for c in screws}
    prev = {c["name"]: pose(c["screw"])[:3, :3] for c in screws}
    turn_acc = {c["name"]: 0.0 for c in screws}
    worst = {c["name"]: 0.0 for c in screws}     # the worst |advance - turn * pitch / 360| over the run, mm
    trace = {c["name"]: [] for c in tongs}

    def opening(c):
        Ta, Tb = pose(c["a"]), pose(c["b"])
        xa, xb = Ta[:3, 0], Tb[:3, 0]
        return math.degrees(math.atan2(float(np.cross(xa, xb)[2]), float(np.dot(xa, xb))))

    t0 = time.time()
    for k in range(n):
        t = k * dt
        fr = 0.0 if t < SETTLE_S else min(1.0, (t - SETTLE_S) / RAMP_S)
        for c in screws:
            p = st.GetPrimAtPath(c["screw"])
            p.GetAttribute("physxForce:torque").Set(Gf.Vec3f(0.0, 0.0, float(c["tq"]) * fr))
            p.GetAttribute("physxForce:force").Set(Gf.Vec3f(0.0, 0.0, float(c["fz"]) * fr))
        sq = 0.0 if t < SETTLE_S else (min(1.0, (t - SETTLE_S) / RAMP_S) if t < SETTLE_S + RAMP_S + HOLD_S else 0.0)
        for c in tongs:
            Ta, Tb = pose(c["a"]), pose(c["b"])
            # equal and opposite pad forces, each along the line between the pads (40 % along the leaves)
            pa = Ta[:3, 3] + Ta[:3, 0] * (0.4 * L)
            pbp = Tb[:3, 3] + Tb[:3, 0] * (0.4 * L)
            d = pbp - pa
            d = d / max(1e-9, float(np.linalg.norm(d)))
            Fv = c["F"] * sq * d
            # PhysxForceAPI acts at the centre of mass: a force at the pad = that force + its moment about the COM
            for pth, f, arm in ((c["a"], Fv, pa - (Ta[:3, 3] + Ta[:3, 0] * L / 2)), (c["b"], -Fv, pbp - (Tb[:3, 3] + Tb[:3, 0] * L / 2))):
                pr = st.GetPrimAtPath(pth)
                pr.GetAttribute("physxForce:force").Set(Gf.Vec3f(*[float(v) for v in f]))
                pr.GetAttribute("physxForce:torque").Set(Gf.Vec3f(*[float(v) for v in np.cross(arm, f)]))
            if k % max(1, hz // 20) == 0:
                trace[c["name"]].append([round(t, 3), round(opening(c), 3)])
        simi.simulate(dt, t)
        simi.fetch_results()
        for c in screws:      # the screw's turn, unwrapped step by step (one step turns far less than 180 deg)
            Rn = pose(c["screw"])[:3, :3]
            Rr = Rn @ prev[c["name"]].T
            turn_acc[c["name"]] += math.degrees(math.atan2(Rr[1, 0], Rr[0, 0]))
            prev[c["name"]] = Rn
            adv_mm = 1000 * float(pose(c["carrier"])[2, 3] - s0[c["name"]][1][2, 3])
            worst[c["name"]] = max(worst[c["name"]], abs(abs(adv_mm) - abs(turn_acc[c["name"]]) * PITCH * 1000 / 360))
    wall = time.time() - t0
    out = {"scene": {k: (v if isinstance(v, (bool, int, float, str)) or v is None else str(v)) for k, v in scene.items()},
           "seconds": a.seconds, "wall_s": round(wall, 2), "pitch_mm": PITCH * 1000, "screws": [], "tongs": []}
    for c in screws:
        Ts0, Tc0 = s0[c["name"]]
        Ts, Tc = pose(c["screw"]), pose(c["carrier"])
        turn = turn_acc[c["name"]]
        adv = float(Tc[2, 3] - Tc0[2, 3])
        ratio = (adv * 1000) / turn if abs(turn) > 1e-3 else None
        want = PITCH * 1000 / 360.0
        holds = ratio is not None and abs(abs(ratio) - want) <= 0.02 * want
        out["screws"].append({"case": c["name"], "coupled": c["coupled"], "turn_deg": round(turn, 3), "advance_mm": round(adv * 1000, 4),
                              "mm_per_deg": None if ratio is None else round(ratio, 6), "want_mm_per_deg": round(want, 6),
                              "coupling_holds": bool(holds), "worst_slip_mm": round(worst[c["name"]], 4), "expect": c["expect"]})
    for c in tongs:
        tr = trace[c["name"]]
        def at(tt):
            return min(tr, key=lambda r: abs(r[0] - tt))[1] if tr else None
        out["tongs"].append({"case": c["name"], "articulation": c["artic"], "expect_squeezed_deg": c["expect_squeezed_deg"],
                             "rest_deg": at(SETTLE_S - 0.05),
                             "squeezed_deg": at(SETTLE_S + RAMP_S + HOLD_S - 0.02), "reopened_deg": at(a.seconds - 0.02),
                             "trace": tr})
    Path(a.out).write_text(json.dumps(out, indent=1))
    for r in out["screws"]:
        print("SCREW", json.dumps(r), flush=True)
    for r in out["tongs"]:
        print("TONGS", json.dumps({k: v for k, v in r.items() if k != "trace"}), flush=True)
    try:
        simi.detach_stage()
    except Exception:  # noqa: BLE001
        pass
    app.close()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
