"""tasks.validate's lost-answer accounting (D69): per arm lost rates, and the asymmetric degraded gate."""
import os
import unittest
from pathlib import Path
from unittest import mock

from tasks import validate as V


def row(name, lost, n=5, questions=False):
    return {"probe": name, "canary_pass": True, "canary_sim_fail": False, "auto_questions_reality": questions,
            "questions_reality": questions, "other_fail_flags": [], "usd": 0.1, "answers": [{}] * n,
            "lost": {"answers": n, "empty": lost, "cut": 0, "refused": lost, "retried": lost, "lost": lost,
                     "lost_rate": lost / n}}


def doc(losts, questioning=0):
    return {"probes": [row(f"p{i}", lo, questions=i < questioning) for i, lo in enumerate(losts)], "reviewed": True}


class LostRate(unittest.TestCase):
    def test_pooled(self):
        lo = V.lost_of(doc([0, 1, 0, 2, 0, 0]))
        self.assertEqual((lo["answers"], lo["lost"], lo["lost_rate"], lo["degraded"]), (30, 3, 0.1, False))
        self.assertTrue(V.lost_of(doc([0, 1, 0, 2, 1, 0]))["degraded"])
        v = V.canary_verdict(doc([5, 5, 5, 5, 5, 5]))
        self.assertTrue(v["instrument_degraded"])
        self.assertEqual(v["lost"]["lost_rate"], 1.0)

    def test_error_path_counts_lost_and_old_rows_skip(self):
        d = {"probes": [{**row("a", 0), "lost": {"answers": 0}}, {k: v for k, v in row("b", 0).items() if k != "lost"},
                        row("c", 0)]}
        lo = V.lost_of(d)
        self.assertEqual((lo["answers"], lo["lost"]), (10, 5))


class Gate(unittest.TestCase):
    """The gate as it acts on a gated canary version (v1 is record-only)."""

    def setUp(self):
        patcher = mock.patch.object(V, "GATED_VERSIONS", {"v1"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def rel(self, t_lost, c_lost, t_q=1, c_q=1):
        return V.relative_verdict(doc(t_lost, t_q), doc(c_lost, c_q), Path("/x"))

    def test_clean_pass(self):
        r = self.rel([0] * 6, [0] * 6)
        self.assertEqual((r["window"], r["instrument_degraded"]), ("pass", False))

    def test_degraded_pass_is_inconclusive(self):
        for t, c in (([2] * 6, [0] * 6), ([0] * 6, [2] * 6)):   # either arm over 10 %
            r = self.rel(t, c)
            self.assertEqual((r["window"], r["instrument_degraded"], r["verdict"]), (V.DEGRADED, True, True))
        self.assertEqual(self.rel([2] * 6, [0] * 6)["lost_task"]["lost_rate"], 0.4)

    def test_degraded_fail_stays_fail(self):
        r = self.rel([2] * 6, [2] * 6, t_q=4, c_q=1)
        self.assertEqual((r["window"], r["instrument_degraded"]), ("fail", True))

    def test_switch_off(self):
        with mock.patch.dict(os.environ, {"JH_CANARY_GATE_DEGRADED": "0"}):
            self.assertEqual(self.rel([2] * 6, [0] * 6)["window"], "pass")

    def test_saturated_control_stays_inconclusive(self):
        self.assertEqual(self.rel([2] * 6, [0] * 6, c_q=5)["window"], "inconclusive")

    def test_combine(self):
        deg = {**self.rel([2] * 6, [0] * 6), "dir": "/a", "at": "2026-11-19T03:00Z"}
        out = V.combine_windows(None, deg)
        self.assertEqual(out["outcome"], V.DEGRADED)
        self.assertTrue(out["windows"][0]["instrument_degraded"])
        self.assertEqual(out["windows"][0]["lost_rate_task"], 0.4)
        ok = {**self.rel([0] * 6, [0] * 6), "dir": "/b", "at": "2026-11-19T04:00Z"}
        self.assertEqual(V.combine_windows(out, ok)["outcome"], "pass")
        deg2 = {**deg, "dir": "/c", "at": "2026-11-19T05:00Z"}
        self.assertEqual(V.combine_windows(out, deg2)["outcome"], V.DEGRADED)   # two degraded: not "x2 saturated"


class Versions(unittest.TestCase):
    def test_v1_records_only(self):
        r = V.relative_verdict(doc([2] * 6, 1), doc([0] * 6, 1), Path("/x"))
        self.assertEqual((r["window"], r["instrument_degraded"], r["canary_version"]), ("pass", True, "v1"))

    def test_v2_gates_by_default(self):
        t, c = doc([2] * 6, 1), doc([0] * 6, 1)
        for r in t["probes"] + c["probes"]:
            r["canary_version"] = "v2"
        self.assertEqual(V.relative_verdict(t, c, Path("/x"))["window"], V.DEGRADED)

    def test_never_mixed(self):
        d2 = doc([0] * 6, 1)
        for r in d2["probes"]:
            r["canary_version"] = "v2"
        with self.assertRaises(SystemExit):
            V.relative_verdict(doc([0] * 6, 1), d2, Path("/x"))
        d2["probes"][0]["canary_version"] = "v1"
        self.assertEqual(V.canary_version_of(d2), "mixed")


if __name__ == "__main__":
    unittest.main()
