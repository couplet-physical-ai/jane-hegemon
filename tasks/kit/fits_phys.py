"""The physics check of the first-time fit classes (tasks/kit/fits.py) on Isaac, box side, like insertion_phys.py:

    source ~/isaaclab3/env.sh; cd <lab tree>; PYTHONPATH=<bundle> python -m tasks.kit.fits_phys --lab <lab tree> --out r.json

The lab's own /World/PhysicsScene (tasks.kit.stage.lab_parts), the kit's collider settings (contactOffset 1 mm,
restOffset 0, CCD on the part). Every force ramps like a hand (0.5 s), never a slam.
- Keyed: the keyed part (body + rib, two box colliders) over the keyway bore, 2 mm above the mouth, pressed down
  (5 N, 20 N) at the right yaw (enters to the floor) and at 90 / 180 / 270 degrees (stops on the rib, ~10 mm deep).
- Sideways: the receptacle turned to a horizontal axis (mouth facing -x). The part starts 1 mm into the lead-in, its
  weight carried by an upward force (the hand) and pushed along +x (3 N; 20 N against interference); an offset start
  1.5 mm low (the lead-in centres it); and after the push the hand's forces drop to zero: the part must stay seated
  (only gravity: no fall out, tilt within the clearance).
Reports depth, lateral offset, tilt and roll/yaw (fits.measure_axis) per case and pass = entered/stopped as expected.
No limits anywhere.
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

from tasks.kit import fits as FT  # noqa: E402
from tasks.kit import insertion as I  # noqa: E402
from tasks.kit.stage import lab_parts  # noqa: E402

NYLON = 1150.0
STEEL = 7850.0
SETTLE_S, RAMP_S = 0.3, 0.5

KEYED = I.Fit("keyed", (0.020, 0.020, 0.050), 0.0005, 0.025, chamfer=0.003, wall=0.020, symmetry_deg=360.0)
KEY = {"w": 0.008, "d": 0.005, "lift": 0.010, "slot_w": 0.009, "slot_d": 0.006}   # the rib on the part, the notch
SIDE = I.Fit("side", (0.016, 0.016, 0.050), 0.0005, 0.020, chamfer=0.0025, wall=0.012, symmetry_deg=90.0)
SIDE_RPY = (0.0, -90.0, 0.0)


def cases() -> list[dict]:
    out = []
    for yaw, F, exp in ((0, 5.0, "enter"), (0, 20.0, "enter"), (90, 20.0, "stop"), (180, 5.0, "stop"),
                        (180, 20.0, "stop"), (270, 20.0, "stop"), (3, 5.0, "enter")):
        out.append({"name": f"keyed yaw {yaw} deg, {F:.0f} N down", "kind": "keyed", "yaw": yaw, "force": F,
                    "expect": exp, "fit": KEYED, "rho": STEEL})
    for c, dz, F, exp, drop in ((0.0005, 0.0, 3.0, "enter", True), (0.0005, -0.0015, 3.0, "enter", True),
                                (0.0005, 0.0015, 3.0, "enter", False), (-0.0003, 0.0, 20.0, "stop", False),
                                (0.0002, 0.0, 5.0, "enter", True), (0.0010, 0.0, 3.0, "enter", True),
                                (0.0010, -0.0015, 3.0, "enter", True)):
        out.append({"name": f"sideways {1e3 * c:+.1f} mm, {1e3 * dz:+.1f} mm off in z, {F:.0f} N along +x"
                            + (", then let go" if drop else ""),
                    "kind": "side", "fit": SIDE.with_clearance(c), "dz": dz, "force": F, "expect": exp, "drop": drop,
                    "rho": NYLON})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=float, default=2.5)
    a = ap.parse_args()

    cld, phys = lab_parts(Path(a.lab))
    txt = ("#usda 1.0\n(\n    defaultPrim = \"World\"\n    kilogramsPerUnit = 1\n    metersPerUnit = 1\n"
           "    upAxis = \"Z\"\n)\n\ndef Xform \"World\"\n{\n    " + phys + "\n}\n")
    tmp = Path(tempfile.mkdtemp(prefix="fitsphys_")) / "stage.usda"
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
    mat = UsdShade.Material.Define(st, "/World/Mat")
    pm = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
    pm.CreateStaticFrictionAttr(0.5)
    pm.CreateDynamicFrictionAttr(0.4)
    pm.CreateRestitutionAttr(0.0)

    def collider(prim):
        UsdPhysics.CollisionAPI.Apply(prim)
        UsdShade.MaterialBindingAPI.Apply(prim).Bind(mat, UsdShade.Tokens.weakerThanDescendants, "physics")
        prim.AddAppliedSchema("PhysxCollisionAPI")
        prim.CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float, custom=True).Set(I.CONTACT_OFFSET_M)
        prim.CreateAttribute("physxCollision:restOffset", Sdf.ValueTypeNames.Float, custom=True).Set(I.REST_OFFSET_M)

    def cube(path, size, at, rpy=(0, 0, 0)):
        c = UsdGeom.Cube.Define(st, path)
        c.CreateSizeAttr(1.0)
        xf = UsdGeom.Xformable(c.GetPrim())
        xf.AddTranslateOp().Set(Gf.Vec3d(*[float(v) for v in at]))
        R = I._rot(rpy)
        # XYZ rotate op = Rx then Ry then Rz applied (R = Rz Ry Rx): the kit's rpy convention
        xf.AddRotateXYZOp().Set(Gf.Vec3f(*[float(v) for v in I.rpy_of(R)]))
        xf.AddScaleOp().Set(Gf.Vec3f(*[float(v) for v in size]))
        collider(c.GetPrim())

    def quat(R):
        q = Gf.Matrix3d(*[float(v) for v in np.asarray(R).T.reshape(-1)]).ExtractRotation().GetQuat()
        return Gf.Quatf(float(q.GetReal()), *[float(v) for v in q.GetImaginary()])

    floor = UsdGeom.Cube.Define(st, "/World/floor")
    floor.CreateSizeAttr(1.0)
    fx = UsdGeom.Xformable(floor.GetPrim())
    fx.AddTranslateOp().Set(Gf.Vec3d(2.0, 0.0, -0.05))
    fx.AddScaleOp().Set(Gf.Vec3f(8.0, 3.0, 0.1))
    UsdPhysics.CollisionAPI.Apply(floor.GetPrim())

    cs = cases()
    rec = []
    for k, c in enumerate(cs):
        f = c["fit"]
        x = 0.3 * k
        root = f"/World/c{k:02d}"
        UsdGeom.Xform.Define(st, root)
        if c["kind"] == "keyed":
            mouth = np.array([x, 0.0, 0.1])
            rpy_s = (0.0, 0.0, 0.0)
            boxes = FT.keyed_socket_boxes(f, KEY["slot_w"], KEY["slot_d"])
        else:
            mouth = np.array([x, 0.0, 0.15])
            rpy_s = SIDE_RPY
            boxes = I.socket_boxes(f)
        Rs = I._rot(rpy_s)
        for j, bx in enumerate(boxes):
            p = mouth + Rs @ np.asarray(bx["at"], float)
            cube(f"{root}/s{j:02d}", bx["size"], p, I.rpy_of(Rs @ I._rot(bx["rpy_deg"])))
        part = UsdGeom.Xform.Define(st, f"{root}/part")
        px, py, pz = f.part
        if c["kind"] == "keyed":
            Rp = I._rot((0, 0, c["yaw"]))
            p0 = mouth + np.array([0, 0, 0.002 + pz / 2])
            vol = px * py * pz + KEY["d"] * KEY["w"] * (pz - KEY["lift"])
        else:
            Rp = np.eye(3)   # the part lies along its local x (modelled lying): along the hole's axis (+x in)
            p0 = mouth + np.array([-(pz / 2 - 0.001), 0.0, c["dz"]])
            vol = px * py * pz
        part.AddTranslateOp().Set(Gf.Vec3d(*[float(v) for v in p0]))
        part.AddOrientOp().Set(quat(Rp))
        pp = part.GetPrim()
        UsdPhysics.RigidBodyAPI.Apply(pp)
        m = c["rho"] * vol
        UsdPhysics.MassAPI.Apply(pp).CreateMassAttr(m)
        pp.AddAppliedSchema("PhysxRigidBodyAPI")
        pp.CreateAttribute("physxRigidBody:enableCCD", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
        if c["kind"] == "keyed":
            cube(f"{root}/part/body", (px, py, pz), (0, 0, 0))
            cube(f"{root}/part/key", (KEY["d"], KEY["w"], pz - KEY["lift"]), (px / 2 + KEY["d"] / 2, 0, KEY["lift"] / 2))
        else:
            cube(f"{root}/part/body", (pz, px, py), (0, 0, 0))
        pp.AddAppliedSchema("PhysxForceAPI")
        fa = pp.CreateAttribute("physxForce:force", Sdf.ValueTypeNames.Float3, custom=True)
        fa.Set(Gf.Vec3f(0, 0, 0))
        pp.CreateAttribute("physxForce:worldFrameEnabled", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
        pp.CreateAttribute("physxForce:mode", Sdf.ValueTypeNames.Token, custom=True).Set("force")
        pp.CreateAttribute("physxForce:forceEnabled", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
        rec.append({"case": c, "part": f"{root}/part", "mouth": mouth, "rpy": rpy_s, "mass": m, "attr": fa})
    for _ in range(5):
        app.update()

    def pose(path):
        M = UsdGeom.Xformable(st.GetPrimAtPath(path)).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        return np.array(M, float).T

    sc = st.GetPrimAtPath("/World/PhysicsScene")
    hz = int((sc.GetAttribute("physxScene:timeStepsPerSecond").Get() if sc.GetAttribute("physxScene:timeStepsPerSecond") else 60) or 60)
    dt = 1.0 / hz
    simi = omni.physx.get_physx_simulation_interface()
    simi.attach_stage(ctx.get_stage_id())
    n = int(round(a.seconds * hz))
    g = 9.81
    t_drop = SETTLE_S + RAMP_S + 0.6
    mid = {}
    t0 = time.time()
    for k in range(n):
        t = k * dt
        for r in rec:
            c = r["case"]
            fr = min(1.0, max(0.0, (t - SETTLE_S) / RAMP_S))
            if c["kind"] == "keyed":
                v = (0.0, 0.0, -c["force"] * fr)
            else:   # the hand carries the weight from the start and pushes along +x (ramped); a let-go drops both
                if c["drop"] and t >= t_drop:
                    v = (0.0, 0.0, 0.0)
                else:
                    v = (c["force"] * fr, 0.0, r["mass"] * g)
            r["attr"].Set(Gf.Vec3f(*[float(u) for u in v]))
        simi.simulate(dt, t)
        simi.fetch_results()
        if abs(t - (t_drop - dt)) < dt / 2:
            for r in rec:
                if r["case"]["kind"] == "side":
                    mid[r["part"]] = FT.measure_axis(r["case"]["fit"], pose(r["part"]), r["mouth"], r["rpy"], "x")
    wall = time.time() - t0
    rows = []
    for r in rec:
        c, f = r["case"], r["case"]["fit"]
        T = pose(r["part"])
        if c["kind"] == "keyed":
            m = FT.measure_axis(f, T, r["mouth"], r["rpy"], "z")
        else:
            m = FT.measure_axis(f, T, r["mouth"], r["rpy"], "x")
        ent = bool(I.entered(f, m) and m["depth"] >= f.depth - 0.001)
        row = {"case": c["name"], "expect": c["expect"], "mass_kg": round(r["mass"], 4),
               "depth_mm": round(1e3 * m["depth"], 3), "lateral_mm": round(1e3 * m["lateral"], 3),
               "tilt_deg": round(m["tilt_deg"], 3), "yaw_err_deg": round(m["yaw_err_deg"], 2),
               "seated": ent, "pass": ent == (c["expect"] == "enter")}
        if r["part"] in mid:
            row["before_let_go_depth_mm"] = round(1e3 * mid[r["part"]]["depth"], 3)
        rows.append(row)
    out = {"hz": hz, "seconds": a.seconds, "wall_s": round(wall, 2), "rows": rows, "pass": all(r["pass"] for r in rows)}
    Path(a.out).write_text(json.dumps(out, indent=1))
    for r in rows:
        print(f"  {'ok ' if r['pass'] else 'BAD'} {r['case']:62s} depth {r['depth_mm']:7.3f}  lat {r['lateral_mm']:6.3f}"
              f"  tilt {r['tilt_deg']:6.2f}  yaw {r['yaw_err_deg']:6.2f}  seated={r['seated']}"
              + (f"  (held: {r['before_let_go_depth_mm']})" if "before_let_go_depth_mm" in r else ""), flush=True)
    print("RESULT", json.dumps({"pass": out["pass"]}), flush=True)
    app.close()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
