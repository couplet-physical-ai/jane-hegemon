"""floor.escalation: the floor hook plus a Jane trigger that confidence cannot hide (lineage 3+, D32, D36).

    "hooks": ["floor.escalation:make_hook"]      (stage/round.py swaps it in when the exam has
                                                   "escalation_triggers": ["repeat_family"])

Lineages 1-2 reached Jane realtime only through Jev's own answer (GIVE_UP, p < escalate_below, Jev out; an accept in
accept_band). Jev answers confidently wrong: RETRY_STAGE at p 0.86-0.88 on a geometric failure that retrying does not
fix, so Jane was asked about 5 times in 84 day shifts (D25). And most failure decisions never reach Jev at all: the
fast layer (L1, the library) settled 13 of 16 in lineage 1. This subclass adds one decide trigger:

- `repeat`: the harness setting `escalation.repeat_family_after` = N (int; 0 = off, the default when absent). At a
  decide that Jev answered (D32) OR that L1 settled while L2 is on (D36), when the attempt just failed is attempt >= N
  and its failure family equals the previous attempt's, Jane is asked even though Jev or L1 is confident. Family =
  veil.logs.failure_kind (the routine's own failure text, scrubbed, numbers stripped: the clustering key Jane sees at
  night). `max_calls_per_shift` still caps every call (Realtime.ask skips with "budget" and the first answer stands).

The L1 path (D36). CrystalSupervisor's L1 branch has already logged its call record, may have run the reflex's `pre`
motion (it cannot be undone; att["reflex_pre"] keeps its record) and has set `_pending_reflex` (the recovery code that
runs after the back-off) and `_skip_back_off`. Then:
- Jane not asked or the ask not sent (budget, Veil filter, no key): no record, L1's answer and its side effects stand
  exactly; Realtime counts the skip (`realtime_skipped`).
- Jane sent but failed (error, timeout, unparseable): the Jane record is kept (it was a call); L1's answer stands.
- Jane answered the same step as L1: L1's pending recovery and skip_back_off stand (Jane agreed with that step).
- Jane answered another step: the pending recovery is dropped and skip_back_off cleared (the next attempt gets the
  normal back-off and Jane's step, never L1's recovery code for a step that was not taken); the returned act's
  `reflex` is None. The Jane record carries `l1: {action, reflex}` (what L1 had chosen) either way.

Records: Jane records from this trigger carry `trigger: "repeat"` and `asked_after` = the src of the answer Jane was
asked after ("l1" or "l2"). With the trigger on, every Jane decide record carries `asked_after` (also the Jev-answer
triggers), so veil.logs keeps a re-asked decision on the same next attempt and marks the replaced answer
(`replaced_by`). With the setting at 0 (or absent) every decide is exactly FloorSupervisor's.

Would-defer accounting (D43, lineage 3+: this module is loaded only under the lineage-3 exam key, for every shift,
L2 on or off). Every question put to the library (`_timed`: monitor, decide, accept, hold) is tallied by kind with
whether the library answered it confidently. An answer is "unsure" when L2 on would hand it to Jev: no answer (None)
or not confident, by crystal.py's own tests (monitor/hold: `confident` falsy; decide/accept: `confident` False, absent =
confident). With L2 off crystal applies the unsure answer as L1 and records no `confident` anywhere; this tally is
the only place it is seen. after_policy adds to hook_results["crystal"]: l1_answers / l1_unsure / l1_none = monitor +
decide questions, the unsure ones, and the unanswered ones among those (D43 counts these two kinds), and l1_kinds =
{kind: [asked, unsure]} for all four. It never changes a decision, and Jane asks fired by the repeat trigger are
not library answers, so they are never counted. stage.lanes.build_row carries l1_answers / l1_unsure onto the row;
the lineage-3 night's defer gate (exam night.defer_gate) compares them between the two libraries of a rehearsal.

First-time tasks (D44, lineage 3+). A first-time episode (spec floor.ft_task, a T<nnn> task) has no entry in the
supervisor's TASK_TEXT and its id must never reach Jane. Jane's messages are built by floor/realtime.py (frozen) from
`S.TASK_TEXT.get(task, task)` (the `procedure`) and `station_name(task, bench)` (the `station`), called from hook.py
(frozen) and from this module. So, for that task only, the hook installs (process-local, keyed by the task id) the
compiler's Veil-checked work order (spec floor.work_order) as its TASK_TEXT (Jev's prompt reads it too) and the
task's own station label (spec ft_station, from task.json station_label via tasks.kit.base_episode; Veil-linted, else
"the work cell") as its station: "<label>, bench N". P4a messages are byte-identical. Fail closed: a first-time
message that still carries the task id, or an episode whose work order is missing or fails the Veil lint, is never
sent to Jane (skipped "filtered", like the Veil filter in Realtime.ask).

The bench cameras' sensor model v2 (D45, lineage 3+). The spec's floor.camera.model is "usb-v1" unless the round put
"usb-v2" there (stage/round.py exam_hooks, from the exam key veil.camera_model). With "usb-v2" `_camera` runs
veil/camera2.py on the raw frames instead of veil/camera.py, at the same point (before any sensing fault), keyed the
same way (cell key, camera, frame index); a frame v2 fails on goes through v1 instead (never raw) and is counted:
hook_results["crystal"]["camera"] = {model, v2_errors}, only when v2 is on. Any other model: FloorSupervisor's.

It is a separate module, not an edit of floor/hook.py, because hook.py / realtime.py are frozen into the lineage-2
exam digest.
"""
from __future__ import annotations

import json
import logging
import re

from veil import camera2 as CAM2   # numpy / PIL only inside apply(): importable everywhere (the box's import check)
from veil.core import lint, scrub_obj, scrub_text
from veil.logs import failure_kind

from . import hook as H
from . import realtime as R

log = logging.getLogger("jane.floor")

REPEAT_WHY = "the same failure came back on attempt {n}, though Jev still suggests a step"
REPEAT_WHY_L1 = "the same failure came back on attempt {n}, though the robot's own routine still suggests a step"
_ASKED = ": the robot asked for help."   # decide_message's lead for a reason it has no words for ("repeat")
L1_KINDS = ("monitor", "decide", "accept", "hold")
DEFER_KINDS = ("monitor", "decide")       # what l1_answers / l1_unsure count (D43)


def l1_unsure(kind: str, r) -> bool:
    """Would L2 on hand this library answer to Jev? crystal.py's tests: no answer, or monitor/hold not `confident`
    (absent = unsure), decide/accept `confident` False (absent = confident)."""
    if not isinstance(r, dict):
        return True
    if kind in ("monitor", "hold"):
        return not r.get("confident")
    return not r.get("confident", True)


def make_hook(spec: dict):
    return RepeatFloorSupervisor(spec)


# ---------------------------------------------------------------------------------------------- first-time tasks (D44)
FT_TID_RE = re.compile(r"^T\d{3,4}$")   # tasks/tid.py TID_RE (floor/ ships to the box without tasks/tid.py)
FT_STATION_FALLBACK = "the work cell"


def ft_task(spec: dict) -> str | None:
    """The first-time task id of an episode (floor.ft_task, else a T<nnn> `task`), or None (P4a and its family)."""
    t = str((spec.get("floor") or {}).get("ft_task") or spec.get("task") or "")
    return t if FT_TID_RE.match(t) else None


def ft_mentions(text: str, tid: str) -> bool:
    """Does `text` name the task id (any case, not inside a longer token)?"""
    return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(tid)}(?![0-9])", str(text), re.IGNORECASE))


def ft_clean(text, tid: str) -> str | None:
    """`text` stripped, or None when it is empty, fails the Veil lint or names the task id."""
    t = str(text or "").strip()
    if not t or lint(t, where="first-time text") or ft_mentions(t, tid):
        return None
    return t


def install_ft_text(tid: str, procedure: str | None, station: str | None) -> None:
    """What floor/realtime's messages say for first-time task `tid`: `procedure` as its S.TASK_TEXT and `station` as
    its station (realtime.station_name, wrapped once; every other task goes to the original, unchanged)."""
    if procedure:
        H.S.TASK_TEXT[tid] = procedure
    st = station or FT_STATION_FALLBACK
    cur = R.station_name
    if getattr(cur, "_ft", None) is not None:
        cur._ft[tid] = st
        return
    orig = cur

    def station_name(task: str, bench: int = 2) -> str:
        label = station_name._ft.get(task)
        return orig(task, bench) if label is None else f"{label}, bench {bench}"

    station_name._ft = {tid: st}
    R.station_name = station_name


def repeat_after(s: dict) -> int:
    try:
        return max(0, int(s.get("repeat_family_after") or 0))
    except (TypeError, ValueError):
        return 0


def repeat_trigger(s: dict, attempts: list) -> str | None:
    """-> "repeat" when the last attempt is attempt >= repeat_family_after (> 0) and failed in the same family as the
    attempt before it; else None."""
    n_after = repeat_after(s)
    if n_after <= 0 or len(attempts) < 2:
        return None
    cur, prev = attempts[-1], attempts[-2]
    if cur.get("success") or prev.get("success"):
        return None
    n = int(cur.get("n") or len(attempts))
    if n < n_after:
        return None
    return "repeat" if failure_kind(cur.get("reason") or "") == failure_kind(prev.get("reason") or "") else None


def l1_message(text: str, n, l1: dict) -> str:
    """realtime.decide_message's text for a decision L1 settled: the lead says the robot's own routine still suggests a
    step, and the `jev` block (Jev was not asked) becomes `fast_layer`, the step L1 chose. Raises ValueError when the
    message is not in decide_message's layout (lead, state JSON, reply spec), so the caller fails open to L1."""
    parts = text.split("\n\n", 2)
    if len(parts) != 3 or _ASKED not in parts[0]:
        raise ValueError("decide_message layout changed")
    state = json.loads(parts[1])
    if not isinstance(state, dict) or "jev" not in state:
        raise ValueError("decide_message has no jev block")
    rid = l1.get("reflex")
    block = scrub_obj({"answer": l1.get("action"), "recovery": rid if rid and not lint(str(rid)) else None,
                       "confident": True})
    out = {("fast_layer" if k == "jev" else k): (block if k == "jev" else v) for k, v in state.items()}
    lead = parts[0].replace(_ASKED, ": " + REPEAT_WHY_L1.format(n=n) + ".", 1)
    return lead + "\n\n" + json.dumps(out, indent=1, ensure_ascii=False) + "\n\n" + parts[2]


class RepeatFloorSupervisor(H.FloorSupervisor):
    def __init__(self, spec: dict):
        super().__init__(spec)
        self.ft_tid = ft_task(spec)
        self.ft_block = False
        if self.ft_tid is not None:
            procedure = ft_clean((spec.get("floor") or {}).get("work_order"), self.ft_tid)
            station = ft_clean(spec.get("ft_station"), self.ft_tid)
            self.ft_block = procedure is None   # no clean work order: Jane is never asked in this episode
            if self.ft_block:
                log.warning("first-time episode without a clean work order: Jane will not be asked")
            install_ft_text(self.ft_tid, procedure, station)

    def _ask_jane(self, ex, text: str, images: list, allowed, moment: str) -> dict:
        if self.ft_tid is not None and self.rt is not None and (self.ft_block or ft_mentions(text, self.ft_tid)):
            self.rt.skips["filtered"] = self.rt.skips.get("filtered", 0) + 1
            self.rt.violations.append({"moment": moment, "words": ["(task id)" if not self.ft_block else "(work order)"]})
            return {"sent": False, "ok": False, "skipped": "filtered", "latency_ms": 0.0, "usd": 0.0, "_text": None}
        return super()._ask_jane(ex, text, images, allowed, moment)

    # ------------------------------------------------------------------ would-defer accounting (D43)
    def _timed(self, fn, *a, **k):
        r = super()._timed(fn, *a, **k)
        try:
            kind = next((x for x in L1_KINDS if fn == getattr(self.lib, x, None)), None)
            if kind is not None:
                t = self.__dict__.setdefault("l1_tally", {x: [0, 0, 0] for x in L1_KINDS})   # asked, unsure, none
                t[kind][0] += 1
                if l1_unsure(kind, r):
                    t[kind][1] += 1
                    t[kind][2] += r is None
        except Exception as e:  # noqa: BLE001 - accounting never touches a decision
            log.debug("l1 tally: %r", e)
        return r

    def l1_counts(self) -> dict:
        t = self.__dict__.get("l1_tally") or {x: [0, 0, 0] for x in L1_KINDS}
        return {"l1_answers": sum(t[x][0] for x in DEFER_KINDS), "l1_unsure": sum(t[x][1] for x in DEFER_KINDS),
                "l1_none": sum(t[x][2] for x in DEFER_KINDS), "l1_kinds": {x: t[x][:2] for x in L1_KINDS}}

    def after_policy(self, ctx, ex, stask) -> dict:
        out = super().after_policy(ctx, ex, stask)
        out.update(self.l1_counts())
        if self.camera_model == CAM2.MODEL:
            out["camera"] = {"model": CAM2.MODEL, "v2_errors": int(self.__dict__.get("cam2_errors", 0))}
        return out

    # ------------------------------------------------------------------ the camera model v2 (D45)
    def _camera(self, frames: dict, tr: float) -> dict:
        if self.camera_model != CAM2.MODEL or not frames:
            return super()._camera(frames, tr)
        from veil.camera import apply as v1  # noqa: PLC0415 - the fallback for a frame v2 fails on

        idx = int(round(tr * 30))
        out = {}
        for c, rgb in frames.items():
            try:
                out[c] = CAM2.apply(rgb, c, self._cam_key, idx)
            except Exception as e:  # noqa: BLE001 - reported once per camera, counted, the frame goes through v1
                self.__dict__["cam2_errors"] = self.__dict__.get("cam2_errors", 0) + 1
                if ("cam2", c) not in self._warned:
                    self._warned.add(("cam2", c))
                    log.warning("camera model v2 on %s failed: %r", c, e)
                try:
                    out[c] = v1(rgb, c, self._cam_key, idx)
                except Exception:  # noqa: BLE001
                    out[c] = rgb
        return out

    def _decide(self, ex, verdict: dict, att: dict) -> dict:
        n0, nj0 = len(self.calls), len(self.jane_records)
        self._dec_n0 = n0
        act = super()._decide(ex, verdict, att)
        if self.rt is None or not self._l2() or len(self.jane_records) > nj0:
            return act   # L2 off, or a Jev trigger already asked (or tried to ask) Jane
        src = act.get("src")
        if src not in ("l1", "l2") or repeat_trigger(self.rt.s, self.attempts) is None:
            return act
        if src == "l1":
            return self._jane_repeat_l1(ex, att, act, n0)
        rec = self.calls[-1] if len(self.calls) > n0 else {}
        ok = bool(rec.get("ok"))
        jev = {"ok": ok, "action": act.get("action") if ok else None, "p": act.get("p") if ok else None,
               "probs": act.get("probs") or rec.get("probs"), "confidence": act.get("p") if ok else None,
               "hand": act.get("hand"), "error": rec.get("error")}
        return self._jane_repeat(ex, att, act, jev)

    # ------------------------------------------------------------------ records
    def _first_src(self) -> str | None:
        """The src of this decision point's own answer (the L1 or Jev record logged since _decide began)."""
        n0 = getattr(self, "_dec_n0", None)
        if n0 is None:
            return None
        for c in reversed(self.calls[n0:]):
            if c.get("kind") == "decide" and c.get("src") in ("l1", "l2"):
                return c["src"]
        return None

    def _jane_record(self, ex, kind: str, res: dict, frames: dict, sensors: dict, stage: str, **extra) -> dict:
        # trigger on: every Jane decide record says which answer it was asked after, so the night keeps the re-asked
        # decision on the same next attempt (veil.logs). Off: the record is FloorSupervisor's exactly.
        if kind == "decide" and "asked_after" not in extra and self.rt is not None and repeat_after(self.rt.s) > 0:
            first = self._first_src()
            if first:
                extra["asked_after"] = first
        return super()._jane_record(ex, kind, res, frames, sensors, stage, **extra)

    # ------------------------------------------------------------------ the Jev path (D32)
    def _jane_repeat(self, ex, att: dict, act: dict, jev: dict) -> dict:
        """FloorSupervisor._jane_decide with trigger "repeat" and its own lead line for Jane."""
        frames, sensors, stage = self._frames(), self._sensors(), scrub_text(self._caption(ex))
        images = self._images(frames)
        try:
            text = R.decide_message(work_order=self.work_order, task=self.task,
                                    task_text=H.S.TASK_TEXT.get(self.task, self.task), elapsed_s=self._t_rel(),
                                    stage=stage, failure=scrub_text(att.get("reason") or ""),
                                    history=R.history_rows(self.attempts[:-1]), sensors=sensors, jev=jev, reason="repeat",
                                    cams=[c for c, _ in images])
            text = text.replace(_ASKED, ": " + REPEAT_WHY.format(n=att.get("n")) + ".", 1)
        except Exception as e:  # noqa: BLE001 - fail open to Jev
            log.warning("jane repeat message failed: %r", e)
            return act
        res = self._ask_jane(ex, text, images, R.DECIDE_ACTIONS, "decide")
        rec = self._jane_record(ex, "decide", res, frames, sensors, stage, trigger="repeat", asked_after="l2",
                                jev={k: jev.get(k) for k in ("ok", "action", "p", "error")},
                                failure=scrub_text(str(att.get("reason") or ""))[:300])
        if not res.get("ok"):
            return act
        rec["choice"] = res["action"]
        self._event(ex, res["action"].lower().replace("_", " "), "Jane: " + (res.get("why") or "")[:120], frames=None,
                    extra={"src": "l2j", "jev": jev.get("action"), "failure": str(att.get("reason") or "")[:160]})
        return {**act, "action": res["action"], "p": None, "src": "l2j", "why": res.get("why"),
                "jev": {"action": act.get("action"), "p": act.get("p")}}

    # ------------------------------------------------------------------ the L1 path (D36)
    def _jane_repeat_l1(self, ex, att: dict, act: dict, n0: int) -> dict:
        """A decision L1 settled with L2 on: ask Jane (trigger "repeat", asked_after "l1"). See the module doc for what
        happens to L1's pending recovery and skip_back_off."""
        l1 = {"action": act.get("action"), "reflex": act.get("reflex")}
        frames, sensors, stage = self._frames(), self._sensors(), scrub_text(self._caption(ex))
        images = self._images(frames)
        try:
            text = R.decide_message(work_order=self.work_order, task=self.task,
                                    task_text=H.S.TASK_TEXT.get(self.task, self.task), elapsed_s=self._t_rel(),
                                    stage=stage, failure=scrub_text(att.get("reason") or ""),
                                    history=R.history_rows(self.attempts[:-1]), sensors=sensors,
                                    jev={"ok": False}, reason="repeat", cams=[c for c, _ in images])
            text = l1_message(text, att.get("n"), l1)
        except Exception as e:  # noqa: BLE001 - fail open to L1
            log.warning("jane repeat (fast layer) message failed: %r", e)
            return act
        res = self._ask_jane(ex, text, images, R.DECIDE_ACTIONS, "decide")
        if not res.get("sent"):
            return act   # budget / Veil filter / no key: L1's answer and its side effects stand, no record
        rec = self._jane_record(ex, "decide", res, frames, sensors, stage, trigger="repeat", asked_after="l1", l1=l1,
                                failure=scrub_text(str(att.get("reason") or ""))[:300])
        if not res.get("ok"):
            return act
        rec["choice"] = res["action"]
        same = res["action"] == l1["action"]
        if not same:   # L1's recovery code belongs to L1's step: it must not run before Jane's
            self._pending_reflex = None
            self._skip_back_off = False
        self._event(ex, res["action"].lower().replace("_", " "), "Jane: " + (res.get("why") or "")[:120], frames=None,
                    extra={"src": "l2j", "trigger": "repeat", "asked_after": "l1", "l1": l1["action"],
                           "failure": str(att.get("reason") or "")[:160]})
        return {**act, "action": res["action"], "p": None, "src": "l2j", "why": res.get("why"), "l1": l1,
                "reflex": act.get("reflex") if same else None}
