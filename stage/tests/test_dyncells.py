"""L13 DYNAMICS cells in the stage (B3 lane path, B12 seed check / digest coverage): stage/dyncells.py, the lanes'
batch module and row, the cell package path, the bundle allowlist and the seed check's (task, seed) freshness."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from stage import cellpkg as CP
from stage import dyncells as DC
from stage import exam as X
from stage import firsttime as FT
from stage import lanes as L
from stage import seedcheck as SC
from tasks.kit.dyn import spec as DS

REPO = Path(__file__).resolve().parents[2]
PKG = REPO / "tasks" / "T1350"


def exam(**dyn):
    e = json.loads((REPO / "pack/exams/lineage-12.json").read_text())
    e["dynamics"] = {"tasks": {"T1350": {"category": "roll-stop", "task_type": "trap"}}, **dyn}
    return e


class Cells(unittest.TestCase):
    def test_scenarios_reps_seeds(self):
        e = exam(reps=6)
        self.assertEqual(DC.scenarios(e), ["T1350/nominal/reg", "T1350/v:lat0/reg", "T1350/v:lat20/reg"])
        c = DC.cells(e)
        self.assertEqual(len(c), 18)
        self.assertEqual(c[0], ("T1350/nominal/reg", 0, 960000))
        self.assertEqual(c[6], ("T1350/v:lat0/reg", 0, 960040))
        for _sc, _r, s in c:
            X.check_seed(s, "dev")   # inside the frozen compiler's dev range
        e = exam(reps=4, regression={"scenarios": ["T1350/v:lat20/reg"], "reps": 8})
        self.assertEqual([DC.reps(e, s) for s in DC.scenarios(e)], [4, 4, 8])
        with self.assertRaises(ValueError):
            DC.cells(exam(reps=17))
        self.assertFalse(DC.on(json.loads((REPO / "pack/exams/lineage-12.json").read_text())))

    def test_reps_rule_is_toplines(self):
        from stage import toplines as TL
        for e in (exam(reps=6), exam(reps=4, regression={"scenarios": ["T1350/v:lat20/reg"], "reps": 8}), exam()):
            for sc in DC.scenarios(e):
                self.assertEqual(DC.reps(e, sc), TL.dyn_reps(e, sc), sc)
                self.assertTrue(TL.is_dyn(sc, e))

    def test_specs(self):
        sp = DC.specs(exam(reps=2), DS.reflex_library("jhlib_00ff00ff"))
        self.assertEqual(len(sp), 6)
        self.assertEqual({s["batch_module"] for s in sp}, {"tasks.kit.dynbatch"})
        self.assertEqual(sp[3]["scenario"], "T1350/v:lat0/reg")
        self.assertEqual(sp[3]["params"]["dyn"]["latency_s"], 0.0)
        self.assertEqual(sp[3]["params"]["dyn"]["rep"], 1)


class SeedCheck(unittest.TestCase):
    def test_dynamics_dev_cells_are_keyed(self):
        e = exam(reps=3)
        new = SC.ft_new(e)
        self.assertIn("dynamics dev", new)
        self.assertEqual(len(new["dynamics dev"]), 9)
        self.assertIn(("T1350", 960041), new["dynamics dev"])
        base = json.loads((REPO / "pack/exams/lineage-12.json").read_text())
        self.assertNotIn("dynamics dev", SC.ft_new(base))

    def test_the_task_seed_walk_finds_a_dynamics_spec(self):
        sp = DC.specs(exam(reps=1), DS.reflex_ref("frdyn"))
        out: set = set()
        SC._walk_task_seeds(sp, out, {"T1350"})
        self.assertEqual(out, {("T1350", 960000), ("T1350", 960040), ("T1350", 960080)})


class Lanes(unittest.TestCase):
    def specs(self):
        return DC.specs(exam(reps=1), DS.reflex_hold())

    def test_batch_module_and_mixing(self):
        self.assertEqual(L.batch_module(self.specs()), "tasks.kit.dynbatch")
        static = {"task": "T399", "seed": 960000, "batch_module": "tasks.kit.batch"}
        with self.assertRaises(ValueError):
            L.batch_module(self.specs() + [static])
        self.assertEqual(L.batch_module([static]), "tasks.kit.batch")
        self.assertEqual(L.batch_module([{"task": "x"}]), "learning.eval.batch")

    def lane(self, **kw):
        return {"name": "jl-dyn-001", "run": "~/jh/runs/jl-dyn/jl-dyn-001", "port": 8900, "l2_on": False,
                "specs": self.specs(), "lab_commit": "9ddb6bf", "src_content": "cabc12345", "expected_per_h": 3.0,
                "episode_timeout": 1800, **kw}

    def test_launch_script(self):
        s = L.launch_script(self.lane())
        self.assertIn("python -u -m tasks.kit.dynbatch --plan", s)
        s = L.launch_script(self.lane(wall_cap=1200))
        self.assertNotIn("wallbatch", s)
        s = L.launch_script(self.lane(epsb=True))   # the episode sandbox: floor.epsandbox runs the dynamics batch
        self.assertIn("tasks.kit.dynbatch --plan", s)
        self.assertNotIn("python -u -m tasks.kit.dynbatch", s)
        with self.assertRaises(Exception):   # never help-on
            L.launch_script(self.lane(epsb=True, l2_on=True))

    def test_row(self):
        sp = self.specs()[0]
        res = {"valid": True, "success": False, "score": 0.4, "backend": "isaac", "engine": "physx-960",
               "reflex": {"source": "library", "kind": "hold", "absent": "no built module"}, "package_sha256": "p",
               "traj_shas": ["a"] * 5,
               "dyn": {"run_score": 0.4, "credits": [1, 1, 0, 0, 0], "K": 5, "worst_k": 2, "successes": 2,
                       "task_successes": 2, "fail_by_rule": {"task": 3}, "task_ok_but_rule": {}, "source": "library",
                       "attempts": [{"big": 1}] * 5}}
        row = L.build_row({**sp, "cell_key": "T1350-nominal-reg-s960000", "jh": {"scenario": "T1350/nominal/reg", "rep": 0}},
                          res, {})
        self.assertEqual(row["score"], 0.4)
        self.assertEqual(row["dyn"]["credits"], [1, 1, 0, 0, 0])
        self.assertEqual(row["dyn"]["reflex_absent"], "no built module")
        self.assertNotIn("attempts", row["dyn"])
        static = L.build_row({"seed": 960000, "cell_key": "k", "jh": {"scenario": "T984/nominal/reg", "rep": 0}},
                             {"valid": True, "success": True}, {})
        self.assertNotIn("dyn", static)

    def test_ep_rel(self):
        from tasks.kit import dynbatch as DB
        for s in self.specs():
            self.assertEqual(DB.ep_rel(s), L.ep_rel(s))


class Packages(unittest.TestCase):
    def test_cellpkg_and_bundle(self):
        sp = DC.specs(exam(reps=1), DS.reflex_hold())
        self.assertEqual(CP.lane_tids(sp), ["T1350"])
        b = FT.bundle_tids(exam(reps=1))
        self.assertIn("T1350", b)
        self.assertTrue((b["T1350"] / "task.json").is_file())
        self.assertNotIn("T1350", FT.bundle_tids(json.loads((REPO / "pack/exams/lineage-12.json").read_text())))

    def test_kit_registration_skips_dynamics(self):
        src = (REPO / "tasks/kit/register.py").read_text()
        self.assertIn('if m.get("kind") == "dynamics"', src)


if __name__ == "__main__":
    unittest.main()
