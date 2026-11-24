"""D114 hand-over tool (lineages/lineage-10/d114-tools/handover.py): refuses while lineage 9 runs or our lanes run on a
box; with --apply moves both RTX PRO 6000 boxes jh-l1 -> jh-era2-pool6k (tag + state, the guard stays satisfied) and
writes launch-types.json; the dry run changes nothing."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path
from unittest import mock

from fleet import config, guard, state
from fleet.tests.fakes import FleetTest

TOOL = Path(__file__).resolve().parents[2] / "lineages/lineage-10/d114-tools/handover.py"


def load():
    spec = importlib.util.spec_from_file_location("d114_handover", TOOL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Handover(FleetTest):
    def setUp(self):
        super().setUp()
        self.m = load()
        ids = [self.own_box(campaign="jh-l1")["InstanceId"] for _ in range(2)]
        self.m.BOXES = {ids[0]: "jh-jh-l1-1", ids[1]: "jh-jh-l1-5"}
        self.ids = ids

    def fake_sh(self, l9="inactive", lanes=0):
        def sh(argv, t):
            if argv[:2] == ["systemctl", "--user"]:
                return subprocess.CompletedProcess(argv, 0, l9 + "\n", "")
            rows = [{"id": i, "capacity": {"lanes_ours": lanes}} for i in self.ids]
            return subprocess.CompletedProcess(argv, 0, json.dumps({"boxes": rows}), "")
        return sh

    def status(self, lanes):
        Path(self.tmp, "status.json").write_text(json.dumps({"boxes": [{"id": i, "capacity": {"lanes_ours": lanes}}
                                                                        for i in self.ids]}))

    def test_refused_while_lineage_9_runs_or_lanes_run(self):
        self.status(3)
        with mock.patch.object(self.m, "sh", self.fake_sh("active", 3)):
            self.assertEqual(self.m.main([]), 0)            # dry run: reports, changes nothing
            self.assertEqual(self.m.main(["--apply"]), 2)
        st = state.load()
        self.assertEqual({st["boxes"][i]["campaign"] for i in self.ids}, {"jh-l1"})
        self.assertFalse(Path(self.tmp, "launch-types.json").exists())
        with mock.patch.object(self.m, "sh", self.fake_sh("inactive", 1)):
            self.assertEqual(self.m.main(["--apply"]), 2)   # our lanes still on the boxes

    def test_apply_moves_both_boxes_and_writes_launch_types(self):
        Path(self.tmp, "launch-types.json").write_text(json.dumps({"jh-x": ["g7.8xlarge"]}))
        with mock.patch.object(self.m, "sh", self.fake_sh("inactive", 0)):
            self.assertEqual(self.m.main(["--apply"]), 0)
            self.assertEqual(self.m.main(["--apply"]), 0)   # idempotent
        st = state.load()
        self.assertEqual({st["boxes"][i]["campaign"] for i in self.ids}, {"jh-era2-pool6k"})
        for i in self.ids:
            raw = self.aws.instances[i][1]
            tags = {t["Key"]: t["Value"] for t in raw["Tags"]}
            self.assertEqual(tags[config.POOL_KEY], "jh-era2-pool6k")
            self.assertTrue(guard.may_touch(raw, st)[0])    # tag and state agree: still ours
        self.assertEqual(json.loads(Path(self.tmp, "launch-types.json").read_text()),
                         {"jh-x": ["g7.8xlarge"], "jh-l1": ["g7.8xlarge"]})
