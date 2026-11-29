"""Box-side probe of one task stage: boot a fresh lab Isaac server on it (learning.eval.batch's Server: GPU PhysX
asserted by serve_lab), connect, list the props, settle 2 s, read every robot camera, report prop drift and the PhysX
scene, save the camera frames. The kit's feasibility check (tasks/README.md) and a debugging aid.

    python -m tasks.kit.probe --task-dir ~/jh/srcs/<c>/tasks/<TID> --condition nominal --seed 960016 --out DIR --port 8890 \
        [--level 1|2|3] [--review]

--level writes the stage at that dressing level whatever task.json says (a design aid: level 1 and 2 of the same seed
on one box, D55; level 3 runs under the task's own recorded level-3 key, D66); --review adds review cameras (task.json `hero` and three views of the room around the bench).
--delivered BODY[,BODY] (prop names or prim paths) starts the server through tasks/kit/delivered_serve.py: the kit's
delivered-load read-back (tasks/kit/delivered.py) records those bodies after every PhysX step; the 2 s settle is one
phase with no stated load (F_ext ~ 0 at rest; contacts carry the weight), written to probe.json and to rows.jsonl as
the row's `delivered` block. --delivered-hand names the robot hand's bodies (path prefixes).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task-dir", required=True)
    ap.add_argument("--condition", default="nominal")
    ap.add_argument("--profile", default="reg")
    ap.add_argument("--seed", type=int, default=960016)
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", type=int, default=8890)
    ap.add_argument("--level", type=int, default=None)
    ap.add_argument("--review", action="store_true")
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=720)
    from . import delivered as DL

    DL.add_args(ap)
    a = ap.parse_args(argv)
    dbodies = DL.bodies_arg(a.delivered)
    import numpy as np

    from learning.eval import batch as B
    from learning.eval import tasks as T

    from . import base_episode, load
    from .stage import write_stage

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    td = Path(a.task_dir)
    task = load(td)
    spec = base_episode(td, a.condition, a.profile, a.seed)
    if a.level is not None:
        task = {**task, "dressing_level": a.level}
    kit = spec["params"]["kit"]
    if int(task.get("dressing_level") or 1) >= 3:
        from .realism.level8 import task_key   # noqa: PLC0415  (levels 3-8)
        kit = {**kit, "dressing": task_key(task)}
    from .dressing import ensure   # noqa: PLC0415
    ensure(td)
    stage = write_stage(task, td, kit, out / "gen", T.REPO)
    rep = {"stage": str(stage)}
    srv = B.Server(a.port, out, out / "servers")
    t0 = time.time()
    if dbodies:   # the lab server, started through the read-back's entry (tasks/kit/delivered_serve.py)
        from . import delivered_serve as DS

        with DS.through(B, dbodies, DL.bodies_arg(a.delivered_hand), settle_s=a.delivered_settle_ms / 1e3):
            ok = srv.start(str(stage), {}, tries=1)
    else:
        ok = srv.start(str(stage), {}, tries=1)
    rep["server_up"] = ok
    rep["boot_s"] = round(time.time() - t0, 1)
    if not ok:
        print("PROBE=" + json.dumps(rep))
        return 3
    try:
        import openyam_bench as yam

        rep["physx"] = json.loads(Path(f"/tmp/labrobots_physx_{a.port}.json").read_text())
        bench = yam.connect(f"ws://127.0.0.1:{a.port}", timeout=120)
        bench.sim.pause()
        names = [x.name for x in bench.world.list()]
        rep["props"] = names
        p0 = {n: np.asarray(bench.world[n].pose.position, float) for n in names}
        from lab_autonomy.executor import Executor

        ex = Executor(bench)
        if dbodies:
            DS.query(bench, action="phase", name="settle 2 s (no load stated)")
            bench._l.run(bench.aio._t.request("wrist.read", every=1))   # the wrist F/T samples every tick from here
        ex.settle(2.0)
        if dbodies:
            rep["delivered"] = DS.query(bench, action="block")
            # the wrist F/T kept the step's first full read (friction anchors) beside the read-back: its capture count
            w = bench._l.run(bench.aio._t.request("wrist.read", stop=True))
            rep["delivered"]["wrist_contacts"] = {s: (v or {}).get("contacts") for s, v in (w or {}).items()}
            with open(out / "rows.jsonl", "a") as f:
                f.write(json.dumps({"probe": td.name, "condition": a.condition, "seed": a.seed,
                                    "delivered": rep["delivered"]}, default=str) + "\n")
        p1 = {n: np.asarray(bench.world[n].pose.position, float) for n in names}
        rep["drift_mm"] = {n: round(float(1e3 * np.linalg.norm(p1[n] - p0[n])), 2) for n in names}
        rep["props_world"] = {n: np.round(p1[n], 4).tolist() for n in names}
        rep["stage_from_world"] = list(bench.description.stage_from_world)
        from PIL import Image
        from lab_autonomy.run_transfer import warm_camera

        robot = list(bench.cameras.names)
        cams = list(robot)
        if a.review:
            cams += _review_cams(bench, task, a.w, a.h)
        for cam in cams:
            warm_camera(bench, cam)
        for cam in cams:
            for _ in range(4):
                fr = bench.cameras[cam].read(depth=cam in robot)
            rgb = np.asarray(fr.rgb)[..., :3]
            Image.fromarray(rgb).save(out / f"{cam}.png")
            d = np.asarray(fr.depth, float) if fr.depth is not None else None
            rep[f"cam_{cam}"] = {"shape": list(rgb.shape), "mean_rgb": np.round(rgb.reshape(-1, rgb.shape[-1]).mean(0), 1).tolist(),
                                 "depth_ok": None if d is None else float(np.isfinite(d).mean())}
        bench.close()
    except Exception as e:  # noqa: BLE001
        import traceback

        rep["error"] = repr(e)
        rep["tb"] = traceback.format_exc()[-3000:]
    finally:
        srv.stop()
    print("PROBE=" + json.dumps(rep, default=str))
    (out / "probe.json").write_text(json.dumps(rep, indent=1, default=str))
    return 0


def _look_at(eye, target):
    """4x4 camera-to-stage transform, optical frame (+Z forward, +X right, +Y down)."""
    import numpy as np

    e, t = np.asarray(eye, float), np.asarray(target, float)
    z = t - e
    z /= np.linalg.norm(z)
    x = np.cross(z, [0.0, 0.0, 1.0])
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    T = np.eye(4)
    T[:3, 0], T[:3, 1], T[:3, 2], T[:3, 3] = x, y, z, e
    return T


def _review_cams(bench, task: dict, w: int, h: int) -> list[str]:
    """Review cameras in the stage frame: the task's hero view, and three views of the room (over the bench, from the
    right, from behind the robot)."""
    import math

    import numpy as np
    from openyam_bench.geometry import Pose

    hero = task.get("hero") or {"eye": [-0.5, -1.0, 1.65], "target": [0.45, 0.1, 0.8], "hfov_deg": 55}
    views = {"rev_hero": (hero["eye"], hero["target"], float(hero.get("hfov_deg", 55))),
             "rev_over": ((-0.6, 0.0, 1.9), (2.5, 0.0, 0.9), 90.0),
             "rev_right": ((0.4, -1.4, 1.7), (0.6, 2.5, 0.8), 90.0),
             "rev_back": ((1.2, 0.3, 1.8), (-2.5, -0.3, 1.0), 90.0)}
    S_W = Pose.from_list(bench.description.stage_from_world).matrix
    W_S = np.linalg.inv(S_W)
    out = []
    for name, (eye, tgt, hfov) in views.items():
        f = w / (2 * math.tan(math.radians(hfov) / 2))
        T_wc = W_S @ _look_at(eye, tgt)
        bench.cameras.add(name, mount="world", pose=Pose.from_matrix(T_wc).to_list(), width=w, height=h, fx=f, fy=f,
                          cx=w / 2, cy=h / 2, depth=False)
        out.append(name)
    return out


if __name__ == "__main__":
    sys.exit(main())
