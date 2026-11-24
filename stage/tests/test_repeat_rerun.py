"""D113 rule 3 (lineage 10+, branch l10-gate-closed): the champion repeat's one rerun. A scenarios file with `cells`
("scenario#rep") makes stage.round eval run only those dev cells (off and on, every kept night) under its own tag; without
the key the champion re-score's arms are exactly as before (every lineage up to 9 never writes it)."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class RepeatRerunCells(unittest.TestCase):
    def _eval(self, cells):
        from stage import round as R
        tmp = Path(tempfile.mkdtemp(prefix="jh-rerun-cells-"))
        try:
            run, cand = tmp / "lineage-t", tmp / "cand"
            (cand / "skills" / "crystallizer").mkdir(parents=True)
            (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
            exam = {**R.EXAM, "nights": 2, "reps": 3, "conditions": ["nominal"], "profiles": ["reg", "hard"],
                    "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000, "guard_base": 961000},
                    "seed_scheme": {"kind": "per-cell", "stride": 20}, "dev_on_reps": [0]}
            sf = tmp / "scen.json"
            spec = {"scenarios": ["P4a/nominal/reg", "P4a/nominal/hard"], "reps": 3}
            if cells is not None:
                spec["cells"] = cells
            sf.write_text(json.dumps(spec))
            seen = []
            real = R.arm

            def arm(*a, **kw):
                seen.append((a[2], sorted(f"{c['scenario']}#{c['rep']}" for c in a[4])))
                return real(*a, **kw)
            with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "LIBS", tmp / "libs"), \
                    mock.patch.object(R, "arm", arm):
                R.do_round(run, "g0-seed", cand, True)
                seen.clear()
                rows = R.do_eval(run, "g0-seed", cand, "dev", "g1-champ-repeat-r1" if cells is not None else "g1-champ-repeat",
                                 sf, True)
            return rows, seen
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_cells_key_runs_only_those_cells(self):
        rows, seen = self._eval(["P4a/nominal/hard#2", "P4a/nominal/reg#0"])
        self.assertEqual(sorted(f"{r['scenarioId']}#{r['rep']}" for r in rows), ["P4a/nominal/hard#2", "P4a/nominal/reg#0"])
        off = [c for p, c in seen if p.endswith("-off")]
        on = [c for p, c in seen if p.endswith("-on")]
        self.assertEqual(off, [["P4a/nominal/hard#2", "P4a/nominal/reg#0"]] * 2)   # both nights
        self.assertEqual(on, [["P4a/nominal/reg#0"]] * 2)                           # rep 0 is the only L2-on rep

    def test_no_on_cell_left_no_on_arm(self):
        rows, seen = self._eval(["P4a/nominal/hard#2"])
        self.assertEqual([p for p, _ in seen], ["g1-champ-repeat-r1-off", "g1-champ-repeat-r1-off"])
        self.assertEqual(len(rows), 1)

    def test_without_the_key_every_cell_as_before(self):
        rows, seen = self._eval(None)
        self.assertEqual(len(rows), 6)
        self.assertEqual(sorted(p for p, _ in seen), ["g1-champ-repeat-off"] * 2 + ["g1-champ-repeat-on"] * 2)
        self.assertTrue(all(len(c) == 6 for p, c in seen if p.endswith("-off")))


if __name__ == "__main__":
    unittest.main()
