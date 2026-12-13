"""R2-AS4-S2 v3: the completion step on the v3 rules (astra-g4-static-completeness-v2.md points 2-3; gate4-fable.md
"Static completeness v2" faults 1-2 and Fable's condition):

  - a real apparatus time-out (tasks/kit/wallbatch.mark: slow sim, stall watchdog), a real two-detail blow-up check
    that could not run (stage/blowupcheck.scan -> stage/lanes.build_row) and an "infra: " error text with "; " get the
    one more scored attempt (v2: classed ambiguous, 0 re-runs);
  - a duplicate or conflicting lane row on any night is never re-run (and the final names it), while a missing row on
    the same arm still is;
  - the record, the report and the driver's Ended line count the re-runs per code family.
"""
from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from stage import sealedcomplete as SCOMP
from stage.tests.test_sealed_completion import Base, Row, lane_row
from stage.tests.test_static_complete import CH, REPO, SE
from stage.tests.test_static_complete_v3 import real_row


class V3Base(Base):
    def fake_arm(self, run, cand_id, phase, split, cells, lib, l2_on, cand_dir, fake, cache_name=None, night=None,
                 job_extra=None, **kw):
        """As Base.fake_arm, and a fault may be a whole REAL lane row (dict) of that cell."""
        cache = run / "rounds" / cand_id / "arms" / f"{cache_name}.json"
        if cache.exists():
            return [Row(r) for r in json.loads(cache.read_text())]
        k = int(night or 0)
        self.calls.append({"cand": cand_id, "arm": cache_name, "night": k, "lib": str(lib), "job_extra": job_extra,
                           "cells": [(c["scenario"], c["rep"], c["seed"]) for c in cells]})
        rows = []
        for c in cells:
            seq = self.faults.get((cand_id, k, c["scenario"], c["rep"]))
            v = seq.pop(0) if seq else True
            if seq is not None and not seq:
                self.faults.pop((cand_id, k, c["scenario"], c["rep"]))
            if isinstance(v, dict):
                rows.append(Row(v))
                continue
            valid, why = (False, v[1]) if isinstance(v, tuple) else (v, None)   # (False, reason): an invalid row's code
            rows.append(lane_row(c, valid, why))
        extra = getattr(self, "extra", {}).get((cand_id, cache_name))
        if extra:
            rows = extra(rows)
        cache.write_text(json.dumps(rows))
        return rows


class V3RealProducersRerun(V3Base):
    def test_each_real_apparatus_producer_gets_its_one_more_attempt(self):
        for kind in ("slow", "stall", "scan", "infra"):
            c = self.cells[0]
            row = real_row(self.tmp, c, kind)
            self.assertIn("; ", row["invalid_reason"])
            self.faults[("champ", 1, c["scenario"], 0)] = [row, True]
            self.run_final()
            rr = self.reruns()
            self.assertEqual([(x["night"], x["cells"]) for x in rr], [(1, [(c["scenario"], 0, c["seed"])])], kind)
            self.assertNotIn("incomplete", self.seed_line(), kind)
            rec = json.loads((self.run_dir / "heldout" / f"completion-{CH}.json").read_text())
            want = {"slow": "timed out (apparatus)", "stall": "timed out (apparatus)",
                    "scan": "apparatus: blow-up check could not run", "infra": "infra"}[kind]
            self.assertEqual(rec["by_family"], {want: 1}, kind)
            keep = self.tmp
            self.setUp()
            shutil.rmtree(keep, ignore_errors=True)

    def test_still_invalid_after_the_rerun_is_apparatus(self):
        c = self.cells[3]
        self.faults[("seed", 2, c["scenario"], 3)] = [real_row(self.tmp, c, "stall"), real_row(self.tmp, c, "slow")]
        self.run_final()
        self.assertEqual(len(self.reruns()), 1)
        self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells), apparatus |", self.seed_line())

    def test_an_ambiguous_real_row_is_not_rerun(self):
        c = self.cells[0]
        self.faults[("champ", 1, c["scenario"], 0)] = [real_row(self.tmp, c, "blowup"), True]
        self.run_final()
        self.assertEqual(self.reruns(), [])
        self.assertIn("final incomplete (63 of 64 paired cells), ambiguous 1", self.seed_line())

    def test_decide_reads_the_structural_cause(self):
        c = self.cells[0]
        row = real_row(self.tmp, c, "slow")
        per = [[lane_row(x, True) for x in self.cells] for _ in range(2)]
        per[1] = [Row(row) if (x["scenario"], x["rep"]) == (c["scenario"], 0) else r for x, r in zip(self.cells, per[1])]
        self.assertEqual([len(p) for p in SCOMP.decide(self.cells, per)], [0, 1])
        per[1][0] = Row({**row, "timed_out_cause": "unattributed"})        # text and structure disagree: never
        self.assertEqual([len(p) for p in SCOMP.decide(self.cells, per)], [0, 0])


class V3DuplicatesNeverRerun(V3Base):
    def test_duplicate_on_night_1_is_not_rerun_and_is_named(self):
        dup = self.cells[1]
        self.extra = {("champ", f"{CH}-n1"): lambda rows: rows + [Row(dict(rows[1]))]}   # 65 lane rows on night 1
        self.run_final()
        self.assertEqual(self.reruns(), [])
        self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells; 1 duplicate row), ambiguous 1",
                      self.seed_line())
        self.assertNotIn(dup["scenario"] + "#1", json.dumps(self.calls[3:]))

    def test_invalid_duplicate_copy_is_not_rerun_but_a_missing_row_is(self):
        gone = self.cells[9]
        self.extra = {("champ", f"{CH}-n1"): lambda rows: rows + [Row({**rows[2], "valid": False,
                                                                          "invalid_reason": "infra: x"})],
                      ("seed", f"{SE}-n2"): lambda rows: [r for r in rows if (r["scenario"], r["rep"]) != (gone["scenario"], 1)]}
        self.run_final()
        self.assertEqual([(c["cand"], c["night"], c["cells"]) for c in self.reruns()],
                         [("seed", 2, [(gone["scenario"], 1, gone["seed"])])])
        self.assertIn("(63 of 64 paired cells; 1 duplicate row), ambiguous 1", self.seed_line())
        self.assertEqual(SCOMP.report(self.run_dir)["by_family"], {"missing row": 1})

    def test_conflicting_seed_is_not_rerun(self):
        c = self.cells[4]
        self.faults[("champ", 0, c["scenario"], 0)] = [{**lane_row(c, False), "seed": 123}, True]
        self.run_final()
        self.assertEqual(self.reruns(), [])
        self.assertIn("(63 of 64 paired cells; 1 conflicting row), ambiguous 1", self.seed_line())


class V3FamilyReport(V3Base):
    def test_counts_per_family_in_record_report_and_ended_line(self):
        self.faults[("champ", 0, self.cells[0]["scenario"], 0)] = [(False, "lost 3 times (spot)"), True]
        self.faults[("champ", 1, self.cells[1]["scenario"], 1)] = [(False, "jane unreachable: 2 realtime call(s), none "
                                                                           "answered"), True]
        self.faults[("seed", 2, self.cells[2]["scenario"], 2)] = [(False, "jane unreachable: 1 realtime call(s), none "
                                                                          "answered"), False]
        self.run_final()
        rep = SCOMP.report(self.run_dir)
        self.assertEqual(rep["by_family"], {"jane unreachable": 2, "lost N times": 1})
        self.assertEqual(rep["arms"][SE]["by_family"], {"jane unreachable": 1})
        import importlib.util
        import sys
        sys.path.insert(0, str(REPO / "scripts"))
        try:
            spec = importlib.util.spec_from_file_location("lineages_sc3b", REPO / "scripts" / "lineages.py")
            L = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(L)
        finally:
            sys.path.remove(str(REPO / "scripts"))
        sc = L.sealed_completion_report(self.run_dir)
        self.assertEqual(sc["by_family"], {"jane unreachable": 2, "lost N times": 1})
        self.assertIn("re-runs by code family: jane unreachable 2, lost N times 1.", L.sealed_completion_line(sc))


if __name__ == "__main__":
    unittest.main()
