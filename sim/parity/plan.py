"""Parity plans: the same episode specs for both backends (sim/parity/GATE.md).

    python -m sim.parity.plan --conditions nominal nudge_ball nudge_boat friction_low --seeds 962000:962020 -o plan.json

The plan is learning.eval.batch's format ({"episodes": [spec, ...]}); sim/mujoco/batch.py reads the same file.
Seeds outside the parity range 962000-962999 are refused (never held-out, never another worker's range).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

PARITY = (962000, 962999)


def check_seed(seed: int) -> int:
    seed = int(seed)
    if not PARITY[0] <= seed <= PARITY[1]:
        raise SystemExit(f"seed {seed} is outside the parity range {PARITY[0]}-{PARITY[1]} (refused)")
    return seed


def episodes(conditions: list[str], seeds: list[int], params_fn=None) -> list[dict]:
    """params_fn(seed) -> randomize.sample("T1", seed, 1); None = let each backend sample it (the same pure function)."""
    out = []
    for c in conditions:
        for s in seeds:
            s = check_seed(s)
            ep = {"task": "P4a", "policy": "scripted", "seed": s, "holdout_index": None, "chaos": None if c == "nominal" else {"name": c, "params": None},
                  "video": False, "suite": "parity", "round": "parity"}
            ep["params"] = params_fn(s) if params_fn else None
            out.append(ep)
    return out


def parse_seeds(spec: str) -> list[int]:
    if ":" in spec:
        a, b = spec.split(":")
        return list(range(int(a), int(b)))
    return [int(x) for x in spec.split(",")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--conditions", nargs="+", required=True)
    ap.add_argument("--seeds", required=True, help="a:b (half-open) or a,b,c")
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args(argv)
    from learning.data import randomize as RZ  # the lab tree on PYTHONPATH (both backends use the same draws)

    eps = episodes(a.conditions, parse_seeds(a.seeds), params_fn=lambda s: RZ.sample("T1", s, 1))
    Path(a.out).write_text(json.dumps({"episodes": eps, "gate": "sim/parity/GATE.md"}, indent=1, default=float))
    print(f"{len(eps)} episodes -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
