"""stage/lanes.py: splitting, retry/requeue, lost boxes, the L2-on cap, resumability, rows, events (fake fleet + fake
box ops; no network, no ssh)."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from pathlib import Path

from stage import lanes


def spec(cond: str, seed: int, profile: str = "reg", rep: int = 0) -> dict:
    sid = f"P4a/{cond}/{profile}"
    chaos = None if cond == "nominal" else {"name": cond[3:] if cond.startswith("v1:") else cond, "params": None}
    return {"task": "P4a", "policy": "scripted", "seed": seed, "chaos": chaos, "params": {},
            "hooks": ["floor.hook:make_hook"], "crystal": {"library": "jhlib_x.library.r1", "l2": "off"},
            "floor": {"scenario": sid, "profile": profile, "cell_seed": seed},
            "cell_key": f"{sid.replace('/', '-').replace(':', '_')}-s{seed}",
            "jh": {"scenario": sid, "rep": rep, "seed": seed, "phase": "dev-off", "split": "dev"}}


def result(valid=True, success=True, strict=True, llm=3, rt=1, rt_usd=0.02, wall=300.0, why=None):
    return {"valid": valid, "success": success, "success_referee": success, "success_referee_strict": strict,
            "wall_s": wall, "invalid_reason": why, "failure_mode": None if success else "dropped",
            "hook_results": {"crystal": {"llm_calls": llm + rt, "llm_calls_jev": llm, "llm_calls_jane": rt,
                                         "l1_ms_p95": 4.5, "floor": {"realtime_calls": rt, "realtime_usd": rt_usd}},
                             "floor": {"realtime_calls": rt, "realtime_usd": rt_usd}}}


class FakeFleet:
    def __init__(self, boxes):
        self._boxes = {b["id"]: b for b in boxes}
        self.reb = []

    def boxes(self):
        return [dict(b) for b in self._boxes.values()]

    def rebalance(self):
        return list(self.reb)

    def drop(self, box_id):
        self._boxes.pop(box_id)

    def box_any(self, box_id):
        return dict(self.hidden[box_id]) if box_id in getattr(self, "hidden", {}) else None


def box(i, fit, usd_h=2.0):
    return {"id": f"i-{i}", "ip": f"10.0.0.{i}", "name": f"jh-{i}", "type": "g7e.4xlarge", "region": "us-east-2",
            "usd_h": usd_h, "lanes_fit": fit, "lanes_ours": 0, "starved": False, "role": "own"}


class FakeOps:
    """A box world: a launched lane finishes one cell per probe (claim at t, result at t + 300 s of fake time)."""

    def __init__(self, clock, results=None, ready=True):
        self.clock = clock
        self.results = results or {}         # cell_key -> [result per attempt]
        self.attempt: dict[str, int] = {}
        self.lanes: dict[str, dict] = {}     # name -> {box, cells, done: [], alive}
        self.launched: list[tuple[str, str, list[str], bool]] = []
        self.down: set[str] = set()
        self.stopped: list[str] = []
        self.ready = ready
        self.lock = threading.Lock()

    def ensure_ready(self, b, job, probe=None):
        return self.ready

    def gpu(self, box_id):
        return "RTX PRO 6000"

    def launch(self, b, lane):
        with self.lock:
            keys = [s["cell_key"] for s in lane["specs"]]
            self.lanes[lane["name"]] = {"box": b["id"], "cells": keys, "done": {}, "started": {}, "alive": True,
                                        "t0": self.clock()}
            self.launched.append((lane["name"], b["id"], keys, lane["l2_on"]))
            assert "TYPESAFE" not in lanes.launch_script(lane) and "JH_GATEWAY_KEY" not in lanes.launch_script(lane)
            return 1000 + len(self.launched)

    def probe(self, b, q):
        if b["id"] in self.down:
            return None
        out = {"hydrated": True, "ready": {"ready": True}, "lanes": {}}
        with self.lock:
            for name in q:
                ln = self.lanes.get(name)
                if ln is None:
                    out["lanes"][name] = {"pid": None, "alive": False, "cells": {}}
                    continue
                todo = [k for k in ln["cells"] if k not in ln["done"]]
                if todo and ln["alive"]:      # a cell starts on one probe and has its result on the next
                    if todo[0] in ln["started"]:
                        ln["done"][todo[0]] = self.clock()
                    else:
                        ln["started"][todo[0]] = self.clock()
                cells = {k: {"claim": t - 30, "spec": t, "result": ln["done"].get(k)} for k, t in ln["started"].items()}
                ln["alive"] = ln["alive"] and len(ln["done"]) < len(ln["cells"])
                out["lanes"][name] = {"pid": 1, "alive": ln["alive"], "exit": None if ln["alive"] else "0", "cells": cells}
        return out

    def pull(self, b, run, rel, dest):
        k = dest.name
        n = self.attempt.get(k, 0)
        self.attempt[k] = n + 1
        seq = self.results.get(k) or [result()]
        res = seq[min(n, len(seq) - 1)]
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "result.json").write_text(json.dumps(res))
        return res

    def stop(self, b, lanes_):
        with self.lock:
            for n in lanes_:
                self.stopped.append(n)
                if n in self.lanes:
                    self.lanes[n]["alive"] = False

    def cleanup(self, b, name):
        pass


class LanesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-lanes-"))
        self.old_env = {k: os.environ.get(k) for k in ("FLEET_DIR", "JH_STAGE_DIR", "JH_GEN", "JH_EXAM_DIGEST")}
        os.environ["FLEET_DIR"] = str(self.tmp / "fleet")
        os.environ["JH_STAGE_DIR"] = str(self.tmp / "stage")
        self.t = [1_800_000_000.0]
        self.old_cpl = lanes.CELLS_PER_LANE

    def tearDown(self):
        lanes.CELLS_PER_LANE = self.old_cpl
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def clock(self):
        return self.t[0]

    def tick(self, s):
        self.t[0] += 60

    def job(self, cells, jid="run1-c1-dev-off-abc", l2=False, **kw):
        return {"id": jid, "run_dir": str(self.tmp / "run"), "phase": "dev-off", "l2_on": l2, "cells": cells,
                "out_dir": str(self.tmp / "out" / jid), "events_path": str(self.tmp / "run" / "events.jsonl"),
                "candidate": "c1", "split": "dev", "max_attempts": 2, "lab_commit": "cb81121", **kw}

    def run_job(self, job, fleet, ops, ledger=None):
        return lanes.run_job(job, fleet=fleet, ops=ops, ledger=ledger, sleep=self.tick, now=self.clock)

    def events(self):
        p = self.tmp / "run" / "events.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    # ------------------------------------------------------------------ rehearsal tail cutoff
    def test_tail_cutoff_ends_a_straggler_without_retry(self):
        lanes.CELLS_PER_LANE = 1
        fleet = FakeFleet([box(1, 10)])
        ops = FakeOps(self.clock)
        cells = [spec("nominal", 940100 + i) for i in range(10)]
        slow = cells[-1]["cell_key"]
        orig = ops.probe

        def probe(b, q):          # the last cell's lane never finishes (a layout that runs ~35 min)
            out = orig(b, q)
            for name, lr in (out or {}).get("lanes", {}).items():
                if slow in ops.lanes.get(name, {}).get("cells", []):
                    ops.lanes[name]["done"].pop(slow, None)
                    ops.lanes[name]["alive"] = True
                    lr.update(alive=True, exit=None)
                    (lr.get("cells") or {}).get(slow, {}).pop("result", None)
            return out
        ops.probe = probe
        rows = self.run_job(self.job(cells, jid="run1-c1-rehearse-tc", tail_cutoff={"after_s": 1200}), fleet, ops)
        by = {r["cell_key"]: r for r in rows}
        self.assertTrue(all(by[c["cell_key"]]["valid"] for c in cells[:-1]))
        self.assertFalse(by[slow]["valid"])
        self.assertTrue(by[slow]["cutoff"])
        self.assertIn("tail cutoff", by[slow]["invalid_reason"])
        self.assertEqual(sum(1 for n, _, k, _ in ops.launched if slow in k), 1)    # no retry
        self.assertTrue(any(slow in ops.lanes[n]["cells"] for n in ops.stopped))    # its lane was stopped
        closed = [e for e in self.events() if e["event"] == "shift-scored" and (e.get("invalid_reason") or "").startswith("tail")]
        self.assertEqual(len(closed), 1)

    def test_lane_still_finishing_at_job_end_is_released(self):
        """The final probe pulls a lane's last result while its script is still finishing (alive): the job's end stops
        that lane and releases its reservation; nothing of the job stays in the ledger (dress-l3, Nov 17)."""
        lanes.CELLS_PER_LANE = 2
        fleet = FakeFleet([box(1, 4)])
        ops = FakeOps(self.clock)
        orig = ops.probe

        def probe(b, q):          # every lane looks alive on the probe that returns its last result
            out = orig(b, q)
            for name, lr in (out or {}).get("lanes", {}).items():
                ln = ops.lanes.get(name) or {}
                if ln and len(ln["done"]) == len(ln["cells"]) and name not in ops.stopped:
                    lr.update(alive=True, exit=None)
            return out
        ops.probe = probe
        ledger = lanes.Ledger()
        cells = [spec("nominal", 960000 + i) for i in range(4)]
        rows = self.run_job(self.job(cells, jid="run1-c1-rehearse-r2"), fleet, ops, ledger)
        self.assertTrue(all(r["valid"] for r in rows))
        led, l2 = ledger.snapshot()
        self.assertEqual([n for n, e in led["lanes"].items() if e.get("job") == "run1-c1-rehearse-r2"], [])
        self.assertEqual(sorted(ops.stopped), sorted(n for n, *_ in ops.launched))

    def test_no_cutoff_without_the_option(self):
        lanes.CELLS_PER_LANE = 1
        fleet = FakeFleet([box(1, 10)])
        ops = FakeOps(self.clock)
        cells = [spec("nominal", 960000 + i) for i in range(5)]
        rows = self.run_job(self.job(cells), fleet, ops)
        self.assertTrue(all(r["valid"] and not r.get("cutoff") for r in rows))

    # ------------------------------------------------------------------ splitting
    def test_split_by_free_lanes(self):
        lanes.CELLS_PER_LANE = 2
        fleet = FakeFleet([box(1, 3), box(2, 1)])
        ops = FakeOps(self.clock)
        cells = [spec("nominal", 960000 + i) for i in range(8)]
        rows = self.run_job(self.job(cells), fleet, ops)
        first = ops.launched[:4]
        self.assertEqual(sorted(b for _, b, _, _ in first), ["i-1", "i-1", "i-1", "i-2"])
        self.assertTrue(all(len(k) == 2 for _, _, k, _ in first))            # ceil(8 cells / 4 free lanes)
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(r["valid"] and r["success"] for r in rows))
        self.assertEqual([r["seed"] for r in rows], [960000 + i for i in range(8)])   # job order
        self.assertEqual(lanes.Ledger().snapshot()[0]["lanes"], {})             # every reservation released

    def test_capacity_counts_other_jobs_lanes(self):
        led = lanes.Ledger()
        self.assertIsNotNone(led.reserve("other-job", "jh-other-001", "i-1", False, 2, ["x"]))
        self.assertIsNotNone(led.reserve("other-job", "jh-other-002", "i-1", False, 2, ["y"]))
        fleet = FakeFleet([box(1, 2), box(2, 1)])
        ops = FakeOps(self.clock)
        self.run_job(self.job([spec("nominal", 960000), spec("nominal", 960001)]), fleet, ops)
        self.assertEqual({b for _, b, _, _ in ops.launched}, {"i-2"})          # i-1 is full with the other job's lanes

    def test_capacity_counts_lanes_outside_the_ledger(self):
        b1 = box(1, 3)
        b1["lanes_ours"] = 3                    # e.g. a parity batch under ~/jane-lanes, not in our ledger
        fleet = FakeFleet([b1, box(2, 1)])
        ops = FakeOps(self.clock)
        self.run_job(self.job([spec("nominal", 960000)]), fleet, ops)
        self.assertEqual({b for _, b, _, _ in ops.launched}, {"i-2"})

    # ------------------------------------------------------------------ timing events (JH_TIMING_EVENTS, lineage 4+)
    def _timing_run(self, flag):
        lanes.CELLS_PER_LANE = 1
        with mock.patch.dict(os.environ, {"JH_TIMING_EVENTS": "1"} if flag else {}, clear=False):
            if not flag:
                os.environ.pop("JH_TIMING_EVENTS", None)
            rows = self.run_job(self.job([spec("nominal", 960000), spec("nominal", 960001)], arm="dev-off-n1", night=1),
                                FakeFleet([box(1, 1)]), FakeOps(self.clock))
        self.assertTrue(all(r["valid"] for r in rows))
        return [e for e in self.events() if e["event"] in ("lane-launched", "lanes-waiting")]

    def test_timing_events_off_by_default(self):
        """Lineages 1-3 (no flag): not one timing event; the shift events are exactly as before."""
        self.assertEqual(self._timing_run(False), [])

    def test_timing_events_lane_launch_and_wait(self):
        """One lane slot, two cells: launch, a wait (one lanes-waiting, not one per poll), a launch that says how long
        the cells waited; every event carries the job's arm identity."""
        ev = self._timing_run(True)
        self.assertEqual([e["event"] for e in ev], ["lane-launched", "lanes-waiting", "lane-launched"])
        self.assertEqual(ev[1]["reason"], "no free lane")
        self.assertNotIn("waited_s", ev[0])
        self.assertGreater(ev[2]["waited_s"], 0)
        for e in ev:
            self.assertEqual((e["candidate"], e["phase"], e["arm"], e["night"], e["backend"], e["job"]),
                             ("c1", "dev-off", "dev-off-n1", 1, "isaac", "run1-c1-dev-off-abc"))
        self.assertEqual(ev[0]["box"], "i-1")
        self.assertEqual(ev[0]["cells"], 1)

    def test_reg_and_hard_of_one_seed_never_share_a_lane(self):
        lanes.CELLS_PER_LANE = 4
        fleet = FakeFleet([box(1, 1)])
        ops = FakeOps(self.clock)
        self.run_job(self.job([spec("v2:stall_long", 960001, "reg"), spec("v2:stall_long", 960001, "hard")]), fleet, ops)
        self.assertEqual([len(k) for _, _, k, _ in ops.launched], [1, 1])      # same batch ep dir: separate lanes

    # ------------------------------------------------------------------ retry / requeue
    def test_invalid_retried_once_on_another_box(self):
        fleet = FakeFleet([box(1, 1), box(2, 1)])
        c = spec("nominal", 960000)
        ops = FakeOps(self.clock, {c["cell_key"]: [result(valid=False, why="infra: server did not start"), result()]})
        rows = self.run_job(self.job([c]), fleet, ops)
        self.assertEqual(len(ops.launched), 2)
        self.assertNotEqual(ops.launched[0][1], ops.launched[1][1])           # another lane on another box
        self.assertTrue(rows[0]["valid"])
        self.assertEqual(rows[0]["attempts"], 2)
        out = self.tmp / "out" / "run1-c1-dev-off-abc"
        self.assertTrue((out / "_attempts" / f"{c['cell_key']}.a1" / "result.json").exists())
        scored = [e for e in self.events() if e["event"] == "shift-scored"]
        self.assertEqual([e["valid"] for e in scored], [False, True])

    def test_invalid_twice_stays_invalid(self):
        fleet = FakeFleet([box(1, 2)])
        c = spec("nominal", 960000)
        ops = FakeOps(self.clock, {c["cell_key"]: [result(valid=False, why="infra: x")] * 3})
        rows = self.run_job(self.job([c]), fleet, ops)
        self.assertEqual(len(ops.launched), 2)
        self.assertFalse(rows[0]["valid"])
        self.assertFalse(rows[0]["success"])
        self.assertEqual(rows[0]["attempts"], 2)

    # ------------------------------------------------------------------ D30: a physics blow-up is apparatus (exam key)
    def _blowup_res(self, valid=True):
        r = result(success=False)
        if valid:   # the lab's second blow-up on the episode: scored as a valid failure (BAKEOFF A3)
            r.update(failure_mode="sim_blowup (second time on this episode)", sim_blowup={"t": 12.0, "attempt": 2})
        else:       # a first blow-up the lab could not re-run
            r.update(valid=False, invalid_reason="sim_blowup at 12.0 s (nan; policy precursor None): re-run once",
                     sim_blowup={"t": 12.0, "attempt": 1})
        return r

    def test_blowup_invalid_ends_the_cell_without_retry(self):
        fleet = FakeFleet([box(1, 1), box(2, 1)])
        c, d = spec("v2:hand_block_path", 960000), spec("v2:hand_block_path", 960001)
        ops = FakeOps(self.clock, {c["cell_key"]: [self._blowup_res(), result()],
                                   d["cell_key"]: [self._blowup_res(valid=False), result()]})
        rows = self.run_job(self.job([c, d], blowup="invalid"), fleet, ops)
        self.assertEqual(len(ops.launched), 2)                                   # one launch per cell: no retry
        for r in rows:
            self.assertFalse(r["valid"])
            self.assertFalse(r["success"])
            self.assertEqual(r["invalid_reason"], lanes.BLOWUP_INVALID)
            self.assertEqual(r["attempts"], 1)
        self.assertEqual(rows[0]["failure_mode"], "sim_blowup (second time on this episode)")

    def test_blowup_without_the_key_is_todays_behaviour(self):
        """Lineage 2 (no `blowup` key): the lab's scored blow-up stays a valid failure and an invalid one is retried."""
        fleet = FakeFleet([box(1, 1), box(2, 1)])
        c, d = spec("v2:hand_block_path", 960000), spec("v2:hand_block_path", 960001)
        ops = FakeOps(self.clock, {c["cell_key"]: [self._blowup_res(), result()],
                                   d["cell_key"]: [self._blowup_res(valid=False), result()]})
        rows = self.run_job(self.job([c, d]), fleet, ops)
        self.assertEqual(len(ops.launched), 3)
        self.assertTrue(rows[0]["valid"])
        self.assertFalse(rows[0]["success"])
        self.assertIsNone(rows[0]["invalid_reason"])
        self.assertTrue(rows[1]["valid"] and rows[1]["success"] and rows[1]["attempts"] == 2)
        spec_, res = spec("nominal", 960000), self._blowup_res()
        self.assertEqual(lanes.build_row(spec_, res, {}), lanes.build_row(spec_, res, {}, None))

    def test_lost_box_requeues_without_charging_an_attempt(self):
        fleet = FakeFleet([box(1, 1), box(2, 1)])
        ops = FakeOps(self.clock)
        a, b = spec("nominal", 960000), spec("nominal", 960001)
        jr = lanes.JobRun(self.job([a, b]), fleet=fleet, ops=ops, sleep=self.tick, now=self.clock)
        jr.resume()
        boxes = {x["id"]: x for x in fleet.boxes()}
        jr.dispatch(boxes)
        self.assertEqual(len(jr.lanes), 2)
        jr.poll(boxes)                                   # both cells start
        lost_box = ops.launched[0][1]
        lost_key = ops.launched[0][2][0]
        fleet.drop(lost_box)                             # spot interruption: the box leaves the fleet
        rows = jr.run()
        self.assertTrue(all(r["valid"] for r in rows))
        self.assertEqual(jr.cells[lost_key]["lost"], 1)
        self.assertEqual(jr.cells[lost_key]["attempts"], 1)                    # lost is not an attempt
        relaunch = [x for x in ops.launched[2:] if lost_key in x[2]]
        self.assertTrue(relaunch and relaunch[0][1] != lost_box)
        ev = [e for e in self.events() if e["cell_key"] == lost_key]
        kinds = [(e["event"], e["valid"] if "valid" in e else None) for e in ev]
        self.assertEqual(kinds, [("shift-started", None), ("shift-scored", False), ("shift-started", None),
                                 ("shift-scored", True)])
        self.assertEqual(ev[0]["shift"], ev[1]["shift"])
        self.assertNotEqual(ev[1]["shift"], ev[2]["shift"])

    def test_not_ready_box_keeps_its_lanes(self):
        fleet = FakeFleet([box(1, 1)])
        ops = FakeOps(self.clock)
        jr = lanes.JobRun(self.job([spec("nominal", 960000)]), fleet=fleet, ops=ops, sleep=self.tick, now=self.clock)
        jr.resume()
        jr.dispatch({x["id"]: x for x in fleet.boxes()})
        fleet.hidden = {"i-1": fleet._boxes["i-1"]}
        fleet.drop("i-1")                       # e.g. the gate re-runs: not dispatchable, still running
        rows = jr.run()
        self.assertEqual(len(ops.launched), 1)
        self.assertTrue(rows[0]["valid"])
        self.assertEqual(jr.cells[ops.launched[0][2][0]]["lost"], 0)

    def test_unreachable_box_holds_reservation_until_it_answers(self):
        fleet = FakeFleet([box(1, 1), box(2, 1)])
        ops = FakeOps(self.clock)
        jr = lanes.JobRun(self.job([spec("nominal", 960000)], l2=True), fleet=fleet, ops=ops, sleep=self.tick,
                          now=self.clock)
        jr.resume()
        boxes = {x["id"]: x for x in fleet.boxes()}
        jr.dispatch(boxes)
        name, bid = ops.launched[0][0], ops.launched[0][1]
        ops.down.add(bid)
        for _ in range(7):
            jr.poll(boxes)
            self.t[0] += 60
        self.assertIn(name, jr.zombies)
        self.assertEqual(lanes.Ledger().l2_count(), 1)   # it may still be calling Jev: the L2-on slot stays held
        self.assertEqual(jr.cells[ops.launched[0][2][0]]["status"], "todo")
        ops.down.clear()
        jr.poll(boxes)
        self.assertIn(name, ops.stopped)
        self.assertEqual(lanes.Ledger().l2_count(), 0)

    def test_rebalance_moves_lanes_off_a_starved_box(self):
        fleet = FakeFleet([box(1, 2), box(2, 2)])
        ops = FakeOps(self.clock)
        cells = [spec("nominal", 960000 + i) for i in range(8)]
        jr = lanes.JobRun(self.job(cells), fleet=fleet, ops=ops, sleep=self.tick, now=self.clock)
        jr.resume()
        boxes = {x["id"]: x for x in fleet.boxes()}
        lanes.CELLS_PER_LANE = 2     # one-cell lanes are never moved (restarting an episode is never faster)
        jr.dispatch(boxes)
        self.assertEqual(len(jr.lanes), 4)
        fleet.reb = [{"from": "i-1", "name": "jh-1", "lanes": 1, "keep": 1, "to": []}]
        fleet._boxes["i-1"]["starved"] = True
        jr.act_rebalance({x["id"]: x for x in fleet.boxes()})
        self.assertEqual(len(ops.stopped), 1)
        self.assertEqual(sum(1 for ln in jr.lanes.values() if ln["box"] == "i-1"), 1)
        jr.act_rebalance({x["id"]: x for x in fleet.boxes()})               # once per window
        self.assertEqual(len(ops.stopped), 1)

    # ------------------------------------------------------------------ L2-on cap
    def test_l2_on_cap_fleet_wide(self):
        led = lanes.Ledger()
        for i in range(11):
            self.assertIsNotNone(led.reserve("robo-other", f"jh-o-{i:03d}", "i-9", True, 99, ["x"]))
        self.assertEqual(led.l2_count(), 11)
        fleet = FakeFleet([box(1, 4)])
        ops = FakeOps(self.clock)
        lanes.CELLS_PER_LANE = 1
        jr = lanes.JobRun(self.job([spec("nominal", 960000 + i) for i in range(3)], l2=True), fleet=fleet, ops=ops,
                          sleep=self.tick, now=self.clock)
        jr.resume()
        jr.dispatch({x["id"]: x for x in fleet.boxes()})
        self.assertEqual(len(ops.launched), 1)                                 # 11 + 1 = 12: the cap
        self.assertEqual(led.l2_count(), 12)
        self.assertIsNone(led.reserve("x", "jh-x-1", "i-8", True, 99, ["y"]))
        self.assertIsNotNone(led.reserve("x", "jh-x-2", "i-8", False, 99, ["y"]))   # L2-off lanes are not capped
        led.release("jh-o-000")
        jr.dispatch({x["id"]: x for x in fleet.boxes()})
        self.assertEqual(len(ops.launched), 2)

    def test_l2_cap_under_concurrent_reservations(self):
        led = lanes.Ledger()
        got = []

        def grab(i):
            got.append(led.reserve(f"job{i % 3}", f"jh-c-{i:03d}", f"i-{i % 4}", True, 99, ["x"]))
        th = [threading.Thread(target=grab, args=(i,)) for i in range(30)]
        [t.start() for t in th]
        [t.join() for t in th]
        self.assertEqual(sum(1 for g in got if g is not None), 12)
        self.assertEqual(led.l2_count(), 12)
        per_box_ports = {}
        for n, e in led.snapshot()[0]["lanes"].items():
            per_box_ports.setdefault(e["box"], []).append(e["port"])
        self.assertTrue(all(len(p) == len(set(p)) for p in per_box_ports.values()))

    def test_two_jobs_share_boxes(self):
        fleet = FakeFleet([box(1, 2)])
        res = {}

        def go(jid):
            ops = FakeOps(self.clock)
            res[jid] = (ops, self.run_job(self.job([spec("nominal", 960000 + i) for i in range(3)], jid=jid), fleet, ops))
        lanes.CELLS_PER_LANE = 1
        th = [threading.Thread(target=go, args=(j,)) for j in ("jobA", "jobB")]
        [t.start() for t in th]
        [t.join() for t in th]
        self.assertTrue(all(r["valid"] for _, rows in res.values() for r in rows))
        self.assertEqual(lanes.Ledger().snapshot()[0]["lanes"], {})

    # ------------------------------------------------------------------ resumability
    def test_resume_runs_only_missing_cells(self):
        fleet = FakeFleet([box(1, 4)])
        cells = [spec("nominal", 960000 + i) for i in range(3)]
        job = self.job(cells)
        out = Path(job["out_dir"])
        (out / cells[0]["cell_key"]).mkdir(parents=True)
        (out / cells[0]["cell_key"] / "result.json").write_text(json.dumps(result(success=False)))
        (out / cells[1]["cell_key"]).mkdir(parents=True)                       # invalid once: one retry left
        (out / cells[1]["cell_key"] / "result.json").write_text(json.dumps(result(valid=False, why="infra")))
        ops = FakeOps(self.clock)
        rows = self.run_job(job, fleet, ops)
        ran = sorted(k for _, _, keys, _ in ops.launched for k in keys)
        self.assertEqual(ran, sorted([cells[1]["cell_key"], cells[2]["cell_key"]]))
        self.assertFalse(rows[0]["success"])
        self.assertTrue(rows[1]["valid"])
        ops2 = FakeOps(self.clock)
        rows2 = self.run_job(job, fleet, ops2)                                  # everything pulled: nothing runs
        self.assertEqual(ops2.launched, [])
        self.assertEqual([r["success"] for r in rows2], [r["success"] for r in rows])

    def test_resume_adopts_lanes_in_flight(self):
        fleet = FakeFleet([box(1, 2)])
        ops = FakeOps(self.clock)
        job = self.job([spec("nominal", 960000)])
        jr = lanes.JobRun(job, fleet=fleet, ops=ops, sleep=self.tick, now=self.clock)
        jr.resume()
        jr.dispatch({x["id"]: x for x in fleet.boxes()})
        jr.save()
        self.assertEqual(len(ops.launched), 1)                                  # ... and the runner dies here
        rows = self.run_job(job, fleet, ops)
        self.assertEqual(len(ops.launched), 1)                                  # re-adopted, not relaunched
        self.assertTrue(rows[0]["valid"])

    # ------------------------------------------------------------------ rows + events
    def test_row_building(self):
        s = spec("v2:stall_long", 960001, "hard", rep=1)
        row = lanes.build_row(s, result(llm=5, rt=2, rt_usd=0.10, wall=320.0),
                              {"lane_s": 360.0, "usd_h": 2.0, "lanes_on_box": 4, "box": "jh-1", "gpu": "RTX", "attempts": 1})
        self.assertEqual((row["scenario"], row["seed"], row["rep"]), ("P4a/v2:stall_long/hard", 960001, 1))
        self.assertEqual((row["valid"], row["success"], row["strict"]), (True, True, True))
        self.assertEqual((row["jev_calls"], row["realtime_calls"], row["llm_calls"]), (5, 2, 7))
        self.assertEqual(row["l1_ms_p95"], 4.5)
        self.assertAlmostEqual(row["usd_box"], 2.0 * 360 / 3600 / 4)
        self.assertAlmostEqual(row["usd"], round(2.0 * 360 / 3600 / 4 + 0.10, 4))
        nested = {"valid": True, "success_referee": False, "success_referee_strict": False, "wall_s": 10,
                  "hook_results": {"crystal": {"llm_calls": 4, "l1_ms_p95": 3.0, "floor": {"realtime_calls": 1,
                                                                                          "realtime_usd": 0.05}}}}
        r2 = lanes.build_row(s, nested, {"lane_s": 0})
        self.assertEqual((r2["llm_calls"], r2["realtime_calls"], r2["usd_realtime"], r2["success"]), (5, 1, 0.05, False))
        inv = lanes.build_row(s, {"valid": False, "success_referee": True, "invalid_reason": "infra: x"}, {})
        self.assertEqual((inv["valid"], inv["success"], inv["invalid_reason"]), (False, False, "infra: x"))

    def test_events_contract(self):
        os.environ["JH_GEN"] = "3"
        os.environ["JH_EXAM_DIGEST"] = "sha256:abc"
        fleet = FakeFleet([box(1, 1)])
        ops = FakeOps(self.clock)
        s = spec("v1:nudge_ball", 960002, "hard", rep=2)
        self.run_job(self.job([s], backend="isaac"), fleet, ops)
        ev = self.events()
        self.assertEqual([e["event"] for e in ev], ["shift-started", "shift-scored"])
        st, sc = ev
        for e in ev:
            for f in ("ts", "event", "gen", "examDigest", "shift", "candidate", "split", "phase", "cell", "box", "lane",
                      "backend", "id"):
                self.assertIn(f, e)
            self.assertEqual(e["cell"], "P4a/v1:nudge_ball/hard#2")
            self.assertEqual(e["box"], "i-1")
            self.assertEqual((e["gen"], e["examDigest"], e["backend"]), (3, "sha256:abc", "isaac"))
            self.assertTrue(e["ts"].endswith("Z"))
        self.assertEqual(st["shift"], sc["shift"])
        self.assertNotEqual(st["id"], sc["id"])
        for f in ("success", "strict", "valid", "llm_calls", "l1_ms_p95", "usd", "wall_s"):
            self.assertIn(f, sc)
        self.assertFalse({"arm", "night"} & (set(st) | set(sc)))   # optional: absent when the job has none

    def test_events_carry_arm_and_night(self):
        fleet = FakeFleet([box(1, 1)])
        ops = FakeOps(self.clock)
        self.run_job(self.job([spec("nominal", 960002)], backend="isaac", arm="dev-off-n1", night=1), fleet, ops)
        ev = self.events()
        self.assertEqual([(e["event"], e["phase"], e["arm"], e["night"]) for e in ev],
                         [("shift-started", "dev-off", "dev-off-n1", 1), ("shift-scored", "dev-off", "dev-off-n1", 1)])

    def test_backend_seam(self):
        with self.assertRaises(NotImplementedError):
            lanes.run_job(self.job([spec("nominal", 960000)], backend="bullet"), fleet=FakeFleet([]))
        with self.assertRaisesRegex(ValueError, "scene_sha256"):   # MuJoCo lanes (stage/tests/test_routing.py)
            lanes.run_job(self.job([spec("nominal", 960000)], backend="mujoco"), fleet=FakeFleet([]))

    # ------------------------------------------------------------------ box-side scripts
    def test_launch_script_shape(self):
        lane = {"name": "jh-abc-001", "run": "~/jh/runs/jh-abc/jh-abc-001", "port": 8901, "l2_on": True,
                "specs": [spec("nominal", 960000)], "lab_commit": "cb81121", "expected_per_h": 6.667,
                "episode_timeout": 3600}
        s = lanes.launch_script(lane)
        self.assertIn("nohup setsid bash", s)
        self.assertIn('echo $! > "$D/pid"', s)
        self.assertIn("--lanes 1 --port0 8901", s)
        self.assertIn(". /dev/shm/jh_env_jh-abc-001; set +a; rm -f /dev/shm/jh_env_jh-abc-001", s)
        self.assertIn('"unit": "episode"', s)
        self.assertNotIn("pkill", s)
        self.assertNotIn("killall", s)
        off = lanes.launch_script({**lane, "l2_on": False})
        self.assertNotIn(". /dev/shm/jh_env", off)
        plan = s.split("<<'JH_PLAN_EOF'\n", 1)[1].split("\nJH_PLAN_EOF", 1)[0]
        self.assertEqual(json.loads(plan)["episodes"][0]["seed"], 960000)
        self.assertEqual(lanes.ep_rel(spec("v2:stall_long", 960001)), "P4a/v2_stall_long/scripted/s960001")
        self.assertEqual(lanes.ep_rel(spec("v1:nudge_ball", 960001)), "P4a/nudge_ball/scripted/s960001")

    def test_no_pattern_kills_and_no_keys_in_sources(self):
        import re
        d = Path(lanes.__file__).resolve().parent
        for f in sorted(d.glob("*.py")):
            src = f.read_text()
            self.assertIsNone(re.search(r"\b(pkill|killall)\b", src), f.name)
            self.assertIsNone(re.search(r"(sk-|hg_|ani_)[A-Za-z0-9]{16,}", src), f.name)

    def test_probe_and_stop_scripts_run(self):
        """The real box-side PROBE and STOP scripts against a temp home (no ssh)."""
        import subprocess
        import sys
        home = self.tmp / "home"
        run = home / "jh/runs/jh-x/jh-x-001"
        ep = run / "P4a/nominal/scripted/s960000"
        ep.mkdir(parents=True)
        (ep / ".claim").write_text("1")
        (ep / "result.json").write_text("{}")
        (home / "jane-lanes/jh-x-001").mkdir(parents=True)
        p = subprocess.Popen(["sleep", "30"], start_new_session=True)
        (home / "jane-lanes/jh-x-001/pid").write_text(str(p.pid))
        (home / "jh/srcs/cabcdef12").mkdir(parents=True)        # an installed, import-checked bundle
        (home / "jh/srcs/cabcdef12/IMPORTS.json").write_text(json.dumps(
            {"version": "cabcdef12:aaaa", "lab_commit": "cb81121", "imports": {"floor.hook": "ok 0.1s"}, "ts": 1}))
        (home / "jh/srcs/c00000000").mkdir(parents=True)        # a half-synced one (no record): not reported
        env = {**os.environ, "HOME": str(home)}
        q = {"jh-x-001": {"run": "~/jh/runs/jh-x/jh-x-001", "cells": {"k": "P4a/nominal/scripted/s960000"}}}
        out = subprocess.run([sys.executable, "-"], input=lanes.PROBE.replace("QJSON", repr(json.dumps(q))),
                             capture_output=True, text=True, env=env, timeout=30).stdout
        res = json.loads(out.split("JHPROBE=", 1)[1])
        self.assertEqual(res["srcs"], {"cabcdef12": {"version": "cabcdef12:aaaa", "lab_commit": "cb81121",
                                                    "imports": {"floor.hook": "ok 0.1s"}}})
        ln = res["lanes"]["jh-x-001"]
        self.assertTrue(ln["alive"])
        self.assertIsNotNone(ln["cells"]["k"]["result"])
        self.assertIsNone(ln["cells"]["k"]["spec"])
        out = subprocess.run([sys.executable, "-"], input=lanes.STOP.replace("QJSON", repr(json.dumps(
            {"jh-x-001": "~/jh/runs/jh-x/jh-x-001"}))), capture_output=True, text=True, env=env, timeout=60).stdout
        self.assertIn(p.pid, json.loads(out.split("JHSTOP=", 1)[1])["signalled"])
        p.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()


class BundleVersion(unittest.TestCase):
    """Every lane runs its runner's bundle, from that bundle's own dir ~/jh/srcs/<content>; another runner's bundle
    (the legacy ~/jh/src that lineage 2's runners sync, or another content dir) is never re-synced."""

    def test_src_content(self):
        from stage import box as B
        self.assertEqual(B.src_content("cdeadbeef:0123456789ab"), "cdeadbeef")
        self.assertIsNone(B.src_content("e1ebebf12345"))      # bundles from before content versions
        self.assertIsNone(B.src_content(None))

    def test_missing_bundle_is_installed_not_dispatched(self):
        from unittest import mock
        from stage import box as B
        from stage import lanes as L
        ops = L.BoxOps()
        b = {"id": "i-1", "ip": "10.0.0.1", "name": "jh-1", "region": "us-east-2", "type": "g7e.4xlarge"}
        # Nov 17: lineage 2's rounds dispatch c5baecb11 from ~/jh/src; a newer runner on the same box must neither
        # treat that as its bundle nor re-sync it (the two used to rsync --delete ~/jh/src under each other's lanes)
        probe = {"hydrated": True, "ready": {"ready": True, "lab_commit": "cb81121", "src": "c5baecb11:ba9cfaf5f62d",
                                            "gpu": "L40S"}, "srcs": {}}
        calls = []
        with mock.patch.object(B, "want_src", return_value="cabcdef12"), \
                mock.patch.object(ops, "_sync_bg", side_effect=lambda box, want, have: calls.append((want, have))):
            self.assertFalse(ops.ensure_ready(b, {"lab_commit": "cb81121"}, probe))
            probe["srcs"]["cabcdef12"] = {"version": "cabcdef12:aaaa", "lab_commit": "other", "imports": {"veil.core": "ok"}}
            self.assertFalse(ops.ensure_ready(b, {"lab_commit": "cb81121"}, probe))   # checked in another lab tree
        self.assertEqual(calls, [("cabcdef12", None)] * 2)
        probe["srcs"]["cabcdef12"]["lab_commit"] = "cb81121"
        with mock.patch.object(B, "want_src", return_value="cabcdef12"), \
                mock.patch.object(B, "install_harness", return_value="h"), \
                mock.patch.object(ops, "_sync_bg", side_effect=AssertionError("no sync when the bundle is installed")):
            self.assertTrue(ops.ensure_ready(b, {"lab_commit": "cb81121"}, probe))
        self.assertEqual(probe["ready"]["src"], "c5baecb11:ba9cfaf5f62d")

    def test_lane_imports_its_runners_bundle_dir(self):
        from unittest import mock
        from stage import box as B
        from stage import lanes as L
        lane = {"name": "jh-x-001", "run": "~/jh/runs/jh-x/jh-x-001", "port": 8900, "l2_on": False, "specs": [{"seed": 1}],
                "lab_commit": "cb81121", "src_content": None, "expected_per_h": 12.0, "episode_timeout": 3600}
        legacy = L.launch_script(lane)   # no env: the legacy layout, exactly as before (lineage 2's own code path)
        self.assertIn("$HOME/jh/src:", legacy)
        sent = []
        b = {"id": "i-1", "ip": "10.0.0.1", "name": "jh-1", "region": "us-east-2", "type": "g7e.4xlarge"}
        with mock.patch.object(B, "want_src", return_value="cabcdef12"), \
                mock.patch.object(B, "bash", side_effect=lambda box, s, t: sent.append(s) or (0, "LAUNCHED=4242\n", "")):
            self.assertEqual(L.BoxOps().launch(b, lane), 4242)
        self.assertIn("$HOME/jh/srcs/cabcdef12:", sent[0])
        self.assertNotIn("$HOME/jh/src:", sent[0])
        self.assertEqual(sent[0], L.launch_script({**lane, "env": B.env_prelude("cb81121", "cabcdef12")}))
        self.assertEqual(B.env_prelude("cb81121"), B.env_prelude("cb81121", None))
        with self.assertRaises(ValueError):
            B.src_home("../x")


class JaneEndpoint(unittest.TestCase):
    def test_lanes_get_the_chat_endpoint(self):
        from stage import box as B
        self.assertEqual(B.chat_url("https://llm.dev.exowatt.com:18443"), "https://llm.dev.exowatt.com:18443/v1/chat/completions")
        self.assertEqual(B.chat_url("https://x/v1/chat/completions"), "https://x/v1/chat/completions")
        import subprocess
        from unittest import mock

        def fake_run(cmd, timeout, cwd=None, input=None, env=None, check=True):   # no AWS / `phi` in unit tests
            out = '{"JEV_API_KEY": "jev-test"}\n' if cmd[0] == "aws" else "gw-test\n"
            return subprocess.CompletedProcess(cmd, 0, out, "")

        with mock.patch.object(B, "run", side_effect=fake_run), mock.patch.dict(B._secret_cache, clear=True):
            env = B._secret_env("https://llm.dev.exowatt.com:18443")
        self.assertIn("JH_GATEWAY_URL=https://llm.dev.exowatt.com:18443/v1/chat/completions", env)

    def test_jane_never_answered_is_invalid(self):
        from stage import lanes as L
        spec = {"seed": 940100, "cell_key": "k", "jh": {"scenario": "P4a/nominal/reg", "rep": 0, "phase": "day"}}
        res = {"valid": True, "success": False, "hook_results": {"crystal": {"llm_calls": 3, "llm_calls_jev": 2},
               "floor": {"realtime_calls": 1, "realtime_ok": 0, "realtime_usd": 0.0}}}
        row = L.build_row(spec, res, {})
        self.assertFalse(row["valid"])
        self.assertIn("jane unreachable", row["invalid_reason"])
        res["hook_results"]["floor"].update(realtime_ok=1, realtime_usd=0.02)
        self.assertTrue(L.build_row(spec, res, {})["valid"])


class Preflight(unittest.TestCase):
    def test_preflight_rule(self):
        from stage import box as B
        good = {"jane": {"ok": True, "text": True, "usd": 0.02}, "jev": {"ok": True, "probs": True}}
        self.assertTrue(B.preflight_ok(good)[0])
        for bad in ({"jane": {"ok": False, "error": "http_405"}, "jev": good["jev"]},
                    {"jane": {"ok": True, "text": False, "usd": 0.0}, "jev": good["jev"]},   # empty refusal
                    {"jane": {"ok": True, "text": True, "usd": 0.0}, "jev": good["jev"]},    # nothing billed
                    {"jane": good["jane"], "jev": {"ok": False}}, None):
            self.assertFalse(B.preflight_ok(bad)[0], bad)

    def test_row_carries_llm_error_counts(self):
        from stage import lanes as L
        spec = {"seed": 940100, "cell_key": "k", "jh": {"scenario": "P4a/nominal/reg", "rep": 0, "phase": "day"}}
        res = {"valid": True, "success": True, "hook_results": {"crystal": {"llm_calls": 4, "llm_calls_jev": 2},
               "floor": {"realtime_calls": 2, "realtime_ok": 1, "realtime_usd": 0.02, "jev_real_errors": {"errors": 1, "r429": 1}}}}
        row = L.build_row(spec, res, {})
        self.assertEqual((row["jane_ok"], row["jane_err"], row["jev_err"]), (1, 1, 2))
        self.assertTrue(row["valid"])   # partly answered: valid, but diagnostics flag the arm critical


class LlmDiagnostics(unittest.TestCase):
    def test_llm_errors_and_dead_night(self):
        import json as _j
        import tempfile
        from pathlib import Path as _P
        import importlib.util
        spec = importlib.util.spec_from_file_location("diag", _P(__file__).resolve().parents[2] / "pack" / "diagnostics.py")
        D = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(D)
        d = _P(tempfile.mkdtemp())
        evs = [{"event": "shift-scored", "gen": 0, "candidate": "s", "split": "dev", "phase": "dev-on", "valid": True, "jane_err": 1, "jev_err": 0},
               {"event": "shift-scored", "gen": 0, "candidate": "s", "split": "train", "phase": "day", "valid": False, "jane_err": 1},
               {"event": "shift-scored", "gen": 0, "candidate": "s", "split": "dev", "phase": "dev-off", "valid": True},
               {"event": "dream-finished", "gen": 0, "candidate": "s", "llm_usd": 0.0},
               {"event": "dream-finished", "gen": 0, "candidate": "t", "llm_usd": 2.9}]
        (d / "events.jsonl").write_text("".join(_j.dumps(e) + "\n" for e in evs))
        f = D.llm_findings(d)
        kinds = sorted((x["kind"], x["severity"], x["arm"]) for x in f)
        self.assertEqual(kinds, [("llm-errors", "critical", "g0:s:dev:dev-on"), ("llm-errors", "warning", "g0:s:train:day"),
                                 ("night-no-llm", "critical", "g0:s:night")])


class BlowupDiagnostics(unittest.TestCase):
    def test_blowup_counts_and_decides(self):
        import importlib.util
        import tempfile
        spec = importlib.util.spec_from_file_location("diag2", Path(__file__).resolve().parents[2] / "pack" / "diagnostics.py")
        D = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(D)
        run = Path(tempfile.mkdtemp(prefix="jh-blow-"))
        row = lambda sc, rep, ok, fm="": {"scenario": sc, "rep": rep, "seed": 960000 + rep, "valid": True,  # noqa: E731
                                           "success": ok, "failure_mode": fm}
        champ = [row("P4a/a/reg", 0, True), row("P4a/b/hard", 0, True), row("P4a/c/reg", 0, False)]
        cand = [row("P4a/a/reg", 0, True), row("P4a/b/hard", 0, False, "sim_blowup (second time on this episode)"),
                row("P4a/c/reg", 0, False)]
        for cid, rows in (("g0-seed", champ), ("g1-x", cand)):
            (run / "rounds" / cid / "arms").mkdir(parents=True)
            (run / "rounds" / cid / "arms" / "dev-off.json").write_text(json.dumps(rows))
        (run / "gens" / "gen-1").mkdir(parents=True)
        (run / "gens" / "gen-1" / "record.json").write_text(json.dumps({"championBefore": "g0-seed", "candidates": [{"id": "g1-x"}]}))
        f = D.blowup_findings(run, 1)
        kinds = sorted((x["kind"], x["severity"], x["arm"]) for x in f)
        self.assertEqual(kinds, [("blowup-decides", "critical", "g1-x vs g0-seed"), ("sim-blowups", "warning", "g1-x:dev-off")])

    def test_invalid_blowups_still_counted(self):
        """Exam `blowup: "invalid"` (D30): the cell is invalid in that arm, so no comparison pairs it, but sim-blowups
        still counts it."""
        import importlib.util
        import tempfile
        spec = importlib.util.spec_from_file_location("diag2b", Path(__file__).resolve().parents[2] / "pack" / "diagnostics.py")
        D = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(D)
        run = Path(tempfile.mkdtemp(prefix="jh-blow-"))
        row = lambda sc, ok, **kw: {"scenario": sc, "rep": 0, "seed": 960000, "valid": True, "success": ok, **kw}  # noqa: E731
        champ = [row("P4a/a/reg", True), row("P4a/b/hard", True)]
        cand = [row("P4a/a/reg", True), row("P4a/b/hard", False, valid=False, failure_mode="sim_blowup (second time on this episode)",
                                            invalid_reason=lanes.BLOWUP_INVALID)]
        for cid, rows in (("g0-seed", champ), ("g1-x", cand)):
            (run / "rounds" / cid / "arms").mkdir(parents=True)
            (run / "rounds" / cid / "arms" / "dev-off.json").write_text(json.dumps(rows))
        (run / "gens" / "gen-1").mkdir(parents=True)
        (run / "gens" / "gen-1" / "record.json").write_text(json.dumps({"championBefore": "g0-seed", "candidates": [{"id": "g1-x"}]}))
        f = D.blowup_findings(run, 1)
        self.assertEqual([(x["kind"], x["arm"]) for x in f], [("sim-blowups", "g1-x:dev-off")])
        self.assertIn("1 cells invalid by a physics blow-up", f[0]["observed"])


class RehearsalNoise(unittest.TestCase):
    def test_null_and_sign_tests(self):
        import importlib.util
        import tempfile
        spec = importlib.util.spec_from_file_location("diag3", Path(__file__).resolve().parents[2] / "pack" / "diagnostics.py")
        D = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(D)
        run = Path(tempfile.mkdtemp(prefix="jh-noise-"))
        rd = run / "rounds" / "g0-seed"
        (rd / "arms").mkdir(parents=True)
        (rd / "night").mkdir()
        (run / "rounds" / "g0-seed.n1" / "night").mkdir(parents=True)
        for d in (rd / "night", run / "rounds" / "g0-seed.n1" / "night"):
            (d / "night.json").write_text(json.dumps({"shipped": False}))
        dev = lambda flip: [{"scenario": f"P4a/c{i}/reg", "rep": 0, "valid": True, "success": not (i in flip),  # noqa: E731
                             "strict": True} for i in range(100)]
        (rd / "arms" / "dev-off.json").write_text(json.dumps(dev({1, 2, 3, 4, 5})))
        (rd / "arms" / "dev-off-n1.json").write_text(json.dumps(dev({6, 7, 8, 9, 10})))    # 10/100 discordant
        reh = lambda bad: [{"scenario": f"P4a/c{i}/reg", "seed": 940100 + i, "valid": True, "success": i not in bad,  # noqa: E731
                            "strict": True} for i in range(84)]
        (rd / "arms" / "rehearse-abc-new.json").write_text(json.dumps(reh({0, 1, 2, 3})))
        (rd / "arms" / "rehearse-abc-old.json").write_text(json.dumps(reh({10, 11})))
        f = D.rehearsal_noise_findings(run, 0)
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0]["severity"], "warning")
        self.assertIn("10/100 = 0.100", f[0]["observed"])
        self.assertIn("W 2 L 4", f[0]["observed"])
        self.assertAlmostEqual(D.p_ship_null(84, 0.095), 0.571, places=2)
        self.assertAlmostEqual(D.sign_p(2, 7), 0.1797, places=3)


class CapFile(unittest.TestCase):
    def test_operator_cap_file_moves_the_cap(self):
        import json as _j
        import tempfile
        from pathlib import Path as _P
        from stage import lanes as L
        d = _P(tempfile.mkdtemp())
        led = L.Ledger(d / "stage-lanes.json", d / "l2on.json", cap=1)
        self.assertIsNotNone(led.reserve("j", "a", "i-1", True, 8, ["x"]))
        self.assertIsNone(led.reserve("j", "b", "i-1", True, 8, ["y"]))
        (d / "l2on-cap.json").write_text(_j.dumps({"cap": 2, "why": "test"}))
        self.assertIsNotNone(led.reserve("j", "b", "i-1", True, 8, ["y"]))
        self.assertEqual(led.cap_now(), 2)


class PortCooldown(unittest.TestCase):
    def test_released_port_is_not_reused_at_once(self):
        import tempfile
        from pathlib import Path as _P
        from stage import lanes as L
        d = _P(tempfile.mkdtemp())
        led = L.Ledger(d / "stage-lanes.json", d / "l2on.json", cap=10)
        p1 = led.reserve("j", "a", "i-1", False, 8, ["x"])
        led.release("a")
        p2 = led.reserve("j", "b", "i-1", False, 8, ["y"])
        self.assertNotEqual(p1, p2)
        self.assertEqual(led.reserve("j", "c", "i-2", False, 8, ["z"]), p1)   # other boxes are unaffected


class ConcurrentArms(unittest.TestCase):
    """Nov 17 regression: two rehearsals of one night ran the same 84 cells with different libraries at the same time;
    their lane jobs shared an id, the second adopted the first's lanes, and both arms read each other's episodes."""
    setUp, tearDown, clock, job = LanesTest.setUp, LanesTest.tearDown, LanesTest.clock, LanesTest.job

    def test_same_cells_different_library_never_share_a_lane(self):
        from stage import round as R
        run = self.tmp / "lineage-x"
        libs = []
        for name, text in (("lib-a", "A"), ("lib-b", "B")):
            d = self.tmp / name
            d.mkdir()
            (d / "r2.py").write_text(text)
            libs.append(d)
        cells = [spec("nominal", 940100 + i) for i in range(12)]
        raw = [{"seed": c["seed"], "scenario": c["jh"]["scenario"]} for c in cells]
        ida = R.job_id(run, "g0-seed", "rehearse", raw, libs[0], self.tmp / "shifts" / "rehearse-a-new")
        idb = R.job_id(run, "g0-seed", "rehearse", raw, libs[1], self.tmp / "shifts" / "rehearse-b-new")
        self.assertNotEqual(ida, idb)
        # same library, different arm dir: still distinct
        self.assertNotEqual(ida, R.job_id(run, "g0-seed", "rehearse", raw, libs[0], self.tmp / "shifts" / "rehearse-c-new"))
        # same measurement (shared cache, flock-guarded): same id, so a restarted runner re-adopts its own lanes
        self.assertEqual(ida, R.job_id(run, "g0-seed", "rehearse", raw, libs[0], self.tmp / "shifts" / "rehearse-a-new"))

        lanes.CELLS_PER_LANE = 2
        fleet = FakeFleet([box(1, 4), box(2, 4)])
        ops = FakeOps(self.clock)
        ledger = lanes.Ledger()
        out = {}

        def go(jid):
            out[jid] = lanes.run_job(self.job(cells, jid=jid), fleet=fleet, ops=ops, ledger=ledger,
                                     sleep=lambda s: time.sleep(0.01), now=time.time)

        ts = [threading.Thread(target=go, args=(j,)) for j in (ida, idb)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(timeout=120)
        self.assertEqual(sorted(out), sorted([ida, idb]))
        names = {j: {n for n, _, _, _ in ops.launched if n.startswith(lanes.lane_prefix(j))} for j in (ida, idb)}
        self.assertTrue(names[ida] and names[idb])
        self.assertFalse(names[ida] & names[idb])                     # no lane is shared
        self.assertEqual(len({n for n, _, _, _ in ops.launched}), len(ops.launched))   # no lane name reused
        for j in (ida, idb):
            self.assertEqual(len(out[j]), 12)
            self.assertTrue(all(r["valid"] for r in out[j]))


class StallWatchdog(unittest.TestCase):
    def test_lane_script_kills_a_wedged_episode_and_the_lane_finishes(self):
        import re
        import subprocess
        import tempfile
        import textwrap
        t = Path(tempfile.mkdtemp(prefix="jh-stall-"))
        L, D = t / "run", t / "lane"
        (L / "P4a" / "c" / "scripted" / "s1").mkdir(parents=True)
        D.mkdir()
        lane = {"name": "jh-test-001", "run": str(L), "port": 8900, "specs": [{"x": 1}], "episode_timeout": 3600,
                "l2_on": False, "lab_commit": "cb81121", "expected_per_h": 12.0}
        body = lanes.launch_script(lane).split("cat > \"$L/lane.sh\" <<'JH_LANE_EOF'\n")[1].split("JH_LANE_EOF")[0]
        body = body.replace(f"D=~/jane-lanes/{lane['name']}", f"D={D}")
        body = "\n".join(x for x in body.splitlines() if "isaaclab3/env.sh" not in x)
        fake = textwrap.dedent(f"""
            import subprocess, sys
            open("{L}/P4a/c/scripted/s1/episode.log", "w").write("start\\n")
            # like learning.eval.batch: the episode runs under `timeout`, its args name learning.eval.episode
            rc = subprocess.run(["timeout", "600", sys.executable, "-c", "import time; time.sleep(600)", "--spec",
                                 "{L}/P4a/c/scripted/s1/spec.json"]).returncode
            open("{L}/episode_rc", "w").write(str(rc))
        """)
        (t / "fake_batch.py").write_text(fake)
        body, n = re.subn(r"python -u -m learning\.eval\.batch [^&]*&", f"{sys.executable} {t / 'fake_batch.py'} &", body)
        self.assertEqual(n, 1)
        body = body.replace(f"STALL_S={lanes.STALL_S}", "STALL_S=2").replace("while sleep 60", "while sleep 1")
        (t / "lane.sh").write_text(body)
        r = subprocess.run(["timeout", "60", "bash", str(t / "lane.sh")], capture_output=True, text=True, timeout=90)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertIn("killing episode pid", (L / "STALLS").read_text())
        self.assertNotEqual((L / "episode_rc").read_text(), "0")         # the episode was stopped (timeout forwards TERM)
        self.assertTrue((L / "EXIT").exists())
        shutil.rmtree(t, ignore_errors=True)


class InstrumentVoid(unittest.TestCase):
    def test_marker_makes_every_run_invalid(self):
        import tempfile
        from stage import round as R
        run = Path(tempfile.mkdtemp(prefix="jh-void-"))
        rd = run / "rounds" / "g1-x"
        rd.mkdir(parents=True)
        rows = [{"scenarioId": "P4a/nominal/reg", "rep": 0, "runId": "a", "score": 1.0, "valid": True, "metrics": {}}]
        self.assertEqual(R.instrument_void(run, rd, "g1-x", "g1-g1-x-dev", rows), rows)
        (rd / "instrument-void.json").write_text(json.dumps({"reason": "ship gate unreachable"}))
        out = R.instrument_void(run, rd, "g1-x", "g1-g1-x-dev", rows)
        self.assertEqual((out[0]["valid"], out[0]["score"]), (False, 0.0))
        self.assertIn("instrument: ship gate unreachable", out[0]["metrics"]["invalid_reason"])
        self.assertIn('"instrument-void"', (run / "events.jsonl").read_text())
        shutil.rmtree(run, ignore_errors=True)


class NightVoid(unittest.TestCase):
    """D95 (overseer, Nov 22): rounds/<cand>/night-void.json voids one night for a rig fault; every score uses the
    other nights only (D27 mean over the kept ones), the voided night's arms are never run or read; all voided: the
    candidate is not measured."""

    def _round(self, tmp):
        from stage import round as R
        run, cand = tmp / "lineage-t", tmp / "cand"
        (cand / "skills" / "crystallizer").mkdir(parents=True)
        (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        exam = {**R.EXAM, "nights": 2, "reps": 2, "conditions": ["nominal", "v1:nudge_ball"], "profiles": ["reg", "hard"],
                "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000, "guard_base": 961000},
                "seed_scheme": {"kind": "per-cell", "stride": 20}}
        scen = [f"P4a/{c}/{p}" for c in exam["conditions"] for p in exam["profiles"]]
        sf = tmp / "scen.json"
        sf.write_text(json.dumps({"scenarios": scen, "reps": 2}))
        return R, run, cand, exam, scen, sf

    def test_one_night_voided(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="jh-nv-"))
        R, run, cand, exam, scen, sf = self._round(tmp)
        with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "LIBS", tmp / "libs"):
            R.do_round(run, "g1-x", cand, True)
            rd = run / "rounds" / "g1-x"
            self.assertEqual(R.night_void(rd), {})
            (rd / "night-void.json").write_text(json.dumps({"nights": {"1": {"reason": "pkill matched the agent"}}}))
            self.assertEqual(set(R.night_void(rd)), {1})
            n0 = R.to_runscores(R._arm_rows(rd, "dev-off", 0), R._arm_rows(rd, "dev-on", 0), "t")
            rows = R.do_eval(run, "g1-x", cand, "dev", "g1-g1-x-dev", sf, True)
            self.assertEqual(len(rows), len(scen) * 2)
            self.assertTrue(all(r["metrics"].get("nights", 1) == 1 for r in rows))   # one night: no D27 mean
            by = {(r["scenarioId"], r["rep"]): r["score"] for r in n0}
            for r in rows:
                self.assertAlmostEqual(r["score"], by[(r["scenarioId"], r["rep"])])
            g = R.do_eval(run, "g1-x", cand, "guard", "g1-guard", sf, True)
            self.assertEqual(len(g), len(scen) * 2)
            self.assertTrue((rd / "arms" / "g1-guard.json").exists())
            self.assertFalse((rd / "arms" / "g1-guard-n1.json").exists())          # the voided night's arm never runs
            evs = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
            nv = [e for e in evs if e["event"] == "night-void"]
            self.assertTrue(nv and nv[0]["nights"] == [1] and nv[0]["kept"] == [0])
        shutil.rmtree(tmp, ignore_errors=True)

    def test_every_night_voided_is_not_measured(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="jh-nv-"))
        R, run, cand, exam, scen, sf = self._round(tmp)
        with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "LIBS", tmp / "libs"):
            R.do_round(run, "g1-x", cand, True)
            rd = run / "rounds" / "g1-x"
            (rd / "night-void.json").write_text(json.dumps({"nights": {"0": {"reason": "a"}, "1": {"reason": "b"}}}))
            rows = R.do_eval(run, "g1-x", cand, "dev", "g1-g1-x-dev", sf, True)
            self.assertTrue(rows and all(not r["valid"] for r in rows))
            self.assertIn("rig-voided (D95)", rows[0]["metrics"]["invalid_reason"])
        shutil.rmtree(tmp, ignore_errors=True)


class NoChange(unittest.TestCase):
    """D28: a candidate whose nights all kept the champion's library and whose every scored file equals the champion's
    is not measured (its dev could only measure noise); any scored difference, or a shipped library, is measured."""

    def _world(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="jh-nc-"))
        run = tmp / "lineage-t"
        champ, cand = tmp / "champ", tmp / "cand"
        for d in (champ, cand):
            (d / "skills" / "crystallizer").mkdir(parents=True)
            (d / "skills" / "realtime").mkdir(parents=True)
            (d / "settings.json").write_text('{"escalate_below": 0.9}')
            (d / "skills" / "realtime" / "SKILL.md").write_text("realtime")
        (champ / "skills" / "crystallizer" / "recipe.json").write_text('{"max_rehearsals": 3}')
        (cand / "skills" / "crystallizer" / "recipe.json").write_text('{"max_rehearsals": 4}')   # night-only change
        (champ / "candidate.json").write_text('{"id": "seed"}')
        (cand / "candidate.json").write_text('{"id": "g1-x"}')
        libs = {}
        for name, body in (("r1a", "r1"), ("r1b", "r1"), ("r1c", "r1"), ("r1d", "r1"), ("r2", "r2")):
            (tmp / name / "library").mkdir(parents=True)
            (tmp / name / "library" / "r.py").write_text(body)
            libs[name] = tmp / name
        (run / "rounds" / "seed").mkdir(parents=True)
        (run / "rounds" / "seed" / "round.json").write_text(json.dumps({"library_outs": [str(libs["r1a"]), str(libs["r1b"])]}))
        (run / "state.json").write_text(json.dumps({"champion": {"id": "seed", "dir": str(champ)}}))
        return tmp, run, cand, libs

    def test_marker_rows_and_ledger(self):
        from stage import round as R
        tmp, run, cand, libs = self._world()
        rd = run / "rounds" / "g1-x"
        self.assertIsNone(R.no_change(run, "seed", cand, [libs["r1c"], libs["r1d"]]))       # the champion itself
        self.assertIsNone(R.no_change(run, "g1-x", cand, [libs["r2"], libs["r1c"]]))        # a night shipped
        nc = R.no_change_marker(run, rd, "g1-x", cand, [libs["r1c"], libs["r1d"]])
        self.assertIsNotNone(nc)
        self.assertTrue((rd / "no-change.json").exists())
        self.assertIn('"candidate-screened-out"', (run / "change-ledger.jsonl").read_text())
        rows = R.no_change_rows([], ["P4a/nominal/reg", "P4a/nominal/hard"], 2, "g1-g1-x-dev", nc, 4.0)
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(not r["valid"] and "no change" in r["metrics"]["invalid_reason"] for r in rows))
        self.assertAlmostEqual(sum(r["metrics"]["usd"] for r in rows), 4.0)
        shutil.rmtree(tmp, ignore_errors=True)

    def test_scored_difference_is_measured(self):
        from stage import round as R
        tmp, run, cand, libs = self._world()
        (cand / "settings.json").write_text('{"escalate_below": 0.8}')
        self.assertIsNone(R.no_change(run, "g1-x", cand, [libs["r1c"], libs["r1d"]]))
        (cand / "settings.json").write_text('{"escalate_below": 0.9}')
        (cand / "skills" / "realtime" / "SKILL.md").write_text("realtime v2")
        self.assertIsNone(R.no_change(run, "g1-x", cand, [libs["r1c"], libs["r1d"]]))
        shutil.rmtree(tmp, ignore_errors=True)

    def test_fake_round_skips_dev(self):
        import tempfile
        from stage import round as R
        tmp = Path(tempfile.mkdtemp(prefix="jh-nc2-"))
        run, cand = tmp / "lineage-t", tmp / "cand"
        (cand / "skills" / "crystallizer").mkdir(parents=True)
        (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        exam = {**R.EXAM, "nights": 2, "reps": 1, "conditions": ["nominal"], "profiles": ["reg"],
                "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000, "guard_base": 961000},
                "seed_scheme": {"kind": "per-cell", "stride": 20}}
        with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "LIBS", tmp / "libs"), \
                mock.patch.object(R, "no_change", lambda *a: {"reason": "no change: test", "champion": "seed", "libraries": []}):
            st = R.do_round(run, "g1-x", cand, True)
            self.assertTrue(st["done"] and st.get("no_change"))
            self.assertFalse((run / "rounds" / "g1-x" / "arms" / "dev-off.json").exists())
            sf = tmp / "scen.json"
            sf.write_text(json.dumps({"scenarios": ["P4a/nominal/reg"], "reps": 1}))
            rows = R.do_eval(run, "g1-x", cand, "dev", "g1-g1-x-dev", sf, True)
            self.assertEqual([(r["valid"], r["scenarioId"]) for r in rows], [(False, "P4a/nominal/reg")])
        shutil.rmtree(tmp, ignore_errors=True)


class PerCellSeeds(unittest.TestCase):
    """D26: lineage 1's seed = base + rep gave every condition the same 3 layouts; the per-cell scheme must give every
    (condition, profile, rep) its own seed, inside its split's block, and leave lineage 1's cells unchanged."""

    def _exams(self):
        repo = Path(__file__).resolve().parents[2]
        return json.loads((repo / "pack" / "exam.json").read_text()), json.loads((repo / "pack" / "exams" / "lineage-2.json").read_text())

    def test_lineage1_cells_unchanged(self):
        from stage import round as R
        e1, _ = self._exams()
        self.assertEqual(R.cell_seed("dev", "P4a/v1:nudge_ball/hard", 2, e1), 960002)
        self.assertEqual(R.cell_seed("guard", "P4a/nominal/reg", 0, e1), 961000)
        self.assertEqual(R.cell_seed("train", "P4a/nominal/reg", 1, e1), e1["seeds"]["train"][1])

    def test_per_cell_seeds_distinct_and_in_block(self):
        from stage import exam as X
        from stage import round as R
        _, e2 = self._exams()
        scen = [f"{e2['task']}/{c}/{p}" for c in e2["conditions"] for p in e2["profiles"]]
        for split, reps in (("train", e2["seeds"]["train_reps"]), ("dev", e2["reps"]), ("guard", e2["reps"])):
            seeds = [R.cell_seed(split, s, r, e2) for s in scen for r in range(reps)]
            self.assertEqual(len(set(seeds)), len(seeds), split)
            lo, hi = X.SPLITS[split]
            self.assertTrue(all(lo <= x <= hi for x in seeds), (split, min(seeds), max(seeds)))
            self.assertFalse(any(900000 <= x <= 959999 and not 940100 <= x <= 940999 for x in seeds), split)
        with self.assertRaises(ValueError):
            R.cell_seed("dev", scen[0], 20, e2)


class TwoNights(unittest.TestCase):
    """D27: with exam `nights: 2` a round runs two independent nights on the same day log and every dev / guard cell is
    scored as the mean over the two libraries (fake world: no lanes, no LLM)."""

    def test_fake_round_two_nights(self):
        import tempfile
        from stage import round as R
        tmp = Path(tempfile.mkdtemp(prefix="jh-2n-"))
        run, cand = tmp / "lineage-t", tmp / "cand"
        (cand / "skills" / "crystallizer").mkdir(parents=True)
        (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        exam = {**R.EXAM, "nights": 2, "reps": 2, "conditions": ["nominal", "v1:nudge_ball"], "profiles": ["reg", "hard"],
                "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000, "guard_base": 961000},
                "seed_scheme": {"kind": "per-cell", "stride": 20}}
        with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "LIBS", tmp / "libs"):
            st = R.do_round(run, "g1-x", cand, True)
            self.assertEqual(len(st["library_outs"]), 2)
            self.assertNotEqual(R.files_sha(Path(st["library_outs"][0])), R.files_sha(Path(st["library_outs"][1])))
            self.assertTrue((run / "rounds" / "g1-x" / "arms" / "dev-off-n1.json").exists())
            self.assertTrue((run / "rounds" / "g1-x.n1" / "night" / "night.json").exists())
            scen = [f"P4a/{c}/{p}" for c in exam["conditions"] for p in exam["profiles"]]
            sf = tmp / "scen.json"
            sf.write_text(json.dumps({"scenarios": scen, "reps": 2}))
            rows = R.do_eval(run, "g1-x", cand, "dev", "g1-g1-x-dev", sf, True)
            self.assertEqual(len(rows), len(scen) * 2)
            self.assertTrue(all(r["valid"] and r["metrics"]["nights"] == 2 for r in rows))
            for r in rows:
                self.assertAlmostEqual(r["score"], sum(r["metrics"]["night_scores"]) / 2)
            g = R.do_eval(run, "g1-x", cand, "guard", "g1-guard", sf, True)
            self.assertEqual(len(g), len(scen) * 2)
            self.assertTrue((run / "rounds" / "g1-x" / "arms" / "g1-guard-n1.json").exists())
            # the arm events tell the two nights apart (additive `arm` + `night`; Ansible keys arms by them)
            evs = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
            arms = {(e["event"], e["phase"], e["arm"], e.get("night")) for e in evs if e["event"].startswith("arm-")}
            for ph in ("dev-off", "dev-on", "g1-guard"):
                for kind in ("arm-started", "arm-complete"):
                    self.assertIn((kind, ph, ph, 0), arms)
                    self.assertIn((kind, ph, f"{ph}-n1", 1), arms)
            self.assertIn(("arm-started", "day", "day", None), arms)   # the day is no night's arm
            self.assertTrue(all("arm" in e for e in evs if e["event"].startswith("arm-")))
        shutil.rmtree(tmp, ignore_errors=True)

    def test_arm_tags(self):
        from stage import round as R
        self.assertEqual(R.arm_tags("dev-off", None, None), {"arm": "dev-off"})
        self.assertEqual(R.arm_tags("dev-off", "dev-off-n1", 1), {"arm": "dev-off-n1", "night": 1})
        self.assertEqual(R.arm_tags("rehearse", "rehearse-ab12cd34-old", 0), {"arm": "rehearse-ab12cd34-old", "night": 0})
        self.assertEqual((R.nightk(1, 2), R.nightk(0, 1)), (1, None))

    def test_rehearsal_arms_and_jobs_carry_arm_and_night(self):
        """A rehearsal repeat's new/old arms: distinct `arm`, the night's `night`, on the arm events and in the lane job
        (lanes copy them onto every shift event)."""
        import tempfile
        from stage import round as R
        from stage import exam as E
        tmp = Path(tempfile.mkdtemp(prefix="jh-arm-"))
        run = tmp / "lineage-t"
        run.mkdir()
        jobs = []
        cells = [{"scenario": "P4a/nominal/reg", "rep": 0, "seed": 940100}]
        with mock.patch.object(R, "EXAM", {**R.EXAM, "nights": 2}), \
                mock.patch.object(E, "compile_cells", return_value=[spec("nominal", 940100)]), \
                mock.patch.object(lanes, "run_job", side_effect=lambda job: jobs.append(job) or []):
            R.rehearse_repeat(run, "g1-x", tmp, cells, tmp / "lib", tmp / "base", "ab12cd34", 1, None, 1)
        evs = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
        self.assertEqual(sorted((e["event"], e["arm"], e["night"]) for e in evs),
                         sorted((k, f"rehearse-ab12cd34-{w}-r1", 1) for k in ("arm-started", "arm-complete") for w in ("new", "old")))
        self.assertEqual(sorted((j["arm"], j["night"]) for j in jobs),
                         [("rehearse-ab12cd34-new-r1", 1), ("rehearse-ab12cd34-old-r1", 1)])
        shutil.rmtree(tmp, ignore_errors=True)


class Lineage3ExamKeys(unittest.TestCase):
    """D30-D32: the lineage-3 exam keys reach the job / the specs; the lineage-2 exam leaves both byte-identical."""

    L2 = json.loads((Path(__file__).resolve().parents[2] / "pack" / "exams" / "lineage-2.json").read_text())

    def _run_cells(self, exam: dict):
        from stage import round as R
        from stage import exam as E
        seen = {}
        specs = [spec("nominal", 960000), spec("v2:stall_long", 960001)]
        with mock.patch.object(R, "EXAM", exam), mock.patch.object(E, "compile_cells", return_value=json.loads(json.dumps(specs))), \
                mock.patch.object(lanes, "run_job", side_effect=lambda job: seen.setdefault("job", job) and []):
            R.run_cells(Path("/tmp/jh-l3-run"), "g1-x", "dev-off", "dev", [], Path("/tmp/jh-l3-lib"), False, None, False,
                        Path("/tmp/jh-l3-out"))
        return seen["job"], specs

    def test_lineage2_exam_unchanged(self):
        job, specs = self._run_cells(self.L2)
        self.assertNotIn("blowup", job)
        self.assertEqual(job["cells"], specs)                     # hooks untouched: floor.hook:make_hook

    def test_lineage3_keys(self):
        job, specs = self._run_cells({**self.L2, "blowup": "invalid", "escalation_triggers": ["repeat_family"]})
        self.assertEqual(job["blowup"], "invalid")
        self.assertEqual([c["hooks"] for c in job["cells"]], [["floor.escalation:make_hook"]] * 2)
        self.assertEqual([{**c, "hooks": None} for c in job["cells"]], [{**c, "hooks": None} for c in specs])


class Reap(unittest.TestCase):
    """`stage status --reap`: a dead runner's reservation is released only when its lane is not alive on its box,
    also on a box outside the runner's campaign view (a side run's campaign, a MuJoCo CPU box)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-reap-"))
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet"), "JH_STAGE_DIR": str(self.tmp / "stage")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_reap_probes_boxes_outside_the_view(self):
        import socket
        led = lanes.Ledger()
        dead = {"host": socket.gethostname(), "pid": 2 ** 22 + 12345, "start": "1"}
        with led.both() as (d, _):
            for name, bid in (("jh-a-001", "i-9"), ("jh-b-001", "i-9"), ("jh-c-001", "i-gone")):
                d["lanes"][name] = {"job": "j", "box": bid, "l2_on": False, "port": 8900, "ts": 1, "runner": dead, "cells": []}
        fleet = FakeFleet([box(1, 4)])                      # the view: jh-l1 only
        fleet.hidden = {"i-9": box(9, 6)}                    # running in the fleet, another campaign
        probed, cleaned = [], []

        class Ops:
            def probe(self, b, q):
                probed.append(b["id"])
                return {"lanes": {"jh-a-001": {"alive": True}, "jh-b-001": {"alive": False}}}

            def cleanup(self, b, name):
                cleaned.append(name)
        st = lanes.status(reap=True, ops=Ops(), fleet=fleet)
        self.assertEqual(probed, ["i-9"])
        self.assertEqual(sorted(st["lanes"]), ["jh-a-001"])  # alive there: kept; dead: released; box gone: released
        self.assertEqual(cleaned, ["jh-b-001"])


class LineageLabCommit(unittest.TestCase):
    """Nov 19 apparatus fix: the boxes run the LINEAGE exam's `lab_commit` (lineage 4: cce64b7), never stage/exam.py's
    pack/exam.json default (cb81121); lineages 2-3 pin cb81121 and are unchanged."""

    EX = Path(__file__).resolve().parents[2] / "pack" / "exams"

    def _job(self, exam: dict) -> dict:
        from stage import round as R
        from stage import exam as E
        seen = {}
        with mock.patch.object(R, "EXAM", exam), mock.patch.object(E, "compile_cells", return_value=[spec("nominal", 960000)]), \
                mock.patch.object(lanes, "run_job", side_effect=lambda job: seen.setdefault("job", job) and []):
            R.run_cells(Path("/tmp/jh-lab-run"), "g1-x", "dev-off", "dev", [], Path("/tmp/jh-lab-lib"), False, None, False,
                        Path("/tmp/jh-lab-out"))
        return seen["job"]

    def test_job_carries_the_lineage_lab(self):
        for n, want in ((2, "cb81121"), (3, "cb81121"), (4, "cce64b7")):
            e = json.loads((self.EX / f"lineage-{n}.json").read_text())
            self.assertEqual(self._job(e)["lab_commit"], want, n)

    def test_box_exam_keys_read_the_lineage_exam(self):
        from stage import box as B
        with mock.patch.dict(os.environ, {"JH_EXAM": str(self.EX / "lineage-4.json")}):
            self.assertEqual(B.library_key()["lang"], "rust")
            self.assertIsNotNone(B.gpu_train_key())
        with mock.patch.dict(os.environ, {"JH_EXAM": str(self.EX / "lineage-3.json")}):
            self.assertIsNone(B.library_key())

    def test_lineage_sh_exports_the_exam_lab(self):
        sh = (Path(__file__).resolve().parents[2] / "scripts" / "lineage.sh").read_text()
        self.assertIn('--setenv=JH_LAB_COMMIT="$LAB_COMMIT"', sh)
