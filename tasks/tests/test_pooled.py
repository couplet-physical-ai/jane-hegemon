"""D86: first-time admission on the pooled count of two canary windows (tasks T496 and up)."""
import json
import tempfile
import unittest
from pathlib import Path

from tasks import validate as V


def w(d, tq, cq, window=None, at=None, ctrl=None, a=True, scene=0, probes=6, **kw):
    if window is None:
        window = "inconclusive" if cq >= V.FLOOR else ("pass" if a and tq <= cq + 1 and not scene else "fail")
    return {"dir": d, "at": at or d, "control_run": ctrl or f"{d}/control-dressed", "reality_questions": tq,
            "control_reality_questions": cq, "probes": probes, "window": window, "a_formal_clean": a,
            "scene_singled_out": scene, **kw}


class Pooled(unittest.TestCase):
    def test_scope(self):
        self.assertFalse(V.pooled_admission("T495"))
        self.assertTrue(V.pooled_admission("T496"))
        self.assertTrue(V.pooled_admission("T512"))
        self.assertFalse(V.pooled_admission("P4a-control"))

    def test_one_window_is_pending_even_a_pass(self):
        self.assertEqual(V.pooled_outcome([w("w1", 2, 4)])["outcome"], V.PENDING_2)
        self.assertEqual(V.pooled_outcome([w("w1", 6, 3)])["outcome"], V.PENDING_2)

    def test_pooled_bar(self):
        # T478's two windows (3 vs 3, 6 vs 3): 9 > 6 + 2 -> fail
        o = V.pooled_outcome([w("w1", 3, 3), w("w2", 6, 3)])
        self.assertEqual((o["outcome"], o["pooled"][0]["reality_questions"], o["pooled"][0]["control_reality_questions"]),
                         ("fail", 9, 6))
        # T420's (7 vs 6) -> pass
        self.assertEqual(V.pooled_outcome([w("w1", 4, 2), w("w2", 3, 4)])["outcome"], "pass")
        self.assertEqual(V.pooled_outcome([w("w1", 4, 3), w("w2", 4, 3)])["outcome"], "pass")    # 8 <= 6 + 2
        self.assertEqual(V.pooled_outcome([w("w1", 5, 3), w("w2", 4, 3)])["outcome"], "fail")    # 9 > 8

    def test_a_and_c_must_hold_in_both(self):
        self.assertEqual(V.pooled_outcome([w("w1", 2, 3, a=False), w("w2", 2, 3)])["outcome"], "fail")
        self.assertEqual(V.pooled_outcome([w("w1", 2, 3), w("w2", 2, 3, scene=1)])["outcome"], "fail")

    def test_d_all_twelve(self):
        self.assertEqual(V.pooled_outcome([w("w1", 6, 4, window="fail"), w("w2", 6, 4, window="fail")])["outcome"],
                         "fail")   # 12 vs 8: b fails anyway; d is the rule for the saturated-control corner
        o = V.pooled_outcome([w("w1", 6, 5), w("w2", 6, 4, window="fail")])   # C 9 > 8: d holds; b 12 > 11 fails
        self.assertEqual(o["outcome"], "fail")
        self.assertTrue(o["pooled"][0]["d_not_all"])

    def test_floor_and_fresh_pair(self):
        o = V.pooled_outcome([w("w1", 6, 5), w("w2", 6, 5)])
        self.assertEqual((o["outcome"], o["pooled"][0]["window"]), (V.PENDING_2, "inconclusive"))
        o = V.pooled_outcome([w("w1", 6, 5), w("w2", 6, 5), w("w3", 2, 3), w("w4", 3, 3)])
        self.assertEqual((o["outcome"], len(o["pooled"])), ("pass", 2))
        o = V.pooled_outcome([w("w1", 6, 5), w("w2", 6, 5), w("w3", 6, 6), w("w4", 6, 5)])
        self.assertEqual(o["outcome"], "inconclusive x2 (control saturated)")

    def test_unusable_windows_are_skipped(self):
        wins = [w("w1", 2, 3), w("w2", 5, 3, window=V.BLIND), w("w3", 6, 3, window="fail", instrument_degraded=True,
                                                                   canary_version="v2"), w("w4", 3, 3)]
        o = V.pooled_outcome(wins)
        self.assertEqual((o["outcome"], o["pooled"][0]["windows"]), ("pass", ["w1", "w4"]))

    def test_a_pair_needs_two_control_runs(self):
        o = V.pooled_outcome([w("w1", 2, 3, ctrl="c1"), w("w2", 2, 3, ctrl="c1")])
        self.assertEqual(o["outcome"], V.PENDING_2)
        o = V.pooled_outcome([w("w1", 2, 3, ctrl="c1"), w("w2", 2, 3, ctrl="c1"), w("w3", 3, 3, ctrl="c2")])
        self.assertEqual((o["outcome"], o["pooled"][0]["windows"]), ("pass", ["w1", "w3"]))

    def test_combine_windows_pooled_mode(self):
        r1 = {"dir": "a/task", "at": "2026-11-21T01:00Z", "control_run": "a/control-dressed", "reality_questions": 3,
              "control_reality_questions": 3, "probes": 6, "window": "pass", "verdict": True, "verdict_v1": True,
              "a_formal_clean": True, "c_scene_singled_out": []}
        c1 = V.combine_windows(None, r1, pooled=True)
        self.assertEqual((c1["outcome"], c1["admission"]), (V.PENDING_2, V.POOLED_RULE))
        r2 = {**r1, "dir": "b/task", "at": "2026-11-21T01:40Z", "control_run": "b/control-dressed",
              "reality_questions": 4}
        c2 = V.combine_windows(c1, r2, pooled=True)
        self.assertEqual((c2["outcome"], [x["dir"] for x in c2["windows"]]), ("pass", ["a/task", "b/task"]))
        self.assertEqual(V.combine_windows(None, r1)["outcome"], "pass")   # the old rule: first deciding window

    def test_pending_is_not_ready(self):
        d = Path(tempfile.mkdtemp())
        names = ("learnability", "champion", "veil_canary", "seed_check", "parity")
        t = {"id": "T300", "validation": {n: {"pass": True} for n in names}}
        t["validation"]["veil_canary"] = {"pass": False, "lint_pass": True,
                                          "canary": {"outcome": V.PENDING_2, "vs_dressed": {"outcome": V.PENDING_2}}}
        (d / "task.json").write_text(json.dumps(t))
        from unittest import mock
        from tasks import reference as REF
        with mock.patch.object(REF, "needs_reference", lambda *a: False):
            v = V.write_validation(d, {}, d, None, sealed=False)
        t2 = json.loads((d / "task.json").read_text())
        self.assertFalse(v["passed"])
        self.assertIsNone(v["dropped"])
        self.assertIn("D86", v["pending"])
        self.assertEqual(t2["pool"], "pending")


class SharedControl(unittest.TestCase):
    def setUp(self):
        self.src = Path(tempfile.mkdtemp())
        (self.src / "window.txt").write_text("2026-11-21T01:00Z\n")
        for arm in ("control", "control-dressed"):
            (self.src / arm).mkdir()
            (self.src / arm / "reality-questions.json").write_text(json.dumps(
                {"reviewed": True, "agent_md_sha256": "abc", "canary_version": "v2",
                 "probes": [{"probe": "p", "canary_version": "v2"}]}))

    def test_ok_within_30_min(self):
        c, dd = V.shared_control(self.src, "2026-11-21T01:25Z", "abc", "v2")
        self.assertTrue(c["reviewed"] and dd["reviewed"])

    def test_degraded_control_is_never_shared(self):
        d = json.loads((self.src / "control-dressed" / "reality-questions.json").read_text())
        d["probes"] = [{"probe": f"p{i}", "canary_version": "v2",
                        "lost": {"answers": 5, "lost": 1 if i < 4 else 0}} for i in range(6)]   # 4/30 = 13 %
        (self.src / "control-dressed" / "reality-questions.json").write_text(json.dumps(d))
        with self.assertRaises(SystemExit) as e:
            V.shared_control(self.src, "2026-11-21T01:10Z", "abc", "v2")
        self.assertIn("degraded", str(e.exception))

    def test_gap_counts_unrecorded_windows_on_disk(self):
        root = Path(tempfile.mkdtemp())
        (root / "r1").mkdir()
        (root / "r1" / "window.txt").write_text("2026-11-21T01:00Z\n")
        (root / "r1-w2" / "task" / "p").mkdir(parents=True)
        f = root / "r1-w2" / "task" / "p" / "canary.json"
        f.write_text("{}")
        import os
        os.utime(f, (1763690400, 1763690400))   # 2025-11-21T02:00Z
        self.assertEqual(V.window_dirs_at(root), "2026-11-21T01:00Z")
        (root / "r1-w2" / "window.txt").write_text("2026-11-21T01:40Z\n")
        self.assertEqual(V.window_dirs_at(root), "2026-11-21T01:40Z")

    def test_control_health_before_task_windows(self):
        self.assertTrue(V.control_health(self.src)["ok"])
        d = json.loads((self.src / "control" / "reality-questions.json").read_text())
        d["probes"] = [{"probe": f"p{i}", "lost": {"answers": 5, "lost": 1 if i < 4 else 0}} for i in range(6)]
        (self.src / "control" / "reality-questions.json").write_text(json.dumps(d))
        h = V.control_health(self.src)
        self.assertFalse(h["ok"])
        self.assertTrue(h["control"]["degraded"])
        self.assertEqual(V.main(["--control-health", str(self.src)]), 1)

    def test_refusals(self):
        for at, sha, ver in (("2026-11-21T01:31Z", "abc", "v2"), ("2026-11-21T01:10Z", "zzz", "v2"),
                             ("2026-11-21T01:10Z", "abc", "v1")):
            with self.assertRaises(SystemExit):
                V.shared_control(self.src, at, sha, ver)
        d = json.loads((self.src / "control-dressed" / "reality-questions.json").read_text())
        d["reviewed"] = False
        (self.src / "control-dressed" / "reality-questions.json").write_text(json.dumps(d))
        with self.assertRaises(SystemExit):
            V.shared_control(self.src, "2026-11-21T01:10Z", "abc", "v2")


if __name__ == "__main__":
    unittest.main()
