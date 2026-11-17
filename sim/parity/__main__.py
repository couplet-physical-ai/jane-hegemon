"""Collect the parity runs and write the gate table (sim/parity/GATE.md).

    python3 -m sim.parity collect [--box i-0e6e3591d8002c44c] [--no-pull]

1. pulls the Isaac run dirs (~/jh-parity/runs/isaac-w*) from the parity box (ip from /data/jane-hegemon/fleet/
   state.json; ssh key ~/.ssh/isaac-orb-devbox, known_hosts.d/<id>) into --runs (default /data/jane-hegemon/mj/runs,
   where the MuJoCo runs mjc-r2* already are);
2. merges them per backend (hard links) into <runs>/isaac and <runs>/mujoco;
3. compares (sim/parity/compare.py) and writes sim/parity/results/P4a__<cond>.json + sim/parity/RESULTS.md.
Needs numpy and the lab tree's openyam_bench (TCP forward kinematics); without numpy it re-runs itself with
JH_PARITY_PY (default /data/jane-hegemon/mj/venv/bin/python). Tiny compute (seconds); every remote call is bounded.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = Path("/data/jane-hegemon/mj/runs")
LAB = Path(os.environ.get("JH_LAB", "/data/jane-hegemon/lab/cb81121"))
PY = os.environ.get("JH_PARITY_PY", "/data/jane-hegemon/mj/venv/bin/python")
ISAAC_RUNS = ("isaac-w1", "isaac-w2", "isaac-w3", "isaac-w4")
MUJOCO_RUNS = ("mjc-r2a", "mjc-r2b", "mjc-r2c", "mjc-r2d", "mjc-r2e")
CONDITION_ORDER = ("nominal", "nudge_ball", "nudge_boat", "friction_low", "cart_offset", "pose_far", "obstacle_mid_reach",
                   "different_ball", "distractors_near", "v2:pose_far", "v2:cart_parked_badly", "v2:stall_short",
                   "v2:stall_long", "v2:missing_object")


def box_ip(box: str) -> str:
    st = json.loads(Path("/data/jane-hegemon/fleet/state.json").read_text())
    ip = ((st.get("boxes") or {}).get(box) or {}).get("ip")
    if not ip:
        raise SystemExit(f"{box}: no ip in fleet/state.json (stopped / gone?); pass --ip")
    return ip


def pull(box: str, ip: str, runs: Path) -> None:
    ssh = (f"ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 -o StrictHostKeyChecking=accept-new "
           f"-o UserKnownHostsFile=/data/jane-hegemon/fleet/known_hosts.d/{box} -o IdentitiesOnly=yes "
           f"-i {Path.home() / '.ssh/isaac-orb-devbox'}")
    runs.mkdir(parents=True, exist_ok=True)
    for r in ISAAC_RUNS:
        p = subprocess.run(["timeout", "600", "rsync", "-az", "-e", ssh, "--exclude", "server_*.log", "--exclude", "_stage",
                            "--exclude", ".claim", f"ubuntu@{ip}:jh-parity/runs/{r}", str(runs)],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        print(f"pull {r}: {'ok' if p.returncode == 0 else 'not there yet' if 'No such file' in p.stderr else p.stderr.strip()[-200:]}")


def merge(runs: Path) -> tuple[Path, Path]:
    """<runs>/isaac and <runs>/mujoco: one tree per backend (P4a/<cond>/scripted/s<seed>), hard links, newest wins."""
    out = {}
    for name, srcs in (("isaac", ISAAC_RUNS), ("mujoco", MUJOCO_RUNS)):
        dst = runs / name
        subprocess.run(["rm", "-rf", str(dst)], check=True, timeout=120)
        for r in srcs:
            src = runs / r / "P4a"
            if not src.is_dir():
                continue
            for f in src.rglob("*"):
                if f.is_file() and f.name in ("result.json", "trace.json", "spec.json", "spec.in.json"):
                    t = dst / "P4a" / f.relative_to(src)
                    t.parent.mkdir(parents=True, exist_ok=True)
                    if t.exists():
                        t.unlink()
                    os.link(f, t)
        out[name] = dst
    return out["isaac"], out["mujoco"]


def write(res: list[dict], status: dict) -> str:
    from sim.mujoco import routing
    from sim.parity import compare as C

    rd = ROOT / "sim" / "parity" / "results"
    rd.mkdir(parents=True, exist_ok=True)
    for r in res:
        (rd / f"P4a__{r['condition'].replace(':', '_')}.json").write_text(json.dumps(r, indent=1, default=float) + "\n")
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    md = [f"# Parity results: P4a, scripted teacher, MuJoCo vs Isaac ({now})", "",
          "Rule (sim/parity/GATE.md, pre-registered): PASS when n >= 20 paired valid seeds (962000-962999), paired "
          "agreement on `success_referee` >= 0.85 and |success diff| <= 0.10; n < 20 = PENDING. Strict, trajectory "
          "(max TCP distance at grasp / lift / place, bench frame) and final ball distance are reported, not gated.", "",
          C.markdown(res), "",
          "Isaac: learning.eval.batch on jh-jh-parity-1 (g7.8xlarge, RTX PRO 4500, 7 L2-off lanes). MuJoCo: "
          "sim.mujoco.batch on jh-mj CPU boxes (c7i/c7a, 16-32 lanes). Rows per seed: results/P4a__<cond>.json `detail.per_seed`.",
          "", "Episodes collected: " + json.dumps(status), "", "## Routing (stage compiler, `require_parity=True`)", "", routing.table(), ""]
    text = "\n".join(md)
    (ROOT / "sim" / "parity" / "RESULTS.md").write_text(text)
    return text


def collect(a) -> int:
    if a.pull:
        pull(a.box, a.ip or box_ip(a.box), a.runs)
    i, m = merge(a.runs)
    from sim.parity import compare as C

    res = C.compare(i, m)
    order = {c: k for k, c in enumerate(CONDITION_ORDER)}
    res.sort(key=lambda r: order.get(r["condition"], 99))
    status = {"isaac_rows": sum(1 for _ in i.rglob("result.json")), "mujoco_rows": sum(1 for _ in m.rglob("result.json"))}
    print(write(res, status))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m sim.parity", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--box", default="i-0e6e3591d8002c44c")
    c.add_argument("--ip")
    c.add_argument("--runs", type=Path, default=RUNS)
    c.add_argument("--no-pull", dest="pull", action="store_false")
    a = ap.parse_args(argv)
    if importlib.util.find_spec("numpy") is None and Path(PY).exists() and not os.environ.get("JH_PARITY_REEXEC"):
        env = {**os.environ, "JH_PARITY_REEXEC": "1", "PYTHONPATH": os.pathsep.join(
            [str(ROOT), str(LAB), str(LAB / "robots/vendor/openyam-bench"), str(LAB / "robots"), os.environ.get("PYTHONPATH", "")])}
        return subprocess.run([PY, "-m", "sim.parity", *(argv if argv is not None else sys.argv[1:])], cwd=ROOT, env=env).returncode
    if importlib.util.find_spec("openyam_bench") is None:
        sys.path[:0] = [str(LAB), str(LAB / "robots/vendor/openyam-bench"), str(LAB / "robots")]
    return collect(a)


if __name__ == "__main__":
    raise SystemExit(main())
