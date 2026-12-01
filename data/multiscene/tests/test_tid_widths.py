"""4-digit task ids (L13 suite) in data.multiscene.leak's TID: T1301 accepted, T994-style as before."""
from __future__ import annotations

import unittest

from data.multiscene import leak as L


class Tid(unittest.TestCase):
    def test_tid(self):
        self.assertTrue(L.TID.match("T1301") and L.TID.match("T994"))
        self.assertIsNone(L.TID.match("T12345") or L.TID.match("T12"))


if __name__ == "__main__":
    unittest.main()
