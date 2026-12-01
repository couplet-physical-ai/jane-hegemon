"""The L13 chain judge (families.md section 3; lot L0, jh-l13-suite-kit): stages with weights and required flags,
`during` held conditions, the judge's program / temperature / cool-down state model, the `hot_contact` rule, the start
check of authored stage starts, and the per-stage report (stage credit). A NEW module beside the family-9 referee
(`tasks/kit/multistep.py`, imported, never changed), so lineage 12's tasks, bundles and scores are untouched: only a
task whose `gt_cfg` carries a `chain` block is judged here (its gt.py: `from tasks.kit.chainjudge import score`; its
routine: `tasks.kit.chainjudge:Chain`). Interface and worked example: research/L13/tasks/stage-kit.md.

task.json (family 9's `gt_cfg.goals`, plus):

    "gt_cfg": {
      "goals": [                                        # ordered, as family 9; each goal may add:
        {"name": "door_open", "stage": "S5", "weight": 0.04, "at": {...}, "checks": [...]},
        {"name": "run_valid", "stage": "S9", "weight": 0.08,       # a HELD condition: latches at `to` when every
         "during": {"from": "bolt_drawn", "to": "program_end",     # trace sample from `from` to `to` satisfies `all`
                    "all": [{"kind": "joint", ...}, {"kind": "in_region", ...}]}},
        {"name": "cooled", "stage": "S13", "at": {"kind": "temp", "body": "block", "below_c": 60}}, ...],
      "chain": {
        "stages": {"S5": {"style": "X", "required": true, "on_fail": "blocks"}, ...},    # optional per-stage facts
        "state": {"ambient_c": 20, "t_touch_c": 60,
                  "program": {"start": "bolt_drawn", "length_s": [15, 25], "setpoint_c": 900, "heat_tau_s": 2.0},
                  "furnace": {"region": {"center": [...], "half": [...], "frame": "<object>?"},
                              "closed": [<at predicates: door shut, bolt drawn>]},
                  "cool_s": [8, 12],                    # out of the furnace: setpoint -> t_touch in this many s
                  "bodies": {"block": {"half": [0.025, 0.025, 0.075]},
                             "probe_1": {"half": [...], "hot_center": [...], "hot_half": [...]}}},  # hub stays cold
        "hot": {"allowed": ["rake"], "pad_m": 0.010, "margin_m": 0.003, "finger_axis": 1},
        "starts": {"start:K5": {"stage": "S5", "to": "S9", "settle_s": 0.5, "routine_from": "open_door",
                                "state": {"program": "done", "T": {"block": 700}}, "extra": [<at predicates>],
                                "harvested_from": ["<run>/<cell>"], "joints_at": {"door/hinge": 0.0}}}}}

- **Stages** (order of first appearance of `stage` in the goals; a goal without `stage` is its own stage): weight = the
  sum of its goals' `weight` (else the stage's `weight`, else equal); `required` (chain success) = the stage's flag,
  else every goal's `required` (default true); `on_fail` blocks (default) / degrades / indep; `style` P I X H M R.
- **Latching** (families.md section 3): a goal latches at the first trace sample at or after the latest latch time of
  the earlier REQUIRED stages at which its predicate holds (inside a stage the goals latch in any order; `ordered: true`
  in the stage's facts makes them sequential); a stage latches when all its goals have, at the last of their times;
  once latched it stays latched. A required stage that never latches and `blocks` stops every later stage; one that
  `degrades` / is `indep` lets later stages latch from the last latched time. Credit-only stages (required false) never
  move the reference time.
- **Machine state** (lot L0b, with lot L3's devices): `{"kind": "labdev_state", "machine": m, "attr": a, eq | in |
  min / max}` is a predicate anywhere (goal `at`, `during`, start `extra`, furnace `closed`); the monitor then adds a
  `state` block {"m/attr": value} to each trace sample (one machine.list read per sample, `labdev.sample_state`), and a
  record reading may come from state: `{"state": "m/attr", "at_goal": g}`. Unread state = not reached.
- **Minimum dwell** (lot L0b): `dwell_s` on a goal (or on its `at`) = the goal latches only when its predicate has
  held on EVERY trace sample of one run that began at or after the reference time and lasted >= dwell_s; the latch
  time is the dwell's end; one false sample restarts the run (chain 2's gauge seat: `"dwell_s": 1.0`). Plain `at`
  goals only; a start predicate is still one settled sample.
- **Goal reached** = latched + its end `checks` hold (read from the world after the settle, as family 9).
- **Stage credit** c_k = the share of stage k's goals reached; a hot contact in stage k sets c_k = 0. **credit** =
  sum of w_k c_k over the stages the cell runs (weights renormalized to the window). **success** (the task's ordinary
  all-or-nothing success, unchanged in meaning) = every required stage passed and no hot contact.
- **State model** (judge state; no heat transfer exists in the lab): the program starts when its `start` goal latches
  and runs `length_s` (a seed band: a fixed wait cannot be memorized); a listed body inside the furnace region with the
  furnace `closed` heats toward the setpoint while the program runs, keeps its heat inside after it, and cools toward
  ambient outside (time constant from `cool_s`). **Furnace-cool phase** (lot L0b, opt-in: `program.furnace_cool:
  true` + `program.furnace_cool_s` [lo, hi], compressed and labelled, `program.furnace_cool_label`): after the program
  the SHUT furnace and its load cool toward ambient so that setpoint -> t_touch takes furnace_cool_s; a body below
  t_touch is no longer hot (hand unload allowed); opened early, a body still in the open chamber keeps its
  temperature (it stays hot until it is out on its support, where it air-cools with `cool_s`); `state.summary` adds
  `furnace_cool {cool_s, tau_s, label}` and `cooled_at {body: t}`. Without it (chain 1A: rake out hot) nothing
  changes. `at` kinds added: `program` {is: running | done | not_started},
  `temp` {body, below_c | above_c}.
- **hot_contact**: the monitor also samples both hands (TCP pose + opening) at 10 Hz; a finger point within pad_m +
  margin_m (3 mm) of a body whose T > t_touch (its `hot_*` box when given: a probe's hub stays touchable) is a hot
  contact: it fails the stage in progress and chain success. Tools (rake head, tong tips), racks and setters touching a
  hot body are not hand contacts and are never counted. Nothing is stopped, slowed or limited: the judge only reads.
  `hot_contact.axis_check` (report-only, where hands were sampled): which TCP axis really straddles a grasped state
  body, against the configured `finger_axis` (`axis_check()`).
- **Start check** (authored stage starts, `start:K<j>`): the start predicate = the end predicate of stage j-1 (its goals'
  `at` and pose checks) + the start's `extra`, evaluated on the first trace sample at or after settle_s (0.5 s). Not
  satisfied = the cell is INVALID (stage/lanes.py invalid_reason "stage start not satisfied"), never a loss. A start
  cell runs and scores stages j..`to` (default: to the end); its chain success is not a full-chain number.
- Every stage's world state at its latch (`end_states`) is in the result: `harvest()` turns a full-chain run's end
  state at stage j-1 into the `start:K<j>` layout (guard 1 of families.md: starts are copied from real end states).

No limits anywhere: nothing here clamps, bounds or stops a motion, a joint, a speed or a force (D103).
"""
from __future__ import annotations

import math
import random

from . import multistep as M

TRACE = M.TRACE
HANDS = "__hands__"
STYLES = ("P", "I", "X", "H", "M", "R")
ON_FAIL = ("blocks", "degrades", "indep")
CHAIN_KINDS = ("program", "temp")
STATE_KIND = "labdev_state"   # a machine-STATE predicate (lot L3's devices: balance reading, furnace controller ...)
AT_KINDS = (*M.AT_KINDS, *CHAIN_KINDS, STATE_KIND)
POSE_KINDS = ("joint", "in_region", "upright", "face_up", "in_slot")   # end-check kinds usable as start predicates
SETTLE_S = 0.5
AMBIENT_C = 20.0
T_TOUCH_C = 60.0
START_INVALID = "stage start not satisfied"
FCOOL_LABEL = ("compressed furnace cool (judge state model, no heat transfer in the lab): the shut furnace and its "
               "load fall from the setpoint to t_touch in furnace_cool_s sim seconds; a real furnace takes hours")


# ------------------------------------------------------------------------------------------------ config (pure)
def _gt(meta: dict) -> dict:
    return (meta or {}).get("gt_cfg") or {}


def chain_cfg(meta: dict) -> dict:
    return _gt(meta).get("chain") or {}


def judged(meta: dict) -> bool:
    """A chain-judged task (gt_cfg.goals and gt_cfg.chain): its monitor and referee are this module's."""
    return bool(_gt(meta).get("goals")) and isinstance(_gt(meta).get("chain"), dict)


goals = M.goals


def stage_list(meta: dict) -> list[dict]:
    """[{id, goals, weight, required, style, on_fail, ordered}] in order; weights normalized to sum 1."""
    facts = chain_cfg(meta).get("stages") or {}
    order: list[str] = []
    by: dict[str, list[dict]] = {}
    for g in goals(meta):
        sid = str(g.get("stage") or g["name"])
        if sid not in by:
            order.append(sid)
            by[sid] = []
        by[sid].append(g)
    out = []
    for sid in order:
        f = facts.get(sid) or {}
        gw = [g.get("weight") for g in by[sid]]
        w = sum(float(x) for x in gw) if all(_num(x) for x in gw) else (float(f["weight"]) if _num(f.get("weight")) else None)
        req = bool(f["required"]) if "required" in f else all(bool(g.get("required", True)) for g in by[sid])
        out.append({"id": sid, "goals": [g["name"] for g in by[sid]], "weight": w, "required": req,
                    "style": f.get("style"), "on_fail": f.get("on_fail") or "blocks", "ordered": bool(f.get("ordered")),
                    "sim_s": f.get("sim_s")})
    if out and all(s["weight"] is not None and s["weight"] > 0 for s in out):
        tot = sum(s["weight"] for s in out)
        for s in out:
            s["weight"] = s["weight"] / tot
    else:
        for s in out:
            s["weight"] = 1.0 / len(out)
    return out


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def starts(meta: dict) -> dict:
    """{condition: {stage, k (1-based), end (1-based, inclusive), settle_s, routine_from, routine_to, state, extra,
    harvested_from, joints_at}} of the declared stage starts."""
    ids = [s["id"] for s in stage_list(meta)]
    out = {}
    for c, v in (chain_cfg(meta).get("starts") or {}).items():
        k = ids.index(v["stage"]) + 1 if v.get("stage") in ids else None
        end = ids.index(v["to"]) + 1 if v.get("to") in ids else len(ids)
        out[c] = {"condition": c, "stage": v.get("stage"), "k": k, "end": end,
                  "settle_s": float(v.get("settle_s", SETTLE_S)), "routine_from": v.get("routine_from"),
                  "routine_to": v.get("routine_to"), "state": dict(v.get("state") or {}),
                  "extra": list(v.get("extra") or []), "harvested_from": list(v.get("harvested_from") or []),
                  "joints_at": dict(v.get("joints_at") or {})}
    return out


def start_of(meta: dict, kit: dict | None) -> dict | None:
    """The stage start this cell runs (its condition, params.kit.condition), else None (a full-chain cell)."""
    c = (kit or {}).get("condition")
    return starts(meta).get(c) if c else None


def window(meta: dict, st: dict | None) -> list[dict]:
    """The stages a cell runs and scores: every stage, or stages k..end of a stage start."""
    sl = stage_list(meta)
    return sl if st is None else sl[st["k"] - 1: st["end"]]


def start_predicates(meta: dict, st: dict) -> list[tuple[str, dict]]:
    """[(label, predicate)]: the end predicate of stage k-1 (its goals' `at`; a goal without one: its pose checks; a
    `during` goal: its `all` predicates still true at the start) + the start's `extra`."""
    sl = stage_list(meta)
    if not st.get("k") or st["k"] < 2:
        return []
    prev = sl[st["k"] - 2]
    by = {g["name"]: g for g in goals(meta)}
    out = []
    for name in prev["goals"]:
        g = by[name]
        if g.get("at"):
            out.append((name, g["at"]))
        elif g.get("during"):
            out += [(f"{name}.during{i}", p) for i, p in enumerate((g["during"] or {}).get("all") or [])]
        else:
            out += [(f"{name}.{c.get('name') or c['kind'] + str(i)}", {k: v for k, v in c.items() if k != "name"})
                    for i, c in enumerate(g.get("checks") or []) if c.get("kind") in POSE_KINDS]
    out += [(f"extra.{p.get('name') or i}", {k: v for k, v in p.items() if k != "name"}) for i, p in enumerate(st["extra"])]
    return out


def _pred_names(preds) -> tuple[set, set]:
    objs, joints = set(), set()
    for at in preds:
        if at.get("object"):
            objs.add(at["object"])
        fr = (at.get("region") or {}).get("frame")
        if fr:
            objs.add(fr)
        if at.get("kind") == "joint":
            joints.add((at["machine"], at["joint"]))
        if at.get("kind") == "temp" and at.get("body"):
            objs.add(at["body"])
    return objs, joints


def trace_names(meta: dict) -> tuple[list[str], list[tuple[str, str]]]:
    """(objects, (machine, joint) pairs) the chain monitor samples: family 9's goal `at` names, plus `during`
    predicates, start predicates, the furnace's region frame and `closed` predicates, and the state-model bodies."""
    o9, j9 = M.trace_names(meta)
    preds = []
    for g in goals(meta):
        preds += list((g.get("during") or {}).get("all") or [])
        if g.get("at"):
            preds.append(g["at"])
    for st in starts(meta).values():
        preds += [p for _, p in start_predicates(meta, st)]
    stt = chain_cfg(meta).get("state") or {}
    fur = stt.get("furnace") or {}
    preds += list(fur.get("closed") or [])
    objs, joints = _pred_names(preds)
    for g in goals(meta):   # a judged record: its tags, its slots' frames, its device joints
        rc = g.get("record") or {}
        objs |= set((rc.get("tags") or {}).keys())
        objs |= {r["frame"] for r in (rc.get("slots") or {}).values() if isinstance(r, dict) and r.get("frame")}
        joints |= {tuple(rd["joint"].split("/", 1)) for rd in (rc.get("reading") or {}).values()
                   if isinstance(rd, dict) and "/" in str(rd.get("joint") or "")}
    if (fur.get("region") or {}).get("frame"):
        objs.add(fur["region"]["frame"])
    objs |= set((stt.get("bodies") or {}).keys())
    return sorted(set(o9) | objs), sorted(set(j9) | joints)


def state_names(meta: dict) -> list[tuple[str, str]]:
    """(machine, attr) pairs of machine STATE the chain monitor samples into each trace sample's `state` block
    ({"m/attr": value}): every labdev_state predicate (goal `at`, `during`, start `extra`, furnace `closed`) and every
    record reading taken from state ({"state": "m/attr", "at_goal": g}). Empty = no state block (the trace as before)."""
    from .labdev.common import state_pairs   # noqa: PLC0415 - lot L3's helper (pure)

    preds = []
    for g in goals(meta):
        preds += list((g.get("during") or {}).get("all") or [])
        if g.get("at"):
            preds.append(g["at"])
        preds += [rd for rd in ((g.get("record") or {}).get("reading") or {}).values() if isinstance(rd, dict)]
    for v in (chain_cfg(meta).get("starts") or {}).values():
        preds += list(v.get("extra") or [])
    preds += list(((chain_cfg(meta).get("state") or {}).get("furnace") or {}).get("closed") or [])
    for st in starts(meta).values():
        preds += [p for _, p in start_predicates(meta, st)]
    return sorted(state_pairs(preds))


def hands_wanted(meta: dict) -> bool:
    """The monitor samples the hands (the hot rule is on: a chain with hot bodies)."""
    return bool((chain_cfg(meta).get("state") or {}).get("bodies"))


# ------------------------------------------------------------------------------------------------ the state model
def _band(v, rng: random.Random) -> float:
    if isinstance(v, (list, tuple)) and len(v) == 2:
        lo, hi = float(v[0]), float(v[1])
        return lo + (hi - lo) * rng.random()
    return float(v)


def _rng(kit: dict | None, what: str) -> random.Random:
    k = kit or {}
    return random.Random(f"{k.get('tid', '')}|{int(k.get('seed') or 0)}|{what}")


class State:
    """The judge's program clock and body temperatures over the trace (families.md section 3, "state model"). Pure:
    reads the trace's object poses, the furnace predicates and the program start time it is given."""

    def __init__(self, meta: dict, kit: dict | None, trace: list[dict], st: dict | None):
        s = chain_cfg(meta).get("state") or {}
        self.cfg = s
        self.amb = float(s.get("ambient_c", AMBIENT_C))
        self.t_touch = float(s.get("t_touch_c", T_TOUCH_C))
        p = s.get("program") or {}
        self.setpoint = float(p.get("setpoint_c", 900.0))
        self.heat_tau = float(p.get("heat_tau_s", 2.0))
        self.length = _band(p["length_s"], _rng(kit, "program")) if p.get("length_s") is not None else None
        cool = _band(s["cool_s"], _rng(kit, "cool")) if s.get("cool_s") is not None else 10.0
        span = max(1e-6, (self.setpoint - self.amb) / max(1e-6, self.t_touch - self.amb))
        self.cool_tau = cool / math.log(span) if span > 1.0 else cool
        self.cool_s = cool
        # the furnace-cool phase (opt-in): after the program the SHUT furnace and its load cool toward ambient so that
        # setpoint -> t_touch takes furnace_cool_s (a seed band; compressed, labelled in the card and the summary)
        self.fcool = bool(p.get("furnace_cool") or p.get("furnace_cool_s") is not None)
        self.fcool_s = (_band(p["furnace_cool_s"], _rng(kit, "furnace_cool")) if p.get("furnace_cool_s") is not None
                        else None)
        self.fcool_tau = ((self.fcool_s / math.log(span) if span > 1.0 else self.fcool_s)
                          if self.fcool_s is not None else None)
        self.fcool_label = str(p.get("furnace_cool_label") or FCOOL_LABEL)
        self.bodies = dict(s.get("bodies") or {})
        self.trace = trace
        self.kit = kit
        self.start: float | None = None
        self.end: float | None = None
        self.done_at_boot = False
        self.T0 = {b: self.amb for b in self.bodies}
        ss = (st or {}).get("state") or {}
        if ss.get("program") == "done":   # a start after the program: its clock as if the program had run (checked)
            self.done_at_boot = True
            self.start, self.end = -math.inf, -math.inf
        for b, v in (ss.get("T") or {}).items():
            self.T0[b] = float(v)
        self._T: dict | None = None

    def set_start(self, t: float | None) -> None:
        if self.done_at_boot or t is None or self.length is None:
            return
        self.start, self.end = float(t), float(t) + self.length
        self._T = None

    def program(self, t: float) -> str:
        if self.start is None:
            return "not_started"
        return "running" if t < self.end else "done"

    def _in_chamber(self, snap: dict, b: str) -> bool:
        """The body is inside the furnace region (door open or shut)."""
        fur = self.cfg.get("furnace") or {}
        reg = fur.get("region")
        q = (snap.get("obj") or {}).get(b)
        if not reg or q is None:
            return False
        fr = reg.get("frame")
        if fr and (snap.get("obj") or {}).get(fr) is None:
            return False
        return bool(M._in_region(q[:3], reg, (snap.get("obj") or {}).get(fr) if fr else None))

    def _closed(self, snap: dict) -> bool:
        fur = self.cfg.get("furnace") or {}
        return all(bool(pred_ok(p, snap, self.kit, None) if p.get("kind") == STATE_KIND else M.at_ok(p, snap, self.kit))
                   for p in fur.get("closed") or [])

    def _inside(self, snap: dict, b: str) -> bool:
        """Inside the furnace region with the furnace closed (every `closed` predicate true)."""
        return self._in_chamber(snap, b) and self._closed(snap)

    def temps(self) -> dict:
        """{body: [(t, T)]} at every trace sample (computed once per program start)."""
        if self._T is not None:
            return self._T
        out: dict = {b: [] for b in self.bodies}
        Tc = dict(self.T0)
        t_prev = None
        for snap in self.trace:
            t = float(snap.get("t", 0.0))
            dt = 0.0 if t_prev is None else max(0.0, t - t_prev)
            running = self.start is not None and self.start <= t < self.end
            done = self.start is not None and t >= self.end
            closed = self._closed(snap) if self.bodies else False
            for b in self.bodies:
                chamber = self._in_chamber(snap, b)
                inside = chamber and closed
                if inside and running:
                    target, tau = self.setpoint, self.heat_tau
                elif inside and done and self.fcool_tau is not None:
                    target, tau = self.amb, self.fcool_tau    # the furnace-cool phase: shut furnace and load cool
                elif inside:
                    target, tau = Tc[b], math.inf     # the closed furnace keeps its heat (before / after the program)
                elif chamber and self.fcool:
                    target, tau = Tc[b], math.inf     # furnace-cool chain, opened early: the open hot chamber keeps
                    #                                   its load hot (no cooling until it is out on its support)
                else:
                    target, tau = self.amb, self.cool_tau
                if dt > 0 and tau != math.inf:
                    Tc[b] = target + (Tc[b] - target) * math.exp(-dt / max(1e-9, tau))
                out[b].append((t, Tc[b]))
            t_prev = t
        self._T = out
        return out

    def T(self, b: str, t: float) -> float:
        """The body's temperature at t (the last trace sample at or before t; before the first: its start value)."""
        ser = self.temps().get(b) or []
        v = self.T0.get(b, self.amb)
        for ts, Tv in ser:
            if ts > t + 1e-9:
                break
            v = Tv
        return v

    def cooled_at(self) -> dict:
        """{body: the first trace time its T fell to t_touch or below after being above it} (None = never)."""
        out = {}
        for b, ser in self.temps().items():
            hot, at = self.T0.get(b, self.amb) > self.t_touch, None
            for t, Tv in ser:
                if Tv > self.t_touch:
                    hot, at = True, None
                elif hot and at is None:
                    at = t
            out[b] = _r(at)
        return out

    def summary(self) -> dict:
        out = {"program": {"start": _r(self.start), "end": _r(self.end), "length_s": _r(self.length),
                           "done_at_boot": self.done_at_boot},
               "peak_c": {b: _r(max([v for _, v in ser] or [self.T0.get(b, self.amb)]))
                          for b, ser in self.temps().items()},
               "t_touch_c": self.t_touch, "cool_s": _r(self.cool_s)}
        if self.fcool:   # present only on a furnace-cool chain (every other summary byte-identical)
            out["furnace_cool"] = {"cool_s": _r(self.fcool_s), "tau_s": _r(self.fcool_tau), "label": self.fcool_label}
            out["cooled_at"] = self.cooled_at()
        return out


def _r(x, n: int = 2):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), n)


def pred_ok(at: dict, snap: dict, kit: dict | None, state: State | None) -> bool | None:
    """One predicate on one trace sample: family 9's `at` kinds, plus `program` and `temp` (the state model)."""
    kind = at.get("kind")
    if kind in CHAIN_KINDS:
        if state is None:
            return None
        t = float(snap.get("t", 0.0))
        if kind == "program":
            ok = state.program(t) == at.get("is", "done")
        else:
            T = state.T(at["body"], t)
            ok = (at.get("below_c") is None or T < float(at["below_c"])) and \
                 (at.get("above_c") is None or T > float(at["above_c"]))
            if at.get("below_c") is None and at.get("above_c") is None:
                ok = T < state.t_touch
        return (not ok) if at.get("not") else bool(ok)
    if kind == STATE_KIND:   # machine state on the sample (lot L3's at_state_ok; unread = not reached)
        from .labdev.common import at_state_ok   # noqa: PLC0415
        if f"{at['machine']}/{at['attr']}" not in (snap.get("state") or {}):
            return None
        ok = at_state_ok(snap, at)
        return (not ok) if at.get("not") else bool(ok)
    return M.at_ok(at, snap, kit)


# ------------------------------------------------------------------------------------------------ latching (pure)
def dwell_of(g: dict) -> float:
    """A goal's minimum dwell (s): `dwell_s` on the goal or on its `at` predicate (the goal's wins); 0 = none."""
    v = g.get("dwell_s", (g.get("at") or {}).get("dwell_s"))
    return float(v) if _num(v) and v > 0 else 0.0


def first_held(tr: list[dict], pred_fn, t_from: float, dwell: float):
    """The first trace time t >= t_from at which pred_fn has held on EVERY sample of a run that began at or after
    t_from and has lasted >= dwell seconds (t - the run's first sample time); None = never. A false or unreadable
    sample restarts the run (a seat that lifts for one sample has not dwelt). The latch time is the dwell's END."""
    t0 = None
    for s in tr:
        t = float(s.get("t", 0.0))
        if t < t_from - 1e-9:
            continue
        try:
            ok = bool(pred_fn(s))
        except Exception:  # noqa: BLE001 - an unreadable predicate is not held
            ok = False
        if not ok:
            t0 = None
            continue
        if t0 is None:
            t0 = t
        if t - t0 >= dwell - 1e-9:
            return t
    return None


def latch(meta: dict, trace: list[dict], kit: dict | None, st: dict | None, state: State, t0: float) -> dict:
    """{goal: latch time or None} over the window's stages (module doc, "Latching"); sets the program start when its
    `start` goal latches."""
    by = {g["name"]: g for g in goals(meta)}
    prog_goal = ((chain_cfg(meta).get("state") or {}).get("program") or {}).get("start")
    tr = sorted(trace or [], key=lambda s: float(s.get("t", 0.0)))
    t_last = float(tr[-1].get("t", 0.0)) if tr else -math.inf
    times: dict = {}
    t_ref, blocked = t0, False

    def first(pred_fn, t_from: float):
        for s in tr:
            t = float(s.get("t", 0.0))
            if t < t_from - 1e-9:
                continue
            try:
                if pred_fn(s):
                    return t
            except Exception:  # noqa: BLE001 - an unreadable predicate is not reached
                return None
        return None

    def when(ref: str):
        if ref == "program_start":
            return state.start if state.start not in (None, -math.inf) else None
        if ref == "program_end":
            return state.end if state.end not in (None, -math.inf) and state.end <= t_last else None
        return times.get(ref)

    for stg in window(meta, st):
        if blocked:
            for n in stg["goals"]:
                times[n] = None
            continue
        t_in = t_ref
        for n in stg["goals"]:
            g = by[n]
            hit = None
            if g.get("during"):
                d = g["during"]
                a, b = when(d.get("from", "program_start")), when(d.get("to", "program_end"))
                if a is not None and b is not None and b >= a and b >= t_in - 1e-9:
                    span = [s for s in tr if a - 1e-9 <= float(s.get("t", 0.0)) <= b + 1e-9]
                    held = bool(span) and all(all(pred_ok(p, s, kit, state) for p in d.get("all") or []) for s in span)
                    at_ok_ = (not g.get("at")) or first(lambda s: pred_ok(g["at"], s, kit, state), max(t_in, b)) is not None
                    hit = b if (held and at_ok_) else None
            elif g.get("record"):   # a judged record: the first sample at which the record matches reading and truth
                hit = first(lambda s, g=g: record_at(g["record"], s, tr, times, kit)["ok"], t_in)
            elif g.get("at") and dwell_of(g) > 0:   # a minimum dwell: held on every sample for >= dwell_s
                hit = first_held(tr, lambda s, at=g["at"]: pred_ok(at, s, kit, state), t_in, dwell_of(g))
            elif g.get("at"):
                hit = first(lambda s, at=g["at"]: pred_ok(at, s, kit, state), t_in)
            else:
                hit = t_in if t_in > -math.inf else (float(tr[0].get("t", 0.0)) if tr else None)
            times[n] = hit
            if n == prog_goal and hit is not None:
                state.set_start(hit)
            if stg["ordered"] and hit is not None:
                t_in = hit
        got = [times[n] for n in stg["goals"]]
        if all(t is not None for t in got):
            if stg["required"]:
                t_ref = max(t_ref, max(got))
        elif stg["required"] and stg["on_fail"] == "blocks":
            blocked = True
    return times


# ------------------------------------------------------------------------------------------------ hot contact (pure)
def _quat_R(q):
    return M._quat_R(q)


def _box_dist(p, pose7, center, half) -> float:
    R = _quat_R(pose7[3:7])
    c = [sum(R[i][k] * float(center[k]) for k in range(3)) + float(pose7[i]) for i in range(3)]
    d = [float(p[i]) - c[i] for i in range(3)]
    loc = [sum(R[k][i] * d[k] for k in range(3)) for i in range(3)]
    out = [max(0.0, abs(loc[i]) - float(half[i])) for i in range(3)]
    return math.sqrt(sum(v * v for v in out))


def finger_points(h: list, axis: int = 1) -> list[list[float]]:
    """A hand sample [x, y, z, qx, qy, qz, qw, opening] (stage frame; or just [x, y, z]) -> the TCP and the two
    finger points (the TCP +- half the opening along the TCP frame's `axis`)."""
    p = [float(v) for v in h[:3]]
    if len(h) < 8:
        return [p]
    R = _quat_R(h[3:7])
    w = float(h[7]) / 2.0
    ax = [R[i][axis] for i in range(3)]
    return [p, [p[i] + w * ax[i] for i in range(3)], [p[i] - w * ax[i] for i in range(3)]]


def hot_contacts(meta: dict, hands: list[dict] | None, trace: list[dict], state: State) -> list[dict]:
    """[{t, body, arm, d_mm}]: the first sample of each run of hand samples with a finger point within pad + margin of
    a hot body's (hot part's) box. Reads only; never stops anything."""
    hc = chain_cfg(meta).get("hot") or {}
    pad, margin = float(hc.get("pad_m", 0.010)), float(hc.get("margin_m", 0.003))
    axis = int(hc.get("finger_axis", 1))
    tr = sorted(trace or [], key=lambda s: float(s.get("t", 0.0)))
    if not tr or not hands:
        return []
    out, on = [], set()
    j = 0
    for h in sorted(hands, key=lambda s: float(s.get("t", 0.0))):
        t = float(h.get("t", 0.0))
        while j + 1 < len(tr) and float(tr[j + 1].get("t", 0.0)) <= t + 1e-9:
            j += 1
        objs = tr[j].get("obj") or {}
        for b, spec in state.bodies.items():
            q = objs.get(b)
            for arm in ("left", "right"):
                key = (b, arm)
                pose = h.get(arm)
                hit = None
                if q is not None and pose is not None and state.T(b, t) > state.t_touch:
                    center = spec.get("hot_center") or [0.0, 0.0, 0.0]
                    half = spec.get("hot_half") or spec.get("half") or [0.0, 0.0, 0.0]
                    d = min(_box_dist(p, q, center, half) for p in finger_points(pose, axis))
                    if d <= pad + margin:
                        hit = d
                if hit is not None and key not in on:
                    out.append({"t": round(t, 2), "body": b, "arm": arm, "d_mm": round(1e3 * hit, 1)})
                    on.add(key)
                elif hit is None:
                    on.discard(key)
    return out


def _local(p, pose7, center) -> list[float]:
    R = _quat_R(pose7[3:7])
    c = [sum(R[i][k] * float(center[k]) for k in range(3)) + float(pose7[i]) for i in range(3)]
    d = [float(p[i]) - c[i] for i in range(3)]
    return [sum(R[k][i] * d[k] for k in range(3)) for i in range(3)]


def axis_check(meta: dict, hands: list[dict] | None, trace: list[dict]) -> dict:
    """Report-only check of `hot.finger_axis` from the cell's own hand samples (box run checklist item 2, made a row
    field so no one has to look at a grasp by eye): at every hand sample whose TCP is within 20 mm of a state body's
    box with the fingers part-open (3-150 mm), for each TCP-frame axis 0 / 1 / 2 the two finger points (TCP +- half
    the opening) STRADDLE the body when, along one of the body's own axes, they sit on opposite sides at about its half
    size (-6 / +15 mm) and within its face (+5 mm) along the other two (a cube grasped near a corner can straddle on
    two axes: read the counts). -> {samples, straddle: [n0, n1, n2], axis: the configured axis, best: the axis with the most
    straddles (None: no grasp seen, or a tie), agrees: best == axis (None: no verdict)}. Temperature plays no part."""
    hc = chain_cfg(meta).get("hot") or {}
    axis = int(hc.get("finger_axis", 1))
    bodies = dict((chain_cfg(meta).get("state") or {}).get("bodies") or {})
    tr = sorted(trace or [], key=lambda s: float(s.get("t", 0.0)))
    n, cnt = 0, [0, 0, 0]
    if tr and hands and bodies:
        j = 0
        for h in sorted(hands, key=lambda s: float(s.get("t", 0.0))):
            t = float(h.get("t", 0.0))
            while j + 1 < len(tr) and float(tr[j + 1].get("t", 0.0)) <= t + 1e-9:
                j += 1
            objs = tr[j].get("obj") or {}
            for arm in ("left", "right"):
                pose = h.get(arm)
                if pose is None or len(pose) < 8 or not 0.003 <= float(pose[7]) <= 0.15:
                    continue
                for b, spec in bodies.items():
                    q = objs.get(b)
                    half = spec.get("half") or [0.0, 0.0, 0.0]
                    if q is None or _box_dist(pose[:3], q, [0.0, 0.0, 0.0], half) > 0.020:
                        continue
                    n += 1
                    for a in range(3):
                        _, pa, pb = finger_points(pose, a)
                        la, lb = _local(pa, q, [0.0, 0.0, 0.0]), _local(pb, q, [0.0, 0.0, 0.0])
                        if any(la[i] * lb[i] < 0
                               and all(float(half[i]) - 0.006 <= abs(v[i]) <= float(half[i]) + 0.015
                                       and all(abs(v[k]) <= float(half[k]) + 0.005 for k in range(3) if k != i)
                                       for v in (la, lb)) for i in range(3)):
                            cnt[a] += 1
                    break
    top = max(cnt)
    best = cnt.index(top) if top > 0 and cnt.count(top) == 1 else None   # a tie (a square section) decides nothing
    return {"samples": n, "straddle": cnt, "axis": axis, "best": best, "agrees": None if best is None else best == axis}


# ------------------------------------------------------------------------------------------------ start check (pure)
def start_check(meta: dict, st: dict, trace: list[dict] | None, kit: dict | None, state: State | None) -> dict:
    """{valid, condition, stage, t_start, checked, failed, why, harvested_from}: the start predicate on the first
    trace sample at or after settle_s. No such sample = invalid (the start cannot be shown)."""
    preds = start_predicates(meta, st)
    base = {"condition": st["condition"], "stage": st["stage"], "k": st["k"], "end": st["end"], "checked": len(preds),
            "harvested_from": st["harvested_from"]}
    tr = [s for s in sorted(trace or [], key=lambda s: float(s.get("t", 0.0))) if float(s.get("t", 0.0)) >= st["settle_s"] - 1e-9]
    if not tr:
        return {**base, "valid": False, "t_start": None, "failed": [],
                "why": f"{START_INVALID}: no trace sample at or after the {st['settle_s']} s settle"}
    snap = tr[0]
    failed = []
    for label, at in preds:
        try:
            ok = pred_ok(at, snap, nominal_kit(meta, kit), state)
        except Exception:  # noqa: BLE001 - an unreadable predicate is not satisfied
            ok = None
        if not ok:
            failed.append(label)
    return {**base, "valid": not failed, "t_start": float(snap.get("t", 0.0)), "failed": failed,
            "why": "" if not failed else f"{START_INVALID}: {', '.join(failed)}"[:300]}


def nominal_kit(meta: dict, kit: dict | None = None) -> dict:
    """`left_start` at a stage start measures from the nominal layout (un-jittered), not from the start layout."""
    items = {n: it for n, it in ((meta.get("layout") or {}).get("items") or {}).items() if isinstance(it, dict) and it.get("at")}
    return {**(kit or {}), "layout": {"items": items}}


# ------------------------------------------------------------------------------------------------ the report (pure)
def report(meta: dict, rows: list[list], times: dict, st: dict | None, t0: float | None, hot: list[dict],
           success: bool) -> dict:
    """The per-stage block (subgoals.stages; the lane row carries it): per goal reached + stage id, per stage credit,
    pass, latch time and duration, the weighted credit, full-chain success, the first failed stage and the run score
    (overseer ruling Dec 1: run score = 1/2 stage credit + 1/2 full-chain success; on a stage-start cell the success
    half is its window's success: a segment says nothing about the whole chain, so `chain_success` stays null)."""
    stg = window(meta, st)
    ok = {n: bool(v) for n, v in rows}
    hot_stage = set()
    t_lat = []
    for s in stg:
        ts = [times.get(g) for g in s["goals"]]
        t_lat.append(max(ts) if all(t is not None for t in ts) else None)
    for e in hot:   # the stage in progress at the contact: the first window stage not yet latched at that time
        for i, tl in enumerate(t_lat):
            if tl is None or tl > e["t"]:
                hot_stage.add(i)
                break
    credit_k = [0.0 if i in hot_stage else sum(1 for g in s["goals"] if ok.get(g)) / len(s["goals"]) for i, s in enumerate(stg)]
    passed = [int(c >= 1.0 - 1e-9) for c in credit_k]
    wsum = sum(s["weight"] for s in stg) or 1.0
    weights = [s["weight"] / wsum for s in stg]
    credit = sum(w * c for w, c in zip(weights, credit_k))
    t_end, dt, prev = [], [], (t0 if t0 is not None and math.isfinite(t0) else 0.0)
    for tl, p in zip(t_lat, passed):
        te = tl if (p and tl is not None) else None
        t_end.append(_r(te))
        dt.append(None if te is None else round(max(0.0, te - prev), 2))
        if te is not None:
            prev = te
    full = st is None
    gidx = {g: i for i, s in enumerate(stg) for g in s["goals"]}
    names = [n for n, _ in rows]
    ff = next((i + 1 for i, p in enumerate(passed) if not p), None)
    return {"of": len(stg), "ids": [s["id"] for s in stg], "style": "".join((s["style"] or "-")[:1] for s in stg),
            "weights": [round(w, 4) for w in weights], "required": [bool(s["required"]) for s in stg],
            "credit_k": [round(c, 4) for c in credit_k], "passed": passed, "credit": round(credit, 4),
            "chain_success": bool(success) if full else None, "success": bool(success),
            "run_score": round(0.5 * credit + 0.5 * float(bool(success)), 4),
            "first_failed": ff, "t_end": t_end, "dt": dt, "hot_stages": sorted(i + 1 for i in hot_stage),
            "goal_stage": [gidx.get(n) for n in names], "goal_reached": [int(ok.get(n, False)) for n in names],
            "start": 1 if full else int(st["k"]), "window": len(stg), "full_chain": full}


# ------------------------------------------------------------------------------------------------ the referee
def score(bench, meta: dict, kit: dict | None = None, track: dict | None = None) -> dict:
    """task gt.py's `score` for a chain-judged task (see the module doc). The dict family 9's referee returns
    (success, checks, subgoals, objects, kind) plus subgoals.stages, hot_contact, state, end_states and, on a stage-start
    cell, start_check."""
    from . import gt as G   # noqa: PLC0415

    st = start_of(meta, kit)
    stg = window(meta, st)
    names = [n for s in stg for n in s["goals"]]
    by = {g["name"]: g for g in goals(meta)}
    gs = [by[n] for n in names]
    trace = (track or {}).get(TRACE)
    hands = (track or {}).get(HANDS)
    flat, owner = [], {}
    for g in gs:
        for i, c in enumerate(g.get("checks") or []):
            nm = f"{g['name']}.{c.get('name') or c['kind'] + str(i)}"
            flat.append({**c, "name": nm})
            owner[nm] = g["name"]
    z = {k: v for k, v in (track or {}).items() if k not in (TRACE, HANDS)}
    base = G.score(bench, {"gt_cfg": {"checks": flat}}, kit, track=z) if flat else {"checks": [], "objects": {}}
    end: dict = {n: [] for n in names}
    for nm, ok in base.get("checks") or []:
        end[owner[nm]].append([nm.split(".", 1)[1], bool(ok)])
    out = judge(meta, kit, trace, hands, end)
    out["objects"] = base.get("objects") or {}
    return out


def judge(meta: dict, kit: dict | None, trace: list[dict] | None, hands: list[dict] | None, end: dict) -> dict:
    """The pure part of `score`: the trace, the hand samples and the end checks ({goal: [[check, ok], ...]}) -> the
    referee's dict (no `objects`)."""
    st = start_of(meta, kit)
    stg = window(meta, st)
    names = [n for s in stg for n in s["goals"]]
    tr = sorted(trace or [], key=lambda s: float(s.get("t", 0.0)))
    state = State(meta, kit, tr, st)
    sc = None
    t0 = -math.inf
    if st is not None:
        sc = start_check(meta, st, tr, kit, state)
        if sc.get("t_start") is not None:
            t0 = sc["t_start"]
    times = latch(meta, tr, kit, st, state, t0) if trace is not None else {n: None for n in names}
    hot = hot_contacts(meta, hands, tr, state) if state.bodies else []
    rows, detail = [], {}
    by = {g["name"]: g for g in goals(meta)}
    for n in names:
        g = by[n]
        latched = times.get(n) is not None and trace is not None
        ch = end.get(n) or []
        rows.append([n, bool(latched and all(v for _, v in ch))])
        detail[n] = {"at": _r(times.get(n)) if (g.get("at") or g.get("during") or g.get("record")) else None, "checks": ch}
        if g.get("record") and tr:   # what the judge compared: at the latch, else on the last sample
            tl = times.get(n)
            sm = next((x for x in tr if float(x.get("t", 0.0)) >= tl - 1e-9), tr[-1]) if tl is not None else tr[-1]
            detail[n]["record"] = record_at(g["record"], sm, tr, times, kit)
    stg_ok = {}
    for s in stg:
        stg_ok[s["id"]] = all(v for n, v in rows if n in s["goals"])
    success = bool(rows) and all(stg_ok[s["id"]] for s in stg if s["required"]) and not hot
    if sc is not None and not sc["valid"]:
        success = False
    in_order = next((i for i, (_, v) in enumerate(rows) if not v), len(rows))
    out = {"success": success, "checks": rows, "kind": "chain",
           "subgoals": {"of": len(rows), "reached": sum(1 for _, v in rows if v), "in_order": in_order,
                        "frac": round(in_order / len(rows), 4) if rows else 0.0,
                        "times": {n: _r(times.get(n)) for n in names}, "goals": detail, "trace": trace is not None}}
    if trace is not None:
        out["subgoals"]["trace_n"] = len(trace)
    out["subgoals"]["stages"] = report(meta, rows, times, st, t0 if st is not None else (float(tr[0]["t"]) if tr else 0.0),
                                       hot, success)
    out["hot_contact"] = {"n": len(hot), "events": hot[:40]}
    if state.bodies and hands:   # the finger-axis self-check (report-only; only where hands were sampled)
        out["hot_contact"]["axis_check"] = axis_check(meta, hands, tr)
    out["state"] = state.summary()
    out["end_states"] = end_states(stg, times, tr)
    if sc is not None:
        out["start_check"] = sc
    return out


def end_states(stg: list[dict], times: dict, tr: list[dict]) -> dict:
    """{stage id: the trace sample at its latch time} (object poses, joints): what harvest() copies into a start."""
    out = {}
    for s in stg:
        ts = [times.get(g) for g in s["goals"]]
        if not ts or any(t is None for t in ts):
            continue
        tl = max(ts)
        snap = next((x for x in tr if float(x.get("t", 0.0)) >= tl - 1e-9), None)
        if snap is not None:
            out[s["id"]] = {"t": snap.get("t"), "obj": snap.get("obj") or {}, "joint": snap.get("joint") or {}}
    return out


# ------------------------------------------------------------------------------------------------ the monitor
def monitor_class(T):
    """family 9's TraceGT (tasks.kit.multistep.monitor_class) + this module's names, and both hands at every 10 Hz
    sample when the hot rule is on. Reads the simulator only; writes nothing the routine reads."""
    Base = M.monitor_class(T)

    class ChainGT(Base):
        def __init__(self, spec, bench, stask, policy, meta):
            super().__init__(spec, bench, stask, policy, meta)
            self._objs, self._joints = trace_names(meta)
            self._state_pairs = state_names(meta)   # machine STATE channels (empty: the family-9 sample as before)
            self._hands: list = []
            self._hand_on = hands_wanted(meta)
            self._zmax[HANDS] = self._hands

        def _hand(self, t: float) -> dict:
            import numpy as np   # noqa: PLC0415
            from openyam_bench.geometry import Pose   # noqa: PLC0415

            h: dict = {"t": round(float(t), 3)}
            try:
                st = self.bench.state   # the streamed state (no fresh request per sample: the monitor adds no load)
            except Exception as e:  # noqa: BLE001 - recorded; a missing sample is never invented
                self._err("hand", e)
                return h
            for side in ("left", "right"):
                try:
                    a = getattr(st, side)
                    tcp = getattr(a, "tcp", None)   # openyam_bench ArmState.tcp: a world-frame Pose
                    if tcp is None:
                        continue
                    Tm = self.S_W @ np.asarray(Pose.from_list(tcp.to_list()).matrix, float)
                    p7 = [round(float(v), 5) for v in Pose.from_matrix(Tm).to_list()]
                    h[side] = [*p7, round(float(a.gripper.width), 5)]   # the opening (2 x GripperState.position)
                except Exception as e:  # noqa: BLE001
                    self._err("hand", e)
            return h

        def _snap(self, t: float) -> dict:
            """family 9's sample; with machine-state channels, ONE machine.list read fills both the joints and the
            `state` block {"m/attr": value} (lot L3's sample_state)."""
            if not self._state_pairs:
                return super()._snap(t)
            from .labdev.common import sample_state   # noqa: PLC0415

            joints, self._joints = self._joints, []
            try:
                s = super()._snap(t)   # the object poses only
            finally:
                self._joints = joints
            s["state"] = {}
            try:
                ms = {m["id"]: m for m in self.bench._l.run(self.bench.aio._t.request("machine.list"))}
                for mid, j in self._joints:
                    v = ((ms.get(mid) or {}).get("joints") or {}).get(j)
                    if v is not None:
                        s["joint"][f"{mid}/{j}"] = round(float(v), 5)
                s["state"] = sample_state(ms, self._state_pairs)
            except Exception as e:  # noqa: BLE001 - recorded; a state predicate then reads None (not reached)
                self._err("trace_state", e)
            return s

        def sample(self, t: float, station_objects=()) -> dict:
            e = super().sample(t, station_objects)
            if self._hand_on:
                self._hands.append(self._hand(t))
            return e

        def info(self) -> dict:
            out = super().info()
            out["trace"]["hands"] = len(self._hands)
            if self._state_pairs:
                out["trace"]["state"] = [f"{m}/{a}" for m, a in self._state_pairs]
            return out

    return ChainGT


# ------------------------------------------------------------------------------------------------ the teacher
def routine_window(meta: dict, st: dict | None, routine_names: list[str]) -> tuple[int, int]:
    """(first, end) indexes (end exclusive) of the teacher's stages a cell runs: all of them, or the start's
    routine_from..routine_to (by name; else the same indexes as the judge's stages when the counts match)."""
    n = len(routine_names)
    if st is None:
        return 0, n
    same = n == len(stage_list(meta))
    a = routine_names.index(st["routine_from"]) if st.get("routine_from") else (st["k"] - 1 if same else None)
    if a is None:
        raise ValueError(f"stage start {st['condition']}: routine_from is needed ({n} teacher stages, "
                         f"{len(stage_list(meta))} judge stages)")
    b = routine_names.index(st["routine_to"]) + 1 if st.get("routine_to") else (st["end"] if same else n)
    return a, b


def make_chain():
    """family 9's chain teacher (multistep.make_chain) that, on a stage-start cell, starts at its window's first
    stage (the earlier stages are the authored layout) and ends after its last."""
    Base = M.make_chain()

    class Chain(Base):
        def setup(self, kit: dict) -> None:
            st = start_of(self.meta, kit)
            self.stop_at = len(self.subs)
            if st is not None:
                a, self.stop_at = routine_window(self.meta, st, self.stage_names)
                self.done |= set(range(a))
            super().setup(kit)

        def run(self, ex) -> dict:
            stop = getattr(self, "stop_at", len(self.subs))
            if stop >= len(self.subs):
                return super().run(ex)
            # a window: the base loop over the window's stages only (the later stages are not this cell's)
            self.ex = ex
            self.events = []
            action, self.next_action = self.next_action, None
            self.cur_action = action
            for i in range(stop):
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


def __getattr__(name):   # tasks.kit.chainjudge:Chain (lazy: the lab tree only on the box)
    if name == "Chain":
        cls = make_chain()
        globals()["Chain"] = cls
        return cls
    raise AttributeError(name)


# ------------------------------------------------------------------------------------------------ authoring (pure)
def _zyx_deg(q) -> tuple[float, float, float]:
    """pose7 quaternion [qx, qy, qz, qw] -> (yaw, pitch, roll) degrees, Z-Y-X (tasks.kit.layout's yaw then rpy)."""
    x, y, z, w = (float(v) for v in q)
    yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    pitch = math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x))))
    roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    return math.degrees(yaw), math.degrees(pitch), math.degrees(roll)


def harvest(meta: dict, result_gt: dict, stage_id: str, run_ref: str, items: list[str] | None = None) -> dict:
    """A `start:K<j>` layout condition copied from a full-chain run's real end state at stage j-1 (families.md section 3
    guard 1): result_gt = that run's referee dict (result.json `gt`), stage_id = stage j-1's id. -> {"items": {name:
    {"at", "yaw_deg", "rpy_deg"?}}, "joints_at": {...}, "harvested_from": [run_ref]}: paste `items` into
    layout.conditions.<start>, `joints_at` and `harvested_from` into gt_cfg.chain.starts.<start>. No jitter is added:
    a start is never placed more precisely than the run left it."""
    es = (result_gt.get("end_states") or {}).get(stage_id)
    if not es:
        raise ValueError(f"no end state for stage {stage_id!r} in this result (the stage never latched)")
    lay_items = set(((meta.get("layout") or {}).get("items") or {}).keys())
    out = {}
    for n, p in sorted((es.get("obj") or {}).items()):
        if n not in lay_items or (items is not None and n not in items):
            continue
        yaw, pitch, roll = _zyx_deg(p[3:7])
        it = {"at": [round(float(v), 5) for v in p[:3]], "yaw_deg": round(yaw, 3)}
        if abs(pitch) > 0.5 or abs(roll) > 0.5:
            it["rpy_deg"] = [round(roll, 3), round(pitch, 3), 0.0]
        out[n] = it
    return {"items": out, "joints_at": dict(es.get("joint") or {}), "harvested_from": [run_ref]}


def layout_snapshot(lay: dict, joints_at: dict | None = None, t: float = SETTLE_S) -> dict:
    """A trace-like sample of an authored layout (tasks.kit.layout's output; orient [w, x, y, z] -> pose7)."""
    obj = {}
    for n, it in (lay.get("items") or {}).items():
        if it.get("absent") or not it.get("at"):
            continue
        w, x, y, z = it.get("orient") or [1.0, 0.0, 0.0, 0.0]
        obj[n] = [*[float(v) for v in it["at"]], float(x), float(y), float(z), float(w)]
    return {"t": t, "obj": obj, "joint": {k: float(v) for k, v in (joints_at or {}).items()}}


def layout_check(task: dict, condition: str, seed: int = 960000) -> dict:
    """Authoring gate (CPU): a start's authored layout at `seed` against its start predicate (and the state it writes).
    Joint predicates without a `joints_at` value are `boot_only` (checked on the box at the start check)."""
    from . import layout as kit_layout   # noqa: PLC0415

    st = starts(task).get(condition)
    if st is None:
        raise ValueError(f"{task.get('id')}: {condition!r} is not a stage start (gt_cfg.chain.starts)")
    kit = {"tid": task.get("id"), "seed": seed, "condition": condition}
    lay = kit_layout(task, condition, seed)
    # the joints the start drives (layout.conditions.<c>.joints {target}) where `joints_at` names none: the drive target
    ja = {k: float(v["target"]) for k, v in (lay.get("joints") or {}).items() if isinstance(v, dict) and _num(v.get("target"))}
    snap = layout_snapshot(lay, {**ja, **st["joints_at"]})
    state = State(task, kit, [snap], st)
    failed, boot_only = [], []
    for label, at in start_predicates(task, st):
        if at.get("kind") == "joint" and f"{at['machine']}/{at['joint']}" not in snap["joint"]:
            boot_only.append(label)
            continue
        if at.get("kind") == STATE_KIND:   # machine state exists only on the box (the device's behaviour runs there)
            boot_only.append(label)
            continue
        try:
            ok = pred_ok(at, snap, nominal_kit(task, kit), state)
        except Exception:  # noqa: BLE001
            ok = None
        if not ok:
            failed.append(label)
    return {"condition": condition, "seed": seed, "ok": not failed, "failed": failed, "boot_only": boot_only,
            "harvested": bool(st["harvested_from"])}


def check(task: dict) -> list[str]:
    """Authoring errors of a chain-judged task's gt_cfg (empty = fine)."""
    if not judged(task):
        return ["not chain-judged: gt_cfg needs `goals` and a `chain` block"]
    errs = []
    gs = goals(task)
    names = [g.get("name") for g in gs]
    if len(set(names)) != len(names) or not all(names):
        errs.append("goals: every goal needs a unique name")
    for g in gs:   # a goal named like the program clock refs: fine only when it IS that clock event (chain 2's style)
        n = g.get("name")
        if n in ("program_start", "program_end") and (g.get("at") or {}).get("kind") != "program":
            errs.append(f"goal {n}: the name is reserved (a `during` from / to {n} reads the state model's program "
                        "clock, not this goal): rename it, or make it {kind: program} itself")
    if not 2 <= len(gs) <= 80:
        errs.append(f"goals: {len(gs)} (a chain has 2-80 goals)")
    sl = stage_list(task)
    seen = []
    for g in gs:   # a stage's goals are contiguous
        sid = str(g.get("stage") or g["name"])
        if seen and sid != seen[-1] and sid in seen:
            errs.append(f"stage {sid}: its goals must be contiguous in gt_cfg.goals")
        seen.append(sid)
    gw = [g.get("weight") for g in gs]
    if any(w is not None for w in gw):
        if any(w is None or not _num(w) or w <= 0 for w in gw):
            errs.append("weights: give every goal a positive weight, or none (stage weights / equal)")
        elif abs(sum(float(w) for w in gw) - 1.0) > 0.011:
            errs.append(f"weights: the goals' weights sum to {round(sum(float(w) for w in gw), 4)}, not 1.00")
    facts = chain_cfg(task).get("stages") or {}
    ids = [s["id"] for s in sl]
    for sid, f in facts.items():
        if sid not in ids:
            errs.append(f"chain.stages.{sid}: no goal has stage {sid!r}")
        if f.get("style") is not None and f["style"] not in STYLES:
            errs.append(f"chain.stages.{sid}: style {f['style']!r} not in {STYLES}")
        if f.get("on_fail", "blocks") not in ON_FAIL:
            errs.append(f"chain.stages.{sid}: on_fail {f.get('on_fail')!r} not in {ON_FAIL}")
    if not any(s["required"] for s in sl):
        errs.append("no required stage: chain success would be empty")
    for g in gs:
        at = g.get("at")
        if at and at.get("kind") not in AT_KINDS:
            errs.append(f"goal {g.get('name')}: at.kind {at.get('kind')!r} not in {AT_KINDS}")
        d = g.get("during")
        if d is not None:
            for k in ("from", "to"):
                ref = d.get(k, "program_start" if k == "from" else "program_end")
                if ref not in ("program_start", "program_end") and ref not in names:
                    errs.append(f"goal {g['name']}: during.{k} {ref!r} is not a goal or program_start / program_end")
                elif ref in names and names.index(ref) > names.index(g["name"]):
                    errs.append(f"goal {g['name']}: during.{k} {ref!r} comes after it")
            if not d.get("all"):
                errs.append(f"goal {g['name']}: during.all is empty")
            for p in d.get("all") or []:
                if p.get("kind") not in AT_KINDS:
                    errs.append(f"goal {g['name']}: during predicate kind {p.get('kind')!r} not in {AT_KINDS}")
    for g in gs:
        rc = g.get("record")
        if rc is None:
            continue
        fs = rc.get("fields") or {}
        if not fs:
            errs.append(f"goal {g.get('name')}: record.fields is empty")
        for f in fs:
            if f not in (rc.get("slots") or {}):
                errs.append(f"goal {g.get('name')}: record field {f!r} has no slot")
            if f not in (rc.get("truth") or {}):
                errs.append(f"goal {g.get('name')}: record field {f!r} has no truth (a value or {{'kit': 'a.b'}})")
            rd = (rc.get("reading") or {}).get(f)
            if rd and not rd.get("truth") and (rd.get("at_goal") not in names or
                                               "/" not in str(rd.get("joint") or rd.get("state") or "")):
                errs.append(f"goal {g.get('name')}: record reading {f!r} needs joint 'm/j' (or state 'm/attr') and "
                            "at_goal (a goal)")
            elif rd and rd.get("at_goal") in names and names.index(rd["at_goal"]) > names.index(g["name"]):
                errs.append(f"goal {g.get('name')}: record reading {f!r} is measured at a later goal")
        if not rc.get("tags"):
            errs.append(f"goal {g.get('name')}: record.tags is empty")
    def _state_pred_errs(where, p):
        if p.get("kind") == STATE_KIND and not (p.get("machine") and p.get("attr") and
                                                 any(k in p for k in ("eq", "in", "min", "max"))):
            errs.append(f"{where}: labdev_state needs machine, attr and eq | in | min / max")
    for g in gs:
        if g.get("at"):
            _state_pred_errs(f"goal {g.get('name')}", g["at"])
        for p in (g.get("during") or {}).get("all") or []:
            _state_pred_errs(f"goal {g.get('name')} during", p)
    if not gs or not gs[-1].get("checks"):
        errs.append("the last goal needs end `checks` (the job's end state is read from the world)")
    stt = chain_cfg(task).get("state") or {}
    pg = (stt.get("program") or {})
    if pg and pg.get("start") not in names:
        errs.append(f"state.program.start {pg.get('start')!r} is not a goal")
    if pg and pg.get("length_s") is None:
        errs.append("state.program.length_s: a number or a [lo, hi] band (seconds of sim time)")
    if pg.get("furnace_cool") and pg.get("furnace_cool_s") is None:
        errs.append("state.program.furnace_cool: state the compressed cool time furnace_cool_s (a number or a [lo, hi] "
                    "band: setpoint -> t_touch inside the shut furnace, sim seconds)")
    fc = pg.get("furnace_cool_s")
    if fc is not None and not ((_num(fc) and fc > 0) or (isinstance(fc, (list, tuple)) and len(fc) == 2
                                                         and all(_num(v) and v > 0 for v in fc) and fc[0] <= fc[1])):
        errs.append(f"state.program.furnace_cool_s {fc!r}: a positive number or a [lo, hi] band")
    for g in gs:
        for where, v in (("dwell_s", g.get("dwell_s")), ("at.dwell_s", (g.get("at") or {}).get("dwell_s"))):
            if v is None:
                continue
            if not (_num(v) and v > 0):
                errs.append(f"goal {g.get('name')}: {where} {v!r} must be a positive number of seconds")
            elif not g.get("at") or g.get("during") or g.get("record"):
                errs.append(f"goal {g.get('name')}: {where} needs a plain `at` goal (not during / record)")
    for b, spec in (stt.get("bodies") or {}).items():
        if not (isinstance(spec.get("half"), list) and len(spec["half"]) == 3):
            errs.append(f"state.bodies.{b}: half [x, y, z] (m) is needed for the hot rule")
    if stt.get("bodies") and not (stt.get("furnace") or {}).get("region"):
        errs.append("state.furnace.region is needed for the bodies to heat")
    conds = task.get("conditions") or []
    lay_c = ((task.get("layout") or {}).get("conditions") or {})
    rnames = [s.get("name") for s in (((task.get("routine_cfg") or {}).get("chain") or {}).get("stages") or [])]
    for c, v in (chain_cfg(task).get("starts") or {}).items():
        if not str(c).startswith("start:"):
            errs.append(f"start {c}: name it start:K<j>")
        if v.get("stage") not in ids:
            errs.append(f"start {c}: stage {v.get('stage')!r} is not a stage")
        elif ids.index(v["stage"]) == 0 and v.get("to") in (None, ids[-1]):
            errs.append(f"start {c}: the first stage to the end is the full chain (nominal); a head segment needs `to`")
        if v.get("to") is not None and (v["to"] not in ids or (v.get("stage") in ids and ids.index(v["to"]) < ids.index(v["stage"]))):
            errs.append(f"start {c}: to {v.get('to')!r} must be a stage at or after its stage")
        if c not in conds:
            errs.append(f"start {c}: not in task.json conditions (append it after the existing ones)")
        if c not in lay_c:
            errs.append(f"start {c}: no layout.conditions.{c} (the start layout)")
        for k in ("routine_from", "routine_to"):
            if v.get(k) and v[k] not in rnames:
                errs.append(f"start {c}: {k} {v[k]!r} is not a routine_cfg.chain stage")
        if not v.get("routine_from") and rnames and len(rnames) != len(ids):
            errs.append(f"start {c}: routine_from is needed ({len(rnames)} teacher stages vs {len(ids)} judge stages)")
        for p in v.get("extra") or []:
            if p.get("kind") not in AT_KINDS:
                errs.append(f"start {c}: extra predicate kind {p.get('kind')!r} not in {AT_KINDS}")
    return errs


# ------------------------------------------------------------------------------------------------ the judged record
def _kit_value(kit: dict | None, path: str):
    v = kit or {}
    for k in str(path).split("."):
        if not isinstance(v, dict) or k not in v:
            return None
        v = v[k]
    return v


def _truth(spec, kit: dict | None):
    """A field's truth: a literal, or {"kit": "a.b"} (the seed's own value in the cell's params.kit: the world as built)."""
    return _kit_value(kit, spec["kit"]) if isinstance(spec, dict) and "kit" in spec else spec


def record_at(rc: dict, snap: dict, trace: list[dict], times: dict, kit: dict | None) -> dict:
    """A goal's `record` block on one trace sample (tier A: value tags in record slots; the routine "writes" by placing a
    tag, which is world state the judge reads):

        "record": {"fields": {"<f>": {"count": c, "res": r} | {"equals": true}},
                   "slots": {"<f>": <region>},                 # where the routine places the tag of its record of f
                   "tags": {"<tag object>": <value>},          # what each tag says
                   "truth": {"<f>": <value> | {"kit": "a.b"}}, # the world's truth (seed value from params.kit)
                   "reading": {"<f>": {"joint": "m/j", "at_goal": "<goal>", "scale": 1, "offset": 0}
                                      | {"truth": true}}}       # the device reading the judge's trace captured at the
                                                                # measuring goal's latch (default: the truth: no device)
    -> record_check's {ok, fields} (+ the record, reading and truth it compared)."""
    objs = snap.get("obj") or {}
    rec = {}
    for f, reg in (rc.get("slots") or {}).items():
        inside = [tg for tg in (rc.get("tags") or {}) if objs.get(tg) is not None and
                  M._in_region(objs[tg][:3], reg, objs.get((reg or {}).get("frame")) if (reg or {}).get("frame") else None)]
        rec[f] = (rc["tags"][inside[0]] if len(inside) == 1 else None)   # none, or two tags in one slot: not recorded
    truth = {f: _truth(v, kit) for f, v in (rc.get("truth") or {}).items()}
    reading = {}
    for f in (rc.get("fields") or {}):
        rd = (rc.get("reading") or {}).get(f) or {"truth": True}
        if rd.get("truth"):
            reading[f] = truth.get(f)
            continue
        t = times.get(rd.get("at_goal"))
        if t is None:
            reading[f] = None   # the measuring event never happened: never measured
            continue
        sm = next((x for x in trace if float(x.get("t", 0.0)) >= t - 1e-9), None)
        if rd.get("state"):   # a device reading from machine STATE (balance reading_g, ...): the trace's state block
            q = ((sm or {}).get("state") or {}).get(rd["state"])
            if q is not None and not _num(q):
                reading[f] = q   # a non-numeric state (a display text, a program state) compares as is
                continue
        else:
            q = ((sm or {}).get("joint") or {}).get(rd["joint"])
        reading[f] = None if q is None else float(rd.get("scale", 1.0)) * float(q) + float(rd.get("offset", 0.0))
    out = record_check(rec, reading, truth, rc.get("fields") or {})
    return {**out, "record": rec, "reading": {k: _r(v, 5) if _num(v) else v for k, v in reading.items()}, "truth": truth}


def record_check(record: dict | None, reading: dict, truth: dict, spec: dict) -> dict:
    """The judged record (families.md section 3, "Record stages against the world"): per field, the routine's record
    (the record device's stored entry, or the value tag in a record slot: WORLD state the judge reads, never a message
    from the routine) must equal the device reading the judge's monitor captured at the measuring event within one
    display count, AND that reading must equal the world's truth within the device's resolution. spec: {field:
    {"count": display count, "res": resolution} | {"equals": true}}. -> {ok, fields: {field: [ok, why]}}. A field never
    measured (no reading) or never recorded fails. Reads all three; writes none: nothing flows back to the routine."""
    rec = record if isinstance(record, dict) else {}
    out = {}
    for f, sp in sorted(spec.items()):
        if f not in rec or rec[f] is None:
            out[f] = [False, "not recorded"]
            continue
        if reading.get(f) is None:
            out[f] = [False, "never measured (no device reading at a measuring event)"]
            continue
        if truth.get(f) is None:
            out[f] = [False, "no truth (the world could not be read)"]
            continue
        v, r, t = rec[f], reading[f], truth[f]
        if sp.get("equals") or isinstance(t, (str, bool)):
            good = v == r and r == t
            out[f] = [good, "" if good else ("record differs from the reading" if v != r else "reading differs from the truth")]
            continue
        try:
            v, r, t = float(v), float(r), float(t)
        except (TypeError, ValueError):
            out[f] = [False, "not a number"]
            continue
        cnt, res = float(sp.get("count") or 0.0), float(sp.get("res") or 0.0)
        if not (math.isfinite(v) and abs(v - r) <= cnt + 1e-12):
            out[f] = [False, f"record off the reading by {abs(v - r):.4g} (one count {cnt:.4g})"]
        elif abs(r - t) > res + 1e-12:
            out[f] = [False, f"reading off the truth by {abs(r - t):.4g} (resolution {res:.4g})"]
        else:
            out[f] = [True, ""]
    return {"ok": bool(out) and all(v[0] for v in out.values()), "fields": out}
