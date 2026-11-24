"""scripts/canary_log.py: a window of a superseded layout is kept but never counted, and `build` keeps the hand notes."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
import canary_log as CL  # noqa: E402


def _arm(d: Path, k: int, n: int = 6):
    d.mkdir(parents=True)
    (d / "reality-questions.json").write_text(json.dumps(
        {"probes": [{"probe": f"p{i}", "questions_reality": i < k} for i in range(n)]}))


class Superseded(unittest.TestCase):
    def test_disk_window_marked_superseded(self):
        with tempfile.TemporaryDirectory() as td:
            t = Path(td) / "T999"
            for name, mark in (("old", True), ("new", False)):
                w = t / "canary" / name
                _arm(w / "task", 3)
                _arm(w / "control-dressed", 4)
                (w / "window.txt").write_text("2026-11-24T09:00Z\n")
                if mark:
                    (w / CL.SUPERSEDED).write_text("superseded layout: re-made\n")
            rows = {r["window"]: r for r in CL.disk_windows(t)}
            self.assertEqual(rows["old"]["window_verdict"], "superseded")
            self.assertIn("re-made", rows["old"]["superseded"])
            self.assertEqual(rows["new"]["window_verdict"], "?")
            self.assertNotIn("superseded", rows["new"])
            rr = [{**r, "task": "T999", "pooled_verdict": "superseded", "lighting_label": "normal"} for r in rows.values()]
            self.assertEqual(CL.rate(rr, lambda r: r["lighting_label"]), {})   # never counted

    def test_manual_tail_kept(self):
        with tempfile.TemporaryDirectory() as td:
            md = Path(td) / "canary-log.md"
            self.assertEqual(CL.manual_tail(md), "")
            md.write_text("# log\n\n## Coverage\n- x\n\n## Rulings (manual notes; re-append)\n- r1\n\n## Manual entries (w)\n- n1\n")
            tail = CL.manual_tail(md)
            self.assertTrue(tail.startswith("\n## Rulings (manual notes"))
            self.assertIn("- n1", tail)
            self.assertNotIn("Coverage", tail)


if __name__ == "__main__":
    unittest.main()
