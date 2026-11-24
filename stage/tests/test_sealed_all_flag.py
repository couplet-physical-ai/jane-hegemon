"""Hegemon 20:58Z (a): `stage purge-packages --sealed-all <exam>` removes every task any lineage exam holds sealed and
none examined (stage.cellpkg.sealed_all, the set a lane box's sealed gate uses), so the driver's boundary purge can cover
what --sealed-of (the new exam only) leaves. The ids flow to cli() as for --sealed-of; nothing else changes."""
from __future__ import annotations

import unittest
from unittest import mock

from stage import cellpkg as CP


class SealedAllFlag(unittest.TestCase):
    def _ids(self, argv):
        seen = {}

        def cli(*a):
            seen["ids"], seen["verify"] = a[9], a[10]
            return 0
        with mock.patch.object(CP, "cli", cli), mock.patch.object(CP, "sealed_all", lambda p=None: ["T1", "T2", f"from:{p}"]), \
                mock.patch.object(CP, "sealed_tids", lambda p=None, f=None: ["T9"]):
            rc = CP.main(argv)
        return rc, seen

    def test_sealed_all(self):
        rc, seen = self._ids(["purge", "--campaign", "jh-l1", "--sealed-all", "x.json", "--verify"])
        self.assertEqual(rc, 0)
        self.assertEqual(seen, {"ids": ["T1", "T2", "from:x.json"], "verify": True})

    def test_sealed_of_unchanged(self):
        rc, seen = self._ids(["purge", "--campaign", "jh-l1", "--sealed-of", "x.json"])
        self.assertEqual(seen["ids"], ["T9"])

    def test_verify_alone_refused(self):
        rc, seen = self._ids(["purge", "--campaign", "jh-l1", "--verify"])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
