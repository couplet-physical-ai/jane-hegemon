"""stage.touchspec: the wrist force reading and force moves on Era-2 cells (exam key `era`, D99; floor/touch.py,
docs/concepts/touch.md).

    specs = apply(exam, specs)          # stage/round.py exam_hooks, last (after the look skill)

`era` absent or < 2 (lineages 1-8): the specs untouched (the same list). `era >= 2`: every cell with a floor block gets
the extra hook floor.touch:make_hook after its own hooks (it adds `sup.touch` and the wrist sensor keys; the floor hook
itself is not swapped). The lab tree the cell runs must have robots/lab_autonomy/wrist_sense.py (the exam's
`lab_commit` = physical-ai-lab eb78b70 or later); an older one just has no reading (floor/touch.py fails open).
Stdlib only.
"""
from __future__ import annotations

TOUCH_HOOK = "floor.touch:make_hook"


def era(exam: dict) -> int:
    try:
        return int(exam.get("era") or 1)
    except (TypeError, ValueError):
        return 1


def apply(exam: dict, specs: list[dict]) -> list[dict]:
    if era(exam) < 2:
        return specs
    out = []
    for s in specs:
        hooks = list(s.get("hooks") or [])
        if "floor" not in s or TOUCH_HOOK in hooks:
            out.append(s)
            continue
        out.append({**s, "hooks": hooks + [TOUCH_HOOK]})
    return out
