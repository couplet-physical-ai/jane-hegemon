"""D44: first-time tasks in the stage: the exam block's cells and seeds, the first-time compiler, the power plan, parts,
cold exposure of day/night cells. Synthetic tasks only (stage/tests/ftfakes.py); no network."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import exam as X
from stage import firsttime as FT
from stage import ftexam
from stage import round as R
from stage.tests import ftfakes

REPO = Path(__file__).resolve().parents[2]
L2 = json.loads((REPO / "pack" / "exams" / "lineage-2.json").read_text())
L3 = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())
# lineage 3 is frozen with a first_time block (D44/D47); the "no block" cases use it without one
L3_NO_BLOCK = {k: v for k, v in L3.items() if k != "first_time"}


def frozen_exam(tasks: dict, dev: list[str], R_: int = 4) -> dict:
    e = json.loads(json.dumps(L3))
    b = ftfakes.ft_block({t: tasks[t] for t in dev})
    b.update(dev=dev, reps=R_, heldout_reps=R_, plan=FT.plan_power({**e, "first_time": ftfakes.ft_block(tasks)}, dev,
                                                                   [t for t in tasks if t not in dev]))
    e["first_time"] = b
    return e


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ft-stage-"))
        self.tasks = ftfakes.make_tasks(self.tmp / "tasks", 6)
        self.dev = sorted(self.tasks)[:4]
        self.e = frozen_exam(self.tasks, self.dev)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class NoBlockUnchanged(unittest.TestCase):
    def test_without_the_block_nothing_is_first_time(self):
        for e in (L2, L3_NO_BLOCK):
            self.assertIsNone(FT.block(e))
            self.assertFalse(FT.frozen(e))
            self.assertEqual(FT.dev_scenarios(e), [])
            self.assertEqual(FT.tag_parts(e, [{"scenarioId": "P4a/nominal/reg"}]), [{"scenarioId": "P4a/nominal/reg"}])
            self.assertEqual(FT.bundle_tids(e), {})
        s = [f"P4a/{c}/{p}" for c in L3["conditions"] for p in L3["profiles"]]
        self.assertEqual(R.known_scenarios("dev", L3), s)
        self.assertEqual(len(R.dev_off_cells(s, 4, L3)), 182)


class Lineage3Frozen(unittest.TestCase):
    def test_the_frozen_block_is_the_drawn_split(self):
        # D47 + the lineage-3 freeze: the Vault drew T302/T306 as first-time-dev; T303/T308 are sealed (out of the repo)
        self.assertEqual(sorted(FT.block(L3)["tasks"]), ["T302", "T306"])
        self.assertTrue(FT.frozen(L3))
        self.assertEqual(FT.dev_tids(L3), ["T302", "T306"])
        self.assertEqual(FT.reps(L3), 6)
        self.assertEqual(len(FT.dev_scenarios(L3)), 12)                  # ADOPTION-RULE: 12 scenarios
        off, on = FT.dev_off_cells(L3), FT.dev_on_cells(L3)
        self.assertEqual(len(off), 72)                                   # x R = 6 L2-off cells per library
        self.assertEqual(len(on), 12)                                    # + 12 L2-on cells (rep 0)
        self.assertEqual({c["seed"] % 20 for c in off}, {0, 1, 2, 3, 4, 5})
        self.assertFalse(any(FT.is_validation_offset(c["seed"]) for c in off))
        self.assertEqual(len(FT.keyed_seeds(off)), 72)


class Seeds(Base):
    def test_cells_are_per_task_blocks_and_offsets(self):
        cells = FT.dev_off_cells(self.e)
        self.assertEqual(len(cells), 4 * 4 * 4)               # 4 tasks x (2 conds x 2 profiles) x R 4
        t = self.dev[0]
        spec = self.tasks[t]
        self.assertEqual(FT.seed_of("dev", spec, f"{t}/nominal/reg", 0), 960000)
        self.assertEqual(FT.seed_of("dev", spec, f"{t}/nominal/hard", 3), 960023)
        self.assertEqual(FT.seed_of("dev", spec, f"{t}/{spec['conditions'][1]}/hard", 2), 960062)
        self.assertTrue(all(c["seed"] % 20 < 4 for c in cells))                     # owned +0..+R-1
        self.assertFalse(any(FT.is_validation_offset(c["seed"]) for c in cells))   # never +16..+19
        keys = FT.keyed_seeds(cells)
        self.assertEqual(len(keys), len(cells))                                     # (task, seed) unique
        on = FT.dev_on_cells(self.e)
        self.assertEqual(len(on), 16)
        self.assertTrue({(c["scenario"], c["seed"]) for c in on} <= {(c["scenario"], c["seed"]) for c in cells})

    def test_round_cells_dispatch_and_reps(self):
        with mock.patch.object(R, "EXAM", self.e):
            s = FT.dev_scenarios(self.e)
            self.assertEqual(R.dev_reps_of(s[0], self.e), 4)
            self.assertEqual(R.dev_off_cells(s, 4, self.e), FT.dev_off_cells(self.e))
            mixed = R.dev_off_cells(["P4a/nominal/reg", s[0]], 4, self.e)
            self.assertEqual(mixed[0], {"scenario": "P4a/nominal/reg", "rep": 0, "seed": 960004})
            self.assertEqual(mixed[1]["scenario"], s[0])
            # day shifts: the known task only (cold exposure)
            self.assertFalse(any(FT.tid_of(c["scenario"]) for c in R.train_cells()))
            with self.assertRaises(ValueError):
                R.cells_for("guard", [s[0]], [0], self.e)                           # first-time is never guard

    def test_power_plan(self):
        p = self.e["first_time"]["plan"]
        self.assertEqual(p["known_dev_cells_per_library"], 182 + 42)
        self.assertEqual(p["k_f"], 16)
        self.assertEqual(p["R"], 4)                       # 16 x (4 + 1) = 80 <= 0.4 x 224 = 89.6 < 16 x 6
        self.assertAlmostEqual(p["se_f"], round(0.215 / (4 * 16) ** 0.5, 4))
        self.assertAlmostEqual(p["tol_f"], round(2.56 * 0.215 / 8, 4))
        self.assertEqual(p["se_k"], 0.0123)
        self.assertAlmostEqual(p["tol_k"], round(2.56 * 0.0123, 4))
        self.assertFalse(p["over_budget"])
        self.assertLessEqual(p["cost_frac"], 0.4)
        with self.assertRaises(FT.FirstTimeError):
            FT.split_sizes(3)
        self.assertEqual(FT.split_sizes(4), (2, 2))
        self.assertEqual(FT.split_sizes(6), (2, 4))
        self.assertEqual(FT.split_sizes(10), (4, 6))

    def test_parts(self):
        runs = [{"scenarioId": "P4a/nominal/reg"}, {"scenarioId": f"{self.dev[0]}/nominal/reg"}, {"scenarioId": "Ft3-0a1b2c3d"},
                {"scenarioId": "H3-0a1b2c3d"}]
        self.assertEqual([r["part"] for r in FT.tag_parts(self.e, runs)], ["known", "first_time", "first_time", "known"])
        self.assertEqual(FT.promotion_parts(self.e)["first_time"]["opaque"], True)


class Compiler(Base):
    def compile(self, cells, split="dev", **kw):
        lib = self.tmp / "lib"
        (lib / "library").mkdir(parents=True, exist_ok=True)
        (lib / "library" / "r1.py").write_text("# r1\n")
        return ftexam.compile_ft_cells(cells, split, "dev-off", False, library_pkg=lib, tasks_root=self.tmp / "tasks",
                                       base=ftfakes.fake_base_episode, candidate="c1", **kw)

    def test_compiles_with_the_frozen_compilers_fields(self):
        cells = FT.dev_off_cells(self.e)[:3]
        specs = self.compile(cells)
        s = specs[0]
        self.assertEqual(s["hooks"], [X.HOOK])
        self.assertEqual(s["crystal"]["l2"], "off")
        self.assertEqual(s["floor"]["scenario"], cells[0]["scenario"])
        self.assertEqual(s["floor"]["ft_task"], self.dev[0])
        self.assertIn("Please place", s["floor"]["work_order"])
        self.assertEqual(s["cell_key"], X.cell_key(cells[0]["scenario"], cells[0]["seed"]))
        self.assertEqual(set(s["floor"]) - {"ft_task", "work_order"},
                         {"scenario", "profile", "cell_seed", "realtime", "faults", "split", "phase", "shift_id"})
        # the round's exam_hooks swaps the hook for the repeat-family one (lineage 3) on first-time specs too
        self.assertEqual(R.exam_hooks(L3, specs)[0]["hooks"], [R.REPEAT_HOOK])

    def test_refusals(self):
        t = self.dev[0]
        with self.assertRaises(X.Refused):
            self.compile([{"scenario": "P4a/nominal/reg", "rep": 0, "seed": 960000}])
        with self.assertRaises(X.Refused):
            self.compile([{"scenario": f"{t}/v:nope/reg", "rep": 0, "seed": 960000}])
        with self.assertRaises(X.Refused):
            self.compile([{"scenario": f"{t}/nominal/reg", "rep": 0, "seed": 950000}])    # proof block
        with self.assertRaises(X.Refused):
            self.compile([{"scenario": f"{t}/nominal/reg", "rep": 0, "seed": 960017}])    # validation offset scores
        self.assertEqual(len(self.compile([{"scenario": f"{t}/nominal/reg", "rep": 0, "seed": 960017}], validation=True)), 1)
        with self.assertRaises(X.Refused):
            self.compile([{"scenario": f"{t}/nominal/reg", "rep": 0, "seed": 960001}], validation=True)
        with self.assertRaises(X.Refused):
            self.compile([{"scenario": "Ft3-0a1b2c3d", "rep": 0, "seed": 970001}], split="heldout")   # no release
        bad = json.loads((self.tmp / "tasks" / t / "task.json").read_text())
        bad["work_order"] = "Run the simulation episode for T901."
        (self.tmp / "tasks" / t / "task.json").write_text(json.dumps(bad))
        with self.assertRaises(X.Refused):
            self.compile([{"scenario": f"{t}/nominal/reg", "rep": 0, "seed": 960000}])

    def test_bundle_allowlist(self):
        os.environ["JH_TASKS_DIR"] = str(self.tmp / "tasks")
        try:
            b = FT.bundle_tids(self.e, self.tmp / "run")
            self.assertEqual(sorted(b), self.dev)                      # never the held-out or the whole tasks/
            rel = self.tmp / "run" / "heldout" / "tasks" / "T905"
            rel.mkdir(parents=True)
            self.assertNotIn("T905", FT.bundle_tids(self.e, self.tmp / "run"))   # not before the Vault's release
            (self.tmp / "run" / "vault-ft-release.json").write_text("{}")
            self.assertIn("T905", FT.bundle_tids(self.e, self.tmp / "run"))
            # D97: stage.round's entry point sets JH_RUN_DIR, so the lane bundle (stage.box.bundle_task_dirs) carries
            # the released package at the final; before D97 nothing set it and the final's F cells ran without it
            from stage import box as B, round as R  # noqa: PLC0415
            ex = self.tmp / "exam.json"
            ex.write_text(json.dumps(self.e))
            with mock.patch.dict(os.environ, {"JH_EXAM": str(ex)}):
                os.environ.pop("JH_RUN_DIR", None)
                self.assertNotIn("T905", B.bundle_task_dirs())
                with mock.patch.object(R, "do_eval", return_value=[]):
                    R.main(["eval", "--run", str(self.tmp / "run"), "--cand-id", "x", "--cand-dir", str(self.tmp),
                            "--split", "heldout", "--tag", "t", "--scenarios", str(ex)])
                self.assertEqual(os.environ.get("JH_RUN_DIR"), str((self.tmp / "run").resolve()))
                self.assertIn("T905", B.bundle_task_dirs())
                os.environ.pop("JH_RUN_DIR", None)
        finally:
            os.environ.pop("JH_TASKS_DIR", None)


if __name__ == "__main__":
    unittest.main()


class Rule(Base):
    def test_rule_section_dropped_without_the_block_and_filled_with_it(self):
        from stage import ftrule  # noqa: PLC0415
        tpl = (REPO / "pack" / "ADOPTION-RULE.lineage-3.md").read_text()
        self.assertIn(ftrule.OPEN, tpl)
        plain = ftrule.fill(tpl, L3_NO_BLOCK)
        self.assertNotIn("First-time tasks", plain)
        self.assertNotIn("FT_", plain)
        e = dict(self.e)
        e["first_time"] = {**e["first_time"], "split_draw": {"n": 6, "heldout": 2, "dev": 4, "seed_sha256": "ab" * 32,
                                                              "vault": "x/y"}, "heldout_tokens_file": ""}
        filled = ftrule.fill(tpl, e)
        self.assertNotIn("{{FT_", filled)
        self.assertNotIn(ftrule.OPEN, filled)
        self.assertIn("R = 4", filled)
        self.assertIn(f"ΔF > −{e['first_time']['plan']['tol_f']}", filled)
