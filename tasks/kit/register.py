"""Box-side runtime registration of the first-time tasks with physical-ai-lab's learning.eval (no edit to the lab tree).

    from tasks.kit import register; register.register()     # every tasks/T3xx package of this bundle

Called by `python -m tasks.kit.batch` (the lane's batch, from the spec's `batch_module`) and `python -m tasks.kit.episode`
(each episode's process), before learning.eval looks a task up. What it adds, all in process:

- learning.eval.tasks.TASKS[<TID>] = KitTask, a TaskSpec of gt_kind "routine" built from task.json: the routine is the
  task's own `routine` (tasks/<TID>/routine.py, on lab_autonomy's Transfer primitives), the ground truth its `gt`
  (tasks/<TID>/gt.py, simulator state only) through RoutineGT/judge exactly as the T2/T3 tasks; `server_spec` writes the
  episode's Isaac stage (tasks.kit.stage) and `apply_params` records the layout as set up.
- learning.eval.tasks.gt_checks: a kit task's checks come from its own score (gt["checks"]); every other task unchanged.
- lab_autonomy.phase.station_cams("ft:<TID>"): the referee's hero camera from task.json `hero`.
- a multi-goal task (gt_cfg `goals`, tasks.kit.multistep, D99 family 9): its GT monitor also samples the goals' objects'
  poses and joints over the episode (the event trace its ordered goals are scored on); every other task unchanged.
- a task with not_lifted checks (tasks.kit.gt): its GT monitor also follows those objects' highest stage z over the
  episode (RoutineGT's 10 Hz sample) and hands it to the score; every other task gets RoutineGT unchanged.
- the Jev supervisor (learning.vla.jev.supervisor; floor's FloorSupervisor is a subclass): a kit task is a retry task
  (decision points after a failed attempt), its withholding is the routine's own `withhold` (the mainline: the
  routine's challenge handling withheld), and the decision taken (RETRY_STAGE / REGRASP / REPLAN_TO_OBSERVED / ...) is
  handed to the routine for its next attempt (`on_decision`). The supervisor's P4a-only behaviour is unchanged.
Idempotent; nothing changes for P4a or any other registered task.

The narrow registration (D108 rule 3; `register(only=[<the cell's task>], narrow=True)`, from tasks.kit.episode when
the spec says `crystal.view == "narrow"`, exam key `library_view`): the episode process holds the cell's own task only
(TASKS, gt_checks, station cams, the supervisor's kit names, the floor texts), and no list of task ids anywhere:
S.DEFAULTS["retry_tasks"] is left as the lab has it; each supervisor's own cfg gets the lab's list + KIT_KIND, whose
membership test answers for a registered kit task by its kind; S.TASK_TEXT becomes a table whose keys are the lab's
procedures and KIT_KIND (a lookup or store by the cell's id goes to KIT_KIND, so the frozen floor and supervisor code
that looks the order up by id finds the cell's order, and the library's `TASK_TEXT.get(sup.task)` with the kind token
finds the same). Without `narrow` everything is as above.
"""
from __future__ import annotations

import importlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from . import ROOT, load, task_dirs
from .stage import write_stage

_DONE: dict = {}
KIT_KIND = "kit"          # floor/view.py KIT: the kind token of every kit task in the library's view
_NARROW: dict = {"names": set()}


class _KindList(list):
    """retry_tasks under the narrow registration: the lab's procedures + KIT_KIND; a registered kit task is in it when
    its kind is (no task id is ever stored in it)."""

    def __contains__(self, x) -> bool:
        return list.__contains__(self, KIT_KIND if x in _NARROW["names"] else x)


class _Orders(dict):
    """S.TASK_TEXT under the narrow registration: keyed by the lab's procedures and KIT_KIND; a registered kit task's
    id reads and writes the KIT_KIND entry."""

    @staticmethod
    def _k(k):
        return KIT_KIND if k in _NARROW["names"] else k

    def __getitem__(self, k):
        return dict.__getitem__(self, self._k(k))

    def __setitem__(self, k, v):
        dict.__setitem__(self, self._k(k), v)

    def __contains__(self, k) -> bool:
        return dict.__contains__(self, self._k(k))

    def __delitem__(self, k):
        dict.__delitem__(self, self._k(k))

    def get(self, k, default=None):
        return dict.get(self, self._k(k), default)

    def setdefault(self, k, default=None):
        return dict.setdefault(self, self._k(k), default)

    def pop(self, k, *default):
        return dict.pop(self, self._k(k), *default)


def _narrow_supervisor(names: set) -> None:
    """The narrow registration's supervisor side (see the module doc). Idempotent."""
    try:
        from learning.vla.jev import supervisor as S
    except Exception:  # noqa: BLE001 - not in the lab env
        return
    _NARROW["names"] |= set(names)
    if not isinstance(S.TASK_TEXT, _Orders):
        S.TASK_TEXT = _Orders(S.TASK_TEXT)
    J = S.JevSupervisor
    if getattr(J, "_kind_retry", False):
        return
    orig_init = J.__init__

    def __init__(self, spec, *a, **k):
        orig_init(self, spec, *a, **k)
        rt = self.cfg.get("retry_tasks")
        if isinstance(rt, list) and not isinstance(rt, _KindList):
            self.cfg["retry_tasks"] = _KindList([*rt, *([] if KIT_KIND in rt else [KIT_KIND])])

    J.__init__, J._kind_retry = __init__, True


def _roots() -> list[Path]:
    extra = [Path(p) for p in os.environ.get("JH_TASKS_DIRS", "").split(":") if p]
    return [ROOT, *extra]


def _import(ref: str):
    mod, _, attr = ref.partition(":")
    return getattr(importlib.import_module(mod), attr)


def make_spec_class():
    from learning.eval import tasks as T

    @dataclass
    class KitTask(T.TaskSpec):
        task_dir: str = ""
        meta: dict = field(default_factory=dict)

        def scripted_task(self, bench, cfg, stage: str | None = None, seed: int = 0):
            cls = _import(self.meta["routine"])
            return cls(bench, self.meta, stage_path=T.REPO / (stage or self.stage), seed=int(seed), task_dir=Path(self.task_dir))

        def gt_monitor(self, bench, cfg, stask=None, policy: str = "scripted"):
            mon = super().gt_monitor(bench, cfg, stask, policy)
            from .gt import tracked   # noqa: PLC0415
            from .multistep import monitor_class, traced   # noqa: PLC0415 - D99 family 9 (gt_cfg goals only)

            if stask is not None and isinstance((self.meta.get("gt_cfg") or {}).get("chain"), dict):   # L13 only
                from .chainjudge import judged, monitor_class as chain_monitor   # noqa: PLC0415 - the chain judge
                if judged(self.meta):
                    return _watch(chain_monitor(T)(self, bench, stask, policy, self.meta), bench, stask)
            if traced(self.meta) and stask is not None:
                return _watch(monitor_class(T)(self, bench, stask, policy, self.meta), bench, stask)
            names = tracked(self.meta)
            if not names or stask is None:
                return _watch(mon, bench, stask)
            return _watch(_track_class(T)(self, bench, stask, policy, names), bench, stask)

        def default_setup(self, bench, task, rng) -> dict:
            raise ValueError(f"{self.name}: kit episodes always carry params (tasks.kit.base_episode)")

        def server_spec(self, params: dict, out_dir: str, overrides=None) -> dict:
            kit = params["kit"]
            from .dressing import ensure   # noqa: PLC0415 - a task with local dressing: its models on this box first
            ensure(Path(self.task_dir))
            p = write_stage(self.meta, Path(self.task_dir), kit, Path(out_dir), T.REPO)
            return {"stage": str(p.resolve()), "env": {}}

        def apply_params(self, bench, stask, params: dict) -> dict:
            """The layout is authored in the episode's stage (server_spec): record it as set up, and the props' offsets
            from it (setup_drift_mm; judge's setup_ok wants every one < 2 mm)."""
            import numpy as np
            from openyam_bench.geometry import Pose

            kit = params["kit"]
            S_W = Pose.from_list(bench.description.stage_from_world).matrix
            drift = {}
            for name, it in (kit["layout"].get("items") or {}).items():
                if it.get("absent"):
                    continue
                try:
                    p = np.asarray(bench.world[name].pose.position, float)
                    lab = (S_W @ np.array([*p, 1.0]))[:3]
                    drift[name] = round(float(1e3 * np.linalg.norm(lab - np.asarray(it["at"], float))), 2)
                except Exception:  # noqa: BLE001 - recorded as missing (setup_ok ignores None)
                    drift[name] = None
            if hasattr(stask, "setup"):
                stask.setup(kit)
            if kit.get("watch"):   # lineage 12+ (exam blowup_check): the GT monitor's 10 Hz sample also records every
                stask._kit_watch = sorted(n for n, it in (kit["layout"].get("items") or {}).items()   # prop (_watch)
                                          if not it.get("absent"))
            return {"setup": f"tasks.kit {kit['tid']} {kit['condition']}", "condition": kit["condition"], "profile": kit["profile"],
                    "layout": kit["layout"], "setup_drift_mm": drift}

    return KitTask


def _watch(mon, bench, stask):
    """Lineage 12+ (exam `blowup_check`, params.kit.watch; stage/blowupcheck.py): the GT monitor's 10 Hz trace entry
    also carries `w` = {prop: stage-frame position} and `wv` = {prop: PhysX linear speed, m/s} for every prop of the
    layout (one world.list per sample), so the runner can see a prop thrown (> 5 m/s, also one that lands back on the
    table), off the table or non-finite. Read-only (the simulator's state; nothing the routine or a policy reads:
    trace.json is written at the end). Without the key the monitor is returned untouched."""
    names = getattr(stask, "_kit_watch", None) if stask is not None else None
    if not names or mon is None or not hasattr(mon, "sample"):
        return mon
    import numpy as np   # noqa: PLC0415

    orig = mon.sample
    S_W = getattr(mon, "S_W", np.eye(4))

    def sample(t: float, station_objects=()):
        e = orig(t, station_objects)
        try:
            live = {p.name: p for p in bench.world.list()}
        except Exception:  # noqa: BLE001 - a failed read is recorded as missing, never invented
            live = {}
        w, wv = {}, {}
        for n in names:
            p = live.get(n)
            if p is None:
                w[n] = wv[n] = None
                continue
            x = np.asarray(p.pose.position, float)
            w[n] = [round(float(v), 4) for v in (S_W @ np.array([*x, 1.0]))[:3]]
            lv = np.asarray(getattr(p, "linear_velocity", (np.nan,) * 3), float)
            wv[n] = round(float(np.linalg.norm(lv)), 4)
        if isinstance(e, dict):
            e["w"], e["wv"] = w, wv
        return e

    mon.sample = sample
    return mon


def _track_class(T):
    """RoutineGT plus the highest stage z of named objects over the episode (tasks.kit.gt not_lifted). It reads the
    simulator only and writes nothing the routine reads: the numbers go to the routine object's `_gt_track`, which
    only its score() passes on to the referee."""
    cls = _DONE.get("track")
    if cls is not None:
        return cls

    class TrackGT(T.RoutineGT):
        def __init__(self, spec, bench, stask, policy, names):
            super().__init__(spec, bench, stask, policy)
            self._names = list(names)
            self._zmax: dict = {}
            stask._gt_track = self._zmax

        def sample(self, t: float, station_objects=()) -> dict:
            e = super().sample(t, station_objects)
            import numpy as np   # noqa: PLC0415

            for n in self._names:
                try:
                    p = np.asarray(self.bench.world[n].pose.position, float)
                    z = float((self.S_W @ np.array([*p, 1.0]))[2])
                except Exception as ex_:  # noqa: BLE001 - recorded by RoutineGT; the score falls back to z now
                    self._err("track", ex_)
                    continue
                if z > self._zmax.get(n, float("-inf")):
                    self._zmax[n] = z
            return e

    _DONE["track"] = TrackGT
    return TrackGT


def _gt_checks_patch(T, kit_names: set) -> None:
    if getattr(T.gt_checks, "_kit", False):
        T.gt_checks._kit_names |= kit_names
        return
    orig = T.gt_checks

    def gt_checks(task, gt, cfg=None):
        if task in gt_checks._kit_names:
            return [(str(k), (None if v is None else bool(v))) for k, v in (gt.get("checks") or [])]
        return orig(task, gt, cfg)

    gt_checks._kit, gt_checks._kit_names = True, set(kit_names)
    T.gt_checks = gt_checks


def _station_cams_patch(metas: dict) -> None:
    try:
        from lab_autonomy import phase
    except Exception:  # noqa: BLE001 - not in the lab env (unit tests)
        return
    if getattr(phase.station_cams, "_kit", False):
        phase.station_cams._kit_metas.update(metas)
        return
    orig = phase.station_cams

    def station_cams(station: str) -> dict:
        if str(station).startswith("ft:"):
            m = station_cams._kit_metas[station[3:]]
            h = m.get("hero") or {"eye": [-0.6, -1.1, 1.75], "target": [0.4, 0.0, 0.85], "hfov_deg": 50}
            return {"hero": {"name": "hero", **h}}
        return orig(station)

    station_cams._kit, station_cams._kit_metas = True, dict(metas)
    phase.station_cams = station_cams


def _supervisor_patch(names: set, narrow: bool = False) -> None:
    """Kit tasks in the Jev supervisor (and so in floor's FloorSupervisor, a subclass): see the module doc."""
    try:
        from learning.vla.jev import supervisor as S
    except Exception:  # noqa: BLE001 - not in the lab env
        return
    if narrow:
        _narrow_supervisor(names)
    else:
        rt = S.DEFAULTS.setdefault("retry_tasks", [])
        for n in sorted(names):
            if n not in rt:
                rt.append(n)
    J = S.JevSupervisor
    if getattr(J, "_kit_patched", False):
        J._kit_names |= set(names)
        return
    orig_withhold, orig_vary = J._withhold, J._vary

    def _withhold(self):
        if self.task in J._kit_names:
            if self.withheld_ids:
                return
            fn = getattr(self.stask, "withhold", None)
            self.withheld_ids += list(fn(self.report) or []) if fn else []
            return
        return orig_withhold(self)

    def _vary(self, verdict, act=None, n_instant=0):
        if self.task in J._kit_names:
            fn = getattr(self.stask, "on_decision", None)
            return (fn(act or {}, verdict or {}) or {}) if fn else {}
        return orig_vary(self, verdict, act, n_instant)

    J._withhold, J._vary = _withhold, _vary
    J._kit_patched, J._kit_names = True, set(names)


def _floor_text_patch(metas: dict) -> None:
    """What the robot's helpers are told about a kit task when no first-time floor hook installs it (a bare lab run, or
    the lineage-2 floor.hook): the supervisor's procedure text (S.TASK_TEXT, Jev's prompt and floor's `procedure`) =
    the task's work order, and floor.realtime's station = the task's station label, never its id (the Veil). The same
    installer floor.escalation uses (floor.escalation.install_ft_text); without floor on the path, TASK_TEXT only."""
    try:
        from floor import escalation as E
    except Exception:  # noqa: BLE001 - floor is not on this path (a bare lab run)
        E = None
    if E is not None:
        for tid, m in metas.items():
            E.install_ft_text(tid, E.ft_clean(m.get("work_order"), tid), E.ft_clean(m.get("station_label"), tid))
        return
    try:
        from learning.vla.jev import supervisor as S
    except Exception:  # noqa: BLE001
        return
    for tid, m in metas.items():
        if m.get("work_order"):
            S.TASK_TEXT[tid] = m["work_order"]


def register(roots: list[Path] | None = None, only: list[str] | None = None, narrow: bool = False) -> list[str]:
    """Register every task package found (tasks/T\\d{3,4}/task.json); returns the ids. Idempotent. `only`: register just
    these ids (the first package found for each); `narrow`: the narrow registration (module doc)."""
    from learning.eval import tasks as T

    KitTask = _DONE.get("cls") or make_spec_class()
    _DONE["cls"] = KitTask
    metas, out = {}, []
    want = None if only is None else {str(t) for t in only}
    for root in (roots or _roots()):
        if not Path(root).is_dir():
            continue
        for td in task_dirs(root):
            if want is not None and (td.name not in want or td.name in metas):
                continue
            m = load(td)
            if m.get("kind") == "dynamics":   # L13: a dynamics package runs under tasks.kit.dynbatch, never learning.eval
                continue
            tid = m["id"]
            T.TASKS[tid] = KitTask(
                name=tid, tier="FT", phase=f"ft_{tid}", title=m.get("title") or tid, config=str((td / "task.json").resolve()),
                stage=str((td / "isaac" / "setting.usda").resolve()), station=f"ft:{tid}", server_env={},
                prompt=m.get("title") or "", horizon_s=float(m.get("horizon_s") or 120.0),
                station_objects=tuple(m.get("station_objects") or ()), scripted_inset="top", gt_kind="routine",
                rz_key="", reset_home=False, max_machine_shift_mm=None, gt_station_keys=(), ball_prop=None,
                episode_timeout_s=int(m.get("episode_timeout_s") or 2400), task_dir=str(td.resolve()), meta=m)
            metas[tid] = m
            out.append(tid)
    _gt_checks_patch(T, set(out))
    _station_cams_patch(metas)
    _supervisor_patch(set(out), narrow=narrow)
    _floor_text_patch(metas)
    return out


def main() -> int:
    print(json.dumps(register()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
