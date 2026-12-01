"""4-digit task ids (L13 suite, T1000-T1999) in tasks/: the shared helper tasks/tid.py, tasks.reference.authored_for
(the id's lineage: T6xx -> 6 as before, T13xx -> 13) and tasks.diversity's TID. T1301 accepted; T994-style as before."""
from __future__ import annotations

import re
import unittest

from tasks import diversity as DIV
from tasks import reference as R
from tasks import tid as TIDS


class Helper(unittest.TestCase):
    def test_shapes(self):
        self.assertTrue(TIDS.is_tid("T1301") and TIDS.is_tid("T994"))
        self.assertFalse(TIDS.is_tid("T12") or TIDS.is_tid("T12345"))
        self.assertEqual(TIDS.GLOBS, ("T[0-9][0-9][0-9]", "T[0-9][0-9][0-9][0-9]"))

    def test_every_three_digit_id_as_before(self):
        old = re.compile(r"^T\d{3}$")
        for n in range(1000):
            s = f"T{n:03d}"
            self.assertEqual(bool(TIDS.TID_RE.match(s)), bool(old.match(s)))


class Reference(unittest.TestCase):
    def test_authored_for_from_the_id(self):
        self.assertEqual(R.authored_for({"id": "T994"}, {}), 9)
        self.assertEqual(R.authored_for({"id": "T1301"}, {}), 13)
        self.assertIsNone(R.authored_for({"id": "T12345"}, {}))
        self.assertEqual(R.authored_for({"id": "T1301", "authored_for": 12}, {}), 12)   # task.json beats the id


class Diversity(unittest.TestCase):
    def test_tid(self):
        self.assertTrue(DIV.TID.match("T1301") and DIV.TID.match("T994"))
        self.assertIsNone(DIV.TID.match("T12345"))
        self.assertTrue(DIV._moves("T1301") and DIV._moves("T994"))
        self.assertFalse(DIV._moves("P4a"))


if __name__ == "__main__":
    unittest.main()
