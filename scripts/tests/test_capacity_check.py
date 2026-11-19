"""Fleet floor check: capacity-incident events open when live lanes drop below the plan and close on recovery."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

from scripts import capacity_check as C


def status(*boxes):
    return {"boxes": [{"campaign": c, "state": s, "ready": r, "lanes": n, "name": nm} for nm, c, s, r, n in boxes]}


class Floor(unittest.TestCase):
    def setUp(self):
        self.runs = Path(tempfile.mkdtemp())
        self.run = self.runs / "lineage-3"
        (self.run / "rounds" / "g1-a" / "night").mkdir(parents=True)
        (self.run / "rounds" / "g1-a" / "night" / "phi.jsonl").write_text("x")
        (self.run / "state.json").write_text(json.dumps({"gen": 1, "examDigest": "e2572"}))

    def test_no_plan_no_check(self):
        ev, st = C.check(status(("b1", "jh-l1", "stopped", False, 0)), self.runs, {}, time.time())
        self.assertEqual((ev, st), ([], {}))

    def test_incident_opens_once_and_closes(self):
        (self.run / "capacity.json").write_text(json.dumps({"campaign": "jh-l1", "planned_lanes": 12}))
        low = status(("b1", "jh-l1", "running", True, 6), ("b2", "jh-l1", "stopped", False, 0), ("x", "jh-ft4b", "running", True, 6))
        ev, st = C.check(low, self.runs, {}, time.time())
        self.assertEqual(len(ev), 1)
        e = ev[0][1]
        self.assertEqual((e["state"], e["lanes_live"], e["lanes_planned"], e["nights_running"], e["boxes_down"]),
                         ("started", 6, 12, 1, ["b2"]))
        self.assertEqual(e["gen"], 1)
        ev2, st2 = C.check(low, self.runs, st, time.time())
        self.assertEqual(ev2, [])                       # still low: no repeat
        ok = status(("b1", "jh-l1", "running", True, 6), ("b2", "jh-l1", "running", True, 6))
        ev3, st3 = C.check(ok, self.runs, st2, time.time())
        self.assertEqual(ev3[0][1]["state"], "ended")
        self.assertEqual(ev3[0][1]["min_lanes"], 6)
        self.assertEqual(C.check(ok, self.runs, st3, time.time())[0], [])

    def test_ended_lineage_is_skipped(self):
        (self.run / "capacity.json").write_text(json.dumps({"planned_lanes": 12}))
        (self.run / "ended.json").write_text("{}")
        self.assertEqual(C.check(status(), self.runs, {}, time.time())[0], [])


if __name__ == "__main__":
    unittest.main()



class Reap(unittest.TestCase):
    """Nov 19: every run first reaps dead runners' lane reservations (stage status --reap); a failure never stops it."""

    def test_reap_runs_stage_status_reap_and_counts(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            led = Path(d) / "stage-lanes.json"
            led.write_text(json.dumps({"lanes": {"a": {}, "b": {}}}))
            calls = []

            def fake_run(argv, **kw):
                calls.append(argv)
                led.write_text(json.dumps({"lanes": {"a": {}}}))
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(C.subprocess, "run", fake_run), mock.patch.dict(C.os.environ, {"JH_FLEET_DIR": d}):
                out = C.reap()
            self.assertEqual(calls[0][1:], ["-m", "stage", "status", "--reap"])
            self.assertEqual(out, "reap: 2 -> 1 lane reservations")
