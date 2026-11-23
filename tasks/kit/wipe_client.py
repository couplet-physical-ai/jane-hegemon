"""era2-wipe design aid: against a running lab server on a family-6 stage (tasks.kit.wipe_serve), as an episode does it
(cameras warmed, sim.reset, the task's apply_params, Executor, the task's routine), one teacher run per commanded press,
then the op's coverage, the stroke records (force mean/std per 0.25 s window), the sponge's slip in the grip and the
referee's verdict. Also: the `pieces` timing (N small boxes spawned, wall per physics step).

    python -m tasks.kit.wipe_client --out DIR --port 9200 [--forces 8] [--pieces 0,20,40] [--resets 1]
"""
from __future__ import annotations

import argparse
import json
import math
import time
import traceback
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", type=int, default=9200)
    ap.add_argument("--forces", default="8")
    ap.add_argument("--pieces", default="")
    ap.add_argument("--tag", default="c")
    ap.add_argument("--rc", default="", help="design aid: routine_cfg keys merged (one level deep) into the task's")
    ap.add_argument("--place", default="", help='design aid: {"item": [x, y, z, yaw_deg]} stage frame, teleported after setup')
    a = ap.parse_args(argv)
    import logging

    import numpy as np

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    import openyam_bench as yam
    from lab_autonomy import force_moves as FM
    from lab_autonomy import wipe_cover as WC
    from lab_autonomy.executor import Executor
    from lab_autonomy.run_transfer import warm_camera
    from learning.eval import tasks as T
    from openyam_bench.geometry import Pose

    from . import load
    from .register import register

    register()
    out = Path(a.out)
    sp = json.loads((out / "spec.json").read_text())
    params = sp["params"]
    kit = params["kit"]
    task = load(Path(__file__).resolve().parents[1] / kit["tid"])
    rep: dict = {"tid": kit["tid"], "condition": kit["condition"], "runs": []}
    res_p = out / f"client_{a.tag}.json"

    def save():
        res_p.write_text(json.dumps(rep, indent=1, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o)))

    def say(*x):
        print(time.strftime("%H:%M:%S"), *x, flush=True)

    bench = yam.connect(f"ws://127.0.0.1:{a.port}", timeout=120)
    bench.sim.pause()
    say("connected; cams", list(bench.cameras.names))
    for c in bench.cameras.names:
        t0 = time.time()
        warm_camera(bench, c)
        say("warm", c, round(time.time() - t0, 1))
    S_W = Pose.from_list(bench.description.stage_from_world).matrix
    KT = T.TASKS[kit["tid"]]
    seed = int(kit.get("seed") or 960016)
    wcfg = (task.get("routine_cfg") or {}).get("wipe") or {}
    pad = np.asarray(wcfg.get("pad") or [0.09, 0.06], float)

    def sponge_T():
        return S_W @ np.asarray(bench.world["sponge"].pose.matrix, float)

    for F in [float(x) for x in a.forces.split(",") if x]:
        run: dict = {"force_cmd": F}
        try:
            t0 = time.time()
            bench.sim.reset(seed, home=False)
            say("reset", round(time.time() - t0, 1))
            stask = KT.scripted_task(bench, None, sp["stage"], seed=seed)
            meta = stask.meta if hasattr(stask, "meta") else None
            if meta is not None and wcfg:
                meta["routine_cfg"]["wipe"]["force_n"] = F
                stask.rc = meta["routine_cfg"]
            if a.rc:
                for k_, v_ in json.loads(a.rc).items():
                    if isinstance(v_, dict) and isinstance(stask.rc.get(k_), dict):
                        stask.rc[k_].update(v_)
                    else:
                        stask.rc[k_] = v_
            info = KT.apply_params(bench, stask, params)
            if a.place:
                W_S_ = np.linalg.inv(S_W)
                for nm, (x, y, z, yd) in json.loads(a.place).items():
                    pw = W_S_ @ np.array([x, y, z, 1.0])
                    q = [0.0, 0.0, math.sin(math.radians(yd) / 2), math.cos(math.radians(yd) / 2)]
                    bench.world.set_pose(nm, [float(pw[0]), float(pw[1]), float(pw[2]), *q])
                    say("placed", nm, x, y, z, yd)
            run["setup_drift_mm"] = info.get("setup_drift_mm")
            ex = Executor(bench)
            stask.ex = ex
            ex.settle(0.5)
            WC.query(bench, clear=True)
            say("op cleared")
            slip, strokes = [], []
            reg_ = wcfg.get("region") or {"center": [0.5, 0.0], "half": [0.05, 0.05]}
            geo = WC.Grid(reg_["center"], reg_["half"], 0.005)
            orig = FM.force_hold_move

            def hooked(ex_, side, *aa, **kw):
                bench.refresh()
                tcp0 = S_W @ np.asarray(getattr(bench, side).tcp.matrix, float)
                s0 = sponge_T()
                r = orig(ex_, side, *aa, **kw)
                # geometry (ground truth of the probe only): the pad's footprint at the measured TCP of every frame,
                # with the sponge's pose in the hand at the stroke's start; a frame counts when the wrist reads >= 2 N
                try:
                    tr_ = np.asarray(r.info.get("trace") or [], float)
                    off = s0[:3, 3] - tcp0[:3, 3]
                    ax_, ay_ = s0[:2, 0], s0[:2, 1]
                    for row in tr_:
                        if row[4] < 2.0:
                            continue
                        p_ = (S_W @ np.r_[row[1:4], 1.0])[:3] + off
                        poly = np.array([p_[:2] + sx * pad[0] / 2 * ax_ / max(1e-9, np.linalg.norm(ax_))
                                         + sy * pad[1] / 2 * ay_ / max(1e-9, np.linalg.norm(ay_))
                                         for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
                        geo.add(poly, 99.0, float(row[0]))
                except Exception as e:  # noqa: BLE001
                    say("geo failed", repr(e))
                bench.refresh()
                tcp1 = S_W @ np.asarray(getattr(bench, side).tcp.matrix, float)
                s1 = sponge_T()
                rel0, rel1 = np.linalg.inv(tcp0) @ s0, np.linalg.inv(tcp1) @ s1
                dR = rel0[:3, :3].T @ rel1[:3, :3]
                slip.append({"d_mm": round(1e3 * float(np.linalg.norm(rel1[:3, 3] - rel0[:3, 3])), 2),
                             "dz_hand_mm": round(1e3 * float((rel1[:3, 3] - rel0[:3, 3])[2]), 2),
                             "drot_deg": round(math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(dR) - 1) / 2)))), 2)})
                tr = np.asarray(r.info.get("trace") or [], float)
                rec = {"ok": r.ok, "reason": r.reason, **{k: (round(float(v), 3) if isinstance(v, (int, float)) else v)
                                                          for k, v in r.info.items() if k != "trace" and not isinstance(v, (list, dict))}}
                if len(tr) and tr.ndim == 2 and tr.shape[1] >= 5:
                    fn = tr[:, 4]
                    k = max(2, int(round(0.25 * 30)))
                    w = [float(fn[i:i + k].mean()) for i in range(0, len(fn) - k + 1, k)]
                    rec["frame_force_mean_std"] = [round(float(fn.mean()), 3), round(float(fn.std()), 3)]
                    rec["win025_mean_std_min"] = [round(float(np.mean(w)), 3), round(float(np.std(w)), 3), round(float(np.min(w)), 3)] if w else None
                strokes.append(rec)
                say("stroke", json.dumps(rec)[:400], slip[-1])
                return r

            FM.force_hold_move = hooked
            t1 = time.time()
            try:
                v = stask.run(ex)
            except Exception as e:  # noqa: BLE001
                v = {"success": False, "reason": repr(e), "tb": traceback.format_exc()[-2500:]}
            finally:
                FM.force_hold_move = orig
            run["wall_s"] = round(time.time() - t1, 1)
            run["sim_s"] = round(float(ex.t), 2)
            run["verdict"] = {k: v.get(k) for k in ("success", "reason", "attempts", "tb") if k in v}
            ex.settle(1.0)
            cov = WC.query(bench, trace=True)
            if cov.get("wipe_scene"):
                r2 = cov["surfaces"]["stock_rack"]["regions"]["area"] if cov.get("wipe_scene") else {}
                c05 = WC.query(bench, min_force_n=0.5, min_steps=3)["surfaces"]["stock_rack"]["regions"]["area"]
                c2_3 = WC.query(bench, min_force_n=2.0, min_steps=3, cells=True)["surfaces"]["stock_rack"]["regions"]["area"]
                c5 = WC.query(bench, min_force_n=5.0, min_steps=3)["surfaces"]["stock_rack"]["regions"]["area"]
                tr = np.asarray(cov.get("trace") or [], float)
                run.update({"cov_1N_2": r2.get("coverage"), "cov_05N_3": c05["coverage"], "cov_2N_3": c2_3["coverage"],
                            "cov_5N_3": c5["coverage"], "max_force_n": r2.get("max_force_n"), "contact_steps": cov.get("contact_steps"),
                            "steps": cov.get("steps"), "errors": cov.get("errors"),
                            "patch_force_p10_50_90": np.round(np.percentile(tr[:, 1], [10, 50, 90]), 2).tolist() if len(tr) else None,
                            "patch_area_mm2_p10_50_90": np.round(np.percentile(tr[:, 2], [10, 50, 90]) * 1e6, 0).tolist() if len(tr) else None,
                            "geo_cov": round(float((geo.counts[:, 0] >= 1).mean()), 4),
                            "op_vs_geo": None if c2_3.get("counts") is None else {
                                "both": int(((np.asarray(c2_3["counts"]) >= 3) & (geo.counts[:, 0] >= 1)).sum()),
                                "op_only": int(((np.asarray(c2_3["counts"]) >= 3) & (geo.counts[:, 0] < 1)).sum()),
                                "geo_only": int(((np.asarray(c2_3["counts"]) < 3) & (geo.counts[:, 0] >= 1)).sum())},
                            "counts_2N": c2_3.get("counts"), "nx": c2_3.get("nx"), "ny": c2_3.get("ny"),
                            "strokes": strokes, "slip": slip, "events_tail": [e for e in (getattr(stask, "events", None) or [])][-12:]})
            g = stask.gt_fn(bench, stask.meta, kit) if hasattr(stask, "gt_fn") else None
            run["gt"] = g
            run.setdefault("events_tail", [e for e in (getattr(stask, "events", None) or [])
                                           if e.get("event") in ("sweep_stroke", "pieces_seen", "resweep", "place_failed", "wipe_stroke", "area_look")][-20:])
            (out / f"trace_{a.tag}_{int(F)}.json").write_text(json.dumps(cov.get("trace") or []))
        except Exception as e:  # noqa: BLE001
            run["error"] = repr(e)
            run["tb"] = traceback.format_exc()[-2500:]
        rep["runs"].append(run)
        save()
        say("RUN", json.dumps({k: run.get(k) for k in ("force_cmd", "verdict", "cov_2N_3", "cov_05N_3", "cov_5N_3", "geo_cov", "op_vs_geo", "max_force_n", "slip", "error")}, default=str)[:1500])

    if a.pieces:
        res = []
        rng = np.random.default_rng(7)
        W_S = np.linalg.inv(S_W)
        reg = wcfg.get("region") or {"center": [0.45, -0.07], "half": [0.045, 0.04]}
        z = float(wcfg.get("surface_z", 0.786))
        ex = Executor(bench)
        for N in [int(x) for x in a.pieces.split(",") if x]:
            bench.sim.reset(seed, home=False)
            names = []
            for i in range(N):
                s = float(rng.uniform(0.008, 0.012))
                x = float(rng.uniform(reg["center"][0] - reg["half"][0], reg["center"][0] + reg["half"][0]))
                y = float(rng.uniform(reg["center"][1] - reg["half"][1], reg["center"][1] + reg["half"][1]))
                p = W_S @ np.array([x, y, z + s / 2 + 0.002, 1.0])
                nm = f"probe_piece_{N}_{i}"
                try:
                    bench.world.spawn(nm, "box", size=[s, s * 0.7, s * 0.5], mass=0.00015, pose=[float(v) for v in p[:3]] + [0, 0, 0, 1])
                except Exception as e:  # noqa: BLE001
                    res.append({"n": N, "spawn_error": repr(e)[:300]})
                    break
                names.append(nm)
            ex.settle(0.5)
            t0, s0 = time.perf_counter(), ex.t
            ex.settle(4.0)
            wall = time.perf_counter() - t0
            steps = (ex.t - s0) * 240
            res.append({"n": N, "ms_per_physics_step": round(1e3 * wall / max(1, steps), 3), "wall_per_sim_s": round(wall / 4.0, 3)})
            say("PIECES", res[-1])
            for nm in names:
                try:
                    bench.world.remove(nm)
                except Exception:  # noqa: BLE001
                    pass
        rep["pieces"] = res
        save()
    bench.close()
    say("DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
