"""stage/cookgate.py (jh-l12-cookguard): the lanes' lab tree must pass the lab's tools/cookcheck.py before a lineage-12+
night; the row is a conformance host row (the boundary checklist and every generation's gate fail closed on it)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from stage import conformance as C
from stage import cookgate as CG
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
EX4 = REPO / "pack" / "exams" / "lineage-4.json"
EXAM4 = WH.exam(4)
L12_WORLD = {"world_marker": {"values": {"finger_pads": "compliant", "actuators": "recorded", "LAB_RESQUEEZE": "1",
                                         "physics_hz": 480, "position_iterations": 64}}}


def stub_tree(d: Path, report: dict | None, rc: int = 0, raw: str | None = None) -> Path:
    """A lab tree whose tools/cookcheck.py prints `report` (or `raw`) as its --json - report."""
    (d / "tools").mkdir(parents=True)
    body = raw if raw is not None else json.dumps(report)
    (d / "tools" / "cookcheck.py").write_text(textwrap.dedent(f"""\
        import sys
        assert sys.argv[1:4] == ["--root", {str(d)!r}, "--json"], sys.argv
        print({body!r})
        sys.exit({rc})
        """))
    (d / ".jh-snapshot.json").write_text("{}\n")
    return d


FAIL = {"ok": False, "failures": 2, "findings": [
    {"rule": "a", "where": "stage", "layer": "assets/equipment/densetone/densetone.usda",
     "spec": "/densetone{size=d25}{shape=sphere}collision", "msg": "needs x100 + split depth 2 and lacks it", "fail": True},
    {"rule": "b-ok", "where": "layer", "layer": "x", "spec": "y", "msg": "within 0.5 %", "fail": False},
    {"rule": "c", "where": "robot", "layer": "robots/vendor/openyam-bench", "spec": "link3_c4", "msg": "no tiling", "fail": True}]}


class Gate(unittest.TestCase):
    def setUp(self):
        CG._CACHE.clear()
        self.env = mock.patch.dict(os.environ, {"JH_LAB_PYTHON": sys.executable})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_wanted_only_for_the_lineage_12_world(self):
        self.assertFalse(CG.wanted({}))
        self.assertFalse(CG.wanted(EXAM4))
        self.assertFalse(CG.wanted(WH.exam(11)))
        self.assertTrue(CG.wanted(L12_WORLD))
        self.assertTrue(CG.wanted({"world_marker": {"values": {"faithful_cook": True}}}))

    def test_verdicts(self):
        with tempfile.TemporaryDirectory() as td:
            ok = stub_tree(Path(td) / "ok", {"ok": True, "failures": 0, "findings": []})
            self.assertEqual(CG.verdict(ok), "ok")
            bad = stub_tree(Path(td) / "bad", FAIL, rc=1)
            v = CG.verdict(bad)
            self.assertTrue(v.startswith("FAILED: 2 convex collider(s)"), v)
            self.assertIn("densetone", v)
            self.assertIn("link3_c4", v)
            self.assertNotIn("within 0.5 %", v)        # reported-only findings are not the failure
            junk = stub_tree(Path(td) / "junk", None, rc=2, raw="Traceback: boom")
            self.assertTrue(CG.verdict(junk).startswith("error: tools/cookcheck.py rc 2"))
            self.assertIn("no tools/cookcheck.py", CG.verdict(Path(td)))          # a lab before world-l12-cookguard
            self.assertIn("no lab tree", CG.verdict(Path(td) / "absent"))
            with mock.patch.dict(os.environ, {"JH_LAB_PYTHON": "/nonexistent/python"}):
                CG._CACHE.clear()
                self.assertIn("no lab python", CG.verdict(Path(td) / "ok"))

    def test_cli_exit_status(self):
        with tempfile.TemporaryDirectory() as td:
            stub_tree(Path(td) / "abc1234", FAIL, rc=1)
            with mock.patch.object(CG, "LAB_ROOT", Path(td)):
                self.assertEqual(CG.main(["--lab", "abc1234"]), 1)
            ok = stub_tree(Path(td) / "ok", {"ok": True, "failures": 0, "findings": []})
            self.assertEqual(CG.main(["--tree", str(ok)]), 0)


@WH.skip_if_withheld(EX4, "the lineage-4 exam")
class ConformanceRow(unittest.TestCase):
    """The row is a host row of every lineage-12+ exam (a mismatch: no freeze / start at the boundary, the round's gate
    holds) and absent for lineages 1-11."""

    def rows(self, exam, root: Path):
        with mock.patch.object(C, "LAB_ROOT", root), \
                mock.patch.dict(os.environ, {"JH_EXAM": str(EX4), "JH_LAB_COMMIT": "cce64b7", "JH_LAB_PYTHON": sys.executable}):
            CG._CACHE.clear()
            return [r for r in C.host_checks(EX4, exam, None) if r["key"].startswith(CG.KEY)]

    def test_row(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertEqual(self.rows(EXAM4, root), [])                          # lineage 4: no row
            l12 = {**EXAM4, **L12_WORLD}
            stub_tree(root / "cce64b7", {"ok": True, "failures": 0, "findings": []})
            (r,) = self.rows(l12, root)
            self.assertEqual((r["want"], r["have"], r["ok"]), ("ok", "ok", True))
            (root / "cce64b7" / "tools" / "cookcheck.py").unlink()
            stub_tree(root / "x", FAIL, rc=1)
            (root / "cce64b7" / "tools" / "cookcheck.py").write_text((root / "x" / "tools" / "cookcheck.py").read_text()
                                                                     .replace(str(root / "x"), str(root / "cce64b7")))
            (r,) = self.rows(l12, root)
            self.assertFalse(r["ok"])
            self.assertTrue(r["have"].startswith("FAILED"), r["have"])
            self.assertIn(r, C.live_rows({"mismatches": [r]}))                    # a live row: repair, else hold


if __name__ == "__main__":
    unittest.main()
