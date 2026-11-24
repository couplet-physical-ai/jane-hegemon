"""T830's teacher: the kit's Sequence teacher (tasks.kit.articulated make_sequence) with a take-out before the push.
Before the drawer is pushed shut, the pole camera looks into the open drawer (routine_cfg take_out.pick, its floor as the
support); an item standing there taller than take_out.min_h (the gap under the cabinet's front top rail) is lifted out
and set down in routine_cfg aside (PickPlace.move_aside, as the hinge teacher's clear_swing does). In the mainline the
take-out is withheld as kit:unstack (the robot does not notice and stops with take_out.why); REPLAN_TO_OBSERVED restores
it. Position-controlled moves only; the stops are geometry. The kit files are not changed."""


def make_take_out_shut():
    from tasks.kit.articulated import make_sequence

    Sequence = make_sequence()

    class TakeOutShut(Sequence):
        def withhold(self, report) -> list:
            ids = Sequence.withhold(self, report)
            if "kit:unstack" not in ids:
                ids.append("kit:unstack")
            return ids

        def grip_depth(self, it) -> float:
            if it.extra.get("blocker"):
                return float(min(float(self.rc["take_out"].get("grip_depth", 0.025)), 0.6 * it.height))
            return super().grip_depth(it)

        def tall_item(self):
            to = self.rc["take_out"]
            saved = self._set_cur({**self.cur, "target": to["target"], "pick": to["pick"]})
            try:
                cs, it = self.look("pick")
            finally:
                self._restore_cur(saved)
            if it is None or float(it.height) < float(to.get("min_h", 0.08)):
                return None
            self.note("tall_item_seen", item=it.as_dict())
            return it

        def run_step(self, action) -> dict:
            to = self.rc.get("take_out")
            if to and "articulated" in self.cur and (self.cur.get("articulated") or {}).get("close"):
                b = self.tall_item()
                if b is not None:
                    if not self._allowed("unstack", to["why"]):
                        return {"success": False, "reason": to["why"], "attempts": 0}
                    b.extra["blocker"] = True
                    saved = self._set_cur({**self.cur, "target": to["target"]})
                    try:
                        self.caption(to.get("say") or "take the tall item out first")
                        r = self.move_aside(b, key="aside")
                    finally:
                        self._restore_cur(saved)
                    self.note("take_out", ok=bool(r.ok), reason=r.reason)
                    if not r.ok:
                        return {"success": False, "reason": r.reason, "attempts": 0}
                    self.park()
            return Sequence.run_step(self, action)

    return TakeOutShut
