"""Box-side probe of one task stage: boot a fresh lab Isaac server on it (learning.eval.batch's Server: GPU PhysX
asserted by serve_lab), connect, list the props, settle 2 s, read every robot camera, report prop drift and the PhysX
scene, save the camera frames. The kit's feasibility check (tasks/README.md) and a debugging aid.

    python -m tasks.kit.probe --task-dir ~/jh/srcs/<c>/tasks/T301 --condition nominal --seed 960016 --out DIR --port 8890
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
    a = ap.parse_args(argv)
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
    from .dressing import ensure   # noqa: PLC0415
    ensure(td)
    stage = write_stage(task, td, spec["params"]["kit"], out / "gen", T.REPO)
    rep = {"stage": str(stage)}
    srv = B.Server(a.port, out, out / "servers")
    t0 = time.time()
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
        ex.settle(2.0)
        p1 = {n: np.asarray(bench.world[n].pose.position, float) for n in names}
        rep["drift_mm"] = {n: round(float(1e3 * np.linalg.norm(p1[n] - p0[n])), 2) for n in names}
        rep["props_world"] = {n: np.round(p1[n], 4).tolist() for n in names}
        rep["stage_from_world"] = list(bench.description.stage_from_world)
        from PIL import Image
        from lab_autonomy.run_transfer import warm_camera

        for cam in bench.cameras.names:
            warm_camera(bench, cam)
        for cam in bench.cameras.names:
            for _ in range(4):
                fr = bench.cameras[cam].read(depth=True)
            rgb = np.asarray(fr.rgb)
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


if __name__ == "__main__":
    sys.exit(main())
