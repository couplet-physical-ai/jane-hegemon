"""Shared code of the lab devices (tasks.kit.labdev): the asset registry, the build step, start poses, the static report
and the referee dispatch. Pure Python; pxr only inside the build / static functions (the Orb venv's python has it)."""
from __future__ import annotations

import hashlib
import importlib
import json
import math
import os
import shutil
from pathlib import Path

# the lab pin every L12 lane runs (research/L13/batched.md: lab/83bd936); override JH_LABDEV_LAB=<lab tree>
LAB_PIN = "83bd936"
LAB_TREE = Path(os.environ.get("JH_LABDEV_LAB", f"/data/jane-hegemon/lab/{LAB_PIN}"))

# device id -> (module, the asset's fixed link that is welded to the world)
DEVICES = {
    "bench_scale_ne": ("balance", "body"),
    "furnace_carbolite": ("furnace", "body"),
    "digital_caliper": ("caliper", "body"),
}
# referee kinds (tasks.kit.gt dispatches every kind starting "labdev_" to gt_ok)
KINDS = ("labdev_state", "labdev_balance", "labdev_furnace_run", "labdev_caliper")
SPEC_KEYS = ("device", "at", "yaw_deg", "start", "state", "stand", "note")


def module(device: str):
    if device not in DEVICES:
        raise ValueError(f"labdev: unknown device {device!r} (known: {sorted(DEVICES)})")
    return importlib.import_module(f"{__package__}.{DEVICES[device][0]}")


def device_spec(task: dict) -> list[dict]:
    """The task's labdev list, checked: known devices, each at most once, no limit-like keys anywhere (D103)."""
    out, seen = [], set()
    for s in task.get("labdev") or []:
        d = s.get("device")
        module(d)
        if d in seen:
            raise ValueError(f"{task.get('id')}: labdev {d!r} twice (one of each device per scene: machine ids are unique)")
        seen.add(d)
        bad = [k for k in s if k not in SPEC_KEYS]
        if bad:
            raise ValueError(f"{task.get('id')}: labdev {d!r}: unknown keys {bad} (known {list(SPEC_KEYS)})")
        txt = json.dumps(s).lower()
        for w in ("limit", "clamp", "max_force", "max_vel", "lower\"", "upper\""):
            if w in txt:
                raise ValueError(f"{task.get('id')}: labdev {d!r}: {w!r}: no limits of any kind (D103)")
        if len(s.get("at") or []) != 3:
            raise ValueError(f"{task.get('id')}: labdev {d!r}: at = [x, y, z] (stage frame, m)")
        out.append(s)
    return out


def asset_dir(device: str, lab: Path | None = None) -> Path:
    return Path(lab or LAB_TREE) / "assets" / "equipment" / device


def sha256(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def root_path(device: str) -> str:
    """Stage path of the device's asset root (the machine root machine.list reports)."""
    return f"/World/Devices/{device}_at/{device}"


# ------------------------------------------------------------------------------------------------ transforms (pure)
def rz(yaw_deg: float):
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    return [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]


def place_T(at, yaw_deg: float):
    """4x4 (row lists) stage-from-asset of a placement."""
    R = rz(float(yaw_deg or 0.0))
    return [[*R[0], float(at[0])], [*R[1], float(at[1])], [*R[2], float(at[2])], [0.0, 0.0, 0.0, 1.0]]


def matmul(A, B):
    return [[sum(A[i][k] * B[k][j] for k in range(len(B))) for j in range(len(B[0]))] for i in range(len(A))]


def apply_T(T, p):
    return [sum(T[i][k] * float(p[k]) for k in range(3)) + T[i][3] for i in range(3)]


def quat_wxyz_of(R) -> tuple:
    t = R[0][0] + R[1][1] + R[2][2]
    if t > 0:
        s = math.sqrt(t + 1.0) * 2
        return (0.25 * s, (R[2][1] - R[1][2]) / s, (R[0][2] - R[2][0]) / s, (R[1][0] - R[0][1]) / s)
    i = max(range(3), key=lambda k: R[k][k])
    if i == 0:
        s = math.sqrt(1.0 + R[0][0] - R[1][1] - R[2][2]) * 2
        return ((R[2][1] - R[1][2]) / s, 0.25 * s, (R[0][1] + R[1][0]) / s, (R[0][2] + R[2][0]) / s)
    if i == 1:
        s = math.sqrt(1.0 + R[1][1] - R[0][0] - R[2][2]) * 2
        return ((R[0][2] - R[2][0]) / s, (R[0][1] + R[1][0]) / s, 0.25 * s, (R[1][2] + R[2][1]) / s)
    s = math.sqrt(1.0 + R[2][2] - R[0][0] - R[1][1]) * 2
    return ((R[1][0] - R[0][1]) / s, (R[0][2] + R[2][0]) / s, (R[1][2] + R[2][1]) / s, 0.25 * s)


# ------------------------------------------------------------------------------------------------ asset facts (pxr)
def asset_facts(device: str, lab: Path | None = None) -> dict:
    """From the lab asset (read only): its root's exowatt customData (id, state_api, geometry), every rigid link
    {path rel. to the root: {mass, local T (asset frame)}}, every joint {name: {type, axis (asset frame), body0, body1}},
    every affordance {link/aff: asset-frame position}, every limit-like attribute (must be none) and collider sizes."""
    from pxr import Usd, UsdGeom, UsdPhysics  # noqa: PLC0415

    f = asset_dir(device, lab) / f"{device}.usda"
    st = Usd.Stage.Open(str(f))
    root = st.GetDefaultPrim()
    rp = str(root.GetPath())
    RT = UsdGeom.Xformable(root).ComputeLocalToWorldTransform(Usd.TimeCode.Default()).GetInverse()

    def local_T(prim):
        M = UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default()) * RT
        return [[M[j][i] for j in range(4)] for i in range(4)]   # Gf is row-vector: transpose to column convention

    links, joints, affs, limits, colliders, link_ops = {}, {}, {}, [], [], {}
    for p in Usd.PrimRange(root):
        rel = str(p.GetPath())[len(rp) + 1:]
        for a in p.GetAttributes():
            n = a.GetName().lower()
            if (n.startswith("physics:lowerlimit") or n.startswith("physics:upperlimit") or n.startswith("limit:")
                    or "maxjointvelocity" in n or n.endswith(":maxforce")) and a.HasAuthoredValue():
                v = a.Get()
                if v is not None and not (isinstance(v, float) and math.isinf(v)):
                    limits.append(f"{rel}.{a.GetName()}={v}")
        if p.HasAPI(UsdPhysics.RigidBodyAPI):
            m = UsdPhysics.MassAPI(p).GetMassAttr().Get() if p.HasAPI(UsdPhysics.MassAPI) else None
            links[rel] = {"mass": float(m) if m else None, "T": local_T(p)}
            link_ops[rel] = [str(n) for n in UsdGeom.Xformable(p).GetXformOpOrderAttr().Get() or []]
        if p.IsA(UsdPhysics.Joint):
            J = UsdPhysics.Joint(p)
            b0 = [str(t) for t in J.GetBody0Rel().GetTargets()]
            b1 = [str(t) for t in J.GetBody1Rel().GetTargets()]
            kind = "prismatic" if p.IsA(UsdPhysics.PrismaticJoint) else "revolute" if p.IsA(UsdPhysics.RevoluteJoint) \
                else "fixed" if p.IsA(UsdPhysics.FixedJoint) else p.GetTypeName()
            ax = None
            if kind in ("prismatic", "revolute"):
                axis = (UsdPhysics.PrismaticJoint(p) if kind == "prismatic" else UsdPhysics.RevoluteJoint(p)).GetAxisAttr().Get()
                e = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}[str(axis)]
                q = J.GetLocalRot0Attr().Get()
                b0p = st.GetPrimAtPath(b0[0]) if b0 else None
                R0 = local_T(b0p) if b0p else [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
                from pxr import Gf  # noqa: PLC0415
                v = Gf.Rotation(q if q is not None else Gf.Quatf(1, 0, 0, 0)).TransformDir(Gf.Vec3d(*e))
                ax = [sum(R0[i][k] * v[k] for k in range(3)) for i in range(3)]
            anchor = None
            if b0:
                lp = J.GetLocalPos0Attr().Get() or (0, 0, 0)
                R0a = local_T(st.GetPrimAtPath(b0[0]))
                anchor = [sum(R0a[i][k] * float(lp[k]) for k in range(3)) + R0a[i][3] for i in range(3)]
            joints[p.GetName()] = {"type": kind, "axis": ax, "anchor": anchor,
                                   "body0": b0[0][len(rp) + 1:] if b0 else None, "body1": b1[0][len(rp) + 1:] if b1 else None}
        if p.GetName().startswith("aff_"):
            T = local_T(p)
            affs[rel] = [round(T[i][3], 5) for i in range(3)]
        if p.HasAPI(UsdPhysics.CollisionAPI):
            bb = UsdGeom.Imageable(p).ComputeLocalBound(Usd.TimeCode.Default(), "default", "guide").ComputeAlignedRange()
            if not bb.IsEmpty():
                sz = bb.GetSize()
                colliders.append({"path": rel, "min_dim_mm": round(1000 * min(sz), 2), "size_mm": [round(1000 * s, 1) for s in sz]})
    info = dict(root.GetCustomDataByKey("exowatt") or {})
    attrs = {a.GetName()[len("exowatt:"):]: str(a.GetTypeName()) for a in root.GetAttributes()
             if a.GetName().startswith("exowatt:")}
    return {"device": device, "attrs": attrs, "link_ops": link_ops, "root": rp, "file": str(f), "sha256": sha256(f), "customdata_id": info.get("id"),
            "state_api": sorted(json.loads(info["state_api"])) if info.get("state_api") else [],
            "geometry": dict(info.get("geometry") or {}), "links": links, "joints": joints, "affordances": affs,
            "limits": limits, "colliders": colliders}


# ------------------------------------------------------------------------------------------------ build (pxr)
def author(stage, task: dict, tdir: Path, lab: Path | None = None) -> list[str]:
    """tasks.kit.build: copy, reference, place, weld and set up each device (module doc). Returns the root paths and
    writes the copied files' sha256 into task["labdev_assets"] (the caller writes task.json)."""
    from pxr import Gf, Sdf, UsdGeom, UsdPhysics  # noqa: PLC0415

    done, shas = [], {}
    specs = device_spec(task)
    if specs:
        UsdGeom.Xform.Define(stage, "/World/Devices")
    for s in specs:
        dev = s["device"]
        mod = module(dev)
        src = asset_dir(dev, lab)
        dst = Path(tdir) / "isaac" / "labdev" / dev
        if dst.exists():
            shutil.rmtree(dst)
        dst.mkdir(parents=True)
        shutil.copy2(src / f"{dev}.usda", dst / f"{dev}.usda")
        shas[f"{dev}/{dev}.usda"] = sha256(dst / f"{dev}.usda")
        if (src / "textures").is_dir():
            shutil.copytree(src / "textures", dst / "textures")
            for t in sorted((dst / "textures").iterdir()):
                shas[f"{dev}/textures/{t.name}"] = sha256(t)
        facts = asset_facts(dev, lab)
        at = UsdGeom.Xform.Define(stage, f"/World/Devices/{dev}_at")
        at.AddTranslateOp().Set(Gf.Vec3d(*(float(v) for v in s["at"])))
        at.AddRotateZOp().Set(float(s.get("yaw_deg") or 0.0))
        rp = root_path(dev)
        prim = stage.DefinePrim(rp, "Xform")
        prim.GetReferences().AddReference(f"./labdev/{dev}/{dev}.usda")
        # weld the fixed link to the world where it stands (FixedJoint, world = body0)
        fixed = DEVICES[dev][1]
        P = place_T(s["at"], s.get("yaw_deg") or 0.0)
        Tb = matmul(P, facts["links"][fixed]["T"])
        J = UsdPhysics.FixedJoint.Define(stage, f"/World/Devices/{dev}_at/labdev_mount")
        J.CreateBody1Rel().SetTargets([Sdf.Path(f"{rp}/{fixed}")])
        J.CreateLocalPos0Attr(Gf.Vec3f(*(float(Tb[i][3]) for i in range(3))))
        q = quat_wxyz_of([row[:3] for row in Tb[:3]])
        J.CreateLocalRot0Attr(Gf.Quatf(float(q[0]), float(q[1]), float(q[2]), float(q[3])))
        J.CreateLocalPos1Attr(Gf.Vec3f(0, 0, 0))
        J.CreateLocalRot1Attr(Gf.Quatf(1, 0, 0, 0))
        J.CreateCollisionEnabledAttr(False)
        J.GetPrim().SetCustomDataByKey("exowatt", {"notes": f"labdev: {dev}'s {fixed} stands on its support (welded: "
                                                            "a 5-165 kg instrument does not move on the bench)"})
        layer = stage.GetEditTarget().GetLayer()
        for j, qv in sorted((s.get("start") or {}).items()):
            start_pose(layer, rp, facts, j, float(qv))
        for k, v in sorted({**getattr(mod, "DEFAULT_STATE", {}), **(s.get("state") or {})}.items()):
            set_state(layer, rp, k, v, facts["attrs"].get(k))
        if hasattr(mod, "author_extra"):
            mod.author_extra(stage, s, facts)
        done.append(rp)
    task["labdev_assets"] = {"lab": LAB_PIN, "sha256": shas}
    return done


def start_pose(layer, rp: str, facts: dict, joint: str, q: float) -> None:
    """A start opening as the moving link's pose (the lab assets are maximal-coordinate bodies: a joint-state attribute
    would be ignored). Prismatic: moved by q (m) along the joint axis; revolute: turned by q (rad) about the joint axis
    through its anchor (body0's localPos0). Asset frame; the link must be a direct child of the asset root."""
    from pxr import Gf, Sdf, Usd, UsdGeom  # noqa: PLC0415

    j = facts["joints"].get(joint)
    if not j:
        raise ValueError(f"labdev start: no joint {joint!r} ({sorted(facts['joints'])})")
    if j["type"] not in ("prismatic", "revolute"):
        raise ValueError(f"labdev start: {joint!r} is {j['type']}")
    link = j["body1"]
    if "/" in link:
        raise ValueError(f"labdev start: {link!r} is not a direct child of the asset root")
    T = facts["links"][link]["T"]
    spec = Sdf.CreatePrimInLayer(layer, f"{rp}/{link}")
    spec.specifier = Sdf.SpecifierOver
    if j["type"] == "prismatic":
        p = [T[i][3] + q * j["axis"][i] for i in range(3)]
        a = spec.attributes.get("xformOp:translate") or Sdf.AttributeSpec(spec, "xformOp:translate", Sdf.ValueTypeNames.Double3)
        a.default = Gf.Vec3d(*p)
        return
    ops = facts["link_ops"][link]
    if not set(ops) <= {"xformOp:translate", "xformOp:orient"}:
        raise ValueError(f"labdev start: {link!r} has xform ops {ops}: only translate / orient links are turned")
    ax = Gf.Vec3d(*j["axis"]).GetNormalized()
    Rq = Gf.Rotation(ax, math.degrees(q))
    anchor = Gf.Vec3d(*j["anchor"])
    p_link = Gf.Vec3d(T[0][3], T[1][3], T[2][3])
    p_new = anchor + Rq.TransformDir(p_link - anchor)
    R_link = Gf.Matrix3d(*[T[r][c] for c in range(3) for r in range(3)])   # Gf row-vector: rows = transposed columns
    rot_link = Gf.Matrix4d().SetRotate(R_link).ExtractRotation()
    q_new = (rot_link * Rq).GetQuat()   # Gf composes left to right: the link's rotation, then the turn
    a = spec.attributes.get("xformOp:translate") or Sdf.AttributeSpec(spec, "xformOp:translate", Sdf.ValueTypeNames.Double3)
    a.default = p_new
    o = spec.attributes.get("xformOp:orient") or Sdf.AttributeSpec(spec, "xformOp:orient", Sdf.ValueTypeNames.Quatf)
    o.default = Gf.Quatf(q_new.GetReal(), Gf.Vec3f(q_new.GetImaginary()))
    order = spec.attributes.get("xformOpOrder") or Sdf.AttributeSpec(spec, "xformOpOrder", Sdf.ValueTypeNames.TokenArray,
                                                                    Sdf.VariabilityUniform)
    order.default = ["xformOp:translate", "xformOp:orient"]


def set_state(layer, rp: str, name: str, value, type_name: str | None = None) -> None:
    """An exowatt:<name> input over on the device root, in the asset's own attribute type when it has one."""
    from pxr import Sdf  # noqa: PLC0415

    spec = Sdf.CreatePrimInLayer(layer, rp)
    tn = Sdf.ValueTypeNames.Find(type_name) if type_name else None
    tn = tn if tn else (Sdf.ValueTypeNames.Bool if isinstance(value, bool) else Sdf.ValueTypeNames.Double if isinstance(value, (int, float))
          else Sdf.ValueTypeNames.String)
    a = spec.attributes.get(f"exowatt:{name}") or Sdf.AttributeSpec(spec, f"exowatt:{name}", tn, Sdf.VariabilityVarying, True)
    a.default = value


# ------------------------------------------------------------------------------------------------ overlap (pxr)
def overlaps(stage, tol_m: float = 0.001) -> dict:
    """{device: [(collider path, overlap x/y/z m)]}: every STATIC collider of the scene (not the device's own) whose world AABB
    overlaps the device's world AABB by more than tol_m on all three axes. A device's links start inside another body's
    collider -> the solver throws them out (probe 19:5xZ: a balance set 6 mm into a deck and a furnace inside a rack's
    lower decks blew their doors and keys off at 480 x 64). Conservative (AABBs): a hit is a placement to look at."""
    from pxr import Usd, UsdGeom, UsdPhysics  # noqa: PLC0415

    bc = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ["default", "guide", "render", "proxy"])
    dev = {}
    root = stage.GetPrimAtPath("/World/Devices")
    for p in (root.GetChildren() if root else []):
        if p.GetName().endswith("_at"):
            dev[p.GetName()[:-3]] = (str(p.GetPath()), bc.ComputeWorldBound(p).ComputeAlignedRange())
    out = {d: [] for d in dev}
    for p in stage.Traverse():
        if not p.HasAPI(UsdPhysics.CollisionAPI):
            continue
        s = str(p.GetPath())
        q = p
        while q and not q.HasAPI(UsdPhysics.RigidBodyAPI):
            q = q.GetParent()
        if q:            # a dynamic prop (a specimen on the pan, between the jaws) may sit inside the device's box
            continue
        r = bc.ComputeWorldBound(p).ComputeAlignedRange()
        if r.IsEmpty():
            continue
        for d, (dp, R) in dev.items():
            if s.startswith(dp + "/"):
                continue
            ov = [min(R.GetMax()[k], r.GetMax()[k]) - max(R.GetMin()[k], r.GetMin()[k]) for k in range(3)]
            if all(v > tol_m for v in ov):
                out[d].append((s, [round(v, 4) for v in ov]))
    return out


# ------------------------------------------------------------------------------------------------ static report (pxr)
def static_report(device: str, lab: Path | None = None, touching: dict | None = None) -> dict:
    """The CPU-side physics checks of lot L3 (families.md 5.2 gate 1, the static part): no limits authored; masses of
    every moving link and the ratio with each body it touches (the welded base counts as static: no ratio); the
    thinnest collider (the 10 mm rule is for loose stacked parts: device colliders are reported, not refused);
    `touching` = {moving link: [other link or external body mass kg, ...]} from the device module."""
    f = asset_facts(device, lab)
    mod = module(device)
    fixed = DEVICES[device][1]
    pairs = (touching if touching is not None else getattr(mod, "TOUCHING", {}))
    ratios = []
    for a, others in pairs.items():
        ma = f["links"].get(a, {}).get("mass") if isinstance(a, str) else float(a)
        for b in others:
            mb = float(b) if not isinstance(b, str) else (None if b == fixed else f["links"].get(b, {}).get("mass"))
            if ma and mb:
                ratios.append({"a": a, "b": b, "ma": round(ma, 4), "mb": round(mb, 4), "ratio": round(max(ma, mb) / min(ma, mb), 2)})
    thin = sorted(f["colliders"], key=lambda c: c["min_dim_mm"])[:5]
    return {"device": device, "lab": LAB_PIN, "usda_sha256": f["sha256"], "limits_authored": f["limits"],
            "links": {k: v["mass"] for k, v in f["links"].items()},
            "joints": {k: v["type"] for k, v in f["joints"].items()},
            "state_api": f["state_api"], "affordances": f["affordances"],
            "mass_ratios": ratios, "max_ratio": max((r["ratio"] for r in ratios), default=None),
            "thinnest_colliders": thin}


# ------------------------------------------------------------------------------------------------ referee
def machines(bench, cache: dict) -> dict:
    """{machine id: machine.list entry} (one server read per scoring)."""
    if "_machines" not in cache:
        ms = bench._l.run(bench.aio._t.request("machine.list"))
        cache["_machines"] = {m["id"]: m for m in ms}
    return cache["_machines"]


def state_ok(st: dict, c: dict) -> bool:
    v = st.get(c["attr"])
    if "eq" in c:
        return v == c["eq"]
    if "in" in c:
        return v in c["in"]
    if v is None:
        return False
    return (c.get("min") is None or float(v) >= float(c["min"])) and (c.get("max") is None or float(v) <= float(c["max"]))


def gt_ok(bench, c: dict, cache: dict, pose=None):
    """tasks.kit.gt: (ok, numbers) for a labdev_* check. `pose(name)` -> (stage T, prop state) as gt.score's."""
    ms = machines(bench, cache)
    kind = c["kind"]
    if kind == "labdev_state":
        m = ms[c["machine"]]
        st = m.get("state") or {}
        return state_ok(st, c), {"attr": c["attr"], "value": st.get(c["attr"])}
    dev = {"labdev_balance": "bench_scale_ne", "labdev_furnace_run": "furnace_carbolite", "labdev_caliper": "digital_caliper"}[kind]
    return module(dev).gt_ok(ms[c.get("machine", dev)], c, pose, cache)


# ------------------------------------------------------------------------------------------------ chain-judge trace hooks
# The chain judge (tasks.kit.chainjudge, lot L0) samples prop poses and machine JOINTS every 0.2 s; a device's readings
# and controller state are machine STATE (machine.list "state"). These three functions are what it needs to latch a
# goal on device state ({"kind": "labdev_state", "machine": m, "attr": a, eq | in | min/max} as a goal's `at` or a
# `during` predicate) and to take a record's reading from state ({"state": "m/attr", "at_goal": g} beside "joint").
def state_pairs(preds) -> set:
    """{(machine, attr)} named by labdev_state predicates and by {"state": "m/attr"} record readings."""
    out = set()
    for p in preds or []:
        if not isinstance(p, dict):
            continue
        if p.get("kind") == "labdev_state":
            out.add((p["machine"], p["attr"]))
        if "/" in str(p.get("state") or ""):
            out.add(tuple(p["state"].split("/", 1)))
    return out


def sample_state(ms: dict, pairs) -> dict:
    """{"m/attr": value} from one machine.list read ({id: entry}) for the trace sample's `state` block."""
    out = {}
    for m, a in sorted(pairs):
        v = ((ms.get(m) or {}).get("state") or {}).get(a)
        if v is not None:
            out[f"{m}/{a}"] = round(float(v), 6) if isinstance(v, float) else v
    return out


def at_state_ok(sample: dict, at: dict) -> bool:
    """A labdev_state predicate on one trace sample (sample["state"] from sample_state); unread = not reached."""
    k = f"{at['machine']}/{at['attr']}"
    st = sample.get("state") or {}
    if k not in st:
        return False
    return state_ok({at["attr"]: st[k]}, at)
