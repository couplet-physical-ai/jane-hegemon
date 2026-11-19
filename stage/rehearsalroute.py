"""The night's rehearsal backend (lineage 4+, exam key `night.rehearsal_backend`; worker mj-sense, Nov 19).

Off unless the lineage's exam file carries the key. Without it every lineage is exactly as before: a rehearsal arm's
cells follow the exam's `routing` key (D33) like every other L2-off arm.

    "night": {..., "rehearsal_backend": "isaac"}

- `"isaac"`: every cell of a night's rehearsal (first pass, D34 repeats, the shared baseline) runs on Isaac, whatever
  D33's routing says. Dev, guard and held-out keep the exam's `routing`. Why: on MuJoCo the new and the current library
  almost always tie (no camera frames, so the library's frame checks abstain; MuJoCo is deterministic), so a routed
  order mostly drops out of the night's wins - losses (docs/findings/2026-11-19-mujoco-rehearsal-parity.md: 5 wins or
  losses in 1,081 moved orders against 34 / 93 on Isaac; docs/findings/2026-11-19-mujoco-routed-sensitivity.md).

The value is a function of the exam only (never of the library, the candidate, the seed or a result), so both arms of
a rehearsal, its repeats and the shared baseline always run on the same backend. With the key, pack.ts freezes this file
into the exam digest (frozenFiles), as stage/routing.py is frozen with `routing`.

Taking every L2-off cell off MuJoCo (rehearsals, dev, guard, held-out) needs no key: delete the exam's `routing` key and
every cell runs on Isaac by the lineage 1-2 path (stage/routing.py `check(None)`).
"""
from __future__ import annotations

KEY = "rehearsal_backend"
VALUES = ("isaac",)
PHASE = "rehearse"


def check(night: dict | None) -> str | None:
    """The exam's `night.rehearsal_backend`, validated (None = absent: rehearsals follow `routing`)."""
    if not night or KEY not in night:
        return None
    v = night[KEY]
    if v not in VALUES:
        raise ValueError(f"night.{KEY} {v!r}: want one of {list(VALUES)} (absent: rehearsals follow the exam's routing)")
    return v


def routing_for(exam: dict, phase: str) -> dict | None:
    """The `routing` key a job of `phase` runs under: the exam's own, except a rehearsal under
    `night.rehearsal_backend: "isaac"` (None: every cell on Isaac)."""
    r = exam.get("routing")
    if r and phase == PHASE and check(exam.get("night")) == "isaac":
        return None
    return r
