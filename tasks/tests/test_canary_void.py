"""D99 note 13 (rule void-v1, lineage 10 on): a window the instrument could not read is void, not a strike; fixed
re-asks for every arm, refusal rates per arm in the window record, at most two void windows per task per lineage."""
import json
import tempfile
import unittest
from pathlib import Path

from tasks import canary_refusals as CR
from tasks import validate as V


def w(d, tq, cq, window=None, at=None, ctrl=None, probes=6, **kw):
    if window is None:
        window = "inconclusive" if cq >= V.FLOOR else ("pass" if tq <= cq + 1 else "fail")
    return {"dir": d, "at": at or d, "control_run": ctrl or f"{d}/control-dressed", "reality_questions": tq,
            "control_reality_questions": cq, "probes": probes, "window": window, "a_formal_clean": True,
            "scene_singled_out": 0, **kw}


def void(d, tq=2, cq=3, lineage=10):
    return w(d, tq, cq, window=V.VOID, lineage=lineage, void=True)


def answer(calls_refused: list[bool], ok: bool = True) -> dict:
    tries = [{"cause": "refused", "stop_reason": "refusal"} if r else {"cause": "ok", "stop_reason": "end_turn"}
             for r in calls_refused]
    return {"question": "q", "answer": "fine." if ok else "", "cause": "ok" if ok else "refused",
            "attempts": len(tries), "tries": tries}


def write_arm(root: Path, name: str, probes: dict[str, list[dict]], reviewed: bool = True) -> tuple[Path, dict]:
    """An arm dir with reality-questions.json and one canary.json per probe; lost read off each probe's answers."""
    d = root / name
    rows = []
    for p, answers in probes.items():
        (d / p).mkdir(parents=True, exist_ok=True)
        (d / p / "canary.json").write_text(json.dumps({"answers": answers, "attempts_max": 7}))
        lost = sum(a["cause"] != "ok" for a in answers)
        rows.append({"probe": p, "questions_reality": False, "doubt_flags": [], "answers": [],
                     "lost": {"answers": len(answers), "empty": lost, "cut": 0, "refused": lost, "retried": 0,
                              "lost": lost, "lost_rate": lost / len(answers)}, "canary_version": "v2"})
    doc = {"probes": rows, "reviewed": reviewed, "canary_version": "v2"}
    (d / "reality-questions.json").write_text(json.dumps(doc))
    return d, doc


class Scope(unittest.TestCase):
    def test_keyed_on_authored_for(self):
        self.assertIsNone(V.canary_rule_of({"authored_for": 9}))
        self.assertIsNone(V.canary_rule_of({}))
        self.assertIsNone(V.canary_rule_of({"authored_for": "x"}))
        self.assertEqual(V.canary_rule_of({"authored_for": 10}), V.CANARY_RULE_VOID)
        self.assertEqual(V.canary_rule_of({"authored_for": 11}), V.CANARY_RULE_VOID)

    def test_every_lineage9_task_on_main_stays_on_the_old_path(self):
        for p in sorted((V.REPO / "tasks").glob("T9[0-9][0-9]/task.json")):
            t = json.loads(p.read_text())
            if t.get("authored_for") == 9:
                self.assertIsNone(V.canary_rule_of(t), p)


class Arms(unittest.TestCase):
    def test_record_counts_calls_refusals_and_voids_on_any_arm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ok5 = [answer([False])] * 5
            task = write_arm(root, "task", {f"p{i}": ok5 for i in range(6)})
            dressed = write_arm(root, "control-dressed", {f"c{i}": ok5 for i in range(6)})
            # the undressed control alone: probe c0 loses 4 of 5 answers after 7 refused calls each (4/30 > 10 %)
            und = {f"c{i}": ok5 for i in range(6)}
            und["c0"] = [answer([True] * 7, ok=False)] * 4 + [answer([True, True, False])]
            undressed = write_arm(root, "control", und)
            rec = V.window_arms_record(task[0], task[1], dressed, undressed, "v2")
            self.assertEqual(rec["attempts_max"], 7)
            self.assertEqual(rec["canary_rule"], "void-v1")
            self.assertTrue(rec["void"])
            self.assertEqual(rec["void_arms"], ["control"])
            c = rec["arms"]["control"]
            self.assertEqual((c["calls"], c["refused_calls"], c["lost"], c["answers"]), (28 + 3 + 25, 28 + 2, 4, 30))
            self.assertEqual(c["worst_probe"], "c0")
            self.assertEqual(c["by_question"][0]["q"], 1)
            self.assertEqual(rec["arms"]["task"]["refused_calls"], 0)
            self.assertFalse(rec["arms"]["task"]["over_lost_max"])
            clean = V.window_arms_record(task[0], task[1], dressed, None, "v2")
            self.assertFalse(clean["void"])

    def test_second_pass_counted_apart(self):
        with tempfile.TemporaryDirectory() as tmp:
            d, doc = write_arm(Path(tmp), "task", {"p0": [answer([False])] * 5})
            (d / "p0" / "canary.empty-1.json").write_text(json.dumps({"answers": [answer([True] * 7, ok=False)] * 5}))
            r = CR.arm_refusals(d, doc)
            self.assertEqual((r["calls"], r["second_pass_calls"], r["second_pass_refused"]), (5, 35, 35))

    def test_rerun_flag_defaults_to_the_old_path(self):
        import inspect
        self.assertTrue(inspect.signature(V.canary_probes).parameters["rerun_empty"].default)   # old path unchanged


class Void(unittest.TestCase):
    rec = {"canary_rule": "void-v1", "attempts_max": 7, "arms": {}, "void": True, "void_arms": ["task"]}

    def test_degraded_pass_is_void(self):
        rel = {"window": "pass", "instrument_blind": False}
        self.assertEqual(V.apply_void(rel, self.rec, 10)["window"], V.VOID)

    def test_degraded_fail_is_void(self):
        rel = {"window": "fail", "instrument_blind": False}
        self.assertEqual(V.apply_void(rel, self.rec, 10)["window"], V.VOID)
        self.assertEqual(V.apply_void({"window": V.DEGRADED}, self.rec, 10)["window"], V.VOID)
        self.assertEqual(V.apply_void({"window": "unreviewed"}, self.rec, 10)["window"], V.VOID)   # no review needed

    def test_blind_stays_blind_and_clean_unchanged(self):
        self.assertEqual(V.apply_void({"window": V.BLIND, "instrument_blind": True}, self.rec, 10)["window"], V.BLIND)
        ok = {**self.rec, "void": False, "void_arms": []}
        self.assertEqual(V.apply_void({"window": "fail"}, ok, 10)["window"], "fail")

    def test_void_replaced_and_next_two_pool(self):
        o = V.pooled_outcome_void([void("w1"), w("w2", 3, 3), w("w3", 3, 3)], 10)
        self.assertEqual((o["outcome"], o["voids"], o["pooled"][0]["windows"]), ("pass", ["w1"], ["w2", "w3"]))
        o = V.pooled_outcome_void([w("w1", 6, 2), void("w2"), w("w3", 6, 2)], 10)
        self.assertEqual(o["outcome"], "fail")
        self.assertEqual(o["pooled"][0]["windows"], ["w1", "w3"])
        o = V.pooled_outcome_void([void("w1"), void("w2"), w("w3", 2, 3), w("w4", 2, 3)], 10)
        self.assertEqual((o["outcome"], len(o["voids"])), ("pass", 2))

    def test_pending_after_a_void(self):
        self.assertEqual(V.pooled_outcome_void([void("w1")], 10)["outcome"], V.VOID_PENDING)
        self.assertEqual(V.pooled_outcome_void([void("w1"), void("w2")], 10)["outcome"], V.VOID_PENDING)
        self.assertEqual(V.pooled_outcome_void([void("w1"), w("w2", 2, 3)], 10)["outcome"], V.PENDING_2)

    def test_three_voids_not_measurable(self):
        o = V.pooled_outcome_void([void("w1"), void("w2"), void("w3")], 10)
        self.assertEqual((o["outcome"], len(o["voids"])), (V.NOT_MEASURABLE, 3))
        o = V.pooled_outcome_void([void("w1"), w("w2", 2, 3), void("w3"), void("w4")], 10)
        self.assertEqual(o["outcome"], V.NOT_MEASURABLE)

    def test_voids_count_per_lineage(self):
        old = [void("w1", lineage=10), void("w2", lineage=10), void("w3", lineage=10)]
        self.assertEqual(V.pooled_outcome_void(old, 10)["outcome"], V.NOT_MEASURABLE)
        o = V.pooled_outcome_void(old + [w("w4", 2, 3, lineage=11), w("w5", 2, 3, lineage=11)], 11)
        self.assertEqual((o["outcome"], o["voids"]), ("pass", []))

    def test_combine_carries_the_record(self):
        rel = {"dir": "/a", "at": "2026-12-01T10:00Z", "reality_questions": 2, "control_reality_questions": 3,
               "probes": 6, "window": V.VOID, "verdict": True, "verdict_v1": True, "canary_rule": "void-v1",
               "lineage": 10, "attempts_max": 7, "void": True, "void_arms": ["task"], "arms": {"task": {"calls": 40}},
               "instrument_degraded": True, "canary_version": "v2", "lost_task": {"lost_rate": 0.2}}
        out = V.combine_windows(None, rel, True, V.CANARY_RULE_VOID, 10)
        self.assertEqual((out["outcome"], out["canary_rule"]), (V.VOID_PENDING, "void-v1"))
        wd = out["windows"][0]
        self.assertEqual((wd["attempts_max"], wd["arms"]["task"]["calls"], wd["window"]), (7, 40, V.VOID))
        r2, r3 = ({**rel, "dir": d, "at": f"2026-12-01T1{i}:00Z"} for i, d in ((1, "/b"), (2, "/c")))
        out = V.combine_windows(V.combine_windows(out, r2, True, V.CANARY_RULE_VOID, 10), r3, True,
                                V.CANARY_RULE_VOID, 10)
        self.assertEqual(out["outcome"], V.NOT_MEASURABLE)

    def test_set_pool(self):
        t = V.set_pool({"validation": {"passed": False, "dropped": None, "not_measurable": {"lineage": 10}}})
        self.assertEqual(t["pool"], "not measurable")


class Lineage9Untouched(unittest.TestCase):
    """The old path: combine_windows without a rule is exactly D86's pooled_outcome (a degraded window outcome stays
    DEGRADED, never void or not measurable)."""

    def test_old_path(self):
        deg = w("w1", 2, 3, window=V.DEGRADED, instrument_degraded=True, canary_version="v2")
        deg2 = {**deg, "dir": "w2", "at": "w2"}
        out = V.combine_windows(V.combine_windows(None, deg, True), deg2, True)
        self.assertEqual(out, {"windows": out["windows"], **V.pooled_outcome(out["windows"]),
                               "admission": V.POOLED_RULE})
        self.assertEqual(out, V.combine_windows(V.combine_windows(None, deg, True, None, 9), deg2, True, None, 9))
        self.assertEqual(out["outcome"], V.DEGRADED)
        self.assertNotIn("canary_rule", out)


if __name__ == "__main__":
    unittest.main()
