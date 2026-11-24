"""D122 item 4 (exam lean_nights {on_nights}, lineage 11+; worker era2-l11-gate): help-on dev cells only on the exam's
on-nights, a row's help-on metrics the mean over those nights, the champion re-score likewise. Without the key every
night's help-on arm runs, exactly as before."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class LeanNights(unittest.TestCase):
    def _round(self, lean):
        from stage import round as R
        tmp = Path(tempfile.mkdtemp(prefix="jh-lean-"))
        try:
            run, cand = tmp / "lineage-t", tmp / "cand"
            (cand / "skills" / "crystallizer").mkdir(parents=True)
            (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
            exam = {**R.EXAM, "nights": 4, "reps": 2, "conditions": ["nominal"], "profiles": ["reg", "hard"],
                    "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000, "guard_base": 961000},
                    "seed_scheme": {"kind": "per-cell", "stride": 20}, "dev_on_reps": [0]}
            if lean is not None:
                exam["lean_nights"] = {"on_nights": lean}
            seen = []
            real = R.arm

            def arm(*a, **kw):
                seen.append((a[9] if len(a) > 9 else kw.get("cache_name")) or a[2])
                return real(*a, **kw)
            with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "LIBS", tmp / "libs"), mock.patch.object(R, "arm", arm):
                R.do_round(run, "g0-seed", cand, True)
                sf = tmp / "scen.json"
                sf.write_text(json.dumps({"scenarios": ["P4a/nominal/reg", "P4a/nominal/hard"], "reps": 2}))
                rows = R.do_eval(run, "g0-seed", cand, "dev", "g0-dev", sf, True)
                n_round = list(seen)
                seen.clear()
                sf.write_text(json.dumps({"scenarios": ["P4a/nominal/reg", "P4a/nominal/hard"], "reps": 2, "night_positions": [1, 3]}))
                rep = R.do_eval(run, "g0-seed", cand, "dev", "g1-champ-repeat", sf, True)
            return rows, rep, n_round, list(seen)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_without_the_key_every_night_runs_help_on(self):
        rows, rep, arms, rarms = self._round(None)
        self.assertEqual(sum(1 for a in arms if a and str(a).startswith("dev-on")), 4)
        self.assertTrue(all("success_on" in r["metrics"] for r in rows if r["valid"] and r["rep"] == 0))
        self.assertEqual(sorted(a for a in rarms if "-on" in str(a)), ["g1-champ-repeat-on-n1", "g1-champ-repeat-on-n3"])

    def test_lean_runs_help_on_on_two_nights_and_keeps_the_metric(self):
        rows, rep, arms, rarms = self._round([0, 1])
        self.assertEqual(sorted(str(a) for a in arms if a and str(a).startswith("dev-on")), ["dev-on", "dev-on-n1"])
        self.assertEqual(sum(1 for a in arms if a and str(a).startswith("dev-off")), 4)
        on = [r for r in rows if r["valid"] and r["rep"] == 0]
        self.assertTrue(on and all("success_on" in r["metrics"] for r in on))
        self.assertTrue(all(len(r["metrics"]["night_scores"]) == 4 for r in rows))
        # the re-score of stored libraries 1 and 3: help-on only for library 1 (an on-night)
        self.assertEqual(sorted(a for a in rarms if "-on" in str(a)), ["g1-champ-repeat-on-n1"])


if __name__ == "__main__":
    unittest.main()
