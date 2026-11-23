"""era2-wipe design aid: write a task's stage and keep a lab server on it until --hold-s passes or the stop file
appears (client scripts iterate against it without a 2-minute boot each time).

    python -m tasks.kit.wipe_serve --task-dir DIR --condition nominal --seed 960016 --out DIR --port 9200 --hold-s 3000
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task-dir", required=True)
    ap.add_argument("--condition", default="nominal")
    ap.add_argument("--profile", default="reg")
    ap.add_argument("--seed", type=int, default=960016)
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", type=int, default=9200)
    ap.add_argument("--hold-s", type=float, default=3000)
    a = ap.parse_args(argv)
    from learning.eval import batch as B
    from learning.eval import tasks as T

    from . import base_episode, load
    from .dressing import ensure
    from .register import register
    from .stage import write_stage

    register()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    td = Path(a.task_dir)
    task = load(td)
    spec = base_episode(td, a.condition, a.profile, a.seed)
    kit = spec["params"]["kit"]
    if int(task.get("dressing_level") or 1) >= 3:
        from .realism.level6 import task_key
        kit = {**kit, "dressing": task_key(task)}
    ensure(td)
    stage = write_stage(task, td, kit, out / "gen", T.REPO)
    (out / "spec.json").write_text(json.dumps({"stage": str(stage), "params": {**spec["params"], "kit": kit}}, default=str))
    srv = B.Server(a.port, out, out / "servers")
    ok = srv.start(str(stage), {}, tries=3)
    (out / "UP").write_text(json.dumps({"ok": ok, "stage": str(stage)}))
    print("UP", ok, flush=True)
    stop = out / "STOP"
    end = time.time() + a.hold_s
    try:
        while ok and time.time() < end and not stop.exists():
            time.sleep(2)
    finally:
        srv.stop()
        (out / "UP").unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
