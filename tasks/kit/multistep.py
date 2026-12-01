"""Long multi-step jobs for the task kit (D99 family 9): one work order, 3 to 6 ordered sub-goals across at least two
families, where a later step depends on an earlier one's result (open the drawer, take the part out, put it in the
tray, close the drawer).

Ground truth: an ordered multi-goal kind, from simulator state only (task gt.py: `from tasks.kit.multistep import
score`):

    "gt_cfg": {"goals": [
        {"name": "drawer_opened", "at": {"kind": "joint", "machine": "notions_drawer", "joint": "slide", "min": 0.07}},
        {"name": "pack_out_of_drawer", "at": {"kind": "in_region", "object": "clip_pack", "not": true,
                                              "region": {"center": [0, 0, 0], "half": [0.09, 0.12, 0.06], "frame": "drawer"}}},
        {"name": "pack_in_tray", "at": {"kind": "in_region", "object": "clip_pack", "region": {...}},
         "checks": [{"kind": "in_region", ...}, {"kind": "at_rest", ...}, {"kind": "released", ...}]},
        {"name": "drawer_closed", "at": {"kind": "joint", ..., "max": 0.01}, "checks": [{"kind": "joint", ..., "max": 0.012}]}]}

- `checks` (all_of, at the end): any tasks.kit.gt check kinds (in_region, upright, at_rest, released, joint, face_up,
  in_slot, ...), read from the world after the episode's settle exactly as every other kit task.
- `at` (ordered): a predicate the referee's own monitor evaluates on the world's event trace (object poses and joint
  coordinates sampled from the simulator over the episode, `TraceGT` below; never the routine's state). Goal i's time is
  the first trace sample at or after goal i-1's time at which its `at` holds, so a drawer that must be closed after the
  part came out counts only if it was closed after that. Kinds: `joint` (min / max), `in_region` (+ `frame`: a region
  carried by another object's current pose, e.g. the drawer's inside), `left_start` (min_m from the layout pose),
  `in_slot`, `upright`, `face_up`; any `at` may carry `"not": true`.
- A goal is reached when its `at` matched in sequence (if it has one) and its end `checks` hold (if it has any).
- **Success stays all-or-nothing**: every goal reached. Scores stay comparable with every other task.
- **Partial credit is reported separately**: `score()` returns `subgoals = {"of": n, "reached": k, "in_order": j,
  "frac": j / n, "times": {goal: t}, "goals": {goal: {"at", "checks"}}}` next to the usual
  `success / checks / objects`; `checks` lists one [goal, reached] per goal in order, so learning.eval's judge writes
  `progress.parts_done_in_order` = j and `failure_mode` = gt_fail:<first goal missed> with no change to the frozen lab
  referee (learning/eval/tasks.py judge, episode.py) or to floor/hook.py and stage/exam.py.
- Without a trace (a referee with no monitor), a goal with an `at` is not reached: never assumed.

The monitor: tasks.kit.register's KitTask.gt_monitor returns `monitor_class(T)` for a task whose gt_cfg has `goals`.
It is learning.eval's RoutineGT (its 10 Hz sample, unchanged) plus a read of the named objects' stage poses and the named
joints (machine.list) every `trace_dt_s` (0.2 s) of sim time. It reads the simulator only and writes nothing the routine
reads: the trace goes to `stask._gt_track["__trace__"]`, which only the routine's score() passes on to the referee
(tasks.kit.routine PickPlace.score).

The teacher (`make_chain()`): stages, each one an existing family teacher through its public entry point (the kit's
PickPlace, tasks.kit.articulated.make_articulated, tasks.kit.inhand.make_reorient_up, a task's own Routine class), each
built with its own routine_cfg; a stage's own perception check decides it, and a failed stage is retried once before
the chain goes on (the teacher). In the mainline (Jev's / the library's run, tasks.kit.register) that in-run retry is
withheld as `kit:restage`; the supervisor's own attempt loop re-runs the chain, which resumes at the first stage not yet
done. routine_cfg:

    "chain": {"stages": [{"name": "open", "routine": "tasks.kit.articulated:make_articulated", "cfg": {<routine_cfg>}},
                         {"name": "take_out", "routine": "tasks.kit.routine:PickPlace", "cfg": {...}}, ...],
              "retry": 1}

A stage's cfg is a whole routine_cfg for its teacher (target, pick, place, articulated, ...). `movable` is the union of
every stage's targets and movables (a part one stage carries is perceived, never in another stage's collision map).
No limits anywhere: nothing clamps a joint, a speed, a force or the workspace.
"""
from __future__ import annotations

import importlib
import math

TRACE = "__trace__"
AT_KINDS = ("joint", "in_region", "left_start", "in_slot", "upright", "face_up")


# ------------------------------------------------------------------------------------------------ config (pure)
def goals(meta: dict) -> list[dict]:
    return list(((meta or {}).get("gt_cfg") or {}).get("goals") or [])


def traced(meta: dict) -> bool:
    """A multi-goal task (its referee needs the event trace)."""
    return bool(goals(meta))


def check_cfg(meta: dict) -> list[str]:
    """Authoring errors of a multi-goal gt_cfg (empty = fine)."""
    errs = []
    gs = goals(meta)
    names = [g.get("name") for g in gs]
    if not 2 <= len(gs) <= 8:
        errs.append(f"goals: {len(gs)} (a long job has 3-6 ordered sub-goals)")
    if len(set(names)) != len(names) or not all(names):
        errs.append("goals: every goal needs a unique name")
    for g in gs:
        if not g.get("at") and not g.get("checks"):
            errs.append(f"goal {g.get('name')}: needs `at` (ordered, from the trace) and/or `checks` (at the end)")
        at = g.get("at")
        if at and at.get("kind") not in AT_KINDS:
            errs.append(f"goal {g.get('name')}: at.kind {at.get('kind')!r} not in {AT_KINDS}")
    if not gs or not gs[-1].get("checks"):
        errs.append("the last goal needs end `checks` (the job's end state is read from the world)")
    return errs


def trace_names(meta: dict) -> tuple[list[str], list[tuple[str, str]]]:
    """(objects, (machine, joint) pairs) the monitor must sample for the goals' `at` predicates."""
    objs, joints = set(), set()
    for g in goals(meta):
        at = g.get("at") or {}
        if at.get("object"):
            objs.add(at["object"])
        fr = (at.get("region") or {}).get("frame")
        if fr:
            objs.add(fr)
        if at.get("kind") == "joint":
            joints.add((at["machine"], at["joint"]))
    return sorted(objs), sorted(joints)


# ------------------------------------------------------------------------------------------------ predicates (pure)
def _quat_R(q):
    """Rotation of a pose7 quaternion as Pose.to_list writes it: [qx, qy, qz, qw] (identity [0, 0, 0, 1])."""
    x, y, z, w = (float(v) for v in q)
    n = math.sqrt(w * w + x * x + y * y + z * z) or 1.0
    w, x, y, z = w / n, x / n, y / n, z / n
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]


def _T(pose7):
    """[x, y, z, qx, qy, qz, qw] (Pose.to_list) -> 4x4 nested lists."""
    R = _quat_R(pose7[3:7])
    return [[*R[0], pose7[0]], [*R[1], pose7[1]], [*R[2], pose7[2]], [0.0, 0.0, 0.0, 1.0]]


def _in_region(p, reg: dict, frame7=None) -> bool:
    c = [float(v) for v in reg["center"]]
    half = [float(v) for v in reg["half"]]
    yaw = math.radians(float(reg.get("yaw_deg") or 0.0))
    Rz = [[math.cos(yaw), -math.sin(yaw), 0.0], [math.sin(yaw), math.cos(yaw), 0.0], [0.0, 0.0, 1.0]]
    if frame7 is not None:
        F = _quat_R(frame7[3:7])
        R = [[sum(F[i][k] * Rz[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
        o = [sum(F[i][k] * c[k] for k in range(3)) + float(frame7[i]) for i in range(3)]
    else:
        R, o = Rz, c
    d = [float(p[i]) - o[i] for i in range(3)]
    loc = [sum(R[k][i] * d[k] for k in range(3)) for i in range(3)]
    return all(abs(loc[i]) <= half[i] for i in range(3))


def at_ok(at: dict, snap: dict, kit: dict | None = None) -> bool | None:
    """One `at` predicate on one trace snapshot {"obj": {name: pose7}, "joint": {"machine/joint": v}}; None = the
    snapshot lacks what it needs (not reached)."""
    kind = at["kind"]
    objs, joints = snap.get("obj") or {}, snap.get("joint") or {}
    if kind == "joint":
        v = joints.get(f"{at['machine']}/{at['joint']}")
        if v is None:
            return None
        ok = (at.get("min") is None or v >= float(at["min"])) and (at.get("max") is None or v <= float(at["max"]))
    else:
        q = objs.get(at.get("object"))
        if q is None:
            return None
        if kind == "in_region":
            fr = (at.get("region") or {}).get("frame")
            if fr and objs.get(fr) is None:
                return None
            ok = _in_region(q[:3], at["region"], objs.get(fr) if fr else None)
        elif kind == "left_start":
            ref = ((kit or {}).get("layout", {}).get("items", {}).get(at["object"]) or {}).get("at") or at.get("at")
            if ref is None:
                return None
            ok = math.dist([float(v) for v in q[:3]], [float(v) for v in ref]) > float(at.get("min_m", 0.05))
        elif kind == "upright":
            ok = _quat_R(q[3:7])[2][2] >= math.cos(math.radians(float(at.get("max_tilt_deg", 20))))
        elif kind == "face_up":
            from .inhand import face_up_ok   # noqa: PLC0415
            ok = face_up_ok(_T(q), at["axis"], float(at.get("max_tilt_deg", 15)), at.get("toward"), bool(at.get("either")))
        elif kind == "in_slot":
            from .labhandle import in_slot_ok   # noqa: PLC0415
            ok = in_slot_ok(_T(q), at)
        else:
            raise ValueError(f"unknown at kind {kind!r}")
    return (not ok) if at.get("not") else bool(ok)


def sequence(gs: list[dict], trace: list[dict] | None, kit: dict | None = None) -> dict:
    """{goal name: first time its `at` held at or after the previous matched goal's time} (None = never, in order).
    Goals without `at` take the previous goal's time (they are decided by their end checks)."""
    out: dict = {}
    t_prev, broken = -math.inf, False
    tr = sorted(trace or [], key=lambda s: float(s.get("t", 0.0)))
    for g in gs:
        at = g.get("at")
        if not at:
            out[g["name"]] = None if broken else (t_prev if t_prev > -math.inf else None)
            continue
        hit = None
        if not broken:
            for s in tr:
                t = float(s.get("t", 0.0))
                if t < t_prev:
                    continue
                try:
                    if at_ok(at, s, kit):
                        hit = t
                        break
                except Exception:  # noqa: BLE001 - an unreadable predicate is not reached
                    break
        out[g["name"]] = hit
        if hit is None:
            broken = True
        else:
            t_prev = hit
    return out


def combine(gs: list[dict], times: dict, end: dict, traced_ok: bool) -> dict:
    """The score dict from the ordered times and the end checks ({goal: [[check, ok], ...]})."""
    rows, detail = [], {}
    for g in gs:
        n = g["name"]
        at_hit = (times.get(n) is not None) if g.get("at") else True
        if g.get("at") and not traced_ok:
            at_hit = False
        ch = end.get(n) or []
        ok = bool(at_hit and all(v for _, v in ch))
        rows.append([n, ok])
        detail[n] = {"at": times.get(n) if g.get("at") else None, "checks": ch}
    in_order = next((i for i, (_, v) in enumerate(rows) if not v), len(rows))
    reached = sum(1 for _, v in rows if v)
    return {"success": bool(rows) and all(v for _, v in rows), "checks": rows,
            "subgoals": {"of": len(rows), "reached": reached, "in_order": in_order,
                         "frac": round(in_order / len(rows), 4) if rows else 0.0,
                         "times": {n: (None if t is None else round(float(t), 2)) for n, t in times.items()},
                         "goals": detail, "trace": bool(traced_ok)}}


# ------------------------------------------------------------------------------------------------ the referee
def score(bench, meta: dict, kit: dict | None = None, track: dict | None = None) -> dict:
    """task gt.py's `score` for a multi-goal task (see the module doc)."""
    from . import gt as G   # noqa: PLC0415

    gs = goals(meta)
    trace = (track or {}).get(TRACE)
    flat, owner = [], {}
    for g in gs:
        for i, c in enumerate(g.get("checks") or []):
            nm = f"{g['name']}.{c.get('name') or c['kind'] + str(i)}"
            flat.append({**c, "name": nm})
            owner[nm] = g["name"]
    z = {k: v for k, v in (track or {}).items() if k != TRACE}
    base = G.score(bench, {"gt_cfg": {"checks": flat}}, kit, track=z) if flat else {"checks": [], "objects": {}}
    end: dict = {g["name"]: [] for g in gs}
    for nm, ok in base.get("checks") or []:
        end[owner[nm]].append([nm.split(".", 1)[1], bool(ok)])
    # a goal whose checks were all skipped (conditions) keeps only its `at`
    times = sequence(gs, trace, kit)
    out = combine(gs, times, end, trace is not None)
    out["objects"] = base.get("objects") or {}
    out["kind"] = "multistep"
    if trace is not None:
        out["subgoals"]["trace_n"] = len(trace)
    return out


def monitor_class(T):
    """learning.eval's RoutineGT + the goals' event trace (see the module doc); T = learning.eval.tasks."""
    from .gt import tracked   # noqa: PLC0415

    class TraceGT(T.RoutineGT):
        dt = 0.2

        def __init__(self, spec, bench, stask, policy, meta):
            super().__init__(spec, bench, stask, policy)
            self._objs, self._joints = trace_names(meta)
            self._zn = tracked(meta)
            self.dt = float((meta.get("gt_cfg") or {}).get("trace_dt_s") or self.dt)
            self._trace: list = []
            self._zmax: dict = {TRACE: self._trace}
            self._t_last = -math.inf
            stask._gt_track = self._zmax

        def _snap(self, t: float) -> dict:
            import numpy as np   # noqa: PLC0415
            from openyam_bench.geometry import Pose   # noqa: PLC0415

            s: dict = {"t": round(float(t), 3), "obj": {}, "joint": {}}
            for n in self._objs:
                try:
                    T_ = self.S_W @ np.asarray(Pose.from_list(self.bench.world[n].pose.to_list()).matrix, float)
                    s["obj"][n] = [round(float(v), 5) for v in Pose.from_matrix(T_).to_list()]
                except Exception as e:  # noqa: BLE001 - recorded; the predicate then reads None (not reached)
                    self._err("trace_obj", e)
            if self._joints:
                try:
                    ms = {m["id"]: m for m in self.bench._l.run(self.bench.aio._t.request("machine.list"))}
                    for mid, j in self._joints:
                        v = ((ms.get(mid) or {}).get("joints") or {}).get(j)
                        if v is not None:
                            s["joint"][f"{mid}/{j}"] = round(float(v), 5)
                except Exception as e:  # noqa: BLE001
                    self._err("trace_joint", e)
            return s

        def sample(self, t: float, station_objects=()) -> dict:
            e = super().sample(t, station_objects)
            if float(t) - self._t_last >= self.dt - 1e-9:
                self._t_last = float(t)
                self._trace.append(self._snap(t))
            if self._zn:
                import numpy as np   # noqa: PLC0415
                for n in self._zn:
                    try:
                        p = np.asarray(self.bench.world[n].pose.position, float)
                        z = float((self.S_W @ np.array([*p, 1.0]))[2])
                    except Exception as ex_:  # noqa: BLE001
                        self._err("track", ex_)
                        continue
                    if z > self._zmax.get(n, float("-inf")):
                        self._zmax[n] = z
            return e

        def info(self) -> dict:
            out = super().info()
            out["trace"] = {"samples": len(self._trace), "objects": self._objs,
                            "joints": [f"{m}/{j}" for m, j in self._joints], "dt_s": self.dt}
            return out

    return TraceGT


# ------------------------------------------------------------------------------------------------ the teacher
def _resolve(ref: str):
    mod, _, attr = ref.partition(":")
    obj = getattr(importlib.import_module(mod), attr)
    if not isinstance(obj, type) and callable(obj) and attr.startswith("make_"):
        obj = obj()   # a family's factory (tasks.kit.articulated.make_articulated, inhand.make_reorient_up)
    return obj


def _merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in (b or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def stage_metas(meta: dict) -> list[tuple[str, str, dict]]:
    """[(name, routine ref, the stage's meta)]: each stage's teacher sees its own routine_cfg; `movable` = the union of
    every stage's targets and movables (alternates' too)."""
    ch = (meta.get("routine_cfg") or {}).get("chain") or {}
    stages = ch.get("stages") or []
    mov: list = []
    for st in stages:
        for c in [st.get("cfg") or {}, *[_merge(st.get("cfg") or {}, a.get("cfg") or {}) for a in st.get("alternates") or []]]:
            for s in (c.get("steps") or [c]):
                if (s.get("target") or {}).get("name"):
                    mov.append(s["target"]["name"])
            mov += list(c.get("movable") or [])
    mov = list(dict.fromkeys(mov))
    out = []
    for st in stages:
        c = dict(st["cfg"])
        c["movable"] = list(dict.fromkeys([*(c.get("movable") or []), *mov]))
        out.append((st["name"], st["routine"], {**meta, "routine_cfg": c}))
    return out


def variant_meta(sm: dict, over: dict) -> dict:
    """A stage's meta with a cfg override (an alternate source, a redo's farther goal); movable kept."""
    c = _merge(sm["routine_cfg"], over or {})
    c["movable"] = sm["routine_cfg"]["movable"]
    return {**sm, "routine_cfg": c}


# the chain's own challenge branches (withheld in the mainline; restored like the kit's: tasks.kit.routine _allowed)
CHAIN_BRANCHES = {"restage": ("RETRY_STAGE", "REGRASP", "REPLAN_TO_OBSERVED"),
                  "redo": ("REPLAN_TO_OBSERVED",), "alternate": ("REPLAN_TO_OBSERVED",)}


# routine_cfg chain.job_reason (opt-in, default off; era2-f9-s2b, lineage 10): when a chain branch was withheld in the
# mainline, the failed step reports what the job sees (the part is not where this step takes it from; an earlier step's
# result does not serve this one) instead of the stage's own motion-level text. The stage's text names a pick-and-place
# failure the library already has a reflex for; the job-level fact is a decision about the job (another place, an
# earlier step again). Only the reported text changes: no motion, branch or check does.
JOB_REASON = {"alternate": "the part for this step of the job is not where the step takes it from",
              "redo": "an earlier step's result does not serve this step of the job"}


def job_reason(chain_cfg: dict, fired: str | None, reason: str) -> str:
    """The failed step's reason: the job-level text of the withheld chain branch `fired` when routine_cfg
    chain.job_reason is on, else the stage's own `reason` (unchanged)."""
    if fired and (chain_cfg or {}).get("job_reason") and fired in JOB_REASON:
        return JOB_REASON[fired]
    return reason


def make_chain():
    from .routine import PickPlace   # noqa: PLC0415 - the lab tree (box side)

    class Chain(PickPlace):
        """Stages of existing family teachers with a check and one retry between stages (see the module doc). The
        chain itself is a PickPlace only for its frames and helpers; every motion is a stage's.

        Chain challenge branches (stage keys; withheld in the mainline, so a plain re-run cannot replace them):
        - `redo` {"stage": <an earlier stage>, "cfg": {override}, "when": [reason substrings]}: this stage failed
          because an earlier stage's result does not serve it (the drawer not open far enough to reach the part, a
          drawer that crept shut): redo only that earlier stage (with the override, e.g. a farther pull), then this one.
        - `alternates` [{"name", "cfg": {override}, "when": [...]}]: the part is not where this stage takes it from:
          take it from the second place (a spare in the tote).
        A re-run (the supervisor's next attempt) resumes at the first stage not done; the stages already done are not
        looked at again, so an earlier result a later stage needs differently is fixed only by `redo`."""

        def __init__(self, bench, meta: dict, *, stage_path, seed: int = 0, task_dir=None):
            sm = stage_metas(meta)
            if not sm:
                raise ValueError(f"{meta.get('id')}: routine_cfg.chain.stages is empty")
            super().__init__(bench, sm[0][2], stage_path=stage_path, seed=seed, task_dir=task_dir)
            self.meta = meta
            self.chain_cfg = meta["routine_cfg"]["chain"]
            self.stage_cfgs = list(self.chain_cfg["stages"])
            self.stage_names = [n for n, _, _ in sm]
            self._mk = lambda ref, m: _resolve(ref)(bench, m, stage_path=stage_path, seed=seed, task_dir=task_dir)  # noqa: E731
            self.stage_meta = {n: (ref, m) for n, ref, m in sm}
            self.subs = [self._mk(ref, m) for _, ref, m in sm]
            self.extra: dict = {}    # variant teachers (alternates, redo overrides), built when first needed
            self.done: set = set()
            self.stage_log: list = []
            self.cur_action = None

        # -- hooks (tasks.kit.register) forwarded to the stages
        def setup(self, kit: dict) -> None:
            self.kit = kit
            for s in [*self.subs, *self.extra.values()]:
                s.setup(kit)

        def withhold(self, report) -> list[str]:
            self.mainline, self.report_fn = True, report
            ids = []
            for s in self.subs:
                ids += [i for i in (s.withhold(report) or []) if i not in ids]
            ids.append("kit:restage")
            if any(st.get("redo") for st in self.stage_cfgs):
                ids.append("kit:redo")
            if any(st.get("alternates") for st in self.stage_cfgs):
                ids.append("kit:alternate")
            return ids

        def on_decision(self, act: dict, verdict: dict) -> dict:
            self.next_action = (act or {}).get("action")
            nxt = next((i for i in range(len(self.subs)) if i not in self.done), None)
            if nxt is not None:
                self.subs[nxt].on_decision(act, verdict)
            return {"next": self.next_action, "stage": None if nxt is None else self.stage_names[nxt]}

        def _branch(self, branch: str, why: str) -> bool:
            """A chain branch runs in the teacher, or in the mainline when the decision that started this attempt asked
            for it (under kit.restore_branch, as the kit's own branches); otherwise it is reported withheld."""
            if not self.mainline:
                return True
            if (self.kit or {}).get("restore_branch") and self.cur_action in CHAIN_BRANCHES[branch]:
                return True
            self.withheld_fired.append({"id": f"kit:{branch}", "reason": why})
            if self.report_fn is not None:
                try:
                    self.report_fn(f"kit:{branch}", why)
                except Exception:  # noqa: BLE001
                    pass
            return False

        def _variant(self, name: str, key: str, over: dict):
            k = f"{name}|{key}"
            if k not in self.extra:
                ref, m = self.stage_meta[name]
                sub = self._mk(ref, variant_meta(m, over))
                if self.kit is not None:
                    sub.setup(self.kit)
                if self.mainline:
                    sub.withhold(self.report_fn)
                self.extra[k] = sub
            return self.extra[k]

        def _run_sub(self, sub, name: str, ex, label: str = "") -> dict:
            self.note("stage_start", stage=name, variant=label)
            try:
                v = sub.run(ex) or {}
            except Exception as e:  # noqa: BLE001 - a crashed stage is a failed stage
                v = {"success": False, "reason": f"stage {name} raised {e!r}"}
            self.events += [{**e, "stage": name} for e in (getattr(sub, "events", None) or [])]
            self.withheld_fired += [w for w in (getattr(sub, "withheld_fired", None) or []) if w not in self.withheld_fired]
            ok = bool(v.get("success"))
            self.stage_log.append({"stage": name, "variant": label, "success": ok,
                                   "reason": str(v.get("reason") or "")[:200], "t": round(float(ex.t), 2)})
            self.note("stage_end", stage=name, variant=label, success=ok, reason=str(v.get("reason") or "")[:200])
            return v

        @staticmethod
        def _when(rule: dict, reason: str) -> bool:
            w = rule.get("when")
            return not w or any(x in (reason or "") for x in w)

        def _stage(self, i: int, ex) -> dict:
            name, st, sub = self.stage_names[i], self.stage_cfgs[i], self.subs[i]
            v = self._run_sub(sub, name, ex)
            if v.get("success"):
                return v
            why = str(v.get("reason") or "")
            fired = None   # a chain branch withheld in the mainline (chain.job_reason reports it)
            rd = st.get("redo")
            if rd and self._when(rd, why) and not self._branch("redo", f"step {i + 1}: {why}: redo {rd['stage']}"):
                fired = "redo"
            elif rd and self._when(rd, why):
                j = self.stage_names.index(rd["stage"])
                r = self._run_sub(self._variant(rd["stage"], "redo", rd.get("cfg") or {}), rd["stage"], ex, "redo")
                if r.get("success"):
                    self.done.add(j)
                    v = self._run_sub(sub, name, ex, "after redo")
                    if v.get("success"):
                        return v
                    why = str(v.get("reason") or "")
            for k, alt in enumerate(st.get("alternates") or []):
                if not self._when(alt, why):
                    continue
                if not self._branch("alternate", f"step {i + 1}: {why}: {alt.get('name', k)}"):
                    fired = fired or "alternate"
                    break
                v = self._run_sub(self._variant(name, f"alt{k}", alt.get("cfg") or {}), name, ex, alt.get("name") or f"alt{k}")
                if v.get("success"):
                    return v
                why = str(v.get("reason") or "")
            if int(self.chain_cfg.get("retry", 1)) > 0 and self._branch("restage", f"step {i + 1} failed: {why}"):
                v = self._run_sub(sub, name, ex, "retry")
            if not v.get("success") and fired:
                v = {**v, "reason": job_reason(self.chain_cfg, fired, str(v.get("reason") or ""))}
            return v

        def run(self, ex) -> dict:
            self.ex = ex
            self.events = []
            action, self.next_action = self.next_action, None
            self.cur_action = action
            for i in range(len(self.subs)):
                name = self.stage_names[i]
                if i in self.done:
                    self.note("stage_done_before", stage=name)
                    continue
                self.caption(f"step {i + 1} of {len(self.subs)}")
                v = self._stage(i, ex)
                if not v.get("success"):
                    return {"success": False, "reason": f"step {i + 1} ({name}): {v.get('reason')}", "attempts": 1,
                            "stage": name, "stages": list(self.stage_log), "withheld_fired": list(self.withheld_fired)}
                self.done.add(i)
            return {"success": True, "reason": "", "attempts": 1, "stages": list(self.stage_log),
                    "withheld_fired": list(self.withheld_fired)}

    return Chain


def __getattr__(name):   # tasks.kit.multistep:Chain (lazy: the lab tree only on the box)
    if name == "Chain":
        cls = make_chain()
        globals()["Chain"] = cls
        return cls
    raise AttributeError(name)
