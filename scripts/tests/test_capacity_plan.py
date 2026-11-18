"""D63: the capacity plan (scripts/capacity_plan.py) and the lineage driver's use of it for lineage 4+ (capacity.json at
the start + a `capacity-plan` event, the warm pool while the lineage runs). Lineages 1-3 are never touched.

    timeout 300 python3 -m unittest discover -s scripts/tests -p test_capacity_plan.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CP = _load("capacity_plan_t", REPO / "scripts/capacity_plan.py")
TL = _load("test_lineages_for_capacity", REPO / "scripts/tests/test_lineages.py")
L = TL.L
EXAM4 = json.loads((REPO / "pack/exams/lineage-4.json").read_text())
EXAM2 = json.loads((REPO / "pack/exams/lineage-2.json").read_text())


class Plan(unittest.TestCase):
    def test_lineage4_plan(self):
        self.assertEqual(CP.pass_orders(EXAM4), (52, 32))              # D33 routing: 16 of 42 scenarios on MuJoCo
        p = CP.build(EXAM4, 3, None)
        self.assertEqual((p["lanes_per_night"], p["lanes_per_night_min"], p["nights_in_flight"], p["lanes_needed"]),
                         (10, 7, 6, 60))
        self.assertEqual((p["planned_lanes"], p["nights_max"], p["campaign"]), (60, 6, "jh-l1"))
        self.assertEqual(p["mujoco_lanes_needed"], 18)

    def test_short_fleet_caps_nights_instead_of_starving_them(self):
        self.assertEqual((CP.build(EXAM4, 3, 60)["planned_lanes"], CP.build(EXAM4, 3, 60)["nights_max"]), (60, 6))
        self.assertEqual((CP.build(EXAM4, 3, 90)["planned_lanes"], CP.build(EXAM4, 3, 90)["nights_max"]), (60, 6))
        self.assertEqual(CP.build(EXAM4, 3, 42)["nights_max"], 6)
        self.assertEqual(CP.build(EXAM4, 3, 30)["nights_max"], 4)        # 30 lanes: 4 nights at 7, 2 queue
        self.assertEqual(CP.build(EXAM4, 3, 0)["nights_max"], 1)

    def test_unrouted_exam_is_all_isaac(self):
        self.assertEqual(CP.pass_orders(EXAM2), (84, 0))
        self.assertEqual(CP.build(EXAM2, 3, None)["lanes_per_night"], 16)

    def test_live_lanes_counts_running_ready_boxes_of_the_campaign(self):
        st = {"boxes": [{"campaign": "jh-l1", "state": "running", "ready": True, "lanes": 6},
                        {"campaign": "jh-l1", "state": "stopped", "ready": False, "lanes": 6},
                        {"campaign": "jh-l1", "state": "running", "ready": False, "lanes": 4},
                        {"campaign": "jh-mj", "state": "running", "ready": True, "lanes": 16}]}
        self.assertEqual(CP.live_lanes(st, "jh-l1"), 6)


class Driver(TL.World_):
    def setUp(self):
        super().setUp()
        self.fleet = self.tmp / "fleet"
        self.p2 = mock.patch.multiple(L, FLEET_DIR=self.fleet)
        self.p2.start()
        ex = self.live / "pack/exams"
        ex.mkdir(parents=True, exist_ok=True)
        (ex / "lineage-4.json").write_text(json.dumps(EXAM4))
        (ex / "lineage-3.json").write_text(json.dumps(EXAM4))
        self.ups: list[tuple] = []
        self.w.fleet_reach = lambda camp, lanes: (54, "fake fleet plan")
        self.w.warm_up = lambda n, camp, lanes, usd: self.ups.append((n, camp, lanes, usd)) or "started (fake)"

    def tearDown(self):
        self.p2.stop()
        super().tearDown()

    def status(self, lanes: int, age: float = 0) -> None:
        self.fleet.mkdir(parents=True, exist_ok=True)
        boxes = [{"campaign": "jh-l1", "state": "running", "ready": True, "lanes": 6} for _ in range(lanes // 6)]
        (self.fleet / "status.json").write_text(json.dumps({"ts": self.w.now() - age, "boxes": boxes}))

    def test_capacity_at_start_lineage4_only(self):
        d = {}
        self.assertIsNone(self.d.capacity_at_start(3, d, 3))
        self.assertFalse((self.runs / "lineage-3/capacity.json").exists())
        (self.runs / "lineage-4").mkdir(parents=True)
        cap = self.d.capacity_at_start(4, d, 3)
        self.assertEqual((cap["planned_lanes"], cap["nights_max"], cap["achievable_spot_lanes"]), (54, 6, 54))
        on_disk = json.loads((self.runs / "lineage-4/capacity.json").read_text())
        self.assertEqual(on_disk["planned_lanes"], 54)
        self.assertEqual(d["capacity"]["lanes_needed"], 60)

    def test_existing_plan_and_override_win(self):
        (self.runs / "lineage-4").mkdir(parents=True)
        (self.runs / "lineage-4/capacity.json").write_text(json.dumps({"campaign": "jh-l1", "planned_lanes": 48}))
        self.assertEqual(self.d.capacity_at_start(4, {}, 3)["planned_lanes"], 48)
        (self.runs / "lineage-4/capacity.json").unlink()
        (self.live / "lineages/lineage-4").mkdir(parents=True)
        (self.live / "lineages/lineage-4/capacity-plan.json").write_text(json.dumps({"override": {"nights_max": 3,
                                                                                                "bogus": 1}}))
        cap = self.d.capacity_at_start(4, {}, 3)
        self.assertEqual(cap["nights_max"], 3)
        self.assertNotIn("bogus", cap)

    def test_failed_plan_never_blocks(self):
        (self.runs / "lineage-4").mkdir(parents=True)
        self.w.fleet_reach = lambda camp, lanes: (_ for _ in ()).throw(RuntimeError("aws down"))
        self.assertIsNone(self.d.capacity_at_start(4, {}, 3))

    def plan4(self, lanes: int = 60) -> None:
        (self.runs / "lineage-4").mkdir(parents=True, exist_ok=True)
        (self.runs / "lineage-4/capacity.json").write_text(json.dumps({"campaign": "jh-l1", "planned_lanes": lanes}))

    def test_warm_pool_tops_up_once_per_window(self):
        self.plan4()
        self.status(48)
        d = {}
        self.d.keep_warm(4, d)
        self.assertEqual(self.ups, [(4, "jh-l1", 60, 180)])
        ev = [json.loads(x) for x in (self.runs / "lineage-4/events.jsonl").read_text().splitlines()]
        self.assertEqual([(e["event"], e["lanes_live"], e["lanes_planned"]) for e in ev], [("warm-pool", 48, 60)])
        self.w.t += 600
        self.status(48)
        self.d.keep_warm(4, d)
        self.assertEqual(len(self.ups), 1)                      # throttled: one fleet up per 30 min
        self.w.t += L.WARM_EVERY_S
        self.status(48)
        self.d.keep_warm(4, d)
        self.assertEqual(len(self.ups), 2)

    def test_warm_pool_holds(self):
        self.plan4()
        self.status(60)
        self.d.keep_warm(4, {})                                 # at plan: nothing
        self.status(48, age=L.STATUS_FRESH_S + 60)
        self.d.keep_warm(4, {})                                 # stale status: nothing
        self.status(48)
        (self.tmp / "spend").mkdir(parents=True, exist_ok=True)
        (self.tmp / "spend/total.json").write_text(json.dumps({"alert": True, "total": 8100}))
        d = {}
        self.d.keep_warm(4, d)                                  # past the budget alert line: hold
        self.assertIn("held", d["warm"])
        (self.tmp / "spend/total.json").write_text(json.dumps({"alert": False}))
        (self.runs / "lineage-4/STOP").write_text("x")
        self.d.keep_warm(4, {})                                 # a STOP armed: nothing
        (self.runs / "lineage-4/STOP").unlink()
        (self.tmp / "driver").mkdir(parents=True, exist_ok=True)
        (self.tmp / "driver/warm-off").write_text("")
        self.d.keep_warm(4, {})                                 # the operator's off switch
        self.assertEqual(self.ups, [])

    def test_warm_pool_never_for_lineage_3(self):
        (self.runs / "lineage-3").mkdir(parents=True, exist_ok=True)
        (self.runs / "lineage-3/capacity.json").write_text(json.dumps({"campaign": "jh-l1", "planned_lanes": 48}))
        self.status(30)
        self.d.keep_warm(3, {})
        self.assertEqual(self.ups, [])


if __name__ == "__main__":
    unittest.main()
