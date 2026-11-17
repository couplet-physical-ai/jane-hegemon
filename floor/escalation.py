"""floor.escalation: the floor hook plus a Jane trigger Jev's confidence cannot hide (lineage 3+, D32).

    "hooks": ["floor.escalation:make_hook"]      (stage/round.py swaps it in when the exam has
                                                   "escalation_triggers": ["repeat_family"])

Lineages 1-2 reached Jane realtime only through Jev's own answer (GIVE_UP, p < escalate_below, Jev out; an accept in
accept_band). Jev answers confidently wrong: RETRY_STAGE at p 0.86-0.88 on a geometric failure that retrying does not
fix, so Jane was asked about 5 times in 84 day shifts (D25). This subclass adds one decide trigger:

- `repeat`: the harness setting `escalation.repeat_family_after` = N (int; 0 = off, the default when absent). At a
  decide that reached Jev, when the attempt just failed is attempt >= N and its failure family equals the previous
  attempt's, Jane is asked even though Jev is confident. Family = veil.logs.failure_kind (the routine's own failure
  text, scrubbed, numbers stripped: the clustering key Jane sees at night). `max_calls_per_shift` still caps every
  call (Realtime.ask skips with "budget" and Jev's answer stands).

It is a separate module, not an edit of floor/hook.py, because hook.py / realtime.py are frozen into the lineage-2
exam digest. With the setting at 0 (or absent) every decide is exactly FloorSupervisor's.
"""
from __future__ import annotations

import logging

from veil.core import scrub_text
from veil.logs import failure_kind

from . import hook as H
from . import realtime as R

log = logging.getLogger("jane.floor")

REPEAT_WHY = "the same failure came back on attempt {n}, though Jev still suggests a step"


def make_hook(spec: dict):
    return RepeatFloorSupervisor(spec)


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


class RepeatFloorSupervisor(H.FloorSupervisor):
    def _decide(self, ex, verdict: dict, att: dict) -> dict:
        n0, nj0 = len(self.calls), len(self.jane_records)
        act = super()._decide(ex, verdict, att)
        if self.rt is None or act.get("src") != "l2" or not self._l2() or len(self.jane_records) > nj0:
            return act   # not a Jev answer, or a Jev trigger already asked (or tried to ask) Jane
        if repeat_trigger(self.rt.s, self.attempts) is None:
            return act
        rec = self.calls[-1] if len(self.calls) > n0 else {}
        ok = bool(rec.get("ok"))
        jev = {"ok": ok, "action": act.get("action") if ok else None, "p": act.get("p") if ok else None,
               "probs": act.get("probs") or rec.get("probs"), "confidence": act.get("p") if ok else None,
               "hand": act.get("hand"), "error": rec.get("error")}
        return self._jane_repeat(ex, att, act, jev)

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
            text = text.replace(": the robot asked for help.", ": " + REPEAT_WHY.format(n=att.get("n")) + ".", 1)
        except Exception as e:  # noqa: BLE001 - fail open to Jev
            log.warning("jane repeat message failed: %r", e)
            return act
        res = self._ask_jane(ex, text, images, R.DECIDE_ACTIONS, "decide")
        rec = self._jane_record(ex, "decide", res, frames, sensors, stage, trigger="repeat",
                                jev={k: jev.get(k) for k in ("ok", "action", "p", "error")},
                                failure=scrub_text(str(att.get("reason") or ""))[:300])
        if not res.get("ok"):
            return act
        rec["choice"] = res["action"]
        self._event(ex, res["action"].lower().replace("_", " "), "Jane: " + (res.get("why") or "")[:120], frames=None,
                    extra={"src": "l2j", "jev": jev.get("action"), "failure": str(att.get("reason") or "")[:160]})
        return {**act, "action": res["action"], "p": None, "src": "l2j", "why": res.get("why"),
                "jev": {"action": act.get("action"), "p": act.get("p")}}
