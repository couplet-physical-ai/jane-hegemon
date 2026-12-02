"""Gate batches of L13 public packages on a suite box (families.md 5.2: gate 1's 960 / 1920 Hz rate comparison and
deep-contact audit, gate 2 / 3 teacher rows), moved onto the branch from lot L2's scratch runner (l2run.py, l2b-l2e).

The scripted teacher alone, the tasks/validate.py check-1 way: tasks.kit.wallbatch --inner tasks.kit.batch on the box,
the L12 world lab tree (83bd936, paused boot), local run dirs under runs/suite-l13/<lot>/<name>/ (never sealed/). The
rate is set in the BUNDLE's copy of the package only and the audit flag is exported in the batch shell, both through
tasks.kit.gates.rategate; the package in git is never edited. Every remote command is bounded; ssh BatchMode via
stage.box. Nothing here limits or clamps the simulation (D103).

    python3 -m tasks.kit.gates.batchrun start NAME --cells T1316/nominal:16+17,T1316/v:stale:16 [--profile reg]
            --box dyn6 --lanes 2 --port0 8990 [--budget S] [--episode-timeout S] [--physics-hz 960] [--deep-audit]
    python3 -m tasks.kit.gates.batchrun status NAME
    python3 -m tasks.kit.gates.batchrun fetch NAME     (rsync results back; nothing removed on the box until 'clean')
    python3 -m tasks.kit.gates.batchrun clean NAME

Environment (all optional): JH_GATE_RUNS (local run root, default runs/suite-l13/l2 under the data root), JH_GATE_LOT
(remote dir under ~/jh/suite-l13/, default l2), FLEET_DIR (a fleet view naming the box and its pinned host key in
known_hosts.d), JH_STAGE_DIR, JH_GATE_LAB (lab tree, default 83bd936).
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from tasks.kit.gates import rategate as RG

REPO = Path(__file__).resolve().parents[3]
DATA = Path("/data/jane-hegemon")
RUNS = Path(os.environ.get("JH_GATE_RUNS", str(DATA / "runs" / "suite-l13" / "l2")))
LOT = os.environ.get("JH_GATE_LOT", "l2")
LAB = os.environ.get("JH_GATE_LAB", "83bd936")
# suite boxes (never L12's fleet): Tokyo set-1 and the one-time spot box jh-l13-dyn-6
BOXES = {"set1": ("i-0171733ec2ca481ed", "jh-jh-era2-set-1", "ap-northeast-1", "g6e.8xlarge"),
         "dyn6": ("i-0019e5c3eedf93cd0", "jh-l13-dyn-6", "us-east-1", "g7e.2xlarge")}
os.environ["GIT_TERMINAL_PROMPT"] = "0"


def log(m: str) -> None:
    print(time.strftime("%H:%M:%SZ ", time.gmtime()) + m, flush=True)


def the_box(which: str = "set1"):
    from stage import box as B   # noqa: PLC0415
    box_id, name, region, typ = BOXES[which]
    out = subprocess.run(["timeout", "60", "aws", "ec2", "describe-instances", "--region", region, "--instance-ids", box_id,
                          "--output", "json", "--no-cli-pager"], capture_output=True, text=True, timeout=80,
                         stdin=subprocess.DEVNULL, env={**os.environ, "AWS_PAGER": ""})
    inst = json.loads(out.stdout)["Reservations"][0]["Instances"][0]
    if inst["State"]["Name"] != "running":
        raise SystemExit(f"{box_id} is {inst['State']['Name']}")
    fleet = os.environ.get("FLEET_DIR")
    if not fleet or not (Path(fleet) / "known_hosts.d" / box_id).exists():
        raise SystemExit(f"no pinned host key for {box_id} (FLEET_DIR={fleet!r})")
    return B.Box(id=box_id, ip=inst["PublicIpAddress"], name=name, region=region, type=typ)


def bundle(box, rdir: Path, tids: list[str], physics_hz: int | None = None) -> str:
    from stage import box as B   # noqa: PLC0415
    allow = rdir / "allowlist-exam.json"
    specs = {}
    for tid in tids:
        t = json.loads((REPO / "tasks" / tid / "task.json").read_text())
        specs[tid] = {"conditions": t["conditions"], "profiles": t["profiles"], "backend": t.get("backend") or {}}
    allow.write_text(json.dumps({"first_time": {"tasks": specs, "dev": tids, "reps": 1}}))
    os.environ["JH_EXAM"], os.environ["JH_TASKS_DIR"] = str(allow), str(REPO / "tasks")
    sdir, sver = B.build_src(src_dir=REPO)
    try:
        for tid in tids:
            if not (sdir / "tasks" / tid / "task.json").exists():
                raise SystemExit(f"the bundle has no tasks/{tid}")
        for f in RG.set_bundle_rate(sdir, tids, physics_hz):
            log(f"bundle: {f} physics_hz {physics_hz}")
        content = RG.content_key(B.src_content(sver), physics_hz)
        B._put_bundle(box, sdir, content)
    finally:
        shutil.rmtree(sdir, ignore_errors=True)
    log(f"bundle {sver} content {content}")
    return content


def plan_cells(cells: str, profile: str) -> list[dict]:
    from tasks import kit as K   # noqa: PLC0415
    specs = []
    for item in cells.split(","):
        tid, c = item.split("/", 1)
        td = REPO / "tasks" / tid
        t = K.load(td)
        cond, _, offs = c.rpartition(":")
        cell = [K.base_episode(td, cond, profile, K.seed_for(t, cond, profile, int(o))) for o in offs.split("+")]
        # a dressing-level >= 3 package runs only under its own dressing key (as tasks.validate.dressed, D66; inline:
        # stage.round reads JH_EXAM at import, which bundle() points at the allowlist)
        tj = json.loads((td / "task.json").read_text())
        if int(tj.get("dressing_level") or 1) >= 3:
            from tasks.kit.realism.level8 import task_key   # noqa: PLC0415
            k = task_key(tj)
            cell = [{**s, "params": {**s["params"], "kit": {**s["params"]["kit"], "dressing": k}}} for s in cell]
        specs.extend(cell)
    return specs


def start(a) -> int:
    from stage import box as B   # noqa: PLC0415
    rdir = RUNS / a.name
    rdir.mkdir(parents=True, exist_ok=True)
    box = the_box(a.box)
    tids = sorted({c.split("/", 1)[0] for c in a.cells.split(",")})
    content = bundle(box, rdir, tids, a.physics_hz)
    specs = plan_cells(a.cells, a.profile)
    (rdir / "plan.json").write_text(json.dumps({"episodes": specs}, indent=1))
    r = f"jh/suite-l13/{LOT}/{a.name}"
    B.bash(box, f"rm -rf ~/{r} && mkdir -p ~/{r}/out ~/.jane-hegemon/jobs", 30)
    if B.rsync(box, str(rdir / "plan.json"), f"{r}/plan.json", 120) != 0:
        raise SystemExit("rsync plan")
    oname = f"out-{LOT}-{a.name}"
    cmd = (f"{B.env_prelude(LAB, content)}; export LAB_BOOT=paused; {RG.audit_export(a.deep_audit)}ln -sfn out ~/{r}/{oname} && "
           f"timeout {a.budget} nice -n 5 python -u -m tasks.kit.wallbatch --inner tasks.kit.batch --plan ~/{r}/plan.json "
           f"--out ~/{r}/{oname} --lanes {a.lanes} --port0 {a.port0} --episode-timeout {a.episode_timeout}")
    st = (f"nohup setsid bash -c {shlex.quote(cmd)} > ~/{r}/batch.log 2>&1 < /dev/null & P=$!; echo $P > ~/{r}/batch.pid; "
          f"echo $P > ~/.jane-hegemon/jobs/{LOT}-{a.name}.pid; echo started $P")
    rc, out, err = B.bash(box, st, 60)
    log(f"start {a.name}: {out.strip()} {err[-200:]}")
    head = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30).stdout.strip()
    (rdir / "run.json").write_text(json.dumps({
        "name": a.name, "box": box.id, "which": a.box, "ip": box.ip, "remote": r, "lanes": a.lanes, "port0": a.port0,
        "lab": LAB, "src_content": content, "n": len(specs), "cells": a.cells, "profile": a.profile, "started": time.time(),
        "physics_hz": a.physics_hz or 480, "deep_audit": bool(a.deep_audit), "head": head}, indent=1))
    return 0 if "started" in out else 1


def _run(name: str) -> dict:
    return json.loads((RUNS / name / "run.json").read_text())


def status(a) -> int:
    from stage import box as B   # noqa: PLC0415
    run = _run(a.name)
    r = run["remote"]
    rc, out, _ = B.bash(the_box(run.get("which", "set1")),
                        f"P=$(cat ~/{r}/batch.pid); kill -0 $P 2>/dev/null && echo RUNNING || echo DONE; "
                        f"grep -c 'success=' ~/{r}/batch.log; tail -4 ~/{r}/batch.log; ls ~/{r}/out | head", 60)
    print(out)
    return 0


def fetch(a) -> int:
    from stage import box as B   # noqa: PLC0415
    run = _run(a.name)
    B.rsync(the_box(run.get("which", "set1")), f"{run['remote']}/", str(RUNS / a.name) + "/", 900, down=True,
            extra=["--exclude", "*.mp4", "--exclude", "*.jpg", "--exclude", "*.png"])
    for f in sorted((RUNS / a.name).rglob("result.json")):
        x = json.loads(f.read_text())
        sg = (x.get("gt") or {}).get("subgoals") or x.get("subgoals") or {}
        print(f.parent.name, "seed", x.get("seed"), "success", x.get("success"), "valid", x.get("valid", True),
              "mode", x.get("failure_mode"), "sim_s", x.get("sim_s") or x.get("t_sim"), "frac", sg.get("frac"))
    return 0


def clean(a) -> int:
    from stage import box as B   # noqa: PLC0415
    run = _run(a.name)
    B.bash(the_box(run.get("which", "set1")), f"rm -rf ~/{run['remote']} ~/.jane-hegemon/jobs/{LOT}-{a.name}.pid", 60)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m tasks.kit.gates.batchrun", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("name")
    s.add_argument("--cells", required=True, help="TID/cond:off+off,... (offsets of the cell plan)")
    s.add_argument("--profile", default="reg")
    s.add_argument("--lanes", type=int, default=4)
    s.add_argument("--port0", type=int, default=8990)
    s.add_argument("--budget", type=int, default=14000)
    s.add_argument("--episode-timeout", type=int, default=12000)
    s.add_argument("--box", default="set1", choices=sorted(BOXES))
    s.add_argument("--deep-audit", action="store_true", help=f"{RG.AUDIT_ENV}=1 (gate 1's deep-contact audit, report-only)")
    s.add_argument("--physics-hz", type=int, default=None, choices=RG.GATE_RATES, help="gate 1's rate comparison (bundle copy only)")
    for n in ("status", "fetch", "clean"):
        sub.add_parser(n).add_argument("name")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(REPO))
    return {"start": start, "status": status, "fetch": fetch, "clean": clean}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
