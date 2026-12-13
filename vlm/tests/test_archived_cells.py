"""l10-vlm-cells: an older lineage's base-task train cell is judged for its train block on its OWN exam; against the
current exam only for its seed and whether its condition is kept (the D106 sweep's skew 1: scripts/era2.py step 1 cut
and re-indexed the kept pick-and-place conditions). Real exams: lineage 8 (21 conditions) and lineage 9 (6 kept)."""
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from night import trainset as TS
from stage import exam as EX
from stage import seedcheck as SC
from vault import core as VC
from vlm import data as D
from vlm import manifest as M
from vlm.tests import fixture as F

REPO = Path(__file__).resolve().parents[2]
L8 = json.loads((REPO / "pack/exams/lineage-8.json").read_text())
L9 = json.loads((REPO / "pack/exams/lineage-9.json").read_text())


def block(exam: dict, cond: str, prof: str) -> range:
    """The per-cell train block of (cond, prof) in `exam` (stage/exam.py's scheme, as night/trainset.cell_problem)."""
    stride = int(exam["seed_scheme"].get("stride", 20))
    base = int(exam["seeds"]["train_base"]) - int(exam["seeds"]["train_base"]) % stride
    i = exam["conditions"].index(cond) * len(exam["profiles"]) + exam["profiles"].index(prof)
    return range(base + stride * i, base + stride * (i + 1))


class ArchivedCellTest(unittest.TestCase):
    def test_kept_condition_comes_back_on_its_own_block(self):
        for cond in L9["conditions"]:
            for prof in L9["profiles"]:
                seed = block(L8, cond, prof)[0]
                c = {"scenario": f"P4a/{cond}/{prof}", "seed": seed}
                self.assertIsNone(TS.cell_problem(c, L8), c)
                self.assertIsNone(M.archived_cell_problem(c, L9, L8), c)
                if cond != "nominal":   # the re-index: every kept condition but nominal moved block
                    self.assertIn("train block", TS.cell_problem(c, L9) or "", c)

    def test_cut_condition_stays_refused(self):
        for cond in set(L8["conditions"]) - set(L9["conditions"]):
            c = {"scenario": f"P4a/{cond}/reg", "seed": block(L8, cond, "reg")[0]}
            self.assertIsNone(TS.cell_problem(c, L8))
            self.assertIn("not a known scenario", M.archived_cell_problem(c, L9, L8), c)

    def test_own_block_is_still_required(self):
        # a seed in neither exam's block for its scenario: refused, and the own exam's reason is given
        s = block(L9, "v1:nudge_boat", "reg")[0]
        self.assertNotIn(s, block(L8, "v1:pose_far", "reg"))
        c = {"scenario": "P4a/v1:pose_far/reg", "seed": s}
        self.assertIsNotNone(TS.cell_problem(c, L9))
        self.assertIsNotNone(TS.cell_problem(c, L8))
        self.assertIn("own lineage's exam", M.archived_cell_problem(c, L9, L8))
        # vlm/data.py still requires the own exam in full for every cell (as before this change)
        c1 = {"scenario": "P4a/v1:pose_far/reg", "seed": block(L9, "v1:pose_far", "reg")[0]}
        self.assertIsNone(TS.cell_problem(c1, L9))
        self.assertIsNotNone(TS.cell_problem(c1, L8))
        # and no own exam: the current exam in full, as before
        c2 = {"scenario": "P4a/v1:pose_far/reg", "seed": block(L8, "v1:pose_far", "reg")[0]}
        self.assertEqual(M.archived_cell_problem(c2, L9, None), TS.cell_problem(c2, L9))

    def test_no_current_dev_guard_heldout_or_vault_seed_is_admitted(self):
        seeds = SC.exam_seeds(L9)
        bad = set()
        for k in ("dev-off", "dev-on", "guard"):
            bad |= set(seeds[k])
        for split in ("dev", "guard", "parity", "heldout"):
            lo, hi = EX.SPLITS[split]
            bad |= {lo, (lo + hi) // 2, hi}
        for lo, hi, _ in EX.FORBIDDEN:
            bad |= {lo, hi}
        bad |= {VC.SEED_LO, VC.SEED_HI}
        self.assertGreater(len(bad), 80)
        # an own exam that would take anything: the base task with every L9 condition and no seed scheme
        lax = {**L8, "conditions": L9["conditions"], "seed_scheme": {}, "seeds": {}}
        n = 0
        for s in sorted(bad):
            for cond in L9["conditions"]:
                for prof in L9["profiles"]:
                    c = {"scenario": f"P4a/{cond}/{prof}", "seed": s}
                    self.assertIsNotNone(M.archived_cell_problem(c, L9, L8), c)
                    self.assertIsNotNone(M.archived_cell_problem(c, L9, lax), c)
                    n += 1
        self.assertGreater(n, 900)

    def test_tokens_and_other_tasks_are_never_relaxed(self):
        for scen in ("P1/nominal/reg", "T306/nominal/reg", "P4a@x/nominal/reg"):
            c = {"scenario": scen, "seed": 940100}
            self.assertEqual(M.archived_cell_problem(c, L9, L8), TS.cell_problem(c, L9))

    def test_never_admits_less_than_before(self):
        # superset: whatever the current exam passes in full still passes
        for cond in L9["conditions"]:
            c = {"scenario": f"P4a/{cond}/hard", "seed": block(L9, cond, "hard")[3]}
            self.assertIsNone(TS.cell_problem(c, L9))
            self.assertIsNone(M.archived_cell_problem(c, L9, L8))
            self.assertIsNone(M.archived_cell_problem(c, L9, None))


class ManifestArchivedTest(unittest.TestCase):
    def test_manifest_reads_the_cells_own_exam(self):
        with tempfile.TemporaryDirectory() as d:
            ex = Path(d)
            (ex / "lineage-3.json").write_text(json.dumps(L8))
            seed = block(L8, "v2:missing_object", "hard")[1]
            name = f"lineage-3/shared/day-aaa/P4a-v2:missing_object-hard-s{seed}"
            rec = {"split": "train", "scenario": "P4a/v2:missing_object/hard", "seed": seed, "lineage": "lineage-3"}
            self.assertIsNone(M._cell_problem(name, rec, L9, ex))
            # no exam on disk for the lineage: the current exam in full (refused: the moved block)
            self.assertIn("train block", M._cell_problem(name.replace("lineage-3", "lineage-5"), rec, L9, ex))
            cut = {**rec, "scenario": "P4a/v2:hand_steal_relocate/hard",
                   "seed": block(L8, "v2:hand_steal_relocate", "hard")[1]}
            self.assertIn("not a known scenario", M._cell_problem(name, cut, L9, ex))


class ScanArchivedTest(unittest.TestCase):
    """vlm/data.py scan on the fixture run: its lineage ran on ["nominal", "v1:nudge_ball"]; the current exam re-orders
    them (nominal moves to index 1, so to another train block) -> the fixture's nominal cells are still admitted, on
    their own exam's block; with the old check every one was refused. Cutting nominal refuses them all."""

    def test_scan_with_a_reindexed_current_exam(self):
        with tempfile.TemporaryDirectory() as d:
            fx = F.make(Path(d))
            kw = dict(exams_dir=fx["exams"], sealed_roots=(str(fx["sealed"]),))
            base = D.scan(fx["runs"], fx["exam"], [F.LIN], **kw)
            self.assertGreater(len(base), 5)
            cur = {**F.EXAM, "conditions": ["v1:nudge_ball", "nominal"]}
            ref = Counter()
            got = D.scan(fx["runs"], cur, [F.LIN], refused=ref, **kw)
            self.assertEqual(sorted(c["cell"] for c in got), sorted(c["cell"] for c in base))
            cut = D.scan(fx["runs"], {**F.EXAM, "conditions": ["v1:nudge_ball"]}, [F.LIN], **kw)
            self.assertEqual(cut, [])
            # the current exam's own view would have refused every one of them (moved block)
            for c in got:
                self.assertIn("train block", TS.cell_problem(c, cur))


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(__import__("os").environ.get("JH_REAL_RUNS") == "1", "set JH_REAL_RUNS=1 (reads /data/jane-hegemon/runs)")
class RealRunsCountTest(unittest.TestCase):
    """The measured count (devbox, Nov 24 07:30Z): lineages 1-4's train cells with lineage 9's exam. Before the change
    365 (nominal only; 7778 with lineage 8's exam); after it 2415, every one in a kept condition, none with a dev,
    guard, parity, held-out or Vault seed."""

    def test_lineage9_count(self):
        ref = Counter()
        cells = D.scan(exam=L9, refused=ref)
        conds = Counter(c["condition"] for c in cells)
        self.assertEqual(set(conds), set(L9["conditions"]))
        self.assertGreater(len(cells), 2000)
        self.assertGreater(min(conds.values()), 300)
        for c in cells:
            self.assertTrue(EX.SPLITS["train"][0] <= c["seed"] <= EX.SPLITS["train"][1], c)
            self.assertFalse(VC.SEED_LO <= c["seed"] <= VC.SEED_HI, c)
