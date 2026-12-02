"""The lane batch for DYNAMICS cells (L13 build item B3): each episode spec of the plan (tasks.kit.dyn.spec
episode_spec: K attempts of one cell) runs as its own `python -m tasks.kit.dyn.runner` process (one lab server per
episode, the K attempts in their fixed order, the recreate reset between them), under the episode timeout.

    python -m tasks.kit.dynbatch --plan plan.json --out DIR --lanes 1 --port0 8790 [--episode-timeout S]

stage/lanes.py launches it (the same argv as learning.eval.batch / tasks.kit.batch) for a lane whose specs carry
`"batch_module": "tasks.kit.dynbatch"`. Episode dirs are stage/lanes.py ep_rel's (<task>/<condition dir>/<policy>/s<seed>),
each with spec.json (the stall watchdog's `--spec` argv), episode.log and result.json. A runner that dies or times out
without a result.json gets one written here: INVALID (apparatus), never the candidate's loss. --port0 is accepted and
unused (the runner's server binds no port: it is driven in-process, as the carded runs were).
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def ep_rel(spec: dict) -> str:
    """= stage/lanes.py ep_rel (tests pin the equality)."""
    cond = ((spec.get("chaos") or {}).get("name") or "nominal").replace(":", "_")
    who = spec.get("policy", "scripted")
    return f"{spec['task']}/{cond}/{who}/s{spec['seed']}"


def run_one(spec: dict, out: Path, timeout_s: float, python: str = sys.executable, runner: str = "tasks.kit.dyn.runner") -> dict:
    ep = Path(out) / ep_rel(spec)
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "spec.json").write_text(json.dumps(spec, indent=1))
    res_p = ep / "result.json"
    if res_p.exists():
        res_p.unlink()
    t0 = time.time()
    why = None
    with open(ep / "episode.log", "a") as log:
        p = subprocess.Popen([python, "-u", "-m", runner, "--spec", str(ep / "spec.json"), "--out", str(ep)],
                             stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc = p.wait(timeout=timeout_s)
            if rc != 0 and not res_p.exists():
                why = f"runner exited rc {rc} without a result"
        except subprocess.TimeoutExpired:
            why = f"episode timed out after {timeout_s:.0f} s"
            try:
                if p.pid > 1:
                    os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            p.wait()
    if why is None and not res_p.exists():
        why = "runner wrote no result.json"
    if why is not None:
        res = dict(valid=False, invalid_reason=f"apparatus: {why}", success=False, score=None, backend="isaac",
                   wall_s=round(time.time() - t0, 1), dyn=None, timed_out="timed out" in why)
        res_p.write_text(json.dumps(res, indent=1))
        return res
    return json.loads(res_p.read_text())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--lanes", type=int, default=1)
    ap.add_argument("--port0", type=int, default=0)
    ap.add_argument("--episode-timeout", type=float, default=None)
    a = ap.parse_args(argv)
    plan = json.loads(Path(a.plan).read_text())
    eps = plan.get("episodes") or []
    bad = [s for s in eps if s.get("batch_module") != "tasks.kit.dynbatch"]
    if bad:
        print(f"dynbatch: {len(bad)} spec(s) are not dynamics episodes; refusing the plan", flush=True)
        return 2
    n_ok = 0
    for i, s in enumerate(eps):
        to = float(a.episode_timeout or s.get("episode_timeout_s") or 1800)
        r = run_one(s, Path(a.out), to)
        n_ok += bool(r.get("valid"))
        print(f"dynbatch {i + 1}/{len(eps)} {ep_rel(s)}: valid {r.get('valid')} score {r.get('score')} "
              f"{r.get('invalid_reason') or ''}", flush=True)
    print(f"dynbatch done: {n_ok}/{len(eps)} valid", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
