"""Geometry / mass parity of the Orb-built USD (orb/lab-p4a build/usd/scene.usda) vs the CURRENT Isaac lab stage, for a
later switch of Isaac's lab to the Orb USD (lineage 1's Isaac exam stays frozen on the lab tree; D24).

    python -m sim.parity.geometry --lab ~/jh/lab/cb81121 [--orb-usd orb/lab-p4a/build/usd/scene.usda] [-o out.json]

Compares, in the lab frame: every station object's rigid-body pose (position mm, yaw/tilt deg), its mass and its
collision bounds (axis-aligned extents in the body frame, mm), the bench rig (bracket, both arm bases link0, hand at
home), and the MuJoCo model built from the same Orb source (bodies, masses). Tolerances: 1 mm, 0.5 deg, 1 % mass;
reported per object with pass/fail. Read only: nothing is written into the lab tree.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
LAB_STAGE = "robots/stages/lab_boat_fill.usda"
PAIRS = {  # name -> (Isaac lab prim of the rigid body / item root, Orb USD prim)
    "bench_mobile_3": ("/World/Lab/Equipment/bench_mobile_3", "/Scene/World/bench_mobile_3"),
    "sample_dish": ("/World/Props/sample_dish", "/Scene/World/sample_dish/body"),
    "densetone": ("/World/Props/densetone", "/Scene/World/densetone"),
    "alumina_boat_crucible": ("/World/Props/alumina_boat_crucible/body", "/Scene/World/alumina_boat_crucible/body"),
    "power_unit_black_case": ("/World/Lab/Equipment/power_unit_black_case", "/Scene/World/power_unit_black_case"),
    "gray_disc_with_rod": ("/World/Lab/Equipment/gray_disc_with_rod", "/Scene/World/gray_disc_with_rod"),
    "steel_fittings_on_bench": ("/World/Lab/Equipment/steel_fittings_on_bench", "/Scene/World/steel_fittings_on_bench"),
    "bracket": ("/World/Bench/bracket", "/Scene/World/bench_bracket/bracket"),
    "left_link0": (None, "/Scene/World/bench_left_arm/follower_l_link0"),
    "right_link0": (None, "/Scene/World/bench_right_arm/follower_r_link0"),
}
TOL = {"pos_mm": 1.0, "ang_deg": 0.5, "mass_rel": 0.01, "size_mm": 1.0}


def _T(xc, prim) -> np.ndarray:
    return np.array(xc.GetLocalToWorldTransform(prim), float).T


def _find(stage, name_suffix: str):
    from pxr import Usd

    for p in Usd.PrimRange(stage.GetPseudoRoot(), Usd.TraverseInstanceProxies()):
        if p.GetPath().pathString.endswith(name_suffix):
            return p
    return None


def _mass(prim) -> float | None:
    from pxr import UsdPhysics

    if prim.HasAPI(UsdPhysics.MassAPI):
        v = UsdPhysics.MassAPI(prim).GetMassAttr().Get()
        return float(v) if v is not None else None
    return None


BENCH_BODIES = ("body", "door_l", "door_r", "handle")  # orb/lab-p4a/tools/lab2orb.py merges these into the static bench


def _rigid_owner(p, stop):
    from pxr import UsdPhysics

    q = p
    while q and q.IsValid() and q != stop:
        if q.HasAPI(UsdPhysics.RigidBodyAPI):
            return q
        q = q.GetParent()
    return stop


def _coll_extent(stage, prim, xc, T_body, owners: tuple | None = None) -> list | None:
    """Axis-aligned extents (body frame) of the collision geometry of prim's own rigid body (points of meshes, corners
    of primitives); ``owners`` = names of the child rigid bodies that count as this object (the merged bench)."""
    from pxr import Usd, UsdGeom, UsdPhysics

    pts = []
    Tinv = np.linalg.inv(T_body)
    for p in Usd.PrimRange(prim, Usd.TraverseInstanceProxies()):
        if not p.HasAPI(UsdPhysics.CollisionAPI):
            continue
        ce = p.GetAttribute("physics:collisionEnabled")
        if ce and ce.Get() is False:
            continue
        own = _rigid_owner(p, prim)
        if own != prim and not (owners and own.GetName() in owners):
            continue
        L = Tinv @ _T(xc, p)
        local = []
        if p.IsA(UsdGeom.Mesh):
            local = list(np.asarray(UsdGeom.Mesh(p).GetPointsAttr().Get() or [], float))
        elif p.IsA(UsdGeom.Cube):
            h = float(UsdGeom.Cube(p).GetSizeAttr().Get()) / 2
            local = [np.array([sx, sy, sz]) * h for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
        elif p.IsA(UsdGeom.Sphere):
            r = float(UsdGeom.Sphere(p).GetRadiusAttr().Get())
            local = [np.array(v) * r for v in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))]
        elif p.IsA(UsdGeom.Cylinder):
            c = UsdGeom.Cylinder(p)
            r, h, ax = float(c.GetRadiusAttr().Get()), float(c.GetHeightAttr().Get()) / 2, str(c.GetAxisAttr().Get() or "Z")
            for a in np.linspace(0, 2 * math.pi, 16, endpoint=False):
                for s in (-1, 1):
                    v = {"Z": (r * math.cos(a), r * math.sin(a), s * h), "X": (s * h, r * math.cos(a), r * math.sin(a)),
                         "Y": (r * math.cos(a), s * h, r * math.sin(a))}[ax]
                    local.append(np.array(v))
        for q in local:
            pts.append((L @ np.array([*q, 1.0]))[:3])
    if not pts:
        return None
    P = np.array(pts)
    return [round(1e3 * float(x), 2) for x in (P.max(axis=0) - P.min(axis=0))]


def _pose(T) -> dict:
    R = T[:3, :3] / np.linalg.norm(T[:3, :3], axis=0)
    yaw = math.degrees(math.atan2(R[1, 0], R[0, 0]))
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, R[2, 2]))))
    return {"pos": T[:3, 3], "yaw": yaw, "tilt": tilt, "R": R}


def compare(lab: Path, orb_usd: Path) -> dict:
    from pxr import Usd, UsdGeom

    A = Usd.Stage.Open(str(lab / LAB_STAGE))
    B = Usd.Stage.Open(str(orb_usd))
    xa, xb = UsdGeom.XformCache(), UsdGeom.XformCache()
    # the Orb USD's world: /Scene/World under Orb's export root (up-axis / unit conversion of the usd seam); poses are
    # compared in that frame, which is the lab frame of the .orb sources
    W = np.linalg.inv(_T(xb, B.GetPrimAtPath("/Scene/World")))
    out = {"lab_stage": LAB_STAGE, "orb_usd": str(orb_usd), "tolerance": TOL, "objects": {}}
    for name, (pa, pb) in PAIRS.items():
        b = B.GetPrimAtPath(pb)
        if pa is None:  # arm bases: the lab's link0 prims (instance proxies under the arm asset)
            a = _find(A, f"/{'follower_l' if name.startswith('left') else 'follower_r'}_link0")
        else:
            a = A.GetPrimAtPath(pa)
        if not (a and a.IsValid() and b and b.IsValid()):
            out["objects"][name] = {"error": f"missing: lab {pa} {bool(a and a.IsValid())}, orb {pb} {bool(b and b.IsValid())}"}
            continue
        Ta, Tb = _T(xa, a), W @ _T(xb, b)
        pa_, pb_ = _pose(Ta), _pose(Tb)
        dpos = 1e3 * float(np.linalg.norm(pa_["pos"] - pb_["pos"]))
        dR = pa_["R"].T @ pb_["R"]
        dang = math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(dR) - 1) / 2))))
        ma, mb = _mass(a), _mass(b)
        own = BENCH_BODIES if name == "bench_mobile_3" else None
        ea, eb = _coll_extent(A, a, xa, Ta, own), _coll_extent(B, b, xb, _T(xb, b), own)
        dsize = None if ea is None or eb is None else round(max(abs(x - y) for x, y in zip(ea, eb)), 2)
        dmass = None if not ma or mb is None else abs(mb - ma) / ma
        ok = dpos <= TOL["pos_mm"] and dang <= TOL["ang_deg"] and (dmass is None or dmass <= TOL["mass_rel"]) and (dsize is None or dsize <= TOL["size_mm"])
        out["objects"][name] = {"lab_pos": np.round(pa_["pos"], 5).tolist(), "orb_pos": np.round(pb_["pos"], 5).tolist(), "dpos_mm": round(dpos, 2),
                                "dang_deg": round(dang, 3), "mass": [ma, mb], "dmass_rel": None if dmass is None else round(dmass, 4),
                                "coll_extent_mm": [ea, eb], "dsize_mm": dsize, "pass": bool(ok)}
    out["pass"] = all(o.get("pass") for o in out["objects"].values())
    try:  # the MuJoCo model built from the same Orb source: masses, and every arm link at the home pose vs the lab's
        import mujoco

        from sim.mujoco import model as M

        m = M.build().model
        d = mujoco.MjData(m)
        mujoco.mj_resetDataKeyframe(m, d, 0) if m.nkey else mujoco.mj_resetData(m, d)
        mujoco.mj_forward(m, d)
        out["mujoco_masses"] = {n: round(float(m.body_mass[m.body(n).id]), 6) for n in (M.BALL, M.DISH, M.BOAT, "power_unit_black_case",
                                                                                         "gray_disc_with_rod", "steel_fittings_on_bench")}
        links = {}
        for side, pre in (("left", "follower_l_"), ("right", "follower_r_")):
            for ln in ("link0", "link1", "link2", "link3", "link4", "link5", "link6", "hand", "left_finger", "right_finger"):
                a = _find(A, f"/{pre}{ln}")
                if a is None:
                    continue
                Ta = _T(xa, a)
                bi = m.body(f"bench/{side}_arm/{pre}{ln}").id
                dpos = 1e3 * float(np.linalg.norm(Ta[:3, 3] - d.xpos[bi]))
                Ra = Ta[:3, :3] / np.linalg.norm(Ta[:3, :3], axis=0)
                Rb = d.xmat[bi].reshape(3, 3)
                dang = math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(Ra.T @ Rb) - 1) / 2))))
                links[f"{side}/{ln}"] = {"dpos_mm": round(dpos, 3), "dang_deg": round(dang, 3), "pass": dpos <= TOL["pos_mm"] and dang <= TOL["ang_deg"]}
        out["mujoco_home_links_vs_lab"] = links
        out["mujoco_home_pass"] = all(v["pass"] for v in links.values())
    except Exception as e:  # noqa: BLE001
        out["mujoco_masses"] = {"error": repr(e)}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lab", required=True)
    ap.add_argument("--orb-usd", default=str(ROOT / "orb/lab-p4a/build/usd/scene.usda"))
    ap.add_argument("-o", "--out")
    a = ap.parse_args(argv)
    r = compare(Path(a.lab).expanduser(), Path(a.orb_usd))
    txt = json.dumps(r, indent=1, default=float)
    if a.out:
        Path(a.out).write_text(txt)
    for k, o in r["objects"].items():
        print(f"{k:24s} {'PASS' if o.get('pass') else 'FAIL'}  dpos {o.get('dpos_mm')} mm  dang {o.get('dang_deg')} deg  mass {o.get('mass')}  "
              f"size {o.get('coll_extent_mm')} d {o.get('dsize_mm')}" if "error" not in o else f"{k:24s} ERROR {o['error']}")
    hl = r.get("mujoco_home_links_vs_lab") or {}
    if hl:
        worst = max(hl.items(), key=lambda kv: kv[1]["dpos_mm"])
        print(f"mujoco arm links at home vs lab: {sum(v['pass'] for v in hl.values())}/{len(hl)} within tol; worst {worst[0]} {worst[1]}")
    print("OVERALL", "PASS" if r["pass"] else "FAIL")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
