"""The lane's batch for plans with first-time cells: learning.eval.batch unchanged, with the bundle's tasks registered
(tasks.kit.register) and each episode run by `python -m tasks.kit.episode` (which registers them in its own process).

    python -m tasks.kit.batch --plan plan.json --out DIR --lanes 1 --port0 8790 [--episode-timeout S]

stage/lanes.py launches this module instead of learning.eval.batch when a lane's specs carry
`"batch_module": "tasks.kit.batch"` (tasks.kit.base_episode sets it). Every other episode in the plan (P4a) runs
exactly as under learning.eval.batch: registration only adds tasks, and the episode module only registers first.
"""
from __future__ import annotations

import subprocess
import sys

EPISODE = "learning.eval.episode"
KIT_EPISODE = "tasks.kit.episode"


class _Subprocess:
    """learning.eval.batch's `subprocess`, with the episode module swapped in run()'s argv; everything else passes."""

    def __getattr__(self, k):
        return getattr(subprocess, k)

    @staticmethod
    def run(argv, *a, **k):
        if isinstance(argv, (list, tuple)):
            argv = [KIT_EPISODE if x == EPISODE else x for x in argv]
        return subprocess.run(argv, *a, **k)


def main(argv=None) -> int:
    from .register import register

    register()
    from learning.eval import batch as B

    B.subprocess = _Subprocess()
    return B.main(argv)


if __name__ == "__main__":
    sys.exit(main())
