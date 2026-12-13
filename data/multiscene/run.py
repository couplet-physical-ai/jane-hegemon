"""Run the multi-scene plan on our boxes (devbox side). One batch per box (learning.eval.batch lanes = Isaac servers,
<= 6 per g7.8xlarge), results copied back into ROOT/raw/<run>/<box>/, the box dirs removed.

    python3 -m data.multiscene.run --plan PLAN.json --run NAME --box i-... [--box i-...] [--lanes 6] [--budget-s 14400]
    python3 -m data.multiscene.run --plan PLAN.json --run NAME --box i-... --only T401,P4a --limit 2    # a smoke

The bundle is ours (stage.box.build_src from this worktree, with the plan's first-time task packages through an
allowlist exam, as tasks/validate.py does) plus data/ (this package), content-addressed under ~/jh/srcs/<content>.
The batch is detached (nohup setsid) and recorded under ~/.jane-hegemon/jobs/ (the fleet's idle sweep counts it as our
work); it is waited for with bounded polls and killed only by its recorded process group.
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

from . import REPO, ROOT


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S ") + msg, flush=True)


def bundle(B, run_dir: Path, tids: list[str]) -> tuple[Path, str]:
    """Our bundle with these tasks' packages + data/ -> (dir, version 'c<sha8>:msdata')."""
    from stage import exam as EX  # noqa: PLC0415
    from tasks import kit as K  # noqa: PLC0415

    allow = run_dir / "allowlist-exam.json"
    spec = {}
    for t in tids:
        m = K.load(REPO / "tasks" / t)
        spec[t] = {"conditions": m["conditions"], "profiles": m["profiles"], "backend": m.get("backend") or {}}
    allow.write_text(json.dumps({"first_time": {"tasks": spec, "dev": list(tids), "reps": 1}}))
    old = {k: os.environ.get(k) for k in ("JH_EXAM", "JH_TASKS_DIR")}
    os.environ["JH_EXAM"], os.environ["JH_TASKS_DIR"] = str(allow), str(REPO / "tasks")
    try:
        sdir, _ = B.build_src(src_dir=REPO)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    shutil.copytree(REPO / "data", sdir / "data", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests"))
    for t in tids:
        if not (sdir / "tasks" / t / "task.json").exists():
            raise RuntimeError(f"the bundle has no tasks/{t}")
    version = "c" + EX.files_sha(sdir) + ":msdata"
    (sdir / "VERSION").write_text(version + "\n")
    return sdir, version


class Runner:
    def __init__(self, box_id: str, run: str, name: str):
        from stage import box as B  # noqa: PLC0415
        self.B = B
        self.box = B.own_box(box_id)
        self.run, self.name = run, name
        self.commit = (B.ready_info(self.box) or {}).get("lab_commit")
        if not self.commit:
            raise RuntimeError(f"{self.box.name}: not prepared (no READY.json lab_commit)")
        self.rdir = f"jh/msdata/{run}-{name}"
        self.content = None

    def put(self, sdir: Path, version: str) -> None:
        self.content = self.B.src_content(version)
        self.B._put_bundle(self.box, sdir, self.content)

    def start(self, plan: Path, lanes: int, port0: int, budget_s: int) -> None:
        B, box, rdir = self.B, self.box, self.rdir
        rc, _, err = B.bash(box, f"rm -rf ~/{rdir} && mkdir -p ~/{rdir} ~/.jane-hegemon/jobs", 30)
        if rc != 0:
            raise RuntimeError(f"mkdir {rdir}: {err[-200:]}")
        if B.rsync(box, str(plan), f"{rdir}/plan.json", 120) != 0:
            raise RuntimeError("rsync plan")
        cmd = (f"{B.env_prelude(self.commit, self.content)}; timeout {budget_s} python -u -m data.multiscene.batch "
               f"--plan ~/{rdir}/plan.json --out ~/{rdir}/out --lanes {lanes} --port0 {port0} --episode-timeout 1800")
        start = (f"nohup setsid bash -c {shlex.quote(cmd)} > ~/{rdir}/batch.log 2>&1 < /dev/null & "
                 f"P=$!; echo $P > ~/{rdir}/batch.pid; echo $P > ~/.jane-hegemon/jobs/msdata-{self.name}.pid; echo started")
        rc, out, err = B.bash(box, start, 60)
        if "started" not in out:
            raise RuntimeError(f"start: rc={rc} {err[-300:]}")
        log(f"{box.name}: batch started ({self.rdir})")

    def status(self) -> tuple[bool, int]:
        rc, out, _ = self.B.bash(self.box, f"P=$(cat ~/{self.rdir}/batch.pid); if [[ \"$P\" =~ ^[0-9]+$ ]] && kill -0 $P "
                                           f"2>/dev/null; then echo RUNNING; else echo DONE; fi; "
                                           f"find ~/{self.rdir}/out -name result.json 2>/dev/null | wc -l", 60)
        toks = out.split()
        return ("RUNNING" in out), int(toks[-1]) if toks and toks[-1].isdigit() else -1

    def stop(self) -> None:
        self.B.bash(self.box, f"P=$(cat ~/{self.rdir}/batch.pid); [[ \"$P\" =~ ^[0-9]+$ ]] && [ \"$P\" -gt 1 ] && "
                              f"kill -TERM -$P", 30)

    def collect(self, dest: Path, remove: bool = True) -> int:
        dest.mkdir(parents=True, exist_ok=True)
        rc = self.B.rsync(self.box, f"{self.rdir}/", str(dest) + "/", 3600, down=True, extra=["--exclude", "*.mp4"])
        if rc == 0 and remove:
            self.B.bash(self.box, f"rm -rf ~/{self.rdir} ~/.jane-hegemon/jobs/msdata-{self.name}.pid", 120)
        return rc


def split_plan(eps: list[dict], n: int) -> list[list[dict]]:
    """Round-robin over the episodes sorted longest-horizon first (balanced boxes)."""
    order = sorted(eps, key=lambda s: (-float(s.get("horizon_s") or 120), str(s.get("task")), int(s.get("seed"))))
    out = [[] for _ in range(n)]
    for i, s in enumerate(order):
        out[i % n].append(s)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m data.multiscene.run")
    ap.add_argument("--plan", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--box", action="append", required=True)
    ap.add_argument("--lanes", type=int, default=6)
    ap.add_argument("--port0", type=int, default=8790)
    ap.add_argument("--budget-s", type=int, default=4 * 3600)
    ap.add_argument("--only", default="")
    ap.add_argument("--limit", type=int, default=0, help="at most this many episodes per task (smoke)")
    ap.add_argument("--no-wait", action="store_true")
    a = ap.parse_args(argv)
    from stage import box as B  # noqa: PLC0415

    eps = json.loads(Path(a.plan).read_text())["episodes"]
    only = [x for x in a.only.split(",") if x]
    if only:
        eps = [s for s in eps if s["task"] in only]
    if a.limit:
        seen: dict = {}
        keep = []
        for s in eps:
            k = s["task"]
            if seen.get(k, 0) < a.limit:
                keep.append(s)
                seen[k] = seen.get(k, 0) + 1
        eps = keep
    run_dir = ROOT / "raw" / a.run
    run_dir.mkdir(parents=True, exist_ok=True)
    tids = sorted({s["task"] for s in eps if s["task"] != "P4a"})
    sdir, version = bundle(B, run_dir, tids)
    parts = split_plan(eps, len(a.box))
    runners = []
    try:
        for i, (bid, part) in enumerate(zip(a.box, parts)):
            if not part:
                continue
            r = Runner(bid, a.run, f"b{i}")
            r.put(sdir, version)
            p = run_dir / f"plan-b{i}.json"
            p.write_text(json.dumps({"episodes": part}, indent=1))
            r.start(p, a.lanes, a.port0, a.budget_s)
            runners.append((r, len(part)))
    finally:
        shutil.rmtree(sdir, ignore_errors=True)
    (run_dir / "run.json").write_text(json.dumps({"version": version, "boxes": [r.box.id for r, _ in runners],
                                                  "episodes": len(eps), "started": int(time.time())}, indent=1))
    if a.no_wait:
        return 0
    t0 = time.time()
    left = dict((r.name, (r, n)) for r, n in runners)
    while left:
        time.sleep(60)
        for name, (r, n) in list(left.items()):
            running, done = r.status()
            log(f"{r.box.name} {name}: {done}/{n} episodes")
            if not running:
                r.collect(run_dir / name)
                del left[name]
            elif time.time() - t0 > a.budget_s + 600:
                r.stop()
                r.collect(run_dir / name)
                del left[name]
    log("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
