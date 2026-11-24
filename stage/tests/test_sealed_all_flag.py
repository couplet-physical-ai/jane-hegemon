"""Hegemon 20:58Z (a): `stage purge-packages --sealed-all <exam>` removes every task any lineage exam holds sealed and
none examined (stage.cellpkg.sealed_all, the set a lane box's sealed gate uses), so the driver's boundary purge can cover
what --sealed-of (the new exam only) leaves. The ids flow to cli() as for --sealed-of; nothing else changes.

era2-l11-gate-fix (review item 13): the set itself is computed for real (sealed_all and sealed_tids are NOT mocked), on
synthetic exams in a temporary repo (synthetic task ids T9xx: no real task, sealed or not, is read). Only cli() is
replaced: it is the box side (ssh to every box of the campaign)."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import cellpkg as CP


def exam(tasks, dev=(), graduated=()):
    return {"first_time": {"tasks": {t: {"family": 0} for t in tasks}, "dev": list(dev)},
            "graduated": {"tasks": {t: {} for t in graduated}}}


class SealedAllFlag(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-sealed-all-"))
        ex = self.tmp / "repo" / "pack" / "exams"
        ex.mkdir(parents=True)
        # lineage 1 seals T901, T902 (dev T900); lineage 2 examines T902 as dev and seals T903; lineage 3 graduates T904
        (ex / "lineage-1.json").write_text(json.dumps(exam(["T900", "T901", "T902"], dev=["T900"])))
        (ex / "lineage-2.json").write_text(json.dumps(exam(["T902", "T903", "T904"], dev=["T902"])))
        (ex / "lineage-3.json").write_text(json.dumps(exam(["T904", "T905"], graduated=["T904"])))
        self.new = self.tmp / "new-exam.json"   # the frozen exam (outside the repo: no committed revisions)
        self.new.write_text(json.dumps(exam(["T906", "T907"], dev=["T906"])))
        self.p = [mock.patch.object(CP, "REPO", self.tmp / "repo"), mock.patch.dict(CP._SEALED_ALL, clear=True)]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in reversed(self.p):
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _ids(self, argv):
        seen = {}

        def cli(*a):
            seen["ids"], seen["verify"] = a[9], a[10]
            return 0
        with mock.patch.object(CP, "cli", cli), mock.patch.object(CP, "_git", lambda *a, **k: ""):
            rc = CP.main(argv)
        return rc, seen

    def test_sealed_all(self):
        rc, seen = self._ids(["purge", "--campaign", "jh-l1", "--sealed-all", str(self.new), "--verify"])
        self.assertEqual(rc, 0)
        # sealed somewhere: T901 (l1), T902 (l1), T903 (l2), T905 (l3), T907 (new); examined somewhere: T900, T902, T904, T906
        self.assertEqual(seen, {"ids": ["T901", "T903", "T905", "T907"], "verify": True})
        self.assertEqual(CP.sealed_all(str(self.new)), seen["ids"])

    def test_sealed_of_unchanged(self):
        rc, seen = self._ids(["purge", "--campaign", "jh-l1", "--sealed-of", str(self.new)])
        self.assertEqual(rc, 0)
        self.assertEqual(seen["ids"], ["T907"])   # the new exam's own sealed set only

    def test_verify_alone_refused(self):
        rc, seen = self._ids(["purge", "--campaign", "jh-l1", "--verify"])
        self.assertEqual(rc, 2)
        self.assertEqual(seen, {})


if __name__ == "__main__":
    unittest.main()
