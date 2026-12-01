"""SPEED ORDER (l12-world/exam.md, Dec 1): RUN/scoring-plan.json (stage/scoringplan.py, stage/round.py plan_arm,
stage/lanes.py JobRun.exclude_cells). Absent plan: the round byte for byte as origin/main's (the round below run by
both modules). R1 alone: every cell still gets a row, one scoring per distinct library. R2/R3: only kept cells run and
score, every scenario stays. Refusals. A restarted part-scored round: same lane job ids, donors, defining arms."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SCEN = [f"P4a/{c}/{p}" for c in ("nominal", "v1:nudge_boat") for p in ("reg", "hard")]
ENV = {"JH_DEV_SPECULATE": "1", "JH_GUARD_WITH_DEV": "1", "JH_SPEC_MARGIN_STOP": "0", "JH_GEN": "0",
       "JH_FAKE_NIGHT_SHIP": "1,3"}


def small_exam(R) -> dict:
    return {**R.EXAM, "nights": 5, "reps": 3, "conditions": ["nominal", "v1:nudge_boat"], "profiles": ["reg", "hard"],
            "guard_profiles": ["reg", "hard"],
            "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000, "guard_base": 961000},
            "seed_scheme": {"kind": "per-cell", "stride": 20}, "dev_on_reps": [0],
            "dev_reps": {"default": 3, "regression": {"reps": 1, "scenarios": ["P4a/nominal/reg"]}}}


def old_round():
    """origin/main's stage/round.py (before the scoring plan), as module stage._round_main."""
    try:
        src = subprocess.run(["git", "-C", str(REPO), "show", "4dd88787:stage/round.py"], capture_output=True, text=True,
                             timeout=30, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    if src.returncode != 0:
        return None
    d = Path(tempfile.mkdtemp(prefix="jh-oldround-"))
    (d / "_round_main.py").write_text(src.stdout.replace("REPO = Path(__file__).resolve().parents[1]", f"REPO = Path({str(REPO)!r})"))
    spec = importlib.util.spec_from_file_location("stage._round_main", d / "_round_main.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Base(unittest.TestCase):
    def setUp(self):
        from stage import round as R
        from stage import scoringplan as SP
        self.R, self.SP = R, SP
        SP._CACHE.clear()
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-plan-"))
        self.run_dir, self.cand = self.tmp / "lineage-t", self.tmp / "cand"
        (self.cand / "skills" / "crystallizer").mkdir(parents=True)
        (self.cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        (self.cand / "settings.json").write_text("{}")
        self.exam = small_exam(R)
        self.env = mock.patch.dict(os.environ, ENV)
        self.env.start()
        os.environ.pop("JH_SCORING_PLAN", None)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.SP._CACHE.clear()

    def patches(self, mod=None):
        mod = mod or self.R
        st = contextlib.ExitStack()
        st.enter_context(mock.patch.object(mod, "EXAM", self.exam))
        st.enter_context(mock.patch.object(mod, "LIBS", self.tmp / "libs"))
        if mod is not self.R:
            st.enter_context(mock.patch.object(self.R, "EXAM", self.exam))
        return st

    def round_and_scores(self, mod=None, run=None):
        mod = mod or self.R
        run = run or self.run_dir
        rd = run / "rounds" / "g0-seed"
        rd.mkdir(parents=True, exist_ok=True)
        gs = self.R.known_scenarios("guard", self.exam)
        (rd / "g0-guard.scenarios.json").write_text(json.dumps({"scenarios": gs, "reps": 3}))
        sf = self.tmp / "dev.json"
        sf.write_text(json.dumps({"scenarios": SCEN, "reps": 3}))
        gf = self.tmp / "guard.json"
        gf.write_text(json.dumps({"scenarios": gs, "reps": 3}))
        with self.patches(mod):
            mod.do_round(run, "g0-seed", self.cand, True)
            dev = mod.do_eval(run, "g0-seed", self.cand, "dev", "g0-dev", sf, True)
            guard = mod.do_eval(run, "g0-seed", self.cand, "guard", "g0-guard", gf, True)
        return dev, guard

    def write_plan(self, rules, kept=None, kind=None, defining=(), run=None):
        run = run or self.run_dir
        run.mkdir(parents=True, exist_ok=True)
        spec = {"schema": 1, "rules": rules, "set_by": "test", "ts": "2026-12-01T06:00:00Z", "defining_arms": list(defining)}
        if kept is not None:
            (run / "scoring-plan").mkdir(exist_ok=True)
            kp = run / "scoring-plan" / "kept.json"
            kp.write_text(json.dumps(kept))
            spec.update(kept_file="scoring-plan/kept.json", kept_sha256=hashlib.sha256(kp.read_bytes()).hexdigest(),
                        list_kind=kind or "uniform")
        (run / "scoring-plan.json").write_text(json.dumps(spec))
        self.SP._CACHE.clear()

    def uniform(self, d: int, g: int) -> dict:
        with self.patches():
            full = self.SP.full_cells(self.exam)
        dev = [f"{c['scenario']}#{c['rep']}#{c['seed']}" for c in full["dev"] if c["rep"] < d]
        guard = [f"{c['scenario']}#{c['rep']}#{c['seed']}" for c in full["guard"] if c["rep"] < g]
        return {"dev": dev, "guard": guard}


def strip(o):
    """Rows / RunScores without wall-clock noise."""
    return json.loads(json.dumps(o, sort_keys=True))


class AbsentPlan(Base):
    def test_absent_plan_is_bit_identical_to_origin_main(self):
        old = old_round()
        if old is None:
            self.skipTest("no git history (CI container): origin/main's round.py is not readable")
        new_dev, new_guard = self.round_and_scores()
        run2 = self.tmp / "lineage-o"
        old_dev, old_guard = self.round_and_scores(old, run2)
        self.assertEqual(strip(new_dev), strip(old_dev))
        self.assertEqual(strip(new_guard), strip(old_guard))
        a = sorted(p.name for p in (self.run_dir / "rounds" / "g0-seed" / "arms").iterdir())
        b = sorted(p.name for p in (run2 / "rounds" / "g0-seed" / "arms").iterdir())
        self.assertEqual(a, b)
        for n in a:
            if n.endswith(".json") and not n.endswith(".cells.json"):
                self.assertEqual(strip(json.loads((self.run_dir / "rounds" / "g0-seed" / "arms" / n).read_text())),
                                 strip(json.loads((run2 / "rounds" / "g0-seed" / "arms" / n).read_text())), n)
        self.assertFalse((self.run_dir / "scoring-plan").exists())
        self.assertFalse(any((self.run_dir / "rounds" / "g0-seed").glob("scoring-plan")))

    def test_lane_runner_without_exclude_key_changes_nothing(self):
        from stage import lanes as L
        specs = [{"seed": 960000 + i, "cell_key": f"P4a-nominal-reg-s{960000 + i}",
                  "floor": {"scenario": "P4a/nominal/reg"}, "jh": {"scenario": "P4a/nominal/reg", "rep": i, "seed": 960000 + i}}
                 for i in range(3)]
        job = {"id": "t", "out_dir": str(self.tmp / "o"), "cells": specs, "lab_commit": "x"}
        j = L.JobRun(job, fleet=object(), ops=object(), ledger=object())
        j.exclude_cells()
        self.assertEqual(j.rows, {})
        self.assertTrue(all(c["status"] == "todo" for c in j.cells.values()))
        j2 = L.JobRun({**job, "exclude": [specs[0]["cell_key"], specs[1]["cell_key"]]}, fleet=object(), ops=object(),
                      ledger=object())
        j2.cells[specs[1]["cell_key"]]["status"] = "running"   # re-adopted: runs to its end
        j2.exclude_cells()
        self.assertEqual(set(j2.rows), {specs[0]["cell_key"]})
        r = j2.rows[specs[0]["cell_key"]]
        self.assertTrue(r["excluded"] and not r["valid"] and r["usd"] == 0.0)
        self.assertEqual(j2.cells[specs[1]["cell_key"]]["status"], "running")
        self.assertEqual(j2.cells[specs[2]["cell_key"]]["status"], "todo")
        src = (REPO / "stage" / "lanes.py").read_text()   # tail duplicates skip excluded running cells
        self.assertIn("k in excluded or ln is None", src)


class R1Only(Base):
    def test_r1_alone_scores_each_distinct_library_once_and_keeps_every_cell(self):
        base_dev, base_guard = self.round_and_scores(run=self.tmp / "lineage-b")
        self.write_plan(["R1"])
        dev, guard = self.round_and_scores()
        self.assertEqual(len(dev), len(base_dev))          # no count change: every cell has its row
        self.assertEqual(len(guard), len(base_guard))
        self.assertEqual([(r["scenarioId"], r["rep"]) for r in dev], [(r["scenarioId"], r["rep"]) for r in base_dev])
        recs = {p.stem: json.loads(p.read_text()) for p in (self.run_dir / "rounds" / "g0-seed" / "scoring-plan").glob("*.json")}
        # nights 0, 2, 4 keep the input library (JH_FAKE_NIGHT_SHIP=1,3): one scores it, the others are cached from it
        offs = {k: v for k, v in recs.items() if k.startswith(("dev-off", "spec-dev-off"))}
        lib_in = {k for k in offs if k in ("dev-off", "dev-off-n2", "dev-off-n4", "spec-dev-off")}
        scored = [k for k in lib_in if offs[k]["outcome"].startswith("scored")]
        self.assertEqual(len(scored), 1, offs)       # the speculative pair (D64) scores the input library once
        self.assertLessEqual({offs[k]["outcome"] for k in lib_in - set(scored)},
                             {"cached", "speculative pair (D64): its rows"})   # the adopting night: D64's own path
        self.assertEqual({offs[k]["cached_from"] for k in lib_in - set(scored)}, {f"g0-seed/{scored[0]}"})
        self.assertTrue(offs["dev-off-n1"]["outcome"].startswith("scored"))
        self.assertTrue(offs["dev-off-n3"]["outcome"].startswith("scored"))
        # the cached nights' night scores are the scoring night's
        for r in dev:
            ns = r["metrics"]["night_scores"]
            self.assertEqual(ns[0], ns[2])
            self.assertEqual(ns[0], ns[4])

    def test_r1_key_covers_harness_library_and_world(self):
        self.write_plan(["R1"])
        lib = self.tmp / "lib"
        (lib / "library").mkdir(parents=True)
        (lib / "library" / "r1.py").write_text("x = 1\n")
        with self.patches():
            plan = self.SP.load(self.run_dir)
            k0 = plan.r1_key(lib, self.cand, "dev-off", {})
            (self.cand / "settings.json").write_text('{"a": 1}')            # harness
            k1 = plan.r1_key(lib, self.cand, "dev-off", {})
            (lib / "library" / "r1.py").write_text("x = 2\n")                # library bytes
            k2 = plan.r1_key(lib, self.cand, "dev-off", {})
            k3 = plan.r1_key(lib, self.cand, "dev-on", {})                    # arm kind
            k4 = plan.r1_key(lib, self.cand, "dev-off", {"vla": "abc"})       # learned skill
            with mock.patch.dict(os.environ, {"JH_SRC_REF": "deadbeef"}):    # box bundle
                k5 = plan.r1_key(lib, self.cand, "dev-off", {})
            (self.cand / "skills" / "crystallizer" / "recipe.json").write_text('{"night": 1}')   # night-only file
            k6 = plan.r1_key(lib, self.cand, "dev-off", {})
        self.assertEqual(len({k0, k1, k2, k3, k4, k5}), 6)
        self.assertEqual(k6, k2)


class Cuts(Base):
    def test_uniform_cut_runs_and_scores_only_kept_cells_every_scenario_stays(self):
        self.write_plan(["R1", "R2", "R3"], self.uniform(1, 2))
        with self.patches():
            plan = self.SP.load(self.run_dir)
            exp = plan.expected()
            full = plan.full_counts()
        dev, guard = self.round_and_scores()
        self.assertEqual(len(dev), exp["dev"])
        self.assertEqual(len(guard), exp["guard"])
        self.assertLess(exp["dev"], full["dev"])
        self.assertEqual({r["scenarioId"] for r in dev}, set(SCEN))      # every scenario in the objective
        self.assertTrue(all(r["rep"] == 0 for r in dev))
        self.assertTrue(all(r["rep"] < 2 for r in guard))
        arms = self.run_dir / "rounds" / "g0-seed" / "arms"
        for p in arms.glob("dev-off*.plan.json"):
            rows = json.loads(p.read_text())
            ran = [r for r in rows if not r.get("excluded")]
            self.assertTrue(all(r["rep"] == 0 for r in ran), p.name)    # no non-kept cell was run
        self.assertEqual(self.SP.check(self.run_dir), [])

    def test_rows_of_non_kept_cells_scored_before_the_plan_are_ignored(self):
        self.round_and_scores()                                             # every cell scored, no plan
        self.write_plan(["R1", "R2", "R3"], self.uniform(1, 1))
        sf = self.tmp / "dev.json"
        with self.patches():
            self.SP._CACHE.clear()
            dev = self.R.do_eval(self.run_dir, "g0-seed", self.cand, "dev", "g0-dev", sf, True)
        self.assertTrue(dev and all(r["rep"] == 0 for r in dev))

    def test_refusals(self):
        u = self.uniform(1, 1)
        cases = {
            "train": {**u, "dev": u["dev"] + ["train:P4a/nominal/reg#0#940100"]},
            "no seed": {**u, "dev": [k for k in u["dev"] if not k.startswith("P4a/nominal/hard#")]},
            "regression": {**u, "dev": [k for k in u["dev"] if not k.startswith("P4a/nominal/reg#")]},
            "foreign": {**u, "guard": u["guard"] + ["P4a/nominal/reg#9#999999"]},
        }
        for why, kept in cases.items():
            self.write_plan(["R1", "R2"], kept)
            with self.patches(), self.subTest(why), self.assertRaises(SystemExit):
                self.SP.load(self.run_dir)
        self.write_plan(["R1", "R2"], u)
        spec = json.loads((self.run_dir / "scoring-plan.json").read_text())
        for bad in ({"kept_sha256": "0" * 64}, {"rules": ["R1", "R5"]}, {"rules": ["R2"]}, {"list_kind": "result-selected"},
                    {"list_kind": "uniform", "defining_arms": ["g0-seed/dev-off"]}, {"set_by": ""}):
            (self.run_dir / "scoring-plan.json").write_text(json.dumps({**spec, **bad}))
            self.SP._CACHE.clear()
            with self.patches(), self.subTest(bad), self.assertRaises(SystemExit):
                self.SP.load(self.run_dir)

    def test_a_plan_the_lineage_process_did_not_load_is_refused(self):
        self.write_plan(["R1"])
        with self.patches(), mock.patch.dict(os.environ, {"JH_SCORING_PLAN": "none"}), self.assertRaises(SystemExit):
            self.R.scoring_plan(self.run_dir)


class Restart(Base):
    """A round part-scored before the plan (lineage 12 gen 0): lane job ids unchanged, donor rows, defining arms."""

    def test_job_ids_are_unchanged_under_the_plan(self):
        seen = []

        def rc(run, cand_id, phase, split, cells, lib_pkg, l2_on, cand_dir, fake, out_dir, *a, **kw):
            seen.append((self.R.job_id(run, cand_id, phase, cells, lib_pkg, out_dir), sorted((kw.get("job_extra") or {}).get("exclude") or [])))
            return [self.R.excluded_row(c) if self.R.lane_key(c) in set((kw.get("job_extra") or {}).get("exclude") or [])
                    else {**c, "valid": True, "success": True, "strict": True, "usd": 0.0} for c in cells]
        lib = self.tmp / "lib"
        (lib / "library").mkdir(parents=True)
        (lib / "library" / "r1.py").write_text("x = 1\n")
        self.run_dir.mkdir(parents=True)
        with self.patches():
            cells = self.R.dev_off_cells(SCEN, 3, self.exam)
            with mock.patch.object(self.R, "run_cells", rc):
                self.R.arm(self.run_dir, "g0-seed", "dev-off", "dev", cells, lib, False, self.cand, True, "dev-off-n2", night=2)
                self.write_plan(["R1", "R2"], self.uniform(1, 1))
                (self.run_dir / "rounds" / "g0-seed" / "arms" / "dev-off-n2.json").unlink()
                self.R.arm(self.run_dir, "g0-seed", "dev-off", "dev", cells, lib, False, self.cand, True, "dev-off-n2", night=2)
        self.assertEqual(seen[0][0], seen[1][0])          # same lane job id: running lanes are re-adopted
        self.assertEqual(seen[0][1], [])
        self.assertEqual(len(seen[1][1]), sum(1 for c in cells if c["rep"] > 0))

    def _part_scored(self, kind, defining=()):
        """Night arms of the input library with lane state from before the plan: night 2 has rep-0 rows of 2 scenarios,
        night 4 of all 4 scenarios, night 0 (voided) of everything."""
        self.round_and_scores(run=self.tmp / "lineage-x")       # libraries + nights exist there; copy the round, drop arms
        shutil.copytree(self.tmp / "lineage-x", self.run_dir)
        rd = self.run_dir / "rounds" / "g0-seed"
        st = json.loads((rd / "round.json").read_text())
        st["library_outs"] = [p.replace("lineage-x", "lineage-t") if "lineage-x" in p else p for p in st["library_outs"]]
        (rd / "round.json").write_text(json.dumps(st))
        for p in (rd / "arms").glob("dev-*"):
            if p.name not in ("dev-off.json", "dev-on.json"):
                p.unlink()
        for p in (rd / "arms").glob("g0-guard*.json"):
            if not p.name.endswith(".cells.json"):
                p.unlink()
        (rd / "night-void.json").write_text(json.dumps({"nights": {"0": {"reason": "test", "by": "t", "ts": "x"}}}))
        sj = json.loads((rd / "spec" / "spec.json").read_text())   # the live gen-0 shape: night 0 adopted the pair
        (rd / "spec" / "spec.json").write_text(json.dumps({**sj, "state": "assigned", "night": 0}))
        with self.patches():
            cells = self.R.dev_off_cells(SCEN, 3, self.exam)

        def state(name, keep):
            d = rd / "shifts" / name / "_lanes"
            d.mkdir(parents=True, exist_ok=True)
            rows = {self.R.lane_key(c): {**c, "cell_key": self.R.lane_key(c), "valid": True, "success": True,
                                         "strict": True, "usd": 0.0, "donor_mark": name} for c in cells if keep(c)}
            (d / "state.json").write_text(json.dumps({"id": name, "rows": rows, "cells": {}}))
        state("dev-off-n2", lambda c: c["rep"] == 0 and c["scenario"] in SCEN[:2])
        state("dev-off-n4", lambda c: c["rep"] == 0)
        self.write_plan(["R1", "R2", "R3"], self.uniform(1, 1), kind=kind, defining=defining)
        return rd

    def test_uniform_takes_rows_other_nights_finished_own_first(self):
        rd = self._part_scored("uniform")
        sf = self.tmp / "dev.json"
        sf.write_text(json.dumps({"scenarios": SCEN, "reps": 3}))
        with self.patches():
            self.R.do_round(self.run_dir, "g0-seed", self.cand, True)
        n2 = json.loads((rd / "arms" / "dev-off-n2.plan.json").read_text())
        kept = {r["scenario"]: r for r in n2 if r["rep"] == 0}
        # own cells (pulled results of its own job) are its own; the rest come from nights that finished them, in night
        # order (uniform: the voided night 0's arm may give: same library bytes, no results selected the list)
        self.assertFalse(kept[SCEN[0]].get("cached_from"))
        self.assertEqual(kept[SCEN[2]].get("cached_from"), "g0-seed/dev-off")
        self.assertTrue(all(r.get("excluded") for r in n2 if r["rep"] > 0))
        rec = json.loads((rd / "scoring-plan" / "dev-off-n2.json").read_text())
        self.assertTrue(rec["outcome"].startswith("scored"))
        self.assertEqual(json.loads((rd / "scoring-plan" / "dev-off-n4.json").read_text())["cached_from"], "g0-seed/dev-off-n2")
        # night 0 is voided: its prefetched guard arm is not run under the plan (its dev pair, the speculative pair
        # adopted before the plan, is never called again and never read: _kept_nights drops night 0)
        self.assertEqual(json.loads((rd / "scoring-plan" / "g0-guard.json").read_text())["outcome"],
                         "voided night (D95): not run, never scored")
        self.assertEqual(json.loads((rd / "arms" / "g0-guard.plan.json").read_text()), [])

    def test_result_selected_never_uses_the_defining_arm(self):
        rd = self._part_scored("result-selected", defining=["g0-seed/dev-off", "g0-seed/dev-on", "g0-seed/g0-guard"])
        with self.patches():
            self.R.do_round(self.run_dir, "g0-seed", self.cand, True)
        for p in (rd / "arms").glob("*.plan.json"):
            for r in json.loads(p.read_text()):
                self.assertNotEqual(r.get("cached_from"), "g0-seed/dev-off", p.name)
                self.assertNotEqual(r.get("donor_mark"), "dev-off", p.name)
        n2 = json.loads((rd / "arms" / "dev-off-n2.plan.json").read_text())
        self.assertEqual({r.get("donor_mark") for r in n2 if r["rep"] == 0 and r["scenario"] in SCEN[2:]}, {"dev-off-n4"})


class ReviewFixes(Base):
    """jh-l12-prune-review (research/L12-speed/prune-review.md) M2/M3/m1/m5, reproductions reused as tests."""

    def _plan_round(self, run=None):
        self.write_plan(["R1", "R2", "R3"], self.uniform(2, 2), run=run)
        return self.round_and_scores(run=run)

    def test_M3_a_waiter_on_an_owner_that_never_runs_fails_instead_of_hanging(self):
        import threading
        self.write_plan(["R1", "R2", "R3"], self.uniform(2, 2))
        self.round_and_scores(run=self.tmp / "lineage-x")
        lib = Path(json.loads((self.tmp / "lineage-x" / "rounds" / "g0-seed" / "round.json").read_text())["library_outs"][0])
        err = []
        with self.patches(), mock.patch.dict(os.environ, {"JH_SCORING_PLAN_WAIT_S": "1"}):
            cells = self.R.dev_off_cells(SCEN, 3, self.exam)
            self.R.plan_preclaim(self.run_dir, "g0-seed", [("dev-off-n2", "dev-off", "dev", cells, lib, False, self.cand, 2)])

            def spec():
                try:
                    self.R.arm(self.run_dir, "g0-seed", "dev-off", "dev", cells, lib, False, self.cand, True, "spec-dev-off")
                except RuntimeError as e:
                    err.append(str(e))
            with mock.patch.object(self.SP.Plan.wait_rows, "__defaults__", (0.2, None)):
                th = threading.Thread(target=spec, daemon=True)
                th.start()
                th.join(20)
        self.assertFalse(th.is_alive())
        self.assertTrue(err and "waited" in err[0], err)

    def test_M3_restart_after_a_night_adopted_the_speculative_pair(self):
        """Gen-1 shape: night 2 (not night 0) adopts the speculative pair; the unit dies before the speculative arm and
        night 2's arm finished; the restarted round must finish (no wait on a preclaimed owner) with night 2's plan rows."""
        import threading
        with mock.patch.dict(os.environ, {"JH_FAKE_NIGHT_SHIP": "0,1,3"}):
            self._plan_round()
            rd = self.run_dir / "rounds" / "g0-seed"
            sj = json.loads((rd / "spec" / "spec.json").read_text())
            k = int(sj["night"])
            self.assertIn(k, (2, 4))
            name = f"dev-off-n{k}"
            for p in [rd / "arms" / f"{name}.plan.json", rd / "arms" / "spec-dev-off.plan.json",
                      rd / "arms" / f"dev-on-n{k}.plan.json", rd / "arms" / "spec-dev-on.plan.json"]:
                if p.exists():
                    p.unlink()
            shutil.rmtree(self.run_dir / "scoring-plan" / "r1")      # the dead process's claims: gone with it
            st = json.loads((rd / "round.json").read_text())
            st.pop("done", None)
            (rd / "round.json").write_text(json.dumps(st))
            done = threading.Event()

            def again():
                with self.patches():
                    self.R.do_round(self.run_dir, "g0-seed", self.cand, True)
                done.set()
            with mock.patch.object(self.SP.Plan.wait_rows, "__defaults__", (0.2, None)):
                th = threading.Thread(target=again, daemon=True)
                th.start()
                th.join(90)
            self.assertTrue(done.is_set(), "the restarted round hung")
            self.assertTrue((rd / "arms" / f"{name}.plan.json").exists())
            self.assertTrue((rd / "arms" / "spec-dev-off.plan.json").exists())   # the R1 owner's rows stay

    def test_M2_the_final_and_a_rescore_never_take_round_rows(self):
        self._plan_round()
        gs = self.R.known_scenarios("guard", self.exam)
        sf = self.tmp / "fdev.json"
        sf.write_text(json.dumps({"scenarios": SCEN, "reps": 3}))
        gf = self.tmp / "fguard.json"
        gf.write_text(json.dumps({"scenarios": gs, "reps": 3}))
        with self.patches():
            self.R.do_eval(self.run_dir, "g0-seed", self.cand, "dev", "final-champ-dev", sf, True)
            self.R.do_eval(self.run_dir, "g0-seed", self.cand, "guard", "final-champ-guard", gf, True)
            self.R.do_eval(self.run_dir, "g0-seed", self.cand, "dev", "g1-champ-repeat", sf, True)
        recs = {p.stem: json.loads(p.read_text()) for p in (self.run_dir / "rounds" / "g0-seed" / "scoring-plan").glob("*.json")}
        for n, r in recs.items():
            if n.startswith(("final-", "g1-champ-repeat")):
                src = str(r.get("cached_from") or "")
                own = n.rsplit("-n", 1)[0] if "-n" in n else n
                self.assertTrue(not src or src.split("/")[1].startswith(own), (n, src))   # only its own nights
        # within the final's own nights R1 still applies (nights 0, 2, 4 keep the input library)
        self.assertTrue(any(r.get("outcome") == "cached" for n, r in recs.items() if n.startswith("final-champ-dev-off")))

    def test_roles(self):
        R = self.R
        self.assertIsNone(R.plan_role("g0-jane-harness-seed", "dev-off-n2", "dev-off"))     # gen-0 keys unchanged
        self.assertIsNone(R.plan_role("g0-jane-harness-seed", "spec-dev-off", "dev-off"))
        self.assertEqual(R.plan_role("g1-abc", "dev-off-n2", "dev-off"), "g1-abc")
        self.assertEqual(R.plan_role("g1-abc", "spec-dev-on", "dev-on"), "g1-abc")
        self.assertEqual(R.plan_role("g0-seed", "g1-champ-repeat-off-n3", "g1-champ-repeat-off"), "g0-seed/g1-champ-repeat-off")
        self.assertEqual(R.plan_role("g0-seed", "g1-champ-repeat-guard-n3", "g1-champ-repeat-guard"), "g0-seed/g1-champ-repeat-guard")
        self.assertEqual(R.plan_role("g0-seed", "final-champ-dev-off", "final-champ-dev-off"), "g0-seed/final-champ-dev-off")
        self.assertNotEqual(R.plan_role("g1-null", "dev-off-n1", "dev-off"),                 # m1: null vs repeat
                            R.plan_role("g0-seed", "g1-champ-repeat-off-n1", "g1-champ-repeat-off"))

    def test_m5_a_reused_pid_is_not_the_claimant(self):
        self.write_plan(["R1"])
        with self.patches():
            plan = self.SP.load(self.run_dir)
            c = plan.claim("0", "k" * 64, "a/x")
            self.assertTrue(plan._alive(c))
            self.assertFalse(plan._alive({**c, "pid_start": "1"}))           # same pid, another start time
            self.assertFalse(plan._alive({**c, "pid": 999999999, "pid_start": None}))
            self.assertTrue(plan._alive({**c, "pid_start": None}))           # a claim written before pid_start


class PlanCheck(Base):
    """jh-l12-plancheck (research/L12-speed/plancheck.md): the live lineage-12 gen-0 case. Arms part-scored before the plan
    had pulled results of cells the plan does not keep; the lane job keeps a done cell's row even when it is excluded
    (lanes.JobRun.exclude_cells), so the arm's plan cache carried those rows (45 per start-library arm on the live run)
    and `stage.scoringplan check` failed. The scores never read them (plan_rows); the cache now never holds them."""

    _part_scored = Restart._part_scored

    def _lanes_like(self, real):
        """run_cells as the real lane job answers it: a cell with a result already pulled in out_dir/_lanes*/state.json
        keeps that row, excluded or not (JobRun.exclude_cells only excludes `todo` cells); the rest as the fake lanes."""
        R = self.R

        def rc(run, cand_id, phase, split, cells, lib_pkg, l2_on, cand_dir, fake, out_dir, *a, **kw):
            rows = real(run, cand_id, phase, split, cells, lib_pkg, l2_on, cand_dir, fake, out_dir, *a, **kw)
            pulled = {}
            for sp in sorted(Path(out_dir).glob("_lanes*/state.json")):
                pulled.update(json.loads(sp.read_text()).get("rows") or {})
            return [pulled.get(R.lane_key(r)) or r for r in rows]
        return rc

    def _pre_plan_state(self, rd, name, cells, keep):
        d = rd / "shifts" / name / "_lanes"
        d.mkdir(parents=True, exist_ok=True)
        rows = {self.R.lane_key(c): {**c, "cell_key": self.R.lane_key(c), "valid": True, "success": True, "strict": True,
                                     "usd": 0.0, "pre_plan": name} for c in cells if keep(c)}
        (d / "state.json").write_text(json.dumps({"id": name, "rows": rows, "cells": {}}))
        return rows

    def test_pre_plan_non_kept_results_never_enter_a_plan_cache(self):
        rd = self._part_scored("uniform")
        R = self.R
        with self.patches():
            cells = R.dev_off_cells(SCEN, 3, self.exam)
            gs = R.known_scenarios("guard", self.exam)
            gcells = R.guard_cells(gs, 3)
            plan = self.SP.load(self.run_dir)
        # the live shape: night 2 (R1 owner of the input library) finished kept AND non-kept cells before the plan;
        # night 2's guard arm too; nights 4 (same library) take night 2's rows
        pre = self._pre_plan_state(rd, "dev-off-n2", cells, lambda c: c["scenario"] in SCEN[:2])
        gpre = self._pre_plan_state(rd, "g0-guard-n2", gcells, lambda c: True)
        n_nk = sum(1 for r in pre.values() if not plan.is_kept("dev", r["scenario"], r["seed"]))
        g_nk = sum(1 for r in gpre.values() if not plan.is_kept("guard", r["scenario"], r["seed"]))
        self.assertGreater(n_nk, 0)
        self.assertGreater(g_nk, 0)
        sf = self.tmp / "dev.json"
        sf.write_text(json.dumps({"scenarios": SCEN, "reps": 3}))
        gf = self.tmp / "guard.json"
        gf.write_text(json.dumps({"scenarios": gs, "reps": 3}))
        with self.patches(), mock.patch.object(R, "run_cells", self._lanes_like(R.run_cells)):
            R.do_round(self.run_dir, "g0-seed", self.cand, True)      # the restarted round finishes its arms
            dev = R.do_eval(self.run_dir, "g0-seed", self.cand, "dev", "g0-dev", sf, True)
            guard = R.do_eval(self.run_dir, "g0-seed", self.cand, "guard", "g0-guard", gf, True)
            exp = plan.expected()
        self.assertEqual(self.SP.check(self.run_dir), [])
        self.assertEqual(len(dev), exp["dev"])                     # every arm scored on the kept cells only
        self.assertEqual(len(guard), exp["guard"])
        for p in (rd / "arms").glob("*.plan.json"):
            split = "guard" if "guard" in p.name else "dev"
            for r in json.loads(p.read_text()):
                if not plan.is_kept(split, r["scenario"], r["seed"]):
                    self.assertTrue(r.get("excluded") and not r.get("valid") and "pre_plan" not in r, p.name)
        n2 = json.loads((rd / "arms" / "dev-off-n2.plan.json").read_text())
        self.assertEqual(sum(1 for r in n2 if r.get("excluded_with_result")), n_nk)
        self.assertTrue(any(r.get("pre_plan") == "dev-off-n2" for r in n2))   # its kept pre-plan rows are its own
        rec = json.loads((rd / "scoring-plan" / "dev-off-n2.json").read_text())
        self.assertEqual(rec["excluded_with_result"], n_nk)
        self.assertEqual(rec["excluded_never_run"] + n_nk, rec["not_kept"])
        g2 = json.loads((rd / "arms" / "g0-guard-n2.plan.json").read_text())
        self.assertEqual(sum(1 for r in g2 if r.get("excluded_with_result")), g_nk)
        self.assertEqual(json.loads((rd / "scoring-plan" / "dev-off-n4.json").read_text())["cached_from"],
                         "g0-seed/dev-off-n2")

    def test_normalize_rewrites_an_old_cache_with_a_backup_and_the_same_score(self):
        rd = self._part_scored("uniform")
        R = self.R
        with self.patches():
            cells = R.dev_off_cells(SCEN, 3, self.exam)
            self._pre_plan_state(rd, "dev-off-n2", cells, lambda c: c["scenario"] in SCEN[:2])
            sf = self.tmp / "dev.json"
            sf.write_text(json.dumps({"scenarios": SCEN, "reps": 3}))
            # the cache as origin/main's plan_arm wrote it (07:21Z live): plan_kept_only absent
            with mock.patch.object(R, "run_cells", self._lanes_like(R.run_cells)), \
                    mock.patch.object(R, "plan_kept_only", lambda plan, rows, split, cells=None: rows):
                R.do_round(self.run_dir, "g0-seed", self.cand, True)
            before = R.do_eval(self.run_dir, "g0-seed", self.cand, "dev", "g0-dev", sf, True)
            probs = self.SP.check(self.run_dir)
            self.assertTrue(any("non-kept cells carry a scored row" in p for p in probs), probs)   # the live failure
            files = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (rd / "arms").glob("*.plan.json")}
            dry = self.SP.normalize(self.run_dir)
            self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files}, files)    # a dry run writes nothing
            bdir = self.tmp / "backup"
            recs = self.SP.normalize(self.run_dir, apply=True, backup=bdir)
            self.assertEqual([(r["file"], r["rewritten"]) for r in recs], [(r["file"], r["rewritten"]) for r in dry])
            self.assertGreater(sum(r["rewritten"] for r in recs), 0)
            self.assertEqual(self.SP.check(self.run_dir), [])
            for r in recs:
                p = self.run_dir / r["file"]
                self.assertEqual(p.stat().st_mtime_ns, files[p][1], r["file"])     # lastArmAt reads the mtime
                if r["rewritten"]:
                    self.assertEqual((bdir / r["file"]).read_bytes(), files[p][0])
                else:
                    self.assertEqual(p.read_bytes(), files[p][0])
            after = R.do_eval(self.run_dir, "g0-seed", self.cand, "dev", "g0-dev", sf, True)
            self.assertEqual(strip(after), strip(before))                       # the score is the same
            self.assertEqual(sum(r["rewritten"] for r in self.SP.normalize(self.run_dir, apply=True, backup=bdir)), 0)


class PackDigest(unittest.TestCase):
    """The pack: R1 alone leaves the exam digest; a cut moves it (expected counts + plan files)."""

    def test_digest(self):
        core = Path.home() / "src" / "hegemon" / "core" / "cli.ts"
        exam = REPO / "pack" / "exams" / "lineage-12.json"
        if not core.exists() or not exam.exists() or shutil.which("node") is None:
            self.skipTest("no hegemon core / node here")
        tmp = Path(tempfile.mkdtemp(prefix="jh-plan-digest-"))
        try:
            def digest(runs: Path) -> str:
                r = subprocess.run(["timeout", "180", "node", str(core), "domains", "--pack", "pack"], cwd=REPO,
                                   capture_output=True, text=True, env={**os.environ, "JH_EXAM": str(exam), "JH_RUNS": str(runs)})
                line = [x for x in (r.stdout + r.stderr).splitlines() if " exam " in x]
                self.assertTrue(line, r.stdout + r.stderr)
                return line[0].split(" exam ")[1].split()[0]
            d0 = digest(tmp / "none")
            run = tmp / "r1" / "lineage-12"
            run.mkdir(parents=True)
            (run / "scoring-plan.json").write_text(json.dumps({"rules": ["R1"], "set_by": "t", "ts": "x"}))
            self.assertEqual(digest(tmp / "r1"), d0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
