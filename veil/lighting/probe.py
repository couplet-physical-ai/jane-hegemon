"""Box-side look at the P4a stage dressed, or dressed and lit, exactly as veil.lighting.batch starts an episode's server:
boot a fresh lab Isaac server, settle, read the robot's cameras (and a few review cameras), save the frames. With
`--dim SCALE:CCT` (repeatable) it then sets the high-bay as light_change and light_flicker do (intensity = the episode's
intensity x SCALE, colour temperature CCT; 0 keeps the episode's), reads the cameras again and restores the light: the
image-level severity of the light conditions, dressed against dressed and lit. A design and severity aid; it never runs
a policy.

    python -m veil.lighting.probe --plan plan.json --out DIR --dressing <id> [--lighting <id>] [--port 8890] [--review]
        [--dim 0.3:3000 --dim 0.05:0]

Each plan episode may carry its own `lab_lighting` (compare layers episode by episode); `--lighting` sets it on all.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

HIGHBAY = "/World/Lab/Lights/highbay_1/emitter"


def _luma(rgb) -> float:
    import numpy as np

    a = np.asarray(rgb, np.float32)[..., :3] / 255.0
    lin = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    return float((lin @ np.array([0.2126, 0.7152, 0.0722], np.float32)).mean())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dressing", required=True)
    ap.add_argument("--lighting", default=None)
    ap.add_argument("--port", type=int, default=8890)
    ap.add_argument("--review", action="store_true")
    ap.add_argument("--dim", action="append", default=[])
    ap.add_argument("--w", type=int, default=1280)
    ap.add_argument("--h", type=int, default=720)
    a = ap.parse_args(argv)
    import numpy as np
    from PIL import Image

    from learning.eval import batch as B
    from learning.eval import tasks as T

    from veil.dressing.probe import REVIEW, look_at

    from .batch import install

    install(B)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    specs = json.loads(Path(a.plan).read_text())["episodes"]
    dims = [(float(x.split(":")[0]), float(x.split(":")[1])) for x in a.dim]
    reps = []
    for k, s in enumerate(specs):
        s = {**s, "lab_dressing": a.dressing}
        if a.lighting:
            s["lab_lighting"] = a.lighting
        cond = ((s.get("chaos") or {}).get("name") or "nominal").replace(":", "_")
        d = out / f"{k:02d}_{cond}_s{s['seed']}"
        d.mkdir(parents=True, exist_ok=True)
        task = T.get(s["task"])
        stage, env = B.server_for(s, d, task)
        rep = {"spec": k, "seed": s["seed"], "chaos": cond, "stage": str(stage), "dressing": a.dressing,
               "lighting": s.get("lab_lighting")}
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
                for name, (eye, tgt, hfov) in REVIEW.items():
                    f = a.w / (2 * math.tan(math.radians(hfov) / 2))
                    T_wc = W_S @ look_at(eye, tgt)
                    bench.cameras.add(name, mount="world", pose=Pose.from_matrix(T_wc).to_list(), width=a.w, height=a.h,
                                      fx=f, fy=f, cx=a.w / 2, cy=a.h / 2, depth=False)
                    cams.append(name)
            for cam in cams:
                warm_camera(bench, cam)

            def grab(suffix: str) -> dict:
                info = {}
                for cam in cams:
                    t1 = time.time()
                    for _ in range(4):
                        fr = bench.cameras[cam].read(depth=False)
                    rgb = np.asarray(fr.rgb)[..., :3]
                    Image.fromarray(rgb).save(d / f"{cam}{suffix}.png")
                    info[cam] = {"mean_rgb": np.round(rgb.reshape(-1, 3).mean(0), 1).tolist(), "luma_lin": round(_luma(rgb), 5),
                                 "read4_s": round(time.time() - t1, 3)}
                return info

            rep["cams"] = grab("")
            if dims:
                req = bench._l.run

                def usd_set(attr, value):
                    return req(bench.aio._t.request("praxrec.usd_set", path=HIGHBAY, attr=attr, value=value))

                # the op returns the old value: read the episode's values by a set, then put them straight back
                cct0 = float(usd_set("inputs:colorTemperature", 5000.0)["old"])
                usd_set("inputs:colorTemperature", cct0)
                i0 = float(usd_set("inputs:intensity", 1.0)["old"])
                usd_set("inputs:intensity", i0)
                rep["highbay"] = {"intensity": i0, "cct_k": cct0}
                rep["dims"] = []
                for j, (scale, cct) in enumerate(dims):
                    usd_set("inputs:intensity", i0 * scale)
                    if cct:
                        usd_set("inputs:colorTemperature", cct)
                    for cam in cams:
                        warm_camera(bench, cam)
                    g = grab(f"_dim{j}")
                    rep["dims"].append({"scale": scale, "cct_k": cct, "cams": g,
                                        "ratio": {c: round(g[c]["luma_lin"] / max(rep["cams"][c]["luma_lin"], 1e-9), 4) for c in cams}})
                    usd_set("inputs:intensity", i0)
                    usd_set("inputs:colorTemperature", cct0)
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
    print("PROBE=" + json.dumps([{k: v for k, v in r.items() if k not in ("cams", "dims")} for r in reps], default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
