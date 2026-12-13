"""Offline reach check of a task layout (no server): the routine's own models, collision map and IK on the episode
stage, for authoring (is the home pose clear, can an arm grasp the item and release it at the place region?).

    python -m tasks.kit.reach --task-dir tasks/<TID> --condition nominal --seed 960016 [--out DIR]
"""
from __future__ import annotations

import argparse
import json
import sys
import types
from pathlib import Path

import numpy as np


class FakeBench:
    """Just enough of a bench for the routine's planners: the description (stage_from_world = the lift at max)."""

    def __init__(self, lift_z: float = 0.842):
        from openyam_bench.description import default_description

        self.description = default_description("isaac")
        self.description.stage_from_world = [0.0, 0.0, lift_z, 0.0, 0.0, 0.0, 1.0]
        self.cameras = {}
        self.simulated = True
        home = np.asarray(self.description.arms["left"].home, float)
        arm = types.SimpleNamespace(q=home.copy(), gripper=types.SimpleNamespace(position=0.0))
        self.state = types.SimpleNamespace(left=arm, right=types.SimpleNamespace(q=home.copy(), gripper=types.SimpleNamespace(position=0.0)))

    def refresh(self):
        return self.state


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task-dir", required=True)
    ap.add_argument("--condition", default="nominal")
    ap.add_argument("--seed", type=int, default=960016)
    ap.add_argument("--out", default="/tmp/ftreach")
    ap.add_argument("--step", type=int, default=0, help="routine_cfg steps[N] (multi-step tasks)")
    ap.add_argument("--center-origin", action="store_true", help="the items' layout z is their centre (else bottom)")
    a = ap.parse_args(argv)
    from learning.eval import tasks as T

    from . import base_episode, load
    from .register import _import
    from .routine import Cuboid
    from .stage import write_stage

    td = Path(a.task_dir)
    meta = load(td)
    spec = base_episode(td, a.condition, "reg", a.seed)
    stage = write_stage(meta, td, spec["params"]["kit"], Path(a.out), T.REPO)
    bench = FakeBench()
    R = _import(meta["routine"])(bench, meta, stage_path=stage, seed=a.seed, task_dir=td)
    rep = {"stage": str(stage)}
    for side in ("left", "right"):
        q = np.asarray(bench.description.arms[side].home, float)
        terms = R.planners[side].checker.terms_batch(q[None], **R._ck(side))
        rep[f"home_{side}"] = {k: round(float(v[0]), 4) for k, v in terms.items()}
        tcp = R.models[side].tcp_pose(q)
        rep[f"home_tcp_{side}"] = np.round(tcp.position, 3).tolist()
    lay = spec["params"]["kit"]["layout"]["items"]
    if hasattr(R, "use_step"):
        R.use_step(a.step)
    tg = R.cur["target"] if hasattr(R, "cur") else meta["routine_cfg"]["target"]
    it = lay[tg["name"]]
    sz = tg["size"]
    w = R.to_world([it["at"][0], it["at"][1], it["at"][2] + (sz[2] / 2 if a.center_origin else sz[2])])
    yaw = np.radians(it["yaw_deg"])
    cub = Cuboid(w, max(sz[0], sz[1]), min(sz[0], sz[1]), sz[2], float(yaw if sz[0] >= sz[1] else yaw + np.pi / 2), 100)
    for name, sz2 in (meta["routine_cfg"].get("item_sizes") or {}).items():
        o = lay.get(name)
        if not o or o.get("absent"):
            continue
        if name == tg["name"]:
            continue
        ow = R.to_world([o["at"][0], o["at"][1], o["at"][2] + (sz2[2] / 2 if a.center_origin else sz2[2])])
        oy = np.radians(o["yaw_deg"])
        if ow[2] > -0.3:   # on the working level only
            R.obstacles.append(Cuboid(ow, max(sz2[0], sz2[1]), min(sz2[0], sz2[1]), sz2[2], float(oy if sz2[0] >= sz2[1] else oy + np.pi / 2), 100))
    rep["obstacles"] = [o.as_dict() for o in R.obstacles]
    for side in ("left", "right"):
        gp = R.plan_grasp(side, cub)
        rep[f"grasp_{side}"] = None if gp is None else {"yaw_deg": round(float(np.degrees(gp[4])), 1)}
        if gp is not None:
            R._attach(cub, R.grip_depth(cub))
            rp = R.plan_release(side, cub, gp[1])
            R.held = None
            rep[f"release_{side}"] = None if rp is None else {"yaw_deg": round(float(np.degrees(rp[4])), 1),
                                                              "tcp": np.round(rp[0].position, 3).tolist()}
        oq = R.open_q(cub)
        for pose, y in R.grasp_poses(cub)[:3]:
            h = np.asarray(bench.description.arms[side].home, float)
            ckg = {**R._ck(side, finger_q=oq), "ignore_env": "fingers"}
            q = R.planners[side].ik(pose, h, collision_kwargs=ckg)
            qp = None if q is None else R.planners[side].ik(pose.translated(dz=0.08), q, collision_kwargs=R._ck(side, finger_q=oq))
            qp2 = None if q is None else R.planners[side].ik(pose.translated(dz=0.08), q, collision_kwargs=None)
            t2 = None
            if qp2 is not None:
                t2 = {k: round(float(v[0]), 4) for k, v in R.planners[side].checker.terms_batch(np.asarray(qp2)[None], **R._ck(side, finger_q=oq)).items()}
            rep.setdefault(f"grasp_dbg_{side}", []).append({"yaw": round(float(np.degrees(y)), 1), "q": q is not None, "pre": qp is not None, "pre_nocoll": qp2 is not None, "pre_terms": t2})
        # raw IK without collision, for diagnosis
        for pose, y in R.grasp_poses(cub)[:2]:
            q = R.planners[side].ik(pose, np.asarray(bench.description.arms[side].home, float), collision_kwargs=None)
            rep.setdefault(f"grasp_ik_nocoll_{side}", []).append(q is not None)
            if q is not None:
                terms = R.planners[side].checker.terms_batch(np.asarray(q)[None], **{**R._ck(side), "ignore_env": "fingers"})
                rep.setdefault(f"grasp_terms_{side}", []).append({k: round(float(v[0]), 4) for k, v in terms.items()})
        for pose, y in R.release_poses(cub)[:6]:
            q = R.planners[side].ik(pose, np.asarray(bench.description.arms[side].home, float), collision_kwargs=None)
            rep.setdefault(f"release_ik_nocoll_{side}", []).append(q is not None)
    for o in list(R.obstacles):
        sv = R.obstacles
        R.obstacles = [x for x in sv if x is not o]
        pp = R.plan_push(o, cub.center[1])
        R.obstacles = sv
        rep.setdefault("push", []).append({"item": o.as_dict(), "plan": None if pp is None else {"side": pp[0], "tcp": np.round(pp[1].position, 3).tolist()}})
    if "aside" in meta["routine_cfg"]:
        for o in list(R.obstacles):
            R.obstacles = [x for x in R.obstacles if x is not o]
            sd, gp = R.choose_arm(o, key="aside")
            dbg = {}
            for side in ("left", "right"):
                h = np.asarray(bench.description.arms[side].home, float)
                g = R.plan_grasp(side, o)
                raw = []
                for pz, _ in R.grasp_poses(o)[:2]:
                    qz = R.planners[side].ik(pz, h, collision_kwargs=None)
                    if qz is None:
                        raw.append(None)
                        continue
                    oq = R.open_q(o)
                    t1 = R.planners[side].checker.terms_batch(np.asarray(qz)[None], **{**R._ck(side, finger_q=oq), "ignore_env": "fingers"})
                    qp = R.planners[side].ik(pz.translated(dz=0.08), qz, collision_kwargs=None)
                    t2 = None if qp is None else R.planners[side].checker.terms_batch(np.asarray(qp)[None], **R._ck(side, finger_q=oq))
                    raw.append({"g": {k: round(float(v[0]), 4) for k, v in t1.items()}, "pre": None if t2 is None else {k: round(float(v[0]), 4) for k, v in t2.items()}})
                rel = None
                if g is not None:
                    R._attach(o, R.grip_depth(o))
                    rel = R.plan_release(side, o, g[1], "aside") is not None
                    rawrel = [R.planners[side].ik(pz, h, collision_kwargs=None) is not None for pz, _ in R.release_poses(o, "aside")[:4]]
                    R.held = None
                    dbg[side] = {"grasp": True, "release": rel, "rawrel": rawrel}
                else:
                    dbg[side] = {"grasp": False, "raw": raw}
            rep.setdefault("aside", []).append({"item": o.as_dict(), "side": sd, "dbg": dbg})
    print("REACH=" + json.dumps(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
