"""The clearance physics check (Isaac, box side): do the kit's fits (tasks/kit/insertion.py) keep <= 1 mm honest in the
GPU PhysX world the lanes run?

    source ~/isaaclab3/env.sh; cd <lab tree>; PYTHONPATH=<bundle> python -m tasks.kit.insertion_phys \
        --lab <lab tree> --out result.json [--seconds 2.0]

One stage, the lab's own /World/PhysicsScene copied verbatim from scenes/stage/physical_ai_lab_stage.usda (GPU
dynamics + GPU broadphase, PCM, TGS, patch friction, CCD, 240 Hz: tasks.kit.stage.lab_parts, exactly what every
episode stage carries), a static floor, and one socket + one part per case, 0.3 m apart. Every socket is
insertion.socket_boxes (exact boxes, the box-made chamfer); every part a box rigid body (steel 7850 kg/m3, nylon
1150, copper 8960; mu 0.5 / 0.4) starting `gap` (2 mm) above the mouth, offset `dx` across x. It falls under gravity
for SETTLE_S, then a world-frame press (PhysxForceAPI, the hand) ramps from 0 to its force over RAMP_S and holds:
a hand pressing, not a hammer. The SLAM cases apply the full force from t = 0 across the gap (the part meets the
lead-in at ~1 m/s, 4-7 mm per step): the honest limit. Blocks (BLOCKS): A = the kit's colliders (contactOffset 1 mm,
restOffset 0), B = PhysX's defaults (nothing authored), C = A + CCD on the part (what tasks.kit.build authors).

Each case reports at the end: depth (the part's leading face below the mouth, m), lateral offset, tilt, speed, and
entered = insertion.entered (past the chamfer + 1 mm, inside the hole, not tipped over). A free-air part checks the
force is applied (its fall in 0.1 s vs (g + F/m) t^2 / 2).
Steps PhysX directly (simulate / fetch_results), no rendering. No limits anywhere.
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

from tasks.kit import insertion as I  # noqa: E402
from tasks.kit.stage import lab_parts  # noqa: E402

STEEL = 7850.0
COPPER = 8960.0
NYLON = 1150.0


# (tag, kit contact/rest offsets authored, (solver position, velocity) iterations on the part or None = default, what)
# (run 2, Nov 23 17:58Z: 32/4 and 64/8 solver iterations changed no case by more than 0.6 mm: dropped)
BLOCKS = [
    ("A", True, None, False, "kit colliders: contactOffset 1 mm, restOffset 0"),
    ("B", False, None, False, "PhysX defaults (no offsets authored)"),
    ("C", True, None, True, "kit colliders + CCD on the part (physxRigidBody:enableCCD)"),
]
SETTLE_S, RAMP_S = 0.5, 0.5   # gravity only, then the press ramps from 0 to its force (a hand pressing, not a hammer)


def cases() -> list[dict]:
    P, C, B = I.PEG, I.CONNECTOR, I.BUSBAR
    out = []

    def add(name, fit, *, dx=0.0, force=5.0, rho=STEEL, expect, gap=0.002, ramp=True):
        out.append({"name": name, "fit": fit, "dx": dx, "force": force, "rho": rho, "expect": expect, "gap": gap,
                    "ramp": ramp})

    # the brief's two: +0.5 enters, -0.5 does not
    add("peg +0.50 mm aligned, gravity only", P.with_clearance(0.0005), force=0.0, expect="enter")
    add("peg +0.50 mm aligned, 5 N", P.with_clearance(0.0005), expect="enter")
    add("peg -0.50 mm aligned, 5 N", P.with_clearance(-0.0005), expect="stop")
    add("peg -0.50 mm aligned, 50 N", P.with_clearance(-0.0005), force=50.0, expect="stop")
    # finer
    add("peg +0.20 mm aligned, 5 N", P.with_clearance(0.0002), expect="enter")
    add("peg +0.10 mm aligned, 5 N", P.with_clearance(0.0001), expect="enter")
    add("peg -0.10 mm aligned, 20 N", P.with_clearance(-0.0001), force=20.0, expect="stop")
    add("peg -0.20 mm aligned, 20 N", P.with_clearance(-0.0002), force=20.0, expect="stop")
    # the chamfer captures an offset start; a sharp edge does not
    add("peg +0.50 mm, 1.0 mm off, chamfer 2 mm, 5 N", P.with_clearance(0.0005), dx=0.001, expect="enter")
    add("peg +0.50 mm, 1.8 mm off, chamfer 2 mm, 5 N", P.with_clearance(0.0005), dx=0.0018, expect="enter")
    add("peg +0.50 mm, 1.0 mm off, sharp edge, 5 N", P.with_clearance(0.0005, chamfer=0.0), dx=0.001, expect="stop")
    add("peg +0.50 mm, 3.0 mm off, chamfer 2 mm, 5 N", P.with_clearance(0.0005), dx=0.003, expect="stop")
    # connector body into its shroud, busbar on edge into its slot
    add("connector +0.40 mm, 5 N", C, rho=NYLON, expect="enter")
    add("connector -0.50 mm, 20 N", C.with_clearance(-0.0005), rho=NYLON, force=20.0, expect="stop")
    add("busbar +0.60 mm slot, 5 N", B, rho=COPPER, expect="enter")
    add("busbar -0.50 mm slot, 20 N", B.with_clearance(0.0012, cy=-0.0005), rho=COPPER, force=20.0, expect="stop")
    # a slam: the full force from t = 0 across the 2 mm gap (the part hits the chamfer at ~1 m/s, 4-7 mm per step)
    add("SLAM peg -0.50 mm, 50 N from 2 mm", P.with_clearance(-0.0005), force=50.0, expect="stop", ramp=False)
    add("SLAM connector -0.50 mm, 20 N from 2 mm", C.with_clearance(-0.0005), rho=NYLON, force=20.0, expect="stop",
        ramp=False)
    return out


def build(stage, Gf, Sdf, UsdGeom, UsdPhysics, UsdShade, cs: list[dict], authored: bool, y0: float, tag: str,
          iters: tuple[int, int] | None = None, ccd: bool = False):
    mat = UsdShade.Material.Define(stage, f"/World/Mat_{tag}")
    pm = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
    pm.CreateStaticFrictionAttr(0.5)
    pm.CreateDynamicFrictionAttr(0.4)
    pm.CreateRestitutionAttr(0.0)

    def collider(prim):
        UsdPhysics.CollisionAPI.Apply(prim)
        UsdShade.MaterialBindingAPI.Apply(prim).Bind(mat, UsdShade.Tokens.weakerThanDescendants, "physics")
        if authored:
            prim.AddAppliedSchema("PhysxCollisionAPI")
            prim.CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float, custom=True).Set(I.CONTACT_OFFSET_M)
            prim.CreateAttribute("physxCollision:restOffset", Sdf.ValueTypeNames.Float, custom=True).Set(I.REST_OFFSET_M)

    def cube(path, size, at, rpy=(0, 0, 0)):
        c = UsdGeom.Cube.Define(stage, path)
        c.CreateSizeAttr(1.0)
        xf = UsdGeom.Xformable(c.GetPrim())
        xf.AddTranslateOp().Set(Gf.Vec3d(*[float(v) for v in at]))
        xf.AddRotateXYZOp().Set(Gf.Vec3f(*[float(v) for v in rpy]))
        xf.AddScaleOp().Set(Gf.Vec3f(*[float(v) for v in size]))
        collider(c.GetPrim())
        return c

    rec = []
    for k, c in enumerate(cs):
        f = c["fit"]
        x = 0.3 * k
        root = f"/World/{tag}_{k:02d}"
        UsdGeom.Xform.Define(stage, root)
        mouth_z = 0.1
        sk = UsdGeom.Xform.Define(stage, f"{root}/socket")
        sk.AddTranslateOp().Set(Gf.Vec3d(x, y0, mouth_z))
        for j, bx in enumerate(I.socket_boxes(f)):
            cube(f"{root}/socket/b{j:02d}", bx["size"], bx["at"], bx["rpy_deg"])
        px, py, pz = f.part
        part = UsdGeom.Xform.Define(stage, f"{root}/part")
        z0 = mouth_z + c["gap"] + pz / 2
        part.AddTranslateOp().Set(Gf.Vec3d(x + c["dx"], y0, z0))
        part.AddOrientOp().Set(Gf.Quatf(1.0, 0.0, 0.0, 0.0))
        pp = part.GetPrim()
        UsdPhysics.RigidBodyAPI.Apply(pp)
        m = c["rho"] * px * py * pz
        ma = UsdPhysics.MassAPI.Apply(pp)
        ma.CreateMassAttr(m)
        if ccd:
            pp.AddAppliedSchema("PhysxRigidBodyAPI")
            pp.CreateAttribute("physxRigidBody:enableCCD", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
        if iters:
            pp.AddAppliedSchema("PhysxRigidBodyAPI")
            pp.CreateAttribute("physxRigidBody:solverPositionIterationCount", Sdf.ValueTypeNames.Int, custom=True).Set(int(iters[0]))
            pp.CreateAttribute("physxRigidBody:solverVelocityIterationCount", Sdf.ValueTypeNames.Int, custom=True).Set(int(iters[1]))
        cube(f"{root}/part/c", (px, py, pz), (0, 0, 0))
        if c["force"]:
            pp.AddAppliedSchema("PhysxForceAPI")
            pp.CreateAttribute("physxForce:force", Sdf.ValueTypeNames.Float3, custom=True).Set(
                Gf.Vec3f(0, 0, 0 if c["ramp"] else -float(c["force"])))
            pp.CreateAttribute("physxForce:worldFrameEnabled", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
            pp.CreateAttribute("physxForce:mode", Sdf.ValueTypeNames.Token, custom=True).Set("force")
            pp.CreateAttribute("physxForce:forceEnabled", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
        rec.append({"case": c, "part": f"{root}/part", "mouth": (x, y0, mouth_z), "mass": m})
    # the free-air probe: the force is applied (fall in 0.1 s = (g + F/m) t^2 / 2)
    probe = UsdGeom.Xform.Define(stage, f"/World/{tag}_probe")
    probe.AddTranslateOp().Set(Gf.Vec3d(-0.4, y0, 1.0))
    probe.AddOrientOp().Set(Gf.Quatf(1.0, 0.0, 0.0, 0.0))
    pp = probe.GetPrim()
    UsdPhysics.RigidBodyAPI.Apply(pp)
    UsdPhysics.MassAPI.Apply(pp).CreateMassAttr(0.157)
    cube(f"/World/{tag}_probe/c", (0.02, 0.02, 0.05), (0, 0, 0))
    pp.AddAppliedSchema("PhysxForceAPI")
    pp.CreateAttribute("physxForce:force", Sdf.ValueTypeNames.Float3, custom=True).Set(Gf.Vec3f(0, 0, -5.0))
    pp.CreateAttribute("physxForce:worldFrameEnabled", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
    pp.CreateAttribute("physxForce:mode", Sdf.ValueTypeNames.Token, custom=True).Set("force")
    pp.CreateAttribute("physxForce:forceEnabled", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
    return rec, f"/World/{tag}_probe"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=float, default=2.0)
    a = ap.parse_args()

    cld, phys = lab_parts(Path(a.lab))
    txt = ("#usda 1.0\n(\n    defaultPrim = \"World\"\n    kilogramsPerUnit = 1\n    metersPerUnit = 1\n"
           "    upAxis = \"Z\"\n)\n\ndef Xform \"World\"\n{\n    " + phys + "\n}\n")
    tmp = Path(tempfile.mkdtemp(prefix="insphys_")) / "stage.usda"
    tmp.write_text(txt)

    from isaacsim import SimulationApp  # noqa: PLC0415
    app = SimulationApp({"headless": True})
    import numpy as np  # noqa: PLC0415
    import omni.physx  # noqa: PLC0415
    import omni.usd  # noqa: PLC0415
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade  # noqa: PLC0415

    ctx = omni.usd.get_context()
    ctx.open_stage(str(tmp))
    for _ in range(20):
        app.update()
    st = ctx.get_stage()
    sc = st.GetPrimAtPath("/World/PhysicsScene")
    scene = {n: (sc.GetAttribute(n).Get() if sc.GetAttribute(n) else None) for n in (
        "physxScene:enableGPUDynamics", "physxScene:broadphaseType", "physxScene:collisionSystem",
        "physxScene:solverType", "physxScene:timeStepsPerSecond", "physxScene:frictionType", "physxScene:enableCCD")}
    floor = UsdGeom.Cube.Define(st, "/World/floor")
    floor.CreateSizeAttr(1.0)
    fx = UsdGeom.Xformable(floor.GetPrim())
    fx.AddTranslateOp().Set(Gf.Vec3d(2.0, 0.0, -0.05))
    fx.AddScaleOp().Set(Gf.Vec3f(8.0, 3.0, 0.1))
    UsdPhysics.CollisionAPI.Apply(floor.GetPrim())
    cs = cases()
    blocks = {}
    for i, (tag, authored, iters, ccd, what) in enumerate(BLOCKS):
        rec, probe = build(st, Gf, Sdf, UsdGeom, UsdPhysics, UsdShade, cs, authored, 0.6 * i, tag, iters, ccd)
        blocks[tag] = {"rec": rec, "probe": probe, "what": what}
    for _ in range(5):
        app.update()

    def pose(path):
        m = UsdGeom.Xformable(st.GetPrimAtPath(path)).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        T = np.array(m, float).T   # USD row-vector -> column convention
        return T

    hz = int(scene["physxScene:timeStepsPerSecond"] or 60)
    dt = 1.0 / hz
    simi = omni.physx.get_physx_simulation_interface()
    simi.attach_stage(ctx.get_stage_id())
    allrec = [r for b in blocks.values() for r in b["rec"]]
    probes = [b["probe"] for b in blocks.values()]
    prev = {r["part"]: pose(r["part"])[:3, 3].copy() for r in allrec}
    zprobe0 = {p: pose(p)[2, 3] for p in probes}
    n = int(round(a.seconds * hz))
    probe_fall = {}
    t0 = time.time()
    ramped = [(st.GetPrimAtPath(r["part"]).GetAttribute("physxForce:force"), float(r["case"]["force"]))
              for r in allrec if r["case"]["force"] and r["case"]["ramp"]]
    for k in range(n):
        t = k * dt
        if SETTLE_S <= t <= SETTLE_S + RAMP_S + 2 * dt:
            fr = min(1.0, (t - SETTLE_S) / RAMP_S)
            for at, F in ramped:
                at.Set(Gf.Vec3f(0.0, 0.0, -F * fr))
        simi.simulate(dt, k * dt)
        simi.fetch_results()
        if k + 1 == int(round(0.1 * hz)):
            probe_fall = {p: zprobe0[p] - pose(p)[2, 3] for p in probes}
        if k == n - 2:
            prev = {r["part"]: pose(r["part"])[:3, 3].copy() for r in allrec}
    wall = time.time() - t0
    try:
        simi.detach_stage()
    except Exception:  # noqa: BLE001
        pass

    def report(rec):
        rows = []
        for r in rec:
            c, f = r["case"], r["case"]["fit"]
            T = pose(r["part"])
            m = I.measure(f, T, r["mouth"], 0.0)
            v = float(np.linalg.norm(T[:3, 3] - prev[r["part"]]) / dt)
            entered = I.entered(f, m)
            rows.append({"case": c["name"], "fit": f.name, "clearance_mm": round(f.clearance * 1000, 3),
                         "clearance_y_mm": None if f.clearance_y is None else round(f.clearance_y * 1000, 3),
                         "chamfer_mm": f.chamfer * 1000, "hole_depth_mm": f.depth * 1000, "dx_mm": c["dx"] * 1000,
                         "press_N": c["force"], "mass_kg": round(r["mass"], 4),
                         "depth_mm": round(m["depth"] * 1000, 3), "lateral_mm": round(m["lateral"] * 1000, 3),
                         "tilt_deg": round(m["tilt_deg"], 3), "speed_mm_s": round(v * 1000, 3),
                         "entered": bool(entered), "expect": c["expect"],
                         "pass": bool(entered) == (c["expect"] == "enter")})
        return rows

    g = 9.81
    out = {"scene": {k: (v if isinstance(v, (bool, int, float, str)) or v is None else str(v)) for k, v in scene.items()},
           "seconds": a.seconds, "steps": n, "wall_s": round(wall, 2),
           "blocks": {t: b["what"] for t, b in blocks.items()},
           "force_probe": {"expected_fall_mm_0.1s": round(0.5 * (g + 5.0 / 0.157) * 0.1 ** 2 * 1000, 2),
                           "gravity_only_fall_mm_0.1s": round(0.5 * g * 0.1 ** 2 * 1000, 2),
                           **{t: round(float(probe_fall.get(b["probe"], float("nan"))) * 1000, 2) for t, b in blocks.items()}}}
    for t, b in blocks.items():
        out[t] = report(b["rec"])
        out[f"{t}_pass"] = all(r["pass"] for r in out[t])
    Path(a.out).write_text(json.dumps(out, indent=1))
    for blk in blocks:
        print(f"== block {blk}: {out['blocks'][blk]}", flush=True)
        for r in out[blk]:
            print(f"  {'ok ' if r['pass'] else 'BAD'} {r['case']:48s} depth {r['depth_mm']:7.3f} mm  lat {r['lateral_mm']:6.3f}"
                  f"  tilt {r['tilt_deg']:6.2f}  v {r['speed_mm_s']:7.2f} mm/s  entered={r['entered']}", flush=True)
    print("force probe", out["force_probe"], flush=True)
    print("RESULT", json.dumps({f"{t}_pass": out[f"{t}_pass"] for t in blocks}), flush=True)
    app.close()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
