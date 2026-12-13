"""Box-side look at the P4a stage, plain or dressed: boot a fresh lab Isaac server on an episode's stage (exactly as
learning.eval.batch would, through veil.dressing.batch's patched server_for), settle, read the robot's cameras and a
few review cameras, save the frames. A design aid for the dressing layer; it never runs a policy.

    python -m veil.dressing.probe --plan plan.json --out DIR [--dressing <id>] [--port 8890] [--review]

The plan is a learning.eval.batch plan (stage compile); every episode in it is probed in turn.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

# review cameras in the lab frame: (eye, target, horizontal fov deg)
REVIEW = {
    "rev_corner": ((-1.15, -0.45, 1.95), (-2.85, 0.55, 0.95), 75.0),
    "rev_wall": ((-1.45, 0.45, 1.45), (-3.02, 0.45, 1.25), 80.0),
    "rev_south": ((-1.9, 1.35, 1.7), (-2.7, -0.9, 1.0), 80.0),
    "rev_bench": ((-2.05, 0.35, 1.75), (-2.6, 0.3, 0.86), 70.0),
}


def look_at(eye, target):
    """4x4 camera-to-lab transform, optical frame (+Z forward, +X right, +Y down)."""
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dressing", default=None)
    ap.add_argument("--port", type=int, default=8890)
    ap.add_argument("--review", action="store_true")
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=720)
    a = ap.parse_args(argv)
    import numpy as np
    from PIL import Image

    from learning.eval import batch as B
    from learning.eval import tasks as T

    from .batch import install

    install(B)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    specs = json.loads(Path(a.plan).read_text())["episodes"]
    reps = []
    for k, s in enumerate(specs):
        s = dict(s)
        if a.dressing:
            s["lab_dressing"] = a.dressing
        else:
            s.pop("lab_dressing", None)
        cond = ((s.get("chaos") or {}).get("name") or "nominal").replace(":", "_")
        d = out / f"{k:02d}_{cond}_s{s['seed']}"
        d.mkdir(parents=True, exist_ok=True)
        task = T.get(s["task"])
        stage, env = B.server_for(s, d, task)
        rep = {"spec": k, "seed": s["seed"], "chaos": cond, "stage": str(stage), "dressing": a.dressing}
        srv = B.Server(a.port, d, d / "servers")
        t0 = time.time()
        ok = srv.start(stage, env, tries=1)
        rep["server_up"], rep["boot_s"] = ok, round(time.time() - t0, 1)
        if not ok:
            reps.append(rep)
            continue
        try:
            import openyam_bench as yam
            from lab_autonomy.executor import Executor
            from lab_autonomy.run_transfer import warm_camera
            from openyam_bench.geometry import Pose

            bench = yam.connect(f"ws://127.0.0.1:{a.port}", timeout=120)
            bench.sim.pause()
            Executor(bench).settle(1.0)
            S_W = Pose.from_list(bench.description.stage_from_world).matrix
            W_S = np.linalg.inv(S_W)
            cams = list(bench.cameras.names)
            if a.review:
                f = None
                for name, (eye, tgt, hfov) in REVIEW.items():
                    f = a.w / (2 * math.tan(math.radians(hfov) / 2))
                    T_wc = W_S @ look_at(eye, tgt)
                    bench.cameras.add(name, mount="world", pose=Pose.from_matrix(T_wc).to_list(), width=a.w, height=a.h,
                                      fx=f, fy=f, cx=a.w / 2, cy=a.h / 2, depth=False)
                    cams.append(name)
            for cam in cams:
                warm_camera(bench, cam)
            for cam in cams:
                for _ in range(4):
                    fr = bench.cameras[cam].read(depth=cam in ("top", "wrist_l", "wrist_r"))
                rgb = np.asarray(fr.rgb)[..., :3]
                Image.fromarray(rgb).save(d / f"{cam}.png")
                info = {"shape": list(rgb.shape), "mean_rgb": np.round(rgb.reshape(-1, 3).mean(0), 1).tolist()}
                if fr.depth is not None:
                    dep = np.asarray(fr.depth, np.float32)
                    np.save(d / f"{cam}.depth.npy", dep)
                    info["depth_ok"] = float(np.isfinite(dep).mean())
                    info["K"] = np.asarray(fr.K).tolist()
                    info["pose_world"] = Pose.from_matrix(np.asarray(fr.pose.matrix)).to_list() if fr.pose is not None else None
                rep[f"cam_{cam}"] = info
            rep["stage_from_world"] = list(bench.description.stage_from_world)
            bench.close()
        except Exception as e:  # noqa: BLE001
            import traceback

            rep["error"] = repr(e)
            rep["tb"] = traceback.format_exc()[-3000:]
        finally:
            srv.stop()
        reps.append(rep)
        (d / "probe.json").write_text(json.dumps(rep, indent=1, default=str))
    print("PROBE=" + json.dumps([{k: v for k, v in r.items() if not k.startswith("cam_")} for r in reps], default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
