"""stage/conformance.py (overseer, Nov 19): the exam-conformance check finds the lineage-4 lab bug (the frozen reader
without JH_LAB_COMMIT; lanes on cb81121), passes the fixed setup, and its gate fails closed once per generation."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from stage import conformance as C

REPO = Path(__file__).resolve().parents[2]
EX4 = REPO / "pack" / "exams" / "lineage-4.json"
EXAM4 = json.loads(EX4.read_text())


def host_row(rows, key):
    return next(r for r in rows if r["key"] == key)


class Host(unittest.TestCase):
    def test_frozen_reader_without_the_env_is_caught(self):
        env = {k: v for k, v in os.environ.items() if k != "JH_LAB_COMMIT"}
        env["JH_EXAM"] = str(EX4)
        with mock.patch.dict(os.environ, env, clear=True):
            rows = C.host_checks(EX4, EXAM4, Path("/tmp/x/lineage-4"))
        r = host_row(rows, "lab_commit (stage.exam.lab_commit, frozen)")
        self.assertEqual((r["want"], r["have"], r["ok"]), ("cce64b7", "cb81121", False))

    def test_fixed_env_passes_the_lab_rows(self):
        with mock.patch.dict(os.environ, {"JH_EXAM": str(EX4), "JH_LAB_COMMIT": "cce64b7"}):
            rows = C.host_checks(EX4, EXAM4, Path("/tmp/x/lineage-4"))
        for k in ("lab_commit (stage.exam.lab_commit, frozen)", "night.library (stage.box install)",
                  "night.gpu_train (stage.box install)", "veil.reflex_key (veil.logs)", "JH_EXAM is lineage-4.json"):
            self.assertTrue(host_row(rows, k)["ok"], host_row(rows, k))

    def test_unset_jh_exam_is_caught(self):
        env = {k: v for k, v in os.environ.items() if k not in ("JH_EXAM", "JH_LAB_COMMIT")}
        with mock.patch.dict(os.environ, env, clear=True):
            rows = C.host_checks(EX4, EXAM4, Path("/tmp/x/lineage-4"))
        self.assertFalse(host_row(rows, "JH_EXAM is lineage-4.json")["ok"])


class BoxRows(unittest.TestCase):
    EXP = None

    @classmethod
    def setUpClass(cls):
        cls.EXP = C.expected(EXAM4)

    def rep(self, **kw):
        base = {"box": "b1", "ready_lab": "cce64b7", "lab_rev": "cce64b761a9e", "running_labs": ["cce64b7"], "lanes": 3,
                "lane_labs": {"cce64b7": 3}, "lane_srcs": {"c1": 3}, "hooks": {"floor.liberrors:make_hook": 5},
                "dressing": {"p4a-6bdcf7b1": 2}, "lighting": {"null": 2}, "camera": {"null": 5},
                "kit_restore": {"true": 3}, "kit_dressing": {"null": 3}, "task_sha_bad": [],
                "vla_record": {json.dumps({"hz": 15, "px": 96}, sort_keys=True): 2}, "dress_batch_missing": 0,
                "layer_id": "p4a-6bdcf7b1", "orphan_servers": []}
        return {**base, **kw}

    def test_conformant(self):
        rows = C.box_checks(self.rep(), self.EXP, "c1")
        self.assertEqual([r for r in rows if not r["ok"]], [])

    def test_lineage4_lab_bug(self):
        rows = C.box_checks(self.rep(ready_lab="cb81121", running_labs=["cb81121"], lane_labs={"cb81121": 3}),
                            self.EXP, "c1")
        self.assertEqual(sorted(r["key"] for r in rows if r["ok"] is False),
                         sorted(["READY.json lab_commit", "running episodes' lab", "lineage lanes' lab"]))

    def test_other_keys(self):
        bad = self.rep(hooks={"floor.hook:make_hook": 1}, dressing={"null": 1}, kit_restore={"false": 1},
                       lane_srcs={"c1": 2, "c2": 1}, layer_id="p4a-00000000", task_sha_bad=["T419"])
        keys = {r["key"] for r in C.box_checks(bad, self.EXP, "c1") if r["ok"] is False}
        self.assertTrue({"hooks", "P4a lab_dressing", "kit restore_branch", "lineage lanes' bundle",
                         "dressing layer id in the box bundle", "task.json sha (bundle = checkout)"} <= keys, keys)

    def test_unreachable_and_orphans_are_warnings(self):
        rows = C.box_checks({"box": "b2", "unreachable": "rc 255"}, self.EXP, "c1")
        self.assertEqual([r["ok"] for r in rows], [None])
        rows = C.box_checks(self.rep(orphan_servers=["jh-x-001:123"]), self.EXP, "c1")
        self.assertIn(None, [r["ok"] for r in rows])


class BoxScript(unittest.TestCase):
    """The probe script itself, against a fake ~/jh tree (no ssh)."""

    def test_reads_lane_scripts_and_plans(self):
        home = Path(tempfile.mkdtemp())
        try:
            (home / "jh/lab/cce64b7").mkdir(parents=True)
            (home / "jh/lab/cce64b7/REVISION.json").write_text(json.dumps({"repo_commit": "cce64b761a9e"}))
            (home / "jh/READY.json").write_text(json.dumps({"lab_commit": "cce64b7"}))
            lane = home / "jh/runs/jh-ab/jh-ab-001"
            lane.mkdir(parents=True)
            (lane / "lane.sh").write_text(
                "source ~/isaaclab3/env.sh; cd $HOME/jh/lab/cb81121 || exit 7; export PYTHONPATH=$HOME/jh/lab/cb81121:"
                "$HOME/jh/srcs/c22560438:$HOME/jh/libs\ntimeout 5100 python -u -m veil.dressing.batch --plan x\n")
            ep = {"task": "P4a", "lab_dressing": "p4a-6bdcf7b1", "hooks": ["floor.vla:make_hook"],
                  "jh": {"harness_dir": "/data/jane-hegemon/runs/lineage-4/gens/gen-1/c", "split": "train"},
                  "floor": {"vla_record": {"hz": 15, "px": 96, "cams": ["top"]}}}
            kit = {"task": "T419", "hooks": ["floor.liberrors:make_hook"], "jh": {"harness_dir": "/runs/lineage-4/x"},
                   "params": {"kit": {"tid": "T419", "restore_branch": True, "task_json_sha256": "bad"}}}
            other = {"task": "P4a", "hooks": ["floor.hook:make_hook"], "jh": {"harness_dir": "/runs/lineage-3/x"}}
            (lane / "plan.json").write_text(json.dumps({"episodes": [ep, kit, other]}))
            params = {"lab": "cce64b7", "since": time.time() - 3600, "marker": "/runs/lineage-4/", "src": None,
                      "dressing": None, "task_shas": {"T419": "good"}}
            p = subprocess.run(["timeout", "60", "python3", "-", json.dumps(params)], input=C.BOX_PY, text=True,
                               capture_output=True, env={**os.environ, "HOME": str(home)}, timeout=90)
            line = next(x for x in p.stdout.splitlines() if x.startswith("CONFORMANCE "))
            r = json.loads(line[len("CONFORMANCE "):])
            self.assertEqual(r["ready_lab"], "cce64b7")
            self.assertEqual(r["lanes"], 1)
            self.assertEqual(r["lane_labs"], {"cb81121": 1})
            self.assertEqual(r["lane_srcs"], {"c22560438": 1})
            self.assertEqual(r["dressing"], {"p4a-6bdcf7b1": 1})
            self.assertEqual(r["task_sha_bad"], ["T419"])
            self.assertEqual(r["vla_record"], {json.dumps({"hz": 15, "px": 96}, sort_keys=True): 1})
            rows = C.box_checks({"box": "fake", **r}, C.expected(EXAM4), "c22560438")
            self.assertIn("lineage lanes' lab", {x["key"] for x in rows if x["ok"] is False})
        finally:
            shutil.rmtree(home, ignore_errors=True)


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.run_dir = self.tmp / "lineage-4"
        self.run_dir.mkdir()
        self.events = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ev(self, run, e):
        self.events.append(e)

    def fake(self, ok):
        def check(run, tag, **_):
            rep = {"ts": C.iso(), "tag": tag, "run": str(run), "ok": ok, "rows": [{"ok": ok}], "boxes": 1, "lanes_seen": 2,
                   "lanes_window": "x", "warnings": [],
                   "mismatches": [] if ok else [{"where": "b1", "key": "lineage lanes' lab", "want": "cce64b7",
                                                 "have": {"cb81121": 2}, "ok": False}]}
            (Path(run) / "conformance").mkdir(exist_ok=True)
            (Path(run) / "conformance" / f"{tag}.json").write_text(json.dumps(rep))
            return rep
        return check

    def test_off_outside_lineage4_and_without_gen(self):
        self.assertIsNone(C.gate(self.tmp / "smoke-x", 1))
        self.assertIsNone(C.gate(self.run_dir, None))
        with mock.patch.dict(os.environ, {"JH_CONFORMANCE": "0"}):
            self.assertIsNone(C.gate(self.run_dir, 1))

    def test_once_per_generation_and_fail_closed(self):
        calls = []
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(C, "check", side_effect=lambda r, t, **k: (
                calls.append(t), self.fake(True)(r, t))[1]):
            os.environ.pop("JH_CONFORMANCE", None)
            self.assertTrue(C.gate(self.run_dir, 2, log=lambda *_: None, event=self.ev)["ok"])
            C.gate(self.run_dir, 2, log=lambda *_: None, event=self.ev)
        self.assertEqual(calls, ["gen-2"])
        self.assertEqual([e["ok"] for e in self.events], [True])
        with mock.patch.object(C, "check", side_effect=self.fake(False)):
            with self.assertRaises(RuntimeError):
                C.gate(self.run_dir, 3, log=lambda *_: None, event=self.ev)
        self.assertTrue((self.run_dir / C.FAILED).exists())
        self.assertIn("lineage lanes' lab", self.events[-1]["mismatches"][0])
        with self.assertRaises(RuntimeError):   # every later round refuses until an operator clears it
            C.gate(self.run_dir, 4, log=lambda *_: None)

    def test_checker_error_is_loud_not_fatal(self):
        logs = []
        with mock.patch.object(C, "check", side_effect=ValueError("boom")):
            rep = C.gate(self.run_dir, 5, log=logs.append, event=self.ev)
        self.assertIsNone(rep["ok"])
        self.assertIn("CHECK ERROR", logs[0])
        self.assertFalse((self.run_dir / C.FAILED).exists())


if __name__ == "__main__":
    unittest.main()
