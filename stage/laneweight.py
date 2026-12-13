"""Era 2 (D99 build stream E): lane weights per task family, the particle-lane cap and the particle shader warm.

Particle and deformable episodes (families 2 pouring-scooping and 4 soft-deformable) are compute-bound on the GPU:
one liquid server holds ~4.7 GB and keeps a g7.8xlarge's GPU ~80 % busy (docs/concepts/era2-particles-deformables.md).
So such a lane takes WEIGHT slots of its box's lane capacity (`lanes_fit`), and a box runs at most PARTICLE_CAP of them.

Everything here is keyed on the exam's `era: 2` (stage/families.py): for an Era-1 exam (lineage 8) every cell weighs 1,
there is no cap and no warm, so stage/lanes.py dispatches, reserves and writes lane scripts exactly as before.

Exam keys (optional; the defaults below otherwise):

    "era2": {"lane_weight": {"2": 2, "4": 2},     # slots per lane, by family (absent family = 1)
             "particle_lanes_max": 3}              # lanes of weight > 1 per box

A cell's family: stage/families.family_of(scenario, exam). A sealed held-out token has no family before the release:
it weighs the largest weight of the exam's families (the conservative side).

Warm: the first particle lane on a box first runs the lab's robots/tools/particle_warm.py once per lab commit (flock;
stamp ~/jh/warm/particles-<commit>.ok): a fresh box's first particle boot compiled new MDL for ~4.5 min.
"""
from __future__ import annotations

from . import families as FAM

DEFAULT_WEIGHT = {2: 2, 4: 2}
PARTICLE_CAP = 3
WARM_TIMEOUT_S = 1800


def weights(exam: dict | None) -> dict[int, int]:
    """{family: slots} for an era-2 exam; {} for Era 1 (every cell weighs 1)."""
    if not FAM.era2(exam):
        return {}
    w = ((exam.get("era2") or {}).get("lane_weight"))
    if w is None:
        return dict(DEFAULT_WEIGHT)
    return {FAM.check_family(int(f), "era2.lane_weight key"): max(1, int(v)) for f, v in w.items()}


def particle_cap(exam: dict | None) -> int | None:
    """Max lanes of weight > 1 per box (None = no cap: Era 1)."""
    if not FAM.era2(exam):
        return None
    return int((exam.get("era2") or {}).get("particle_lanes_max", PARTICLE_CAP))


LANE_EXAM_KEYS = ("era", "families", "era2", "task_family", "graduated", "first_time")


def job_keys(exam: dict | None) -> dict:
    """era2-l11-gate-fix (review item 1 note): stage/lanes.py JobRun._weights has always read stage/exam.py's
    pack/exam.json (lineage 1's), so no lineage ever got lane weights. From lineage 11 the lane job carries the part of
    its OWN exam the weights need (`lane_exam`), only when that exam sets `era2.lane_weight` explicitly (the freeze's
    choice: e.g. {"2": 2, "4": 2} = DEFAULT_WEIGHT); otherwise {} and the job, and so every scheduler decision, is exactly
    as before (keyless: pack/exam.json, no weights). Lineage 10 (families 0 1 3 5 7, no 2 or 4) would get weight 1 for
    every cell even with the key, so its decisions could not change either way."""
    if not isinstance(exam, dict) or (exam.get("era2") or {}).get("lane_weight") is None:
        return {}
    return {"lane_exam": {k: exam[k] for k in LANE_EXAM_KEYS if k in exam}}


def scenario_of(spec: dict) -> str | None:
    return (spec.get("jh") or {}).get("scenario") or (spec.get("floor") or {}).get("scenario")


def cell_weight(spec: dict, exam: dict | None, released: dict | None = None) -> int:
    w = weights(exam)
    if not w:
        return 1
    fam = FAM.family_of(str(scenario_of(spec)), exam, released)
    if fam is None:   # a sealed token: the heaviest family of the exam
        return max([w.get(f, 1) for f in FAM.families(exam)] or [1])
    return int(w.get(fam, 1))


def warm_lines(commit: str) -> str:
    """lane.sh lines (a lane of weight > 1 only): warm the box's shader cache for particle scenes once per lab commit,
    one warmer at a time (flock). A failure is logged, never fatal: the episode then pays the compile itself."""
    stamp = f"$HOME/jh/warm/particles-{commit}"
    return (f"mkdir -p $HOME/jh/warm; if [ -f robots/tools/particle_warm.py ] && [ ! -f {stamp}.ok ]; then "
            f"( flock -w {WARM_TIMEOUT_S} 9 || exit 0; [ -f {stamp}.ok ] && exit 0; "
            f"timeout {WARM_TIMEOUT_S} python -u robots/tools/particle_warm.py --out {stamp} --port 8799 "
            f"&& touch {stamp}.ok ) 9> $HOME/jh/warm/particles.lock >> \"$L/warm.log\" 2>&1 "
            f"|| echo \"warm: failed (rc $?)\" >> \"$L/warm.log\"; fi\n")
