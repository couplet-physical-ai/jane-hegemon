"""Lineage 3's night (exam `night` rule without `gpu_train`), captured byte for byte before the lineage-4 GPU-training
plumbing existed (origin/main 08d4639): README, system prompt, events, night.json fields, rehearsal files and the ship
decision of two whole fake nights under lineage 3's rule. test_gpu_train.Lineage3Unchanged re-captures them with
today's code and compares. Regenerate only for a deliberate lineage-3 change: `python -m night.tests.l3_golden --write`.
Regenerated for D93 (Nov 22): the README / system prompt gained the "Handing on" sum-per-shift lines; nothing else.
Regenerated for D94 (Nov 22): the README / system prompt gained the "Stop a job ... by its pid" line; nothing else."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from night.tests import l2_golden as G

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "data" / "l3-golden.json"
REPO = HERE.parents[1]


def rule(lineage: int = 3) -> dict:
    """The lineage's night rule without its D53 key (lineage 4 pre-registers night.gpu_train; the golden is the
    no-key path, which every lineage without the key runs)."""
    r = dict(json.loads((REPO / "pack" / "exams" / f"lineage-{lineage}.json").read_text())["night"])
    r.pop("gpu_train", None)
    r.pop("vlm_refresh", None)   # D67 rides on gpu_train (lineage 4 carries it since Nov 19)
    r.pop("frames_extra", None)   # D68 likewise (the stations/ folder needs the set on disk)
    r.pop("library", None)   # D56: lineage 4's Rust nights (Nov 19); the golden is the Python night
    return r


def _norm(x):
    """Also drop `left_s` (seconds left before the deadline when repeats were skipped: wall-clock, never code)."""
    if isinstance(x, dict):
        return {k: _norm(v) for k, v in x.items() if k != "left_s"}
    if isinstance(x, list):
        return [_norm(v) for v in x]
    return x


def capture(lineage: int = 3) -> dict:
    out = {}
    for mode in ("ship", "lose"):
        got = G.fake_night(mode, rule=rule(lineage))
        got.pop("res")
        out[f"fake_night_{mode}"] = _norm(json.loads(json.dumps(got)))
    # the ship path under a lineage-3-shaped rule (no repeats, floor 0, no defer gate): a night that ships
    r0 = {k: v for k, v in rule(lineage).items() if k != "defer_gate"} | {"rerun_discordant": 0, "ship_floor": 0}
    got = G.fake_night("ship", rule=r0)
    got.pop("res")
    out["fake_night_ship_floor0"] = _norm(json.loads(json.dumps(got)))
    return out


if __name__ == "__main__":
    got = capture()
    if "--write" in sys.argv:
        GOLDEN.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n")
        print(f"wrote {GOLDEN}")
    else:
        print(json.dumps(got, indent=1, sort_keys=True)[:4000])
