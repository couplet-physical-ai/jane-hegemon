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
EXAM4_REAL = json.loads((REPO / "pack/exams/lineage-4.json").read_text())
# the D33-routed lineage-4 shape these tests pin (lineage 4 itself has no routing since D65: everything on Isaac)
EXAM4 = {**EXAM4_REAL, "routing": json.loads((REPO / "pack/exams/lineage-3.json").read_text())["routing"]}
EXAM2 = json.loads((REPO / "pack/exams/lineage-2.json").read_text())


class Plan(unittest.TestCase):
    def test_lineage4_d65_everything_on_isaac(self):
        # D65: lineage 4 has no routing, so a full rehearsal pass is 84 Isaac orders; 70 lanes fit 6 nights
        self.assertNotIn("routing", EXAM4_REAL)
        self.assertEqual(CP.pass_orders(EXAM4_REAL), (84, 0))
        old = CP.build(EXAM4_REAL, 3, None, baseline_cached=False)     # both libraries (D63's count)
        self.assertEqual((old["lanes_per_night"], old["lanes_per_night_min"], old["lanes_needed"]), (16, 11, 96))
        self.assertEqual(CP.build(EXAM4_REAL, 3, 70, baseline_cached=False)["nights_max"], 6)
        self.assertEqual(CP.build(EXAM4_REAL, 3, 60, baseline_cached=False)["nights_max"], 5)

    def test_lineage4_d65_cached_baseline_counts_once(self):
        """D64: the baseline side of a pass is the lineage's shared cache (run once), so a night's pass is the new
        library's 84 orders: 8 lanes a night, starved below 6; six nights fit at 60 lanes (and at 36)."""
        p = CP.build(EXAM4_REAL, 3, None)
        self.assertTrue(p["baseline_cached"])
        self.assertEqual((p["lanes_per_night"], p["lanes_per_night_min"], p["lanes_needed"]), (8, 6, 48))
        self.assertEqual([CP.build(EXAM4_REAL, 3, n)["nights_max"] for n in (60, 36, 30)], [6, 6, 5])
        od = {"lanes_target": 80, "usd_h_cap_extra": 15, "regions": ["us-east-1", "us-east-2"]}
        p = CP.build(EXAM4_REAL, 3, 72, od=od, od_reach={"lanes_on_demand": 12, "usd_h_on_demand": 8.172})
        self.assertEqual((p["planned_lanes"], p["lanes_spot"], p["lanes_on_demand"], p["nights_max"]), (80, 72, 8, 6))

    def test_lineage4_plan(self):
        self.assertEqual(CP.pass_orders(EXAM4), (52, 32))              # D33 routing: 16 of 42 scenarios on MuJoCo
        p = CP.build(EXAM4, 3, None, baseline_cached=False)
        self.assertEqual((p["lanes_per_night"], p["lanes_per_night_min"], p["nights_in_flight"], p["lanes_needed"]),
                         (10, 7, 6, 60))
        self.assertEqual((p["planned_lanes"], p["nights_max"], p["campaign"]), (60, 6, "jh-l1"))
        self.assertEqual(p["mujoco_lanes_needed"], 18)
        p = CP.build(EXAM4, 3, None)                                    # the baseline cached once
        self.assertEqual((p["lanes_per_night"], p["lanes_per_night_min"], p["lanes_needed"], p["mujoco_lanes_needed"]),
                         (5, 4, 30, 12))

    def test_short_fleet_caps_nights_instead_of_starving_them(self):
        b = lambda n: CP.build(EXAM4, 3, n, baseline_cached=False)  # noqa: E731 - D63's count
        self.assertEqual((b(60)["planned_lanes"], b(60)["nights_max"]), (60, 6))
        self.assertEqual((b(90)["planned_lanes"], b(90)["nights_max"]), (60, 6))
        self.assertEqual(b(42)["nights_max"], 6)
        self.assertEqual(b(30)["nights_max"], 4)        # 30 lanes: 4 nights at 7, 2 queue
        self.assertEqual(b(0)["nights_max"], 1)

    def test_unrouted_exam_is_all_isaac(self):
        self.assertEqual(CP.pass_orders(EXAM2), (84, 0))
        self.assertEqual(CP.build(EXAM2, 3, None, baseline_cached=False)["lanes_per_night"], 16)
        self.assertEqual(CP.build(EXAM2, 3, None)["lanes_per_night"], 8)

    def test_on_demand_fill_tops_spot_up_to_the_target(self):
        od = {"lanes_target": 80, "usd_h_cap_extra": 15, "regions": ["us-east-1", "us-east-2"]}
        p = CP.build(EXAM4, 3, 60, od=od, od_reach={"lanes_on_demand": 18, "usd_h_on_demand": 12.258})
        self.assertEqual((p["lanes_target"], p["lanes_spot"], p["lanes_on_demand"], p["planned_lanes"]), (80, 60, 18, 78))
        self.assertEqual((p["usd_h_on_demand"], p["od_regions"]), (12.258, ["us-east-1", "us-east-2"]))
        self.assertNotIn("usd_h_cap_extra", p)                                                       # D101: no $ cap
        self.assertEqual((p["lanes_needed"], p["nights_max"]), (30, 6))
        p = CP.build(EXAM4, 3, 76, od=od, od_reach={"lanes_on_demand": 18, "usd_h_on_demand": 12.258})
        self.assertEqual((p["lanes_spot"], p["lanes_on_demand"], p["planned_lanes"]), (76, 4, 80))   # never past target
        p = CP.build(EXAM4, 3, 42, od={**od, "usd_h_cap_extra": 0}, od_reach={"lanes_on_demand": 18})
        self.assertEqual((p["lanes_on_demand"], p["planned_lanes"]), (18, 60))      # D101: a $ figure turns nothing off
        self.assertNotIn("lanes_on_demand", CP.build(EXAM4, 3, 60))                                 # D63 plan unchanged

    def test_od_boxes_newest_first(self):
        st = {"boxes": [{"id": "a", "campaign": "jh-l1", "state": "running", "lifecycle": "on-demand", "launched_at": 1},
                        {"id": "b", "campaign": "jh-l1", "state": "running", "lifecycle": "on-demand", "launched_at": 5},
                        {"id": "c", "campaign": "jh-l1", "state": "running", "lifecycle": "spot", "launched_at": 9},
                        {"id": "d", "campaign": "jh-l1", "state": "stopped", "lifecycle": "on-demand"}]}
        self.assertEqual([b["id"] for b in CP.od_boxes(st, "jh-l1")], ["b", "a"])
        fs = {"boxes": {"a": {"last_start_at": 9}, "b": {"launched_at": 2}}}   # fleet state.json wins
        self.assertEqual([b["id"] for b in CP.od_boxes(st, "jh-l1", fs)], ["a", "b"])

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
        self.w.warm_up = lambda n, camp, lanes, od=None: self.ups.append(
            (n, camp, lanes) + ((od,) if od else ())) or "started (fake)"
        self.downs: list[tuple] = []
        self.w.fleet_down_box = lambda n, box_id: self.downs.append((n, box_id)) or "started (fake)"
        self.w.fleet_reach_od = lambda camp, lanes, regions: (60, {"lanes_on_demand": 18, "usd_h_on_demand": 12.26},
                                                                   "fake fleet plan (od)")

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
        self.assertEqual((cap["planned_lanes"], cap["nights_max"], cap["achievable_spot_lanes"]), (30, 6, 54))
        on_disk = json.loads((self.runs / "lineage-4/capacity.json").read_text())
        self.assertEqual(on_disk["planned_lanes"], 30)    # D33 shape, baseline cached once: 6 nights x 5 lanes
        self.assertEqual(d["capacity"]["lanes_needed"], 30)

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
        self.assertEqual(self.ups, [(4, "jh-l1", 60)])                 # D101: no --max-usd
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
        self.assertEqual(self.ups, [])
        self.status(48)
        (self.tmp / "spend").mkdir(parents=True, exist_ok=True)
        (self.tmp / "spend/total.json").write_text(json.dumps({"alert": True, "total": 8100}))
        d = {}
        self.d.keep_warm(4, d)                                  # D101: an old spend alert holds nothing
        self.assertNotIn("held", d["warm"])
        self.assertEqual(self.ups, [(4, "jh-l1", 60)])
        self.ups.clear()
        (self.runs / "lineage-4/STOP").write_text("x")
        self.d.keep_warm(4, {})                                 # a STOP armed: nothing
        (self.runs / "lineage-4/STOP").unlink()
        (self.tmp / "driver").mkdir(parents=True, exist_ok=True)
        (self.tmp / "driver/warm-off").write_text("")
        self.d.keep_warm(4, {})                                 # the operator's off switch
        self.assertEqual(self.ups, [])

    def od_plan(self, lanes: int = 78) -> None:
        (self.runs / "lineage-4").mkdir(parents=True, exist_ok=True)
        (self.runs / "lineage-4/capacity.json").write_text(json.dumps(
            {"campaign": "jh-l1", "planned_lanes": lanes, "usd_h_cap_extra": 15, "od_regions": ["us-east-1", "us-east-2"]}))

    def od_status(self, spot: int, od: list[tuple[str, int]], age: float = 0) -> None:
        """spot lanes on spot boxes; od = [(box id, our lanes running there)] on 6-lane on-demand boxes."""
        self.fleet.mkdir(parents=True, exist_ok=True)
        boxes = [{"id": f"s{i}", "campaign": "jh-l1", "state": "running", "ready": True, "lanes": 6, "lifecycle": "spot",
                  "capacity": {"lanes_ours": 6}} for i in range(spot // 6)]
        boxes += [{"id": b, "name": f"jh-{b}", "campaign": "jh-l1", "state": "running", "ready": True, "lanes": 6,
                   "lifecycle": "on-demand", "launched_at": i, "capacity": {"lanes_ours": ours}}
                  for i, (b, ours) in enumerate(od)]
        (self.fleet / "status.json").write_text(json.dumps({"ts": self.w.now() - age, "boxes": boxes}))

    def test_capacity_at_start_with_the_on_demand_fill(self):
        (self.runs / "lineage-4").mkdir(parents=True)
        (self.live / "lineages/lineage-4").mkdir(parents=True)
        (self.live / "lineages/lineage-4/capacity-plan.json").write_text(json.dumps(
            {"on_demand": {"lanes_target": 80, "usd_h_cap_extra": 15, "regions": ["us-east-1", "us-east-2"]}}))
        d = {}
        cap = self.d.capacity_at_start(4, d, 3)
        self.assertEqual((cap["planned_lanes"], cap["lanes_spot"], cap["lanes_on_demand"], cap["od_regions"]),
                         (78, 60, 18, ["us-east-1", "us-east-2"]))
        self.assertEqual(d["capacity"]["lanes_on_demand"], 18)

    def test_a_lineage_without_its_own_plan_inherits_the_last_one(self):
        """Nov 20: lineage 5 had no capacity-plan.json and lost lineage 4's on-demand floor."""
        (self.live / "pack/exams/lineage-5.json").write_text(json.dumps(EXAM4))
        (self.runs / "lineage-5").mkdir(parents=True)
        (self.live / "lineages/lineage-4").mkdir(parents=True)
        (self.live / "lineages/lineage-4/capacity-plan.json").write_text(json.dumps(
            {"on_demand": {"lanes_target": 80, "usd_h_cap_extra": 15, "regions": ["us-east-1"], "lanes_floor": 70}}))
        cap = self.d.capacity_at_start(5, {}, 3)
        self.assertEqual((cap["od_regions"], cap["od_floor"]), (["us-east-1"], 70))
        self.assertEqual(cap["plan_from"], "lineages/lineage-4/capacity-plan.json")
        self.assertEqual(L.pre_capacity_plan(3), ({}, None, None))

    def test_capacity_refresh_replans_a_running_lineage_once(self):
        (self.live / "pack/exams/lineage-5.json").write_text(json.dumps(EXAM4))
        (self.runs / "lineage-5").mkdir(parents=True)
        (self.runs / "lineage-5/capacity.json").write_text(json.dumps({"campaign": "jh-l1", "planned_lanes": 48}))
        d = {"warm": {"last_up": "2026-11-20T12:00:00Z"}}
        self.d.capacity_refresh(5, d)                          # no plan of its own: kept
        self.assertEqual(json.loads((self.runs / "lineage-5/capacity.json").read_text())["planned_lanes"], 48)
        (self.live / "lineages/lineage-5").mkdir(parents=True)
        (self.live / "lineages/lineage-5/capacity-plan.json").write_text(json.dumps(
            {"on_demand": {"lanes_target": 80, "usd_h_cap_extra": 15, "regions": ["us-east-1"], "lanes_floor": 70}}))
        self.d.capacity_refresh(5, d)
        cap = json.loads((self.runs / "lineage-5/capacity.json").read_text())
        self.assertEqual((cap["planned_lanes"], cap["od_floor"]), (70, 70))
        self.assertTrue(cap["plan_sha"])
        self.assertEqual(len(list((self.runs / "lineage-5").glob("capacity.json.prev-*"))), 1)
        self.assertNotIn("last_up", d["warm"])
        self.assertIn("capacity plan", (self.runs / "lineage-5/change-ledger.jsonl").read_text())
        before = (self.runs / "lineage-5/capacity.json").read_text()
        self.d.capacity_refresh(5, d)                          # same sha: once
        self.assertEqual((self.runs / "lineage-5/capacity.json").read_text(), before)

    def test_warm_pool_adds_on_demand_within_the_cap(self):
        self.od_plan()
        self.od_status(60, [])
        self.d.keep_warm(4, {})
        self.assertEqual(self.ups, [(4, "jh-l1", 78, {"regions": ["us-east-1", "us-east-2"]})])   # D101: no $ cap
        self.assertEqual(self.downs, [])

    def test_on_demand_goes_first_on_a_shrink_a_hold_and_a_stop(self):
        self.od_plan(66)
        self.od_status(60, [("od1", 0), ("od2", 3), ("od3", 0)])              # 78 live, plan 66
        d = {}
        self.d.keep_warm(4, d)
        self.assertEqual(self.downs, [(4, "od3"), (4, "od1")])                  # idle ones, newest first; od2 runs lanes
        self.assertEqual(self.ups, [])
        self.downs.clear()
        self.d.keep_warm(4, d)
        self.assertEqual(self.downs, [])                                        # at most every 10 min
        self.od_plan(78)
        self.w.t += L.WARM_OD_RELEASE_EVERY_S + 1
        self.od_status(60, [("od1", 0), ("od2", 0)])
        (self.tmp / "spend").mkdir(parents=True, exist_ok=True)
        (self.tmp / "spend/total.json").write_text(json.dumps({"alert": True, "total": 8100}))
        d = {}
        self.d.keep_warm(4, d)                                  # D101: an old spend alert releases and holds nothing
        self.assertEqual(self.downs, [])
        self.assertNotIn("held", d["warm"])
        self.assertEqual(len(self.ups), 1)                                      # 72 live < 78: topped up
        self.ups.clear()
        (self.runs / "lineage-4/STOP").write_text("x")
        self.d.keep_warm(4, {})                                                 # a STOP armed: released, nothing up
        self.assertEqual(sorted(self.downs), [(4, "od1"), (4, "od2")])
        self.assertEqual(self.ups, [])

    def test_on_demand_only_up_to_the_floor(self):
        """Overseer, Nov 19: on-demand only while spot cannot keep the lane minimum (od_floor), never toward the target."""
        cp = L._capacity_plan()
        exam = EXAM4_REAL
        od = {"lanes_target": 80, "usd_h_cap_extra": 15, "regions": ["us-east-1"], "lanes_floor": 70}
        p = cp.build(exam, 3, 60, od=od, od_reach={"lanes_on_demand": 30, "usd_h_on_demand": 20})
        self.assertEqual((p["planned_lanes"], p["lanes_spot"], p["lanes_on_demand"], p["od_floor"]), (70, 60, 10, 70))
        p = cp.build(exam, 3, 74, od=od, od_reach={"lanes_on_demand": 30, "usd_h_on_demand": 20})
        self.assertEqual((p["planned_lanes"], p["lanes_on_demand"]), (74, 0))
        p0 = cp.build(exam, 3, 60, od={k: v for k, v in od.items() if k != "lanes_floor"},
                      od_reach={"lanes_on_demand": 30, "usd_h_on_demand": 20})
        self.assertEqual((p0["planned_lanes"], p0["lanes_on_demand"]), (80, 20))
        self.assertNotIn("od_floor", p0)
        # the warm pool: under the floor, spot then on-demand up to the floor only
        (self.runs / "lineage-4").mkdir(parents=True, exist_ok=True)
        (self.runs / "lineage-4/capacity.json").write_text(json.dumps(
            {"campaign": "jh-l1", "planned_lanes": 80, "usd_h_cap_extra": 15, "od_regions": ["us-east-1"], "od_floor": 70}))
        self.od_status(54, [])
        self.d.keep_warm(4, {})
        self.assertEqual(len(self.ups), 1)
        self.assertEqual(self.ups[0][2], 70)
        self.assertEqual(self.ups[0][3], {"regions": ["us-east-1"]})
        # at or over the floor: spot only toward the plan
        self.ups.clear()
        self.od_status(72, [])
        self.d.keep_warm(4, {})
        self.assertEqual(self.ups[0][2], 80)
        self.assertEqual(len(self.ups[0]), 3)                                   # no on-demand argument
        # spot keeps the floor: idle on-demand boxes go (the floor kept)
        self.ups.clear()
        self.od_status(72, [("od1", 0), ("od2", 0)])                            # 84 live
        self.d.keep_warm(4, {})
        self.assertEqual(sorted(self.downs), [(4, "od1"), (4, "od2")])

    def test_lineage9_floor_equals_target_and_lineage8_is_not_replanned(self):
        """D101 addendum 1, ruling 1: lineages/lineage-9/capacity-plan.json (the real file) sets the on-demand floor to the
        target from lineage 9 only. Lineage 8 keeps lineage 5's plan (pre_capacity_plan(8) never reads lineage 9's file and
        capacity_refresh(8) has no plan of lineage 8's own to re-plan from); at lineage 9's start on-demand fills to the
        target, and its warm pool releases no idle on-demand box for being above a lower floor."""
        for k in (5, 9):
            (self.live / f"lineages/lineage-{k}").mkdir(parents=True)
            (self.live / f"lineages/lineage-{k}/capacity-plan.json").write_bytes(
                (REPO / f"lineages/lineage-{k}/capacity-plan.json").read_bytes())
        p9 = json.loads((REPO / "lineages/lineage-9/capacity-plan.json").read_text())["on_demand"]
        self.assertEqual((p9["lanes_floor"], p9["lanes_target"]), (80, 80))
        self.assertIn("D101 addendum 1", json.loads((REPO / "lineages/lineage-9/capacity-plan.json").read_text())["_doc"])
        for k in (8, 9):
            (self.live / f"pack/exams/lineage-{k}.json").write_text(json.dumps(EXAM4))
            (self.runs / f"lineage-{k}").mkdir(parents=True)
        self.assertEqual(L.pre_capacity_plan(8)[1], "lineages/lineage-5/capacity-plan.json")
        self.assertEqual(L.pre_capacity_plan(8)[0]["on_demand"]["lanes_floor"], 70)
        self.assertEqual(L.pre_capacity_plan(9)[1], "lineages/lineage-9/capacity-plan.json")
        self.assertEqual(L.pre_capacity_plan(10)[1], "lineages/lineage-9/capacity-plan.json")   # inherited onward
        # lineage 8, running on lineage 5's plan: the new file re-plans nothing
        cap8 = {"campaign": "jh-l1", "planned_lanes": 80, "od_floor": 70, "od_regions": ["us-east-1", "us-east-2"],
                "plan_sha": L.pre_capacity_plan(8)[2], "plan_from": "lineages/lineage-5/capacity-plan.json"}
        (self.runs / "lineage-8/capacity.json").write_text(json.dumps(cap8))
        before = (self.runs / "lineage-8/capacity.json").read_text()
        self.d.capacity_refresh(8, {})
        self.assertEqual((self.runs / "lineage-8/capacity.json").read_text(), before)
        self.assertEqual(list((self.runs / "lineage-8").glob("capacity.json.prev-*")), [])
        # lineage 9's first tick: spot reaches 60, on-demand 30 -> on-demand fills to the target (lineage 5's plan: 70)
        self.w.fleet_reach_od = lambda camp, lanes, regions: (60, {"lanes_on_demand": 30, "usd_h_on_demand": 1.0}, "fake")
        cap = self.d.capacity_at_start(9, {}, 3)
        self.assertEqual((cap["planned_lanes"], cap["lanes_spot"], cap["lanes_on_demand"], cap["od_floor"],
                          cap["plan_from"]), (80, 60, 20, 80, "lineages/lineage-9/capacity-plan.json"))
        old = L._capacity_plan().build(EXAM4, 3, 60, od=L.pre_capacity_plan(8)[0]["on_demand"],
                                       od_reach={"lanes_on_demand": 30})
        self.assertEqual((old["planned_lanes"], old["lanes_on_demand"]), (70, 10))
        # 60 spot + 3 idle on-demand boxes = 78 live: kept (no lower floor), topped up toward 80 with on-demand
        self.od_status(60, [("od1", 0), ("od2", 0), ("od3", 0)])
        self.d.keep_warm(9, {})
        self.assertEqual(self.downs, [])
        self.assertEqual(self.ups, [(9, "jh-l1", 80, {"regions": ["us-east-1", "us-east-2"]})])
        # the same fleet under lineage 8's floor-70 plan: an idle on-demand box goes
        cap8.update(planned_lanes=80)
        (self.runs / "lineage-8/capacity.json").write_text(json.dumps(cap8))
        self.d.keep_warm(8, {})
        self.assertEqual(self.downs, [(8, "od3")])

    def test_lineage_end_releases_on_demand_and_spot_plans_never(self):
        self.od_plan()
        self.od_status(60, [("od1", 0)])
        self.assertEqual(self.d.release_on_demand(4, {}, "lineage ended"), ["od1"])
        self.plan4()                                                            # a D63 plan (no on-demand fill)
        self.assertEqual(self.d.release_on_demand(4, {}, "lineage ended"), [])
        (self.runs / "lineage-3").mkdir(parents=True, exist_ok=True)
        (self.runs / "lineage-3/capacity.json").write_text(json.dumps({"campaign": "jh-l1", "planned_lanes": 48,
                                                                      "usd_h_cap_extra": 15}))
        self.assertEqual(self.d.release_on_demand(3, {}, "lineage ended"), [])

    def test_warm_pool_never_for_lineage_3(self):
        (self.runs / "lineage-3").mkdir(parents=True, exist_ok=True)
        (self.runs / "lineage-3/capacity.json").write_text(json.dumps({"campaign": "jh-l1", "planned_lanes": 48}))
        self.status(30)
        self.d.keep_warm(3, {})
        self.assertEqual(self.ups, [])


class NightModelAndFit(unittest.TestCase):
    """The night model from measured rehearsal numbers and the wave-fit check (jh-l11-g0-rerun, Nov 25): lineage 11's
    generation 0 (12 nights at once on 96 RTX PRO 4500 lanes) does not fit; waves of 4 do; build() is unchanged."""
    EXAM11 = json.loads((REPO / "pack/exams/lineage-11.json").read_text())

    def test_lineage11_model(self):
        m = CP.night_model(self.EXAM11)
        self.assertEqual((m["orders"], m["day_orders"], m["repeats"], m["kind"]), (65.2, 200, 2, "4500"))
        self.assertAlmostEqual(m["cells"], 128.6, delta=0.1)          # the diagnosis: 128.5 cells a night
        self.assertAlmostEqual(m["lane_min_per_cell"], 9.32, delta=0.01)

    def test_twelve_at_once_did_not_fit_and_four_do(self):
        m = CP.night_model(self.EXAM11)
        f12 = CP.wave_fit(m, 12, 96)
        self.assertFalse(f12["ok"])
        self.assertLess(f12["margin"], 0)                              # 150 min of work in an 80-min window
        f4 = CP.wave_fit(m, 4, 96)
        self.assertTrue(f4["ok"])
        self.assertAlmostEqual(f4["margin"], 0.60, delta=0.01)
        self.assertEqual(f4["largest_wave"], 5)
        # the worst send seen (+31 min) on 84 lanes: 30 %, still >= 25 %; at 78 lanes it is not
        w = CP.night_model(self.EXAM11, measured={"send_min": 31.0})
        self.assertAlmostEqual(CP.wave_fit(w, 4, 84)["margin"], 0.30, delta=0.01)
        self.assertFalse(CP.wave_fit(w, 4, 78)["ok"])

    def test_lineage11_plan_three_at_once(self):
        # overseer, Nov 25: 3 at once throughout (g0 re-run and g1); the fallback 2 is a hand edit of the run file
        plan = json.loads((REPO / "lineages/lineage-11/capacity-plan.json").read_text())
        self.assertEqual(plan["override"]["nights_max"], 3)
        w = CP.night_model(self.EXAM11, measured={"send_min": 31.0})
        self.assertAlmostEqual(CP.wave_fit(w, 3, 84)["margin"], 0.73, delta=0.01)
        self.assertTrue(CP.wave_fit(w, 2, 72)["ok"])
        self.assertEqual(CP.main(["11", "--fit", "3", "--lanes", "84", "--send-min", "31"]), 0)

    def test_orders_bounded_by_the_recipe_and_the_day(self):
        self.assertEqual(CP.night_model(self.EXAM11, max_cells=40)["orders"], 40.0)
        self.assertEqual(CP.night_model(self.EXAM11, orders=84)["first_pass_cells"], 84.0)
        self.assertEqual(CP.night_model(self.EXAM11, orders=84, baseline_cached=False)["first_pass_cells"], 168.0)
        no_rep = {**self.EXAM11, "night": {**self.EXAM11.get("night", {}), "rerun_discordant": 0}}
        self.assertEqual(CP.night_model(no_rep)["repeat_cells"], 0.0)

    def test_cli_fit_exit_codes(self):
        self.assertEqual(CP.main(["11", "--fit", "4"]), 0)
        self.assertEqual(CP.main(["11", "--fit", "12"]), 1)

    def test_build_is_unchanged(self):
        # the D63 model still sizes lineage 11 as before (capacity.json of a running lineage does not move)
        p = CP.build(self.EXAM11, 3, None, 84)
        self.assertEqual((p["lanes_per_night"], p["nights_in_flight"]), (3, 36))   # 3 x nights 12; 24 orders x 5.45


if __name__ == "__main__":
    unittest.main()
