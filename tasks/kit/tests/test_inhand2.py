"""tasks.kit.inhand2: the lineage-10 family-7 rule (a challenge stop that never latches, restored by REGRASP only)."""
import math
import unittest

from tasks.kit import inhand2 as I


class _Rt:
    def __init__(self, mainline=True, next_action=None, cur_action=None, restore=True):
        self.mainline, self.next_action, self.cur_action = mainline, next_action, cur_action
        self.kit = {"restore_branch": True} if restore else {}
        self.withheld_fired, self.reported = [], []
        self.report_fn = lambda i, r: self.reported.append((i, r))


class TestWithheld(unittest.TestCase):
    def test_teacher_runs_it(self):
        self.assertTrue(I._withheld(_Rt(mainline=False), "end_for_end", "x", ("REGRASP",)))

    def test_only_regrasp_restores(self):
        for act in ("RETRY_STAGE", "REPLAN_TO_OBSERVED", "WAIT_CLEAR", None):
            rt = _Rt(cur_action=act)
            self.assertFalse(I._withheld(rt, "end_for_end", "why", ("REGRASP",)), act)
            self.assertEqual(rt.withheld_fired, [{"id": "kit:end_for_end", "reason": "why"}])
        self.assertTrue(I._withheld(_Rt(cur_action="REGRASP"), "end_for_end", "why", ("REGRASP",)))
        self.assertTrue(I._withheld(_Rt(next_action="REGRASP", restore=False), "end_for_end", "why", ("REGRASP",)))
        self.assertFalse(I._withheld(_Rt(cur_action="REGRASP", restore=False), "end_for_end", "why", ("REGRASP",)))

    def test_reported_every_time(self):
        rt = _Rt(cur_action="RETRY_STAGE")
        for _ in range(3):
            I._withheld(rt, "end_for_end", "same words", ("REGRASP",))
        self.assertEqual(len(rt.reported), 3)
        self.assertEqual({r for _, r in rt.reported}, {"same words"})

    def test_wrap(self):
        self.assertAlmostEqual(I._wrap(math.radians(190)), math.radians(-170))
        self.assertAlmostEqual(I._wrap(math.radians(-15 - 165)), -math.pi)

    def test_stop_words_avoid_library_keywords(self):
        # the fast layer's failure keywords (its text adapter's PLAIN list): none may appear in a facing stop
        keys = ("turned off the line", "hangs on the", "stacked on the item", "is lying on its side", "only partly seen",
                "found at the pick", "not seen at the pick", "fixture walls", "no arm reaches", "pre-grasp unreachable",
                "grasp missed", "off the aim", "nothing between the fingers", "slipped out", "no free spot",
                "no free position", "first position is taken", "place is not empty", "taken by another part",
                "no collision-free release", "placement not verified", "cannot be slid aside", "push failed",
                "cannot be moved", "trajectory timeout", " trip", "raised")
        import json
        from pathlib import Path
        says = [I.FACING_SAY]
        for p in sorted(Path(__file__).resolve().parents[2].glob("T*/task.json")):
            ef = (json.loads(p.read_text()).get("routine_cfg") or {}).get("end_for_end")
            if isinstance(ef, dict) and ef.get("say"):
                says.append(ef["say"])
        # A checkout may carry no end_for_end task package (the narrow view, a per-cell bundle with one other task):
        # the kit's own sentence is always checked; package sentences are checked when present, never counted.
        for say in says:
            self.assertFalse([k for k in keys if k in say.lower()], say)
            self.assertFalse(any(ch.isdigit() for ch in say))


if __name__ == "__main__":
    unittest.main()
