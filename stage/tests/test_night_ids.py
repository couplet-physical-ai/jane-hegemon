"""era2-l11-gate-fix (review item 2; exam night_gate, lineage 11+): a stored night is addressed by its night id (the
original index of the library that scored it, `metrics.night_ids` on the stored rows), never by its place in the kept
list at repeat time. A D95 ruling written AFTER the stored rows were scored does not shift which library is re-scored for
which stored row, and does not void the generation by itself. The review's demonstration (scratch/era2-l11-gate-review/
test_d95_positions.py: positions [0, 1] re-scored libraries 1 and 2; positions [2, 3] exited) turned green here. Without
the key: no night_ids on any row (lineages 1-10 unchanged)."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

NG = {"sigma_n": 0.02}


class D95AfterTheFact(unittest.TestCase):
    def setUp(self):
        from stage import round as R
        self.R = R
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-d95-ids-"))
        self.run, self.cand = self.tmp / "lineage-t", self.tmp / "cand"
        (self.cand / "skills" / "crystallizer").mkdir(parents=True)
        (self.cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        self.exam = {**R.EXAM, "nights": 4, "reps": 2, "conditions": ["nominal"], "profiles": ["reg"],
                     "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000, "guard_base": 961000},
                     "seed_scheme": {"kind": "per-cell", "stride": 20}, "dev_on_reps": [0]}
        self.seen: list = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _go(self, exam, body):
        R = self.R
        real = R.arm

        def arm(*a, **kw):
            self.seen.append((a[9] if len(a) > 9 else kw.get("cache_name"), kw.get("night")))
            return real(*a, **kw)
        with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "LIBS", self.tmp / "libs"), mock.patch.object(R, "arm", arm):
            return body()

    def _spec(self, name, **kw):
        sf = self.tmp / f"{name}.json"
        sf.write_text(json.dumps({"scenarios": ["P4a/nominal/reg"], "reps": 2, **kw}))
        return sf

    def test_void_after_scoring_never_shifts_the_libraries(self):
        R = self.R
        exam = {**self.exam, "night_gate": NG}

        def body():
            R.do_round(self.run, "g0-seed", self.cand, True)
            stored = R.do_eval(self.run, "g0-seed", self.cand, "dev", "g0-dev", self._spec("g0"), True)
            self.assertEqual({tuple(r["metrics"]["night_ids"]) for r in stored}, {(0, 1, 2, 3)})
            # an operator voids night 0 AFTER the stored rows were taken (D95 ruling)
            (self.run / "rounds" / "g0-seed" / "night-void.json").write_text(json.dumps({"nights": {"0": {"reason": "rig"}}}))
            sids = stored[0]["metrics"]["night_ids"]
            out = {}
            for gen, pos in ((1, [0, 1]), (2, [2, 3])):   # the pack's request: stored positions and the ids they hold
                self.seen.clear()
                rows = R.do_eval(self.run, "g0-seed", self.cand, "dev", f"g{gen}-champ-repeat",
                                 self._spec(f"r{gen}", night_positions=pos, night_ids=[sids[p] for p in pos]), True)
                out[gen] = (sorted({n for _, n in self.seen}), rows)
            return out
        out = self._go(exam, body)
        self.assertEqual(out[1][0], [0, 1])   # stored nights 0 and 1 are libraries 0 and 1 (the review saw 1 and 2)
        self.assertEqual(out[2][0], [2, 3])   # positions [2, 3] no longer exit: no void by the ruling alone
        self.assertEqual({tuple(r["metrics"]["night_ids"]) for r in out[1][1]}, {(0, 1)})
        self.assertEqual({tuple(r["metrics"]["night_ids"]) for r in out[2][1]}, {(2, 3)})
        ev = [json.loads(x) for x in (self.run / "events.jsonl").read_text().splitlines()]
        self.assertTrue(any(e.get("event") == "night-void-after-stored" and e.get("nights") == [0] for e in ev))

    def test_a_candidates_own_void_counts_its_kept_nights_and_names_them(self):
        R = self.R
        exam = {**self.exam, "night_gate": NG}

        def body():
            R.do_round(self.run, "g1-cand", self.cand, True)
            (self.run / "rounds" / "g1-cand" / "night-void.json").write_text(json.dumps({"nights": {"1": {"reason": "rig"}}}))
            return R.do_eval(self.run, "g1-cand", self.cand, "dev", "g1-g1-cand-dev", self._spec("c"), True)
        rows = self._go(exam, body)
        self.assertEqual({tuple(r["metrics"]["night_ids"]) for r in rows}, {(0, 2, 3)})
        self.assertTrue(all(len(r["metrics"]["night_scores"]) == 3 for r in rows))

    def test_unknown_ids_refused(self):
        R = self.R
        exam = {**self.exam, "night_gate": NG}

        def body():
            R.do_round(self.run, "g0-seed", self.cand, True)
            for bad in ([4], [1, 1], []):
                with self.assertRaises(SystemExit):
                    R.do_eval(self.run, "g0-seed", self.cand, "dev", "g1-champ-repeat", self._spec("b", night_ids=bad), True)
        self._go(exam, body)

    def test_without_the_key_no_night_ids(self):
        R = self.R

        def body():
            R.do_round(self.run, "g0-seed", self.cand, True)
            return R.do_eval(self.run, "g0-seed", self.cand, "dev", "g0-dev", self._spec("g0"), True)
        rows = self._go({k: v for k, v in self.exam.items() if k != "night_gate"}, body)
        self.assertTrue(rows and all("night_ids" not in r["metrics"] for r in rows))


if __name__ == "__main__":
    unittest.main()
