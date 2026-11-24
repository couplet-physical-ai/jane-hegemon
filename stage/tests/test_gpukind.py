"""D122 addendum item 8 (exam gpu_kinds, lineage 11+; worker era2-l11-gate): the fixed cell -> GPU kind map, routing by
kind in the lanes scheduler (a cell runs only on its kind, waits otherwise), the refused row on the wrong model, and the
night's rehearsal kind. Without the key nothing routes (today's behaviour)."""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import gpukind as GK
from stage import lanes
from stage.tests.test_lanes import FakeFleet, FakeOps, box, spec

M45, M60 = "NVIDIA RTX PRO 4500 Blackwell Server Edition", "NVIDIA RTX PRO 6000 Blackwell Server Edition"
KEY = {"kinds": {"4500": {"types": ["g7.8xlarge"], "model": M45}, "6000": {"types": ["g7e.4xlarge"], "model": M60}},
       "default": "4500", "share": {"6000": 0.3}, "salt": "lineage-11", "rehearsal": {"6000": [3, 8]}}
EX = {"gpu_kinds": KEY}


class Map(unittest.TestCase):
    def test_absent_key_is_none_everywhere(self):
        self.assertIsNone(GK.spec_of({}))
        self.assertIsNone(GK.kind_of_cell({}, "P4a/nominal/reg", 1, 0, False))
        self.assertIsNone(GK.kind_of_type({}, "g7.8xlarge"))
        self.assertIsNone(GK.rehearsal_kind({}, 3))

    def test_malformed_refused(self):
        for bad in ({**KEY, "default": "x"}, {**KEY, "share": {"6000": 1.5}}, {**KEY, "salt": ""},
                    {**KEY, "kinds": {"4500": KEY["kinds"]["4500"]}}, {**KEY, "rehearsal": {"6000": [3, 3]}},
                    {**KEY, "kinds": {**KEY["kinds"], "x": {"types": ["g7.8xlarge"], "model": "m"}}}):
            with self.assertRaises(ValueError):
                GK.spec_of({"gpu_kinds": bad})

    def test_map_is_fixed_and_keyed_on_the_cell_only(self):
        k = [GK.kind_of_cell(EX, f"T9{i:02d}/c/p", 960000 + i, i % 4, i % 2 == 0) for i in range(4000)]
        self.assertEqual(k, [GK.kind_of_cell(EX, f"T9{i:02d}/c/p", 960000 + i, i % 4, i % 2 == 0) for i in range(4000)])
        share = k.count("6000") / len(k)
        self.assertAlmostEqual(share, 0.3, delta=0.03)
        # help on/off and the repetition are part of the key; another salt is another map
        diff_on = sum(GK.kind_of_cell(EX, f"S{i}", i, 0, False) != GK.kind_of_cell(EX, f"S{i}", i, 0, True) for i in range(2000))
        self.assertGreater(diff_on, 600)
        other = {"gpu_kinds": {**KEY, "salt": "x"}}
        self.assertGreater(sum(GK.kind_of_cell(EX, f"S{i}", i, 0, False) != GK.kind_of_cell(other, f"S{i}", i, 0, False)
                               for i in range(2000)), 600)
        self.assertEqual(GK.kind_of_cell({"gpu_kinds": {**KEY, "share": {}}}, "S", 1, 0, False), "4500")

    def test_types_models_rehearsal(self):
        self.assertEqual(GK.kind_of_type(EX, "g7e.4xlarge"), "6000")
        self.assertIsNone(GK.kind_of_type(EX, "g6e.4xlarge"))
        self.assertEqual([GK.rehearsal_kind(EX, k) for k in range(10)], ["4500"] * 3 + ["6000"] + ["4500"] * 4 + ["6000", "4500"])
        self.assertTrue(GK.gpu_matches(EX, "6000", M60))
        self.assertTrue(GK.gpu_matches(EX, "6000", " nvidia rtx pro 6000 blackwell server edition "))
        self.assertTrue(GK.gpu_matches(EX, "6000", "g7e.4xlarge"))
        self.assertFalse(GK.gpu_matches(EX, "4500", M60))


class Routing(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-gpukind-"))
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet"), "JH_STAGE_DIR": str(self.tmp / "stage")})
        self.env.start()
        self.t = [1_800_000_000.0]

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, exam_json, cells, boxes, gpu_of=None, **kw):
        job = {"id": "run1-c1-dev-off-abc", "run_dir": str(self.tmp / "run"), "phase": "dev-off", "l2_on": False, "cells": cells,
               "out_dir": str(self.tmp / "out"), "events_path": str(self.tmp / "run" / "events.jsonl"), "candidate": "c1",
               "split": "dev", "max_attempts": 2, "lab_commit": "cb81121", **kw}
        ops = FakeOps(lambda: self.t[0])
        if gpu_of:
            ops.gpu = gpu_of
        with mock.patch.object(lanes.exam, "exam_json", lambda: exam_json):
            rows = lanes.run_job(job, fleet=FakeFleet(boxes), ops=ops, sleep=lambda s: self.t.__setitem__(0, self.t[0] + 60),
                                 now=lambda: self.t[0])
        return rows, ops

    def boxes(self):
        b45 = {**box(1, 4), "type": "g7.8xlarge"}
        b60 = {**box(2, 4), "type": "g7e.4xlarge"}
        return [b45, b60]

    def test_cells_run_only_on_their_kind(self):
        cells = [spec("nominal", 960000 + i, rep=i % 3) for i in range(24)]
        gpu = {"i-1": M45, "i-2": M60}
        rows, ops = self._run(EX, cells, self.boxes(), gpu_of=lambda b: gpu[b])
        self.assertEqual(len(rows), 24)
        self.assertTrue(all(r["valid"] for r in rows))
        for name, bid, keys, _ in ops.launched:
            for k in keys:
                s = next(c for c in cells if c["cell_key"] == k)
                want = GK.kind_of_cell(EX, s["jh"]["scenario"], s["seed"], s["jh"]["rep"], False)
                self.assertEqual(GK.kind_of_type(EX, "g7.8xlarge" if bid == "i-1" else "g7e.4xlarge"), want, k)
        self.assertEqual({r["gpu"] for r in rows}, {M45, M60})

    def test_without_the_key_any_box(self):
        cells = [spec("nominal", 960000 + i) for i in range(12)]
        rows, ops = self._run({}, cells, self.boxes())
        self.assertEqual(len(rows), 12)
        self.assertTrue(all(r["valid"] for r in rows))

    def test_forced_kind_for_a_rehearsal_job_and_a_wrong_model_is_refused(self):
        cells = [spec("nominal", 960000 + i) for i in range(6)]
        gpu = {"i-1": M45, "i-2": M45}   # the 6000 box reports a 4500: every row it scores is refused
        rows, ops = self._run(EX, cells, self.boxes(), gpu_of=lambda b: gpu[b], gpu_kind="6000", phase="rehearse", split="train")
        self.assertEqual({bid for _, bid, _, _ in ops.launched}, {"i-2"})
        self.assertTrue(all(not r["valid"] and str(r["invalid_reason"]).startswith("gpu kind: ran on") for r in rows))

    def test_a_cell_waits_when_its_kind_has_no_box(self):
        cells = [spec("nominal", 960000 + i) for i in range(40)]
        only45 = [{**box(1, 4), "type": "g7.8xlarge"}]
        rows, ops = self._run(EX, cells, only45, gpu_of=lambda b: M45, timeout_s=20000)
        kind = {c["cell_key"]: GK.kind_of_cell(EX, c["jh"]["scenario"], c["seed"], 0, False) for c in cells}
        self.assertTrue(0 < sum(v == "6000" for v in kind.values()) < 40)
        launched = {k for _, _, keys, _ in ops.launched for k in keys}
        self.assertFalse(any(kind[k] == "6000" for k in launched))   # never moved to the other kind
        by = {r["cell_key"]: r for r in rows}
        self.assertTrue(all(by[k]["valid"] for k in kind if kind[k] == "4500"))
        self.assertTrue(all(not by[k]["valid"] for k in kind if kind[k] == "6000" and k in by))

if __name__ == "__main__":
    unittest.main()
