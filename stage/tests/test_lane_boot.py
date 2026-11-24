"""D109 rule 2 (exam key `lane_boot: "paused"`, lineage 10+): the job key, lane.sh's LAB_BOOT line, the per-cell check in
build_row (retried as apparatus), the round's use-time check, the conformance rows, tasks.validate's pass-through.
Without the key every lane script, row, job and conformance report is exactly as before."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import bootconf as BC
from stage import conformance as C
from stage import lanes
from stage import round as R
from stage.tests.test_lanes import FakeFleet, FakeOps, box, result, spec

PAUSED = {"lane_boot": "paused", "boot_steps": 0, "t0_steps": 120}


def lane(**kw):
    return {"name": "jh-abc-001", "run": "~/jh/runs/jh-abc/jh-abc-001", "port": 8901, "l2_on": False,
            "specs": [spec("nominal", 960000)], "lab_commit": "ff45e74", "expected_per_h": 6.667, "episode_timeout": 3600,
            **kw}


class KeyTest(unittest.TestCase):
    def test_exam_job_keys(self):
        self.assertEqual(R.exam_job_keys({}), {})
        self.assertEqual(R.exam_job_keys({"blowup": "invalid"}), {"blowup": "invalid"})
        self.assertEqual(R.exam_job_keys({"blowup": "invalid", "lane_boot": "paused"}),
                         {"blowup": "invalid", "lane_boot": "paused"})
        for bad in ("realtime", "fast", "", 1, True):
            with self.assertRaises(ValueError):
                R.exam_job_keys({"lane_boot": bad})

    def test_lineage_exams_have_no_key(self):
        """Lineages 1-9's exam files: no key, so their jobs, lanes and rows are as before (absent = today). Lineage 10's
        carries it (D112 rule 1, Hegemon Nov 24 14:42Z: the paused boot is in) and its jobs get it."""
        for p in sorted((R.REPO / "pack" / "exams").glob("lineage-*.json")):
            n = int(p.stem.split("-")[1])
            e = json.loads(p.read_text())
            if n <= 9:
                self.assertNotIn("lane_boot", e, p.name)
                self.assertNotIn("lane_boot", R.exam_job_keys(e), p.name)
            elif n == 10:
                self.assertEqual(e.get("lane_boot"), "paused", p.name)
                self.assertEqual(R.exam_job_keys(e).get("lane_boot"), "paused", p.name)

    def test_launch_script(self):
        off = lanes.launch_script(lane())
        self.assertNotIn("LAB_BOOT", off)
        on = lanes.launch_script(lane(lane_boot="paused"))
        self.assertEqual(on.count("export LAB_BOOT=paused"), 1)
        # the only difference is that one line, right after the lane's environment and before the batch starts
        self.assertEqual(on.replace("\nexport LAB_BOOT=paused", "", 1), off)
        self.assertLess(on.index("export LAB_BOOT=paused"), on.index("tasks.kit.batch" if "tasks.kit.batch" in on else "learning.eval.batch"))
        self.assertGreater(on.index("export LAB_BOOT=paused"), on.index("export PYTHONPATH="))
        with self.assertRaises(ValueError):
            lanes.launch_script(lane(lane_boot="realtime"))

    def test_build_row(self):
        s = spec("nominal", 960000)
        base = lanes.build_row(s, result(), {})
        self.assertTrue(base["valid"])
        self.assertFalse({"lane_boot", "boot_steps", "t0_steps"} & set(base))
        self.assertEqual(lanes.build_row(s, result(), {}, None, None), base)
        ok = lanes.build_row(s, {**result(), **PAUSED}, {}, None, "paused")
        self.assertTrue(ok["valid"])
        self.assertEqual({k: ok[k] for k in PAUSED}, PAUSED)
        for res, why in ((result(), "result says None"), ({**result(), **PAUSED, "boot_steps": 37}, "37 physics steps")):
            r = lanes.build_row(s, res, {}, None, "paused")
            self.assertFalse(r["valid"])
            self.assertFalse(r["success"])
            self.assertTrue(r["invalid_reason"].startswith(lanes.BOOT_INVALID), r["invalid_reason"])
            self.assertIn(why, r["invalid_reason"])
        # a MuJoCo row: sim/mujoco/serve.py always boots paused; no lab field to check
        self.assertTrue(lanes.build_row(s, {**result(), "backend": "mujoco"}, {}, None, "paused")["valid"])


class JobTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-boot-"))
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet"), "JH_STAGE_DIR": str(self.tmp / "stage")})
        self.env.start()
        self.t = [1_800_000_000.0]
        self.cpl = lanes.CELLS_PER_LANE

    def tearDown(self):
        lanes.CELLS_PER_LANE = self.cpl
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def tick(self, s):
        self.t[0] += 60

    def job(self, cells, **kw):
        return {"id": "run1-c1-dev-off-abc", "run_dir": str(self.tmp / "run"), "phase": "dev-off", "l2_on": False,
                "cells": cells, "out_dir": str(self.tmp / "out"), "events_path": str(self.tmp / "run" / "events.jsonl"),
                "candidate": "c1", "split": "dev", "max_attempts": 2, "lab_commit": "ff45e74", **kw}

    def run_job(self, job, results):
        ops = FakeOps(lambda: self.t[0], results)
        scripts = []
        orig = ops.launch

        def launch(b, ln):
            scripts.append(lanes.launch_script(ln))
            return orig(b, ln)

        ops.launch = launch
        rows = lanes.run_job(job, fleet=FakeFleet([box(1, 4)]), ops=ops, sleep=self.tick, now=lambda: self.t[0])
        return rows, scripts, ops

    def test_without_the_key_lanes_and_rows_unchanged(self):
        cells = [spec("nominal", 960000 + i) for i in range(3)]
        rows, scripts, _ = self.run_job(self.job(cells), {})
        self.assertTrue(all(r["valid"] for r in rows))
        self.assertTrue(all("LAB_BOOT" not in s for s in scripts))
        self.assertTrue(all("lane_boot" not in r for r in rows))

    def test_with_the_key_every_lane_exports_and_a_wrong_boot_is_retried(self):
        cells = [spec("nominal", 960000 + i) for i in range(3)]
        bad = cells[1]["cell_key"]
        res = {c["cell_key"]: [{**result(), **PAUSED}] for c in cells}
        res[bad] = [result(), {**result(), **PAUSED}]   # first attempt: an old lab tree that ignored LAB_BOOT
        rows, scripts, ops = self.run_job(self.job(cells, lane_boot="paused"), res)
        self.assertTrue(scripts and all("\nexport LAB_BOOT=paused\n" in s for s in scripts))
        self.assertTrue(all(r["valid"] and r["lane_boot"] == "paused" and r["boot_steps"] == 0 for r in rows))
        self.assertEqual(ops.attempt[bad], 2)
        out = R.boot_check(self.job(cells, lane_boot="paused"), rows)
        self.assertEqual([r["valid"] for r in out], [True] * 3)
        ev = [json.loads(x) for x in (self.tmp / "run" / "events.jsonl").read_text().splitlines()]
        lb = [e for e in ev if e["event"] == "lane-boot"]
        self.assertEqual(lb[-1]["made_invalid"], 0)
        self.assertEqual(lb[-1]["reported"], {"paused": 3})


class RoundCheckTest(unittest.TestCase):
    def test_boot_check(self):
        rows = [{"valid": True, "success": True, "strict": True, **PAUSED},
                {"valid": True, "success": True, "strict": True, "lane_boot": "paused", "boot_steps": 200},
                {"valid": True, "success": False, "strict": False},
                {"valid": False, "success": False, "strict": False, "invalid_reason": "infra"}]
        self.assertIs(R.boot_check({}, rows), rows)
        with tempfile.TemporaryDirectory() as td:
            ev = Path(td) / "events.jsonl"
            out = R.boot_check({"id": "j", "lane_boot": "paused", "events_path": str(ev)}, rows)
            self.assertEqual([r["valid"] for r in out], [True, False, False, False])
            self.assertEqual(out[3]["invalid_reason"], "infra")
            self.assertTrue(out[1]["invalid_reason"].startswith(lanes.BOOT_INVALID))
            e = json.loads(ev.read_text().splitlines()[-1])
            self.assertEqual((e["event"], e["asked"], e["made_invalid"], e["cells"]), ("lane-boot", "paused", 2, 4))
        self.assertEqual(R.boot_check({"lane_boot": "paused"}, []), [])


class ConformanceTest(unittest.TestCase):
    def test_expected_only_with_the_key(self):
        ex = json.loads((R.REPO / "pack" / "exams" / "lineage-9.json").read_text())
        self.assertNotIn("lane_boot", C.expected(ex))
        self.assertEqual(BC.host_checks(C.expected(ex)), [])
        self.assertEqual(BC.compiled_rows(C.expected(ex), lambda: {}), [])
        self.assertEqual(BC.box_rows([{"id": "i-1"}], C.expected(ex), {}), [])
        e10 = {**ex, "lane_boot": "paused", "lab_commit": "ff45e74"}
        exp = C.expected(e10)
        self.assertEqual(exp["lane_boot"], "paused")
        names = [n for n, _, _ in BC.host_checks(exp)]
        self.assertEqual(len(names), 2)
        self.assertEqual(BC.compiled_rows(exp, lambda: {"lane_boot": "paused"})[0][2](), "paused")

    def test_lab_tree_flag(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "learning" / "eval"
            p.mkdir(parents=True)
            (p / "batch.py").write_text("class Server:\n    pass\n")
            self.assertFalse(BC.lab_has_flag(Path(td)))
            (p / "batch.py").write_text("def boot_args(env):\n    return []\n")
            self.assertTrue(BC.lab_has_flag(Path(td)))
        self.assertFalse(BC.lab_has_flag(Path("/nonexistent")))

    def test_box_rows(self):
        exp = {"lane_boot": "paused"}
        good = {"box": "b", "tree_flag": True, "servers": {"LAB_BOOT=paused --mode paused": 3, "LAB_BOOT=unset --mode default": 2},
                "lanes": {"paused": 3}, "episodes": {"paused steps=0": 9}}
        rows = BC.box_rows_one(good, exp)
        self.assertEqual([r["ok"] for r in rows], [True] * 4)
        bad = {"box": "b", "tree_flag": False, "servers": {"LAB_BOOT=paused --mode default": 1},
               "lanes": {"paused": 2, "unset": 1}, "episodes": {"paused steps=0": 4, "unset steps=None": 2}}
        rows = BC.box_rows_one(bad, exp)
        self.assertEqual([r["ok"] for r in rows], [False] * 4)
        self.assertEqual([r["key"] for r in rows][:2], list(BC.STATE_KEYS))
        self.assertTrue(set(BC.STATE_KEYS) <= set(C.STATE_KEYS))   # repaired like the other live box rows
        self.assertIsNone(BC.box_rows_one({"box": "b", "unreachable": "x"}, exp)[0]["ok"])

    def test_box_probe_script_runs(self):
        """BOOT_PY on this machine (no lanes, no servers, no lab tree): it prints its report and never raises."""
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as td:
            r = subprocess.run([sys.executable, "-", json.dumps({"lab": "ff45e74", "since": 0, "marker": "/runs/lineage-10/"})],
                               input=BC.BOOT_PY, capture_output=True, text=True, timeout=120, env={**os.environ, "HOME": td})
        line = next(x for x in r.stdout.splitlines() if x.startswith("BOOTCONF "))
        rep = json.loads(line[len("BOOTCONF "):])
        self.assertIsNone(rep["tree_flag"])
        self.assertEqual(rep["lanes"], {})


class ValidateTest(unittest.TestCase):
    def test_boot_export(self):
        from tasks import validate as V
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JH_LANE_BOOT", None)
            self.assertEqual(V.boot_export(), "")
            os.environ["JH_LANE_BOOT"] = "paused"
            self.assertEqual(V.boot_export(), "; export LAB_BOOT=paused")
            os.environ["JH_LANE_BOOT"] = "realtime"
            with self.assertRaises(SystemExit):
                V.boot_export()

    def test_validate_lab_override(self):
        from stage import box as B
        from tasks import validate as V
        fake = B.Box(id="i-1", ip="10.0.0.1", name="b1", region="us-east-2")
        have = {"out": "HAVE\n"}
        with mock.patch.object(B, "own_box", return_value=fake), \
                mock.patch.object(B, "ready_info", return_value={"lab_commit": "0c2757a"}), \
                mock.patch.object(B, "bash", side_effect=lambda box, cmd, t=60: (0, have["out"], "")), \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JH_VALIDATE_LAB", None)
            self.assertEqual(V.Boxed("i-1", Path("/tmp"), {}, Path("/tmp")).commit, "0c2757a")
            os.environ["JH_VALIDATE_LAB"] = "ff45e74"
            self.assertEqual(V.Boxed("i-1", Path("/tmp"), {}, Path("/tmp")).commit, "ff45e74")
            have["out"] = "MISSING\n"
            with self.assertRaises(SystemExit):
                V.Boxed("i-1", Path("/tmp"), {}, Path("/tmp"))


if __name__ == "__main__":
    unittest.main()
