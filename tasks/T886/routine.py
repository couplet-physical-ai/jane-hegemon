"""T886 pack the sleeve box in the packing tray for the loan (D99 family 8, first-time, lineage 11 hardening; room copied
from T536). The kit's pick and place (tasks.kit.routine.PickPlace: the box lying flat on the deck, a top-down grasp across
its width, set flat in the packing tray, the pole camera's check after).

Challenge (v:other_loan): another loan's box was left in the packing tray. Before it moves, the routine looks into the tray
(pole camera, the tray's place_check region); any box standing in it is not this loan's (this loan's box is on the deck)
and goes to the returns mat the work order names (routine_cfg `other_job` {say, region}) before this loan's box is packed.
The mainline stops there with one fixed sentence: withheld `kit:return_other`, restored by REPLAN_TO_OBSERVED or REGRASP,
never latched (a re-run reaches the same check on the same unmoved scene and stops the same way).

The slot jam of T884/T885 (era2-l11h-f8b, diag/slot-jam.md) is avoided by construction: the place is a flat tray (no slim
slot or cradle), the hero is a 75 mm wide box read whole by the pole camera (no wrist look plans the grasp), and after the
carry both hands are opened fully before the fresh pick and place looks (a hand left at the carried box's opening hangs its
fingers in the wrist camera's view). No limits anywhere; nothing in tasks/kit changed."""
from lab_autonomy.capacity import GRIPPER

from tasks.kit.routine import PickPlace

OTHER_SAY = "the packing tray is taken by another part: a box with an orange band that is not this loan's"


def _withheld(rt, branch, reason, want):
    """tasks.kit.inhand2's rule: the branch runs in the teacher, or in the mainline when the decision that started this
    attempt (or the next one) is in `want`; otherwise it is reported as withheld, every time it is reached (never latched)."""
    if not rt.mainline:
        return True
    if rt.next_action in want:
        return True
    if (rt.kit or {}).get("restore_branch") and getattr(rt, "cur_action", None) in want:
        return True
    rt.withheld_fired.append({"id": f"kit:{branch}", "reason": reason})
    if rt.report_fn is not None:
        try:
            rt.report_fn(f"kit:{branch}", reason)
        except Exception:  # noqa: BLE001
            pass
    return False


class Routine(PickPlace):
    def withhold(self, report):
        return list(dict.fromkeys(super().withhold(report) + ["kit:return_other"]))

    def _allowed(self, branch, reason):
        if branch == "return_other":
            return _withheld(self, branch, reason, ("REPLAN_TO_OBSERVED", "REGRASP"))
        return super()._allowed(branch, reason)

    def oj_cfg(self):
        oj = self.rc.get("other_job")
        return dict(oj) if isinstance(oj, dict) else {}

    def tray_other(self):
        """The largest box standing in the packing tray (pole camera, place_check), else None."""
        oj = self.oj_cfg()
        if not oj or "place_check" not in self.cur:
            return None
        saved, self._no_colour = getattr(self, "_no_colour", False), True
        try:
            cs, _ = PickPlace.look(self, "place_check")
        finally:
            self._no_colour = saved
        left = [c for c in self.items_only(cs or []) if c.height > float(oj.get("min_h", 0.02))]
        c = max(left, key=lambda b: b.cells) if left else None
        self.note("tray_occupant", item=None if c is None else c.as_dict(), n=len(left))
        return c

    def run_step(self, action):
        c = self.tray_other()
        if c is not None:
            oj = self.oj_cfg()
            why = str(oj.get("say") or OTHER_SAY)
            if not self._allowed("return_other", why):
                return {"success": False, "reason": why, "attempts": 0}
            self.caption("the other loan's box to the returns mat first")
            cs_p, _ = PickPlace.look(self, "pick")   # this loan's box on the deck: an obstacle for the carry
            self.obstacles = self.items_only(cs_p or [])
            r = self.move_aside(c, key=str(oj.get("region", "returns")))
            self.note("return_other", ok=r.ok, reason=r.reason)
            for side in ("left", "right"):   # both hands fully open before the fresh looks (fingers out of the wrist views)
                self.ex.gripper(side, float(GRIPPER.max_opening_per_finger), max_time=0.8)
            self.ex.settle(0.2)
            if not r.ok:
                return {"success": False, "reason": r.reason, "attempts": 1}
        return super().run_step(action)
