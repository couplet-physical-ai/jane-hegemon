"""The do-nothing reflex (ABI v1, pure Python + numpy): the arm's park pose held every tick. Loaded by the lab hook
(lab_autonomy/dyn_reflex.py) exactly as a compiled object is (`spec_from_file_location(module, so)`), for a cell whose
library exports no roll-stop reflex: the arm states, the tracker, the reset and the judge are then the same as for any
reflex, and the cell scores the do-nothing level (a valid result, never invalid)."""
from __future__ import annotations

import json

JL_DYN_ABI = 1
NAME = "hold@1"


def abi_version() -> int:
    return JL_DYN_ABI


class Reflex:
    def __init__(self, kind: str, config: str):
        cfg = json.loads(config or "{}")
        self.kind = kind
        self.q = [float(x) for x in cfg.get("q_park") or [0.0] * 6]

    def name(self) -> str:
        return NAME

    def reset(self, seed: int) -> None:
        return None

    def tick(self, obs, cmd) -> int:
        for i in range(len(cmd)):
            cmd[i] = 0.0
        for i, x in enumerate(self.q[:6]):
            cmd[i] = x
        return 0
