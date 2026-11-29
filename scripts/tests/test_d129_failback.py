"""D129 'For lineage 12' + the l10-l11 gap procedure's FAIL-BACK 4 (register D129-failback): the three faults of
diag/handoff-jh-l11-planfix.md, before the 11 -> 12 boundary.

1. Held / failed-back tasks are not lost: the fail-back (--withdraw without the driver half) was never taken. The
   driver half is on main (35cb1e83, tests: scripts/tests/test_l11_hold_driver.py) and lineage 11's exam holds its
   retained and spare tasks in era2.held, not era2.withdrawn: here, on the committed exam, no held task is withdrawn
   or in the reserve, and none is kept out of lineage 12 (scripts/lineages.py exam_kept_out).
2. Fewer than 4 first-time tasks overwrite first_time_carry (scripts/lineages.py ft_enough, the D52 no-block path):
   scripts/lineages.py is push-locked; not repaired here (see the worker report).
3. rotate_graduation counted a plain-withdrawn task toward its family's known cap before apply_cuts removed it, so a
   good known task rotated out instead (T972 / T973 in lineage 11's plan): lineage 12 on it takes no place (repaired
   in scripts/era2.py, ROTATE_WITHDRAWN_FROM); lineage 11 and earlier give what they gave.

    timeout 300 python3 -m unittest scripts.tests.test_d129_failback
"""
import json
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO))
import lineages as L  # noqa: E402

E = L._e2mod()
SPEC = {"conditions": ["nominal"], "profiles": ["reg"], "family": 1}


def exam(n: int, **era2) -> dict:
    return {"era": 2, "families": [0, 1], "task": "P4a", "task_family": 0, "conditions": ["nominal"], "profiles": ["reg"],
            "reps": 2, "graduated": {"tasks": {"T533": {**SPEC, "family": 0}}}, "first_time": {"tasks": {}},
            "era2": {"targets": {"0": {"known": 7, "first_time": 3}, "1": {"known": 2, "first_time": 3}},
                     "known_cap": 2, **era2}}


def merged_with(n: int, exam_n: dict) -> dict:
    """Lineage n's merged exam: family 1 known T901 (from 9), T902 (from 10), T972 (from 11; the newest)."""
    m = json.loads(json.dumps(exam_n))
    m["graduated"]["tasks"].update({"T901": {**SPEC, "from_lineage": 9}, "T902": {**SPEC, "from_lineage": 10},
                                    "T972": {**SPEC, "from_lineage": 11}})
    return m


class RotateWithdrawn(unittest.TestCase):
    """Fault 3: family 1, known cap 2, the newest known task T972 withdrawn by exam n."""

    def test_lineage_12_withdrawn_takes_no_place(self):
        en = exam(12, withdrawn={"T972": "a stuck routine (test)"})
        rot, info = E.rotate_graduation(exam(11), en, merged_with(12, en), None, 12)
        fam1 = sorted(t for t, s in rot["graduated"]["tasks"].items() if s.get("family") == 1)
        self.assertEqual(fam1, ["T901", "T902"])                  # both good tasks keep their places
        self.assertEqual(info["retired"], [])
        self.assertNotIn("T901", rot["era2"]["reserve"])
        self.assertEqual(rot["era2"]["reserve"]["T972"]["why"], "withdrawn: a stuck routine (test)")
        self.assertEqual(rot["era2"]["reserve"]["T972"]["out_at"], 12)
        self.assertEqual(info["kept"], ["T533", "T901", "T902"])

    def test_lineage_11_as_before(self):
        """Lineage 11 (and earlier): the withdrawn task still took a place, T901 rotated out (the recorded behaviour)."""
        en = exam(11, withdrawn={"T972": "a stuck routine (test)"})
        rot, info = E.rotate_graduation(exam(10), en, merged_with(11, en), None, 11)
        fam1 = sorted(t for t, s in rot["graduated"]["tasks"].items() if s.get("family") == 1)
        self.assertEqual(fam1, ["T902"])
        self.assertEqual(info["retired"], ["T901"])
        self.assertIn("rotated out at the 10 -> 11 boundary", rot["era2"]["reserve"]["T901"]["why"])

    def test_no_withdrawal_unchanged_and_cap_still_binds(self):
        en = exam(12)
        rot, info = E.rotate_graduation(exam(11), en, merged_with(12, en), None, 12)
        self.assertEqual(info["retired"], ["T901"])                # three good tasks, cap 2: the oldest goes
        en = exam(12, withdrawn={"T901": "x"})                     # the withdrawn one is the oldest: no rotation
        rot, info = E.rotate_graduation(exam(11), en, merged_with(12, en), None, 12)
        self.assertEqual(info["retired"], [])
        self.assertEqual(sorted(t for t, s in rot["graduated"]["tasks"].items() if s.get("family") == 1),
                         ["T902", "T972"])

    def test_pinned_own_task_still_first(self):
        en = exam(12, withdrawn={"T972": "x"})
        en["graduated"]["tasks"]["T901"] = {**SPEC, "from_lineage": 9}   # exam n's own choice
        rot, info = E.rotate_graduation(exam(11), en, merged_with(12, en), None, 12)
        self.assertEqual(info["retired"], [])
        self.assertIn("T901", rot["graduated"]["tasks"])


class HeldNotLost(unittest.TestCase):
    """Fault 1 on the committed lineage-11 exam: its held tasks are held (never withdrawn, never in the reserve) and
    lineage 12's kept-out set names none of them, so the 11 -> 12 boundary can bring each back."""

    def setUp(self):
        p = REPO / "pack" / "exams" / "lineage-11.json"
        if not p.is_file():
            self.skipTest("no pack/exams/lineage-11.json")
        self.e11 = json.loads(p.read_text())

    def test_held_tasks_are_held_not_withdrawn(self):
        x = self.e11.get("era2") or {}
        held = set(x.get("held") or {})
        self.assertGreater(len(held), 0)
        self.assertTrue(all((h or {}).get("lineage") == 11 for h in x["held"].values()))
        # counts only in a failure message: a held task may be a later lineage's first-time (or sealed) task
        self.assertEqual(len(held & set(x.get("withdrawn") or {})), 0)
        self.assertEqual(len(held & set(x.get("reserve") or {})), 0)

    def test_none_kept_out_of_lineage_12(self):
        held = set((self.e11.get("era2") or {}).get("held") or {})
        self.assertEqual(len(held & set(L.exam_kept_out(self.e11, 12))), 0)
        self.assertEqual(len(held - set(L.exam_kept_out(self.e11, 11))), 0)   # out of lineage 11 itself


if __name__ == "__main__":
    unittest.main()
