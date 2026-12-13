"""stage/laneweight.py + its use in stage/lanes.py: Era-2 particle lanes take 2 slots, at most 3 per box, warm the
shader cache first; an Era-1 exam (lineage 8) packs, reserves and scripts lanes exactly as before."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import exam as E
from stage import lanes
from stage import laneweight as LW
from stage.tests.test_lanes import FakeFleet, FakeOps, box, spec

ERA2 = {"era": 2, "families": [0, 2], "first_time": {"tasks": {"T901": {"family": 2}}}, "lab_commit": "abc1234"}
ERA1 = {"lab_commit": "cce64b7", "nights": 2}


def pspec(seed: int) -> dict:
    s = spec("nominal", seed)
    sid = "T901/nominal/reg"
    s["floor"]["scenario"] = sid
    s["jh"]["scenario"] = sid
    s["cell_key"] = f"T901-nominal-reg-s{seed}"
    return s


class LaneWeightTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-lw-"))
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet"), "JH_STAGE_DIR": str(self.tmp / "stage")})
        self.env.start()
        self.t = [1_800_000_000.0]
        self.cpl = lanes.CELLS_PER_LANE
        lanes.CELLS_PER_LANE = 1

    def tearDown(self):
        lanes.CELLS_PER_LANE = self.cpl
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def job(self, cells):
        return {"id": "run1-c1-dev-off-abc", "run_dir": str(self.tmp / "run"), "phase": "dev-off", "l2_on": False,
                "cells": cells, "out_dir": str(self.tmp / "out"), "events_path": str(self.tmp / "run" / "ev.jsonl"),
                "candidate": "c1", "split": "dev", "max_attempts": 2, "lab_commit": "abc1234"}

    def _dispatch(self, ex, cells, fit=6):
        ops = FakeOps(lambda: self.t[0])
        scripts = []
        orig = ops.launch

        def launch(b, lane):
            scripts.append(lanes.launch_script(lane))
            return orig(b, lane)

        ops.launch = launch
        with mock.patch.object(E, "exam_json", return_value=ex):
            jr = lanes.JobRun(self.job(cells), fleet=FakeFleet([box(1, fit)]), ops=ops, now=lambda: self.t[0])
            jr.dispatch({"i-1": box(1, fit)})
        led = json.loads((self.tmp / "fleet" / "stage-lanes.json").read_text())
        return ops, led, scripts

    def test_weights_keyed_on_era2(self):
        self.assertEqual(LW.weights(ERA1), {})
        self.assertIsNone(LW.particle_cap(ERA1))
        self.assertEqual(LW.cell_weight(pspec(1), ERA1), 1)
        self.assertEqual(LW.weights(ERA2), {2: 2, 4: 2})
        self.assertEqual(LW.particle_cap(ERA2), 3)
        self.assertEqual(LW.cell_weight(pspec(1), ERA2), 2)
        self.assertEqual(LW.cell_weight(spec("nominal", 1), ERA2), 1)       # P4a: family 0
        self.assertEqual(LW.weights({**ERA2, "era2": {"lane_weight": {"2": 3}}}), {2: 3})

    def test_era1_unchanged(self):
        ops, led, scripts = self._dispatch(ERA1, [spec("nominal", 940000 + i) for i in range(8)] + [pspec(1)])
        self.assertEqual(len(ops.launched), 6)                               # 6 slots, 6 lanes, weight 1 each
        self.assertTrue(all("w" not in e for e in led["lanes"].values()))
        self.assertTrue(all("particle_warm" not in s for s in scripts))

    def test_particle_lanes_take_two_slots_cap_three(self):
        ops, led, scripts = self._dispatch(ERA2, [pspec(i) for i in range(5)], fit=8)
        self.assertEqual(len(ops.launched), 3)                               # cap 3 (8 slots would fit 4)
        self.assertEqual(sorted(e.get("w") for e in led["lanes"].values()), [2, 2, 2])
        self.assertTrue(all("particle_warm.py" in s and "particles-abc1234.ok" in s for s in scripts))

    def test_mixed_fill(self):
        ops, led, _ = self._dispatch(ERA2, [pspec(i) for i in range(2)] + [spec("nominal", 940000 + i) for i in range(5)])
        ws = sorted(e.get("w", 1) for e in led["lanes"].values())
        self.assertLessEqual(sum(ws), 6)
        self.assertEqual(sum(ws), 6)                                         # 2 particle (4 slots) + 2 pick (2 slots)
        self.assertEqual(ws, [1, 1, 2, 2])

    def test_reserve(self):
        led = lanes.Ledger(self.tmp / "l.json", self.tmp / "l2.json")
        self.assertIsNotNone(led.reserve("j", "a", "b1", False, 4, ["x"], weight=2, particle_cap=3))
        self.assertIsNotNone(led.reserve("j", "b", "b1", False, 4, ["y"], weight=2, particle_cap=3))
        self.assertIsNone(led.reserve("j", "c", "b1", False, 4, ["z"]))      # 4 of 4 slots held
        led2 = lanes.Ledger(self.tmp / "m.json", self.tmp / "m2.json")
        for i in range(4):
            self.assertIsNotNone(led2.reserve("j", f"n{i}", "b1", False, 4, [str(i)]))
        self.assertIsNone(led2.reserve("j", "n4", "b1", False, 4, ["4"]))    # weight 1: the old count


if __name__ == "__main__":
    unittest.main()
