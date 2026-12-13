"""A small multi-scene set for tests elsewhere (vlm/, night/): two real dropped tasks of two rooms, fake frames."""
from __future__ import annotations

import json
from pathlib import Path

from data import multiscene as MS
from data.multiscene import build as MB

from .test_multiscene import L4, write_episode

TASKS = ("T401", "T406")      # dropped today: a workshop and a lab bench


def make_set(tmp: Path, frames: int = 6) -> tuple[Path, str]:
    """-> (set dir under tmp/sets, manifest sha256). Uses the repo's tasks/ (both must be "dropped")."""
    raw = Path(tmp) / "raw"
    specs = []
    for t in TASKS:
        for off in (0, 1):
            specs.append(write_episode(raw, t, "nominal", MS.kit_seed(t, 0, "reg", off), frames))
    (raw / "plan-b0.json").write_text(json.dumps({"episodes": specs}))
    res = MB.build([raw], Path(tmp) / "sets", L4, embed=False)
    return Path(res["set"]), res["manifest_sha256"]
