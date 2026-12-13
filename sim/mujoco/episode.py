"""One P4a episode on MuJoCo with the robot's own scripted routine (robots/lab_autonomy, unchanged): learning.eval's
episode runner (learning.eval.episode.run, unchanged) against an in-process MuJoCo bench server.

    python -m sim.mujoco.episode --spec spec.json

spec = {"task": "P4a", "policy": "scripted", "seed": 962000, "chaos": null | {"name": "nudge_ball", "params": null},
        "params": null (= learning.data.randomize.sample("T1", seed, 1), as the Isaac batch), "out": "<dir>",
        "hooks": [...] (learning.eval hook factories, e.g. floor.hook:make_hook; optional), "plan_time_scale": 3.0}

What is the same as an Isaac episode (learning.eval.batch -> episode.run): the scene randomization (randomize.sample
T1 level 1 + the chaos scenario's server_overrides, applied to the MuJoCo model the way randomize.stage_text applies
them to the Isaac episode stage), the routine's lab map (the SAME per-episode USD stage, randomize.server_spec, read by
lab_autonomy's environment_from_usd), sim.reset / randomize.apply / chaos setup + ticks, the executor (1/30 s frames of
8 ticks at 240 Hz), the hooks (on_start / before_policy / on_frame / after_policy / after_settle), the routine's own
depth perception from its own cameras, the referee (tasks' BallToBoxGT + the routine's GT score through the same
openyam-bench/1 calls: world.list, machine.list, sim.step), the station drift (3 mm) and learning.eval.referee's
success / strict. result.json carries every field learning.eval writes, plus:

    backend: "mujoco", mujoco: {version, scene_sha256, contact_model, applied DR, step/render counters},
    t_end: policy end, sim s from the policy start (= policy_end_s), needs: what the condition needs, route: mujoco

What differs, by design:
- no video, no hero camera, NO RGB anywhere: read_camera(depth=False) is Unsupported on this backend (the episode's
  camera warm-up reads depth instead); a hook that asks for RGB frames (floor's supervisor _frames()) gets nothing;
- learning.eval's "server on the authored GPU PhysX scene" validity check is Isaac-only: it is replaced by the MuJoCo
  identity check (mujoco.info answers with the expected scene sha256); physx_* fields are null;
- per-episode server = a fresh MjData from the compiled model (the Isaac batch's fresh-server rule: nothing carries over).
"""
from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import sys
import time
import traceback
from pathlib import Path

log = logging.getLogger("jh.sim.mujoco.episode")

VERSION = "jh-mujoco-episode/1"


def lab_root() -> Path:
    import learning

    return Path(learning.__file__).resolve().parents[1]


def episode_stage(params: dict, overrides: dict | None, chaos, out: Path) -> str:
    """The Isaac episode stage for the same params (randomize.server_spec): the routine's lab map reads it."""
    from learning.data import randomize as RZ

    spec = RZ.server_spec(params, out / "_stage", overrides)
    stage = spec["stage"]
    if chaos is not None and hasattr(chaos, "stage_layer"):
        stage = chaos.stage_layer(stage, params, str(out / "_stage")) or stage
    return stage


def _warm_depth(bench, name: str, tries: int = 4) -> None:
    for _ in range(tries):
        bench.cameras[name].read(depth=True)
        return


@contextlib.contextmanager
def mujoco_patches(info: dict):
    """learning.eval.episode on MuJoCo: the Isaac-only GPU-scene check sees a passing descriptor (the row's physx
    fields are nulled afterwards and the MuJoCo identity goes in their place); the camera warm-up reads depth."""
    import learning.eval.episode as E
    import lab_autonomy.run_transfer as RT

    o_physx, o_sim, o_warm = E._physx, E._simjoints, RT.warm_camera
    E._physx = lambda target: {"physx_device": "cuda:0", "physx_hz": 240,  # noqa: E731 (replaced in the row)
                               "scene_effective": {"physxScene:enableGPUDynamics": "True", "physxScene:broadphaseType": "GPU"}}
    E._simjoints = lambda target: None  # noqa: E731
    RT.warm_camera = _warm_depth
    try:
        yield
    finally:
        E._physx, E._simjoints, RT.warm_camera = o_physx, o_sim, o_warm


def run_episode(spec: dict) -> dict:
    import numpy as np  # noqa: F401
    import learning.eval.episode as E
    from learning.data import randomize as RZ

    from . import routing
    from .serve import free_port, start_in_thread

    t_wall = time.monotonic()
    out = Path(spec["out"]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    task = spec.get("task", "P4a")
    if task != "P4a":
        raise SystemExit(f"sim.mujoco: task {task} not ported (P4a only)")
    seed = int(spec["seed"])
    cond = (spec.get("chaos") or {}).get("name") or "nominal"
    route = routing.route(task, cond)
    if route["backend"] != "mujoco" and not spec.get("force"):
        raise SystemExit(f"{task}/{cond} needs {route['needs']}: route {route['backend']} ({route['why']})")
    params = spec.get("params") or RZ.sample("T1", seed, 1)
    chaos = E.load_chaos(spec.get("chaos"), task=task)
    ov = chaos.server_overrides(params) if chaos is not None else None
    stage = episode_stage(params, ov, chaos, out)
    port = free_port()
    mov = ov
    removed = ((getattr(chaos, "plan", None) or {}).get("removed") or []) if chaos is not None else []
    if removed:  # chaos v2 missing_object: prims deactivated by the stage layer -> bodies removed from the MuJoCo model
        mov = {**(ov or {}), "remove": [str(r).rsplit("/", 1)[-1] for r in removed]}
    srv, th = start_in_thread(port, params=params, overrides=mov, scene_xml=spec.get("scene_xml"))
    be = srv.backend
    info0 = be.info()
    run_spec = {**{k: v for k, v in spec.items() if k not in ("scene_xml", "force")},
                "task": task, "policy": spec.get("policy", "scripted"), "seed": seed, "params": params,
                "target": f"ws://127.0.0.1:{port}", "stage": stage, "video": False, "out": str(out)}
    (out / "spec.json").write_text(json.dumps({**run_spec, "backend": "mujoco"}, indent=1, default=str))
    row = {}
    try:
        with mujoco_patches(info0):
            row = E.run(run_spec)
    except Exception as e:  # noqa: BLE001 - a harness crash: an invalid row (re-run), never a policy failure
        log.exception("episode harness crashed")
        row = {"task": task, "seed": seed, "condition": cond, "valid": False, "invalid_reason": f"harness: {e!r}",
               "traceback": traceback.format_exc()[-4000:], "success": False}
    finally:
        info = be.info()
        srv.stop()
        th.join(timeout=30)
    row.update({
        "backend": "mujoco", "route": route["backend"], "needs": route["needs"],
        "physx_device": None, "physx_hz": None, "physx_scene": None,
        "mujoco": {"version": info["mujoco"], "scene_sha256": info["scene_sha256"], "contact_model": info["contact_model"],
                   "applied": info["applied"], "stats": info["stats"], "gl": info["gl"], "debug_rgb": info["debug_rgb"],
                   "driver": VERSION},
        "t_end": row.get("policy_end_s"),
        "wall_s_total": round(time.monotonic() - t_wall, 1),
    })
    if info["debug_rgb"]:
        row["valid"], row["invalid_reason"] = False, "JH_MUJOCO_DEBUG_RGB=1: debug run, never scored"
    if spec.get("expect_scene_sha256") and spec["expect_scene_sha256"] != info["scene_sha256"]:
        row["valid"], row["invalid_reason"] = False, f"scene {info['scene_sha256'][:12]} != expected {spec['expect_scene_sha256'][:12]}"
    (out / "result.json").write_text(json.dumps(row, indent=1, default=float))
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", required=True)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    for noisy in ("websockets", "asyncio", "openyam_bench.client", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    spec = json.loads(Path(a.spec).read_text())
    done = Path(spec.get("out") or Path(a.spec).parent) / "result.json"
    if done.exists():
        log.info("already scored: %s", done)
        return 0
    row = run_episode(spec)
    log.info("MUJOCO EPISODE %s seed %s %s: valid=%s success_referee=%s strict=%s mode=%s wall=%.0fs", row.get("task"), row.get("seed"),
             row.get("condition"), row.get("valid"), row.get("success_referee"), row.get("success_referee_strict"), row.get("failure_mode"),
             row.get("wall_s_total") or 0)
    return 0 if row.get("valid") else 3


if __name__ == "__main__":
    sys.exit(main())
