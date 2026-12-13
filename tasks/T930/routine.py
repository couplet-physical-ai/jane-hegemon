"""T930 draw the bolt and swing the parts cabinet door open (D99 family 3): a latch, then a hinged door. The hinge
teacher (tasks.kit.articulated make_hinged, T932's: grasp the handle bar top-down, turn the grasp pose about the hinge
axis in 6-degree straight steps, hand over hand) with one move before it: when the pole camera sees the barrel bolt's
knob shot (drawn less than `free_m`), the knob is grasped and drawn straight back along the barrel (the Sequence
teacher's latch move, tasks.kit.articulated make_sequence), then the door is swung. The latch move is the family's
unlatch recovery, withheld in the mainline (the robot does not notice the bolt and stops) and restored by
REPLAN_TO_OBSERVED, as in a held-out task. Position-controlled moves only (no force sensing); the stops are geometry.
Task-specific routine (D99 note 7: lineages 9-11), composed from the kit's two family teachers without changing either."""


def make_latched_hinged():
    from tasks.kit.articulated import make_articulated, make_hinged, make_sequence
    Hinged = make_hinged()
    Articulated = make_articulated()
    Sequence = make_sequence()

    class LatchedHinged(Hinged):
        LATCH_WANT = Sequence.LATCH_WANT
        _allowed = Sequence._allowed
        _set_cur = Sequence._set_cur
        _restore_cur = Sequence._restore_cur
        latch_engaged = Sequence.latch_engaged
        opening_of = Articulated.opening_of
        _dir = Articulated._dir
        pull_plan = Articulated.pull_plan
        pull_step = Articulated.pull_step
        _grip_torque = Articulated._grip_torque

        def ac(self) -> dict:
            return self.cur["articulated"]

        def withhold(self, report) -> list:
            ids = Hinged.withhold(self, report)
            for st in self.steps:
                b = (st.get("latch") or {}).get("branch")
                if b and f"kit:{b}" not in ids:
                    ids.append(f"kit:{b}")
            return ids

        def run_step(self, action) -> dict:
            lt = self.cur.get("latch")
            if lt is not None and self.latch_engaged(lt):
                if not self._allowed(lt["branch"], lt["why"]):
                    return {"success": False, "reason": lt["why"], "attempts": 0}
                saved = self._set_cur(lt)
                try:
                    self.caption(lt.get("say") or "the latch first")
                    v = Articulated.run_step(self, action)
                finally:
                    self._restore_cur(saved)
                self.note("latch_done", ok=bool(v.get("success")), reason=v.get("reason"))
                if not v.get("success"):
                    return v
                self.park()
            return Hinged.run_step(self, action)

    return LatchedHinged


Routine = make_latched_hinged()
