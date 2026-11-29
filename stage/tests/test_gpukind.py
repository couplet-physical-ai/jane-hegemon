"""D122 addendum item 8 (exam gpu_kinds, lineage 11+; workers era2-l11-gate, era2-l11-gate-fix): the fixed cell -> GPU kind
map, routing by kind in the lanes scheduler (a cell runs only on its kind, waits otherwise, and ends invalid "gpu kind
unavailable" after gpu_kinds.max_wait_min with no lane of its kind), the refused row and the refused box on the wrong
model, the conformance row, and the night's rehearsal kind. Without the key nothing routes (today's behaviour).

era2-l11-gate-fix (review item 9): the scheduler reads the map from the JOB (stage/round.py exam_job_keys puts it there
from the lineage exam, JH_EXAM), never stage/exam.py's pack/exam.json. No test here mocks that read: the end-to-end test
builds the job through stage/round.py run_cells in a process whose JH_EXAM is an exam with the key. The GPU model
strings are the real nvidia-smi names in lineage 9's rows (runs/lineage-9/rounds/*/arms/*.json `gpu`: 1963 / 289 rows
in g1-1d1419c80b86abb7)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import gpukind as GK
from stage import l11keys as LK
from stage import lanes
from stage import laneweight as LW
from stage.tests.test_lanes import FakeFleet, FakeOps, box, spec

REPO = Path(__file__).resolve().parents[2]
M45, M60 = "NVIDIA RTX PRO 4500 Blackwell Server Edition", "NVIDIA RTX PRO 6000 Blackwell Server Edition"
KEY = {"kinds": {"4500": {"types": ["g7.8xlarge"], "model": M45}, "6000": {"types": ["g7e.4xlarge"], "model": M60}},
       "default": "4500", "share": {"6000": 0.3}, "salt": "lineage-11", "rehearsal": {"6000": [3, 8]}}
EX = {"gpu_kinds": KEY}
L11 = {**KEY, "share": {"6000": 0.12}, "rehearsal": {}, "max_wait_min": 30}


class Map(unittest.TestCase):
    def test_absent_key_is_none_everywhere(self):
        self.assertIsNone(GK.spec_of({}))
        self.assertIsNone(GK.kind_of_cell({}, "P4a/nominal/reg", 1, 0, False))
        self.assertIsNone(GK.kind_of_type({}, "g7.8xlarge"))
        self.assertIsNone(GK.rehearsal_kind({}, 3))
        self.assertIsNone(GK.max_wait_s({}))
        self.assertIsNone(GK.void_after_s({}))
        self.assertEqual(GK.job_keys({}), {})
        self.assertIsNone(GK.of_job({"id": "x"}))
        self.assertEqual(GK.box_kind({}, "g7.8xlarge", M60), (None, None))

    def test_malformed_refused(self):
        for bad in ({**KEY, "default": "x"}, {**KEY, "share": {"6000": 1.5}}, {**KEY, "salt": ""},
                    {**KEY, "kinds": {"4500": KEY["kinds"]["4500"]}}, {**KEY, "rehearsal": {"6000": [3, 3]}},
                    {**KEY, "kinds": {**KEY["kinds"], "x": {"types": ["g7.8xlarge"], "model": "m"}}},
                    {**KEY, "max_wait_min": 0}, {**KEY, "max_wait_min": "2h"}, {**KEY, "void_after_min": 0},
                    {**KEY, "void_after_min": 120}, {**KEY, "max_wait_min": 200, "void_after_min": 150}):
            with self.assertRaises(ValueError):
                GK.spec_of({"gpu_kinds": bad})

    def test_rehearsal_map_refused_when_arms_differ_in_nights(self):
        """Ruling (Hegemon, Nov 24): lineage 11 rehearses on the default kind only; {"6000": [9]} with a 10-night
        candidate and a 2-night null cannot give every arm the same number of nights per kind (addendum item 4)."""
        counts = {"candidate": 10, "champion_g0": 10, "null": 2}
        with self.assertRaises(ValueError):
            GK.spec_of({"gpu_kinds": {**KEY, "rehearsal": {"6000": [9]}}, "night_counts": counts})
        ok = {"gpu_kinds": {**KEY, "rehearsal": {}}, "night_counts": counts}
        self.assertEqual({GK.rehearsal_kind(ok, k) for k in range(10)}, {"4500"})
        GK.spec_of({"gpu_kinds": KEY, "night_counts": {"candidate": 10, "champion_g0": 10, "null": 10}})   # equal: allowed

    def test_map_is_fixed_and_keyed_on_the_cell_only(self):
        k = [GK.kind_of_cell(EX, f"T9{i:02d}/c/p", 960000 + i, i % 4, i % 2 == 0) for i in range(4000)]
        self.assertEqual(k, [GK.kind_of_cell(EX, f"T9{i:02d}/c/p", 960000 + i, i % 4, i % 2 == 0) for i in range(4000)])
        share = k.count("6000") / len(k)
        self.assertAlmostEqual(share, 0.3, delta=0.03)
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
        self.assertEqual(GK.max_wait_s(EX), 60.0 * GK.DEFAULT_MAX_WAIT_MIN)
        self.assertEqual(GK.max_wait_s({"gpu_kinds": L11}), 1800.0)
        self.assertEqual(GK.void_after_s(EX), 60.0 * 720)
        self.assertEqual(GK.void_after_s({"gpu_kinds": {**L11, "void_after_min": 600}}), 36000.0)


class BoxModel(unittest.TestCase):
    """A box whose GPU model string is not the kind its type (and so its lanes) claims is refused, in the scheduler and
    in the conformance row; the real nvidia-smi strings."""

    def test_box_kind(self):
        self.assertEqual(GK.box_kind(EX, "g7.8xlarge", M45), ("4500", None))
        self.assertEqual(GK.box_kind(EX, "g7e.4xlarge", M60), ("6000", None))
        self.assertEqual(GK.box_kind(EX, "g7.8xlarge", "g7.8xlarge"), ("4500", None))   # no model recorded: its type
        self.assertEqual(GK.box_kind(EX, "g7.8xlarge", None), ("4500", None))
        k, why = GK.box_kind(EX, "g7.8xlarge", M60)
        self.assertIsNone(k)
        self.assertIn("6000", why)
        self.assertEqual(GK.box_kind(EX, "g6e.4xlarge", M45), (None, None))

    def test_conformance_row(self):
        self.assertTrue(GK.box_row(EX, "jh-1", "g7.8xlarge", M45)["ok"])
        self.assertTrue(GK.box_row(EX, "jh-2", "g7e.4xlarge", M60 + "\n")["ok"])
        self.assertIs(GK.box_row(EX, "jh-3", "g7.8xlarge", M60)["ok"], False)
        self.assertIs(GK.box_row(EX, "jh-4", "g7e.4xlarge", M45)["ok"], False)
        self.assertIs(GK.box_row(EX, "jh-5", "g7.8xlarge", "")["ok"], False)     # unreadable: refused (fail closed)
        self.assertIsNone(GK.box_row(EX, "jh-6", "g6e.4xlarge", M45)["ok"])      # a type of no kind: a warning

    def test_conformance_rows_from_a_box_probe(self):
        from stage import box as B
        out = {"10.0.0.1": (0, M45 + "\n", ""), "10.0.0.2": (0, M45 + "\n", "")}
        with mock.patch.object(B, "bash", lambda bx, script, t: out[bx.ip]):
            rows = GK.box_rows([{**box(1, 4), "type": "g7.8xlarge"}, {**box(2, 4), "type": "g7e.4xlarge"}], EX)
        self.assertEqual([r["ok"] for r in rows], [True, False])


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
        """The job carries the exam's keys exactly as stage/round.py exam_job_keys puts them (GK.job_keys)."""
        job = {"id": "run1-c1-dev-off-abc", "run_dir": str(self.tmp / "run"), "phase": "dev-off", "l2_on": False, "cells": cells,
               "out_dir": str(self.tmp / "out"), "events_path": str(self.tmp / "run" / "events.jsonl"), "candidate": "c1",
               "split": "dev", "max_attempts": 2, "lab_commit": "cb81121", **GK.job_keys(exam_json), **kw}
        ops = FakeOps(lambda: self.t[0])
        if gpu_of:
            ops.gpu = gpu_of
        rows = lanes.run_job(job, fleet=FakeFleet(boxes), ops=ops, sleep=lambda s: self.t.__setitem__(0, self.t[0] + 60),
                             now=lambda: self.t[0])
        return rows, ops

    def boxes(self):
        return [{**box(1, 4), "type": "g7.8xlarge"}, {**box(2, 4), "type": "g7e.4xlarge"}]

    def test_cells_run_only_on_their_kind(self):
        cells = [spec("nominal", 960000 + i, rep=i % 3) for i in range(24)]
        gpu = {"i-1": M45, "i-2": M60}
        rows, ops = self._run(EX, cells, self.boxes(), gpu_of=lambda b: gpu[b])
        self.assertEqual(len(rows), 24)
        self.assertTrue(all(r["valid"] for r in rows))
        for _name, bid, keys, _ in ops.launched:
            for k in keys:
                s = next(c for c in cells if c["cell_key"] == k)
                want = GK.kind_of_cell(EX, s["jh"]["scenario"], s["seed"], s["jh"]["rep"], False)
                self.assertEqual(GK.kind_of_type(EX, "g7.8xlarge" if bid == "i-1" else "g7e.4xlarge"), want, k)
        self.assertEqual({r["gpu"] for r in rows}, {M45, M60})

    def test_rehearsal_kind_substitution_runs_6000_cells_on_4500_boxes(self):
        """jh-l12-rehearse (Nov 29): no 6000 box could be started for the lineage-12 rehearsal; JH_REHEARSE_KIND_SUB
        "6000:4500" (refused outside a rehearsal) runs the 6000 cells on the 4500 box; without it they wait."""
        cells = [spec("nominal", 960000 + i, rep=i % 3) for i in range(24)]
        only45 = [{**box(1, 4), "type": "g7.8xlarge"}]
        out = self.tmp / "rh"
        out.mkdir()
        (out / "REHEARSAL.json").write_text("{}")
        with mock.patch.dict(os.environ, {"JH_REHEARSE_OUT": str(out), "JH_REHEARSE_KIND_SUB": "6000:4500"}):
            rows, ops = self._run(EX, cells, only45, gpu_of=lambda b: M45)
        self.assertEqual(len(rows), 24)
        self.assertTrue(all(r["valid"] for r in rows))
        self.assertEqual({bid for _n, bid, _k, _ in ops.launched}, {"i-1"})
        with mock.patch.dict(os.environ, {"JH_REHEARSE_OUT": "", "JH_REHEARSE_KIND_SUB": "6000:4500"}):
            with self.assertRaises(Exception):   # outside a rehearsal the knob refuses
                lanes.JobRun({"id": "j", "cells": cells, "out_dir": str(self.tmp / "o2"), "split": "dev", "phase": "dev-off",
                              "l2_on": False, **GK.job_keys(EX)}, fleet=FakeFleet([]), ops=FakeOps(lambda: 0.0))

    def test_without_the_key_any_box(self):
        cells = [spec("nominal", 960000 + i) for i in range(12)]
        rows, ops = self._run({}, cells, self.boxes())
        self.assertEqual(len(rows), 12)
        self.assertTrue(all(r["valid"] for r in rows))

    def test_the_map_comes_from_the_job_never_from_pack_exam_json(self):
        """Review item 9: stage/exam.py's exam_json() (pack/exam.json, lineage 1's) is not where the map comes from. Even
        an exam_json() that HAD the key routes nothing for a job without it (a lineage 1-10 job), and a job with it routes
        whatever exam_json() says."""
        cells = [spec("nominal", 960000 + i) for i in range(12)]
        job = {"id": "j", "cells": cells, "out_dir": str(self.tmp / "o"), "split": "dev", "phase": "dev-off", "l2_on": False}
        with mock.patch.object(lanes.exam, "exam_json", lambda: EX):
            self.assertIsNone(lanes.JobRun(dict(job), fleet=FakeFleet([]), ops=FakeOps(lambda: 0.0)).kinds)
        with mock.patch.object(lanes.exam, "exam_json", lambda: {}):
            jr = lanes.JobRun({**job, **GK.job_keys(EX)}, fleet=FakeFleet([]), ops=FakeOps(lambda: 0.0))
        self.assertEqual(set(jr.kinds.values()) <= {"4500", "6000"}, True)
        self.assertEqual(len(jr.kinds), 12)

    def test_forced_kind_for_a_rehearsal_job_and_a_wrong_model_is_refused(self):
        cells = [spec("nominal", 960000 + i) for i in range(6)]
        gpu = {"i-1": M45, "i-2": "g7e.4xlarge"}   # the 6000 box has no recorded model: its rows say its type
        rows, ops = self._run(EX, cells, self.boxes(), gpu_of=lambda b: gpu[b], gpu_kind="6000", phase="rehearse", split="train")
        self.assertEqual({bid for _, bid, _, _ in ops.launched}, {"i-2"})
        self.assertTrue(all(r["valid"] for r in rows))

    def test_a_box_whose_model_is_not_its_kind_takes_no_cell(self):
        """A g7e.4xlarge (kind 6000) whose nvidia-smi name is the 4500's: refused for every cell; its kind then has no
        lane, so its cells end invalid after max_wait_min, never moved to the 4500 box."""
        cells = [spec("nominal", 960000 + i) for i in range(40)]
        gpu = {"i-1": M45, "i-2": M45}
        rows, ops = self._run({"gpu_kinds": {**KEY, "max_wait_min": 30, "void_after_min": 60}}, cells, self.boxes(),
                              gpu_of=lambda b: gpu[b])
        self.assertEqual({bid for _, bid, _, _ in ops.launched}, {"i-1"})
        ex = {"gpu_kinds": KEY}
        kind = {c["cell_key"]: GK.kind_of_cell(ex, c["jh"]["scenario"], c["seed"], 0, False) for c in cells}
        by = {r["cell_key"]: r for r in rows}
        self.assertTrue(all(by[k]["valid"] for k in kind if kind[k] == "4500"))
        bad = [by[k] for k in kind if kind[k] == "6000"]
        self.assertTrue(bad and all(not r["valid"] and r["invalid_reason"].startswith("gpu kind unavailable") for r in bad))
        ev = [json.loads(x) for x in (self.tmp / "run" / "events.jsonl").read_text().splitlines()]
        self.assertTrue(any(e.get("event") == "gpu-kind-box-refused" and e.get("box") == "i-2" for e in ev))

    def test_a_cell_waits_for_its_kind_alerts_then_ends_invalid_only_at_void_after_min(self):
        """Hegemon's wait rule (Nov 24 23:40Z): max_wait_min raises the alert and the cells keep waiting; only
        void_after_min (no box of the kind alive, preparing or launching all along) ends them."""
        cells = [spec("nominal", 960000 + i) for i in range(40)]
        only45 = [{**box(1, 4), "type": "g7.8xlarge"}]
        t0 = self.t[0]
        rows, ops = self._run({"gpu_kinds": {**KEY, "max_wait_min": 90, "void_after_min": 150}}, cells, only45,
                              gpu_of=lambda b: M45)
        kind = {c["cell_key"]: GK.kind_of_cell(EX, c["jh"]["scenario"], c["seed"], 0, False) for c in cells}
        self.assertTrue(0 < sum(v == "6000" for v in kind.values()) < 40)
        launched = {k for _, _, keys, _ in ops.launched for k in keys}
        self.assertFalse(any(kind[k] == "6000" for k in launched))   # never moved to the other kind
        by = {r["cell_key"]: r for r in rows}
        self.assertTrue(all(by[k]["valid"] for k in kind if kind[k] == "4500"))
        self.assertTrue(all(not by[k]["valid"] and "void_after_min 150" in by[k]["invalid_reason"] for k in kind if kind[k] == "6000"))
        self.assertGreaterEqual(self.t[0] - t0, 150 * 60)   # it waited void_after_min, not max_wait_min
        ev = [json.loads(x) for x in (self.tmp / "run" / "events.jsonl").read_text().splitlines()]
        al = [e for e in ev if e.get("event") == "gpu-kind-unavailable"]
        self.assertEqual([(e["alert"], e["waiting"]) for e in al], [(True, True), (True, False)])
        self.assertGreaterEqual(al[0]["absent_s"], 90 * 60)
        self.assertLess(al[0]["absent_s"], 150 * 60)
        self.assertFalse((self.tmp / "run" / "GPU-KIND-WAITING").exists())   # gone with the ended cells

    def test_no_wait_limit_while_the_kind_has_a_busy_lane(self):
        """The clock runs only while the kind has NO lane: a 6000 box full of other work is a lane (the cell queues)."""
        cells = [spec("nominal", 960000 + i) for i in range(12)]
        b60 = {**box(2, 4), "type": "g7e.4xlarge", "lanes_ours": 4}   # busy (another job's lanes)
        jr = lanes.JobRun({"id": "j", "cells": cells, "out_dir": str(self.tmp / "o"), "split": "dev", "phase": "dev-off",
                           "l2_on": False, "events_path": str(self.tmp / "ev.jsonl"),
                           **GK.job_keys({"gpu_kinds": {**KEY, "max_wait_min": 1, "void_after_min": 2}})},
                          fleet=FakeFleet([b60]), ops=FakeOps(lambda: self.t[0]), now=lambda: self.t[0])
        jr.ops.gpu = lambda b: M60
        for _ in range(5):
            jr.dispatch({b60["id"]: b60})
            self.t[0] += 3600
        six = [k for k, v in jr.kinds.items() if v == "6000"]
        self.assertTrue(six)
        self.assertFalse(any(jr.cells[k]["status"] == "done" for k in six))   # queued, never ended
        self.assertTrue(all(jr.cells[k]["status"] == "done" for k, v in jr.kinds.items() if v == "4500"))   # no 4500 lane

    def test_a_fleet_outage_ends_nothing(self):
        """No box of any kind (every box gone): the alert may fire, but nothing ends, even past void_after_min (only a
        kind missing while another kind has a box alive ends its cells)."""
        cells = [spec("nominal", 960000 + i) for i in range(12)]
        jr = lanes.JobRun({"id": "j", "cells": cells, "out_dir": str(self.tmp / "o"), "split": "dev", "phase": "dev-off",
                           "l2_on": False, **GK.job_keys({"gpu_kinds": {**KEY, "max_wait_min": 1, "void_after_min": 2}})},
                          fleet=FakeFleet([]), ops=FakeOps(lambda: self.t[0]), now=lambda: self.t[0])
        for _ in range(5):
            jr.dispatch({})
            self.t[0] += 3600
        self.assertFalse(any(c["status"] == "done" for c in jr.cells.values()))

    def test_a_rehearsal_job_never_ends_on_the_wait_limit(self):
        cells = [spec("nominal", 960000 + i) for i in range(6)]
        jr = lanes.JobRun({"id": "j", "cells": cells, "out_dir": str(self.tmp / "o"), "split": "train", "phase": "rehearse",
                           "l2_on": False, "gpu_kind": "6000", **GK.job_keys({"gpu_kinds": {**KEY, "max_wait_min": 1}})},
                          fleet=FakeFleet([]), ops=FakeOps(lambda: self.t[0]), now=lambda: self.t[0])
        b45 = {**box(1, 4), "type": "g7.8xlarge"}
        for _ in range(4):
            jr.dispatch({b45["id"]: b45})
            self.t[0] += 3600
        self.assertFalse(any(c["status"] == "done" for c in jr.cells.values()))


class WaitRule(unittest.TestCase):
    """Hegemon's wait rule (Nov 24 23:40Z; era2-l11-wait-rule): the clock of a kind runs only while no box of it is alive,
    preparing or launching; max_wait_min alerts and the cells keep waiting; void_after_min ends them (D113's 90 % bar
    then voids). Lineage 11's shape: 4500 boxes and two 6000 boxes, defaults 120 / 720 min."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-waitrule-"))
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet"), "JH_STAGE_DIR": str(self.tmp / "stage")})
        self.env.start()
        (self.tmp / "fleet").mkdir()
        (self.tmp / "run").mkdir()
        self.t = [1_800_000_000.0]

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, boxes, script=None, n=60, gk=None):
        """run_job on lineage 11's map; `script(minutes, fleet)` changes the fleet as fake time passes (each sleep 60 s)."""
        cells = [spec("nominal", 960000 + i, rep=i % 3) for i in range(n)]
        fleet = FakeFleet(boxes)
        self.runs = getattr(self, "runs", 0) + 1   # a fresh job (its own state dir) per call
        job = {"id": f"run{self.runs}-c1-dev-off-abc", "run_dir": str(self.tmp / "run"), "phase": "dev-off", "l2_on": False,
               "cells": cells, "out_dir": str(self.tmp / f"out{self.runs}"), "events_path": str(self.tmp / "run" / "events.jsonl"),
               "candidate": "c1", "split": "dev", "max_attempts": 2, "lab_commit": "cb81121",
               **GK.job_keys({"gpu_kinds": gk or {**KEY, "share": {"6000": 0.12}, "rehearsal": {}}})}
        ops = FakeOps(lambda: self.t[0])
        ops.gpu = lambda b: M60 if b.startswith("i-60") else M45
        t0 = self.t[0]
        self.seen: dict[int, bool] = {}

        def sleep(_s):
            self.t[0] += 60
            m = int((self.t[0] - t0) / 60)
            self.seen[m] = (self.tmp / "run" / "GPU-KIND-WAITING").exists()
            if script:
                script(m, fleet)

        rows = lanes.run_job(job, fleet=fleet, ops=ops, sleep=sleep, now=lambda: self.t[0])
        ev = [json.loads(x) for x in (self.tmp / "run" / "events.jsonl").read_text().splitlines()] \
            if (self.tmp / "run" / "events.jsonl").exists() else []
        kind = {c["cell_key"]: GK.kind_of_cell({"gpu_kinds": job["gpu_kinds"]}, c["jh"]["scenario"], c["seed"], c["jh"]["rep"], False)
                for c in cells}
        return rows, ops, ev, kind, (self.t[0] - t0) / 60

    @staticmethod
    def b45(i):
        return {**box(i, 6), "type": "g7.8xlarge"}

    @staticmethod
    def b60(i):
        return {**box(600 + i, 4), "id": f"i-60{i}", "type": "g7e.4xlarge"}

    def test_one_6000_box_lost_the_other_alive_nothing_ends_the_tail_grows(self):
        both, _, _, kind, m_both = self._run([*map(self.b45, range(1, 11)), self.b60(1), self.b60(2)], n=400)
        rows, ops, ev, kind, m_one = self._run([*map(self.b45, range(11, 21)), self.b60(3), self.b60(4)], n=400,   # fresh ids
                                               script=lambda m, f: f.drop("i-604") if m == 3 and "i-604" in f._boxes else None)
        self.assertTrue(sum(v == "6000" for v in kind.values()) >= 30)
        self.assertEqual([(r["cell_key"], r.get("invalid_reason")) for r in rows if not r["valid"]], [])   # nothing ends
        self.assertFalse([e for e in ev if e.get("event", "").startswith("gpu-kind-")])   # no alert: the kind is alive
        self.assertGreater(m_one, m_both)                                   # the tail grows
        self.assertFalse(any(self.seen.values()))

    def test_both_6000_down_150_min_then_one_returns_alert_at_120_cells_run_nothing_void(self):
        def script(m, f):
            if m == 150:
                f._boxes["i-601"] = self.b60(1)
        rows, ops, ev, kind, mins = self._run([self.b45(1)], script=script)
        self.assertTrue(all(r["valid"] for r in rows))                      # nothing void: every cell ran on its kind
        six = {k for k, v in kind.items() if v == "6000"}
        self.assertTrue(six)
        self.assertEqual({bid for _, bid, keys, _ in ops.launched if set(keys) & six}, {"i-601"})
        al = [e for e in ev if e.get("event") == "gpu-kind-unavailable"]
        self.assertEqual(len(al), 1)
        self.assertEqual((al[0]["alert"], al[0]["waiting"], al[0]["kind"]), (True, True, "6000"))
        self.assertTrue(120 * 60 <= al[0]["absent_s"] < 125 * 60)          # the alert at 120 min
        self.assertTrue(any(e.get("event") == "gpu-kind-returned" and e["kind"] == "6000" for e in ev))
        self.assertFalse(any(v for m, v in self.seen.items() if m < 119))   # GPU-KIND-WAITING from the alert on ...
        self.assertTrue(all(v for m, v in self.seen.items() if 122 <= m <= 149))
        self.assertFalse((self.tmp / "run" / "GPU-KIND-WAITING").exists())  # ... removed when the kind is alive again
        self.assertGreater(mins, 150)

    def test_the_waiting_file_says_kind_since_cells_and_last_check(self):
        lines = []

        def script(m, f):
            if m == 130:
                lines.append((self.tmp / "run" / "GPU-KIND-WAITING").read_text())
                f._boxes["i-601"] = self.b60(1)
        self._run([self.b45(1)], script=script)
        self.assertEqual(len(lines[0].splitlines()), 1)
        self.assertRegex(lines[0], r"^gpu kind 6000: no box alive, preparing or launching since \S+Z \(1[23]\d min absent\); "
                                   r"\d+ scored cells waiting in 1 arm job\(s\); last checked \S+Z")

    def test_both_6000_down_past_void_after_min_cells_end_and_the_arm_misses_the_90_percent_bar(self):
        rows, ops, ev, kind, mins = self._run([self.b45(1)])
        six = {k for k, v in kind.items() if v == "6000"}
        by = {r["cell_key"]: r for r in rows}
        self.assertTrue(all(not by[k]["valid"] and "void_after_min 720" in by[k]["invalid_reason"] for k in six))
        self.assertTrue(all(by[k]["valid"] for k in kind if k not in six))
        self.assertGreaterEqual(mins, 720)
        self.assertLess(sum(r["valid"] for r in rows), 0.9 * len(rows))   # the core's arm bar (D113 rule 2): void
        al = [e for e in ev if e.get("event") == "gpu-kind-unavailable"]
        self.assertEqual([(e["alert"], e["waiting"]) for e in al], [(True, True), (True, False)])
        self.assertEqual(al[1]["ended"], len(six))

    def test_a_box_preparing_or_launching_stops_the_clock(self):
        """A 6000 box the fleet controller records as running but not yet ready (booting / preparing), or a launch in
        flight, is a box of the kind: no alert and nothing ends while it is there, however long."""
        st = {"version": 1, "boxes": {"i-69": {"campaign": "jh-l1", "type": "g7e.4xlarge", "state": "running",
                                               "active": True, "ready": False}},
              "pending": {}, "campaigns": {}, "guests": {}}
        (self.tmp / "fleet" / "state.json").write_text(json.dumps(st))

        def script(m, f):
            if m == 400:   # the booting box is gone; a launch is in flight instead
                st["boxes"] = {}
                st["pending"] = {"tok": {"campaign": "jh-l1", "type": "g7e.4xlarge", "name": "jh-jh-l1-9"}}
                (self.tmp / "fleet" / "state.json").write_text(json.dumps(st))
            if m == 800:
                f._boxes["i-601"] = self.b60(1)
        rows, ops, ev, kind, mins = self._run([self.b45(1)], script=script)
        self.assertTrue(all(r["valid"] for r in rows))
        self.assertFalse([e for e in ev if e.get("event") == "gpu-kind-unavailable"])
        self.assertGreater(mins, 800)

    def test_another_campaigns_box_or_a_stopped_box_is_no_box_of_the_kind(self):
        st = {"version": 1, "boxes": {"i-68": {"campaign": "jh-era2-pool6k", "type": "g7e.4xlarge", "state": "running"},
                                      "i-69": {"campaign": "jh-l1", "type": "g7e.4xlarge", "state": "stopped"}},
              "pending": {}, "campaigns": {}, "guests": {}}
        (self.tmp / "fleet" / "state.json").write_text(json.dumps(st))
        rows, ops, ev, kind, mins = self._run([self.b45(1)], gk={**KEY, "share": {"6000": 0.12}, "rehearsal": {},
                                                                 "max_wait_min": 30, "void_after_min": 60})
        self.assertTrue([e for e in ev if e.get("event") == "gpu-kind-unavailable" and e["waiting"] is False])


class TailDuplicateKind(unittest.TestCase):
    """era2-l11-gate-review2: JH_TAIL_DUP (on for lineage 4+) launched a tail duplicate on ANY box with a free lane. A
    6000-mapped cell's duplicate landed on a 4500 box; when the 6000 box was lost the duplicate was adopted, its row
    refused ("gpu kind: ran on ...") and the cell's attempt spent (scratch run: 1 of 635 cells final invalid). A duplicate
    now goes only to a box of the cell's kind; without the key nothing changes (test_speed_lanes)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-gk-dup-"))
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet"), "JH_STAGE_DIR": str(self.tmp / "stage"),
                                                "JH_TAIL_DUP": "1"})
        self.env.start()
        self.t = [1_800_000_000.0]
        self.cpl = lanes.CELLS_PER_LANE
        lanes.CELLS_PER_LANE = 1

    def tearDown(self):
        lanes.CELLS_PER_LANE = self.cpl
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _tail(self, boxes):
        ex = {"gpu_kinds": KEY}
        c = next(spec("nominal", 960000 + i) for i in range(200) if GK.kind_of_cell(ex, "P4a/nominal/reg", 960000 + i, 0, False) == "6000")
        job = {"id": "run11-c1-dev-off-dup", "run_dir": str(self.tmp / "run"), "phase": "dev-off", "l2_on": False, "cells": [c],
               "out_dir": str(self.tmp / "out"), "events_path": str(self.tmp / "run" / "events.jsonl"), "candidate": "c1",
               "split": "dev", "max_attempts": 2, "lab_commit": "cb81121", **GK.job_keys(ex)}
        fleet = FakeFleet(boxes)
        ops = FakeOps(lambda: self.t[0])
        gpu = {b["id"]: (M45 if b["type"] == "g7.8xlarge" else M60) for b in boxes}
        ops.gpu = lambda b: gpu.get(b)
        jr = lanes.JobRun(job, fleet=fleet, ops=ops, sleep=lambda s: self.t.__setitem__(0, self.t[0] + 60), now=lambda: self.t[0])
        jr.resume()
        bx = {x["id"]: x for x in fleet.boxes()}
        jr.dispatch(bx)
        jr.poll(bx)
        jr.tail_dups(bx)
        return jr, fleet, ops, c["cell_key"]

    def test_no_duplicate_on_the_other_kind(self):
        b60, b45 = {**box(2, 1), "type": "g7e.4xlarge"}, {**box(1, 4), "type": "g7.8xlarge"}
        jr, fleet, ops, k = self._tail([b60, b45])
        self.assertEqual(jr.lanes[jr.cells[k]["lane"]]["box"], "i-2")   # the original on the 6000 box
        self.assertEqual(jr.dups, {})                                     # the free 4500 box takes no duplicate
        fleet.drop("i-2")                                                 # its box is lost: the cell waits for its kind
        fleet._boxes["i-3"] = {**box(3, 1), "type": "g7e.4xlarge"}       # a relaunched 6000 box
        ops.gpu = lambda b: M60 if b in ("i-2", "i-3") else M45
        rows = jr.run()
        self.assertTrue(rows[0]["valid"], rows[0].get("invalid_reason"))
        self.assertEqual((rows[0]["box_id"], rows[0]["attempts"]), ("i-3", 1))
        self.assertFalse(any(bid == "i-1" for _, bid, _, _ in ops.launched))

    def test_duplicate_on_its_own_kind_is_adopted(self):
        boxes = [{**box(2, 1), "type": "g7e.4xlarge"}, {**box(1, 4), "type": "g7.8xlarge"}, {**box(3, 1), "type": "g7e.4xlarge"}]
        jr, fleet, ops, k = self._tail(boxes)
        orig = jr.lanes[jr.cells[k]["lane"]]["box"]
        self.assertEqual([d["box"] for d in jr.dups.values()], [{"i-2": "i-3", "i-3": "i-2"}[orig]])
        fleet.drop(orig)
        rows = jr.run()
        self.assertTrue(rows[0]["valid"])
        self.assertEqual(rows[0]["gpu"], M60)
        self.assertEqual(rows[0]["attempts"], 1)


class LaneWeights(unittest.TestCase):
    """Review note to item 1: lanes' lane weights read pack/exam.json (lineage 1's); a lineage-11 job carries its own."""

    def test_keyless_job_reads_as_before_and_keyed_job_reads_its_own_exam(self):
        l10 = json.loads((REPO / "pack" / "exams" / "lineage-10.json").read_text())
        self.assertEqual(LW.job_keys(l10), {})
        self.assertEqual(GK.job_keys(l10), {})
        self.assertEqual(LW.job_keys({**l10, "gpu_kinds": L11}), {})   # the GPU map alone does not switch weights on
        l11 = {**l10, "gpu_kinds": L11, "families": sorted(set(l10["families"]) | {2}),
               "era2": {**l10["era2"], "lane_weight": {"2": 2, "4": 2}}}
        lx = LW.job_keys(l11)["lane_exam"]
        self.assertEqual(lx["families"], l11["families"])
        cells = [spec("nominal", 960000)]
        jr = lanes.JobRun({"id": "j", "cells": cells, "out_dir": "/tmp/jh-lw-x", "split": "dev", "phase": "dev-off",
                           "l2_on": False}, fleet=FakeFleet([]), ops=FakeOps(lambda: 0.0))
        self.assertEqual((jr.cw, jr.pcap), ({}, None))   # pack/exam.json (lineage 1's): Era 1, no weights, exactly as before
        jr = lanes.JobRun({"id": "j", "cells": cells, "out_dir": "/tmp/jh-lw-x", "split": "dev", "phase": "dev-off",
                           "l2_on": False, **LW.job_keys(l11)}, fleet=FakeFleet([]), ops=FakeOps(lambda: 0.0))
        self.assertEqual(jr.pcap, 3)
        self.assertEqual(jr.cw, {cells[0]["cell_key"]: 1})   # P4a: family 0, weight 1


class FromGen(unittest.TestCase):
    """Review item 7b: night_gate, null_candidate and champion_repeat start in the same generation or the exam is refused."""

    def test_from_gen(self):
        base = {"night_gate": {"sigma_n": 0.02}, "champion_repeat": {"gate": True, "from_gen": 1}, "null_candidate": {"from_gen": 1}}
        self.assertEqual(LK.from_gen_problems(base), [])
        self.assertEqual(LK.from_gen_problems({}), [])
        self.assertTrue(LK.from_gen_problems({**base, "champion_repeat": {"gate": True, "from_gen": 2}}))
        self.assertTrue(LK.from_gen_problems({**base, "null_candidate": {"from_gen": 2}}))
        self.assertTrue(LK.from_gen_problems({**base, "night_gate": {"sigma_n": 0.02, "from_gen": 3}}))
        self.assertTrue(LK.from_gen_problems({**base, "champion_repeat": {"from_gen": 1}}))   # no gate
        self.assertEqual(LK.from_gen_problems({**base, "night_gate": {"sigma_n": 0.02, "from_gen": 1}}), [])

    def test_key_set(self):
        """era2-l11-gate-review2 item 6: the pack loads a partial D122 key set and silently runs an old or other gate; the
        conformance row refuses every single-key omission; lineages 1-10 carry none of the keys (no row at all)."""
        full = {"night_gate": {"sigma_n": 0.021, "repeat_nights": "all", "min_baseline_nights": 10,   # jh-l11-keycheck: values
                               "min_candidate_nights": 8}, "null_candidate": {"from_gen": 1}, "candidates_tested": 1,
                "night_counts": {"candidate": 10, "champion_g0": 10, "null": 2}, "regression_gate": {"max_lost_per_28": 3},
                "champion_repeat": {"gate": True, "from_gen": 1, "lanes": "first"}, "shared_claims": True,
                "night": {"resume_once": {"min_last_wins": 8, "min_left_min": 30}}}   # jh-night-resume

        self.assertEqual(LK.key_set_problems(full), [])
        self.assertEqual(LK.key_set_problems({**full, "shared_claims": False}), [])   # stated false: the old lock
        # era2-l11-interleave: the repeat's order is stated ("first" or "paired"), never left to the default
        self.assertEqual(LK.key_set_problems({**full, "champion_repeat": {"gate": True, "from_gen": 1, "lanes": "paired"}}), [])
        for bad in ({"gate": True, "from_gen": 1}, {"gate": True, "from_gen": 1, "lanes": "interleaved"}):
            self.assertTrue([p for p in LK.key_set_problems({**full, "champion_repeat": bad}) if "champion_repeat.lanes" in p], bad)
        self.assertTrue(LK.key_set_problems({**full, "shared_claims": None}))
        self.assertTrue(LK.key_set_problems({**full, "shared_claims": "yes"}))
        for k in (*LK.D122_KEYS, "regression_gate", "shared_claims"):
            ex = {x: v for x, v in full.items() if x != k}
            self.assertTrue(LK.key_set_problems(ex), k)
            self.assertTrue(any(name.startswith("D122 key set") for name, _, _ in LK.host_checks(ex)) or k == "regression_gate"
                            or not LK.any_key(ex), k)
        self.assertTrue(LK.key_set_problems({**full, "regression_gate": {"max_lost_per_28": 1}}))
        for f in [REPO / "pack" / "exam.json"] + [REPO / "pack" / "exams" / f"lineage-{n}.json" for n in range(2, 11)]:
            ex, n = json.loads(f.read_text()), f.name
            self.assertFalse(LK.any_key(ex), n)
            self.assertEqual((LK.key_set_problems(ex), LK.host_checks(ex)), ([], []), n)


REAL_JOB_SCRIPT = r"""
import json, os, sys
from pathlib import Path
from unittest import mock
from stage import round as R
from stage import gpukind as GK
from stage import lanes
from stage.tests.test_lanes import FakeFleet, FakeOps, box, spec
M45, M60 = sys.argv[1], sys.argv[2]
assert R.EXAM.get("gpu_kinds"), "JH_EXAM was not read"
jobs = []
cells = [{"scenario": "P4a/nominal/reg", "rep": i % 3, "seed": 960000 + i} for i in range(30)]
compiled = [spec("nominal", c["seed"], rep=c["rep"]) for c in cells]
tmp = Path(os.environ["JH_T"])
with mock.patch("stage.lanes.run_job", lambda job: jobs.append(job) or []), \
        mock.patch("stage.exam.compile_cells", lambda **kw: [dict(x) for x in compiled]), \
        mock.patch.object(R, "boot_check", lambda job, rows: rows), mock.patch.object(R, "ctx", lambda: {}):
    R.run_cells(tmp / "run", "c", "dev-off", "dev", cells, tmp / "lib", False, None, False, tmp / "out-dev")
    gk = GK.rehearsal_kind(R.EXAM, 9)
    R.run_cells(tmp / "run", "c", "rehearse", "train", [{"scenario": "P4a/nominal/reg", "rep": 0, "seed": 940100}],
                tmp / "lib", False, None, False, tmp / "out-reh", job_extra={"gpu_kind": gk})
t = [1_800_000_000.0]
gpu = {"i-1": M45, "i-2": M60}
out = {"keys": [sorted(j) for j in jobs], "rehearsal_kind": gk}
for name, job in (("dev", jobs[0]), ("rehearse", jobs[1])):
    ops = FakeOps(lambda: t[0]); ops.gpu = lambda b: gpu[b]
    boxes = [{**box(1, 4), "type": "g7.8xlarge"}, {**box(2, 4), "type": "g7e.4xlarge"}]
    jr = lanes.JobRun(job, fleet=FakeFleet(boxes), ops=ops, sleep=lambda s: t.__setitem__(0, t[0] + 60), now=lambda: t[0])
    rows = jr.run()
    out[name] = {"kinds": jr.kinds, "launched": [[bid, keys] for _, bid, keys, _ in ops.launched],
                 "valid": sum(1 for r in rows if r["valid"]), "n": len(rows)}
print("RESULT " + json.dumps(out))
"""


class RealJobThroughRunCells(unittest.TestCase):
    """The scheduler sees the lineage exam's map on the real path: JH_EXAM -> stage/round.py EXAM -> run_cells ->
    exam_job_keys -> the lane job -> lanes.JobRun._kinds. Nothing mocks the exam read (a fresh process reads JH_EXAM)."""

    def test_run_cells_job_routes_by_the_lineage_exam(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-gk-real-"))
        try:
            l10 = json.loads((REPO / "pack" / "exams" / "lineage-10.json").read_text())
            l10.pop("lane_boot", None)   # the fake lanes report no boot (a paused-boot check is not what is tested here)
            ex = {**l10, "gpu_kinds": {**L11, "share": {"6000": 0.3}},
                  "night_counts": {"candidate": 10, "champion_g0": 10, "null": 2}}
            ep = tmp / "lineage-11x.json"
            ep.write_text(json.dumps(ex))
            env = {**os.environ, "JH_EXAM": str(ep), "JH_T": str(tmp), "FLEET_DIR": str(tmp / "fleet"),
                   "JH_STAGE_DIR": str(tmp / "stage"), "PYTHONPATH": str(REPO)}
            p = subprocess.run([sys.executable, "-c", REAL_JOB_SCRIPT, M45, M60], cwd=str(REPO), env=env, capture_output=True,
                               text=True, timeout=300)
            line = next((x for x in p.stdout.splitlines() if x.startswith("RESULT ")), None)
            self.assertIsNotNone(line, p.stderr[-3000:])
            out = json.loads(line[len("RESULT "):])
            self.assertTrue(all("gpu_kinds" in k and "lane_exam" not in k for k in out["keys"]))
            dev = out["dev"]
            self.assertEqual(dev["valid"], 30, json.dumps(dev)[:3000] + p.stderr[-2000:])
            self.assertEqual(set(dev["kinds"].values()), {"4500", "6000"})
            for bid, keys in dev["launched"]:
                for k in keys:
                    self.assertEqual(dev["kinds"][k], "4500" if bid == "i-1" else "6000")
            self.assertEqual(out["rehearsal_kind"], "4500")   # rehearsal {}: every night on the default kind
            self.assertEqual({bid for bid, _ in out["rehearse"]["launched"]}, {"i-1"})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
