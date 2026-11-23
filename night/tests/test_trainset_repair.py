"""D90 x night/trainset.py: a repaired train cell (graduated.tasks[TID].train_repair) passes the night's train-block
check with exactly its recorded seed; any other off-block seed of that scenario is still a leak (lineage 8 gen 0
crash-looped on LeakError for T458/v:jam/hard s940961 before this)."""
import json
import unittest
from pathlib import Path

from night import trainset as TS
from stage import firsttime as FT

REPO = Path(__file__).resolve().parents[2]


class TrainRepair(unittest.TestCase):
    def setUp(self):
        self.exam = json.loads((REPO / "pack" / "exams" / "lineage-8.json").read_text())

    def test_repaired_seed_passes_and_others_do_not(self):
        spec = FT.task_spec(self.exam, "T458")
        fix = spec["train_repair"]["v:jam/hard"]
        rep, ent = next((k, v) for k, v in fix.items() if v.get("seed") is not None)
        seed = int(ent["seed"])
        self.assertIsNone(TS.cell_problem({"scenario": "T458/v:jam/hard", "seed": seed}, self.exam))
        cells = FT.graduated_cells(self.exam, "train", ["T458/v:jam/hard"], lambda s: int(rep) + 1)
        self.assertIn(seed, [c["seed"] for c in cells])                       # what the day runs, the night accepts
        for c in cells:
            self.assertIsNone(TS.cell_problem({"scenario": c["scenario"], "seed": c["seed"]}, self.exam), c)
        self.assertIn("not in this task's train block",
                      TS.cell_problem({"scenario": "T458/v:jam/reg", "seed": seed}, self.exam) or "")   # other scenario
        self.assertIn("not in this task's train block",
                      TS.cell_problem({"scenario": "T458/v:jam/hard", "seed": seed + 1}, self.exam) or "")


if __name__ == "__main__":
    unittest.main()
