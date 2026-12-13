"""The P4a station as a MuJoCo model: Orb's MJCF (orb/lab-p4a, `orb apply --seam mujoco`) + the episode's scene
randomization + the contact model that makes MuJoCo behave like the lab's PhysX scene.

    built = build(scene_xml, params=sample("T1", seed, 1) [+ chaos overrides])
    built.model / built.meta (hashes, what was applied)

What is added on top of Orb's MJCF (all world-side; the robot keeps NO limits, NO clamps, NO workspace bounds):

- the episode's DR, exactly as learning.data.randomize.stage_text writes the Isaac episode stage: the cart (/World/Bench
  translate + rotateZ: every top-level ``bench/*`` body moved rigidly from the nominal cart pose), the dish and the boat
  (xy, z, yaw), the ball's size variant / mass / static + dynamic friction (chaos overrides go through the same keys);
- solver options (``ContactModel``): dt 1/480 s (2 steps per 240 Hz control tick), implicitfast, Newton, elliptic cone,
  impratio, 50 iterations (eden sim2sim: these reproduced 64/64 Genesis P4a demos);
- gravity compensation (``gravcomp=1``) on every arm body: the Isaac backend's ``gravity="ff"`` adds PhysX's
  gravity-compensation torque of the current pose every tick; MuJoCo's gravcomp is the same feed-forward;
- articulation self-collision off inside each arm (PhysX articulations: ``enabledSelfCollisions = false``) and the two
  fingers of one gripper never collide (usd_post.py FilteredPairsAPI); arm vs arm, arm vs world collide as in Isaac;
- the finger_joint2 armature (Isaac: PhysxJointAPI armature 2.94 on BOTH finger DOFs; Orb's mimic joint has none);
- materials: PhysX friction combine. Pads (``finger_pad``, combine max) 1.0; the arm's anodized aluminium 0.4 (combine
  average); station materials from orb/lab-p4a (static coefficients, combine average). MuJoCo mixes equal-priority
  geoms with max, so every average-combine pair the task touches (the ball, dish and boat against the station and the
  arm's metal) gets an explicit ``<pair>`` with the PhysX average, and its body pair is excluded from dynamic contacts;
- rolling + torsional resistance for the faceted densetone (orb/lab-p4a contact_model "densetone"), condim 6 on its pairs;
- stiff contacts (solref timeconst 2 dt: PhysX contacts are rigid), the pads 4 ms;
- opt-in ``actuators="recorded"`` (D103; default ``"ideal"`` = none of this): each arm joint's total actuator torque
  (drive + gravity compensation through the actuator) bounded by its motor's recorded ceiling (``RECORDED_CEILING``);
- the robot's cameras (top, wrist_l, wrist_r) at the openyam_bench description's optical frames, 640x480, hFOV 82 deg
  (Isaac's USD cameras; _align_camera moves them to the same spec frames); near clip 20 mm (Isaac's wrist near clip).

Nothing here reads the referee or anything Jane-facing.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
ORB_PROJECT = ROOT / "orb" / "lab-p4a"
# The station is committed prebuilt (orb/lab-p4a/build/mujoco, orb/lab-props/build/mujoco: the scene a fresh clone runs
# without the Orb toolchain; sim/mujoco/build.sh rebuilds them). JH_MJ_SCENE / JH_MJ_PROPS_SCENE point at another build.
DEFAULT_SCENE = Path(os.environ.get("JH_MJ_SCENE") or ORB_PROJECT / "build" / "mujoco" / "scene.xml")
# per-episode lab props (chaos v1 distractors_near: randomize.DISTRACTORS), their own Orb project
PROPS_PROJECT = ROOT / "orb" / "lab-props"
PROPS_SCENE = Path(os.environ.get("JH_MJ_PROPS_SCENE") or PROPS_PROJECT / "build" / "mujoco" / "scene.xml")
PROP_PREFIXES = ("chaos_distractor_", "distractor_")

# learning.data.randomize TASKS["T1"] nominal placements (lab frame) = the Orb station's lab_p4a_poses / lab_p4a_cart
NOMINAL_CART = {"xy": [-2.0, 0.24], "yaw_deg": 180.0}
NOMINAL_DISH = {"xy": [-2.44, 0.13], "yaw_deg": 0.0, "z": 0.865}
NOMINAL_BOAT = {"xy": [-2.24, 0.368], "yaw_deg": 0.0, "z": 0.865}
# lab-equip densetone size variants (assets/equipment/densetone: d10 d13 d16 d19 d25 d32; d25 = the 28 mm default ball)
BALL_DIAMETER = {"d25": 0.028, "d19": 0.01902}
BALL_MASS = {"d25": 0.02602, "d19": 0.00816}

ARM_PREFIXES = ("bench/left_arm/", "bench/right_arm/")
BALL, DISH, BOAT = "densetone", "sample_dish/body", "alumina_boat_crucible/body"
DYNAMIC_STATION = (BALL, DISH, BOAT, "power_unit_black_case", "gray_disc_with_rod", "steel_fittings_on_bench")
STATIC_STATION = ("bench_mobile_3", "thermocouple_bundle_on_bench_mobile_3", "braided_cable_bundle_on_bench_mobile_3",
                  "paper_bag_on_bench_mobile_3")
PAD_MU, METAL_MU = 1.0, 0.4  # usd_post.py: finger_pad static 1.0 (combine max), anodized_aluminium static 0.4 (average)


@dataclass
class ContactModel:
    """MuJoCo's side of the contact model (orb/lab-p4a station.orb contact_model blocks)."""

    timestep: float = 1.0 / 480.0
    substeps: int = 2  # MuJoCo steps per control tick (control 240 Hz, as the Isaac backend's physics_hz)
    integrator: str = "implicitfast"
    solver: str = "Newton"
    cone: str = "elliptic"
    impratio: float = 10.0
    iterations: int = 50
    ls_iterations: int = 50
    stiff_timeconst: float = 2.0 / 480.0  # 2 * timestep (refsafe floor): rigid contacts as PhysX
    pad_timeconst: float = 0.004
    ball_rolling_tip_tan: float = 0.18383  # lab-equip densetone facets tip_tan_mean: rolling length = r * tip_tan
    ball_torsional: float = 0.001  # m
    restitution: bool = False  # True: PhysX restitution (min-combined) as the contact damping ratio of the ball's pairs


@dataclass
class Built:
    model: object
    spec: object
    meta: dict = field(default_factory=dict)


def _yaw_quat(yaw: float) -> np.ndarray:
    return np.array([math.cos(yaw / 2), 0.0, 0.0, math.sin(yaw / 2)])


def _qmul(a, b) -> np.ndarray:
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return np.array([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2])


def _rot(q) -> np.ndarray:
    w, x, y, z = np.asarray(q, float) / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _quat_of(R) -> np.ndarray:
    import mujoco

    q = np.zeros(4)
    mujoco.mju_mat2Quat(q, np.asarray(R, float).reshape(-1))
    return q


def restitution_to_dampratio(e: float) -> float:
    """Damping ratio zeta of a spring-damper contact whose coefficient of restitution is e: e = exp(-pi zeta / sqrt(1 - zeta^2))."""
    if e <= 0:
        return 1.0
    L = -math.log(e)
    return L / math.sqrt(math.pi ** 2 + L ** 2)


def sha256_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def scene_digest(scene_xml: Path) -> str:
    """sha256 over scene.xml and every asset it references (the model identity that goes into rows / the exam digest)."""
    scene_xml = Path(scene_xml)
    h = hashlib.sha256(scene_xml.read_bytes())
    for f in sorted((scene_xml.parent / "assets").glob("*")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def materials(scene_xml: Path) -> dict:
    """PhysX materials of the station parts from Orb's IR (``orb ir orb/lab-p4a > build/ir.json``, sim/mujoco/build.sh):
    {part: {mu_static, mu_dynamic, restitution, ...}}; {} when the IR is not there (then MJCF geom friction = static)."""
    ir = Path(scene_xml).parent.parent / "ir.json"
    if not ir.exists():
        return {}
    d = json.loads(ir.read_text())
    return {k: {a: v for a, v in p.items() if a.startswith("mu_") or a in ("restitution", "friction_combine")}
            for k, p in (d.get("parts") or {}).items() if "mu_static" in p}


# D103 actuators as recorded (opt-in, the lab cell's `actuators` variant mirrored): each arm joint's total actuator torque
# (drive + feed-forward, gravity compensation routed through the actuator: actgravcomp) is bounded by its motor's
# recorded ceiling, the lower of the motor's peak and the driver's MIT torque range (openyam-bench specs/motors.md):
#   J1-J3 DM-J4340P-2EC: TMAX 28 N*m (factory MIT range, Seeed/Damiao; i2rt +-28), peak 40 (V1.1; V1.0 27) -> 28
#   J4-J6 DM-J4310-2EC:  TMAX 10 N*m, peak 12.5 (V1.2; V1.1 7) -> 10
#   gripper DM-J4310-2EC: TMAX 10 N*m / r 0.0174949 m/rad (Anvil SDK) = 571.6 N on finger_joint1
# Physics, not a limit: no joint range, no ctrl range, no speed bound (physical-ai-lab robots/docs/actuators.md).
ACTUATORS = ("ideal", "recorded")
RECORDED_CEILING = {1: 28.0, 2: 28.0, 3: 28.0, 4: 10.0, 5: 10.0, 6: 10.0, "finger_joint1": 571.6}


def effective_params(params: dict | None, overrides: dict | None) -> dict:
    """learning.data.randomize.stage_text's rule: the stage uses {**params, **overrides}."""
    return {**(params or {}), **(overrides or {})}


def build(scene_xml: str | Path | None = None, params: dict | None = None, overrides: dict | None = None,
          contact: ContactModel | None = None, cameras: dict | None = None, extra_bodies: list | None = None,
          actuators: str = "ideal") -> Built:
    """Compile the episode's model. ``params`` = learning.data.randomize.sample("T1", seed, level) (None = nominal),
    ``overrides`` = a chaos scenario's server_overrides(params). ``cameras`` = {name: (mount body, optical pose 4x4 in the
    mount body's frame, width, height, hfov_deg)} from the openyam_bench description."""
    import mujoco

    scene_xml = Path(scene_xml or DEFAULT_SCENE)
    if not scene_xml.exists():
        raise FileNotFoundError(f"{scene_xml}: build it first: orb apply {ORB_PROJECT} --seam mujoco (sim/README.md)")
    c = contact or ContactModel()
    p = effective_params(params, overrides)
    spec = mujoco.MjSpec.from_file(str(scene_xml))
    meta: dict = {"scene_xml": str(scene_xml), "scene_sha256": scene_digest(scene_xml), "contact_model": asdict(c), "applied": {}}

    # ---------------------------------------------------------------- options
    o = spec.option
    o.timestep = c.timestep
    o.integrator = getattr(mujoco.mjtIntegrator, "mjINT_" + c.integrator.upper())
    o.solver = getattr(mujoco.mjtSolver, "mjSOL_" + c.solver.upper())
    o.cone = getattr(mujoco.mjtCone, "mjCONE_" + c.cone.upper())
    o.impratio = c.impratio
    o.iterations = c.iterations
    o.ls_iterations = c.ls_iterations
    o.gravity = [0.0, 0.0, -9.81]  # the lab PhysicsScene: (0, 0, -1) x 9.81

    # ---------------------------------------------------------------- the episode's placements (randomize.stage_text)
    cart = p.get("cart") or NOMINAL_CART
    if cart != NOMINAL_CART:
        T0 = np.eye(4)
        T0[:3, :3] = _rot(_yaw_quat(math.radians(NOMINAL_CART["yaw_deg"])))
        T0[:2, 3] = NOMINAL_CART["xy"]
        T1 = np.eye(4)
        T1[:3, :3] = _rot(_yaw_quat(math.radians(float(cart["yaw_deg"]))))
        T1[:2, 3] = cart["xy"]
        D = T1 @ np.linalg.inv(T0)
        for b in spec.worldbody.bodies:
            if b.name.startswith("bench/"):
                Tb = np.eye(4)
                Tb[:3, :3] = _rot(b.quat)
                Tb[:3, 3] = b.pos
                Tn = D @ Tb
                b.pos = Tn[:3, 3]
                b.quat = _quat_of(Tn[:3, :3])
        meta["applied"]["cart"] = cart
    # chaos v2 missing_object: the stage layer deactivates 1-2 bench neighbours; here they leave the model
    removed, meshes = [], set()
    for name in p.get("remove") or []:
        b = spec.body(name)
        if b is None:
            raise KeyError(f"remove: no body {name!r} in {scene_xml.name}")
        meshes |= {g.meshname for g in b.find_all(mujoco.mjtObj.mjOBJ_GEOM) if g.meshname}
        spec.delete(b)
        removed.append(name)
    if meshes:  # their meshes too (an unreferenced mesh is still compiled, and a thin label has no volume)
        used = {g.meshname for g in spec.geoms if g.meshname}
        for mn in sorted(meshes - used):
            spec.delete(spec.mesh(mn))
    if removed:
        meta["applied"]["removed"] = removed
    # distractors (randomize level 2 / chaos distractors_near): lab asset props referenced at (x, y, z) + yaw
    for dd in p.get("distractors") or []:
        if not PROPS_SCENE.exists():
            raise FileNotFoundError(f"{PROPS_SCENE}: build it first (sim/mujoco/build.sh)")
        child = mujoco.MjSpec.from_file(str(PROPS_SCENE))  # a fresh copy per prop (attach moves the body)
        mdir = PROPS_SCENE.parent / (child.compiler.meshdir or "")
        for m in child.meshes:  # the parent resolves mesh files against its own meshdir: make them absolute
            m.file = str((mdir / m.file).resolve())
        child.option.impratio = spec.option.impratio  # the parent's options win anyway: say so, no attach warning
        child.visual.map.znear = spec.visual.map.znear
        meta["props_sha256"] = scene_digest(PROPS_SCENE)
        src = child.body(dd["asset"])
        if src is None:
            raise KeyError(f"distractor asset {dd['asset']!r} not in {PROPS_SCENE} (orb/lab-props)")
        fr = spec.worldbody.add_frame(pos=[float(dd["xy"][0]), float(dd["xy"][1]), float(dd.get("z", 0.865))],
                                      quat=_yaw_quat(math.radians(float(dd.get("yaw_deg", 0.0)))))
        fr.attach_body(src, f"{dd['name']}/", "")
        meta["applied"].setdefault("distractors", []).append(dd)
    for key, body, nominal in (("dish", DISH, NOMINAL_DISH), ("boat", BOAT, NOMINAL_BOAT)):
        d = p.get(key)
        if d:
            b = spec.body(body)
            b.pos = [float(d["xy"][0]), float(d["xy"][1]), float(d.get("z", nominal["z"]))]
            b.quat = _yaw_quat(math.radians(float(d.get("yaw_deg", 0.0))))
            meta["applied"][key] = d
    ball = p.get("ball") or {}
    size = ball.get("size") or "d25"
    if size not in BALL_DIAMETER:
        raise ValueError(f"ball size {size!r}: MuJoCo has {sorted(BALL_DIAMETER)} (lab-equip variants not ported yet)")
    bb = spec.body(BALL)
    scale = BALL_DIAMETER[size] / BALL_DIAMETER["d25"]
    ball_geoms = [g for g in bb.geoms if g.contype or g.conaffinity]
    vis_geoms = [g for g in bb.geoms if not (g.contype or g.conaffinity)]
    for g in bb.geoms:
        g.size = [g.size[0] * scale, g.size[1], g.size[2]]
    if ball.get("mass_kg") or size != "d25":
        m = float(ball.get("mass_kg") or BALL_MASS[size])
        r = BALL_DIAMETER[size] / 2
        bb.mass = m
        # PhysX keeps an authored diagonalInertia when only physics:mass is overridden (randomize mass DR); a size
        # variant brings its own inertia (solid sphere)
        if size != "d25":
            I = 0.4 * m * r * r
            bb.fullinertia = [I, I, I, 0.0, 0.0, 0.0]
    mu_ball = float(ball["static_mu"]) if ball.get("static_mu") is not None else float(ball_geoms[0].friction[0])
    r_ball = float(ball_geoms[0].size[0])
    meta["applied"]["ball"] = {"size": size, "radius": r_ball, "mass": bb.mass, "static_mu": mu_ball, "visual_geoms": len(vis_geoms)}

    # ---------------------------------------------------------------- gravity compensation, armature, self-collision
    arm_bodies = {pre: [b for b in spec.bodies if b.name.startswith(pre)] for pre in ARM_PREFIXES}
    for bs in arm_bodies.values():
        for b in bs:
            b.gravcomp = 1.0
    for pre in ARM_PREFIXES:
        f1 = spec.joint(pre + ("follower_l_" if "left" in pre else "follower_r_") + "finger_joint1")
        f2 = spec.joint(pre + ("follower_l_" if "left" in pre else "follower_r_") + "finger_joint2")
        f2.armature = f1.armature
    if actuators not in ACTUATORS:
        raise ValueError(f"actuators {actuators!r}: one of {ACTUATORS}")
    if actuators == "recorded":   # D103 (see RECORDED_CEILING); "ideal" = the model exactly as before
        rec = {}
        for pre in ARM_PREFIXES:
            fl = "follower_l_" if "left" in pre else "follower_r_"
            for k in range(1, 7):
                j = spec.joint(pre + fl + f"joint{k}")
                j.actfrclimited = mujoco.mjtLimited.mjLIMITED_TRUE
                j.actfrcrange = [-RECORDED_CEILING[k], RECORDED_CEILING[k]]
                j.actgravcomp = 1   # the gravity feed-forward is part of the motor's torque (Isaac: folded into the drive)
                rec[j.name] = RECORDED_CEILING[k]
            jf = spec.joint(pre + fl + "finger_joint1")
            jf.actfrclimited = mujoco.mjtLimited.mjLIMITED_TRUE
            jf.actfrcrange = [-RECORDED_CEILING["finger_joint1"], RECORDED_CEILING["finger_joint1"]]
            rec[jf.name] = RECORDED_CEILING["finger_joint1"]
        meta["applied"]["actuators"] = {"variant": "recorded", "ceilings": rec}
    have = {(e.bodyname1, e.bodyname2) for e in spec.excludes} | {(e.bodyname2, e.bodyname1) for e in spec.excludes}
    for bs in arm_bodies.values():
        names = [b.name for b in bs]
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                if (names[i], names[j]) not in have:
                    spec.add_exclude(bodyname1=names[i], bodyname2=names[j])
                    have.add((names[i], names[j]))
                    have.add((names[j], names[i]))

    # ---------------------------------------------------------------- materials (PhysX combine via MuJoCo priority)
    # PhysX picks the pair's combine mode by priority max > multiply > min > average; MuJoCo uses the higher-priority
    # geom's friction (equal priority: max). So: pads (combine max, 1.0) priority 3 = always 1.0 as in PhysX; the ball
    # priority 2 with the average of its static coefficient and the dish / boat glass + alumina (0.5) it rests and rolls
    # on; boat, dish and the free clutter priority 1 with the average of their DYNAMIC coefficient and the bench's (what
    # a shove slides on); bench, static clutter, the arm's aluminium priority 0. No explicit pairs needed.
    mats = materials(scene_xml)
    stiff = [c.stiff_timeconst, 1.0]
    bench_dyn = mats.get("bench_mobile_3", {}).get("mu_dynamic", 0.35)
    k = 0
    pads = 0
    for b in spec.bodies:
        for g in b.geoms:
            if not (g.contype or g.conaffinity):
                continue
            if not g.name:
                g.name = f"{b.name}#c{k}"
                k += 1
            g.condim, g.margin, g.solref = 3, 0.0, stiff
            if b.name.startswith(ARM_PREFIXES):
                mesh = (g.meshname or "").split("/")[-1]
                pad = "finger" in b.name and re.search(r"finger_c\d+$", mesh) is not None and "mount" not in mesh
                g.friction = [PAD_MU if pad else METAL_MU, 0.005, 0.0001]
                g.priority = 3 if pad else 0
                if pad:
                    g.solref = [c.pad_timeconst, 1.0]
                    pads += 1
            elif b.name == BALL:
                continue
            elif b.name.startswith(PROP_PREFIXES):  # free lab props: like the free clutter (PhysX average on the bench)
                dyn = prop_mu_dynamic().get(b.name.split("/")[-1], float(g.friction[0]))
                g.friction = [0.5 * (dyn + bench_dyn), 0.005, 0.0001]
                g.priority = 1
            elif b.name in DYNAMIC_STATION:
                item = b.name.split("/")[0]
                m = mats.get(item if item in mats else item + "_body", {})
                dyn = float(m.get("mu_dynamic", g.friction[0]))
                g.friction = [0.5 * (dyn + bench_dyn), 0.005, 0.0001]
                g.priority = 1
            else:
                g.priority = 0
    support_mu = 0.5  # sample_dish glass + alumina boat static (orb/lab-p4a station.gen.orb)
    roll = r_ball * c.ball_rolling_tip_tan
    for g in ball_geoms:
        g.friction = [0.5 * (mu_ball + support_mu), c.ball_torsional, roll]
        g.condim = 6
        g.priority = 2
    meta["applied"]["ball"]["contact_mu"] = 0.5 * (mu_ball + support_mu)
    meta["applied"]["ball_rolling_m"] = roll
    meta["applied"]["pads"] = pads

    # ---------------------------------------------------------------- cameras (the robot's own; depth only by policy)
    for name, cam in (cameras or {}).items():
        mount, T, w, h, hfov = cam
        T = np.asarray(T, float)
        R = T[:3, :3] @ np.diag([1.0, -1.0, -1.0])  # optical (+z fwd, +y down) -> MuJoCo camera (-z fwd, +y up)
        parent = spec.body(mount)
        fovy = math.degrees(2 * math.atan(math.tan(math.radians(hfov) / 2) * h / w))
        parent.add_camera(name=f"jh/{name}", pos=T[:3, 3], quat=_quat_of(R), fovy=fovy)
    spec.visual.global_.offwidth = max(int(spec.visual.global_.offwidth), 640)
    spec.visual.global_.offheight = max(int(spec.visual.global_.offheight), 480)

    for eb in extra_bodies or []:  # world_spawn: static boxes etc. (chaos obstacles), added before compile
        add_box(spec, **eb)
    # visual-only meshes (scan labels, cable bundles) can be flat: their (unused, mass 0) inertia as a shell
    vis_meshes = {g.meshname for b in spec.bodies for g in b.geoms if g.meshname and not (g.contype or g.conaffinity)}
    for g in spec.worldbody.geoms:
        if g.meshname and not (g.contype or g.conaffinity):
            vis_meshes.add(g.meshname)
    for mname in vis_meshes:
        spec.mesh(mname).inertia = mujoco.mjtMeshInertia.mjMESH_INERTIA_SHELL

    model = spec.compile()
    # near clip 20 mm (Isaac wrist cameras' near plane, past the 12 mm lens barrel), far 20 m (Isaac clipping range)
    model.vis.map.znear = 0.02 / max(model.stat.extent, 1e-6)
    model.vis.map.zfar = 20.0 / max(model.stat.extent, 1e-6)
    meta["nbody"], meta["ngeom"], meta["nv"] = int(model.nbody), int(model.ngeom), int(model.nv)
    return Built(model=model, spec=spec, meta=meta)


def prop_mu_dynamic() -> dict:
    """PhysX dynamic friction of each lab prop (orb/lab-props/props.gen.orb, generated from the lab's assets)."""
    out, cur = {}, None
    f = PROPS_PROJECT / "props.gen.orb"
    for line in f.read_text().splitlines() if f.exists() else []:
        m = re.match(r'part "([^"]+)"', line)
        if m:
            cur = m.group(1)
        m = re.search(r"mu_dynamic = ([0-9.]+)", line)
        if m and cur:
            out[cur] = float(m.group(1))
    return out


def add_box(spec, name: str, size, pos, quat=(1, 0, 0, 0), mass: float = 0.0, friction: float = 0.8, rgba=(0.32, 0.33, 0.36, 1)):
    """A box prop (world_spawn kind=box): mass 0 = static (welded to the world), else a free body."""
    import mujoco

    b = spec.worldbody.add_body(name=name, pos=list(pos), quat=list(quat))
    if mass > 0:
        b.add_freejoint(name=f"{name}/free")
    g = b.add_geom(name=f"{name}#c0", type=mujoco.mjtGeom.mjGEOM_BOX, size=[s / 2 for s in size], rgba=list(rgba),
                   friction=[friction, 0.005, 0.0001], solref=[2.0 / 480.0, 1.0], condim=3)
    if mass > 0:
        g.mass = mass
    return b


def model_report(built: Built) -> dict:
    """What the compiled model says about limits (must be none) and the station (for tests and rows)."""
    m = built.model
    import mujoco

    lim = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT, j) for j in range(m.njnt) if m.jnt_limited[j]]
    ctrl = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_ACTUATOR, a) for a in range(m.nu) if m.actuator_ctrllimited[a]]
    force = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_ACTUATOR, a) for a in range(m.nu) if m.actuator_forcelimited[a]]
    jforce = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT, j) for j in range(m.njnt) if getattr(m, "jnt_actfrclimited", np.zeros(m.njnt))[j]]
    return {"limited_joints": lim, "ctrllimited_actuators": ctrl, "forcelimited_actuators": force, "actfrclimited_joints": jforce,
            "nbody": int(m.nbody), "ngeom": int(m.ngeom), "nu": int(m.nu), "timestep": float(m.opt.timestep)}


if __name__ == "__main__":
    import sys

    b = build(sys.argv[1] if len(sys.argv) > 1 else None)
    print(json.dumps({**model_report(b), "meta": b.meta}, indent=1, default=str))
