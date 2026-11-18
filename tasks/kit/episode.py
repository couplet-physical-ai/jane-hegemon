"""One kit episode: register the bundle's first-time tasks with learning.eval, then learning.eval.episode unchanged.

    python -m tasks.kit.episode --spec spec.json        (tasks.kit.batch runs this instead of learning.eval.episode)
"""
from __future__ import annotations

import sys


def main(argv=None) -> int:
    from .register import register

    register()
    from learning.eval import episode as E

    return E.main(argv)


if __name__ == "__main__":
    sys.exit(main())
