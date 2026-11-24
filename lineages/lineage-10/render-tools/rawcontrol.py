"""era2-feed: the dressed P4a control's six episodes (sealed P4a-control-dressed/20261118T1558Z/plan_d.json, the frames
every canary window compares against) re-run with the camera model off and the crystal frames logged at full size, so
the feed models can be applied offline to the same raw instants. Run from the era2-feed worktree root:

    python3 rawcontrol.py --box i-... --lanes N --port0 P --out DIR
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, os.getcwd())
from stage import box as B  # noqa: E402

PLAN = Path("/data/jane-hegemon/sealed/ft-validate/P4a-control-dressed/20261118T1558Z/plan_d.json")
LIB = Path("/data/jane-hegemon/libs/base-r1")
HARNESS = Path("/data/jane-hegemon/sealed/ft-validate/_kit4/harness-l3seed")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--box", required=True)
    ap.add_argument("--lanes", type=int, required=True)
    ap.add_argument("--port0", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--skip", type=int, default=0, help="run only episodes[skip:] of the plan")
    ap.add_argument("--env", action="append", default=[], help="KEY=VAL added to every episode server env (era2-render)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    box = B.own_box(a.box)
    commit = (B.ready_info(box) or {}).get("lab_commit")
    sdir, sver = B.build_src(src_dir=Path(os.getcwd()))
    try:
        content = B.src_content(sver)
        B._put_bundle(box, sdir, content)
    finally:
        shutil.rmtree(sdir, ignore_errors=True)
    prefix = B.install_library(box, LIB)
    hdir = B.install_harness(box, HARNESS)
    print("bundle", sver, "lab", commit, "lib", prefix, "harness", hdir, flush=True)
    eps = json.loads(PLAN.read_text())["episodes"][a.skip:]
    for s in eps:
        s["crystal"] = {**s["crystal"], "log_side": 640, "library": f"{prefix}.library.r1"}
        s["floor"] = {**s["floor"], "camera": False}
        if a.env:
            srv = s["params"].setdefault("server", {})
            srv["env"] = {**(srv.get("env") or {}), **dict(e.split("=", 1) for e in a.env)}
        rt = s["floor"].get("realtime") or {}
        if rt:
            s["floor"]["realtime"] = {**rt, "jane_dir": hdir, "harness_dir": hdir}
    rdir = f"jh/ft/val/era2render-rawcontrol-{time.strftime('%H%M')}"
    (out / "plan.json").write_text(json.dumps({"episodes": eps}, indent=1))
    rc, _, err = B.bash(box, f"rm -rf ~/{rdir} && mkdir -p ~/{rdir}", 30)
    if rc != 0 or B.rsync(box, str(out / "plan.json"), f"{rdir}/plan.json", 120) != 0:
        raise SystemExit(f"prepare: {err[-200:]}")
    cmd = (f"{B.env_prelude(commit, content)}; timeout 3000 python -u -m veil.dressing.batch "
           f"--plan ~/{rdir}/plan.json --out ~/{rdir}/out --lanes {a.lanes} --port0 {a.port0} --episode-timeout 1500")
    start = (f"nohup setsid bash -c {shlex.quote(cmd)} > ~/{rdir}/batch.log 2>&1 < /dev/null & "
             f"echo $! > ~/{rdir}/batch.pid; echo started")
    rc, o, err = B.bash(box, start, 60)
    if "started" not in o:
        raise SystemExit(f"start: {err[-300:]}")
    t0 = time.time()
    while True:
        time.sleep(30)
        rc, o, _ = B.bash(box, f"P=$(cat ~/{rdir}/batch.pid); if [[ \"$P\" =~ ^[0-9]+$ ]] && kill -0 $P 2>/dev/null; "
                               f"then echo RUNNING; else echo DONE; fi; grep -c 'success=' ~/{rdir}/batch.log || true", 60)
        if "DONE" in o or time.time() - t0 > 3300:
            break
        print(time.strftime("%H:%M:%S"), "control:", o.split()[-1] if o.split() else "?", "/ 6", flush=True)
    B.rsync(box, f"{rdir}/", str(out) + "/", 900, down=True, extra=["--exclude", "*.mp4"])
    B.bash(box, f"rm -rf ~/{rdir}", 60)
    print("done", round(time.time() - t0), "s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
