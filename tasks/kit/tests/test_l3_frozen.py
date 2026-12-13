"""Lineage 3's first-time dev tasks stay byte-identical under any later kit change (ft-tasks-l4, lineage 4's batch).

The kit (tasks/kit) is shared by every lineage's tasks. Lineage 3 runs pinned to its own checkout, but its dev tasks
(T302, T306) are also on main and graduate into lineage 4's known set, so a kit change for lineage 4's tasks must not
change one byte of what their episodes run: the episode specs (`base_episode`, every condition x profile x offset
0..19), the per-episode Isaac stage text (`tasks.kit.stage.stage_text`) and the committed setting layer / package files.
The golden digests were taken on origin/main 1c1a2b0 (Nov 18 2026), before any lineage-4 kit change. (T017 and T026 are
sealed in the Vault as lineage 3's first-time held-out tasks; they are not in this checkout.)
"""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import tasks.kit as K
from tasks.kit import stage as KS
from ci import withheld as WH

ROOT = Path(__file__).resolve().parents[2]          # tasks/
GOLDEN = {
    "T302": {"specs": "d5a7951400cf30caa3c025cc059745b8b0b6f897bc25075648bfeb07225716ce",
             "stage": "391eb46c0aad494b75b922ba99613d5813a42009ee9cf88a81794c8cb3e03b1f",
             "isaac": "e8342789bfdb85effbd03c61c74064534d111b75cf138ecefbd77a32c386ac3c",
             "task_json": "0a9da1d9a7c9f8f1fa9f967478c47c570d3bb6e76f751ad71ca132b765aa1a67",
             "scene_orb": "2ae8500eef817de32cc84cdc4a91e51761a45f7b75f467b375811f1a6e5d1153"},
    "T306": {"specs": "74dacdd4db1f318132e6d3c08998677b18c1e89424a17ab7582339eca103bfab",
             "stage": "31cd602321bd43437fc50ec0da7caf4804629e0f1cce89cd1e3f1996ac2eafb9",
             "isaac": "40a59df5bf5a8d5745ce8cbddf1afc99253b97528189272b438b950d3769b7cd",
             "task_json": "16049be126512424fbd36f4893d312af9a3905c27306c820a47558ccbe91f0fa",
             "scene_orb": "1f542cb27c77eda7e835ce6fd4bd4895e0bfe0242bec26f87516f2ed46bc3472"},
}
LAB_STAGE = ('#usda 1.0\n(\n    customLayerData = {\n        dictionary renderSettings = {\n'
             '            double "rtx:post:tonemap:fNumber" = 5\n        }\n    }\n)\ndef Xform "World"\n{\n'
             '    def PhysicsScene "PhysicsScene" (\n        prepend apiSchemas = ["PhysxSceneAPI"]\n    )\n    {\n'
             '        custom bool physxScene:enableGPUDynamics = 1\n    }\n}\n')


class LineageThreeTasksUnchanged(unittest.TestCase):
    def cells(self, td: Path):
        t = K.load(td)
        for c in t["conditions"]:
            for p in t["profiles"]:
                for off in range(20):
                    yield t, K.base_episode(td, c, p, K.seed_for(t, c, p, off))

    def test_episode_specs_and_stages_byte_identical(self):
        with tempfile.TemporaryDirectory() as d:
            lab = Path(d) / "lab"
            (lab / "scenes/stage").mkdir(parents=True)
            (lab / "robots").mkdir()
            (lab / "robots/openyam_cell.usda").write_text("#usda 1.0\n")
            (lab / KS.LAB_STAGE).write_text(LAB_STAGE)
            seen = 0
            for tid, g in GOLDEN.items():
                td = ROOT / tid
                if not td.is_dir():   # graduated / moved later: nothing left to protect here
                    continue
                if WH.subtest_skip(self, WH.isaac_reason(td, dressed_only=False), task=tid):
                    seen += 1
                    continue
                seen += 1
                hs, ht = hashlib.sha256(), hashlib.sha256()
                setting = td / "isaac" / "setting.usda"
                for t, s in self.cells(td):
                    hs.update(json.dumps(s, sort_keys=True).encode())
                    txt = KS.stage_text(t, setting, s["params"]["kit"], lab)
                    ht.update(txt.replace(str(lab.resolve()), "LAB").replace(str(setting.resolve()), "SETTING").encode())
                self.assertEqual(hs.hexdigest(), g["specs"], f"{tid}: base_episode specs changed")
                self.assertEqual(ht.hexdigest(), g["stage"], f"{tid}: episode stage text changed")
                self.assertEqual(K.file_sha(setting), g["isaac"], f"{tid}: setting layer changed")
                self.assertEqual(K.file_sha(td / "task.json"), g["task_json"], f"{tid}: task.json changed")
                self.assertEqual(K.file_sha(td / "scene.orb"), g["scene_orb"], f"{tid}: scene.orb changed")
            self.assertGreater(seen, 0, "no lineage-3 dev task package found")


if __name__ == "__main__":
    unittest.main()
