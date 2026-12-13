"""floor.liberrors: the library's own error counter on every shift's record (lineage 4+, exam `night.library`, D56).

    "hooks": ["floor.liberrors:make_hook"]      (stage/round.py exam_hooks swaps it in when the exam has night.library)

A compiled library (jane-lib's jl-py) counts the errors it absorbs instead of raising them into the robot's routine:
a checker that failed or gave a non-finite number, a panic caught at the boundary, a bridge or decode error, each a
typed kind, and `take_errors() -> {kind: n}` returns the counts since the previous call and resets them. Overseer
ruling (Nov 18): library errors are counted, never hidden.

This is RepeatFloorSupervisor (floor.escalation, lineage 3's hook, every behaviour unchanged) plus: after_policy adds
`l1_errors: {kind: n}` and `l1_errors_total` to hook_results["crystal"] when the library has `take_errors`. A library
without it (the Python r1 and its descendants) gets no field: the record is RepeatFloorSupervisor's exactly. A
take_errors that raises or answers out of shape is itself counted, as kind `take_errors_failed`, never dropped. The
counter is not drained at the start: errors while the library loads (make(), in the supervisor's constructor) belong
to this shift.

stage.lanes.build_row carries the two fields onto the row; the night's rehearsal table, night.json, Jane's shift logs
(order.json, index.md) and the drafter's dossier show them. A separate module, not an edit of floor/escalation.py:
that file is frozen into the lineage-3 and lineage-4 exam digests (D32), and this one is frozen only with the key.
"""
from __future__ import annotations

import logging
import re

from . import escalation as E

log = logging.getLogger("jane.floor")

KIND_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
FAILED = "take_errors_failed"


def take_errors(lib) -> dict[str, int] | None:
    """{kind: n} from lib.take_errors() (kinds with n > 0, sorted), or None when the library has no such method. An
    error or an answer out of shape -> {"take_errors_failed": 1} (plus the well-formed kinds)."""
    fn = getattr(lib, "take_errors", None)
    if not callable(fn):
        return None
    try:
        got = fn()
    except Exception as e:  # noqa: BLE001 - counted, never raised into the shift's record
        log.warning("library take_errors failed: %r", e)
        return {FAILED: 1}
    if not isinstance(got, dict):
        return {FAILED: 1}
    out: dict[str, int] = {}
    bad = 0
    for k, v in got.items():
        if isinstance(k, str) and KIND_RE.match(k) and isinstance(v, int) and not isinstance(v, bool) and v >= 0:
            if v:
                out[k] = out.get(k, 0) + v
        else:
            bad += 1
    if bad:
        out[FAILED] = out.get(FAILED, 0) + 1
    return dict(sorted(out.items()))


class LibErrorsFloorSupervisor(E.RepeatFloorSupervisor):
    def after_policy(self, ctx, ex, stask) -> dict:
        out = super().after_policy(ctx, ex, stask)
        errs = take_errors(getattr(self, "lib", None))
        if errs is not None:
            out["l1_errors"] = errs
            out["l1_errors_total"] = int(sum(errs.values()))
        return out


def make_hook(spec: dict):
    return LibErrorsFloorSupervisor(spec)
