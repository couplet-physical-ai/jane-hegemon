"""Lineage 12+ (exam `blowup_check`, stage/blowupcheck.py criteria 4, 5, 7, 12, 13): the 10 Hz prop watch for the
cells the kit's own watch (tasks/kit/register.py `_watch`, params.kit.watch) cannot reach: the lab's own tasks (P4a,
and any lab-stage phase P1-P7), whose GT monitor is the lab's (learning/eval/tasks.py BallToBoxGT / RoutineGT) and
whose 10 Hz trace entry carries only the task object `p` and the stations `st`, no PhysX speed (`wv`), so criterion 7
could never fire there and criterion 13 read the ball alone (jh-l12-propwatch, l12-world/propwatch.md).

    "hooks": [..., "tasks.kit.propwatch:make_hook"]   (stage/round.py exam_hooks: only under blowup_check, only on a
                                                        cell without params.kit that has a floor block)

On start it wraps the episode's GT sampler (learning/eval/episode.py Ctx.sample_gt, called every 3rd 30 Hz executor
frame = 10 Hz): after the lab's own entry is appended, that entry gains `w` = {prop: stage-frame position, m, 4 dp}
and `wv` = {prop: PhysX linear speed, m/s, 4 dp} for every prop of the scene (one world.list per sample), the same
keys, frame and rounding as the kit's watch. Read-only: the simulator's state, written to trace.json at the end;
nothing the routine, a policy or the supervisor reads; no command, no step, no write to the sim. A kit cell (its
routine object carries the kit watch) and an entry that already has `w` are left as they are. Fail open: a failed
read is recorded as missing (None), never invented; a context without the sampler is left untouched.
"""
from __future__ import annotations

KEY = "w"


def make_hook(spec: dict):
    return PropWatch(spec)


def read(bench, S_W, last: list | None = None) -> tuple[dict, dict]:
    """({prop: stage-frame xyz}, {prop: |linear velocity|}) for every prop the world lists now (tasks/kit/register.py
    `_watch`'s format). A failed list is recorded as missing (None) for the props of the last good read (`last`)."""
    import numpy as np   # noqa: PLC0415 - the lab env's numpy (the hook module itself imports with the stdlib only)

    try:
        props = list(bench.world.list())
    except Exception:  # noqa: BLE001 - a failed read is recorded as missing, never invented
        return dict.fromkeys(last or ()), dict.fromkeys(last or ())
    w, wv = {}, {}
    for p in props:
        n = getattr(p, "name", None)
        if not isinstance(n, str):
            continue
        try:
            x = np.asarray(p.pose.position, float)
            w[n] = [round(float(v), 4) for v in (S_W @ np.array([*x, 1.0]))[:3]]
        except Exception:  # noqa: BLE001
            w[n] = None
        try:
            lv = np.asarray(getattr(p, "linear_velocity", (np.nan,) * 3), float)
            wv[n] = round(float(np.linalg.norm(lv)), 4)
        except Exception:  # noqa: BLE001
            wv[n] = None
    return w, wv


def stage_from_world(ctx, bench):
    """The 4x4 world -> stage (lab) frame of the episode: the GT monitor's own S_W when it has one, else the bench's."""
    import numpy as np   # noqa: PLC0415

    m = getattr(getattr(ctx, "gt", None), "S_W", None)
    if m is not None:
        return np.asarray(m, float)
    try:
        from openyam_bench.geometry import Pose   # noqa: PLC0415

        return np.asarray(Pose.from_list(bench.description.stage_from_world).matrix, float)
    except Exception:  # noqa: BLE001 - offline fakes
        return np.eye(4)


class PropWatch:
    name = "propwatch"

    def __init__(self, spec: dict):
        self.spec = spec
        self.samples = 0
        self.names: list = []

    def on_start(self, ctx, bench, stask) -> None:
        if getattr(stask, "_kit_watch", None) or getattr(ctx, "_jh_propwatch", False):
            return   # a kit cell: its own watch (tasks/kit/register.py) already writes w / wv
        orig = getattr(ctx, "sample_gt", None)
        trace = getattr(ctx, "trace", None)
        if not callable(orig) or not isinstance(trace, list):
            return
        S_W = stage_from_world(ctx, bench)

        def sample_gt(t):
            n = len(ctx.trace)
            orig(t)
            if len(ctx.trace) > n and isinstance(ctx.trace[-1], dict) and KEY not in ctx.trace[-1]:
                w, wv = read(bench, S_W, self.names)
                ctx.trace[-1]["w"], ctx.trace[-1]["wv"] = w, wv
                self.names = sorted(w) or self.names
                self.samples += 1

        ctx.sample_gt = sample_gt
        ctx._jh_propwatch = True
