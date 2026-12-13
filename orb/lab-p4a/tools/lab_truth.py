"""Dump the P4a station as the CURRENT Isaac lab tree composes it (READ ONLY): rigid bodies, masses, collision geoms,
physics materials, articulated machines' affordance frames, and the PhysicsScene. Lab (stage) frame, SI.

    python orb/lab-p4a/tools/lab_truth.py --lab ~/jh/lab/cb81121 [--stage robots/stages/lab_boat_fill.usda] -o truth.json

The JSON is the reference the Orb station is generated from (lab2orb.py) and checked against (sim/parity/geometry.py).
Needs usd-core (pxr). Nothing is written into the lab tree.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

# the station objects + the clutter whose collision geometry lies in the P4a work region (lab frame; see
# docs: everything with a collider within x -2.75..-1.95, y -0.15..0.65, z 0.70..1.60, minus the arms/bench rig)
STATION = {
    "bench_mobile_3": "/World/Lab/Equipment/bench_mobile_3",
    "sample_dish": "/World/Props/sample_dish",
    "densetone": "/World/Props/densetone",
    "alumina_boat_crucible": "/World/Props/alumina_boat_crucible",
    "power_unit_black_case": "/World/Lab/Equipment/power_unit_black_case",
    "gray_disc_with_rod": "/World/Lab/Equipment/gray_disc_with_rod",
    "steel_fittings_on_bench": "/World/Lab/Equipment/steel_fittings_on_bench",
    "thermocouple_bundle_on_bench_mobile_3": "/World/Lab/Equipment/thermocouple_bundle_on_bench_mobile_3",
    "braided_cable_bundle_on_bench_mobile_3": "/World/Lab/Equipment/braided_cable_bundle_on_bench_mobile_3",
    "paper_bag_on_bench_mobile_3": "/World/Lab/Equipment/paper_bag_on_bench_mobile_3",
}
RIG = {"bench": "/World/Bench"}


def mat4(m) -> np.ndarray:
    return np.array(m, float).T  # USD row-vector -> column-vector


def decompose(T: np.ndarray):
    S = np.linalg.norm(T[:3, :3], axis=0)
    R = T[:3, :3] / S
    return T[:3, 3].copy(), R, S


def quat_wxyz(R: np.ndarray) -> list[float]:
    w = math.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2
    if w > 1e-6:
        x = (R[2, 1] - R[1, 2]) / (4 * w)
        y = (R[0, 2] - R[2, 0]) / (4 * w)
        z = (R[1, 0] - R[0, 1]) / (4 * w)
    else:  # 180 deg
        i = int(np.argmax(np.diag(R)))
        v = np.zeros(3)
        v[i] = math.sqrt(max(0.0, 1 + 2 * R[i, i] - np.trace(R))) / 2
        j, k = (i + 1) % 3, (i + 2) % 3
        v[j] = (R[j, i] + R[i, j]) / (4 * v[i])
        v[k] = (R[k, i] + R[i, k]) / (4 * v[i])
        w = (R[k, j] - R[j, k]) / (4 * v[i])
        x, y, z = v
    q = np.array([w, x, y, z])
    q /= np.linalg.norm(q)
    if q[0] < 0:
        q = -q
    return [round(float(c), 9) for c in q]


def r(v, n=6):
    return [round(float(x), n) for x in np.asarray(v).reshape(-1)]


class Dumper:
    def __init__(self, stage_path: str):
        from pxr import Usd, UsdGeom, UsdPhysics, UsdShade

        self.Usd, self.UsdGeom, self.UsdPhysics, self.UsdShade = Usd, UsdGeom, UsdPhysics, UsdShade
        self.stage = Usd.Stage.Open(stage_path)
        self.xc = UsdGeom.XformCache(Usd.TimeCode.Default())

    def T(self, prim) -> np.ndarray:
        return mat4(self.xc.GetLocalToWorldTransform(prim))

    def body_of(self, prim):
        q = prim
        while q and q.GetPath().pathString != "/":
            if q.HasAPI(self.UsdPhysics.RigidBodyAPI):
                return q
            q = q.GetParent()
        return None

    def material(self, prim) -> dict | None:
        q = prim
        while q and q.GetPath().pathString != "/":
            b = self.UsdShade.MaterialBindingAPI(q)
            m, _ = b.ComputeBoundMaterial("physics")
            if m:
                mp = m.GetPrim()
                out = {"path": mp.GetPath().pathString}
                for a in ("physics:staticFriction", "physics:dynamicFriction", "physics:restitution", "physics:density",
                          "physxMaterial:frictionCombineMode", "physxMaterial:restitutionCombineMode"):
                    at = mp.GetAttribute(a)
                    if at and at.Get() is not None:
                        v = at.Get()
                        out[a.split(":")[1]] = float(v) if isinstance(v, (int, float)) else str(v)
                return out
            q = q.GetParent()
        return None

    def geom(self, prim, body_T: np.ndarray | None) -> dict:
        G = self.UsdGeom
        T = self.T(prim)
        Tl = T if body_T is None else np.linalg.inv(body_T) @ T
        pos, R, S = decompose(Tl)
        wpos, wR, wS = decompose(T)
        g = {"path": prim.GetPath().pathString, "type": prim.GetTypeName(), "pos": r(pos), "quat": quat_wxyz(R),
             "world_pos": r(wpos), "world_quat": quat_wxyz(wR), "scale": r(S)}
        if prim.IsA(G.Cube):
            g["size"] = r(float(G.Cube(prim).GetSizeAttr().Get()) * S)  # full extents
        elif prim.IsA(G.Sphere):
            g["radius"] = round(float(G.Sphere(prim).GetRadiusAttr().Get()) * float(S.max()), 6)
        elif prim.IsA(G.Cylinder) or prim.IsA(G.Capsule):
            c = G.Cylinder(prim) if prim.IsA(G.Cylinder) else G.Capsule(prim)
            g["radius"] = float(c.GetRadiusAttr().Get())
            g["height"] = float(c.GetHeightAttr().Get())
            g["axis"] = str(c.GetAxisAttr().Get())
        elif prim.IsA(G.Mesh):
            pts = np.asarray(G.Mesh(prim).GetPointsAttr().Get() or [], float) * S  # in the geom frame (scaled)
            g["points"] = [r(p, 7) for p in pts]
            fvc = G.Mesh(prim).GetFaceVertexCountsAttr().Get()
            fvi = G.Mesh(prim).GetFaceVertexIndicesAttr().Get()
            g["faces"] = {"counts": list(fvc or []), "indices": list(fvi or [])}
            ap = prim.GetAttribute("physics:approximation")
            g["approximation"] = str(ap.Get()) if ap and ap.Get() else "none"
        for a in ("physxCollision:contactOffset", "physxCollision:restOffset"):
            at = prim.GetAttribute(a)
            if at and at.Get() is not None:
                g[a.split(":")[1]] = float(at.Get())
        g["material"] = self.material(prim)
        return g

    def visual_bounds(self, root) -> dict:
        cache = self.UsdGeom.BBoxCache(self.Usd.TimeCode.Default(), ["default", "render"])
        b = cache.ComputeWorldBound(root).ComputeAlignedRange()
        return {"min": r(b.GetMin()), "max": r(b.GetMax())} if not b.IsEmpty() else {}

    def item(self, path: str) -> dict:
        P = self.UsdPhysics
        root = self.stage.GetPrimAtPath(path)
        if not root.IsValid():
            return {"path": path, "missing": True}
        out = {"path": path, "T_world": r(self.T(root).reshape(-1)), "bodies": {}, "static_geoms": [], "joints": [],
               "affordances": {}, "visual_bounds": self.visual_bounds(root)}
        cd = root.GetCustomDataByKey("exowatt")
        if isinstance(cd, dict):
            out["exowatt"] = {k: (v if isinstance(v, (str, int, float, bool)) else str(v)) for k, v in cd.items()
                              if k in ("id", "mass_kg", "dims_m", "collider", "state_api", "affordances", "name", "model")}
        for p in self.Usd.PrimRange(root, self.Usd.TraverseInstanceProxies()):
            if p.HasAPI(P.RigidBodyAPI):
                bT = self.T(p)
                pos, R, _ = decompose(bT)
                m = P.MassAPI(p)
                b = {"pos": r(pos), "quat": quat_wxyz(R)}
                for k, a in (("mass", m.GetMassAttr()), ("com", m.GetCenterOfMassAttr()), ("diag_inertia", m.GetDiagonalInertiaAttr()),
                             ("principal_axes", m.GetPrincipalAxesAttr()), ("density", m.GetDensityAttr())):
                    v = a.Get() if a else None
                    if v is not None:
                        b[k] = float(v) if isinstance(v, (int, float)) else (
                            [float(v.GetReal()), *[float(x) for x in v.GetImaginary()]] if hasattr(v, "GetReal") else r(v))
                kin = p.GetAttribute("physics:kinematicEnabled")
                b["kinematic"] = bool(kin.Get()) if kin and kin.Get() is not None else False
                for a in ("physxRigidBody:angularDamping", "physxRigidBody:linearDamping", "physxRigidBody:enableCCD",
                          "physxRigidBody:solverPositionIterationCount", "physxRigidBody:solverVelocityIterationCount"):
                    at = p.GetAttribute(a)
                    if at and at.Get() is not None:
                        b[a.split(":")[1]] = float(at.Get())
                b["geoms"] = []
                out["bodies"][p.GetPath().pathString] = b
            if p.IsA(P.Joint):
                j = {"path": p.GetPath().pathString, "type": p.GetTypeName()}
                for a in ("physics:body0", "physics:body1"):
                    t = p.GetRelationship(a).GetTargets() if p.GetRelationship(a) else []
                    j[a.split(":")[1]] = [x.pathString for x in t]
                for a in ("physics:axis", "physics:lowerLimit", "physics:upperLimit"):
                    at = p.GetAttribute(a)
                    if at and at.Get() is not None:
                        v = at.Get()
                        j[a.split(":")[1]] = float(v) if isinstance(v, (int, float)) else str(v)
                out["joints"].append(j)
            if p.GetName().startswith("aff_"):
                out["affordances"][p.GetPath().pathString[len(path) + 1:]] = r(self.T(p).reshape(-1))
        for p in self.Usd.PrimRange(root, self.Usd.TraverseInstanceProxies()):
            if not p.HasAPI(P.CollisionAPI):
                continue
            ce = p.GetAttribute("physics:collisionEnabled")
            if ce and ce.Get() is False:
                continue
            b = self.body_of(p)
            if b is not None and b.GetPath().pathString in out["bodies"]:
                out["bodies"][b.GetPath().pathString]["geoms"].append(self.geom(p, self.T(b)))
            else:
                out["static_geoms"].append(self.geom(p, None))
        return out

    def scene(self) -> dict:
        for p in self.stage.Traverse():
            if p.GetTypeName() == "PhysicsScene":
                return {a.GetName(): (str(a.Get()) if a.Get() is not None else None) for a in p.GetAttributes()}
        return {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lab", required=True)
    ap.add_argument("--stage", default="robots/stages/lab_boat_fill.usda")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--rig", action="store_true", help="also dump /World/Bench (arms, bracket, lift base, cameras)")
    a = ap.parse_args(argv)
    d = Dumper(str(Path(a.lab) / a.stage))
    out = {"lab_stage": a.stage, "physics_scene": d.scene(), "items": {k: d.item(v) for k, v in STATION.items()}}
    bench = d.stage.GetPrimAtPath("/World/Bench")
    out["bench_T_world"] = r(d.T(bench).reshape(-1))
    br = d.stage.GetPrimAtPath("/World/Bench/bracket")
    out["bracket_T_world"] = r(d.T(br).reshape(-1)) if br.IsValid() else None
    cams = {}
    for p in d.Usd.PrimRange(bench, d.Usd.TraverseInstanceProxies()):
        if p.GetTypeName() == "Camera":
            c = d.UsdGeom.Camera(p)
            cams[p.GetPath().pathString] = {"T_world": r(d.T(p).reshape(-1)), "focal": float(c.GetFocalLengthAttr().Get()),
                                           "hap": float(c.GetHorizontalApertureAttr().Get()), "vap": float(c.GetVerticalApertureAttr().Get()),
                                           "clip": r(c.GetClippingRangeAttr().Get())}
    out["cameras"] = cams
    links = {}
    for p in d.Usd.PrimRange(bench, d.Usd.TraverseInstanceProxies()):
        if p.HasAPI(d.UsdPhysics.RigidBodyAPI):
            links[p.GetPath().pathString] = r(d.T(p).reshape(-1))
    out["rig_links"] = links
    if a.rig:
        out["rig"] = d.item("/World/Bench")
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(f"wrote {a.out}: {len(out['items'])} items, {len(cams)} cameras, {len(links)} rig bodies")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
