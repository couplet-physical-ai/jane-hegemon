"""tasks/kit/gates/batchrun.py: the gate-batch runner's offline parts (cell plan, CLI); no box."""
import unittest

from tasks.kit.gates import batchrun as BR
from tasks.kit.gates import rategate as RG
from ci import withheld as WH


class BatchRunTest(unittest.TestCase):
    def test_cell_plan_one_episode_per_offset(self):
        WH.require_withheld("tasks/T1316/isaac", "generated Isaac USD of T1316")
        specs = BR.plan_cells("T1316/nominal:16+17,T1316/v:stale:16", "reg")
        self.assertEqual(len(specs), 3)
        seeds = [s.get("seed") for s in specs]
        self.assertEqual(len(set(seeds)), 3)

    def test_cli_rates_are_the_gate_rates(self):
        ap_err = None
        try:
            BR.main(["start", "x", "--cells", "T1316/nominal:16", "--physics-hz", "500"])
        except SystemExit as e:   # argparse refuses a rate outside rategate.GATE_RATES before any box call
            ap_err = e.code
        self.assertEqual(ap_err, 2)
        self.assertIn(960, RG.GATE_RATES)


if __name__ == "__main__":
    unittest.main()
