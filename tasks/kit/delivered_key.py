"""Box reproductions for the delivered-load read-back on a bar jammed in a slot (jh-l12-delivered2, Nov 29).

    source ~/isaaclab3/env.sh; PYTHONPATH=<bundle> python -m tasks.kit.delivered_key --lab <lab tree> --out result.json \
        [--hz 480] [--iters 64] [--flag 1] [--cpu]

Question: a KNOWN PhysxForceAPI torque (force mode, world frame) on a bar that sits static in a slot. Does
tasks/kit/delivered.py read the torque (the contacts carry minus it), and does PhysX apply it in full? Every case has a
known answer, written here before any run:
  (a) a FREE bar in the air, gravity off: torque 3 N m about x -> I dw/dt = 3 N m (the hand itself, no contacts).
  (b) the bar in a slot of a STATIC block (static colliders), torque 0.6 / 1.5 / 3 N m about the slot axis (x), then
      3 N m with a 15 N push along x into the slot's end stop -> static; delivered = the torque (ratio 1.00).
  (c) the same slot with its walls on ARTICULATION LINKS: a fixed-base articulation, the case link (end stop) fixed to
      the world, the plug link (the slot's four walls) on a revolute about x held by a stiff position drive, and three
      pin links on prismatic DOFs pressed down on the bar's top edge by drives (~1 N each): the padlock's key case.
  (d) many contacts: the bar a compound of 4 blade segments and 5 teeth, the plug's walls in 5 segments each, 4 pins,
      the 15 N push on throughout (the key's push).
Each bar is a rigid body (as the padlock key); its contact report is read once per step, shared by delivered.py and an
independent count here (headers, points, anchors, headers without anchors, by the other actor's kind; the contact moment
about the slot axis from the normal points and from the anchors apart; the momentum residual against the KNOWN torque).
Scene: the lab's /World/PhysicsScene verbatim (tasks.kit.stage.lab_parts) with timeStepsPerSecond = --hz, the position
iterations = --iters (min = max) and physxScene:enableExternalForcesEveryIteration = --flag (the lab server's solver
flag). --cpu: CPU dynamics + MBP broadphase (a discriminator only). Measurement only: no limit or clamp anywhere.
"""
from __future__ import annotations

import argparse
import json
import math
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

# slot geometry (m): axis x; the bar's section t (y) x w (z); the slot's width W (y); jam angle: (w/2) sin + (t/2) cos = W/2
BAR_L, BAR_T, BAR_W = 0.040, 0.002, 0.012
SLOT_W, SLOT_L, WALL = 0.003, 0.050, 0.003
BAR_M = 0.02


def jam_angle() -> float:
    lo, hi = 0.0, 0.5
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if (BAR_W / 2) * math.sin(mid) + (BAR_T / 2) * math.cos(mid) > SLOT_W / 2:
            hi = mid
        else:
            lo = mid
    return lo


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--hz", type=int, default=480)
    ap.add_argument("--iters", type=int, default=64)
    ap.add_argument("--flag", type=int, default=1)
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--cases", default="abcd")
    ap.add_argument("--phase-s", type=float, default=0.4)
    ap.add_argument("--bar-offset", type=float, default=0.001, help="the bar colliders' contact offset (m)")
    ap.add_argument("--hand", default="none", choices=["none", "d6"],
                    help="d6: each slot bar held by a D6 'hand' to the room (the padlock probe's): frame on the bar's end on "
                         "the slot axis, X = the axis; all six DOFs free with drives; transX pushes the bar into the slot "
                         "(stiffness 2000 N/m, target 7.5 mm deeper: 15 N against the end stop), the others zero but rotX's "
                         "damping (--hand-rot-damp, USD per degree)")
    ap.add_argument("--hand-rot-damp", type=float, default=0.01 * math.pi / 180.0)
    ap.add_argument("--hand-push-k", type=float, default=2000.0)
    ap.add_argument("--grip", action="store_true", help="(e) the bottle probe's D6 grip on each cap from a kinematic wrist")
    a = ap.parse_args()

    _, phys = lab_parts(Path(a.lab))
    phys = re.sub(r"(physxScene:timeStepsPerSecond = )\d+", rf"\g<1>{int(a.hz)}", phys)
    phys = re.sub(r"(physxScene:(?:min|max)PositionIterationCount = )\d+", rf"\g<1>{int(a.iters)}", phys)
    txt = ("#usda 1.0\n(\n    defaultPrim = \"World\"\n    kilogramsPerUnit = 1\n    metersPerUnit = 1\n"
           "    upAxis = \"Z\"\n)\n\ndef Xform \"World\"\n{\n    " + phys + "\n}\n")
    tmp = Path(tempfile.mkdtemp(prefix="delkey_")) / "stage.usda"
    tmp.write_text(txt)

    from isaacsim import SimulationApp  # noqa: PLC0415
    app = SimulationApp({"headless": True})
    import carb  # noqa: PLC0415
    import omni.physx  # noqa: PLC0415
    import omni.usd  # noqa: PLC0415
    from pxr import Gf, PhysicsSchemaTools, Sdf, UsdGeom, UsdPhysics, UsdShade  # noqa: PLC0415

    ctx = omni.usd.get_context()
    ctx.open_stage(str(tmp))
    for _ in range(20):
        app.update()
    st = ctx.get_stage()
    sc = st.GetPrimAtPath("/World/PhysicsScene")
    sc.CreateAttribute("physxScene:enableExternalForcesEveryIteration", Sdf.ValueTypeNames.Bool, custom=True).Set(bool(a.flag))
    if a.cpu:
        sc.GetAttribute("physxScene:enableGPUDynamics").Set(False)
        sc.GetAttribute("physxScene:broadphaseType").Set("MBP")
    scene_attrs = {p.GetName(): (str(p.Get()) if p.Get() is not None else None) for p in sc.GetAttributes()}

    mat = UsdShade.Material.Define(st, "/World/Mat")
    pm = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
    pm.CreateStaticFrictionAttr(0.5)
    pm.CreateDynamicFrictionAttr(0.5)
    pm.CreateRestitutionAttr(0.0)

    def collider(prim):
        UsdPhysics.CollisionAPI.Apply(prim)
        UsdShade.MaterialBindingAPI.Apply(prim).Bind(mat, UsdShade.Tokens.weakerThanDescendants, "physics")

    def cube(path, size, at, rot_x_deg=0.0):
        c = UsdGeom.Cube.Define(st, path)
        c.CreateSizeAttr(1.0)
        xf = UsdGeom.Xformable(c.GetPrim())
        xf.AddTranslateOp().Set(Gf.Vec3d(*[float(v) for v in at]))
        if rot_x_deg:
            xf.AddRotateXOp().Set(float(rot_x_deg))
        xf.AddScaleOp().Set(Gf.Vec3f(*[float(v) for v in size]))
        collider(c.GetPrim())
        return c

    def rbody(path, at, mass=None, rot_x_deg=0.0, gravity=True, inertia=None):
        x = UsdGeom.Xform.Define(st, path)
        x.AddTranslateOp().Set(Gf.Vec3d(*[float(v) for v in at]))
        hr = math.radians(rot_x_deg) / 2
        x.AddOrientOp().Set(Gf.Quatf(math.cos(hr), math.sin(hr), 0.0, 0.0))
        p = x.GetPrim()
        UsdPhysics.RigidBodyAPI.Apply(p)
        if mass is not None:
            ma = UsdPhysics.MassAPI.Apply(p)
            ma.CreateMassAttr(float(mass))
            if inertia is not None:
                ma.CreateDiagonalInertiaAttr(Gf.Vec3f(*inertia))
        p.AddAppliedSchema("PhysxRigidBodyAPI")
        p.CreateAttribute("physxRigidBody:maxAngularVelocity", Sdf.ValueTypeNames.Float, custom=True).Set(1e8)
        p.CreateAttribute("physxRigidBody:sleepThreshold", Sdf.ValueTypeNames.Float, custom=True).Set(0.0)
        p.CreateAttribute("physxRigidBody:linearDamping", Sdf.ValueTypeNames.Float, custom=True).Set(0.0)
        p.CreateAttribute("physxRigidBody:angularDamping", Sdf.ValueTypeNames.Float, custom=True).Set(0.0)
        if not gravity:
            p.CreateAttribute("physxRigidBody:disableGravity", Sdf.ValueTypeNames.Bool, custom=True).Set(True)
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

    th = jam_angle()
    th_deg = math.degrees(th) - 0.05
    # the rotated bar's lowest point: the slot floor just under it
    zlow = (BAR_W / 2) * math.cos(th) + (BAR_T / 2) * math.sin(th)
    floor_top = -(zlow + 0.00005)
    ceil_bot = BAR_W / 2 + 0.004          # room for the pins above the bar
    bars, cases = {}, {}

    # (a) the free bar, gravity off: a larger bar so 3 N m does not spin it past any rate (I_xx = m (y^2 + z^2) / 12)
    if "a" in a.cases:
        p = rbody("/World/A/bar", (0.0, -1.0, 2.0), mass=1.0, gravity=False)
        cube("/World/A/bar/c", (0.10, 0.05, 0.05), (0, 0, 0))
        bars["a"] = (str(p.GetPath()), force_api(p))

    def slot_walls(parent, x0, segs=1, through_link=False):
        """The slot's four walls (and the end stop) as colliders under ``parent`` (prim path), centred at (x0, 0, 0)."""
        L = SLOT_L / segs
        names = []
        for s in range(segs):
            cx = x0 - SLOT_L / 2 + L * (s + 0.5)
            for nm, size, at in (("floor", (L, SLOT_W + 2 * WALL, WALL), (cx, 0.0, floor_top - WALL / 2)),
                                 ("ceil", (L, SLOT_W + 2 * WALL, WALL), (cx, 0.0, ceil_bot + WALL / 2)),
                                 ("wallp", (L, WALL, ceil_bot - floor_top), (cx, SLOT_W / 2 + WALL / 2, (ceil_bot + floor_top) / 2)),
                                 ("walln", (L, WALL, ceil_bot - floor_top), (cx, -SLOT_W / 2 - WALL / 2, (ceil_bot + floor_top) / 2))):
                q = f"{parent}/{nm}{s}"
                cube(q, size, at)
                names.append(q)
        return names

    def offset(c):
        """The bar's colliders: a 1 mm contact offset, so the contacts with the slot's walls exist before the torque
        steps on (a 20 g bar turns ~10 rad in one 480 Hz step under 0.6 N m if no contact is there yet)."""
        pr = c.GetPrim()
        pr.AddAppliedSchema("PhysxCollisionAPI")
        pr.CreateAttribute("physxCollision:contactOffset", Sdf.ValueTypeNames.Float, custom=True).Set(float(a.bar_offset))
        pr.CreateAttribute("physxCollision:restOffset", Sdf.ValueTypeNames.Float, custom=True).Set(0.0)

    def bar_body(path, x0, compound=False):
        p = rbody(path, (x0, 0.0, 0.0), mass=BAR_M, rot_x_deg=th_deg)
        if not compound:
            offset(cube(f"{path}/c", (BAR_L, BAR_T, BAR_W), (0, 0, 0)))
        else:
            for s in range(4):
                offset(cube(f"{path}/b{s}", (BAR_L / 4, BAR_T, BAR_W - 0.002), (-BAR_L / 2 + BAR_L / 8 * (2 * s + 1), 0, -0.001)))
            for s in range(5):
                offset(cube(f"{path}/t{s}", (0.004, BAR_T, 0.002), (-BAR_L / 2 + 0.004 + 0.008 * s, 0, BAR_W / 2 - 0.001)))
        return p

    # (b) static slot
    if "b" in a.cases:
        x0 = 0.0
        walls = slot_walls("/World/B", x0)
        cube("/World/B/stop", (WALL, SLOT_W + 2 * WALL, ceil_bot - floor_top + 2 * WALL),
             (x0 + BAR_L / 2 + 0.0005 + WALL / 2, 0.0, (ceil_bot + floor_top) / 2))
        p = bar_body("/World/B/bar", x0)
        bars["b"] = (str(p.GetPath()), force_api(p))
        cases["b"] = {"walls": walls}

    def lock(tag, x0, segs, compound, n_pins):
        """A fixed-base articulation: case (end stop) fixed to the world; plug (the slot's walls) on a revolute about x
        held by a stiff position drive; pins on prismatic z DOFs pressed on the bar's top edge."""
        root = f"/World/{tag}"
        UsdGeom.Xform.Define(st, root)
        UsdPhysics.ArticulationRootAPI.Apply(st.GetPrimAtPath(root))
        case = rbody(f"{root}/case", (0.0, 0.0, 0.0), mass=0.5)
        cube(f"{root}/case/stop", (WALL, SLOT_W + 2 * WALL, ceil_bot - floor_top + 2 * WALL),
             (x0 + BAR_L / 2 + 0.0005 + WALL / 2, 0.0, (ceil_bot + floor_top) / 2))
        fj = UsdPhysics.FixedJoint.Define(st, f"{root}/fix")
        fj.CreateBody1Rel().SetTargets([case.GetPath()])
        plug = rbody(f"{root}/plug", (0.0, 0.0, 0.0), mass=0.1)
        walls = slot_walls(f"{root}/plug", x0, segs)
        rj = UsdPhysics.RevoluteJoint.Define(st, f"{root}/turn")
        rj.CreateBody0Rel().SetTargets([case.GetPath()])
        rj.CreateBody1Rel().SetTargets([plug.GetPath()])
        rj.CreateAxisAttr("X")
        rj.CreateLocalPos0Attr(Gf.Vec3f(float(x0), 0.0, 0.0))
        rj.CreateLocalPos1Attr(Gf.Vec3f(float(x0), 0.0, 0.0))
        d = UsdPhysics.DriveAPI.Apply(rj.GetPrim(), "angular")
        d.CreateTypeAttr("force")
        d.CreateStiffnessAttr(20.0)        # N m per deg: 3 N m turns the plug ~0.15 deg
        d.CreateDampingAttr(0.05)
        d.CreateTargetPositionAttr(0.0)
        pins = []
        top = (BAR_W / 2) * math.cos(th) + (BAR_T / 2) * math.sin(th)   # the bar's highest corner (approx)
        for i in range(n_pins):
            px = x0 - BAR_L / 2 + BAR_L * (i + 0.5) / n_pins
            pz = top + 0.0015 + 0.0002
            pin = rbody(f"{root}/pin{i}", (px, 0.0, pz), mass=0.001)
            cube(f"{root}/pin{i}/c", (0.0015, 0.0012, 0.003), (0, 0, 0))
            pj = UsdPhysics.PrismaticJoint.Define(st, f"{root}/pinj{i}")
            pj.CreateBody0Rel().SetTargets([plug.GetPath()])
            pj.CreateBody1Rel().SetTargets([pin.GetPath()])
            pj.CreateAxisAttr("Z")
            pj.CreateLocalPos0Attr(Gf.Vec3f(float(px), 0.0, float(pz)))
            pj.CreateLocalPos1Attr(Gf.Vec3f(0.0, 0.0, 0.0))
            dd = UsdPhysics.DriveAPI.Apply(pj.GetPrim(), "linear")
            dd.CreateTypeAttr("force")
            dd.CreateStiffnessAttr(2000.0)   # N/m: target 0.7 mm below its pose -> ~1 N on the bar
            dd.CreateDampingAttr(2.0)
            dd.CreateTargetPositionAttr(-0.0007)
            pins.append(str(pin.GetPath()))
        p = bar_body(f"/World/{tag}bar", x0, compound)
        return str(p.GetPath()), {"walls": walls, "pins": pins, "root": root, "case": str(case.GetPath()),
                                  "plug": str(plug.GetPath())}

    if "c" in a.cases:
        b, info = lock("C", 1.0, 1, False, 3)
        bars["c"] = (b, force_api(st.GetPrimAtPath(b)))
        cases["c"] = info
    if "d" in a.cases:
        b, info = lock("Dk", 2.0, 5, True, 4)
        bars["d"] = (b, force_api(st.GetPrimAtPath(b)))
        cases["d"] = info
    # (e) the opposite-sign case (a screw closure on its thread ridges, pressed): a 22 g "cap" with 8 teeth resting on
    # 8 ridges of a base, pressed 57 N down by PhysxForceAPI; known: contacts = 57 N + m g up, delivered = -57 N.
    # Base variants: K = a KINEMATIC rigid body (the bottle probe's neck), S = static colliders, F = a dynamic body
    # fixed to the room (maximal fixed joint). Optional 'grip' (--grip): a D6 from a kinematic wrist to the cap,
    # translations free, rot drives (swing 5, twist 2 N m/rad, damping 0.02 N m s/rad: the bottle probe's grip).
    caps = {}
    if "e" in a.cases:
        for tag, y0 in (("K", 3.0), ("S", 3.2), ("F", 3.4)):
            base = f"/World/E{tag}/base"
            if tag == "S":
                UsdGeom.Xform.Define(st, base)
            else:
                rbody(base, (0.0, 0.0, 0.0), mass=1.0)
                if tag == "K":
                    st.GetPrimAtPath(base).GetAttribute("physics:kinematicEnabled").Set(True)
                else:
                    fj = UsdPhysics.FixedJoint.Define(st, f"/World/E{tag}/fix")
                    fj.CreateBody1Rel().SetTargets([Sdf.Path(base)])
            for i in range(8):
                cube(f"{base}/r{i}", (0.004, 0.02, 0.004), (4.0 + 0.008 * i, y0, 0.5))
            cp = rbody(f"/World/E{tag}/cap", (4.0 + 0.028, y0, 0.5 + 0.002 + 0.002 + 0.0005), mass=0.022)
            for i in range(8):
                offset(cube(f"/World/E{tag}/cap/t{i}", (0.004, 0.02, 0.004), (-0.028 + 0.008 * i, 0.0, 0.0)))
            cube(f"/World/E{tag}/cap/plate", (0.064, 0.02, 0.002), (0.0, 0.0, 0.003))
            if a.grip:
                w = f"/World/E{tag}/wrist"
                rbody(w, (4.0 + 0.028, y0, 0.56), mass=0.1)
                st.GetPrimAtPath(w).GetAttribute("physics:kinematicEnabled").Set(True)
                j = UsdPhysics.Joint.Define(st, f"/World/E{tag}/grip")
                j.CreateBody0Rel().SetTargets([Sdf.Path(w)])
                j.CreateBody1Rel().SetTargets([cp.GetPath()])
                j.CreateLocalPos0Attr(Gf.Vec3f(0, 0, -0.0555))
                j.CreateLocalPos1Attr(Gf.Vec3f(0, 0, 0))
                for dof, kk_ in (("rotX", 5.0), ("rotY", 5.0), ("rotZ", 2.0)):
                    dr = UsdPhysics.DriveAPI.Apply(j.GetPrim(), dof)
                    dr.CreateTypeAttr("force")
                    dr.CreateStiffnessAttr(float(kk_ * math.pi / 180.0))
                    dr.CreateDampingAttr(float(0.02 * math.pi / 180.0))
                    dr.CreateTargetPositionAttr(0.0)
            caps[f"e{tag}"] = (str(cp.GetPath()), force_api(cp))
        bars.update(caps)
    hands = {}
    if a.hand == "d6":
        for c, (bp, _) in bars.items():
            if c == "a" or c.startswith("e"):
                continue
            bx = float(st.GetPrimAtPath(bp).GetAttribute("xformOp:translate").Get()[0])
            j = UsdPhysics.Joint.Define(st, f"{bp}_hand")
            j.CreateBody1Rel().SetTargets([Sdf.Path(bp)])
            j.CreateLocalPos0Attr(Gf.Vec3f(bx - BAR_L / 2, 0.0, 0.0))
            hr = math.radians(th_deg) / 2   # frame1 in the bar's (turned) frame: the room's axes at the start
            j.CreateLocalRot0Attr(Gf.Quatf(math.cos(hr), math.sin(hr), 0.0, 0.0))
            j.CreateLocalPos1Attr(Gf.Vec3f(-BAR_L / 2, 0.0, 0.0))
            j.CreateLocalRot1Attr(Gf.Quatf(1.0, 0.0, 0.0, 0.0))
            for dof, (k_, d_, tg) in {"transX": (a.hand_push_k, 20.0, 0.0075), "transY": (0.0, 0.0, 0.0),
                                      "transZ": (0.0, 0.0, 0.0), "rotX": (0.0, a.hand_rot_damp, 0.0),
                                      "rotY": (0.0, 0.0, 0.0), "rotZ": (0.0, 0.0, 0.0)}.items():
                dr = UsdPhysics.DriveAPI.Apply(j.GetPrim(), dof)
                dr.CreateTypeAttr("force")
                dr.CreateStiffnessAttr(float(k_))
                dr.CreateDampingAttr(float(d_))
                dr.CreateTargetPositionAttr(float(tg))
            hands[c] = str(j.GetPath())
    for _ in range(5):
        app.update()

    paths = {k: v[0] for k, v in bars.items()}
    dl = D.IsaacDelivered(st, list(paths.values()))
    dl.prepare()
    simi = omni.physx.get_physx_simulation_interface()
    simi.attach_stage(ctx.get_stage_id())
    h = dl.h
    simi.simulate(h, 0.0)
    simi.fetch_results()
    dl.attach(ctx.get_stage_id())
    t = h

    # ---------------- the independent count (same report, before delivered.py reads it) ----------------
    to_path = PhysicsSchemaTools.intToSdfPath
    kind_cache: dict = {}

    def kind(actor) -> str:
        k = kind_cache.get(actor)
        if k is None:
            pr = st.GetPrimAtPath(str(to_path(actor)))
            if not pr or not pr.HasAPI(UsdPhysics.RigidBodyAPI):
                k = "static"
            else:
                q, k = pr, "rigid"
                while q and q.IsValid() and str(q.GetPath()) != "/":
                    if q.HasAPI(UsdPhysics.ArticulationRootAPI):
                        k = "artlink"
                        break
                    q = q.GetParent()
            kind_cache[actor] = k
        return k

    bar_int = {PhysicsSchemaTools.sdfPathToInt(p): c for c, p in paths.items()}
    acc = {c: [] for c in paths}

    def count(report, com_prev: dict):
        headers, data, anchors = report
        na = len(anchors)
        per = {c: {"headers": 0, "points": 0, "anchors": 0, "no_anchor_hdr": 0, "zero_imp_pts": 0, "by_kind": {},
                   "Mn": 0.0, "Ma": 0.0, "F": [0.0, 0.0, 0.0], "min_sep": None, "Jn_sum": 0.0, "pairs": {}}
               for c in paths}
        for hd in headers:
            for actor, other, sg in ((hd.actor0, hd.actor1, 1.0), (hd.actor1, hd.actor0, -1.0)):
                c = bar_int.get(actor)
                if c is None or com_prev.get(c) is None:
                    continue
                if hd.actor0 == hd.actor1:
                    continue
                cp = com_prev[c]
                r = per[c]
                kd = kind(other)
                o, n = int(hd.contact_data_offset), int(hd.num_contact_data)
                fo, fn = int(hd.friction_anchors_offset), int(hd.num_friction_anchors_data)
                r["headers"] += 1
                r["points"] += n
                r["anchors"] += fn
                if n and not fn:
                    r["no_anchor_hdr"] += 1
                bk = r["by_kind"].setdefault(kd, {"headers": 0, "points": 0, "anchors": 0, "Mn": 0.0, "Ma": 0.0})
                bk["headers"] += 1
                bk["points"] += n
                bk["anchors"] += fn
                pk = f"{str(to_path(hd.collider0)).split('/')[-1]}|{str(to_path(hd.collider1)).split('/')[-1]}"
                pr = r["pairs"].setdefault(pk, {"n": 0, "fn": 0, "Mn": 0.0, "Ma": 0.0, "kind": kd})
                pr["n"] += n
                pr["fn"] += fn
                for i in range(o, o + n):
                    d = data[i]
                    J = [sg * float(v) for v in d.impulse]
                    x = [float(v) for v in d.position]
                    m = (x[1] - cp[1]) * J[2] - (x[2] - cp[2]) * J[1]   # x-moment about the COM
                    r["Mn"] += m / h
                    bk["Mn"] += m / h
                    pr["Mn"] += m / h
                    for j in range(3):
                        r["F"][j] += J[j] / h
                    jn = math.sqrt(sum(v * v for v in J))
                    r["Jn_sum"] += jn / h
                    if jn == 0.0:
                        r["zero_imp_pts"] += 1
                    s = float(d.separation)
                    r["min_sep"] = s if r["min_sep"] is None else min(r["min_sep"], s)
                if fo + fn <= na:
                    for i in range(fo, fo + fn):
                        d = anchors[i]
                        J = [sg * float(v) for v in d.impulse]
                        x = [float(v) for v in d.position]
                        m = (x[1] - cp[1]) * J[2] - (x[2] - cp[2]) * J[1]
                        r["Ma"] += m / h
                        bk["Ma"] += m / h
                        pr["Ma"] += m / h
                        for j in range(3):
                            r["F"][j] += J[j] / h
        return per, {"headers_total": len(headers), "points_total": len(data), "anchors_total": na}

    totals_max = {"headers_total": 0, "points_total": 0, "anchors_total": 0}
    torque_now = {c: 0.0 for c in paths}
    push_now = {c: 0.0 for c in paths}
    phase_name = ["settle"]

    def step_once():
        nonlocal t
        simi.simulate(h, t)
        simi.fetch_results()
        t += h
        rep = simi.get_full_contact_report()
        com_prev = {c: (dl.rec.prev[p].com if p in dl.rec.prev else None) for c, p in paths.items()}
        L_prev = {c: (dl.rec.prev[p].L if p in dl.rec.prev else None) for c, p in paths.items()}
        per, tot = count(rep, com_prev)
        for k_, v_ in tot.items():
            totals_max[k_] = max(totals_max[k_], v_)
        dl.step(t, report=rep)
        for c, p in paths.items():
            s = dl.rec.prev.get(p)
            if s is None or L_prev[c] is None:
                continue
            dLx = (s.L[0] - L_prev[c][0]) / h
            r = per[c]
            # the KNOWN balance about x: applied + contacts = dL/dt  -> residual should be 0
            r["resid_x"] = dLx - torque_now[c] - (r["Mn"] + r["Ma"])
            r["dLx"] = dLx
            r["w"] = list(s.w)
            r["phase"] = phase_name[0]
            r["t"] = t
            acc[c].append(r)

    def set_load(c, T, push=0.0):
        f, tq = bars[c][1]
        tq.Set(Gf.Vec3f(float(T), 0.0, 0.0))
        f.Set(Gf.Vec3f(float(push), 0.0, 0.0))
        torque_now[c] = float(T)
        push_now[c] = float(push)

    def run(seconds):
        for _ in range(int(round(seconds / h))):
            step_once()

    PUSH = 15.0
    t0 = time.time()
    dl.phase("settle")
    phase_name[0] = "settle"
    if "d" in bars and not hands:
        set_load("d", 0.0, PUSH)
    run(0.2)
    plan = [("0.6 N m", 0.6, 0.0), ("1.5 N m", 1.5, 0.0), ("3 N m", 3.0, 0.0), ("3 N m + push 15 N", 3.0, PUSH)]
    for name, T, push in plan:
        stated = {}
        for c in bars:
            if c.startswith("e"):   # the pressed caps: 57 N down all along
                set_load(c, 0.0, 0.0)
                bars[c][1][0].Set(Gf.Vec3f(0.0, 0.0, -57.0))
                stated[paths[c]] = {"force": [0, 0, -57.0]}
                continue
            if c == "a":
                Ta = 3.0
                set_load(c, Ta, 0.0)
                stated[paths[c]] = {"torque": [Ta, 0, 0]}
                continue
            pu = 0.0 if hands else (PUSH if c == "d" else push)   # with the D6 hand its transX drive pushes
            set_load(c, T, pu)
            stated[paths[c]] = {"torque": [T, 0, 0], **({"force": [pu, 0, 0]} if pu else {})}
        dl.phase(name, stated=stated)
        phase_name[0] = name
        run(a.phase_s)
        if "a" in bars:   # the free bar: a fresh 3 N m from rest each phase is not needed; keep it on (I dw/dt const)
            pass
    wall = time.time() - t0
    blk = dl.block({"cases": paths, "wall_s": round(wall, 2)})

    # per-case, per-phase summary of the independent count (sustained = after 20 ms, medians / means)
    def med(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2] if xs else None

    summ = {}
    for c, rows in acc.items():
        out = {}
        for name in ["settle"] + [p[0] for p in plan]:
            rs = [r for r in rows if r["phase"] == name]
            if not rs:
                continue
            t_start = rs[0]["t"]
            sus = [r for r in rs if r["t"] > t_start + 0.02] or rs
            kinds = {}
            for r in sus:
                for kd, v in r["by_kind"].items():
                    kk = kinds.setdefault(kd, {"headers": [], "points": [], "anchors": [], "Mn": [], "Ma": []})
                    for f_ in ("headers", "points", "anchors", "Mn", "Ma"):
                        kk[f_].append(v[f_])
            last = sus[-1]
            out[name] = {
                "steps": len(rs), "headers": med([r["headers"] for r in sus]), "points": med([r["points"] for r in sus]),
                "points_max": max(r["points"] for r in sus), "anchors": med([r["anchors"] for r in sus]),
                "no_anchor_hdr": med([r["no_anchor_hdr"] for r in sus]), "zero_imp_pts": med([r["zero_imp_pts"] for r in sus]),
                "M_normal_x": round(med([r["Mn"] for r in sus]), 4), "M_anchor_x": round(med([r["Ma"] for r in sus]), 4),
                "M_contact_x": round(med([r["Mn"] + r["Ma"] for r in sus]), 4),
                "dLdt_x": round(med([r["dLx"] for r in sus]), 4), "resid_x": round(med([r["resid_x"] for r in sus]), 4),
                "applied_x": torque_now[c] if name == plan[-1][0] else None,
                "F_contact": [round(med([r["F"][j] for r in sus]), 3) for j in range(3)],
                "Jn_sum": round(med([r["Jn_sum"] for r in sus]), 3), "min_sep_mm": None if last["min_sep"] is None else round(last["min_sep"] * 1e3, 4),
                "w_last": [round(x, 5) for x in last["w"]],
                "by_kind": {kd: {f_: (round(med(v), 4) if f_ in ("Mn", "Ma") else med(v)) for f_, v in kk.items()} for kd, kk in kinds.items()},
                "pairs_last": {k_: {"n": v["n"], "fn": v["fn"], "Mn": round(v["Mn"], 4), "Ma": round(v["Ma"], 4), "kind": v["kind"]}
                               for k_, v in last["pairs"].items()},
            }
        summ[c] = out
    settings = {}
    try:
        cs = carb.settings.get_settings()
        for key in ("/physics", "/persistent/physics"):
            d_ = cs.get_settings_dictionary(key)
            flat = {}

            def walk(x, pre):
                if hasattr(x, "get_dict"):
                    x = x.get_dict()
                if isinstance(x, dict):
                    for k_, v_ in x.items():
                        walk(v_, f"{pre}/{k_}")
                else:
                    flat[pre] = x
            walk(d_, key)
            settings.update({k_: str(v_) for k_, v_ in flat.items() if re.search(r"contact|report|buffer|max", k_, re.I)})
    except Exception as e:  # noqa: BLE001
        settings["err"] = repr(e)[:300]
    rot = {}
    for c, p in paths.items():
        tr = omni.physx.get_physx_interface().get_rigidbody_transformation(p)
        q = [float(x) for x in tr["rotation"]]
        rot[c] = {"xyzw": [round(x, 6) for x in q], "turn_x_deg": round(math.degrees(2 * math.atan2(q[0], q[3])), 3)}
    out = {"hz": a.hz, "iters": a.iters, "flag": a.flag, "cpu": a.cpu, "hand": a.hand, "hand_rot_damp": a.hand_rot_damp, "hands": hands, "jam_deg": round(math.degrees(th), 3),
           "scene": scene_attrs, "report_totals_max": totals_max, "settings": settings, "bar_rotation": rot,
           "count": summ, "cases": cases, "delivered": blk}
    Path(a.out).write_text(json.dumps(out, indent=1, default=str))
    for ph in blk["phases"]:
        print(f"== {ph['phase']}  fault={ph['delivered_fault']}", flush=True)
        for b, s in ph["bodies"].items():
            print(f"   {b:16s} tau {s['torque']['sustained']} F {s['force']['sustained']} ratio {s.get('delivered_ratio')}", flush=True)
    for c, o in summ.items():
        for name, r in o.items():
            print(f"-- {c} {name}: hdr {r['headers']} pts {r['points']} anc {r['anchors']} noanc {r['no_anchor_hdr']} "
                  f"Mn {r['M_normal_x']} Ma {r['M_anchor_x']} dL {r['dLdt_x']} resid {r['resid_x']} kinds {r['by_kind']}", flush=True)
    print("ROT", json.dumps(rot), "TOT", json.dumps(totals_max), flush=True)
    print("RESULT", json.dumps({"hz": a.hz, "iters": a.iters, "flag": a.flag, "anchor_misses": blk["anchor_misses"]}), flush=True)
    try:
        simi.detach_stage()
    except Exception:  # noqa: BLE001
        pass
    app.close()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
