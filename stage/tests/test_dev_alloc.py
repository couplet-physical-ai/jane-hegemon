"""D40: lineage 3's dev allocation (exam `dev_reps`: 14 saturated scenarios x 1 rep as a regression gate, 28 x 6) and
its fresh seed offsets (dev_base 960004 / guard_base 961004, seed_scheme.owned). The lineage-2 exam must give exactly
the cells, seeds and rows it gave before."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import exam as X
from stage import round as R

REPO = Path(__file__).resolve().parents[2]
L2 = json.loads((REPO / "pack" / "exams" / "lineage-2.json").read_text())
L3 = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())


def scen(e: dict) -> list[str]:
    return [f"{e['task']}/{c}/{p}" for c in e["conditions"] for p in e["profiles"]]


def guard_scen(e: dict) -> list[str]:
    return [f"{e['task']}/{c}/{p}" for c in e["conditions"] for p in e["guard_profiles"]]


class Lineage2Unchanged(unittest.TestCase):
    def test_dev_off_cells_are_the_old_cells(self):
        s = scen(L2)
        old = [{"scenario": x, "rep": r, "seed": 960000 + 20 * i + r} for i, x in enumerate(s) for r in range(4)]
        self.assertEqual(R.dev_off_cells(s, 4, L2), old)
        self.assertEqual(R.dev_off_cells(s, 4, L2), R.cells_for("dev", s, list(range(4)), L2))
        self.assertEqual(len(old), 168)
        self.assertEqual({R.dev_reps_of(x, L2) for x in s}, {4})
        self.assertEqual(R.regression_scenarios(L2), set())

    def test_rows_and_marks_unchanged(self):
        rows = [{"scenarioId": "P4a/nominal/reg", "rep": 0, "runId": "x", "score": 1.0, "valid": True, "metrics": {"usd": 1}}]
        self.assertIs(R.mark_regression(rows, None, L2), rows)
        with mock.patch.object(R, "EXAM", L2):
            nc = R.no_change_rows([], ["P4a/nominal/reg", "P4a/v1:nudge_ball/hard"], 4, "g1-x-dev", {"reason": "no change"}, 8.0)
        self.assertEqual([(r["scenarioId"], r["rep"]) for r in nc],
                         [(s, r) for s in ["P4a/nominal/reg", "P4a/v1:nudge_ball/hard"] for r in range(4)])
        self.assertAlmostEqual(sum(r["metrics"]["usd"] for r in nc), 8.0)

    def test_stride_check_unchanged(self):
        self.assertEqual(R.cell_seed("dev", "P4a/nominal/reg", 19, L2), 960019)
        with self.assertRaises(ValueError):
            R.cell_seed("dev", "P4a/nominal/reg", 20, L2)
        with self.assertRaises(ValueError):
            R.cell_seed("dev", "P4a/nominal/reg", -1, L2)


class Lineage3Allocation(unittest.TestCase):
    REG = set(L3["dev_reps"]["regression"]["scenarios"])

    def test_regression_scenarios_are_the_14(self):
        self.assertEqual(self.REG, {
            "P4a/nominal/hard", "P4a/nominal/reg", "P4a/v1:camera_dropout/hard", "P4a/v1:different_ball/reg",
            "P4a/v1:distractors_near/reg", "P4a/v1:friction_low/hard", "P4a/v1:friction_low/reg", "P4a/v1:light_change/hard",
            "P4a/v2:camera_dropouts/hard", "P4a/v2:camera_dropouts/reg", "P4a/v2:cart_parked_badly/hard",
            "P4a/v2:light_flicker/hard", "P4a/v2:stall_short/hard", "P4a/v2:stall_short/reg"})
        self.assertTrue(self.REG <= set(scen(L3)))
        self.assertEqual(R.regression_scenarios(L3), self.REG)

    def test_182_dev_off_cells_with_fresh_seeds(self):
        s = scen(L3)
        cells = R.dev_off_cells(s, L3["reps"], L3)
        self.assertEqual(len(cells), 182)
        self.assertEqual(sum(1 for c in cells if c["scenario"] in self.REG), 14)
        want = [{"scenario": x, "rep": r, "seed": 960004 + 20 * i + r}
                for i, x in enumerate(s) for r in range(1 if x in self.REG else 6)]
        self.assertEqual(cells, want)
        seeds = [c["seed"] for c in cells]
        self.assertEqual(len(set(seeds)), len(seeds))
        self.assertEqual({x % 20 for x in seeds}, {4, 5, 6, 7, 8, 9})          # offsets +4..+9 only
        self.assertEqual((min(seeds), max(seeds)), (960004, 960824))   # the last scenario (v2:stall_short/hard) is a regression one: 1 rep
        for x in seeds:
            X.check_seed(x, "dev")                                            # the frozen compiler accepts every seed

    def test_dev_on_and_guard(self):
        s, gs = scen(L3), guard_scen(L3)
        on = R.cells_for("dev", s, L3["dev_on_reps"], L3)
        off0 = {c["scenario"]: c["seed"] for c in R.dev_off_cells(s, L3["reps"], L3) if c["rep"] == 0}
        self.assertEqual({c["scenario"]: c["seed"] for c in on}, off0)       # dev-on = dev-off rep 0's layout (paired)
        self.assertEqual({c["seed"] % 20 for c in on}, {4})
        guard = R.cells_for("guard", gs, list(range(L3["reps"])), L3)
        self.assertEqual(len(guard), 21 * 4)
        gseeds = [c["seed"] for c in guard]
        self.assertEqual(len(set(gseeds)), len(gseeds))
        self.assertEqual({x % 20 for x in gseeds}, {4, 5, 6, 7})
        self.assertEqual((min(gseeds), max(gseeds)), (961004, 961807))   # guard = the reg blocks (idx = 2 x condition)
        for x in gseeds:
            X.check_seed(x, "guard")
        old_l2 = {960000 + 20 * i + r for i in range(42) for r in range(4)} | {961000 + 20 * i + r for i in range(42) for r in range(4)}
        self.assertFalse(old_l2 & (set(gseeds) | {c["seed"] for c in R.dev_off_cells(s, 4, L3)}))

    def test_offset_arithmetic_is_asserted(self):
        # base offset 4 + max rep < 20, and the owned offsets: dev +4..+9 (rep <= 5), guard +4..+7 (rep <= 3)
        self.assertEqual(L3["seeds"]["dev_base"] % 20 + max(R.dev_reps_of(x, L3) for x in scen(L3)) - 1, 9)
        self.assertEqual(R.cell_seed("dev", "P4a/v2:pose_far/hard", 5, L3), 960004 + 20 * 37 + 5)
        with self.assertRaisesRegex(ValueError, "owns"):
            R.cell_seed("dev", "P4a/v2:pose_far/hard", 6, L3)                 # offset +10: lineage 4's
        with self.assertRaisesRegex(ValueError, "owns"):
            R.cell_seed("guard", "P4a/nominal/reg", 4, L3)                    # offset +8
        with self.assertRaisesRegex(ValueError, "stride"):
            R.cell_seed("dev", "P4a/nominal/reg", 16, {**L3, "seed_scheme": {"kind": "per-cell", "stride": 20}})

    def test_no_change_rows_and_marks(self):
        s = scen(L3)
        with mock.patch.object(R, "EXAM", L3):
            nc = R.no_change_rows([], s, 4, "g1-x-dev", {"reason": "no change"}, 18.2)
        self.assertEqual(len(nc), 182)
        self.assertAlmostEqual(sum(r["metrics"]["usd"] for r in nc), 18.2, places=2)
        rows = [{"scenarioId": t, "rep": 0, "runId": t, "score": 1.0, "valid": True, "metrics": {}} for t in ("H3-a", "H3-b")]
        marked = R.mark_regression(rows, {("H3-a", 0): "P4a/nominal/reg", ("H3-b", 0): "P4a/v1:pose_far/reg"}, L3)
        self.assertEqual([r["metrics"].get("regression") for r in marked], [1, None])

    def test_fake_round_runs_182_dev_off_cells_per_library(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-d40-"))
        run, cand = tmp / "lineage-t", tmp / "cand"
        (cand / "skills" / "crystallizer").mkdir(parents=True)
        (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        try:
            # D40 is the known part's allocation; the frozen first-time block (D44) adds its own cells (test_firsttime)
            known = {k: v for k, v in L3.items() if k != "first_time"}
            with mock.patch.object(R, "EXAM", known), mock.patch.object(R, "LIBS", tmp / "libs"):
                st = R.do_round(run, "g1-x", cand, True)
                rd = run / "rounds" / "g1-x" / "arms"
                for name in ("dev-off.json", "dev-off-n1.json"):
                    cells = json.loads((rd / name).read_text())
                    self.assertEqual(len(cells), 182, name)
                    self.assertEqual({c["seed"] % 20 for c in cells}, {4, 5, 6, 7, 8, 9})
                self.assertEqual(len(json.loads((rd / "dev-on.json").read_text())), 42)
                self.assertEqual(st["phases"]["dev-off"]["n"], 364)
                sf = tmp / "scen.json"
                sf.write_text(json.dumps({"scenarios": scen(L3), "reps": L3["reps"]}))
                rows = R.do_eval(run, "g1-x", cand, "dev", "g1-g1-x-dev", sf, True)
                self.assertEqual(len(rows), 182)
                self.assertEqual(sum(1 for r in rows if r["metrics"].get("regression") == 1), 14)
                self.assertTrue(all(len(r["metrics"]["night_scores"]) == 2 for r in rows))
                re = R.do_eval(run, "g1-x", cand, "dev", "g2-champ", sf, True)  # a re-score runs the same allocation
                self.assertEqual(sorted((r["scenarioId"], r["rep"]) for r in re), sorted((r["scenarioId"], r["rep"]) for r in rows))
                gf = tmp / "guard.json"
                gf.write_text(json.dumps({"scenarios": guard_scen(L3), "reps": L3["reps"]}))
                g = R.do_eval(run, "g1-x", cand, "guard", "g1-guard", gf, True)
                self.assertEqual(len(g), 84)
                self.assertFalse(any("regression" in r["metrics"] for r in g))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class RegressionDiagnostics(unittest.TestCase):
    """pack/diagnostics.py: the exam's declared regression scenarios pass by design; everyone-passes there is info and
    does not count toward the critical third. Without dev_reps (lineage 2) the detector is unchanged."""

    def _run(self, tmp: Path) -> Path:
        run = tmp / "lineage-t"
        (run / "evals").mkdir(parents=True)
        reg = L3["dev_reps"]["regression"]["scenarios"]
        rows = [{"scenarioId": s, "rep": 0, "score": 1.0, "valid": True} for s in reg]
        rows += [{"scenarioId": "P4a/v1:pose_far/hard", "rep": 0, "score": 0.5, "valid": True}]
        for tag in ("g0-dev", "g1-g1-a-dev", "g1-g1-b-dev"):
            (run / "evals" / f"{tag}.json").write_text(json.dumps(rows))
        (run / "state.json").write_text(json.dumps({"gen": 1, "championRuns": rows, "promotions": [], "streak": 0}))
        return run

    def _diag(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("diag_d40", REPO / "pack" / "diagnostics.py")
        D = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(D)
        return D

    def test_declared_regression_is_info_lineage2_unchanged(self):
        D = self._diag()
        tmp = Path(tempfile.mkdtemp(prefix="jh-d40d-"))
        try:
            run = self._run(tmp)
            with mock.patch.dict("os.environ", {"JH_EXAM": str(REPO / "pack" / "exams" / "lineage-3.json")}):
                f = [x for x in D.diagnose(run)["findings"] if x["kind"] == "everyone-passes"]
            self.assertEqual(len(f), 14)
            self.assertEqual({x["severity"] for x in f}, {"info"})
            self.assertTrue(all("regression scenario" in x["observed"] for x in f))
            with mock.patch.dict("os.environ", {"JH_EXAM": str(REPO / "pack" / "exams" / "lineage-2.json")}):
                f2 = [x for x in D.diagnose(run)["findings"] if x["kind"] == "everyone-passes"]
            self.assertEqual({x["severity"] for x in f2}, {"critical"})       # 14 of 15 scenarios: >= 1/3
            self.assertFalse(any("regression" in x["observed"] for x in f2))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
