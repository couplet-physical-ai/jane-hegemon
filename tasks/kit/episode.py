"""One kit episode: register the bundle's first-time tasks with learning.eval, then learning.eval.episode unchanged.

    python -m tasks.kit.episode --spec spec.json        (tasks.kit.batch runs this instead of learning.eval.episode)

A spec whose crystal block says `view: "narrow"` (exam key `library_view`, D108 rule 3) registers only its own task,
the narrow way (tasks.kit.register module doc); any other spec registers every task of the bundle, as before.
"""
from __future__ import annotations

import json
import sys


def _narrow_task(argv) -> tuple[bool, str | None]:
    """(narrow?, the spec's task) from `--spec FILE` in argv; (False, None) when there is none or it does not read."""
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        path = args[args.index("--spec") + 1]
        with open(path) as f:
            spec = json.load(f)
    except (ValueError, IndexError, OSError):
        return False, None
    c = spec.get("crystal") if isinstance(spec, dict) else None
    if not (isinstance(c, dict) and c.get("view") == "narrow"):
        return False, None
    return True, str(spec.get("task") or "")


def main(argv=None) -> int:
    from .register import register

    narrow, task = _narrow_task(argv)
    if narrow:
        register(only=[task] if task else [], narrow=True)
    else:
        register()
    from learning.eval import episode as E

    return E.main(argv)


if __name__ == "__main__":
    sys.exit(main())
