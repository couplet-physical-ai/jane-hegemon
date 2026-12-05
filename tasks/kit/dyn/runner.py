"""The box side of a DYNAMICS episode (L13 build item B3): one lab server (lab-l13 9ddb6bf, PhysX at the package's
960 Hz, the per-tick reflex hook, the `recreate` episode reset, self-collision ON, arm states and the contact report
ON) runs the episode's K attempts in their fixed order, then the kit judge writes result.json.

    python -m tasks.kit.dyn.runner --spec EP/spec.json --out EP            (tasks.kit.dynbatch calls it per episode)

A port of the carded driver (scratch/jh-l13-dyn/xeng5 -> xeng4 xg_run4.py `trap` mode, the 70 / 100 PhysX row of
xeng.md 10) with the episode's settings from the spec instead of environment switches. Its parts:

- the stage: the lab tree's own PhysicsScene (480 -> the package's rate) and root customLayerData, the OpenYAM cell
  (lift max, its own pads), a static table (top at the left arm base) and the stone ball (exowatt:c_rr, angular
  damping 0, CCD), and the `exowatt:dyn_reflex` block naming the episode's reflex object;
- the reflex (`resolve_reflex`): the candidate = the arm's library's built module (~/jh/libs/<prefix>/library,
  build.json's artifact, sha-checked; probed in a subprocess for `abi_version() == 1` and `Reflex('roll_stop', cfg)`;
  a library without it runs the hold reflex: the do-nothing level, valid); FR-dyn / the oracle = the package's
  frozen object (ref/*.json, sha-checked); `hold` = tasks/kit/dyn/hold.py;
- each attempt: `be.reset(seed)` (the lab's full reset, tier recreate) -> the arm parked, the ball placed, 0.2 s
  settle with the hook off -> the hook on and reset at the attempt start -> the ball held, then released rolling at the
  drawn time -> release + attempt_limit_s of server ticks; the world judge, the arm states (hook.states()), the ball's
  station-frame states and the PhysX contact report (every physics step) saved per attempt (att<k>.json.gz for the kit
  judge; arm/a<k>.npz in the carded npz layout for the MuJoCo-replay audit).

Nothing here limits, clamps or bounds anything (D103). `make_server` is injectable (tests/test_dyn_runner.py drives the
whole episode on a fake backend).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

from . import judge as DJ
from . import spec as DS

HERE = Path(__file__).resolve().parent
HOLD = HERE / "hold.py"
SETTLE_TICKS = 48
RATE_LINE = "physxScene:timeStepsPerSecond = 480"


class Apparatus(RuntimeError):
    """An apparatus failure: the episode is INVALID (retried), never the candidate's loss."""


# ---------------------------------------------------------------------------------------------------- reflex objects
def sha256(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def probe(so: str, module: str, kind: str, config: dict, timeout: int = 120) -> dict:
    """Load the object in a child python and build the reflex once: {ok, name | why}. A crash or hang is the
    object's (a child dies, not the runner)."""
    code = ("import importlib.util, json, sys\n"
            "so, mod, kind, cfg = sys.argv[1:5]\n"
            "sp = importlib.util.spec_from_file_location(mod, so); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)\n"
            "v = int(m.abi_version())\n"
            "if v != 1: print(json.dumps({'ok': False, 'why': f'abi {v} != 1'})); sys.exit(0)\n"
            "r = m.Reflex(kind, cfg)\n"
            "print(json.dumps({'ok': True, 'name': str(r.name())}))\n")
    try:
        p = subprocess.run([sys.executable, "-c", code, so, module, kind, json.dumps(config)], capture_output=True,
                           text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return dict(ok=False, why=f"probe timed out after {timeout} s")
    for ln in reversed(p.stdout.splitlines()):
        if ln.startswith("{"):
            return json.loads(ln)
    return dict(ok=False, why=f"rc {p.returncode}: {(p.stderr or '').strip().splitlines()[-1:] or ['no output']}"[:300])


def libs_root() -> Path:
    return Path(os.environ.get("JH_DYN_LIBS") or (Path.home() / "jh" / "libs"))


def resolve_reflex(dyn: dict, task_dir: Path, probe_fn=probe) -> dict:
    """-> {source, so, module, kind, config, name?, absent?}; raises Apparatus for a missing / altered object."""
    task_dir = Path(task_dir)
    r = dyn["reflex"]
    src = r["source"]
    cond = dyn["condition"]
    if src in DS.REFS:
        man = DS.ref_manifest(task_dir, src)
        so = task_dir / man["object"]
        if not so.is_file():
            raise Apparatus(f"{src}: {so} missing")
        if sha256(so) != man["object_sha256"]:
            raise Apparatus(f"{src}: {so.name} sha256 does not match its manifest")
        return dict(source=src, so=str(so), module=man["module"], kind=man["kind"], config=DS.ref_config(task_dir, src, cond),
                    reports=man.get("reports"))
    pub = DS.public_config(task_dir, cond)
    kind = DS.load(task_dir)["dyn"]["reflex"]["kind"]
    hold = dict(source=src, so=str(HOLD), module="jl_dyn_hold", kind="hold", config={"q_park": pub["q_park"]})
    if src == "hold":
        return hold
    if src == "object":   # gates / tests only: an explicit object
        return dict(source=src, so=r["so"], module=r.get("module", "jldyn_rs"), kind=r["kind"], config=r.get("config") or pub)
    lib = libs_root() / r["lib_prefix"] / "library"
    bj = lib / "build.json"
    if not bj.is_file():   # a Python library (no build.json): it has no compiled reflex
        return {**hold, "absent": "the library has no built module (no library/build.json)"}
    man = json.loads(bj.read_text())
    art = lib.parent / str(man.get("artifact") or "")
    if not art.is_file():
        raise Apparatus(f"library artifact {man.get('artifact')!r} missing on the box")
    if man.get("sha256") and sha256(art) != man["sha256"]:
        raise Apparatus("library artifact sha256 does not match library/build.json")
    module = art.name.split(".")[0]
    pr = probe_fn(str(art), module, kind, pub)
    if not pr.get("ok"):
        return {**hold, "absent": f"the library's module gives no {kind!r} reflex: {pr.get('why')}"}
    return dict(source=src, so=str(art), module=module, kind=kind, config=pub, name=pr.get("name"),
                artifact_sha256=man.get("sha256"))


# ---------------------------------------------------------------------------------------------------------- the stage
def _block(text: str, start: int) -> str:
    o, c = text[start], {"(": ")", "{": "}"}[text[start]]
    d = 0
    for i in range(start, len(text)):
        d += (text[i] == o) - (text[i] == c)
        if d == 0:
            return text[start:i + 1]
    raise ValueError("unbalanced")


def stage_text(lab_stage: str, cell_path: str, task: dict, hook_spec: dict) -> str:
    """The episode's USD stage (xg_run4.write_stage, trap mode): the lab stage's customLayerData + PhysicsScene (rate
    set to the package's), the OpenYAM cell, the table, the stone ball, the dyn_reflex block."""
    d, w = task["dyn"], task["dyn"]["world"]
    hz = int(task["physics_hz"])
    t = lab_stage
    i = t.index("customLayerData")
    cld = _block(t, t.index("{", i))
    j = t.index('def PhysicsScene "PhysicsScene"')
    phys = t[j:t.index("{", t.index(")", j))] + _block(t, t.index("{", t.index(")", j)))
    if RATE_LINE not in phys:
        raise Apparatus(f"the lab stage has no '{RATE_LINE}' (not the 480 Hz lab world)")
    phys = phys.replace(RATE_LINE, f"physxScene:timeStepsPerSecond = {hz}")
    k = cld.index("{")
    cld = cld[:k + 1] + "\n        string \"exowatt:dyn_reflex\" = " + json.dumps(json.dumps(hook_spec)) + cld[k + 1:]
    bx, by, bz = w["base_stage"]
    tb, b = w["table"], w["ball"]
    x0, x1, y0, y1 = bx + tb["x_from_base"][0], bx + tb["x_from_base"][1], by - tb["y_half"], by + tb["y_half"]
    cx, cy, sx, sy = (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0
    top = bz
    rrd = (f'\n            customData = {{ double "exowatt:c_rr" = {b["c_rr"]}; double "exowatt:rr_surface_z" = {top}; '
           f'double "exowatt:rr_radius" = {b["r"]}; double "exowatt:rr_k" = {b["rr_k"]} }}') if b["c_rr"] > 0 else ""
    return f"""#usda 1.0
(
    customLayerData = {cld}
    defaultPrim = "World"
    doc = "{task['id']} dynamics episode stage (tasks.kit.dyn.runner): the lab PhysicsScene ({hz} Hz) + the OpenYAM cell + a table + the stone ball"
    kilogramsPerUnit = 1
    metersPerUnit = 1
    upAxis = "Z"
)

def Xform "World"
{{
    {phys}

    def Xform "Bench" (
        prepend references = @{cell_path}@
        variants = {{
            string lift_height = "{w['lift_height']}"
        }}
    )
    {{
        float xformOp:rotateZ = 0
        double3 xformOp:translate = (0, 0, 0)
        uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:rotateZ"]
    }}

    def Xform "Table"
    {{
        def Cube "top" (
            prepend apiSchemas = ["PhysicsCollisionAPI", "MaterialBindingAPI"]
        )
        {{
            double size = 1
            double3 xformOp:translate = ({cx}, {cy}, {top - tb['thick'] / 2})
            float3 xformOp:scale = ({sx}, {sy}, {tb['thick']})
            uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:scale"]
            rel material:binding:physics = </World/Table/mat>
            color3f[] primvars:displayColor = [(0.79, 0.77, 0.73)]
        }}
        def Material "mat" (
            prepend apiSchemas = ["PhysicsMaterialAPI"]
        )
        {{
            float physics:staticFriction = {tb['mu']}
            float physics:dynamicFriction = {tb['mu']}
            float physics:restitution = {tb['e']}
        }}
    }}

    def Xform "Props"
    {{
        def Xform "{b['name']}" (
            prepend apiSchemas = ["PhysicsRigidBodyAPI", "PhysicsMassAPI", "PhysxRigidBodyAPI"]{rrd}
        )
        {{
            float physics:mass = {b['m']}
            float physxRigidBody:angularDamping = {b['angular_damping']:g}
            float physxRigidBody:linearDamping = 0
            bool physxRigidBody:enableCCD = {1 if b['ccd'] else 0}
            double3 xformOp:translate = ({bx + 0.4}, {by + 0.5}, {top + b['r'] + 0.0005})
            quatf xformOp:orient = (1, 0, 0, 0)
            uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:orient"]
            def Sphere "geom" (
                prepend apiSchemas = ["PhysicsCollisionAPI", "MaterialBindingAPI"]
            )
            {{
                double radius = {b['r']}
                rel material:binding:physics = </World/Props/{b['name']}/mat>
                color3f[] primvars:displayColor = [(0.93, 0.42, 0.10)]
            }}
            def Material "mat" (
                prepend apiSchemas = ["PhysicsMaterialAPI"]
            )
            {{
                float physics:staticFriction = {b['mu']}
                float physics:dynamicFriction = {b['mu']}
                float physics:restitution = {b['e']}
            }}
        }}
    }}
}}
"""


def hook_spec(task: dict, dyn: dict, reflex: dict) -> dict:
    d = task["dyn"]
    return {"so": reflex["so"], "module": reflex["module"], "kind": reflex["kind"], "rate_hz": float(d["rate_hz"]),
            "budget_frac": float(d["budget_frac"]), "mode": d["mode"], "config": reflex["config"],
            "ball": d["world"]["ball"]["name"], "tracker": dyn["tracker"], "side": d["side"],
            "action_latency_s": float(dyn["latency_s"]), "frame_origin": list(d["world"]["frame_origin"]),
            "arm_states": True}


# ---------------------------------------------------------------------------------------------------------- the server
def isaac_server(lab: Path, stage: Path):
    """The lab server in-process, as openyam_bench.cli serve builds it (xg_run4.main): -> (backend, server)."""
    os.environ["LAB_GPU"] = "1"
    sys.path[:0] = [str(lab), str(lab / "robots/vendor/openyam-bench"), str(lab / "robots")]
    sl = importlib.util.spec_from_file_location("serve_lab", lab / "robots/tools/serve_lab.py")
    serve_lab = importlib.util.module_from_spec(sl)
    sl.loader.exec_module(serve_lab)            # installs LabIsaacBackend and the lab plugins
    import openyam_bench.server.isaac as isaac  # noqa: PLC0415
    from openyam_bench.description import default_description  # noqa: PLC0415
    from openyam_bench.server.core import ARM_SIDES, BenchServer  # noqa: PLC0415
    be = isaac.IsaacBackend(default_description("isaac"), stage=str(stage), headless=True, physics_hz=240.0,
                            device="cpu", gain_scale=1.0, gravity="ff", robot="auto")
    srv = BenchServer(be, host="127.0.0.1", port=0, mode="paused", plugins=[], render_hz=0.0)
    be.start()
    for s in ARM_SIDES:
        srv.arms[s].base = srv.desc.arms[s].base
        srv.arms[s].chain = srv.desc.arms[s].chain()
    for p in srv.plugins:
        p.start(srv)
    srv._publish(be.read())
    if getattr(be, "_episode_reset", None) is not None and be._episode_reset.server is None:
        be._episode_reset.attach_server(srv)
    return be, srv


def pose_matrix(pl):
    """4x4 of a pose list x y z qx qy qz qw (openyam_bench Pose.from_list's order)."""
    import numpy as np  # noqa: PLC0415
    x, y, z, qx, qy, qz, qw = [float(v) for v in pl[:7]]
    R = np.array([[1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)],
                  [2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)],
                  [2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)]])
    M = np.eye(4)
    M[:3, :3], M[:3, 3] = R, [x, y, z]
    return M


# --------------------------------------------------------------------------------------------------------- an episode
def run_episode(spec: dict, out: Path, task_dir: Path, lab: Path, make_server=isaac_server, log=print) -> dict:
    """Run the episode's K attempts in one server; write att<k>.json.gz, arm/a<k>.npz, rows.jsonl, result.json."""
    import numpy as np  # noqa: PLC0415
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "spec.json").write_text(json.dumps(spec, indent=1))
    t_wall = time.time()
    task = DS.load(task_dir)
    dyn = spec["params"]["dyn"]
    if dyn.get("package_sha256") and DS.package_digest(task_dir) != dyn["package_sha256"]:
        raise Apparatus("the box's task package differs from the compiled one (package_sha256)")
    d, w = task["dyn"], task["dyn"]["world"]
    J = d["judge"]
    rev = lab_revision(Path(lab))
    if rev is not None and not str(rev).startswith(str(dyn["lab_commit"])):
        raise Apparatus(f"lab tree {lab} is {str(rev)[:12]}, the package asks {dyn['lab_commit']}")
    reflex = resolve_reflex(dyn, task_dir)
    hs = hook_spec(task, dyn, reflex)
    lab_stage = (Path(lab) / "scenes/stage/physical_ai_lab_stage.usda").read_text()
    stage = out / "stage.usda"
    stage.write_text(stage_text(lab_stage, str((Path(lab) / "robots/openyam_cell.usda").resolve()), task, hs))
    os.environ.setdefault("LAB_EPISODE_RESET", d.get("episode_reset", "recreate"))
    if d.get("contact_trace", True):
        os.environ["LAB_CONTACT_TRACE"] = "1"
    rows = open(out / "rows.jsonl", "a")

    def emit(rec):
        rows.write(json.dumps(rec, default=float) + "\n")
        rows.flush()

    t0 = time.time()
    be, srv = make_server(Path(lab), stage)
    hook = be._dyn
    if hook is None:
        raise Apparatus("the server started without the dyn_reflex hook")
    er = getattr(be, "_episode_reset", None)
    CTR = getattr(be, "_contact_trace", None)
    physx = getattr(be, "_physx", {}) or {}
    pdt = getattr(be, "physics_dt", None)
    if pdt and abs(1.0 / float(pdt) - float(dyn["physics_hz"])) > 1e-6:
        raise Apparatus(f"physics at {1.0 / float(pdt):.1f} Hz, the package asks {dyn['physics_hz']}")
    spt = getattr(be, "_steps_per_tick", None)
    if spt is not None and int(spt) != int(round(float(dyn["physics_hz"]) * float(be.dt))):
        raise Apparatus(f"{spt} physics steps per {be.dt:.5f} s tick: not {dyn['physics_hz']} Hz")
    boot = dict(kind="boot", boot_s=round(time.time() - t0, 2), reflex={k: v for k, v in reflex.items() if k != "config"},
                hook=hook.info(), reset_tier=None if er is None else er.tier, physics_dt=pdt,
                contact_trace=CTR is not None, physx={k: physx.get(k) for k in ("dyn_reflex", "episode_reset", "rolling_resistance", "self_collision", "arm_selfcol") if k in physx})
    emit(boot)
    if d.get("contact_trace", True) and CTR is None:
        raise Apparatus("contact report off (LAB_CONTACT_TRACE did not reach the server)")
    S_W = pose_matrix(be.description.stage_from_world)
    W_S = np.linalg.inv(S_W)
    base_w = np.asarray(be.description.arms[d["side"]].base_pose[:3], float)
    d_mm = 1e3 * ((S_W @ np.r_[base_w, 1])[:3] - np.asarray(w["base_stage"], float))
    emit(dict(kind="frames", base_bench=base_w.tolist(), d_mm=d_mm.tolist(), steps_per_tick=spt))
    if float(np.max(np.abs(d_mm))) > 5.0:   # the station frame the tracker, the band and the launcher use
        raise Apparatus(f"the arm base is {d_mm.round(2).tolist()} mm from the package's base_stage")
    sz = float(w["station_z"])
    zt_bench = float((W_S @ np.r_[0, 0, float(w["base_stage"][2]), 1])[2])
    zt_station = zt_bench - float(base_w[2]) + sz
    R = float(w["ball"]["r"])
    ball = be._props[w["ball"]["name"]]

    def ball_state():
        st = be._prop_state(ball)
        v = st.linear_velocity if hasattr(st, "linear_velocity") else st.velocity
        return np.asarray(st.pose.position, float), np.asarray(v, float)

    def to_bench(p_station):
        return np.asarray(p_station, float) - np.array([0, 0, sz]) + base_w

    def set_ball(p_bench, v=(0, 0, 0), wv=(0, 0, 0)):
        p_stage = (S_W @ np.r_[p_bench, 1])[:3]
        Rm = S_W[:3, :3]
        view = be._prop_view(ball)
        view.set_world_poses(positions=[p_stage.tolist()], orientations=[[1.0, 0.0, 0.0, 0.0]])
        view.set_velocities(linear_velocities=[(Rm @ np.asarray(v, float)).tolist()],
                            angular_velocities=[(Rm @ np.asarray(wv, float)).tolist()])

    q_park = np.asarray(DS.interface(task_dir)["q_park"], float)
    side = d["side"]

    def park():
        be.set_joint_state(side, q_park, 0.0)
        srv.arms[side].q_target = q_park.copy()
        srv.arms[side].gripper_target = 0.0

    # L14 Gate 3 (R2-FA2-B): optional camera frame capture on day-shift practice episodes ONLY (never on dev/guard/
    # heldout, where capture_frames is absent/False so scored episodes are byte-identical). Captures stripped JPEG
    # snapshots from the station's top camera at fixed attempt ticks via read_camera() if available.
    cap_frames = bool(dyn.get("capture_frames"))
    frame_dir = out / "dyn_frames"
    if cap_frames:
        frame_dir.mkdir(exist_ok=True)

    def maybe_capture_frame(att_k: int, tag: str) -> None:
        if not cap_frames or not hasattr(be, "read_camera"):
            return
        try:
            cam_name = "top" if "top" in getattr(be, "_cams", {}) else next(iter(getattr(be, "_cams", {}) or ()), None)
            if not cam_name:
                return
            if hasattr(be, "render"):
                be.render()
            cf = be.read_camera(cam_name)
            from PIL import Image  # noqa: PLC0415
            img = Image.fromarray(cf.rgb)
            img.save(frame_dir / f"a{att_k}_{tag}_{cam_name}.jpg", format="JPEG", quality=85)
        except Exception as e:  # noqa: BLE001 - frame capture is best-effort; never invalidates physics
            log(f"dyn_frames: skipped a{att_k}_{tag}: {e}")

    recs = []
    for k, L in enumerate(dyn["attempts"]):
        a_seed = int(L["seed"])
        be._dyn = hook
        w0 = time.perf_counter()
        be.reset(a_seed)                        # the lab's full episode reset + world_reset + hook.reset
        reset_s = time.perf_counter() - w0
        d_reset = er.digest() if er is not None and hasattr(er, "digest") else None
        be._dyn = None
        park()
        p0 = to_bench([L["p0"][0], L["p0"][1], sz + R])
        set_ball(p0)
        for _ in range(SETTLE_TICKS):
            srv._tick()
        set_ball(p0)
        be._dyn = hook
        hook.reset(a_seed)
        if CTR is not None:
            CTR.read(clear=True, props_every=0)
        t_end = float(L["release"]) + float(J["attempt_limit_s"])
        n_ticks = int(round(t_end / be.dt))
        released = False
        H = hashlib.sha256()
        P, V, BF, BFX = [], [], [], []
        cagg: dict = {}
        tick_w = []
        aw = time.time()
        for kk in range(n_ticks):
            tr = kk * be.dt
            if not released:
                if tr >= float(L["release"]) - 1e-9:
                    released = True
                    v0 = L["v0"]
                    set_ball(p0, v=(v0[0], v0[1], 0.0), wv=(-v0[1] / R, v0[0] / R, 0.0))
                    maybe_capture_frame(k, "rel")
                else:
                    set_ball(p0)
            a = time.perf_counter()
            srv._tick()
            tick_w.append(time.perf_counter() - a)
            if cap_frames and released and kk in (int(round((float(L["release"]) + 0.6) / be.dt)),
                                                  int(round((float(L["release"]) + 1.5) / be.dt))):
                maybe_capture_frame(k, f"t{kk:04d}")
            p, v = ball_state()
            H.update(np.asarray(p, np.float64).tobytes())
            H.update(np.asarray(be._arms[side].view.get_dof_positions().numpy(), np.float64).tobytes())
            H.update(np.asarray(hook.cmd, np.float64).tobytes())
            ps = p - base_w + np.array([0, 0, sz])
            P.append([round(float(x), 7) for x in ps])
            V.append(round(float(np.linalg.norm(v)), 7))
            bf = bfx = 0.0
            if CTR is not None:
                rd = CTR.read(clear=True, props_every=0)
                for lk, ot, fmean, fmax, npts, nst in rd["pairs"]:
                    c = cagg.setdefault((lk, ot), dict(link=lk, other=ot, f_max=0.0, steps=0, points_max=0, t_first=tr, t_last=tr))
                    c["f_max"] = max(c["f_max"], float(fmax))
                    c["steps"] += int(nst)
                    c["points_max"] = max(c["points_max"], int(npts))
                    c["t_last"] = tr
                    if DJ.classify(lk, ot, w["ball"]["name"]) == "ball":
                        bf += float(fmean)
                        bfx = max(bfx, float(fmax))
            BF.append(round(bf, 5))
            BFX.append(round(bfx, 5))
        tv = DJ.task_verdict(dict(meta=dict(dt=be.dt, release=L["release"], ball_r=R, zt_station=zt_station),
                                  ball_p=P, ball_speed=V), J)
        st = hook.states()
        dofs = [str(x) for x in st["dof_names"]]
        ix = [next(j for j, nm in enumerate(dofs) if nm.endswith(f"_joint{i}")) for i in range(1, 7)]
        q = np.asarray(st["q"], float)
        qdeg = np.degrees(q[:, ix]) if len(q) else np.zeros((0, 6))
        info = hook.info()
        contacts = sorted(cagg.values(), key=lambda c: (c["link"], c["other"])) if CTR is not None else None
        rec = dict(meta=dict(seed=a_seed, k=k, side=L["side"], speed=L["speed"], release=L["release"], dt=be.dt,
                             ball_r=R, zt_station=zt_station, ticks_expected=n_ticks, t_end=t_end),
                   ball_p=P, ball_speed=V, ball_force=BF, ball_force_max=BFX,
                   q_deg=[[round(float(x), 5) for x in r] for r in qdeg], contacts=contacts,
                   hook=dict(reflex=info.get("reflex"), ticks=info.get("ticks"), missed=info.get("missed"),
                             overruns=info.get("overruns"), errors=info.get("errors"), first_error=info.get("first_error"),
                             p50_us=info.get("p50_us"), p99_us=info.get("p99_us"), max_us=info.get("max_us")),
                   runner_success=bool(tv["success"]), traj_sha=H.hexdigest()[:20])
        DJ.write_attempt(out / f"att{k}.json.gz", rec)
        (out / "arm").mkdir(exist_ok=True)
        np.savez_compressed(out / "arm" / f"a{k}.npz", t=st["t"], q=st["q"], link_X=st.get("link_X", np.zeros(0)),
                            dof_names=np.array(dofs), link_names=np.array([str(x) for x in st.get("link_names", [])]),
                            ball_station=np.asarray(P, float), success=bool(tv["success"]), fell_off=bool(tv["fell"]),
                            base_bench=base_w, zt_bench=zt_bench, stage_from_world=np.asarray(be.description.stage_from_world, float),
                            contacts=json.dumps(contacts), seed=a_seed)
        emit(dict(kind="attempt", k=k, seed=a_seed, side=L["side"], speed=L["speed"], success=tv["success"],
                  fell_off=tv["fell"], held_s=tv["held_s"], final_ball_xy=tv["final_xy"], traj_sha=rec["traj_sha"],
                  reset_wall_s=round(reset_s, 4), digest_after_reset=d_reset, wall_s=round(time.time() - aw, 2),
                  wall_per_sim=sum(tick_w) / max(1e-9, len(tick_w) * be.dt), hook=rec["hook"]))
        log(f"attempt {k} seed {a_seed} {L['side']} {L['speed']:.3f} m/s: task {'stop' if tv['success'] else 'miss'}"
            f" held {tv['held_s']:.2f} s")
        recs.append(rec)
    res = DJ.judge_episode(recs, task, dyn["reflex"]["source"])
    res.update(backend="isaac", engine=f"physx-{dyn['physics_hz']}", wall_s=round(time.time() - t_wall, 1),
               boot_s=boot["boot_s"], reflex={k: v for k, v in reflex.items() if k != "config"},
               reflex_config_sha256=hashlib.sha256(json.dumps(reflex["config"], sort_keys=True).encode()).hexdigest(),
               lab_commit=dyn["lab_commit"], package_sha256=DS.package_digest(task_dir),
               traj_shas=[r["traj_sha"] for r in recs], reset_tier=boot["reset_tier"])
    (out / "result.json").write_text(json.dumps(res, indent=1, default=float))
    rows.close()
    return res


def invalid_result(out: Path, why: str, wall_s: float) -> dict:
    res = dict(valid=False, invalid_reason=f"apparatus: {why}"[:400], success=False, score=None, backend="isaac",
               wall_s=round(wall_s, 1), dyn=None)
    Path(out).mkdir(parents=True, exist_ok=True)
    (Path(out) / "result.json").write_text(json.dumps(res, indent=1))
    return res


def lab_revision(lab: Path) -> str | None:
    """The lab tree's commit from REVISION.json (stage/box.py build_lab writes it); None when the tree has none."""
    p = Path(lab) / "REVISION.json"
    if not p.is_file():
        return None
    return json.loads(p.read_text()).get("repo_commit")


def lab_dir(commit: str) -> Path:
    """JH_DYN_LAB, else the lane's cwd when it is a lab tree (stage/box.py env_prelude cds into ~/jh/lab/<commit>),
    else ~/jh/lab/<commit>."""
    if os.environ.get("JH_DYN_LAB"):
        return Path(os.environ["JH_DYN_LAB"])
    cwd = Path.cwd()
    if (cwd / "robots/tools/serve_lab.py").is_file():
        return cwd
    return Path.home() / "jh" / "lab" / commit


def find_task(tid: str) -> Path:
    roots = [Path(x) for x in (os.environ.get("JH_TASKS_DIRS") or "").split(":") if x] + [HERE.parents[1]]
    for r in roots:
        if (r / tid / "task.json").is_file():
            return r / tid
    raise Apparatus(f"no package {tid} on the box (JH_TASKS_DIRS, the bundle's tasks/)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    t0 = time.time()
    spec = json.loads(Path(a.spec).read_text())
    try:
        dyn = spec["params"]["dyn"]
        lab = lab_dir(dyn["lab_commit"])
        run_episode(spec, Path(a.out), find_task(spec["task"]), lab)
    except Apparatus as e:
        invalid_result(Path(a.out), str(e), time.time() - t0)
        print(f"INVALID (apparatus): {e}", flush=True)
    sys.stdout.flush()
    os._exit(0)     # Kit's shutdown can hang; result.json is on disk


if __name__ == "__main__":
    sys.exit(main())
