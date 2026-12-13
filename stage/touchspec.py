"""stage.touchspec: the wrist force reading and force moves on Era-2 cells (exam key `era`, D99; floor/touch.py,
docs/concepts/touch.md).

    specs = apply(exam, specs)          # stage/round.py exam_hooks, last (after the look skill)

`era` absent or < 2 (lineages 1-8): the specs untouched (the same list). `era >= 2`: every cell with a floor block gets
the extra hook floor.touch:make_hook after its own hooks (it adds `sup.touch` and the wrist sensor keys; the floor hook
itself is not swapped). The lab tree the cell runs must have robots/lab_autonomy/wrist_sense.py (the exam's
`lab_commit` = physical-ai-lab eb78b70 or later); an older one just has no reading (floor/touch.py fails open).

The wrist sensor's faults: an era-2 exam carries `sense_touch` = {profile: table} (scripts/era2.py compiles
stage/variants/touch.toml into it; floor/touchfaults.py implements the keys). A cell whose floor profile has a table
with any fault on gets it as `touch: {"faults": table}`; reg (all off) and an exam without the key get nothing, so
their specs are the same as before. Stdlib only.

The force record (exam key `touch_record: true`, lineage 12+, the force bet's part 1): every cell with a floor block
gets `touch: {"record": true}` (floor/touch.py: every force move's physics block, the per-step wrist push lines and
the moves' lines in the shift log, the latest move in Jane's realtime sensors). Without the key: nothing added.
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
        if "floor" not in s:
            out.append(s)
            continue
        tf = faults_for(exam, (s.get("floor") or {}).get("profile"))
        if TOUCH_HOOK not in hooks:
            s = {**s, "hooks": hooks + [TOUCH_HOOK]}
        if tf is not None:
            s = {**s, "touch": {**(s.get("touch") or {}), "faults": tf}}
        if record(exam):
            s = {**s, "touch": {**(s.get("touch") or {}), "record": True}}
        out.append(s)
    return out


def record(exam: dict) -> bool:
    """The exam's `touch_record` (lineage 12+): true only when the key is exactly true."""
    return (exam or {}).get("touch_record") is True


def faults_for(exam: dict, profile) -> dict | None:
    """The exam's wrist-fault table for a profile, or None when absent or all off (reg)."""
    from floor import touchfaults  # noqa: PLC0415 - stdlib (+ floor/faults.py)

    tf = ((exam or {}).get("sense_touch") or {}).get(str(profile or ""))
    return touchfaults.compile_profile(tf) if touchfaults.is_on(tf) else None
