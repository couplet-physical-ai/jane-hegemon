"""The sibling workspace (scripts/setup-workspace.sh, docs/quickstart-demo.md): one directory holding this repo and its
two siblings side by side.

    <ws>/jane-hegemon   this repo
    <ws>/hegemon        the hegemon core (pack/pack.ts imports ../../hegemon/core)
    <ws>/jane-sim-lab   the lab tree the episodes run (robots/vendor/openyam-bench as its submodule)

Defaults only: HEGEMON_CORE and JH_LAB_DIR in the environment always win, and without a sibling every caller keeps its
earlier default (~/src/hegemon/core/cli.ts; /data/jane-hegemon/lab/<commit>). Stdlib only.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WS = REPO.parent


def core_cli() -> Path:
    """HEGEMON_CORE, else <ws>/hegemon/core/cli.ts when it exists, else ~/src/hegemon/core/cli.ts."""
    if os.environ.get("HEGEMON_CORE"):
        return Path(os.environ["HEGEMON_CORE"])
    sib = WS / "hegemon" / "core" / "cli.ts"
    return sib if sib.is_file() else Path.home() / "src" / "hegemon" / "core" / "cli.ts"


def sibling_lab() -> Path | None:
    """<ws>/jane-sim-lab when it holds a lab tree (learning/eval/episode.py), else None."""
    sib = WS / "jane-sim-lab"
    return sib if (sib / "learning" / "eval" / "episode.py").is_file() else None
