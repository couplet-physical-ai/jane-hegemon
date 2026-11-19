"""tasks.validate's luma floor (D77): a task arm on near-dark frames makes the canary window instrument-blind."""
import tempfile
import unittest
from pathlib import Path

from tasks import validate as V


def row(name, questions=False):
    return {"probe": name, "canary_pass": True, "canary_sim_fail": False, "auto_questions_reality": questions,
            "questions_reality": questions, "other_fail_flags": [], "usd": 0.1, "answers": [{}] * 5,
            "frames": [f"{name}_top.jpg"],
            "lost": {"answers": 5, "empty": 0, "cut": 0, "refused": 0, "retried": 0, "lost": 0, "lost_rate": 0.0}}


def doc(questioning, luma=None, with_luma=True):
    d = {"probes": [row(f"p{i}", questions=i < questioning) for i in range(6)], "reviewed": True,
         "canary_version": "v2"}
    if with_luma:
        d["frames_luma"] = luma
    return d


class Floor(unittest.TestCase):
    def test_dark_pass_is_blind(self):
        r = V.relative_verdict(doc(1, {"median": 25.0, "n": 18}), doc(4, with_luma=False), Path("/x"))
        self.assertTrue(r["verdict"])          # the counts alone would pass ...
        self.assertTrue(r["instrument_blind"])
        self.assertEqual(r["window"], V.BLIND)  # ... but the window is not evidence

    def test_dark_fail_is_blind_too(self):
        r = V.relative_verdict(doc(6, {"median": 18.0, "n": 18}), doc(3, with_luma=False), Path("/x"))
        self.assertEqual(r["window"], V.BLIND)

    def test_lit_window_decides(self):
        r = V.relative_verdict(doc(2, {"median": 57.0, "n": 18}), doc(4, with_luma=False), Path("/x"))
        self.assertEqual((r["window"], r["instrument_blind"]), ("pass", False))

    def test_unmeasurable_fails_closed_and_unmeasured_is_not_gated(self):
        r = V.relative_verdict(doc(1, {"median": None, "n": 0}), doc(4, with_luma=False), Path("/x"))
        self.assertEqual(r["window"], V.BLIND)
        r = V.relative_verdict(doc(1, with_luma=False), doc(4, with_luma=False), Path("/x"))
        self.assertEqual(r["window"], "pass")   # a record from before D77: no measurement, no gate

    def test_blind_never_decides_and_names_the_outcome(self):
        blind = {**V.relative_verdict(doc(1, {"median": 25.0, "n": 18}), doc(4, with_luma=False), Path("/x")),
                 "dir": "/w1", "at": "2026-11-19T07:00Z"}
        out = V.combine_windows(None, blind)
        self.assertEqual(out["outcome"], V.BLIND)
        self.assertEqual(out["windows"][0]["frames_luma_median"], 25.0)
        lit = {**V.relative_verdict(doc(6, {"median": 60.0, "n": 18}), doc(3, with_luma=False), Path("/x")),
               "dir": "/w2", "at": "2026-11-19T09:00Z"}
        self.assertEqual(V.combine_windows(out, lit)["outcome"], "fail")

    def test_frames_luma_reads_the_probe_frames(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("PIL not installed")
        with tempfile.TemporaryDirectory() as td:
            d = doc(0)
            for i, r in enumerate(d["probes"]):
                (Path(td) / r["probe"] / "frames").mkdir(parents=True)
                Image.new("L", (8, 8), 20 + 10 * i).save(Path(td) / r["probe"] / "frames" / r["frames"][0])
            lu = V.frames_luma(Path(td), d)
            self.assertEqual((lu["n"], lu["min"], lu["max"], lu["median"]), (6, 20.0, 70.0, 45.0))
            self.assertFalse(V.luma_blind(lu))
            self.assertTrue(V.luma_blind(V.frames_luma(Path(td) / "missing", d)))


if __name__ == "__main__":
    unittest.main()
