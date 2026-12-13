"""scripts/night_reserve_report.py (S4 of the fair-night-lanes fix): on a fake lineage-12 world (stage/tests fake fleet),
a send under the reserve reads (i) PASS and (ii) PASS; the same send with the kill switch on (the g0 failure) reads
(i) MISS and (ii) MISS, with the lane wait visible."""
from __future__ import annotations

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import night_reserve_report as NRR  # noqa: E402

from stage import lanes  # noqa: E402
from stage.tests.test_night_reserve import Fleet, KOps  # noqa: E402


class Report(Fleet):
    def setUp(self):
        super().setUp()
        real = lanes.iso   # the lane events' timestamps on the test's clock (live: both are the wall clock)
        self.iso = mock.patch.object(lanes, "iso", lambda t=None: real(self.clock() if t is None else t))
        self.iso.start()

    def tearDown(self):
        self.iso.stop()
        super().tearDown()

    def world(self, off: bool) -> list[dict]:
        os.environ["JH_TIMING_EVENTS"] = "1"
        lanes.CELLS_PER_LANE = 1
        if off:
            self.cfg(off=True)
        else:
            self.cfg(lanes=16)
        self.night(0)
        boxes = self.pool_fleet()
        others = self.others(cells=40)
        for _ in range(2):
            for j in others:
                j.dispatch(boxes)
        ops = KOps(self.clock)
        reh = self.jr(self.rehearsal(12, jid="lineage-12-g1-cand-rehearse-0a0b0c0d", candidate="g1-cand",
                                     arm="rehearse-0a0b0c0d-new"), ops=ops)
        for i in range(40):
            reh.poll(boxes)
            reh.dispatch(boxes)
            if i == 10:   # the others' long cells (15-30 min at 480 Hz) end only now: their lanes free
                for j in others:
                    for n in list(j.lanes):
                        lanes.Ledger().release(n)
                    j.lanes.clear()
            self.tick()
            if all(c["status"] != "todo" for c in reh.cells.values()):
                break
        return NRR.report(self.run)

    def test_pass_under_the_reserve(self):
        rows = self.world(off=False)
        self.assertEqual(len(rows), 1)
        x = rows[0]
        self.assertEqual((x["arm"], x["cells"], x["n_pool"], x["r"], x["other_lanes"], x["free"]),
                         ("rehearse-0a0b0c0d-new", 12, 24, 16, 8, 16))
        self.assertTrue(x["i_pass"])
        self.assertTrue(x["ii_pass"])
        self.assertEqual(x["within_2min"], 1.0)
        out = io.StringIO()
        with redirect_stdout(out):
            NRR.main([str(self.run)])
        self.assertIn("(i)   non-night lanes on the rehearsal kind at the send 8 <= N-R 8", out.getvalue())
        self.assertIn("PASS", out.getvalue())
        self.assertNotIn("MISS", out.getvalue())

    def test_miss_with_the_kill_switch(self):
        rows = self.world(off=True)
        x = rows[0]
        self.assertFalse(x["i_pass"])            # the others held all 24 lanes at the send
        self.assertEqual(x["free"], 0)
        self.assertFalse(x["ii_pass"])           # the cells waited ~300 s for lanes to free
        self.assertGreater(x["gate_s"], 150)
        self.assertTrue(any("reserve OFF" in f for f in x["flags"]))
        self.assertTrue(any("free lanes for 12 cells" in f for f in x["flags"]))

    def test_no_records(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(NRR.main([str(self.run)]), 0)
        self.assertIn("no night-dispatch records", out.getvalue())
        self.assertEqual(json.loads(json.dumps(NRR.report(self.run))), [])


if __name__ == "__main__":
    unittest.main()
