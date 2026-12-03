"""L13 B3 wiring (jh-l13-dynwire): stage/round.py compiles and runs the exam's DYNAMICS cells (stage/dyncells.py) in
rounds, re-scores, finals and guards: L2 off only, their own tasks.kit.dynbatch lane job, the arm's library as the
reflex, rows tagged dyn_known with the run score as the RunScore. Without the exam's `dynamics` block every cell,
row and job is the base commit's (stage/round.py at 89914cce, loaded beside the current one)."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import dyncells as DC
from stage import exam as X
from stage import lanes
from stage import round as R
from stage import scoringplan as SP
from stage import seedcheck as SC
from stage import toplines as TL
from stage.tests import test_lanes as TLN
from tasks.kit.dyn import spec as DS

REPO = Path(__file__).resolve().parents[2]
BASE_COMMIT = "89914cce"
EXAMS = sorted((REPO / "pack" / "exams").glob("lineage-*.json"))
L12 = json.loads((REPO / "pack" / "exams" / "lineage-12.json").read_text())


def l13(reps: int = 2, guard: bool = True) -> dict:
    e = json.loads(json.dumps(L12))
    e["lab_commit"] = "9ddb6bf"
    t = {"conditions": ["nominal", "v:lat0", "v:lat20"], "profiles": ["reg"], "category": "roll-stop", "task_type": "trap"}
    if guard:
        t["guard_profiles"] = ["reg"]
    e["dynamics"] = {"tasks": {"T1350": t}, "reps": reps}
    return e


_BASE = {}


def base_round():
    """stage/round.py at BASE_COMMIT as its own module (skips when git cannot show it)."""
    if "m" in _BASE:
        return _BASE["m"]
    r = subprocess.run(["git", "-C", str(REPO), "show", f"{BASE_COMMIT}:stage/round.py"], capture_output=True, text=True,
                       timeout=30, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if r.returncode != 0:
        raise unittest.SkipTest(f"git show {BASE_COMMIT}: {r.stderr.strip()[:200]}")
    d = Path(tempfile.mkdtemp(prefix="round-base-"))
    f = d / "round_base.py"
    src = r.stdout.replace("REPO = Path(__file__).resolve().parents[1]", f"REPO = Path({str(REPO)!r})", 1)
    f.write_text(src)
    spec = importlib.util.spec_from_file_location("round_base", f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    shutil.rmtree(d, ignore_errors=True)
    _BASE["m"] = m
    return m


def outcome(fn, *a, **k):
    try:
        return ("ok", fn(*a, **k))
    except Exception as e:  # noqa: BLE001 - both modules must fail alike
        return ("raised", type(e).__name__)


class StaticPathIsTheBaseCommits(unittest.TestCase):
    """Every exam in pack/exams (none has a dynamics block): cells, guard cells, help-on cells, fake rows, scores and
    arm backends exactly as stage/round.py at BASE_COMMIT computed them."""

    def test_cells_rows_scores_backends(self):
        B = base_round()
        compared = []
        for f in EXAMS:
            e = json.loads(f.read_text())
            if TL.on(e):   # static-only baseline skips exams with a dynamics block (L13+)
                continue
            self.assertFalse(TL.on(e), f.name)
            with mock.patch.object(R, "EXAM", e), mock.patch.object(B, "EXAM", e):
                for mod in (R, B):
                    self.assertIs(mod.EXAM, e)
                dev = outcome(R.known_scenarios, "dev", e)
                if dev[0] != "ok":
                    continue
                scen = dev[1]
                compared.append(f.name)
                gscen = R.known_scenarios("guard", e)
                for name, call in (
                        ("dev-off", lambda m: m.dev_off_cells(scen, e["reps"])),
                        ("dev-on", lambda m: m.cells_for("dev", scen, e.get("dev_on_reps", [0]))),
                        ("guard", lambda m: m.guard_cells(gscen, int(e["reps"]))),
                        ("train", lambda m: m.train_cells())):
                    self.assertEqual(outcome(call, R), outcome(call, B), (f.name, name))
                self.assertIs(R.static_only(scen), scen)
                self.assertEqual(R.dyn_dev_cells(), [])
                cells = R.dev_off_cells(scen, e["reps"])[:12]
                fake = [R.run_cells(Path("/nonexistent/run"), "c1", "dev-off", "dev", cells, Path("lib-x"), l2, None, True,
                                    Path("/nonexistent/out")) for l2 in (False, True)]
                fake_b = [B.run_cells(Path("/nonexistent/run"), "c1", "dev-off", "dev", cells, Path("lib-x"), l2, None,
                                      True, Path("/nonexistent/out")) for l2 in (False, True)]
                self.assertEqual(fake, fake_b, f.name)
                self.assertEqual(R.to_runscores(fake[0], fake[1], "t"), B.to_runscores(fake_b[0], fake_b[1], "t"))
                rows = fake[0] + [{"valid": True, "success": True, "subgoals": {"stages": {"of": 2, "run_score": 0.75}}}]
                self.assertEqual([R.cell_score(r) for r in rows], [B.cell_score(r) for r in rows], f.name)
                self.assertEqual(R.arm_backends(cells, False, "dev-off"), B.arm_backends(cells, False, "dev-off"), f.name)
                tc = [{"scenario": "T399/nominal/reg", "rep": 0, "seed": 940100}]
                for split in ("train", "guard", "dev"):
                    self.assertEqual(outcome(R.cold_exposure_guard, split, tc), outcome(B.cold_exposure_guard, split, tc))
        self.assertIn("lineage-12.json", compared)
        self.assertGreaterEqual(len(compared), 10)

    def test_full_cells_without_the_key(self):
        for f in EXAMS[-3:]:
            e = json.loads(f.read_text())
            got = outcome(SP.full_cells, e)
            if got[0] == "ok":
                self.assertFalse([c for k in got[1].values() for c in k if TL.is_dyn(c["scenario"], l13())])


class Cells(unittest.TestCase):
    def test_round_dev_cells_are_dyncells(self):
        e = l13(reps=3)
        with mock.patch.object(R, "EXAM", e):
            got = R.dyn_dev_cells()
        self.assertEqual([(c["scenario"], c["rep"], c["seed"]) for c in got], DC.cells(e))
        self.assertEqual(len(got), 9)

    def test_mixed_dev_off_cells_keep_the_static_cells(self):
        B = base_round()
        e = l13()
        st = R.known_scenarios("dev", e)
        dyn = DC.scenarios(e)
        with mock.patch.object(R, "EXAM", e), mock.patch.object(B, "EXAM", e):
            got = R.dev_off_cells(st + dyn, e["reps"])
            want_static = B.dev_off_cells(st, e["reps"])
        self.assertEqual(got[:len(want_static)], want_static)
        self.assertEqual(got[len(want_static):], R.dyn_dev_cells(e))
        self.assertEqual(R.static_only(st + dyn, e), st)

    def test_guard_cells_on_the_guard_page(self):
        B = base_round()
        e = l13()
        gs = R.known_scenarios("guard", e)
        dg = DC.guard_scenarios(e)
        self.assertEqual(dg, ["T1350/nominal/reg", "T1350/v:lat0/reg", "T1350/v:lat20/reg"])
        with mock.patch.object(R, "EXAM", e), mock.patch.object(B, "EXAM", e):
            got = R.guard_cells(gs + dg, 3)
            want = B.guard_cells(gs, 3)
        self.assertEqual(got[:len(want)], want)
        dyn = got[len(want):]
        self.assertEqual([c["seed"] for c in dyn], [961000, 961001, 961002, 961040, 961041, 961042, 961080, 961081, 961082])
        for c in dyn:
            X.check_seed(c["seed"], "guard")
        self.assertEqual(DC.guard_scenarios(l13(guard=False)), [])
        with self.assertRaises(ValueError):
            DC.seed_of("guard", "T1350/nominal/reg", 16)
        with self.assertRaises(ValueError):
            DC.seed_of("train", "T1350/nominal/reg", 0)

    def test_scoring_plan_and_seed_check_know_them(self):
        e = l13(reps=2)
        with mock.patch.object(R, "EXAM", e):
            fc = SP.full_cells(e)
        dyn_dev = [c for c in fc["dev"] if TL.is_dyn(c["scenario"], e)]
        self.assertEqual(dyn_dev, R.dyn_dev_cells(e))
        self.assertFalse([c for c in fc["dev-on"] if TL.is_dyn(c["scenario"], e)])
        self.assertEqual(len([c for c in fc["guard"] if TL.is_dyn(c["scenario"], e)]), 3 * int(e["reps"]))
        new = SC.ft_new(e)
        self.assertEqual(len(new["dynamics guard"]), 3 * int(e["reps"]))
        self.assertIn(("T1350", 961040), new["dynamics guard"])
        self.assertNotIn("dynamics guard", SC.ft_new(l13(guard=False)))

    def test_cold_exposure_dynamics_are_known(self):
        e = l13()
        dyn = R.dyn_cells("guard", DC.guard_scenarios(e), e, [0])
        with mock.patch.object(R, "EXAM", e):
            R.cold_exposure_guard("guard", dyn)
            with self.assertRaises(ValueError):   # a first-time task is still refused as guard
                R.cold_exposure_guard("guard", dyn + [{"scenario": "T399/nominal/reg", "rep": 0, "seed": 961000}])


class Compile(unittest.TestCase):
    def setUp(self):
        self.lib = Path(tempfile.mkdtemp(prefix="dynlib-"))
        (self.lib / "library").mkdir()
        (self.lib / "library" / "r1.py").write_text("X = 1\n")
        self.addCleanup(shutil.rmtree, self.lib, True)

    def test_specs_name_the_installed_library(self):
        e = l13()
        cells = R.dyn_dev_cells(e)
        sp = DC.compile_cells(cells, "dev", "dev-off", False, self.lib, candidate="g1-c1")
        prefix = f"jhlib_{X.files_sha(self.lib)}"   # stage/box.py install_library's name
        self.assertEqual(prefix, X.library_module(self.lib).split(".")[0])
        self.assertEqual({s["params"]["dyn"]["reflex"]["lib_prefix"] for s in sp}, {prefix})
        self.assertEqual({s["params"]["dyn"]["reflex"]["source"] for s in sp}, {"library"})
        self.assertEqual(lanes.batch_module(sp), "tasks.kit.dynbatch")
        self.assertEqual([s["cell_key"] for s in sp], [R.lane_key(c) for c in cells])
        self.assertEqual(sp[1]["jh"], {"scenario": "T1350/nominal/reg", "rep": 1, "seed": 960001, "candidate": "g1-c1",
                                       "phase": "dev-off", "split": "dev", "library_pkg": str(self.lib),
                                       "library": prefix, "task": "T1350"})
        self.assertEqual(sp[1]["params"]["dyn"]["rep"], 1)
        g = DC.compile_cells(R.dyn_cells("guard", DC.guard_scenarios(e), e, [0]), "guard", "g0-guard", False, self.lib)
        self.assertEqual([s["seed"] for s in g], [961000, 961040, 961080])

    def test_refusals(self):
        e = l13()
        cells = R.dyn_dev_cells(e)
        for kw in (dict(l2_on=True), dict(split="train"), dict(split="heldout")):
            a = {"split": "dev", "l2_on": False, **kw}
            with self.assertRaises(ValueError, msg=kw):
                DC.compile_cells(cells, a["split"], "x", a["l2_on"], self.lib)
        with self.assertRaises(ValueError):   # a seed that is not the cell's
            DC.compile_cells([{**cells[0], "seed": 960005}], "dev", "x", False, self.lib)
        with self.assertRaises(ValueError):
            DC.compile_cells([cells[0], cells[0]], "dev", "x", False, self.lib)
        with self.assertRaises(ValueError):   # a validation offset
            DC.compile_cells([{"scenario": "T1350/nominal/reg", "rep": 16, "seed": 960016}], "dev", "x", False, self.lib)


class Job(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dynjob-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.lib = self.tmp / "lib"
        (self.lib / "library").mkdir(parents=True)
        (self.lib / "library" / "r1.py").write_text("X = 1\n")

    def test_dyn_job_keys(self):
        e = {**l13(), "lane_boot": "paused", "blowup": "invalid"}
        cells = R.dyn_dev_cells(e)
        with mock.patch.object(R, "EXAM", e):
            j = R.dyn_job(self.tmp / "run", "g1-c1", "dev-off", "dev", cells, self.lib, None, self.tmp / "out",
                          tags={"arm": "dev-off"}, job_extra={"lanes_dir": "_lanes-abc", "exclude": ["k"]})
            self.assertEqual(j["lanes_dir"], "_lanes-abc-dyn")
            self.assertEqual((j["l2_on"], j["lab_commit"], j["episode_timeout"], j["backend"], j["arm"], j["exclude"]),
                             (False, "9ddb6bf", 1800, "isaac", "dev-off", ["k"]))
            for k in ("lane_boot", "blowup", "routing", "blowup_check", "tail_cutoff", "lane_exam", "vla_skill",
                      "vlm_skill", "episode_wall", "deep_contact_audit"):
                self.assertNotIn(k, j)
            self.assertEqual(R.dyn_job(self.tmp / "run", "g1-c1", "dev-off", "dev", cells, self.lib, None,
                                       self.tmp / "out")["lanes_dir"], "_lanes-dyn")
        with mock.patch.object(R, "EXAM", {**e, "lab_commit": "83bd936"}), self.assertRaises(ValueError):
            R.dyn_job(self.tmp / "run", "g1-c1", "dev-off", "dev", cells, self.lib, None, self.tmp / "out")

    def test_run_cells_splits_the_arm_into_two_jobs(self):
        e = l13()
        static = R.dev_off_cells(R.known_scenarios("dev", e)[:3], e["reps"], e)
        cells = static[:2] + R.dyn_dev_cells(e)[:3] + static[2:4]
        jobs = []

        def run_job(job):
            jobs.append(job)
            return [{"scenario": s["jh"]["scenario"], "seed": s["jh"]["seed"], "rep": s["jh"]["rep"], "valid": True,
                     "cell_key": s["cell_key"], "job": job["id"]} for s in job["cells"]]

        def compile_cells(cells, **kw):
            return [{"task": "P4a", "seed": c["seed"], "cell_key": R.lane_key(c),
                     "jh": {"scenario": c["scenario"], "seed": c["seed"], "rep": c["rep"]}} for c in cells]
        with mock.patch.object(R, "EXAM", e), mock.patch.object(lanes, "run_job", run_job), \
                mock.patch.object(X, "compile_cells", compile_cells), mock.patch.object(R, "ctx", lambda: {}):
            rows = R.run_cells(self.tmp / "run", "g1-c1", "dev-off", "dev", cells, self.lib, False, None, False,
                               self.tmp / "out")
            self.assertEqual([R.lane_key(r) for r in rows], [R.lane_key(c) for c in cells])
            self.assertEqual(len(jobs), 2)
            dj = next(j for j in jobs if j.get("lanes_dir") == "_lanes-dyn")
            sj = next(j for j in jobs if j is not dj)
            self.assertEqual(lanes.batch_module(dj["cells"]), "tasks.kit.dynbatch")
            self.assertEqual(len(dj["cells"]), 3)
            self.assertEqual([s["cell_key"] for s in sj["cells"]], [R.lane_key(c) for c in static[:4]])
            self.assertNotIn("lanes_dir", sj)
            self.assertNotEqual(dj["id"], sj["id"])
            with self.assertRaises(ValueError):   # dynamics cells are never help-on
                R.run_cells(self.tmp / "run", "g1-c1", "dev-on", "dev", cells, self.lib, True, None, False, self.tmp / "o")
            jobs.clear()
            rows = R.run_cells(self.tmp / "run", "g1-c1", "dev-off", "dev", static, self.lib, False, None, False,
                               self.tmp / "out2")   # a static-only arm: one job, no dynamics part
            self.assertEqual(len(jobs), 1)
            self.assertNotIn("lanes_dir", jobs[0])

    def test_fake_rows(self):
        B = base_round()
        e = l13()
        static = R.dev_off_cells(R.known_scenarios("dev", e)[:2], e["reps"], e)
        dyn = R.dyn_dev_cells(e)
        with mock.patch.object(R, "EXAM", e), mock.patch.object(B, "EXAM", e):
            rows = R.run_cells(Path("/nonexistent"), "c1", "dev-off", "dev", static + dyn, Path("lib-a"), False, None,
                               True, Path("/nonexistent/o"))
            want = B.run_cells(Path("/nonexistent"), "c1", "dev-off", "dev", static, Path("lib-a"), False, None, True,
                               Path("/nonexistent/o"))
        self.assertEqual(rows[:len(static)], want)
        for r in rows[len(static):]:
            self.assertEqual(r["dyn"]["K"], 5)
            self.assertEqual(r["score"], round(DS.run_score(r["dyn"]["credits"], 2), 4))
            self.assertEqual(R.cell_score(r), r["score"])
        rs = R.to_runscores(rows, [], "t")
        self.assertEqual([x["score"] for x in rs[len(static):]], [r["score"] for r in rows[len(static):]])

    def test_routing_never_sends_dynamics_to_mujoco(self):
        e = {**l13(), "routing": {"mujoco": {"conditions": ["nominal"], "l2": "off"}, "scene_sha256": "x" * 64}}
        dyn = R.dyn_dev_cells(e)
        from stage import rehearsalroute
        with mock.patch.object(R, "EXAM", e), mock.patch.object(rehearsalroute, "routing_for", lambda ex, ph: e["routing"]), \
                mock.patch("stage.routing.route_scenario", lambda s, l2, rt: "mujoco"):
            self.assertEqual(R.arm_backends(dyn, False, "dev-off"), [("isaac", dyn)])


DYN_RESULT = {"valid": True, "success": False, "score": 0.4, "backend": "isaac", "engine": "physx-960",
              "reflex": {"source": "library", "kind": "roll_stop", "name": "mine"}, "package_sha256": "p",
              "traj_shas": ["a"] * 5,
              "dyn": {"run_score": 0.4, "credits": [1, 1, 0, 0, 0], "K": 5, "worst_k": 2, "successes": 2,
                      "task_successes": 2, "fail_by_rule": {"task": 3}, "task_ok_but_rule": {}, "source": "library"}}


class LaneJob(unittest.TestCase):
    """The dynamics job dyn_job builds, through stage/lanes.py's real JobRun on the fake fleet: dynbatch lanes only,
    rows with the run score and the `dyn` block (stage/tests/test_lanes.py's fake fleet, box ops and clock)."""

    setUp, tearDown = TLN.LanesTest.setUp, TLN.LanesTest.tearDown
    clock, tick, run_job = TLN.LanesTest.clock, TLN.LanesTest.tick, TLN.LanesTest.run_job

    def test_dyn_job_runs_on_dynbatch_lanes(self):
        lanes.CELLS_PER_LANE = 2
        lib = self.tmp / "lib"
        (lib / "library").mkdir(parents=True)
        (lib / "library" / "r1.py").write_text("X = 1\n")
        e = l13()
        cells = R.dyn_dev_cells(e)[:4]
        with mock.patch.object(R, "EXAM", e), mock.patch.object(R, "ctx", lambda: {}):
            job = R.dyn_job(self.tmp / "run", "c1", "dev-off", "dev", cells, lib, None, self.tmp / "out" / "a")
        ops = TLN.FakeOps(self.clock, results={R.lane_key(c): [DYN_RESULT] for c in cells})
        scripts = []
        orig = ops.launch

        def launch(b, lane):
            scripts.append(lanes.launch_script(lane))
            return orig(b, lane)
        ops.launch = launch
        rows = self.run_job(job, TLN.FakeFleet([TLN.box(1, 4)]), ops)
        self.assertEqual(len(rows), 4)
        for r in rows:
            self.assertTrue(r["valid"])
            self.assertEqual(r["score"], 0.4)
            self.assertEqual(r["dyn"]["credits"], [1, 1, 0, 0, 0])
            self.assertEqual(R.cell_score(r), 0.4)
        self.assertTrue(scripts and all("python -u -m tasks.kit.dynbatch --plan" in s for s in scripts))
        self.assertTrue((self.tmp / "out" / "a" / "_lanes-dyn").is_dir())


class Eval(unittest.TestCase):
    """do_eval (fake world) of a champion re-score and a guard arm with dynamics cells: dyn_known runs, L2 off only."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dyneval-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.run_dir = self.tmp / "run-13"
        rd = self.run_dir / "rounds" / "g1-c1"
        (rd / "arms").mkdir(parents=True)
        self.lib = self.tmp / "lib"
        (self.lib / "library").mkdir(parents=True)
        (self.lib / "library" / "r1.py").write_text("X = 1\n")
        (rd / "round.json").write_text(json.dumps({"done": True, "library_out": str(self.lib)}))
        self.env = mock.patch.dict(os.environ, {"JH_SCORING_PLAN": "none"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def eval(self, e, split, tag, scenarios, reps):
        f = self.tmp / f"{tag}.json"
        f.write_text(json.dumps({"scenarios": scenarios, "reps": reps}))
        with mock.patch.object(R, "EXAM", e), mock.patch.object(R, "ctx", lambda: {}):
            return R.do_eval(self.run_dir, "g1-c1", self.tmp, split, tag, f, True)

    def test_rescore_and_guard(self):
        e = l13(reps=2)
        st = R.known_scenarios("dev", e)[:3]
        dyn = DC.scenarios(e)
        rows = self.eval(e, "dev", "champ-dev", st + dyn, int(e["reps"]))
        d = [r for r in rows if TL.is_dyn(r["scenarioId"], e)]
        s = [r for r in rows if not TL.is_dyn(r["scenarioId"], e)]
        self.assertEqual(len(d), 3 * 2)
        self.assertEqual({r["part"] for r in d}, {"dyn_known"})
        self.assertEqual({r["metrics"]["suite"] for r in d}, {"dynamics"})
        self.assertEqual({r["part"] for r in s}, {"static_known"})
        for r in d:
            self.assertNotIn("success_on", r["metrics"])   # no help-on arm for a dynamics cell
            self.assertTrue(0.0 <= r["score"] <= 1.0)
        self.assertTrue(all("success_on" in r["metrics"] for r in s if r["rep"] == 0))
        arms = sorted(p.name for p in (self.run_dir / "rounds" / "g1-c1" / "arms").glob("*.json"))
        on = json.loads((self.run_dir / "rounds" / "g1-c1" / "arms" / "champ-dev-on.json").read_text())
        self.assertFalse([r for r in on if TL.is_dyn(r["scenario"], e)], arms)
        ev = [json.loads(x) for x in (self.run_dir / "events.jsonl").read_text().splitlines()]
        tl = [x for x in ev if x.get("event") == "top-lines"]
        self.assertEqual(tl[-1]["cells"]["dyn_known"], 6)
        g = self.eval(e, "guard", "champ-guard", R.known_scenarios("guard", e)[:2] + DC.guard_scenarios(e), 2)
        gd = [r for r in g if TL.is_dyn(r["scenarioId"], e)]
        self.assertEqual(len(gd), 6)
        self.assertEqual({r["part"] for r in gd}, {"dyn_known"})


if __name__ == "__main__":
    unittest.main()
