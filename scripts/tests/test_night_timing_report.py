"""scripts/night_timing.py (jh-l12-basefill, overseer 18:00Z item C): the per-arm table of night.json `timing`.

    timeout 60 python3 -m unittest discover -s scripts/tests -p test_night_timing_report.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "night_timing.py"


def night(run: Path, rid: str, timing: dict | None, shipped: bool = True) -> None:
    d = run / "rounds" / rid / "night"
    d.mkdir(parents=True)
    (d / "night.json").write_text(json.dumps({"shipped": shipped, "wall_s": 5400, **({"timing": timing} if timing else {})}))


class Table(unittest.TestCase):
    def test_per_arm(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-nt-"))
        try:
            run = tmp / "lineage-t"
            reh = {"n": 1, "status": "ok", "first_pass_done_min": 52.3, "repeats_done_min": 88.1,
                   "first_pass": {"orders": 76, "done": 76, "cut": 0},
                   "repeats": {"orders": 19, "cells": 76, "done": 70, "cut": 6, "skipped_orders": 0}}
            t = {"finish_min": 90.0, "deciding_rehearsal": 1, "rehearsals": [reh, {"n": 2, "status": "refused"}]}
            night(run, "g0-champ", t)
            night(run, "g0-champ.n1", None, shipped=False)
            night(run, "g1-cand", t)
            night(run, "g1-null", t)
            (run / "rounds" / "g1-null" / "null-candidate.json").write_text("{}")
            out = subprocess.run([sys.executable, str(SCRIPT), str(run)], capture_output=True, text=True, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            text = out.stdout
            self.assertEqual([x for x in text.splitlines() if x.startswith("## ")],
                             ["## candidate", "## champion_g0", "## null"])
            self.assertIn("g0-champ  0  90.0  True  1  #1 ok fp 76/76 @52.3, rep 70/76 @88.1, cut 6, skipped 0; #2 refused",
                          text)
            self.assertIn("g0-champ  1  90.0  False  -  -", text)   # a night recorded before the field: wall_s only
            js = json.loads(subprocess.run([sys.executable, str(SCRIPT), str(run), "--json"], capture_output=True,
                                           text=True, timeout=60).stdout)
            self.assertEqual([(x["arm"], x["round"], x["night"]) for x in js],
                             [("candidate", "g1-cand", 0), ("champion_g0", "g0-champ", 0), ("champion_g0", "g0-champ", 1),
                              ("null", "g1-null", 0)])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
