"""stage/round.py's side of the lineage-3 night rule (D34): the exam key reaches the night, the rehearsal repeats run
BOTH libraries fresh (never the shared baseline cache) under their own arm names and job ids, bounded by the night's
deadline; a lineage-2 exam (no `night` key) rehearses exactly as before. No fleet: arm / lanes are stubbed."""
from __future__ import annotations

import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from stage import round as R

REPO = Path(__file__).resolve().parents[2]
L2 = json.loads((REPO / "pack" / "exams" / "lineage-2.json").read_text())
RULE = {"rerun_discordant": 2, "ship_floor": 2}


class RehearsalRule(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-rr-"))
        self.run_dir = self.tmp / "lineage-t"
        self.cand = self.tmp / "cand"
        (self.cand / "skills" / "crystallizer").mkdir(parents=True)
        (self.cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        self.lib_in = self.tmp / "base-r1"
        (self.lib_in / "library").mkdir(parents=True)
        (self.lib_in / "library" / "r1.py").write_text("# r1\n")
        self.snap = self.tmp / "snap"
        shutil.copytree(self.lib_in, self.snap)
        (self.snap / "library" / "r2.py").write_text("# r2\n")
        self.cells = [{"scenario": "P4a/nominal/reg", "seed": 940100 + i, "rep": 0} for i in range(4)]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_exam_key(self):
        self.assertNotIn("night", L2)
        self.assertIsNone(R.exam_night_rule(L2))
        self.assertEqual(R.exam_night_rule({**L2, "night": RULE}), RULE)

    def night(self, exam: dict, repeat_deadline: float | None = None) -> tuple[list, dict]:
        arm_calls, seen = [], {}

        def fake_arm(*a, **kw):
            arm_calls.append((a, kw))
            return [{**c, "valid": True, "success": True, "strict": True} for c in a[4]]

        def fake_run_night(**kw):
            seen["rule"] = kw.get("rule")
            fn = kw["rehearse_fn"]
            seen["first"] = fn(self.cells, str(self.snap), str(self.lib_in))
            if kw.get("rule"):
                for i in (1, 2):
                    seen[f"r{i}"] = fn(self.cells[:2], str(self.snap), str(self.lib_in), rerun=i, deadline=repeat_deadline)
            return {"library_out": str(self.lib_in), "shipped": False, "usage": {"output": 5, "messages": 1}}

        with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "LIBS", self.tmp / "libs"), \
                mock.patch.object(R, "arm", fake_arm), mock.patch.object(R, "night_preflight", lambda: None), \
                mock.patch("night.run.run_night", fake_run_night):
            R.night(self.run_dir, "g3-x", self.cand, self.lib_in, self.tmp / "day", False, 0)
        return arm_calls, seen

    def test_lineage2_rehearses_as_before(self):
        calls, seen = self.night(L2)
        self.assertIsNone(seen["rule"])
        self.assertEqual(len(calls), 2)
        by = {a[9].rsplit("-", 1)[1]: (a, kw) for a, kw in calls}
        (na, nkw), (oa, okw) = by["new"], by["old"]
        tag = na[9].split("-")[1]
        # exactly the old calls: new arm by name, old arm from the shared baseline cache, no deadline
        self.assertEqual(na[2:9], ("rehearse", "train", self.cells, self.snap, False, self.cand, False))
        # (+ only the additive `night` event tag: lineage 2 has two nights; it changes no cell, cache or job id)
        nk = {"night": 0} if int(L2.get("nights") or 1) > 1 else {}
        self.assertEqual((na[9], len(na), nkw), (f"rehearse-{tag}-new", 10, nk))
        self.assertEqual((oa[9], oa[10], len(oa), okw),
                         (f"rehearse-{tag}-old", f"rehearse-base-{R.files_sha(self.lib_in)}", 11, nk))

    def test_lineage3_repeats_run_both_libraries_fresh(self):
        d = time.time() + 1800
        calls, seen = self.night({**L2, "night": RULE}, repeat_deadline=d)
        self.assertEqual(seen["rule"], RULE)
        self.assertEqual(len(calls), 6)
        first = [a for a, _ in calls if not a[9].split("-")[-1].startswith("r")]
        tag = first[0][9].split("-")[1]
        for i in (1, 2):
            rep = {a[9]: a for a, _ in calls if a[9].endswith(f"-r{i}")}
            self.assertEqual(sorted(rep), [f"rehearse-{tag}-new-r{i}", f"rehearse-{tag}-old-r{i}"])
            new, old = rep[f"rehearse-{tag}-new-r{i}"], rep[f"rehearse-{tag}-old-r{i}"]
            self.assertEqual((new[5], old[5]), (self.snap, self.lib_in))
            self.assertEqual(new[4], self.cells[:2])
            self.assertIsNone(old[10])                                   # never the shared baseline cache
            for a in (new, old):
                self.assertTrue(1700 < a[11] <= 1800, a[11])             # the job ends by the night's deadline
            self.assertEqual(sorted(seen[f"r{i}"]), ["new", "old"])
        # the first pass is unchanged by the rule
        self.assertEqual(sorted(a[9] for a in first), [f"rehearse-{tag}-new", f"rehearse-{tag}-old"])
        self.assertEqual([a[10] for a in first if a[9].endswith("-old")], [f"rehearse-base-{R.files_sha(self.lib_in)}"])

    def test_repeat_jobs_get_their_own_id_and_the_timeout(self):
        jobs = []
        specs = [{"seed": c["seed"], "floor": {"scenario": c["scenario"]}} for c in self.cells]
        with mock.patch("stage.lanes.run_job", lambda job: jobs.append(job) or []), \
                mock.patch("stage.exam.compile_cells", lambda **kw: specs), mock.patch.object(R, "EXAM", L2):
            rd = self.run_dir / "rounds" / "g3-x" / "shifts"
            R.run_cells(self.run_dir, "g3-x", "rehearse", "train", self.cells, self.lib_in, False, self.cand, False,
                        rd / "rehearse-abc-old")
            R.run_cells(self.run_dir, "g3-x", "rehearse", "train", self.cells, self.lib_in, False, self.cand, False,
                        rd / "rehearse-abc-old-r1", 900.0)
        self.assertNotIn("timeout_s", jobs[0])                           # lineage 2 / first pass: the job as before
        self.assertEqual(jobs[1]["timeout_s"], 900.0)
        self.assertNotEqual(jobs[0]["id"], jobs[1]["id"])
        self.assertEqual(jobs[1]["tail_cutoff"], jobs[0]["tail_cutoff"])
        self.assertEqual({k: v for k, v in jobs[1].items() if k not in ("id", "out_dir", "timeout_s")},
                         {k: v for k, v in jobs[0].items() if k not in ("id", "out_dir")})


if __name__ == "__main__":
    unittest.main()
