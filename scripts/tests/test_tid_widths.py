"""4-digit task ids (L13 suite, T1000-T1999) in every scripts/ place that parses or matches a task id
(research/L13/tasks/ids.md): T1301 accepted, a T994-style id gives what it gave before, T12 / T12345 still refused."""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts import canary_log as CL  # noqa: E402
from scripts import dossier_check as DC  # noqa: E402
from scripts import era2 as E2  # noqa: E402
from scripts import era2_check as EC  # noqa: E402
from scripts import libhistory as LH  # noqa: E402
from scripts import libscan as LS  # noqa: E402
from scripts import lineages as LIN  # noqa: E402
from scripts import trainrepair as TR  # noqa: E402

NEW, OLD = "T1301", "T994"


class Anchored(unittest.TestCase):
    def test_full_id_regexes(self):
        for rx in (CL.TID, DC.TID_RE, E2.TID_RE, LIN.FT_TID):
            self.assertTrue(rx.match(NEW) and rx.match(OLD), rx.pattern)
            self.assertIsNone(rx.match("T12") or rx.match("T12345"), rx.pattern)

    def test_era2_helpers(self):
        self.assertEqual(E2.TID_RE.pattern, r"^T\d{3,4}$")
        with tempfile.TemporaryDirectory() as d:
            for t in (OLD, NEW, "T12345"):
                (Path(d) / t).mkdir()
            self.assertEqual(sorted(p.name for p in E2.TIDS.task_dirs(d, need=None)), [NEW, OLD])

    def test_era2_check_box_package_tids(self):
        exam = {"graduated": {"tasks": {OLD: 9}}, "first_time": {"tasks": {NEW: {}}, "dev": ["P4a", "T12345"]}}
        self.assertEqual(EC.box_package_tids(exam), [NEW, OLD])

    def test_lineages_authored_for(self):
        self.assertEqual(LIN.task_authored_for({"id": OLD}, None), 9)
        self.assertEqual(LIN.task_authored_for({"id": NEW}, None), 13)
        self.assertIsNone(LIN.task_authored_for({"id": "T12345"}, None))

    def test_trainrepair_cell_dir(self):
        for t in (NEW, OLD):
            m = TR.CELL_DIR.match(f"{t}-nominal-reg-s940120")
            self.assertEqual((m.group(1), m.group(2)), (t, "940120"))
        self.assertIsNone(TR.CELL_DIR.match("T12345-nominal-reg-s940120"))

    def test_canary_log_public_glob(self):
        with tempfile.TemporaryDirectory() as d:
            for t in (OLD, NEW):
                (Path(d) / "tasks" / t).mkdir(parents=True)
                (Path(d) / "tasks" / t / "task.json").write_text("{}")
            self.assertEqual([p.name for p in CL.TIDS.task_dirs(Path(d) / "tasks")], [NEW, OLD])


class InText(unittest.TestCase):
    def test_dossier_scen_re(self):
        self.assertEqual([m.group(1) for m in DC.SCEN_RE.finditer(f"x {NEW}/v:a/reg y {OLD}/nominal z")], [NEW, OLD])
        self.assertEqual(re.sub(r"T\d{3,4}", "<t>", f"{NEW} and {OLD}"), "<t> and <t>")

    def test_libhistory_sealed_hits(self):
        self.assertEqual(LH.sealed_hits(f"see {NEW}"), 1)
        self.assertEqual(LH.sealed_hits(f"see {OLD}"), 1)
        self.assertEqual(LH.sealed_hits("see T12345"), 0)

    def test_libscan_tid(self):
        self.assertEqual([m.group(1) for m in LS.TID.finditer(f"a {NEW} b {OLD} c tasks/{OLD} T12345")], [NEW, OLD])
        old = re.compile(r"(?<![A-Za-z0-9_+/])(T\d{3})(?![0-9])")
        for s in (f"a {OLD} b", f"x{OLD}", f"({OLD})", "T12345"):
            self.assertEqual(LS.TID.findall(s), old.findall(s), s)

    def test_libscan_keyed(self):
        rx = LS.KEYED["id literal key"]
        for t in (NEW, OLD):
            self.assertTrue(re.search(rx, f'{{"{t}": 1}}'), t)
            self.assertTrue(re.search(rx, f'TaskId::new("{t}")'), t)
        self.assertTrue(re.fullmatch(r"T\d{3,4}|P\d[a-z]?|[A-Z]\d{3}.*", NEW))


if __name__ == "__main__":
    unittest.main()
