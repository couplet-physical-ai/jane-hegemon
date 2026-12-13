"""4-digit task ids (L13 suite) in vlm.manifest's MS_CELL (a multi-scene set cell): T1301 accepted, T994-style and P4a
as before."""
from __future__ import annotations

import unittest

from vlm import manifest as M


class MsCell(unittest.TestCase):
    def test_ms_cell(self):
        for t in ("T1301", "T994", "P4a"):
            self.assertTrue(M.MS_CELL.match(f"ms/{t}/v:x/s940120"), t)
        self.assertIsNone(M.MS_CELL.match("ms/T12345/v:x/s940120"))


if __name__ == "__main__":
    unittest.main()
