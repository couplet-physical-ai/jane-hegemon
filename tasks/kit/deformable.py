"""Soft and deformable props for the task kit (D99 family 4; worker era2-p-kit, build stream B).

The lanes' server reads them itself: `world.deformable` (physical-ai-lab `robots/lab_autonomy/deformable_read.py`):
cloth nodal positions through a read-only Fabric selection (era2-p-cloth: it does not perturb the cloth), and cables
(rigid capsule chains) through the server's tensor rigid-body view. This module authors them into a task's setting
layer at build, places them per episode, scores them and handles them:

    "deformables": {
      "cloth": [{"name": "towel",                      # /World/Era2/<name>/mesh: a PhysX 5 surface deformable
                 "size": [0.24, 0.24], "cells": 24,    # a square-celled grid mesh (m, cells along x), flat, centred
                 "at": [x, y, z], "yaw_deg": 0,        # build pose; the layout item <name> places it per seed (stage
                                                       # frame); it falls and drapes in the first seconds
                 "areal_density": 0.40,                # kg/m2 (terry ~400 g/m2) -> density = areal / thickness
                 "thickness": 0.002, "young": 2.0e6, "poisson": 0.3, "mu": [0.8, 0.7],
                 "look": "terry_navy"}],               # tasks/kit/era2_looks.py CLOTH key (render only)
      "cables": [{"name": "lead",                      # /World/Era2/<name>/l00..: capsules on D6 joints
                  "path": [[x, y, z], ...],            # its centre line at the start, in its Xform's frame (the
                                                       # layout item <name> places it per seed), polyline
                  "length": 0.40, "diameter": 0.006,   # m
                  "ei": 2.0e-4,                        # bending stiffness EI (N m2) -> drive stiffness EI / segment
                  "seg": 0.010, "mass_per_m": 0.06,    # link length (m), kg/m
                  "anchor": "start" | null,            # a plugged end: the first link joined to the room (fixed)
                  "path_yaw_deg": 0,                   # a turn baked into the path. Never turn a cable's Xform (its
                                                       # layout yaw): rigid links under a turned Xform came up turned
                                                       # about the stage origin (a step-2 cloth task, Isaac 6.2); keep its yaw 0
                  "look": "pvc_black"}]}

- **Cloth** (era2-particles / era2-p-cloth): Isaac 6.2 has no particle cloth; cloth is a surface deformable (FEM,
  GPU). Young about 2 MPa, Poisson 0.3, 2 mm, stretch / shear / bend stiffness 0 (the material's own), self
  collision on, 16 solver iterations, speculative CCD. The OpenYAM's fine-tip fingers do NOT pick a corner off a flat
  bench (0 of 12): cloth tasks start draped or hanging (over a rail or an edge), where the pinch holds (3 of 3).
- **Cable**: a chain of capsules (rigid bodies) on D6 joints: the three translations and the twist are the joint's
  structure (locked), the two bends carry a force drive of stiffness EI / segment (N m per degree in USD) and a
  small damping. **No limits**: nothing bounds a bend. Bit-for-bit deterministic (era2-particles).
- **Rails, clips, fixtures**: plain Orb parts (`rail_orb`, `clip_orb`), static, box colliders.
No limits anywhere: nothing clamps a joint, a speed, a force or the workspace.

GT kinds (tasks.kit.gt dispatches here; each reads `world.deformable`; regions in the task's stage frame):
- `cloth_in_region`: the share of the cloth's vertices inside `region` (centre, half, yaw) >= `min_frac`;
- `draped_off`: at most `max_n` vertices within `band` of the rail's top (`rail`: {"center", "half"}): off the rail;
- `hung_on`: at least `min_n` vertices on the rail's top band and vertices hanging on both sides of it;
- `fold`: deformable_read.fold's corner distance (<= `max_corner_mm`) and mirror-vertex error (<= `max_mirror_mm`);
- `cable_seated`: at least `min_links` link centres inside the slot box (`slot`: {"center", "half"}).
"""
from __future__ import annotations

import math

ERA2_ROOT = "/World/Era2"


# ------------------------------------------------------------------------------------------------ pure helpers
def grid_mesh(size, cells: int):
    """A flat grid (x cells x y cells, square cells), centred at the origin: (points [(x, y, 0)], triangles)."""
    sx, sy = float(size[0]), float(size[1])
    nx = int(cells)
    h = sx / nx
    ny = max(1, int(round(sy / h)))
    P = [(round(-sx / 2 + i * h, 6), round(-sy / 2 + j * (sy / ny), 6), 0.0) for j in range(ny + 1) for i in range(nx + 1)]
    T = []
    for j in range(ny):
        for i in range(nx):
            a, b = j * (nx + 1) + i, j * (nx + 1) + i + 1
            c, d = a + nx + 1, b + nx + 1
            T += [(a, b, d), (a, d, c)]
    return P, T


def chain_links(path, length: float, seg: float):
    """Link centres + unit directions along a polyline (stage frame) for a cable of `length` in links of `seg`."""
    pts = [tuple(map(float, p)) for p in path]
    cum = [0.0]
    for p, q in zip(pts, pts[1:]):
        cum.append(cum[-1] + math.dist(p, q))
    if cum[-1] + 1e-9 < length:
        raise ValueError(f"cable path is {cum[-1]:.3f} m, shorter than the cable ({length} m)")
    n = int(round(length / seg))

    def at(s):
        for k in range(len(pts) - 1):
            if s <= cum[k + 1] + 1e-12:
                u = (s - cum[k]) / max(1e-12, cum[k + 1] - cum[k])
                p, q = pts[k], pts[k + 1]
                d = [q[i] - p[i] for i in range(3)]
                L = math.sqrt(sum(x * x for x in d))
                return [p[i] + u * d[i] for i in range(3)], [x / L for x in d]
        return list(pts[-1]), [0.0, 0.0, 1.0]

    return [at(seg * (i + 0.5)) for i in range(n)]


def _yaw_pitch_quat(d):
    """Quaternion (w, x, y, z) turning +X onto the unit vector d."""
    x, y, z = d
    yaw = math.atan2(y, x)
    pitch = -math.asin(max(-1.0, min(1.0, z)))
    cy, sy, cp, sp = math.cos(yaw / 2), math.sin(yaw / 2), math.cos(pitch / 2), math.sin(pitch / 2)
    return (cy * cp, -sy * sp, cy * sp, sy * cp)


def rail_orb(name: str, x0: float, x1: float, y: float, deck_z: float, height: float, *, bar: float = 0.012,
             colour: str = "#b9bec2", post_at: str = "x1", doc: str = "") -> str:
    """Orb part text of a towel rail along x (static): a square bar `height` over the deck on one post (at its x1 end
    by default, so the near end is free for a hanging towel's edge) and a foot plate."""
    xp = x1 - 0.01 if post_at == "x1" else x0 + 0.01
    rz = deck_z + height
    L = [f"# {doc}"] if doc else []
    L += [f'part "{name}" {{', "  mu_static = 0.6  mu_dynamic = 0.5  restitution = 0.05"]
    for s, a, what in (((x1 - x0, bar, bar), ((x0 + x1) / 2, y, rz), "bar"),
                       ((0.02, 0.02, height + bar / 2), (xp, y, deck_z + (height + bar / 2) / 2), "post"),
                       ((0.08, 0.08, 0.008), (xp, y, deck_z + 0.004), "foot")):
        L.append(f'  visual "box" {{ size = [{s[0]:.4f}, {s[1]:.4f}, {s[2]:.4f}] m at = [{a[0]:.4f}, {a[1]:.4f}, {a[2]:.4f}] m '
                 f'color = "{colour}" }}   # {what}')
        L.append(f'  collision "box" {{ size = [{s[0]:.4f}, {s[1]:.4f}, {s[2]:.4f}] m at = [{a[0]:.4f}, {a[1]:.4f}, {a[2]:.4f}] m }}')
    L.append("}")
    return "\n".join(L)


def clip_orb(name: str, at, gap: float, *, post: tuple = (0.012, 0.004, 0.018), base: float = 0.004, colour: str = "#1f3a5f",
             doc: str = "") -> str:
    """Orb part text of an open cable clip (static): two posts `gap` apart (the slot along x) on a base plate."""
    x, y, z = map(float, at)
    L = [f"# {doc}"] if doc else []
    L += [f'part "{name}" {{', "  mu_static = 0.5  mu_dynamic = 0.4  restitution = 0.05"]
    parts = [((post[0], gap + 2 * post[1] + 0.008, base), (x, y, z + base / 2), "base")]
    for sy in (-1, 1):
        parts.append(((post[0], post[1], post[2]), (x, y + sy * (gap / 2 + post[1] / 2), z + base + post[2] / 2), "post"))
    for s, a, what in parts:
        L.append(f'  visual "box" {{ size = [{s[0]:.4f}, {s[1]:.4f}, {s[2]:.4f}] m at = [{a[0]:.4f}, {a[1]:.4f}, {a[2]:.4f}] m '
                 f'color = "{colour}" }}   # {what}')
        L.append(f'  collision "box" {{ size = [{s[0]:.4f}, {s[1]:.4f}, {s[2]:.4f}] m at = [{a[0]:.4f}, {a[1]:.4f}, {a[2]:.4f}] m }}')
    L.append("}")
    return "\n".join(L)


# ------------------------------------------------------------------------------------------------ build (pxr, raw schemas)
def _placed_xform(stage, path: str, at, yaw_deg: float):
    """An Xform with translate + orient ops (the order tasks.kit.stage's per-seed `over` writes)."""
    from pxr import Gf, UsdGeom

    xf = UsdGeom.Xform.Define(stage, path)
    xf.AddTranslateOp().Set(Gf.Vec3d(*map(float, at)))
    h = math.radians(yaw_deg) / 2
    xf.AddOrientOp().Set(Gf.Quatf(math.cos(h), 0.0, 0.0, math.sin(h)))
    return xf


def author(stage, task: dict) -> list[str]:
    """tasks.kit.build: the cloths and cables (see the module doc). -> prim paths."""
    from pxr import Gf, Sdf, UsdGeom, UsdPhysics, UsdShade, Vt

    from .particles import _apply, _attr, _look, look_spec

    spec = task["deformables"]
    UsdGeom.Xform.Define(stage, ERA2_ROOT)
    done = []
    for c in spec.get("cloth") or []:
        name = c["name"]
        xf = _placed_xform(stage, f"{ERA2_ROOT}/{name}", c.get("at") or [0, 0, 0], float(c.get("yaw_deg", 0.0)))
        xf.GetPrim().SetCustomDataByKey("exowatt", {"era2": "cloth (surface deformable)"})
        P0, T = grid_mesh(c["size"], int(c["cells"]))
        P = P0   # the mesh in its Xform's frame: the layout item <name> places it (tasks.kit.stage)
        m = UsdGeom.Mesh.Define(stage, f"{ERA2_ROOT}/{name}/mesh")
        m.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(*p) for p in P]))
        m.CreateFaceVertexCountsAttr([3] * len(T))
        m.CreateFaceVertexIndicesAttr([i for t in T for i in t])
        m.CreateDoubleSidedAttr(True)
        m.CreateSubdivisionSchemeAttr("none")
        st = UsdGeom.PrimvarsAPI(m).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex)
        sx, sy = float(c["size"][0]), float(c["size"][1])
        st.Set(Vt.Vec2fArray([Gf.Vec2f((x + sx / 2) / sx * 2.0, (y + sy / 2) / sy * 2.0) for x, y, _ in P0]))
        prim = m.GetPrim()
        _apply(prim, "OmniPhysicsDeformableBodyAPI", "OmniPhysicsSurfaceDeformableSimAPI", "PhysicsCollisionAPI",
               "PhysxSurfaceDeformableBodyAPI", "PhysxCollisionAPI")
        _attr(prim, "omniphysics:restShapePoints", "Point3fArray", Vt.Vec3fArray([Gf.Vec3f(*p) for p in P]))
        _attr(prim, "omniphysics:restTriVtxIndices", "Int3Array", Vt.Vec3iArray([Gf.Vec3i(*t) for t in T]))
        _attr(prim, "physxCollision:contactOffset", "Float", 0.003)
        _attr(prim, "physxCollision:restOffset", "Float", 0.0015)
        _attr(prim, "physxDeformableBody:collisionIterationMultiplier", "UInt", 2)
        _attr(prim, "physxDeformableBody:collisionPairUpdateFrequency", "UInt", 1)
        _attr(prim, "physxDeformableBody:enableSpeculativeCCD", "Bool", True)
        _attr(prim, "physxDeformableBody:selfCollision", "Bool", True)
        _attr(prim, "physxDeformableBody:solverPositionIterationCount", "UInt", 16)
        mp = f"{ERA2_ROOT}/{name}_mat"
        mat = UsdShade.Material.Define(stage, mp)
        _apply(mat.GetPrim(), "OmniPhysicsDeformableMaterialAPI", "OmniPhysicsSurfaceDeformableMaterialAPI")
        th = float(c.get("thickness", 0.002))
        mu = c.get("mu") or [0.8, 0.7]
        for k, v in (("density", float(c.get("areal_density", 0.40)) / th), ("staticFriction", float(mu[0])),
                     ("dynamicFriction", float(mu[1])), ("youngsModulus", float(c.get("young", 2.0e6))),
                     ("poissonsRatio", float(c.get("poisson", 0.3))), ("surfaceThickness", th),
                     ("surfaceStretchStiffness", 0.0), ("surfaceShearStiffness", 0.0), ("surfaceBendStiffness", 0.0)):
            _attr(mat.GetPrim(), f"omniphysics:{k}", "Float", float(v))
        UsdShade.MaterialBindingAPI.Apply(prim)
        prim.CreateRelationship("material:binding:physics").SetTargets([Sdf.Path(mp)])
        look = look_spec(c["look"]) if c.get("look") else {"diffuse_color_constant": c.get("colour", [0.2, 0.25, 0.45])}
        m.CreateDisplayColorAttr([Gf.Vec3f(*map(float, look.get("diffuse_color_constant") or [0.2, 0.25, 0.45]))])
        UsdShade.MaterialBindingAPI(prim).Bind(_look(stage, f"{ERA2_ROOT}/Looks/{name}", look))
        prim.SetCustomDataByKey("exowatt", {"vertices": len(P), "areal_density": float(c.get("areal_density", 0.40))})
        done.append(f"{ERA2_ROOT}/{name}/mesh")
    for cab in spec.get("cables") or []:
        name = cab["name"]
        root = f"{ERA2_ROOT}/{name}"
        _placed_xform(stage, root, cab.get("at") or [0, 0, 0], float(cab.get("yaw_deg", 0.0))).GetPrim().SetCustomDataByKey(
            "exowatt", {"era2": "cable (capsule chain, D6 bends); path in this Xform's frame"})
        seg, rad = float(cab.get("seg", 0.010)), float(cab["diameter"]) / 2
        py = math.radians(float(cab.get("path_yaw_deg", 0.0)))   # a turn baked into the path (its Xform stays unturned)
        path = [[math.cos(py) * p[0] - math.sin(py) * p[1], math.sin(py) * p[0] + math.cos(py) * p[1], p[2]] for p in cab["path"]]
        links = chain_links(path, float(cab["length"]), seg)
        mpm = float(cab.get("mass_per_m", 0.06))
        k_deg = float(cab["ei"]) / seg * math.pi / 180.0     # N m / rad -> N m / deg (USD angular drives)
        c_deg = 0.1 * k_deg
        pm = f"{root}_mat"
        pmat = UsdShade.Material.Define(stage, pm)
        pa = UsdPhysics.MaterialAPI.Apply(pmat.GetPrim())
        mu = cab.get("mu") or [0.7, 0.6]
        pa.CreateStaticFrictionAttr(float(mu[0]))
        pa.CreateDynamicFrictionAttr(float(mu[1]))
        pa.CreateRestitutionAttr(0.0)
        look = look_spec(cab["look"]) if cab.get("look") else {"diffuse_color_constant": [0.04, 0.04, 0.045]}
        lk = _look(stage, f"{ERA2_ROOT}/Looks/{name}", look)
        paths = []
        for i, (p, d) in enumerate(links):
            lp = f"{root}/l{i:02d}"
            cap = UsdGeom.Capsule.Define(stage, lp)
            cap.CreateRadiusAttr(rad)
            cap.CreateHeightAttr(max(0.0005, seg - 0.0005))
            cap.CreateAxisAttr("X")
            cap.AddTranslateOp().Set(Gf.Vec3d(*p))
            cap.AddOrientOp().Set(Gf.Quatf(*_yaw_pitch_quat(d)))
            cap.CreateDisplayColorAttr([Gf.Vec3f(*map(float, look.get("diffuse_color_constant") or [0.04, 0.04, 0.045]))])
            pr = cap.GetPrim()
            UsdPhysics.CollisionAPI.Apply(pr)
            UsdPhysics.RigidBodyAPI.Apply(pr)
            UsdPhysics.MassAPI.Apply(pr).CreateMassAttr(mpm * seg)
            _apply(pr, "PhysxRigidBodyAPI", "PhysxCollisionAPI")
            _attr(pr, "physxRigidBody:solverPositionIterationCount", "Int", 16)
            _attr(pr, "physxCollision:contactOffset", "Float", 0.002)
            _attr(pr, "physxCollision:restOffset", "Float", 0.0)
            UsdShade.MaterialBindingAPI.Apply(pr).Bind(pmat, UsdShade.Tokens.weakerThanDescendants, "physics")
            UsdShade.MaterialBindingAPI(pr).Bind(lk)
            paths.append(lp)
        for i in range(len(paths) - 1):
            j = UsdPhysics.Joint.Define(stage, f"{root}/j{i:02d}")
            j.CreateBody0Rel().SetTargets([Sdf.Path(paths[i])])
            j.CreateBody1Rel().SetTargets([Sdf.Path(paths[i + 1])])
            j.CreateLocalPos0Attr(Gf.Vec3f(seg / 2, 0, 0))
            j.CreateLocalPos1Attr(Gf.Vec3f(-seg / 2, 0, 0))
            jp = j.GetPrim()
            for dof in ("transX", "transY", "transZ", "rotX"):   # the chain's structure + its twist (low > high: locked)
                lim = UsdPhysics.LimitAPI.Apply(jp, dof)
                lim.CreateLowAttr(1.0)
                lim.CreateHighAttr(-1.0)
            for dof in ("rotY", "rotZ"):                           # the bends: a drive, no limit
                dr = UsdPhysics.DriveAPI.Apply(jp, dof)
                dr.CreateTypeAttr("force")
                dr.CreateStiffnessAttr(k_deg)
                dr.CreateDampingAttr(c_deg)
                dr.CreateTargetPositionAttr(0.0)
        if cab.get("anchor") == "start":   # a plugged end: the first link fixed to the room (a connector, not a limit)
            fj = UsdPhysics.FixedJoint.Define(stage, f"{root}/plugged")
            fj.CreateBody1Rel().SetTargets([Sdf.Path(paths[0])])
            p0 = links[0][0]
            fj.CreateLocalPos0Attr(Gf.Vec3f(*map(float, p0)))
            fj.CreateLocalRot0Attr(Gf.Quatf(*_yaw_pitch_quat(links[0][1])))
            fj.CreateLocalPos1Attr(Gf.Vec3f(0, 0, 0))
            fj.CreateLocalRot1Attr(Gf.Quatf(1, 0, 0, 0))
        done.append(root)
    return done


# ------------------------------------------------------------------------------------------------ GT kinds
KINDS = ("cloth_in_region", "draped_off", "hung_on", "fold", "cable_seated")


def _stage_pts(bench, P):
    import numpy as np
    from openyam_bench.geometry import Pose

    S_W = Pose.from_list(bench.description.stage_from_world).matrix
    P = np.asarray(P, float).reshape(-1, 3)
    return P @ S_W[:3, :3].T + S_W[:3, 3]


def _in_box(P, reg: dict):
    import numpy as np

    c = np.asarray(reg["center"], float)
    h = np.asarray(reg["half"], float)
    yaw = math.radians(float(reg.get("yaw_deg") or 0.0))
    R = np.array([[math.cos(yaw), -math.sin(yaw), 0], [math.sin(yaw), math.cos(yaw), 0], [0, 0, 1.0]])
    L = (P - c) @ R
    return np.all(np.abs(L) <= h, axis=1)


def world_deformable(bench, **kw) -> dict:
    return bench._l.run(bench.aio._t.request("world.deformable", **kw))


def gt_ok(bench, c: dict, cache: dict | None = None) -> tuple[bool, dict]:
    """One deformable check (tasks.kit.gt): (ok, numbers). Regions in the stage frame."""
    import numpy as np

    cache = cache if cache is not None else {}
    if "deformable" not in cache:
        cache["deformable"] = world_deformable(bench, full=True)
    r = cache["deformable"]
    kind = c["kind"]
    if kind == "cable_seated":
        ch = [x for x in (r.get("chains") or []) if not c.get("cable") or x["name"].endswith("/" + c["cable"])]
        if not ch or not ch[0].get("points"):
            return False, {"why": "no chain read", "supported": r.get("supported")}
        P = _stage_pts(bench, ch[0]["points"])
        m = _in_box(P, c["slot"])
        n = int(m.sum())
        k = len(P) // 2
        return bool(n >= int(c.get("min_links", 2)) and ch[0].get("finite", True)), {
            "links_in_slot": n, "idx": np.where(m)[0].tolist(),
            "ends_mid": [np.round(P[0], 4).tolist(), np.round(P[k], 4).tolist(), np.round(P[-1], 4).tolist()]}
    d = [x for x in (r.get("deformables") or []) if not c.get("cloth") or f"/{c['cloth']}/" in x["path"]]
    if not d or not d[0].get("points"):
        return False, {"why": "no cloth read", "supported": r.get("supported"), "method": r.get("method")}
    P = _stage_pts(bench, d[0]["points"])
    fin = bool(d[0].get("finite", True)) and bool(np.isfinite(P).all())
    if kind == "cloth_in_region":
        frac = float(_in_box(P, c["region"]).mean())
        return bool(fin and frac >= float(c.get("min_frac", 0.8))), {"frac": round(frac, 4), "n": int(len(P))}
    if kind in ("draped_off", "hung_on"):
        rail = c["rail"]
        band = float(c.get("band", 0.015))
        top = float(rail["center"][2]) + float(rail["half"][2])
        on = _in_box(P, {"center": [rail["center"][0], rail["center"][1], top + band / 2],
                         "half": [rail["half"][0], rail["half"][1] + band, band / 2 + 0.004], "yaw_deg": rail.get("yaw_deg", 0)})
        n_on = int(on.sum())
        if kind == "draped_off":
            return bool(fin and n_on <= int(c.get("max_n", 0))), {"on_rail_n": n_on}
        below = P[:, 2] < top - 0.03
        yc = float(rail["center"][1])
        both = bool((below & (P[:, 1] < yc)).any() and (below & (P[:, 1] > yc)).any())
        return bool(fin and n_on >= int(c.get("min_n", 5)) and both), {"on_rail_n": n_on, "both_sides": both}
    if kind == "fold":
        from lab_autonomy.deformable_read import fold   # noqa: PLC0415
        R0 = _stage_pts(bench, d[0]["rest"])
        f = fold(P, R0, direction=tuple(c.get("direction", (0.0, 1.0))))
        ok = fin and max(f["corner_dist_mm"]) <= float(c.get("max_corner_mm", 30.0)) and \
            f["mirror_err_mm_mean"] <= float(c.get("max_mirror_mm", 40.0))
        return bool(ok), f
    raise ValueError(f"not a deformable check kind: {kind!r}")


# ------------------------------------------------------------------------------------------------ the teachers
def make_rail_cloth():
    """The rail-cloth teacher (built lazily: the lab tree is on the box only). era2-p-cloth's rail pinch (robot_cloth.py
    --strategy rail, approach below: 3 of 3 held), generalised to a rail along any horizontal direction, with the
    panel found by the pole camera (never the cloth GT):

        routine_cfg "cloth": {"arm": "right", "rail": {"x", "y0" (the free end), "y1" (the post end), "z_top", "half"},
                              "bottom_z": the highest bottom edge expected (the taught hanging length),
                              "in": 0.05, "up": 0.035, "open": 0.03, "torque": 1.0, "close_time": 2.0, "drape_s": 4.0,
                              "lift": 0.054, "pull": [0.06, 0.30], "carry_z": 0.30, "release_z": 0.22}
        "place": the region (a tray) the cloth is dropped in.

    The rail here runs along stage y (its free end at y0); the hand points along the rail into the towel (+u), its fingers
    closing across the hanging panel (along x); it comes up from under the panel's free edge, pinches `in` m in from the
    edge and `up` m over the bottom, lifts, pulls along -u off the rail's free end, carries the towel over the place
    region, lowers and lets go. No limits; contact and friction only."""
    import numpy as np   # noqa: PLC0415
    from lab_autonomy import perception as P   # noqa: PLC0415
    from lab_autonomy.executor import StepResult   # noqa: F401, PLC0415
    from lab_autonomy.transfer import PAD_X, _pose   # noqa: PLC0415

    from .particles import era2_moves   # noqa: PLC0415
    from .routine import PickPlace   # noqa: PLC0415

    Moves = era2_moves()

    class RailCloth(Moves, PickPlace):
        def withhold(self, report) -> list[str]:
            self.mainline, self.report_fn = True, report
            return ["kit:look_again", "kit:regrasp"]

        def cc(self) -> dict:
            return self.rc["cloth"]

        def panel(self, at_in: float | None = None) -> dict:
            """The hanging panel from the pole camera: points in front of the rail (the robot's side), under its top;
            its free edge = the 2nd percentile along the rail; its bottom = the 5th percentile height of the points
            within 2 cm of the pinch station (`in` m from the edge) (stage frame)."""
            cc = self.cc()
            rl = cc["rail"]
            fr = self.read_fresh("top")
            pts, rgb = P.deproject(fr)
            rgb = None if rgb is None else np.asarray(rgb, float)
            S = (np.c_[pts, np.ones(len(pts))] @ np.linalg.inv(self.world_T_stage).T)[:, :3]
            lo_y, hi_y = min(rl["y0"], rl["y1"]) - 0.08, max(rl["y0"], rl["y1"])
            m = (S[:, 0] > rl["x"] - 0.05) & (S[:, 0] < rl["x"] - rl["half"] - 0.001) & (S[:, 1] > lo_y) & (S[:, 1] < hi_y) & \
                (S[:, 2] > float(self.rc["pick"]["surface_z"]) + 0.02) & (S[:, 2] < rl["z_top"] - 0.015)
            Q = S[m]
            sgn = 1.0 if rl["y1"] > rl["y0"] else -1.0
            # the towel's free edge: where its colour starts along the rail's top (the fold over the bar; the top is
            # never hidden by a parked arm, the lower panel can be); the geometry of the panel when the colour fails
            ch = rgb / np.maximum(1.0, rgb.sum(axis=1, keepdims=True)) if rgb is not None and len(rgb) == len(pts) else None
            dom = {"r": 0, "g": 1, "b": 2}[cc.get("dominant", "g")]   # the towel's dominant colour channel
            top = (np.abs(S[:, 0] - rl["x"]) < rl["half"] + 0.012) & (S[:, 2] > rl["z_top"] - 0.03) & (S[:, 2] < rl["z_top"] + 0.03) & \
                (S[:, 1] > lo_y) & (S[:, 1] < hi_y)
            ye = None
            if ch is not None:
                others = [k for k in range(3) if k != dom]
                margin = float(cc.get("chroma_margin", 0.05))
                green = top & (ch[:, dom] > ch[:, others[0]] + margin) & (ch[:, dom] > ch[:, others[1]] + margin)
                G = S[green]
                out = {"n": int(len(Q)), "n_colour": int(len(G)), "n_top": int(top.sum()),
                       "top_chroma": [round(float(v), 3) for v in np.median(ch[top], axis=0)] if top.any() else None}
                if len(G) >= 30:
                    ye = float(np.percentile(G[:, 1], 1)) if sgn > 0 else float(np.percentile(G[:, 1], 99))
                    out["edge_from"] = "colour"
            else:
                out = {"n": int(len(Q))}
            if ye is None and len(Q) >= 60:
                ye = float(np.percentile(Q[:, 1], 2)) if sgn > 0 else float(np.percentile(Q[:, 1], 98))
                out["edge_from"] = "panel"
            if ye is not None:
                yp = ye + sgn * float(cc.get("in", 0.05) if at_in is None else at_in)
                near = Q[np.abs(Q[:, 1] - yp) < 0.02]
                zt = float(cc["bottom_z"])   # the taught bottom: the highest the edge hangs
                zb = float(np.percentile(near[:, 2], 5)) if len(near) >= 15 else zt
                if zb > zt:   # the lower panel not seen (an arm in the way): the taught bottom
                    zb = zt
                out.update({"y_edge": ye, "y_pinch": yp, "z_bot": zb, "n_near": int(len(near))})
            if ch is not None and "y_edge" in out:   # the colour along the rail top, 2 cm bins (for the record)
                bins = {}
                for yb in np.arange(lo_y, hi_y, 0.02):
                    mb = top & (S[:, 1] >= yb) & (S[:, 1] < yb + 0.02)
                    if mb.sum() >= 5:
                        bins[round(float(yb), 2)] = [round(float(v), 3) for v in np.median(ch[mb], axis=0)]
                out["top_bins"] = bins
            self.note("cloth_panel", **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in out.items()})
            return out

        def pinch(self, side: str, pan: dict, up: float, approach: str = "below"):
            """Come up from under the panel's free edge and close on it. -> (grasp pose, Rm, held?, finger q)."""
            cc = self.cc()
            rl = cc["rail"]
            sgn = 1.0 if rl["y1"] > rl["y0"] else -1.0
            u = np.array([0.0, sgn, 0.0])                       # along the rail, from its free end into the towel
            z_bot = pan["z_bot"]
            ball_s = np.array([rl["x"] - rl["half"] - 0.002, pan["y_pinch"], z_bot + up])
            ball = self.to_world(ball_s)
            Uw = self.world_T_stage[:3, :3] @ u
            Z = Uw / np.linalg.norm(Uw)                         # the fingers point along the rail
            Y = self.world_T_stage[:3, :3] @ np.array([-1.0, 0.0, 0.0])   # they close across the panel
            X = np.cross(Y, Z)
            Rm = np.stack([X, Y, Z], axis=1)
            grasp = _pose(Rm, ball - X * PAD_X - Z * 0.015)
            self.note("cloth_grasp", side=side, ball=[round(float(v), 4) for v in ball_s], up=round(up, 4))
            self.caption("towel: reach under the hanging edge", cam=f"wrist_{side[0]}")
            self.ex.gripper(side, float(cc.get("open", 0.03)), max_time=1.0)
            floor_w = float(self.region("pick")["z"])
            drop = min(up + 0.05, float(ball[2]) - floor_w - 0.015)   # the hand stays over the deck
            if approach == "edge":   # level with the pinch, in along the rail around the panel's free vertical edge
                back = float(cc.get("in", 0.05)) + 0.06
                seq = ((grasp.translated(dx=-back * Z[0], dy=-back * Z[1], dz=0.03), 2.5, "pre-grasp (edge)"),
                       (grasp.translated(dx=-back * Z[0], dy=-back * Z[1]), 1.5, "level"), (grasp, 2.0, "straddle"))
                drop = 0.0
            else:                    # from under the hanging edge: the panel slides in between the fingers
                seq = ((grasp.translated(dx=-0.10 * Z[0], dy=-0.10 * Z[1], dz=-drop), 2.5, "pre-grasp"),
                       (grasp.translated(dz=-drop), 1.5, "under"), (grasp, 2.0, "straddle"))
            for pose, dur, lab in seq:
                if not self.go(side, pose, dur, lab):
                    return grasp, Rm, False, None, Z, drop
            self.ex.settle(0.3)
            self.caption("towel: pinch")
            g = self.ex.gripper(side, -0.003, torque=float(cc.get("torque", 1.0)), max_time=float(cc.get("close_time", 2.0)))
            q = float((g.info or {}).get("position", 0.0))
            held = q > float(cc.get("closed_q", -0.0028))      # the jaws stop on the cloth (about -2.6 mm); -3 mm = empty
            self.note("cloth_close", finger=round(q, 4), held=held)
            return grasp, Rm, held, q, Z, drop

        def run_step(self, action) -> dict:
            cc = self.cc()
            self.ex.settle(float(cc.get("drape_s", 4.0)))   # the towel drapes over the rail
            pan = self.panel()
            if "y_edge" not in pan and self._allowed("look_again", "the towel's hanging edge is not seen"):
                self.ex.settle(1.0)
                pan = self.panel()
            if "y_edge" not in pan:
                return {"success": False, "reason": "the hanging towel is not seen by the pole camera", "attempts": 1}
            side = cc.get("arm") or "right"
            up = float(cc.get("up", 0.04))
            ap = list(cc.get("approach") or ["edge", "below"])
            grasp, Rm, held, q, Z, drop = self.pinch(side, pan, up, ap[0])
            if q is None:
                self.park()
                return {"success": False, "reason": "no reach to the hanging towel", "attempts": 1}
            if not held and self._allowed("regrasp", "the pinch closed on nothing: the towel's edge was missed"):
                self.ex.gripper(side, float(cc.get("open", 0.03)), max_time=0.8)
                if drop:
                    self.go(side, grasp.translated(dz=-drop), 1.5, "back down")
                self.go(side, grasp.translated(dx=-0.12 * Z[0], dy=-0.12 * Z[1], dz=-drop), 1.5, "back out")
                pan2 = self.panel(at_in=float(cc.get("in", 0.05)) + 0.02)
                if "y_edge" in pan2:
                    pan = pan2
                grasp, Rm, held, q, Z, drop = self.pinch(side, pan, up + 0.02, ap[1] if len(ap) > 1 else ap[0])
            self.ex.settle(0.5)
            lift = float(cc.get("lift", 0.054))
            p1, p2 = (float(v) for v in cc.get("pull", [0.06, 0.32]))
            self.caption("towel: lift and pull off the rail")
            seq = [(grasp.translated(dz=lift), 2.0, "lift"),
                   (grasp.translated(dx=-p1 * Z[0], dy=-p1 * Z[1], dz=lift), 1.5, "pull"),
                   (grasp.translated(dx=-p2 * Z[0], dy=-p2 * Z[1], dz=lift + 0.08), 3.5, "off the rail")]
            for pose, dur, lab in seq:
                if not self.go(side, pose, dur, lab):
                    break
                self.ex.settle(0.3)
            # over the tub, then lower, lay it in and let go
            pl = self.region("place")
            # the towel trails behind the hand (it was pulled along -Z): the hand goes to the tub's far side (past its
            # centre along -Z by `release_ahead`), so the trailing towel piles into the tub as the hand lowers
            ah = float(cc.get("release_ahead", 0.07))
            cxy = np.asarray(pl["c"][:2], float) - Z[:2] * ah
            top = np.array([cxy[0], cxy[1], pl["z"] + float(cc.get("carry_z", 0.30))])
            rel = np.array([cxy[0], cxy[1], pl["z"] + float(cc.get("release_z", 0.16))])
            self.caption("towel: over the tub")
            self.go(side, _pose(Rm, top), 2.5, "carry over the tub")
            self.go(side, _pose(Rm, rel), 2.0, "lower")
            sw = float(cc.get("sweep", 0.0))
            if sw:   # lay it down: the hand moves on along -Z as it lowers, so the towel folds into the tub
                self.go(side, _pose(Rm, rel + np.array([-Z[0] * sw, -Z[1] * sw, -0.04])), 1.5, "lay in")
            self.ex.settle(0.5)
            self.caption("towel: let go")
            self.ex.gripper(side, 0.04, max_time=0.8)
            self.ex.settle(1.5)
            self.go(side, _pose(Rm, top), 1.5, "retreat")
            self.park()
            return {"success": bool(held), "reason": "" if held else "the towel was not held", "attempts": 1, "arm": side}

    return RailCloth


def make_cable_route():
    """The cable-route teacher (built lazily): the pole camera finds the cable where it lies (its centre line near the
    taught grasp station: the cable's local y and direction from the points over the deck), one arm grasps it top-down
    across its jacket (force close, friction only), lifts it, turns it to the slot's direction, carries it so the
    section `ahead` m along the cable lies over the slot, lowers it into the slot, lets go and parks.

        routine_cfg "cable": {"arm": "right", "grasp_x": x (stage), "diameter": 0.009, "slot": {"center": [x, y, z_base_top],
                              "yaw_deg": 0, "len": 0.02}, "ahead": 0.035, "lift": 0.04, "torque": 1.0, "tip_clear": 0.001,
                              "seat_clear": 0.004}
    No limits; contact and friction only."""
    import numpy as np   # noqa: PLC0415
    from lab_autonomy import perception as P   # noqa: PLC0415
    from lab_autonomy.transfer import TIP_BELOW_TCP   # noqa: PLC0415

    from .particles import era2_moves   # noqa: PLC0415
    from .routine import PickPlace   # noqa: PLC0415

    Moves = era2_moves()

    class CableRoute(Moves, PickPlace):
        def withhold(self, report) -> list[str]:
            """The mainline: no widened look (look_again) and no squaring of the lead to the slot (reorient)."""
            self.mainline, self.report_fn = True, report
            return ["kit:look_again", "kit:regrasp", "kit:reorient"]

        def cb(self) -> dict:
            return self.rc["cable"]

        def find_cable(self, widen: float = 0.0) -> dict | None:
            cb = self.cb()
            deck = float(self.rc["pick"]["surface_z"])
            fr = self.read_fresh("top")
            pts, _ = P.deproject(fr)
            S = (np.c_[pts, np.ones(len(pts))] @ np.linalg.inv(self.world_T_stage).T)[:, :3]
            pk = self.rc["pick"]
            c, h = np.asarray(pk["center"], float), np.asarray(pk["half"], float) + widen
            sl = cb["slot"]
            m = (np.abs(S[:, 0] - c[0]) < h[0]) & (np.abs(S[:, 1] - c[1]) < h[1]) & (S[:, 2] > deck + 0.002) & \
                (S[:, 2] < deck + 2.5 * float(cb["diameter"])) & \
                ~((np.abs(S[:, 0] - sl["center"][0]) < 0.03) & (np.abs(S[:, 1] - sl["center"][1]) < 0.03))
            Q = S[m]
            gx = float(cb["grasp_x"])
            near = Q[np.abs(Q[:, 0] - gx) < 0.045]
            if len(near) < 30:
                self.note("cable_seen", n=int(len(Q)), near=int(len(near)), found=False)
                return None
            A = np.c_[near[:, 0], np.ones(len(near))]
            (a, b), *_ = np.linalg.lstsq(A, near[:, 1], rcond=None)
            y = float(a * gx + b)
            band = near[np.abs(near[:, 1] - (a * near[:, 0] + b)) < 0.008]
            out = {"x": gx, "y": y, "yaw": float(math.atan(a)), "top_z": float(np.percentile(band[:, 2], 90)) if len(band) else deck + float(cb["diameter"]),
                   "n": int(len(near))}
            self.note("cable_seen", found=True, **{k: round(v, 4) if isinstance(v, float) else v for k, v in out.items()})
            return out

        def run_step(self, action) -> dict:
            cb = self.cb()
            self.ex.settle(0.5)
            cs = self.find_cable()
            if cs is None and self._allowed("look_again", "the cable is not where it was taught"):
                cs = self.find_cable(widen=float(self.rc.get("wide_m", 0.04)))
            if cs is None:
                return {"success": False, "reason": "the cable is not seen by the pole camera", "attempts": 1}
            side = cb.get("arm") or "auto"
            if side == "auto":   # the arm whose base is nearer the grasp point
                gw = self.to_world([cs["x"], cs["y"], 0.0])
                side = min(("left", "right"), key=lambda s_: float(np.linalg.norm(
                    np.asarray(self.bench.description.arms[s_].base.position, float)[:2] - gw[:2])))
            deck = float(self.rc["pick"]["surface_z"])
            stage_yaw = math.atan2(self.world_T_stage[1, 0], self.world_T_stage[0, 0])
            tcp_z = deck + TIP_BELOW_TCP + float(cb.get("tip_clear", 0.001))
            grasp = self.pose_down(cs["yaw"] + stage_yaw, self.to_world([cs["x"], cs["y"], tcp_z]))
            self.caption("cable: approach", cam=f"wrist_{side[0]}")
            self.ex.gripper(side, float(cb.get("open", 0.02)), max_time=0.8)
            if not self.go(side, grasp.translated(dz=0.08), 2.5, "pre-grasp cable"):
                self.park()
                return {"success": False, "reason": "no reach to the cable", "attempts": 1}
            if not self.go(side, grasp, 1.5, "descend to cable"):
                self.park()
                return {"success": False, "reason": "no reach down to the cable", "attempts": 1}
            self.ex.settle(0.2)
            self.caption("cable: grip")
            g = self.ex.gripper(side, -0.003, torque=float(cb.get("torque", 1.0)), max_time=1.5)
            fpos = float((g.info or {}).get("position", 0.0))
            self.note("cable_close", finger=round(fpos, 4), expect=round(float(cb["diameter"]) / 2, 4))
            lift = float(cb.get("lift", 0.04))
            self.caption("cable: lift")
            self.go(side, grasp.translated(dz=lift), 1.5, "lift cable")
            self.ex.settle(0.3)
            g2 = float(getattr(self.bench.refresh(), side).gripper.position)
            if g2 < 0.001:
                self.ex.gripper(side, 0.02, max_time=0.6)
                self.go(side, grasp.translated(dz=0.08), 1.0, "retreat (missed)")
                self.park()
                return {"success": False, "reason": f"the cable slipped out (fingers {2e3 * g2:.1f} mm)", "attempts": 1}
            sl = cb["slot"]
            syaw = math.radians(float(sl.get("yaw_deg", 0.0)))
            # the hand turns to the slot's line; the held point goes `ahead` m before the slot along it (the side the
            # grasp station lies on), so the section ahead of the fingers lies over the slot
            sgn = 1.0 if (math.cos(syaw) * (cs["x"] - sl["center"][0]) + math.sin(syaw) * (cs["y"] - sl["center"][1])) >= 0 else -1.0
            ah = float(cb.get("ahead", 0.035))
            hx = sl["center"][0] + sgn * ah * math.cos(syaw)
            hy = sl["center"][1] + sgn * ah * math.sin(syaw)
            # square the lead to the slot (the hand's x axis to the nearer of the slot's two directions); without it the
            # hand keeps the lead at the angle it was gripped at
            sq = syaw if math.cos(cs["yaw"] - syaw) >= 0 else syaw + math.pi
            off = abs(math.degrees(math.atan2(math.sin(cs["yaw"] - sq), math.cos(cs["yaw"] - sq))))
            hyaw = sq if off < 4.0 or self._allowed("reorient", f"the lead lies {off:.0f} degrees off the clip's slot") else cs["yaw"]
            over = self.pose_down(hyaw + stage_yaw, self.to_world([hx, hy, tcp_z + lift]))
            self.caption("cable: over the clip")
            if not self.go(side, over, 2.0, "over the slot"):
                return {"success": False, "reason": "no reach over the clip", "attempts": 1}
            self.ex.settle(0.3)
            seat = self.pose_down(hyaw + stage_yaw, self.to_world([hx, hy, deck + TIP_BELOW_TCP + float(cb.get("seat_clear", 0.004))]))
            self.caption("cable: press into the clip")
            self.go(side, seat, 2.0, "press into the slot")
            self.ex.settle(0.4)
            self.caption("cable: let go")
            self.ex.gripper(side, 0.02, max_time=0.8)
            self.ex.settle(0.5)
            self.go(side, seat.translated(dz=0.08), 1.5, "retreat")
            self.park()
            return {"success": True, "reason": "", "attempts": 1, "arm": side}

    return CableRoute
