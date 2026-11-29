"""tools/outcomeparts.py (jh-l12-outcomeparts): every body a task's verdict reads vs stage/deepflag.py's outcome parts, per
package, with a counts-only --aggregate for sealed packages (no task id, prop, check name, condition or path printed)."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))
import outcomeparts as OP  # noqa: E402

SECRET = ("T9971", "zzqdrawer", "zzqcarton", "zzqcabinet", "v:zzqcond", "zzq_open", "zzqlid", "zzqflap", "zzqtub")


def pkg(root: Path, tid: str, task: dict, gt: str = "from tasks.kit.gt import score  # noqa: F401\n") -> None:
    d = root / tid
    d.mkdir(parents=True)
    (d / "task.json").write_text(json.dumps({"id": tid, "gt": f"tasks.{tid}.gt:score", **task}))
    (d / "gt.py").write_text(gt)


class OutcomeParts(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-outcomeparts-"))
        pkg(self.tmp, "T9971", {
            "articulated": [{"id": "zzqcabinet", "body": "zzqdrawer", "joint": "slide"}],
            "layout": {"items": {"zzqdrawer": {}, "zzqcarton": {}}, "conditions": {"v:zzqcond": {"items": {}}}},
            "gt_cfg": {"checks": [{"name": "zzq_open", "kind": "joint", "machine": "zzqcabinet", "joint": "slide", "min": 0.05},
                                  {"name": "c", "kind": "at_rest", "object": "zzqcarton", "conditions": ["v:zzqcond"]}]}})
        pkg(self.tmp, "T9972", {
            "latch_lid": {"names": {"tub": "zzqtub", "lid": "zzqlid", "front": "zzqflap", "back": "zzqflap2"}},
            "layout": {"items": {"zzqtub": {}, "zzqlid": {}, "zzqflap": {}, "zzqflap2": {}}},
            "gt_cfg": {"checks": [{"name": "r", "kind": "released", "object": "zzqlid"}],
                       "end_state": {"lid": "zzqlid", "body": "zzqtub"}, "robot_touch": {"pad_offset_m": 0.003}}},
            gt="from tasks.kit.gt import score as kit_score\n\ndef score(bench, meta, kit=None, track=None):\n    return kit_score(bench, meta)\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *args) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = OP.main(["--packages", str(self.tmp), *args])
        return rc, buf.getvalue()

    def test_this_deepflag_covers_every_read_body(self):
        agg, log = OP.run(self.tmp, OP.load_deepflag(None))
        self.assertEqual((agg["packages"], agg["with_gap"], agg["with_over"], agg["not_modelled"]), (2, 0, 0, 0))
        self.assertEqual({x["task"]: x["module"] for x in log}, {"T9971": "tasks.kit.gt", "T9972": "own"})

    def test_a_deepflag_missing_a_read_body_is_a_gap(self):
        DF = OP.load_deepflag(None)
        real_mp, real_jp = DF.machine_parts, DF._judge_parts
        try:   # ef39f20f's behaviour: the machine id as the part name, no robot_touch parts
            DF.machine_parts = lambda task, mid, kind: ({mid}, set())
            DF._judge_parts = lambda task, gc: [x for x in real_jp(task, gc) if x[0] != "robot_touch"]
            agg, log = OP.run(self.tmp, DF)
        finally:
            DF.machine_parts, DF._judge_parts = real_mp, real_jp
        self.assertEqual(agg["with_gap"], 2)
        self.assertIn(("joint", "setting"), agg["gaps"])
        self.assertIn(("robot_touch", "robot"), agg["gaps"])
        self.assertIn(("robot_touch", "robot"), agg["gaps"])   # the flaps are read against the robot only (09:40Z)

    def test_aggregate_prints_counts_only(self):
        rc, out = self.run_cli("--aggregate")
        self.assertEqual(rc, 0)
        self.assertIn("packages: 2", out)
        for s in SECRET + ("T9972", str(self.tmp)):
            self.assertNotIn(s, out)
        rc, out = self.run_cli("--aggregate", "--json", str(self.tmp / "x.json"))
        self.assertEqual(rc, 2)
        self.assertFalse((self.tmp / "x.json").exists())

    def test_aggregate_failure_names_nothing(self):
        (self.tmp / "T9973").mkdir()
        (self.tmp / "T9973" / "task.json").write_text("{not json zzqdrawer")
        rc, out = self.run_cli("--aggregate")
        self.assertIn("unreadable 1", out)
        self.assertNotIn("T9973", out)
        self.assertNotIn("zzq", out)

    def test_public_tasks_have_no_gap(self):
        tasks = REPO / "tasks"
        if not any(tasks.glob("T*/task.json")):
            self.skipTest("no public task packages in this checkout")
        agg, _ = OP.run(tasks, OP.load_deepflag(None))
        self.assertGreater(agg["packages"], 100)
        self.assertEqual((agg["with_gap"], agg["with_over"], agg["unreadable"]), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
