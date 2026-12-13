"""D99 note 13 item 2: per-arm refusal accounting from stored per-call records, and the canary log's columns."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))
import canary_log  # noqa: E402
from tasks import canary_refusals as CR  # noqa: E402


def answer(refused: list[bool], ok: bool = True) -> dict:
    return {"answer": "fine." if ok else "", "cause": "ok" if ok else "refused", "attempts": len(refused),
            "tries": [{"cause": "refused", "stop_reason": "refusal"} if r else {"cause": "ok"} for r in refused]}


def arm(root: Path, name: str, probes: dict) -> Path:
    d = root / name
    for p, answers in probes.items():
        (d / p).mkdir(parents=True)
        (d / p / "canary.json").write_text(json.dumps({"answers": answers, "attempts_max": 7}))
    (d / "reality-questions.json").write_text(json.dumps({"probes": [{"probe": p} for p in probes], "reviewed": True}))
    return d


class Refusals(unittest.TestCase):
    def test_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = arm(Path(tmp), "task", {"a": [answer([True, False]), answer([True] * 7, ok=False)],
                                        "b": [answer([False]), answer([False])]})
            r = CR.arm_refusals(d)
            self.assertEqual((r["calls"], r["refused_calls"], r["answers"], r["lost"]), (11, 8, 4, 1))
            self.assertEqual((r["lost_rate"], r["attempts_max"], r["worst_probe"], r["tries_recorded"]),
                             (0.25, 7, "a", 4))
            self.assertEqual([(q["q"], q["refused_calls"], q["lost"]) for q in r["by_question"]], [(1, 1, 0), (2, 7, 1)])
            self.assertTrue(r["over_lost_max"])
            h = CR.answers_with_history(d)
            self.assertEqual(sum(x["refused_then_answered"] for x in h), 1)
            self.assertIsNone(CR.arm_refusals(Path(tmp) / "missing"))

    def test_log_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Path(tmp) / "T1" / "canary" / "20261201T0000Z"
            arm(w, "task", {"a": [answer([False])] * 5})
            arm(w, "control-dressed", {"c": [answer([True] * 7, ok=False)] + [answer([False])] * 4})
            arm(w, "control", {"c": [answer([True, False])] * 5})
            cells = canary_log.refusal_cells({"dir": str(w / "task"), "control_run": str(w / "control-dressed")})
            self.assertEqual((cells["task_calls"], cells["dressed_refused"], cells["dressed_lost_rate"]), (5, 7, 0.2))
            self.assertEqual((cells["undressed_refused_by_q"], cells["void_10pct"], cells["attempts_max"]),
                             ("1/1/1/1/1", "void", "7"))
            self.assertTrue(set(canary_log.ARM_COLS))
            self.assertIn("task_lost_rate", canary_log.COLS)

    def test_void_records_are_not_malformed(self):
        rec = {"outcome": "not measurable (instrument)", "vs_dressed": {"windows": [
            {"dir": f"/x/T1/canary/w{i}/task", "at": f"t{i}", "reality_questions": 2, "probes": 6,
             "control_reality_questions": 3, "window": "void (instrument)"} for i in range(3)], "pooled": []}}
        w, pooled, probs = canary_log.record_windows(rec)
        self.assertEqual((probs, pooled, {x["window_verdict"] for x in w}), ([], "not-measurable", {"void"}))


if __name__ == "__main__":
    unittest.main()
