"""tasks.kit.multistep (D99 family 9): the ordered multi-goal referee on fake traces, the stage configs, and the
packages that use it (pure: no lab tree)."""
import json
import unittest
from pathlib import Path

from tasks import kit as K
from tasks.kit import multistep as M
from ci import withheld as WH

ROOT = Path(__file__).resolve().parents[2]
J_OPEN = {"kind": "joint", "machine": "d", "joint": "slide", "min": 0.07}
J_SHUT = {"kind": "joint", "machine": "d", "joint": "slide", "max": 0.015}
BOX = {"center": [0.0, 0.0, 0.0], "half": [0.09, 0.117, 0.06], "frame": "drawer"}
TRAY = {"center": [0.45, -0.3, 0.81], "half": [0.095, 0.085, 0.025]}
GOALS = [{"name": "opened", "at": J_OPEN},
         {"name": "out", "at": {"kind": "in_region", "object": "c", "not": True, "region": BOX}},
         {"name": "in_tray", "at": {"kind": "in_region", "object": "c", "region": TRAY}},
         {"name": "closed", "at": J_SHUT}]


def snap(t, q, carton, drawer_x):
    return {"t": t, "joint": {"d/slide": q}, "obj": {"c": [*carton, 0, 0, 0, 1], "drawer": [drawer_x, -0.04, 0.833, 0, 0, 0, 1]}}


def job(order="good"):
    """A fake trace of the take-out job: open, carton out, carton in the tray, close (or the steps out of order)."""
    inside = lambda dx: [0.63 - dx, -0.04, 0.822]   # noqa: E731 - the carton rides the drawer
    tr = [snap(0.0, 0.0, inside(0), 0.68), snap(5.0, 0.1, inside(0.1), 0.58)]
    if order == "good":
        tr += [snap(10.0, 0.1, [0.5, -0.2, 0.9], 0.58), snap(15.0, 0.1, [0.45, -0.3, 0.81], 0.58),
               snap(20.0, 0.0, [0.45, -0.3, 0.81], 0.68)]
    elif order == "closed_first":   # the drawer shut with the carton still in it, then forced... the carton never left
        tr += [snap(10.0, 0.0, inside(0), 0.68)]
    elif order == "never_closed":
        tr += [snap(10.0, 0.1, [0.5, -0.2, 0.9], 0.58), snap(15.0, 0.1, [0.45, -0.3, 0.81], 0.58)]
    return tr


class TestSequence(unittest.TestCase):
    def test_good_order(self):
        t = M.sequence(GOALS, job("good"))
        self.assertEqual(t, {"opened": 5.0, "out": 10.0, "in_tray": 15.0, "closed": 20.0})

    def test_closed_at_start_does_not_count(self):
        # the drawer is shut at t=0: "closed" must come after the carton reached the tray
        t = M.sequence(GOALS, job("never_closed"))
        self.assertIsNone(t["closed"])
        self.assertEqual(t["in_tray"], 15.0)

    def test_break_stops_later_goals(self):
        t = M.sequence(GOALS, job("closed_first"))
        self.assertEqual(t["opened"], 5.0)
        self.assertIsNone(t["out"])
        self.assertIsNone(t["in_tray"])
        self.assertIsNone(t["closed"])

    def test_frame_region_follows_the_drawer(self):
        s = snap(0.0, 0.1, [0.53, -0.04, 0.822], 0.58)   # inside the drawer opened 100 mm
        self.assertFalse(M.at_ok(GOALS[1]["at"], s))
        s2 = snap(0.0, 0.0, [0.53, -0.04, 0.822], 0.68)  # same point, drawer shut: outside its box
        self.assertTrue(M.at_ok(GOALS[1]["at"], s2))

    def test_quaternion_order_xyzw(self):
        # a frame turned 90 degrees about z (Pose.to_list order): the region's long axis turns with it
        q = [0.0, 0.0, 0.7071068, 0.7071068]
        reg = {"center": [0.0, 0.0, 0.0], "half": [0.10, 0.01, 0.05], "frame": "f"}
        s = {"obj": {"c": [0.0, 0.08, 0.0, 0, 0, 0, 1], "f": [0.0, 0.0, 0.0, *q]}}
        self.assertTrue(M.at_ok({"kind": "in_region", "object": "c", "region": reg}, s))
        self.assertTrue(M.at_ok({"kind": "upright", "object": "c"}, s))
        lying = {"obj": {"c": [0, 0, 0, 0.7071068, 0, 0, 0.7071068]}}
        self.assertFalse(M.at_ok({"kind": "upright", "object": "c"}, lying))

    def test_missing_reading_is_not_reached(self):
        self.assertIsNone(M.at_ok(J_OPEN, {"t": 0, "joint": {}, "obj": {}}))


class TestCombine(unittest.TestCase):
    def test_all_or_nothing_and_partial(self):
        times = M.sequence(GOALS, job("never_closed"))
        end = {"opened": [], "out": [], "in_tray": [["in_tray", True], ["at_rest", True]], "closed": [["closed", False]]}
        out = M.combine(GOALS, times, end, True)
        self.assertFalse(out["success"])
        self.assertEqual(out["checks"], [["opened", True], ["out", True], ["in_tray", True], ["closed", False]])
        sg = out["subgoals"]
        self.assertEqual((sg["of"], sg["reached"], sg["in_order"], sg["frac"]), (4, 3, 3, 0.75))

    def test_success(self):
        times = M.sequence(GOALS, job("good"))
        end = {"opened": [], "out": [], "in_tray": [["in_tray", True]], "closed": [["closed", True]]}
        out = M.combine(GOALS, times, end, True)
        self.assertTrue(out["success"])
        self.assertEqual(out["subgoals"]["in_order"], 4)

    def test_no_trace_never_assumes_order(self):
        end = {"opened": [], "out": [], "in_tray": [["in_tray", True]], "closed": [["closed", True]]}
        out = M.combine(GOALS, M.sequence(GOALS, None), end, False)
        self.assertFalse(out["success"])
        self.assertEqual(out["subgoals"]["in_order"], 0)

    def test_end_check_failure_counts_against_the_goal(self):
        times = M.sequence(GOALS, job("good"))
        end = {"opened": [], "out": [], "in_tray": [["in_tray", True], ["released", False]], "closed": [["closed", True]]}
        out = M.combine(GOALS, times, end, True)
        self.assertFalse(out["success"])
        self.assertEqual(out["subgoals"]["in_order"], 2)
        self.assertEqual(out["subgoals"]["reached"], 3)


class TestConfig(unittest.TestCase):
    def test_check_cfg(self):
        self.assertEqual(M.check_cfg({"gt_cfg": {"goals": GOALS[:3] + [{**GOALS[3], "checks": [{"kind": "joint"}]}]}}), [])
        self.assertTrue(M.check_cfg({"gt_cfg": {"goals": GOALS}}))   # the last goal has no end checks
        self.assertTrue(M.check_cfg({"gt_cfg": {"goals": [{"name": "a", "at": {"kind": "teleport"}}, GOALS[3]]}}))

    def test_stage_metas_union_of_movables(self):
        meta = {"id": "T999", "gt": "x:y", "routine_cfg": {"chain": {"stages": [
            {"name": "a", "routine": "m:A", "cfg": {"target": {"name": "drawer"}}},
            {"name": "b", "routine": "m:B", "cfg": {"target": {"name": "carton"}, "movable": ["lid"]}}]}}}
        sm = M.stage_metas(meta)
        self.assertEqual([n for n, _, _ in sm], ["a", "b"])
        for _, _, m in sm:
            self.assertEqual(sorted(m["routine_cfg"]["movable"]), ["carton", "drawer", "lid"])
        self.assertEqual(sm[1][2]["routine_cfg"]["target"]["name"], "carton")


class TestPackages(unittest.TestCase):
    def test_family9_packages(self):
        for td in K.task_dirs(ROOT / "tasks" if (ROOT / "tasks").is_dir() else ROOT):
            t = json.loads((td / "task.json").read_text())
            if t.get("family") != 9:
                continue
            if (t.get("gt_cfg") or {}).get("chain"):
                continue   # an L13 chain (10-30 stages): judged and checked by tasks.kit.chainjudge, not family 9's 3-6 rule
            self.assertEqual(M.check_cfg(t), [], td.name)
            st = t["routine_cfg"]["chain"]["stages"]
            self.assertTrue(3 <= len(t["gt_cfg"]["goals"]) <= 6, td.name)
            self.assertTrue(len(st) >= 2, td.name)
            self.assertIn(t.get("pool"), ("prototype", "ready", "pending", "dropped"))
            if WH.subtest_skip(self, WH.isaac_reason(td), task=td.name):
                continue
            for c in t["conditions"]:
                for p in t["profiles"]:
                    spec = K.base_episode(td, c, p, K.seed_for(t, c, p, 16))
                    self.assertGreaterEqual(spec["episode_timeout_s"], 3600)


if __name__ == "__main__":
    unittest.main()


class JobReason(unittest.TestCase):
    """routine_cfg chain.job_reason (opt-in): a withheld chain branch's step reports the job-level fact."""

    def test_off_keeps_the_stage_text(self):
        self.assertEqual(M.job_reason({}, "alternate", "item not found at the pick spot"), "item not found at the pick spot")
        self.assertEqual(M.job_reason({"job_reason": False}, "redo", "x"), "x")

    def test_on_reports_the_job(self):
        self.assertEqual(M.job_reason({"job_reason": True}, "alternate", "item not found"), M.JOB_REASON["alternate"])
        self.assertEqual(M.job_reason({"job_reason": True}, "redo", "item not found"), M.JOB_REASON["redo"])
        self.assertEqual(M.job_reason({"job_reason": True}, None, "item not found"), "item not found")

    def test_job_text_is_veil_clean(self):
        import re
        pats = [ln.strip() for ln in (ROOT.parent / "veil" / "vocabulary.txt").read_text().splitlines()
                if ln.strip() and not ln.startswith("#")]
        for t in M.JOB_REASON.values():
            self.assertFalse([p for p in pats if re.search(p, t, re.I)], t)
