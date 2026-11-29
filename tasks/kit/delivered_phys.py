"""Box validation of the kit's delivered-load read-back (tasks/kit/delivered.py; jh-l12-delivered, Nov 29).

    source ~/isaaclab3/env.sh; PYTHONPATH=<bundle> python -m tasks.kit.delivered_phys --lab <lab tree> --out result.json \
        [--hz 480]

One stage: the lab's own /World/PhysicsScene (tasks.kit.stage.lab_parts: GPU dynamics + GPU broadphase, PCM, TGS,
patch friction; its timeStepsPerSecond replaced by --hz), a static floor, and these cases, each recorded by
delivered.IsaacDelivered (the same hook a probe uses) and judged against what each phase STATES:
  (a) FREE bodies in the air under a PhysxForceAPI step ("force" mode, world frame): a 0.1 kg block 20 N along x and 3 N
      along y, a 0.05 kg part 20 N and 3 N, the block 0.1 N m about z (a torque step): delivered ratio ~1 sustained.
  (b) a 0.1 kg block RESTING on a table: F_ext ~ 0 while the contacts carry m g; then pressed 20 N down, then 3 N to the
      side on top of the press (held by static friction: the friction anchors must be in the contact sum).
  (c) the ECHO: a 0.5 kg plate on the table, turned about z by a ROOM-ANCHORED drive (a revolute joint to the world,
      velocity target 30 deg/s, maxForce 3 N m: "3 N m" is what a probe that reads back the cap reports). Its holder
      (the table's friction) YIELDS: delivered ~0.07 N m -> delivered_fault. Control: the same drive against a holder
      that holds (a static stop block): delivered ~3 N m -> no fault.
  (d) the same two through an ARTICULATION (fixed-base, revolute DOF with the drive): the key link's incoming joint
      force is removed (F_ext ~ 0) and the drive-side reading is PhysX's projected joint force of the DOF.
  (e) a stand-in HAND (a kinematic pad named as the hand) pushing a 1 kg block along a table at 0.05 m/s: the hand's
      contact is the delivered load ("hand force included"), the table's friction (4.905 N) is subtracted.
Every body is authored with the lab's body rule (physxRigidBody:maxAngularVelocity 1e8 deg/s: no velocity cap), sleep
threshold 0 (never asleep, so every step is read) and no damping on the free bodies. Measurement only: nothing here limits anything; the loads are the cases' own.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))

from tasks.kit import delivered as D  # noqa: E402
from tasks.kit.stage import lab_parts  # noqa: E402

CUBE = 0.05


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--hz", type=int, default=480)
    ap.add_argument("--frontend", default="numpy")
    a = ap.parse_args()

    _, phys = lab_parts(Path(a.lab))
    phys = re.sub(r"(physxScene:timeStepsPerSecond = )\d+", rf"\g<1>{int(a.hz)}", phys)
    txt = ("#usda 1.0\n(\n    defaultPrim = \"World\"\n    kilogramsPerUnit = 1\n    metersPerUnit = 1\n"
           "    upAxis = \"Z\"\n)\n\ndef Xform \"World\"\n{\n    " + phys + "\n}\n")
    tmp = Path(tempfile.mkdtemp(prefix="delphys_")) / "stage.usda"
    tmp.write_text(txt)

    from isaacsim import SimulationApp  # noqa: PLC0415
    app = SimulationApp({"headless": True})
    import omni.physx  # noqa: PLC0415
    import omni.usd  # noqa: PLC0415
    from pxr import Gf, PhysxSchema, Sdf, UsdGeom, UsdPhysics, UsdShade  # noqa: PLC0415

    ctx = omni.usd.get_context()
    ctx.open_stage(str(tmp))
    for _ in range(20):
        app.update()
    st = ctx.get_stage()
    mat = UsdShade.Material.Define(st, "/World/Mat")
    pm = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
    pm.CreateStaticFrictionAttr(0.5)
    pm.CreateDynamicFrictionAttr(0.5)
    pm.CreateRestitutionAttr(0.0)

    def collider(prim):
        UsdPhysics.CollisionAPI.Apply(prim)
        UsdShade.MaterialBindingAPI.Apply(prim).Bind(mat, UsdShade.Tokens.weakerThanDescendants, "physics")

    def box(path, size, at, static=True):
        c = UsdGeom.Cube.Define(st, path)
        c.CreateSizeAttr(1.0)
        xf = UsdGeom.Xformable(c.GetPrim())
        xf.AddTranslateOp().Set(Gf.Vec3d(*[float(v) for v in at]))
        xf.AddScaleOp().Set(Gf.Vec3f(*[float(v) for v in size]))
        collider(c.GetPrim())
        return c

    def body(path, size, at, mass, free=False, collide=True):
        x = UsdGeom.Xform.Define(st, path)
        x.AddTranslateOp().Set(Gf.Vec3d(*[float(v) for v in at]))
        x.AddOrientOp().Set(Gf.Quatf(1.0, 0.0, 0.0, 0.0))
        p = x.GetPrim()
        UsdPhysics.RigidBodyAPI.Apply(p)
        ma = UsdPhysics.MassAPI.Apply(p)
        ma.CreateMassAttr(float(mass))
        if not collide:   # no collider to take the inertia from
            ma.CreateDiagonalInertiaAttr(Gf.Vec3f(1e-3, 1e-3, 1e-3))
        p.AddAppliedSchema("PhysxRigidBodyAPI")
        p.CreateAttribute("physxRigidBody:maxAngularVelocity", Sdf.ValueTypeNames.Float, custom=True).Set(1e8)
        p.CreateAttribute("physxRigidBody:sleepThreshold", Sdf.ValueTypeNames.Float, custom=True).Set(0.0)   # every step read
        if free:
            p.CreateAttribute("physxRigidBody:linearDamping", Sdf.ValueTypeNames.Float, custom=True).Set(0.0)
            p.CreateAttribute("physxRigidBody:angularDamping", Sdf.ValueTypeNames.Float, custom=True).Set(0.0)
        if collide:
            c = UsdGeom.Cube.Define(st, f"{path}/c")
            c.CreateSizeAttr(1.0)
            UsdGeom.Xformable(c.GetPrim()).AddScaleOp().Set(Gf.Vec3f(*[float(v) for v in size]))
            collider(c.GetPrim())
        return p

    def force_api(p):
        p.AddAppliedSchema("PhysxForceAPI")
        f = p.CreateAttribute("physxForce:force", Sdf.ValueTypeNames.Float3, custom=True)
        f.Set(Gf.Vec3f(0, 0, 0))
        tq = p.CreateAttribute("physxForce:torque", Sdf.ValueTypeNames.Float3, custom=True)
        tq.Set(Gf.Vec3f(0, 0, 0))
        p.CreateAttribute("physxForce:worldFrameEnabled", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
        p.CreateAttribute("physxForce:mode", Sdf.ValueTypeNames.Token, custom=True).Set("force")
        p.CreateAttribute("physxForce:forceEnabled", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
        return f, tq

    def turn_drive(j, cap):
        d = UsdPhysics.DriveAPI.Apply(j.GetPrim(), "angular")
        d.CreateTypeAttr("force")
        d.CreateStiffnessAttr(0.0)
        d.CreateDampingAttr(1.0)            # N m per deg/s: a 30 deg/s lag asks 30 N m, the cap gives 3
        d.CreateTargetVelocityAttr(0.0)
        d.CreateMaxForceAttr(float(cap))
        return d

    box("/World/floor", (12.0, 12.0, 0.1), (0.0, 0.0, -0.05))
    # (a) free bodies, 2 m up, 1 m apart
    blockA = body("/World/A/block", (CUBE,) * 3, (0.0, 0.0, 2.0), 0.1, free=True)
    partA = body("/World/A/part", (0.04, 0.02, 0.02), (0.0, 1.0, 2.0), 0.05, free=True)
    blockT = body("/World/A/spin", (CUBE,) * 3, (0.0, 2.0, 2.0), 0.1, free=True)
    fA, _ = force_api(blockA)
    fP, _ = force_api(partA)
    _, tT = force_api(blockT)
    # (b) a block resting on a table (table top z = 0.4)
    box("/World/B/table", (0.6, 0.6, 0.4), (3.0, 0.0, 0.2))
    blockB = body("/World/B/block", (CUBE,) * 3, (3.0, 0.0, 0.4 + CUBE / 2), 0.1)
    fB, _ = force_api(blockB)
    # (c) room-anchored turn drive on a plate on a table; Y = yields (friction only), H = holds (a stop block)
    plate = (0.1, 0.04, 0.02)
    cases_c = {}
    for tag, y0, stop in (("Y", 0.0, False), ("H", 1.0, True)):
        box(f"/World/C{tag}/table", (0.6, 0.6, 0.4), (6.0, y0, 0.2))
        z = 0.4 + plate[2] / 2
        p = body(f"/World/C{tag}/plate", plate, (6.0, y0, z), 0.5)
        if stop:   # the plate's +x end turning +z moves into +y: a stop block there
            box(f"/World/C{tag}/stop", (0.02, 0.02, 0.02), (6.0 + 0.04, y0 + plate[1] / 2 + 0.01, z))
        j = UsdPhysics.RevoluteJoint.Define(st, f"/World/C{tag}/turn")
        j.CreateBody1Rel().SetTargets([p.GetPath()])
        j.CreateAxisAttr("Z")
        j.CreateLocalPos0Attr(Gf.Vec3f(6.0, y0, z))
        j.CreateLocalPos1Attr(Gf.Vec3f(0.0, 0.0, 0.0))
        cases_c[tag] = (str(p.GetPath()), turn_drive(j, 3.0))
    # (c') the yielding holder with the plate's whole weight on the table: the turn joint is a D6 free in z (x, y and
    # tilt locked: a turn about z that does not carry the plate), so the table's friction is the whole holder
    box("/World/CF/table", (0.6, 0.6, 0.4), (6.0, 2.0, 0.2))
    zf = 0.4 + plate[2] / 2
    pf = body("/World/CF/plate", plate, (6.0, 2.0, zf), 0.5)
    j6 = UsdPhysics.Joint.Define(st, "/World/CF/turn")
    j6.CreateBody1Rel().SetTargets([pf.GetPath()])
    j6.CreateLocalPos0Attr(Gf.Vec3f(6.0, 2.0, zf))
    j6.CreateLocalPos1Attr(Gf.Vec3f(0.0, 0.0, 0.0))
    for dof in ("transX", "transY", "rotX", "rotY"):   # locked DOFs (USD: low > high) = the joint's kinematics
        lim = UsdPhysics.LimitAPI.Apply(j6.GetPrim(), dof)
        lim.CreateLowAttr(1.0)
        lim.CreateHighAttr(-1.0)
    d6 = UsdPhysics.DriveAPI.Apply(j6.GetPrim(), "rotZ")
    d6.CreateTypeAttr("force")
    d6.CreateStiffnessAttr(0.0)
    d6.CreateDampingAttr(1.0)
    d6.CreateTargetVelocityAttr(0.0)
    d6.CreateMaxForceAttr(3.0)
    cases_c["F"] = (str(pf.GetPath()), d6)
    # (d) the same through a fixed-base articulation: base fixed to the world, key on a revolute DOF with the drive
    cases_d = {}
    for tag, y0, stop in (("Y", 3.0, False), ("H", 4.0, True)):
        root = UsdGeom.Xform.Define(st, f"/World/D{tag}")
        UsdPhysics.ArticulationRootAPI.Apply(root.GetPrim())
        z = 1.0
        base = body(f"/World/D{tag}/base", (0.02, 0.02, 0.02), (6.0, y0, z + 0.05), 1.0, collide=False)
        fj = UsdPhysics.FixedJoint.Define(st, f"/World/D{tag}/fix")
        fj.CreateBody1Rel().SetTargets([base.GetPath()])
        fj.CreateLocalPos0Attr(Gf.Vec3f(6.0, y0, z + 0.05))
        key = body(f"/World/D{tag}/key", plate, (6.0, y0, z), 0.5)
        if stop:
            box(f"/World/D{tag}/stop", (0.02, 0.02, 0.02), (6.0 + 0.04, y0 + plate[1] / 2 + 0.01, z))
        j = UsdPhysics.RevoluteJoint.Define(st, f"/World/D{tag}/turn")
        j.CreateBody0Rel().SetTargets([base.GetPath()])
        j.CreateBody1Rel().SetTargets([key.GetPath()])
        j.CreateAxisAttr("Z")
        j.CreateLocalPos0Attr(Gf.Vec3f(0.0, 0.0, -0.05))
        j.CreateLocalPos1Attr(Gf.Vec3f(0.0, 0.0, 0.0))
        cases_d[tag] = (str(key.GetPath()), f"/World/D{tag}", turn_drive(j, 3.0))
    # (e) a stand-in HAND: a kinematic pad (named as the hand) pushes a 1 kg block along a table at 0.05 m/s; the block
    # slides on kinetic friction (0.5 x m g = 4.905 N): the hand's push is the delivered load ("hand force included")
    box("/World/E/table", (0.6, 0.6, 0.4), (9.0, 0.0, 0.2))
    blockE = body("/World/E/block", (CUBE,) * 3, (9.0, 0.0, 0.4 + CUBE / 2), 1.0)
    pad = UsdGeom.Xform.Define(st, "/World/E/hand")
    pad_x0 = 9.0 - CUBE / 2 - 0.005 - 0.001
    pad_op = pad.AddTranslateOp()
    pad_op.Set(Gf.Vec3d(pad_x0, 0.0, 0.4 + CUBE / 2))
    UsdPhysics.RigidBodyAPI.Apply(pad.GetPrim()).CreateKinematicEnabledAttr(True)
    pc = UsdGeom.Cube.Define(st, "/World/E/hand/c")
    pc.CreateSizeAttr(1.0)
    UsdGeom.Xformable(pc.GetPrim()).AddScaleOp().Set(Gf.Vec3f(0.01, 0.04, 0.03))
    collider(pc.GetPrim())
    for _ in range(5):
        app.update()

    E = str(blockE.GetPath())
    bodies = [str(blockA.GetPath()), str(partA.GetPath()), str(blockT.GetPath()), str(blockB.GetPath()),
              *[v[0] for v in cases_c.values()], E, *[v[0] for v in cases_d.values()]]
    drives = {f"D{t}": (v[1], 0) for t, v in cases_d.items()}
    dl = D.IsaacDelivered(st, bodies, hand=("/World/E/hand",), drives=drives, frontend=a.frontend)
    dl.prepare()
    simi = omni.physx.get_physx_simulation_interface()
    simi.attach_stage(ctx.get_stage_id())
    h = dl.h
    simi.simulate(h, 0.0)   # one step first: articulations are in the PhysX scene only after it
    simi.fetch_results()
    t, k = h, 1
    err = None
    try:
        dl.attach(ctx.get_stage_id())
    except Exception:  # noqa: BLE001 - the articulated part may fail alone: retry without it, say so
        import traceback

        err = traceback.format_exc()[-2000:]
        bodies = bodies[:-2]
        dl = D.IsaacDelivered(st, bodies, hand=("/World/E/hand",), frontend=a.frontend)
        dl.prepare()
        dl.attach(ctx.get_stage_id())

    pad_v = [0.0]
    pad_x = [pad_x0]

    def run(seconds):
        nonlocal t, k
        for _ in range(int(round(seconds / h))):
            if pad_v[0]:
                pad_x[0] += pad_v[0] * h
                pad_op.Set(Gf.Vec3d(pad_x[0], 0.0, 0.4 + CUBE / 2))
            simi.simulate(h, t)
            simi.fetch_results()
            t += h
            k += 1
            dl.step(t)

    def setf(attr, v):
        attr.Set(Gf.Vec3f(*[float(x) for x in v]))

    A, P, S, B = (str(x.GetPath()) for x in (blockA, partA, blockT, blockB))
    cY, cH, cF = cases_c["Y"][0], cases_c["H"][0], cases_c["F"][0]
    t0 = time.time()
    # settle: every body, no load
    dl.phase("settle")
    run(0.15)
    dl.phase("free / rest (no load stated)", stated={A: {"force": [0, 0, 0]}})
    run(0.1)
    # (a) the steps
    setf(fA, (20, 0, 0)); setf(fP, (20, 0, 0)); setf(tT, (0, 0, 0.1)); setf(fB, (0, 0, -20))
    dl.phase("step 1: block 20 N +x, part 20 N +x, spin 0.1 N m +z, table block pressed 20 N -z",
             stated={A: {"force": [20, 0, 0]}, P: {"force": [20, 0, 0]}, S: {"torque": [0, 0, 0.1]},
                     B: {"force": [0, 0, -20]}})
    run(0.1)
    setf(fA, (0, 3, 0)); setf(fP, (0, 3, 0)); setf(tT, (0, 0, 0)); setf(fB, (3, 0, -20))
    dl.phase("step 2: block 3 N +y, part 3 N +y, table block 3 N +x on the 20 N press",
             stated={A: {"force": [0, 3, 0]}, P: {"force": [0, 3, 0]}, B: {"force": [3, 0, -20]}})
    run(0.1)
    setf(fA, (0, 0, 0)); setf(fP, (0, 0, 0)); setf(fB, (0, 0, 0))
    dl.phase("loads off")
    run(0.05)
    # (c) + (d): the turn drives: velocity target 30 deg/s, cap 3 N m (the "stated" torque a cap read-back would print)
    for _, d in cases_c.values():
        d.GetTargetVelocityAttr().Set(30.0)
    for _, _, d in cases_d.values():
        d.GetTargetVelocityAttr().Set(30.0)
    stated = {cY: {"torque": [0, 0, 3.0]}, cH: {"torque": [0, 0, 3.0]}, cF: {"torque": [0, 0, 3.0]}}
    for tg, (kp, _, _) in cases_d.items():
        if kp in bodies:   # through an articulation the drive is the key's incoming joint: read on the drive side
            stated[f"D{tg}"] = {"force": 3.0}
    dl.phase("turn drive 30 deg/s, cap 3 N m (stated 3 N m: the cap read back)", stated=stated)
    run(0.5)
    # (e) the hand pushes the 1 kg block at 0.05 m/s
    pad_v[0] = 0.05
    dl.phase("hand push 0.05 m/s on a 1 kg block (kinetic friction 4.905 N)", stated={E: {"force": [4.905, 0, 0]}})
    run(0.4)
    wall = time.time() - t0
    blk = dl.block({"cases": {"a_free": [A, P, S], "b_rest": [B], "c_room_drive": {"yields": cY, "holds": cH, "yields_table_only": cF},
                              "d_articulated": {t_: v[0] for t_, v in cases_d.items()}, "e_hand": E},
                    "cap_read_back_Nm": 3.0, "wall_s": round(wall, 2), "attach_error": err})
    # the plates' turned angle (USD write-back): the yield turned, the hold did not
    ang = {}
    for tag, (path, _) in cases_c.items():
        tr = omni.physx.get_physx_interface().get_rigidbody_transformation(path)
        ang[tag] = [round(float(x), 6) for x in tr["rotation"]]
    blk["plate_rotation_xyzw"] = ang
    out = {"hz": a.hz, "steps": k, "scene": {"timeStepsPerSecond": a.hz}, "delivered": blk}
    Path(a.out).write_text(json.dumps(out, indent=1, default=str))
    for ph in blk["phases"]:
        print(f"== {ph['phase']}  fault={ph['delivered_fault']}", flush=True)
        for b, s in ph["bodies"].items():
            print(f"   {b:22s} F {s['force']['sustained']} tau {s['torque']['sustained']} Fc {s['contact_force']['sustained']}"
                  f" ratio {s.get('delivered_ratio')} fault {s.get('delivered_fault')}", flush=True)
        for n, s in (ph.get("drives") or {}).items():
            print(f"   drive {n}: {s}", flush=True)
    print("RESULT", json.dumps({"hz": a.hz, "anchor_misses": blk["anchor_misses"], "attach_error": bool(err)}), flush=True)
    try:
        simi.detach_stage()
    except Exception:  # noqa: BLE001
        pass
    app.close()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
