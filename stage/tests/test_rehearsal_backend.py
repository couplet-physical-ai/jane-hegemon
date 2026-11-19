"""Exam key night.rehearsal_backend (lineage 4+, stage/rehearsalroute.py; worker mj-sense, Nov 19): the night's rehearsal
cells on Isaac whatever D33's routing says; dev, guard, held-out and the day unchanged; lineages without the key exactly
as before. And option (iii), every L2-off cell on Isaac: the exam without `routing`, the lineage 1-2 path. Fakes only."""
from __future__ import annotations

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import rehearsalroute as RR

REPO = Path(__file__).resolve().parents[2]
GATE = ["nominal", "v1:different_ball", "v1:friction_low", "v1:distractors_near", "v1:nudge_boat", "v2:stall_short",
        "v2:stall_long", "v2:missing_object"]
PHASES = ("day", "rehearse", "dev-off", "dev-on", "g0-guard", "guard", "heldout", "final")


def exam(n: int) -> dict:
    """Lineage n's exam in the D33-routed shape these tests pin: lineage 4 has no routing since D65 (everything on
    Isaac), so its routed shape borrows lineage 3's routing block."""
    e = json.loads((REPO / "pack" / "exams" / f"lineage-{n}.json").read_text())
    if "routing" not in e and n >= 4:
        e["routing"] = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())["routing"]
    return e


def with_key(n: int) -> dict:
    e = exam(n)
    e["night"] = {**e["night"], "rehearsal_backend": "isaac"}
    return e


def no_routing(n: int) -> dict:
    e = exam(n)
    e.pop("routing")
    return e


CELLS = [{"scenario": "P4a/nominal/reg", "rep": 0, "seed": 940100},            # D33-gated: MuJoCo under routing
         {"scenario": "P4a/v1:camera_noise/reg", "rep": 0, "seed": 940240},    # RGB: always Isaac
         {"scenario": "P4a/v2:stall_long/hard", "rep": 1, "seed": 940861}]     # D33-gated


class Key(unittest.TestCase):
    def test_check(self):
        self.assertIsNone(RR.check(None))
        self.assertIsNone(RR.check({}))
        self.assertIsNone(RR.check({"rerun_discordant": 2}))
        self.assertEqual(RR.check({"rehearsal_backend": "isaac"}), "isaac")
        for bad in ("mujoco", "Isaac", "", None, 1, ["isaac"]):
            with self.assertRaises(ValueError):
                RR.check({"rehearsal_backend": bad})

    def test_no_key_no_change(self):
        """Lineages 2-4 as committed carry no key: every phase gets the exam's own routing (None for lineage 2)."""
        for n in (2, 3, 4):
            e = exam(n)
            self.assertNotIn("rehearsal_backend", e.get("night") or {})
            for ph in PHASES:
                self.assertEqual(RR.routing_for(e, ph), e.get("routing"), (n, ph))

    def test_key_takes_only_the_rehearsal_off_routing(self):
        for n in (3, 4):
            e = with_key(n)
            self.assertIsNone(RR.routing_for(e, "rehearse"))
            for ph in PHASES:
                if ph != "rehearse":
                    self.assertEqual(RR.routing_for(e, ph), exam(n)["routing"], (n, ph))

    def test_key_without_routing_is_a_no_op(self):
        e = no_routing(4)
        e["night"]["rehearsal_backend"] = "isaac"
        for ph in PHASES:
            self.assertIsNone(RR.routing_for(e, ph))

    def test_the_exam_files_are_untouched(self):
        """The key is ready to add, not added: no lineage exam file carries it."""
        for f in sorted((REPO / "pack" / "exams").glob("lineage-*.json")):
            self.assertNotIn("rehearsal_backend", f.read_text(), f.name)


class Round(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-rehb-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def jobs(self, ex: dict, phase: str, l2_on: bool = False) -> dict:
        from stage import round as R
        seen = []

        def fake_run_job(job, **kw):
            seen.append(job)
            return []
        with mock.patch.object(R, "EXAM", ex), mock.patch("stage.exam.compile_cells", return_value=[]), \
                mock.patch("stage.lanes.run_job", side_effect=fake_run_job):
            R.run_cells(self.tmp / "run", "c1", phase, "train" if phase == "rehearse" else "dev", CELLS,
                        self.tmp / "nolib", l2_on, None, False, self.tmp / "out" / phase)
        return seen[-1]

    def test_rehearsal_job_has_no_routing_under_the_key(self):
        job = self.jobs(with_key(4), "rehearse")
        self.assertNotIn("routing", job)
        self.assertEqual(job["backend"], "isaac")
        self.assertIn("tail_cutoff", job)            # the rest of the rehearsal job as before

    def test_without_the_key_the_rehearsal_job_is_routed_as_before(self):
        for n in (3, 4):
            self.assertEqual(self.jobs(exam(n), "rehearse").get("routing"), exam(n)["routing"])
        self.assertNotIn("routing", self.jobs(exam(2), "rehearse"))

    def test_scored_jobs_keep_the_routing_under_the_key(self):
        for ph in ("dev-off", "g0-guard", "guard"):
            self.assertEqual(self.jobs(with_key(4), ph).get("routing"), exam(4)["routing"], ph)
        self.assertEqual(self.jobs(with_key(4), "dev-on", True).get("routing"), exam(4)["routing"])  # L2 on: Isaac anyway

    def test_job_identical_but_for_routing(self):
        """The key changes one thing on a rehearsal job: the routing key is gone. Everything else is byte-identical."""
        a, b = self.jobs(exam(4), "rehearse"), self.jobs(with_key(4), "rehearse")
        a.pop("routing")
        self.assertEqual(a, b)

    def test_no_routing_puts_every_phase_on_isaac(self):
        """Option (iii): the exam without `routing` (rehearsals, dev, guard, held-out all on Isaac)."""
        for ph in ("rehearse", "dev-off", "g0-guard", "guard"):
            self.assertNotIn("routing", self.jobs(no_routing(4), ph), ph)

    def arm_events(self, ex: dict, phase: str) -> list[tuple[str, int]]:
        from stage import round as R
        run = Path(tempfile.mkdtemp(dir=self.tmp))
        with mock.patch.object(R, "EXAM", ex):
            rows = R.arm(run, "c1", phase, "train" if phase == "rehearse" else "dev", CELLS, run / "nolib", False, None,
                         True, cache_name=f"{phase}-x")
        self.assertEqual(len(rows), 3)
        evs = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
        return [(e["backend"], e["n"]) for e in evs if e["event"] == "arm-started"]

    def test_arm_events_follow_the_job(self):
        self.assertEqual(self.arm_events(exam(4), "rehearse"), [("mujoco", 2), ("isaac", 1)])      # as before
        self.assertEqual(self.arm_events(with_key(4), "rehearse"), [("isaac", 3)])
        self.assertEqual(self.arm_events(with_key(4), "dev-off"), [("mujoco", 2), ("isaac", 1)])   # dev unchanged
        self.assertEqual(self.arm_events(no_routing(4), "dev-off"), [("isaac", 3)])

    def test_arm_backends_default_phase_is_unchanged(self):
        from stage import round as R
        with mock.patch.object(R, "EXAM", with_key(4)):
            self.assertEqual([(b, len(c)) for b, c in R.arm_backends(CELLS, False)], [("mujoco", 2), ("isaac", 1)])


class NightRule(unittest.TestCase):
    def test_accepts_the_key_and_keeps_it_off_every_night_surface(self):
        from night import run as NR
        base = NR.night_rule(copy.deepcopy(exam(4)["night"]))
        got = NR.night_rule(copy.deepcopy(with_key(4)["night"]))
        self.assertEqual(got, base)                   # validated, never passed on: nothing in the night can show it
        self.assertNotIn("rehearsal_backend", json.dumps(got))

    def test_refuses_another_value(self):
        from night import run as NR
        for bad in ("mujoco", "gpu", True):
            with self.assertRaises(ValueError):
                NR.night_rule({**exam(4)["night"], "rehearsal_backend": bad})

    def test_lineage3_rule_unchanged(self):
        from night import run as NR
        self.assertEqual(NR.night_rule(exam(3)["night"]),
                         {"rerun_discordant": 2, "ship_floor": 2, "hard_cap": True,
                          "defer_gate": {"ratio": 1.25, "slack": 0.5}, "tz": "America/New_York"})


class Capacity(unittest.TestCase):
    def test_pass_orders_and_night_cap(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("capacity_plan", REPO / "scripts" / "capacity_plan.py")
        cp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cp)
        self.assertEqual(cp.pass_orders(exam(4)), (52, 32))              # today (D63's plan)
        self.assertEqual(cp.pass_orders(with_key(4)), (84, 0))
        self.assertEqual(cp.pass_orders(no_routing(4)), (84, 0))
        # D63's count (both libraries of a pass; baseline_cached=False)
        p0 = cp.build(exam(4), achievable=60, baseline_cached=False)
        self.assertEqual((p0["lanes_per_night"], p0["lanes_per_night_min"], p0["nights_max"]), (10, 7, 6))
        for lanes, nmax in ((60, 5), (70, 6), (80, 6)):
            p = cp.build(with_key(4), achievable=lanes, baseline_cached=False)
            self.assertEqual((p["lanes_per_night"], p["lanes_per_night_min"]), (16, 11))
            self.assertEqual(p["lanes_needed"], 96)
            self.assertEqual(p["nights_max"], nmax, lanes)
            self.assertEqual(p["mujoco_lanes_needed"], 0)
        # D64 (the default): the shared baseline counts once, so a pass is the new library's 84 Isaac orders
        for lanes in (60, 70, 80):
            p = cp.build(with_key(4), achievable=lanes)
            self.assertEqual((p["lanes_per_night"], p["lanes_per_night_min"], p["lanes_needed"], p["nights_max"]),
                             (8, 6, 48, 6))


if __name__ == "__main__":
    unittest.main()
