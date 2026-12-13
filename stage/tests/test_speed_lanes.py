"""D63 speed levers in the lane runner (lineage 4+): JH_REHEARSAL_FIRST, JH_TAIL_PACK, JH_TAIL_DUP. Fake fleet + fake box
ops (stage/tests/test_lanes.py); no network, no ssh. Each lever is off without its env flag (lineages 1-3)."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import lanes
from stage.tests.test_lanes import FakeFleet, FakeOps, box, result, spec

FLAGS = ("JH_REHEARSAL_FIRST", "JH_TAIL_PACK", "JH_TAIL_DUP", "JH_TIMING_EVENTS")


class SpeedLanes(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-speed-"))
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet"),
                                                "JH_STAGE_DIR": str(self.tmp / "stage")})
        self.env.start()
        for f in FLAGS:
            os.environ.pop(f, None)
        self.t = [1_800_000_000.0]
        self.old_cpl = lanes.CELLS_PER_LANE

    def tearDown(self):
        lanes.CELLS_PER_LANE = self.old_cpl
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def clock(self):
        return self.t[0]

    def tick(self, _s):
        self.t[0] += 30

    def job(self, cells, jid="run4-c1-dev-off-abc", phase="dev-off", split="dev", l2=False, **kw):
        return {"id": jid, "run_dir": str(self.tmp / "run"), "phase": phase, "l2_on": l2, "cells": cells,
                "out_dir": str(self.tmp / "out" / jid), "events_path": str(self.tmp / "run" / "events.jsonl"),
                "candidate": "c1", "split": split, "max_attempts": 2, "lab_commit": "cb81121", **kw}

    def jr(self, job, fleet, ops):
        return lanes.JobRun(job, fleet=fleet, ops=ops, sleep=self.tick, now=self.clock)

    def events(self, kind=None):
        p = self.tmp / "run" / "events.jsonl"
        ev = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
        return [e for e in ev if kind is None or e["event"] == kind]

    # ------------------------------------------------------------------ off by default
    def test_all_levers_off_without_flags(self):
        """No flag: no waiting file, no duplicate, two cells per lane to the end (the lineage 1-3 dispatch)."""
        lanes.CELLS_PER_LANE = 2
        fleet, ops = FakeFleet([box(1, 1), box(2, 1)]), FakeOps(self.clock)
        rows = self.jr(self.job([spec("nominal", 960000 + i) for i in range(4)]), fleet, ops).run()
        self.assertTrue(all(r["valid"] for r in rows))
        self.assertEqual([len(k) for _, _, k, _ in ops.launched], [2, 2])
        self.assertFalse(lanes.waiting_path().exists())
        self.assertEqual(self.events("tail-dup"), [])
        reh = self.jr(self.job([spec("nominal", 940100)], jid="run4-c1-rehearse-x", phase="rehearse", split="train"),
                      FakeFleet([box(3, 0)]), FakeOps(self.clock))
        reh.resume()
        reh.dispatch({"i-3": box(3, 0)})
        self.assertFalse(lanes.waiting_path().exists())

    # ------------------------------------------------------------------ JH_TAIL_PACK
    def test_tail_pack_one_cell_per_lane_for_the_last_fifth(self):
        lanes.CELLS_PER_LANE = 2
        os.environ["JH_TAIL_PACK"] = "1"
        cells = [spec("nominal", 960000 + i) for i in range(10)]
        jr = self.jr(self.job(cells), FakeFleet([box(1, 2)]), FakeOps(self.clock))
        jr.resume()
        boxes = {"i-1": box(1, 2)}
        jr.dispatch(boxes)
        self.assertEqual([len(ln["cells"]) for ln in jr.lanes.values()], [2, 2])     # 6 left > 20 % of 10
        for k in [k for ln in jr.lanes.values() for k in ln["cells"]]:              # those four finish
            jr.cells[k]["status"] = "done"
        jr.lanes.clear()
        lanes.Ledger().release(f"{jr.slug}-001")
        lanes.Ledger().release(f"{jr.slug}-002")
        jr.dispatch(boxes)                                                        # 6 left: still two per lane
        self.assertEqual(sorted(len(ln["cells"]) for ln in jr.lanes.values()), [2, 2])
        for k in [k for ln in jr.lanes.values() for k in ln["cells"]]:
            jr.cells[k]["status"] = "done"
        for name in list(jr.lanes):
            lanes.Ledger().release(name)
        jr.lanes.clear()
        jr.dispatch(boxes)                                                        # 2 left = 20 %: one per lane
        self.assertEqual([len(ln["cells"]) for ln in jr.lanes.values()], [1, 1])

    def test_tail_pack_whole_job_valid(self):
        lanes.CELLS_PER_LANE = 2
        os.environ["JH_TAIL_PACK"] = "1"
        fleet, ops = FakeFleet([box(1, 2)]), FakeOps(self.clock)
        cells = [spec("nominal", 960000 + i) for i in range(5)]
        rows = self.jr(self.job(cells), fleet, ops).run()
        self.assertEqual([r["seed"] for r in rows], [c["seed"] for c in cells])
        self.assertTrue(all(r["valid"] for r in rows))
        self.assertEqual(lanes.Ledger().snapshot()[0]["lanes"], {})

    # ------------------------------------------------------------------ JH_REHEARSAL_FIRST
    def test_rehearsal_marks_itself_waiting_and_clears(self):
        os.environ["JH_REHEARSAL_FIRST"] = "1"
        lanes.CELLS_PER_LANE = 1
        full = box(1, 1)
        led = lanes.Ledger()
        led.reserve("someone-else", "jh-x-001", "i-1", False, 1, ["z"])
        reh = self.jr(self.job([spec("nominal", 940100)], jid="run4-c1-rehearse-a", phase="rehearse", split="train"),
                      FakeFleet([full]), FakeOps(self.clock))
        reh.resume()
        reh.dispatch({"i-1": full})
        self.assertEqual(lanes.rehearsals_waiting("isaac", self.clock()), ["run4-c1-rehearse-a"])
        self.assertEqual(lanes.rehearsals_waiting("mujoco", self.clock()), [])
        led.release("jh-x-001")
        reh.dispatch({"i-1": full})
        self.assertEqual(len(reh.lanes), 1)
        self.assertEqual(lanes.rehearsals_waiting("isaac", self.clock()), [])

    def test_scored_arm_yields_freed_lanes_at_most_90_s(self):
        os.environ["JH_REHEARSAL_FIRST"] = "1"
        lanes.CELLS_PER_LANE = 1
        b = box(1, 1)
        ops = FakeOps(self.clock)
        dev = self.jr(self.job([spec("nominal", 960000)]), FakeFleet([b]), ops)
        dev.resume()

        def mark():
            with lanes.locked_json(lanes.waiting_path(), {"jobs": {}}) as w:
                w["jobs"]["run4-c2-rehearse-b"] = {"ts": self.clock(), "cells": 3, "backend": "isaac"}
        mark()
        dev.dispatch({"i-1": b})
        self.assertEqual(ops.launched, [])                     # a night is waiting: the freed lane is left to it
        self.t[0] += 60
        mark()
        dev.dispatch({"i-1": b})
        self.assertEqual(ops.launched, [])
        self.t[0] += 31                                        # 91 s: the rehearsal evidently cannot use it
        mark()
        dev.dispatch({"i-1": b})
        self.assertEqual(len(ops.launched), 1)

    def test_scored_arm_ignores_stale_or_other_backend_marks(self):
        os.environ["JH_REHEARSAL_FIRST"] = "1"
        b = box(1, 1)
        with lanes.locked_json(lanes.waiting_path(), {"jobs": {}}) as w:
            w["jobs"]["old"] = {"ts": self.clock() - 600, "cells": 3, "backend": "isaac"}
            w["jobs"]["mj"] = {"ts": self.clock(), "cells": 3, "backend": "mujoco"}
        ops = FakeOps(self.clock)
        dev = self.jr(self.job([spec("nominal", 960000)]), FakeFleet([b]), ops)
        dev.resume()
        dev.dispatch({"i-1": b})
        self.assertEqual(len(ops.launched), 1)

    def test_day_and_rehearsal_never_yield(self):
        os.environ["JH_REHEARSAL_FIRST"] = "1"
        b = box(1, 2)
        with lanes.locked_json(lanes.waiting_path(), {"jobs": {}}) as w:
            w["jobs"]["run4-c2-rehearse-b"] = {"ts": self.clock(), "cells": 3, "backend": "isaac"}
        for jid, phase, split in (("d", "day", "train"), ("r", "rehearse", "train")):
            ops = FakeOps(self.clock)
            jr = self.jr(self.job([spec("nominal", 940100)], jid=jid, phase=phase, split=split), FakeFleet([b]), ops)
            jr.resume()
            jr.dispatch({"i-1": b})
            self.assertEqual(len(ops.launched), 1, phase)

    # ------------------------------------------------------------------ JH_TAIL_DUP
    def _one_cell_on_two_boxes(self, **kw):
        os.environ["JH_TAIL_DUP"] = "1"
        os.environ["JH_TIMING_EVENTS"] = "1"
        lanes.CELLS_PER_LANE = 1
        fleet, ops = FakeFleet([box(1, 1), box(2, 1)]), FakeOps(self.clock)
        c = spec("nominal", 960000)
        jr = self.jr(self.job([c], **kw), fleet, ops)
        jr.resume()
        boxes = {x["id"]: x for x in fleet.boxes()}
        jr.dispatch(boxes)
        jr.poll(boxes)                                          # the original starts on i-1
        jr.tail_dups(boxes)
        return jr, fleet, ops, c["cell_key"]

    def test_duplicate_dropped_when_the_original_finishes(self):
        jr, fleet, ops, k = self._one_cell_on_two_boxes()
        self.assertEqual(len(jr.dups), 1)
        dup = next(iter(jr.dups.values()))
        self.assertEqual((dup["box"], jr.lanes[jr.cells[k]["lane"]]["box"]), ("i-2", "i-1"))    # another box
        led = lanes.Ledger().snapshot()[0]["lanes"]
        self.assertTrue(led[dup["name"]]["dup"])
        rows = jr.run()
        self.assertTrue(rows[0]["valid"])
        self.assertEqual(rows[0]["attempts"], 1)
        self.assertEqual(ops.attempt[k], 1)                    # one pull: the duplicate's result was never read
        self.assertIn(dup["name"], ops.stopped)
        self.assertEqual(lanes.Ledger().snapshot()[0]["lanes"], {})
        self.assertEqual([e["state"] for e in self.events("tail-dup")], ["launched", "dropped"])
        started = self.events("shift-started")
        self.assertEqual([e["box"] for e in started], ["i-1"])  # the console never sees the duplicate

    def test_duplicate_adopted_only_when_the_original_lane_is_lost(self):
        jr, fleet, ops, k = self._one_cell_on_two_boxes()
        dup = next(iter(jr.dups.values()))["name"]
        fleet.drop("i-1")                                       # spot interruption of the original's box
        rows = jr.run()
        self.assertTrue(rows[0]["valid"])
        self.assertEqual((jr.cells[k]["lost"], rows[0]["attempts"]), (1, 1))   # as today: lost is not an attempt
        self.assertEqual(rows[0]["box_id"], "i-2")
        self.assertEqual(len(ops.launched), 2)                 # the original + its duplicate; no relaunch
        self.assertEqual([e["state"] for e in self.events("tail-dup")], ["launched", "adopted"])
        ev = [(e["event"], e.get("valid"), e.get("lane")) for e in self.events() if e["event"].startswith("shift-")]
        self.assertEqual([x[:2] for x in ev], [("shift-started", None), ("shift-scored", False), ("shift-started", None),
                                               ("shift-scored", True)])
        self.assertEqual(ev[2][2], dup)
        self.assertEqual(lanes.Ledger().snapshot()[0]["lanes"], {})

    def test_finished_duplicate_frees_its_slot_and_is_still_adoptable(self):
        jr, fleet, ops, k = self._one_cell_on_two_boxes()
        dup = next(iter(jr.dups))
        boxes = {x["id"]: x for x in fleet.boxes()}
        jr.tail_dups(boxes)                                     # the duplicate starts ...
        jr.tail_dups(boxes)                                     # ... and finishes: its slot is freed, its dir kept
        self.assertTrue(jr.dups[dup].get("exited"))
        self.assertNotIn(dup, lanes.Ledger().snapshot()[0]["lanes"])
        self.assertEqual(ops.attempt.get(k), None)              # nothing pulled
        fleet.drop("i-1")
        rows = jr.run()
        self.assertTrue(rows[0]["valid"])
        self.assertEqual(rows[0]["box_id"], "i-2")
        self.assertEqual(ops.attempt[k], 1)
        self.assertEqual(lanes.Ledger().snapshot()[0]["lanes"], {})

    def test_duplicate_not_used_for_an_invalid_original(self):
        """The original ends invalid (not lost): today's retry rule runs; the duplicate is dropped, never read."""
        os.environ["JH_TAIL_DUP"] = "1"
        lanes.CELLS_PER_LANE = 1
        c = spec("nominal", 960000)
        fleet = FakeFleet([box(1, 1), box(2, 1)])
        ops = FakeOps(self.clock, results={c["cell_key"]: [result(valid=False, why="infra"), result()]})
        jr = self.jr(self.job([c]), fleet, ops)
        jr.resume()
        boxes = {x["id"]: x for x in fleet.boxes()}
        jr.dispatch(boxes)
        jr.poll(boxes)
        jr.tail_dups(boxes)
        dup = next(iter(jr.dups))
        rows = jr.run()
        self.assertTrue(rows[0]["valid"])
        self.assertEqual(rows[0]["attempts"], 2)
        self.assertIn(dup, ops.stopped)
        self.assertEqual(ops.attempt[c["cell_key"]], 2)        # the two real attempts; no third pull

    def test_no_duplicates_for_l2_on_rehearsal_or_mid_job(self):
        for kw in ({"l2": True}, {"phase": "rehearse", "split": "train", "jid": "r"}):
            os.environ["JH_TAIL_DUP"] = "1"
            lanes.CELLS_PER_LANE = 1
            fleet, ops = FakeFleet([box(1, 1), box(2, 1)]), FakeOps(self.clock)
            jr = self.jr(self.job([spec("nominal", 960000)], **kw), fleet, ops)
            jr.resume()
            boxes = {x["id"]: x for x in fleet.boxes()}
            jr.dispatch(boxes)
            jr.tail_dups(boxes)
            self.assertEqual(jr.dups, {}, kw)
            jr.close_lanes()
        fleet, ops = FakeFleet([box(1, 1), box(2, 4)]), FakeOps(self.clock)
        jr = self.jr(self.job([spec("nominal", 960000 + i) for i in range(12)], jid="mid"), fleet, ops)
        jr.resume()
        jr.cells[jr.order[0]]["status"] = "todo"
        boxes = {x["id"]: x for x in fleet.boxes()}
        jr.dispatch(boxes)                                      # 5 running, 7 still queued: not a tail
        jr.tail_dups(boxes)
        self.assertEqual(jr.dups, {})

    def test_no_duplicate_while_a_rehearsal_waits(self):
        os.environ["JH_TAIL_DUP"] = "1"
        with lanes.locked_json(lanes.waiting_path(), {"jobs": {}}) as w:
            w["jobs"]["run4-c2-rehearse-b"] = {"ts": self.clock(), "cells": 3, "backend": "isaac"}
        lanes.CELLS_PER_LANE = 1
        fleet, ops = FakeFleet([box(1, 1), box(2, 1)]), FakeOps(self.clock)
        jr = self.jr(self.job([spec("nominal", 960000)]), fleet, ops)
        jr.resume()
        boxes = {x["id"]: x for x in fleet.boxes()}
        jr.dispatch(boxes)
        jr.tail_dups(boxes)
        self.assertEqual(jr.dups, {})

    def test_restarted_runner_keeps_a_duplicate_a_duplicate(self):
        jr, fleet, ops, k = self._one_cell_on_two_boxes()
        dup = next(iter(jr.dups))
        jr.save()                                               # ... the runner dies here
        jr2 = self.jr(self.job([spec("nominal", 960000)]), fleet, ops)
        rows = jr2.run()
        self.assertTrue(rows[0]["valid"])
        self.assertEqual(ops.attempt[k], 1)
        self.assertIn(dup, ops.stopped)
        self.assertEqual(rows[0]["box_id"], "i-1")


if __name__ == "__main__":
    unittest.main()
