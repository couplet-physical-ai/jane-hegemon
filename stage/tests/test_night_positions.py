"""D122 (exam night_gate, lineage 11+; worker era2-l11-gate): the champion repeat re-scores only the stored libraries the
pack names in its scenarios file (`night_positions`, indexes into the round's kept libraries, rotating with the
generation). Without the key the re-score runs every kept library, exactly as before (no lineage up to 10 writes it)."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class NightPositions(unittest.TestCase):
    def _eval(self, positions, cells=None):
        from stage import round as R
        tmp = Path(tempfile.mkdtemp(prefix="jh-night-pos-"))
        try:
            run, cand = tmp / "lineage-t", tmp / "cand"
            (cand / "skills" / "crystallizer").mkdir(parents=True)
            (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
            exam = {**R.EXAM, "nights": 4, "reps": 2, "conditions": ["nominal"], "profiles": ["reg"],
                    "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000, "guard_base": 961000},
                    "seed_scheme": {"kind": "per-cell", "stride": 20}, "dev_on_reps": [0]}
            sf = tmp / "scen.json"
            spec = {"scenarios": ["P4a/nominal/reg"], "reps": 2}
            if positions is not None:
                spec["night_positions"] = positions
            if cells is not None:
                spec["cells"] = cells
            sf.write_text(json.dumps(spec))
            seen = []
            real = R.arm

            def arm(*a, **kw):
                seen.append((a[9] if len(a) > 9 else kw.get("cache_name"), kw.get("night")))
                return real(*a, **kw)
            with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "LIBS", tmp / "libs"), \
                    mock.patch.object(R, "arm", arm):
                R.do_round(run, "g0-seed", cand, True)
                seen.clear()
                rows = R.do_eval(run, "g0-seed", cand, "dev", "g1-champ-repeat" if cells is None else "g1-champ-repeat-r1", sf, True)
            return rows, seen
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_positions_score_only_those_libraries(self):
        rows, seen = self._eval([3, 1])
        self.assertEqual(sorted(seen), sorted([("g1-champ-repeat-off-n3", 3), ("g1-champ-repeat-on-n3", 3),
                                               ("g1-champ-repeat-off-n1", 1), ("g1-champ-repeat-on-n1", 1)]))
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["metrics"]["nights"] == 2 and len(r["metrics"]["night_scores"]) == 2 for r in rows))

    def test_positions_with_the_rerun_cells(self):
        rows, seen = self._eval([0, 2], cells=["P4a/nominal/reg#1"])
        self.assertEqual(sorted(n for n, _ in seen), ["g1-champ-repeat-r1-off", "g1-champ-repeat-r1-off-n2"])
        self.assertEqual([f"{r['scenarioId']}#{r['rep']}" for r in rows], ["P4a/nominal/reg#1"])

    def test_bad_positions_refused(self):
        for bad in ([4], [1, 1], []):
            with self.assertRaises(SystemExit):
                self._eval(bad)

    def test_without_the_key_every_kept_library(self):
        rows, seen = self._eval(None)
        self.assertEqual(len(seen), 8)
        self.assertTrue(all(len(r["metrics"]["night_scores"]) == 4 for r in rows))


if __name__ == "__main__":
    unittest.main()
