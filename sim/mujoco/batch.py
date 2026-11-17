"""CPU-parallel MuJoCo lanes: a queue of P4a episodes, N lanes per box, one bounded subprocess per episode.

    python -m sim.mujoco.batch --plan plan.json --out RUN_DIR --lanes 16 [--episode-timeout 1200]

plan.json = {"episodes": [spec, ...]} (learning.eval.batch's format; sim/parity/plan.py writes it). Same run-dir layout
as learning.eval.batch: RUN_DIR/<task>/<cond>/<policy>/s<seed>/{spec.json,result.json,trace.json,episode.log},
RUN_DIR/rows.jsonl, status.json and, at the end, summary.json. Resumable: an episode whose result.json is valid (or
a real, non-infra invalid row) is skipped; harness/infra rows are retried once.

Every episode is `timeout <episode-timeout> python -m sim.mujoco.episode --spec ...` in its own session (a hung
episode is killed by its process group, never by name). Each lane is single-threaded (OMP/OpenBLAS/MKL threads = 1),
so N lanes use ~N cores. Rendering: MUJOCO_GL=egl on GPU boxes, osmesa on CPU-only boxes (libosmesa6).
NEVER on devbox-farce beyond a capped probe (AGENTS.md): this is for a dedicated CPU box.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

INFRA = ("harness:", "infra", "no result", "batch error", "timeout")


def ep_dir(out: Path, s: dict) -> Path:
    cond = ((s.get("chaos") or {}).get("name") or "nominal").replace(":", "_")
    return out / s["task"] / cond / s.get("policy", "scripted") / f"s{s['seed']}"


def finished(d: Path) -> bool:
    rp = d / "result.json"
    if not rp.exists():
        return False
    r = json.loads(rp.read_text())
    why = r.get("invalid_reason") or ""
    if r.get("valid") or not why.startswith(INFRA):
        return True
    rp.rename(rp.with_name(f"result_retry_{int(time.time())}.json"))
    return False


def run_one(s: dict, out: Path, timeout_s: int, env: dict) -> dict:
    d = ep_dir(out, s)
    d.mkdir(parents=True, exist_ok=True)
    spec = {**s, "out": str(d)}
    (d / "spec.in.json").write_text(json.dumps(spec, indent=1, default=float))
    t0 = time.monotonic()
    with open(d / "episode.log", "w") as log:
        p = subprocess.Popen(["timeout", "-k", "30", str(timeout_s), sys.executable, "-u", "-m", "sim.mujoco.episode", "--spec", str(d / "spec.in.json")],
                             stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, start_new_session=True)
        try:
            p.wait(timeout=timeout_s + 90)
        except subprocess.TimeoutExpired:
            # signal hygiene (stage/safekill.py, inline: this bundle has no stage/): the episode's own new session only,
            # never a pgid <= 1 or our own process group
            if p.pid > 1 and p.pid != os.getpgid(0):
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(p.pid, signal.SIGKILL)
            p.wait(timeout=30)
    rp = d / "result.json"
    if rp.exists():
        row = json.loads(rp.read_text())
    else:
        row = {"task": s["task"], "seed": s["seed"], "condition": (s.get("chaos") or {}).get("name") or "nominal", "backend": "mujoco",
               "valid": False, "invalid_reason": f"no result (rc={p.returncode}{', timeout' if p.returncode in (124, 137) else ''})",
               "success": False}
        rp.write_text(json.dumps(row, indent=1))
    row["_lane_wall_s"] = round(time.monotonic() - t0, 1)
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--lanes", type=int, default=8)
    ap.add_argument("--episode-timeout", type=int, default=1200)
    a = ap.parse_args(argv)
    out = Path(a.out).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    eps = json.loads(Path(a.plan).read_text())["episodes"]
    env = dict(os.environ)
    env.update({"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "NUMEXPR_NUM_THREADS": "1", "LP_NUM_THREADS": "1",
                "PYTHONDONTWRITEBYTECODE": "1", "GIT_TERMINAL_PROMPT": "0"})
    env.setdefault("MUJOCO_GL", "egl")
    q: queue.Queue = queue.Queue()
    todo = [s for s in eps if not finished(ep_dir(out, s))]
    for s in todo:
        q.put(s)
    lock = threading.Lock()
    st = {"n": len(eps) - len(todo), "total": len(eps), "started": time.time(), "lanes": a.lanes, "backend": "mujoco"}

    def lane(k: int) -> None:
        while True:
            try:
                s = q.get_nowait()
            except queue.Empty:
                return
            try:
                row = run_one(s, out, a.episode_timeout, env)
            except Exception as e:  # noqa: BLE001 - one broken episode must not kill the lane
                row = {"task": s["task"], "seed": s["seed"], "valid": False, "invalid_reason": f"batch error: {e!r}", "backend": "mujoco"}
                (ep_dir(out, s) / "result.json").write_text(json.dumps(row, indent=1))
            with lock:
                st["n"] += 1
                with open(out / "rows.jsonl", "a") as f:
                    f.write(json.dumps(row, default=float) + "\n")
                st["updated"] = time.time()
                (out / "status.json").write_text(json.dumps(st))
                print(f"[lane {k}] {st['n']}/{st['total']} {s['task']} s{s['seed']} {(s.get('chaos') or {}).get('name') or 'nominal'}: "
                      f"success={row.get('success_referee')} strict={row.get('success_referee_strict')} mode={row.get('failure_mode')} "
                      f"valid={row.get('valid')} ({row.get('_lane_wall_s')} s)", flush=True)

    th = [threading.Thread(target=lane, args=(k,), daemon=True) for k in range(a.lanes)]
    for t in th:
        t.start()
    for t in th:
        t.join()
    rows = [json.loads((ep_dir(out, s) / "result.json").read_text()) for s in eps if (ep_dir(out, s) / "result.json").exists()]
    walls = sorted(r.get("wall_s_total") or 0 for r in rows if r.get("valid"))
    el = time.time() - st["started"]
    summ = {"rows": len(rows), "valid": sum(bool(r.get("valid")) for r in rows), "lanes": a.lanes, "elapsed_s": round(el, 1),
            "episodes_per_h": round(3600 * len(todo) / el, 1) if el > 0 and todo else None,
            "wall_s_p50": walls[len(walls) // 2] if walls else None}
    (out / "summary.json").write_text(json.dumps(summ, indent=1))
    print("BATCH DONE", json.dumps(summ), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
