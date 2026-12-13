"""tasks.kit.inhand3: lineage 11's two family-7 decisions (lay a standing box flat, turn a face-down carton over)."""
import json
import unittest
from pathlib import Path

from tasks.kit import inhand3 as I

# the fast layer's failure keywords (its text adapter's PLAIN list): none may appear in a challenge stop
KEYS = ("turned off the line", "hangs on the", "is not seated in the", "stands in the", "not turned far enough",
        "bolted shut", "latched shut", "the hand that can pick it up cannot", "no room to set the tool",
        "tool is not on its rest", "on top from this side", "stands proud of the bore on its key", "stacked on the item",
        "is lying on its side", "only partly seen", "found at the pick", "not seen at the pick", "fixture walls",
        "no arm reaches", "pre-grasp unreachable", "grasp missed", "off the aim", "nothing between the fingers",
        "slipped out", "no free spot", "no free position", "first position is taken", "place is not empty",
        "taken by another part", "no collision-free", "no straight-line path", "capacity check failed",
        "placement not verified", "cannot be slid aside", "push failed", "nowhere to set the front item down",
        "cannot be moved", "trajectory timeout", " trip", "raised")


class TestStops(unittest.TestCase):
    def says(self):
        out = [I.LAY_FLAT_SAY, I.TURN_OVER_SAY]
        for p in sorted(Path(__file__).resolve().parents[2].glob("T*/task.json")):
            rc = json.loads(p.read_text()).get("routine_cfg") or {}
            for k in ("lay_flat", "turn_over"):
                if isinstance(rc.get(k), dict) and rc[k].get("say"):
                    out.append(rc[k]["say"])
        return out

    def test_stop_words_avoid_library_keywords(self):
        for say in self.says():
            self.assertFalse([k for k in KEYS if k in say.lower()], say)
            self.assertFalse(any(ch.isdigit() for ch in say), say)
            self.assertNotIn(":", say)   # never read as a `<word>:<id>: rest` branch prefix
            self.assertNotIn("(", say)

    def test_withheld_regrasp_only(self):
        from tasks.kit.inhand2 import _withheld

        class Rt:
            mainline, next_action, kit, report_fn = True, None, {"restore_branch": True}, None

            def __init__(self, act):
                self.cur_action, self.withheld_fired = act, []

        for act in ("RETRY_STAGE", "REPLAN_TO_OBSERVED", "WAIT_CLEAR", None):
            rt = Rt(act)
            self.assertFalse(_withheld(rt, "lay_flat", I.LAY_FLAT_SAY, ("REGRASP",)))
            self.assertEqual(rt.withheld_fired, [{"id": "kit:lay_flat", "reason": I.LAY_FLAT_SAY}])
        self.assertTrue(_withheld(Rt("REGRASP"), "turn_over", I.TURN_OVER_SAY, ("REGRASP",)))


if __name__ == "__main__":
    unittest.main()
