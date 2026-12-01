"""4-digit task ids (the L13 suite: T1000-T1999) next to 3-digit ones in every stage/ place that parses or matches a
task id (research/L13/tasks/ids.md). Each place: a T1301 example is accepted, a T994-style example gives exactly what
it gave before, and shapes that were refused stay refused (T12, T12345, P4a)."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from stage import cellpkg as CP  # noqa: E402
from stage import firsttime as FT  # noqa: E402
from stage import seedcheck as SC  # noqa: E402
from tasks import tid as TIDS  # noqa: E402

OLD = re.compile(r"^T\d{3}$")


class Helper(unittest.TestCase):
    def test_tid_re(self):
        for s in ("T1301", "T1310", "T1329", "T994", "T001"):
            self.assertTrue(TIDS.is_tid(s), s)
        for s in ("T12", "T12345", "P4a", "t994", "T99a", "", None, "T1301/x"):
            self.assertFalse(TIDS.is_tid(s), s)

    def test_three_digit_results_unchanged(self):
        for n in range(1000):
            s = f"T{n:03d}"
            self.assertEqual(bool(TIDS.TID_RE.match(s)), bool(OLD.match(s)))
            self.assertEqual(TIDS.lineage_of(s), int(s[1]))
        for s in ("T99", "T12345", "T994\n", "XT994", "T99a"):
            self.assertEqual(bool(TIDS.TID_RE.match(s)), bool(OLD.match(s)), s)

    def test_lineage_of(self):
        self.assertEqual(TIDS.lineage_of("T1301"), 13)
        self.assertEqual(TIDS.lineage_of("T994"), 9)
        self.assertIsNone(TIDS.lineage_of("T12345"))

    def test_sort(self):
        old = ["T994", "T401", "T874"]
        mixed = sorted([*old, "T1301"])
        self.assertEqual([x for x in mixed if len(x) == 4], sorted(old))           # 3-digit order unchanged
        self.assertEqual(mixed, ["T1301", "T401", "T874", "T994"])                 # plain string order
        self.assertEqual(sorted(mixed, key=TIDS.sort_key), ["T401", "T874", "T994", "T1301"])

    def test_task_dirs(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for n in ("T994", "T1301", "T12", "T12345", "kit"):
                (Path(d) / n).mkdir()
                (Path(d) / n / "task.json").write_text("{}")
            (Path(d) / "T401").mkdir()                                            # no task.json
            self.assertEqual([p.name for p in TIDS.task_dirs(d)], ["T1301", "T994"])
            self.assertEqual([p.name for p in TIDS.task_dirs(d, need=None)], ["T1301", "T401", "T994"])


class Stage(unittest.TestCase):
    def test_firsttime_tid_of(self):
        self.assertEqual(FT.tid_of("T1301/v:x/reg"), "T1301")
        self.assertEqual(FT.tid_of("T994/nominal/reg"), "T994")
        self.assertIsNone(FT.tid_of("T12345/nominal/reg"))
        self.assertIsNone(FT.tid_of("P4a/nominal/reg"))
        self.assertTrue(FT.TID_RE.match("T1301") and FT.TID_RE.match("T994"))
        self.assertEqual(FT.TID_RE.pattern, TIDS.TID_RE.pattern)   # the inline copy is the helper's

    def test_families_family_of(self):
        import json
        import tempfile
        from stage import families as FAM
        e = {"era": 2, "families": [0, 9], "task": "P4a", "first_time": {"tasks": {"T1301": {"family": 9}}}}
        self.assertEqual(FAM.family_of("T1301/nominal/reg", e), 9)        # was the base task's family (0) before
        with tempfile.TemporaryDirectory() as d:
            for t in ("T1302", "T994"):
                (Path(d) / t).mkdir()
                (Path(d) / t / "task.json").write_text(json.dumps({"id": t, "family": 9}))
            self.assertEqual(FAM.family_of("T1302/nominal/reg", e, tasks_dir=Path(d)), 9)
            self.assertEqual(FAM.family_of("T994/nominal/reg", e, tasks_dir=Path(d)), 9)
        self.assertEqual(FAM.family_of("T12345/nominal/reg", e), 0)

    def test_cellpkg_tid_re(self):
        self.assertTrue(CP.TID_RE.match("T1301") and CP.TID_RE.match("T994"))
        self.assertIsNone(CP.TID_RE.match("T12345"))
        self.assertEqual(CP.spec_tid({"task": "T1301", "batch_module": "tasks.kit.batch"}), "T1301")
        self.assertEqual(CP.spec_tid({"task": "T994", "batch_module": "tasks.kit.batch"}), "T994")

    def test_cellpkg_sealed_id_re(self):
        self.assertEqual(CP.SEALED_ID_RE.findall("a T1301 b T994 c xT874 T12345 T1302"), ["T1301", "T994", "T1302"])
        old = re.compile(r"(?<![A-Za-z0-9])T\d{3}(?!\d)")
        for s in ("see T994.", "T994/x", "aT994", "(T994)", "T99 T12345"):
            self.assertEqual(CP.SEALED_ID_RE.findall(s), old.findall(s), s)

    def test_cellpkg_box_scripts(self):
        for src in (CP.SCAN_PY, CP.PURGE_PY):
            m = re.search(r'^TID = re\.compile\(r"(.+)"\)$', src, re.M)
            rx = re.compile(m.group(1))
            self.assertTrue(rx.match("T1301") and rx.match("T994"))
            self.assertIsNone(rx.match("T12345"))

    def test_cellpkg_lane_case(self):
        s = CP.lane_lines("jh-x-001", None)
        self.assertIn("case $n in T[0-9][0-9][0-9]|T[0-9][0-9][0-9][0-9]|'*'", s)

    def test_ftexam_work_order(self):
        try:
            from stage import ftexam as FX
        except ImportError as e:   # pragma: no cover
            self.skipTest(f"stage.ftexam: {e}")
        try:
            import veil.core  # noqa: F401
        except ImportError as e:   # pragma: no cover
            self.skipTest(f"veil: {e}")
        for tid, other in (("T1301", "T1302"), ("T994", "T874")):
            with self.assertRaises(FX.Refused):
                FX.work_order({"work_order": f"Put the part on the tray, as in {other}."}, tid)

    def test_seedcheck_ft_scen(self):
        self.assertTrue(SC.FT_SCEN.search('"scenario": "T1301/v:x/reg"'))
        self.assertTrue(SC.FT_SCEN.search('"scenario": "T994/v:x/reg"'))
        self.assertIsNone(SC.FT_SCEN.search('"scenario": "T12/v:x/reg"'))
        self.assertTrue(SC.FT_SCEN_B.search(b'"T1301/'))


class PackDiagnostics(unittest.TestCase):
    def test_cold(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("jh_pack_diagnostics", REPO / "pack" / "diagnostics.py")
        D = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(D)
        rows = [{"scenarioId": s} for s in ("T1301/v:x/reg", "T994/nominal/reg", "T874/nominal/reg", "P4a/nominal/reg",
                                            "T12345/nominal/reg")]
        kept = [r["scenarioId"] for r in D.cold(rows, {"T994", "T1302"})]
        self.assertEqual(kept, ["T994/nominal/reg", "P4a/nominal/reg", "T12345/nominal/reg"])
        self.assertEqual([r["scenarioId"] for r in D.cold([{"scenarioId": "T1301/v:x/reg"}], {"T1301"})], ["T1301/v:x/reg"])


if __name__ == "__main__":
    unittest.main()
