"""Lineage 3's night (exam `night` rule without `gpu_train`), captured byte for byte before the lineage-4 GPU-training
plumbing existed (origin/main 08d4639): README, system prompt, events, night.json fields, rehearsal files and the ship
decision of two whole fake nights under lineage 3's rule. test_gpu_train.Lineage3Unchanged re-captures them with
today's code and compares. Regenerate only for a deliberate lineage-3 change: `python -m night.tests.l3_golden --write`."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from night.tests import l2_golden as G

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "data" / "l3-golden.json"
REPO = HERE.parents[1]


def rule(lineage: int = 3) -> dict:
    return dict(json.loads((REPO / "pack" / "exams" / f"lineage-{lineage}.json").read_text())["night"])


def capture(lineage: int = 3) -> dict:
    out = {}
    for mode in ("ship", "lose"):
        got = G.fake_night(mode, rule=rule(lineage))
        got.pop("res")
        out[f"fake_night_{mode}"] = json.loads(json.dumps(got))
    # the ship path under a lineage-3-shaped rule (no repeats, floor 0, no defer gate): a night that ships
    r0 = {k: v for k, v in rule(lineage).items() if k != "defer_gate"} | {"rerun_discordant": 0, "ship_floor": 0}
    got = G.fake_night("ship", rule=r0)
    got.pop("res")
    out["fake_night_ship_floor0"] = json.loads(json.dumps(got))
    return out


if __name__ == "__main__":
    got = capture()
    if "--write" in sys.argv:
        GOLDEN.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n")
        print(f"wrote {GOLDEN}")
    else:
        print(json.dumps(got, indent=1, sort_keys=True)[:4000])
