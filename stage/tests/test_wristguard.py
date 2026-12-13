"""stage/wristguard.py: the lab wrist guard's counts in rows, per arm and per night (report-only)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from stage import wristguard as WGD


def _res(fired_r=0, fires=None):
    return {"valid": True, "wrist_guard": {
        "mode": "on", "tol": "wristguard-tolerance.md v1", "on": True, "samples": 900,
        "arms": {"left": {"checked": 880, "unchecked": 20, "fired": 0, "unchecked_reasons": {"qdd_arm": 20},
                          "max_dF_N": 1.2, "fire_windows": 0, "fires": []},
                 "right": {"checked": 850, "unchecked": 50, "fired": fired_r, "unchecked_reasons": {"arm_contact": 50},
                           "max_dF_N": 30.0 if fired_r else 1.0, "fire_windows": len(fires or []), "fires": fires or []}},
        "instruments": {"wipe:bench": {"checked": 100, "unchecked": 5, "fired": 0}}}}


class Row(unittest.TestCase):
    def test_absent_without_guard(self):
        self.assertIsNone(WGD.row(None, {"valid": True}))

    def test_compact(self):
        r = WGD.row(None, _res(3, [{"t0": 1.0, "t1": 1.1, "n": 3, "regime": "quiet", "dF": 30.0}]))
        self.assertEqual(r["arms"]["right"]["fired"], 3)
        self.assertEqual(r["arms"]["left"]["unchecked_reasons"], {"qdd_arm": 20})
        self.assertEqual(r["instruments"]["wipe:bench"]["checked"], 100)

    def test_error_answer(self):
        self.assertIn("error", WGD.row(None, {"wrist_guard": {"on": None, "error": "boom"}}))

    def test_reads_result_json(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "result.json").write_text(json.dumps(_res()))
            self.assertEqual(WGD.row(Path(d), None)["arms"]["left"]["checked"], 880)


class Reports(unittest.TestCase):
    def test_summarize_and_night(self):
        rows = [{"cell_key": "a", WGD.KEY: WGD.row(None, _res())},
                {"cell_key": "b", WGD.KEY: WGD.row(None, _res(2, [{"t0": 3.0, "t1": 3.0, "n": 2, "regime": "moving", "dF": 9.0}]))},
                {"cell_key": "c"}]
        s = WGD.summarize(rows)
        self.assertEqual(s["total"]["episodes"], 2)
        self.assertEqual(s["by_robot_arm"]["right"]["fired"], 2)
        self.assertEqual(s["by_robot_arm"]["right"]["fire_episodes"], 1)
        self.assertEqual(s["by_robot_arm"]["left"]["checked"], 1760)
        self.assertEqual(s["fires"][0]["cell"], "b")
        self.assertEqual(s["instruments"]["wipe:bench"]["checked"], 200)
        with tempfile.TemporaryDirectory() as d:
            p, n = WGD.write_arm(Path(d), "cand1", "dev", {"night": 1}, rows)
            WGD.write_arm(Path(d), "null", "dev", {"night": 1}, rows[:1])
            night = json.loads(n.read_text())
            self.assertEqual(n.name, "wrist-guard-night1.json")
            self.assertEqual(night["by_experimental_arm"]["cand1"]["by_robot_arm"]["right"]["fired"], 2)
            self.assertEqual(night["by_robot_arm"]["right"]["fired"], 2)
            self.assertEqual(night["total"]["episodes"], 3)
            self.assertIsNone(WGD.write_arm(Path(d), "cand1", "x", {}, [{"cell_key": "z"}]))   # no field: no file

    def test_contact_phase(self):
        """Hegemon 18:50Z: contact-phase counts (lab db75911+) are carried and summed; older answers sum 0."""
        r = _res()
        r["wrist_guard"]["arms"]["right"]["contact"] = {"checked": 300, "unchecked": 100, "fired": 1,
                                                        "unchecked_reasons": {"cond": 100}}
        rows = [{"cell_key": "a", WGD.KEY: WGD.row(None, r)}, {"cell_key": "b", WGD.KEY: WGD.row(None, _res())}]
        self.assertEqual(rows[0][WGD.KEY]["arms"]["right"]["contact"]["unchecked"], 100)
        self.assertNotIn("contact", rows[1][WGD.KEY]["arms"]["right"])
        s = WGD.summarize(rows)
        self.assertEqual((s["by_robot_arm"]["right"]["contact_checked"], s["by_robot_arm"]["right"]["contact_unchecked"]), (300, 100))
        self.assertEqual(s["total"]["contact_fired"], 1)
        self.assertEqual(s["contact_unchecked_reasons"], {"cond": 100})
        with tempfile.TemporaryDirectory() as d:
            _, n = WGD.write_arm(Path(d), "cand1", "dev", {"night": 2}, rows)
            self.assertEqual(json.loads(n.read_text())["by_robot_arm"]["right"]["contact_unchecked"], 100)


if __name__ == "__main__":
    unittest.main()
