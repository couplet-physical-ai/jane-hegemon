"""D99 Era 2, the loop side (scripts/era2.py, scripts/lineages.py): the era2_step end rule and its seed carry, the
known cap's rotation and the family-balanced pool join at a boundary, the per-family verdict event and STATUS block,
direct-known tasks in D90's train repair and the seed check, and `era2.py plan --step 1` on a synthetic pool.

    JH_ROOT=/tmp/jh-ci-sim timeout 600 python3 -m unittest scripts.tests.test_era2
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import unittest
from pathlib import Path

from scripts.tests.test_graduation import GradWorld
from scripts.tests.test_lineages import L, World_, git
from stage import families as FAM
from stage import firsttime as FT
from stage.tests import ftfakes

E2 = L._e2mod()


def era2_exam3(e2: dict) -> dict:
    """A hand-written era-2 lineage-3 exam: P4a + T901 kept for pick-and-place, T950 direct-known insertion."""
    e = json.loads(json.dumps(e2))
    e.pop("first_time")
    e.update({"era": 2, "families": [0, 1], "task_family": 0, "era2_step": {"n": 1, "end_after_gen": 1},
              "era2": {"known_cap": 3, "ft_split": {"dev": 2, "heldout": 1}, "reserve": {}}})
    e["graduated"] = {"tasks": {
        "T901": {"conditions": ["nominal", "v:cup_slips"], "profiles": ["reg", "hard"], "family": 0},
        "T950": {"conditions": ["nominal"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac"}, "family": 1,
                 "origin": "era2-direct", "authored_for": 3,
                 "offsets": {"dev": [0, 3], "guard": [0, 3], "train": [0, 1]}}}}
    return e


class Era2Boundary(GradWorld):
    def test_rotation_and_family_join(self):
        repo = self.tmp / "hegemon"
        git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        (repo / "pack/exams/lineage-3.json").write_text(json.dumps(era2_exam3(self.e2), indent=1) + "\n")
        fresh = ftfakes.make_tasks(repo / "tasks", 5, first=301)
        fams = {"T301": 1, "T302": 1, "T303": 0, "T304": 5, "T305": 1}
        rooms = {"T301": "cage", "T302": "dock", "T303": "lab", "T304": "lab", "T305": "cage"}
        for t in fresh:
            tj = json.loads((repo / "tasks" / t / "task.json").read_text())
            (repo / "tasks" / t / "task.json").write_text(json.dumps({**tj, "pool": "ready", "room": rooms[t],
                                                                         **({"family": fams[t]} if fams[t] else {})}))
        shutil.copytree(self.tmp / "pkgs" / "T901", repo / "tasks" / "T950")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "era-2 step exam and a ready pool")
        git(repo, "push", "-q", "origin", "main")
        self.end_with("plateau: 3 generations without a promotion")    # no final: T905/T906 carried (family 0)
        for _ in range(4):
            self.d.tick()
        e3 = json.loads(self.origin_file("pack/exams/lineage-3.json"))
        g = e3["graduated"]["tasks"]
        # family 0: P4a + the pinned T901 + the newest graduating one (cap 3); family 1: the direct task
        self.assertEqual(sorted(g), ["T901", "T904", "T950"])
        self.assertEqual(g["T901"]["family"], 0)
        self.assertEqual(g["T901"]["offsets"]["dev"], [4, 7])            # the graduation's fresh offsets
        self.assertEqual(g["T950"]["origin"], "era2-direct")
        self.assertEqual(sorted(e3["era2"]["reserve"]), ["T902", "T903"])
        self.assertEqual(e3["era2"]["reserve"]["T902"]["out_at"], 3)
        # the pool: family 0 tops up to 3 with the two carried, family 1 takes its 3 (D88's per-room cap 4 holds), family
        # 5 (not in the exam) never joins
        ft = e3["first_time"]["tasks"]
        self.assertEqual(sorted(ft), ["T301", "T302", "T303", "T305", "T905", "T906"])
        self.assertEqual(ft["T301"]["family"], 1)
        self.assertNotIn("family", ft["T303"])                           # an Era-1 package: absent = 0
        self.assertNotIn("T304", ft)
        self.assertEqual([c[1] for c in self.w.calls if c[0] == "freeze"], [3])
        led = (self.r2 / "change-ledger.jsonl").read_text()
        self.assertIn("D99 at the 2 -> 3 boundary: the known set capped at 3 per family", led)
        self.assertIn("the ready pool joins by family", led)
        self.assertEqual(FAM.check_exam(e3), [])

    def test_era1_boundary_untouched(self):
        """No `era` in lineage 3's exam: the D52 / D88 join and no rotation, exactly as before."""
        self.end_with("plateau: 3 generations without a promotion")
        for _ in range(4):
            self.d.tick()
        e3 = json.loads(self.origin_file("pack/exams/lineage-3.json"))
        self.assertNotIn("era2", e3)
        self.assertEqual(sorted(e3["graduated"]["tasks"]), ["T901", "T902", "T903", "T904"])


class Trim(unittest.TestCase):
    def test_first_time_capped_per_family_excess_waits(self):
        sp = lambda f: {"conditions": ["nominal"], "profiles": ["reg"], **({"family": f} if f else {})}  # noqa: E731
        exam_n = {"era": 2, "families": [0, 1], "era2": {"targets": {"0": {"known": 7, "first_time": 1},
                                                                       "1": {"known": 3, "first_time": 3}}},
                  "first_time": {"tasks": {"T801": sp(0)}}}
        merged = {**exam_n, "first_time": {"tasks": {"T801": sp(0), "T905": sp(0), "T906": sp(0), "T301": sp(1),
                                                     "T399": sp(5)}, "dev_on_reps": [0, 1]},
                  "first_time_carry": {"tasks": {"T100": sp(0)}}}
        out, info = E2.trim_first_time(exam_n, merged, 9)
        self.assertEqual(sorted(out["first_time"]["tasks"]), ["T301", "T801"])   # the hand-listed one stays
        self.assertEqual(out["first_time"]["dev_on_reps"], [0, 1])
        self.assertEqual(sorted(out["first_time_carry"]["tasks"]), ["T100", "T399", "T905", "T906"])
        self.assertEqual(info["carry"], ["T399", "T905", "T906"])
        same, info = E2.trim_first_time(exam_n, {**merged, "first_time": {"tasks": {"T801": sp(0), "T301": sp(1)}}}, 9)
        self.assertEqual(info["carry"], [])
        self.assertEqual(same["first_time_carry"], {"tasks": {"T100": sp(0)}})


class Era2EndRule(World_):
    """D99: an exam with era2_step ends its lineage at gen `end_after_gen`'s verdict, promoted or not, and writes the
    next lineage's seed override from the champion and its first shipped night library."""

    def setUp(self):
        super().setUp()
        self.stops = []
        orig = self.w.sh

        def sh(cmd, timeout, cwd=None, env=None, mutating=True):
            if cmd[:3] == ["systemctl", "--user", "stop"]:
                self.stops.append(cmd[3])
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return orig(cmd, timeout, cwd, env, mutating)
        self.w.sh = sh
        self.run9 = self.runs / "lineage-9"
        (self.run9 / "gens" / "gen-1").mkdir(parents=True)
        libs = self.tmp / "libs"
        self.lib_in, self.n0, self.n1 = libs / "seed", libs / "g1.n0", libs / "g1.n1"
        for i, lb in enumerate((self.lib_in, self.n0, self.n1)):
            (lb / "library").mkdir(parents=True)
            (lb / "library" / "build.json").write_text(json.dumps({"v": i}))
        self.files = {"skills/realtime/SKILL.md": "rt\n", "skills/crystallizer/SKILL.md": "---\nlibrary: rust\n---\nc\n",
                      "skills/crystallizer/recipe.json": "{}", "settings.json": "{}"}
        for cid, outs in (("g0-jane-harness-seed", [str(self.lib_in)]), ("g1-win", [str(self.lib_in), str(self.n1)])):
            rd = self.run9 / "rounds" / cid
            rd.mkdir(parents=True)
            (rd / "round.json").write_text(json.dumps({"library_in": str(self.lib_in), "library_outs": outs}))
        (self.live / "pack/exams").mkdir(parents=True, exist_ok=True)
        (self.live / "pack/exams/lineage-9.json").write_text(json.dumps(
            {"era": 2, "families": [0, 1], "era2_step": {"n": 1, "end_after_gen": 1}}))

    def state(self, champ: str):
        (self.run9 / "state.json").write_text(json.dumps({"gen": 1, "champion": {"id": champ, "label": "c",
                                                                                  "files": self.files}}))

    def verdict(self, winner=None):
        (self.run9 / "gens" / "gen-1" / "record.json").write_text(json.dumps({"gen": 1, "winner": winner}))

    def test_nothing_before_the_verdict_nor_without_the_key(self):
        self.state("g0-jane-harness-seed")
        self.assertIsNone(self.d.end_rule(9, {}, "jane-lineage-9"))
        (self.live / "pack/exams/lineage-9.json").write_text(json.dumps({"era": 2, "families": [0]}))
        self.verdict(None)
        self.assertIsNone(self.d.end_rule(9, {}, "jane-lineage-9"))
        self.assertEqual(self.stops, [])

    def test_retained_ends_and_carries_the_champion_seed(self):
        self.state("g0-jane-harness-seed")
        self.verdict(None)
        d = {}
        out = self.d.end_rule(9, d, "jane-lineage-9")
        self.assertIn("D99 era-2 step end rule fired at gen 1", out)
        self.assertEqual(self.stops, ["jane-lineage-9"])
        self.assertTrue((self.run9 / "END-REQUEST").exists())
        ov = json.loads(L.override_path(10).read_text())
        self.assertEqual(ov["library"], str(self.lib_in))      # the seed's nights shipped nothing: its input library
        self.assertEqual(ov["requires_exam_key"], L.RUST_KEY if L.is_rust_library(self.lib_in) else "era")
        self.assertIn("adopted or not", ov["desc"])
        self.assertIsNone(self.d.end_rule(9, d, "jane-lineage-9"))   # fires once

    def test_promoted_ends_too_with_the_winner_and_its_first_shipped_night(self):
        self.state("g0-jane-harness-seed")
        self.verdict("g1-win")
        d = {}
        self.assertIsNone(self.d.end_rule(9, d, "jane-lineage-9"))   # the state still names the old champion: wait
        self.assertEqual(self.stops, [])
        self.state("g1-win")
        out = self.d.end_rule(9, d, "jane-lineage-9")
        self.assertIn("fired", out)
        ov = json.loads(L.override_path(10).read_text())
        self.assertEqual(ov["library"], str(self.n1))           # night 1: the first that shipped a new library
        self.assertIn("promoted", ov["desc"])
        self.assertIn("the final runs", ov["desc"])
        self.assertEqual(set(ov), L.OVERRIDE_FIELDS)

    def test_the_override_is_valid_for_an_era2_exam(self):
        self.state("g0-jane-harness-seed")
        self.verdict(None)
        self.d.end_rule(9, {}, "jane-lineage-9")
        ov = self.d.read_override(10, {"era": 2, "night": {"library": {"lang": "rust"}}})
        self.assertEqual([r for r in ov["reasons"] if "requires" in r or "carry" in r], [])


class GeneratedExam(unittest.TestCase):
    def test_a_generated_copy_of_a_step_exam_runs_normally(self):
        from scripts.tests.test_lineages import EXAM2
        e = {**json.loads(json.dumps(EXAM2)), "era": 2, "families": [0, 1], "era2_step": {"n": 3, "end_after_gen": 1}}
        g = L.generated_exam(11, 12, e, 0)
        self.assertNotIn("era2_step", g)
        self.assertEqual((g["era"], g["families"]), (2, [0, 1]))
        self.assertIsNone(E2.step_rule(g))
        self.assertEqual(E2.step_rule(e)["gen"], 1)


class Reporting(unittest.TestCase):
    def test_verdict_fields_and_status_block(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            run = Path(d)
            (run / "gens" / "gen-1").mkdir(parents=True)
            (run / "evals").mkdir()
            (run / "gens" / "gen-1" / "record.json").write_text(json.dumps({"gen": 1, "winner": "g1-a"}))
            rows = [{"scenarioId": "P4a/nominal/reg", "rep": 0, "score": 1.0, "valid": True, "part": "known"},
                    {"scenarioId": "T911/nominal/reg", "rep": 0, "score": 0.0, "valid": True, "part": "first_time"}]
            (run / "evals" / "g1-g1-a-dev.json").write_text(json.dumps(rows))
            ex = {"task": "P4a", "conditions": ["nominal"], "profiles": ["reg"], "era": 2, "families": [0, 1],
                  "first_time": {"tasks": {"T911": {"family": 1}}}}
            f = E2.verdict_fields(run, ex, 1)
            self.assertEqual(f["families"]["1"]["F"], 0.0)
            self.assertEqual(f["era2"]["O"], 0.5)
            self.assertEqual(E2.verdict_fields(run, {"task": "P4a"}, 1), {})
            s = FAM.summary(rows, ex)
            txt = E2.status_block(s, {"per_family": {"1": {"f_ref": 0.1}}}, {"lineage": 8, "K": 0.9, "scenarios": 1})
            self.assertIn("| insertion and assembly | - | 0.000 | - | 0.100 | - | 0 | 1 |", txt)
            # D99 note 7: one line under the family table says what a family score measures
            self.assertIn("| 0 | 1 |\n\n" + E2.FAMILY_SCORE_NOTE + "\n\n- **Era-1 line**", txt)
            self.assertEqual(E2.FAMILY_SCORE_NOTE, "A family score measures Jane's decisions and recoveries on top of a "
                                                   "scripted motion, not Jane inventing the motion (D99 notes 6-7).")
            # D99 note 5: the direct-known tasks' mean reference score per family (aggregates only)
            repo = run / "repo"
            (repo / "pack" / "exams").mkdir(parents=True)
            (repo / "pack" / "exams" / "lineage-9.json").write_text(json.dumps({**ex, "graduated": {"tasks": {
                "T912": {"family": 1, "origin": "era2-direct"}, "T913": {"family": 1, "origin": "era2-direct"},
                "T914": {"family": 1, "origin": "era2-direct"}, "T915": {"family": 1}}}}))
            for t, m in (("T912", 0.75), ("T913", 0.5), ("T915", 0.0)):
                (repo / "tasks" / t).mkdir(parents=True)
                (repo / "tasks" / t / "task.json").write_text(json.dumps({"id": t, "validation": {"reference": {"mean": m}}}))
            dr = E2.direct_ref(repo, 9)
            self.assertEqual(dr, {"1": {"mean": 0.625, "tasks": 3, "scored": 2}})
            self.assertEqual(E2.direct_ref(repo, 10), {})
            txt2 = E2.status_block(s, {"per_family": {"1": {"f_ref": 0.1}}}, None, dr)
            self.assertIn("| insertion and assembly | - | 0.000 | - | 0.100 | 0.625 (2/3) | 0 | 1 |", txt2)
            self.assertIn("direct-known reference mean", txt2)
            self.assertNotIn("T912", txt2)
            self.assertIn("lineage 8's champion on the same 1 scenarios: K 0.900", txt)
            self.assertNotIn("T911", txt)


class FinalPerFamily(unittest.TestCase):
    def test_final_per_family_uses_the_released_families_only(self):
        import tempfile
        ex = {"task": "P4a", "conditions": ["nominal"], "profiles": ["reg"], "era": 2, "families": [0, 7]}
        tok = "F9-0123abcd"
        with tempfile.TemporaryDirectory() as d:
            run = Path(d)
            (run / "evals").mkdir()
            rows = [{"scenarioId": "P4a/nominal/reg", "rep": 0, "score": 1.0, "valid": True, "part": "known"},
                    {"scenarioId": tok, "rep": 0, "score": 1.0, "valid": True, "part": "first_time"}]
            (run / "evals" / "final-champ-heldout.json").write_text(json.dumps(rows))
            (run / "evals" / "final-seed-heldout.json").write_text(json.dumps([{**r, "score": 0.0} for r in rows]))
            ff = E2.final_families(run, ex)
            self.assertIsNone(ff["champion"]["families"]["7"]["F"])          # sealed: no family yet
            (run / "heldout" / "tasks" / "T950").mkdir(parents=True)
            (run / "heldout" / "tasks" / "T950" / "task.json").write_text(json.dumps({"family": 7}))
            (run / "heldout" / "ft-cells.json").write_text(json.dumps({tok: {"scenario": "T950/nominal/reg"}}))
            (run / "vault-ft-release.json").write_text("{}")
            ff = E2.final_families(run, ex)
            self.assertEqual(ff["champion"]["families"]["7"]["F"], 1.0)
            self.assertEqual(ff["seed"]["families"]["7"]["F"], 0.0)
            line = E2.final_line(ff)
            self.assertIn(E2.FAMILY_SCORE_NOTE, line)                       # D99 note 7
            self.assertIn("in-hand reorienting O - (K -, F 1.000) vs the seed -", line)
            self.assertIn("pick-and-place O - (K 1.000, F -)", line)
            self.assertIsNone(E2.final_families(run, {"task": "P4a"}))


class DirectKnownMachinery(unittest.TestCase):
    """A direct-known task (graduated.tasks[TID].origin era2-direct, fresh offsets, no first-time history) is a graduated
    task for D90's train repair, the seed check and the night's train set."""

    def exam(self) -> dict:
        return {"task": "P4a", "conditions": ["nominal"], "profiles": ["reg", "hard"], "reps": 4, "era": 2,
                "families": [0, 3], "dev_reps": {"default": 6}, "seeds": {"train_reps": 2},
                "graduated": {"tasks": {"T960": {"conditions": ["nominal", "v:stuck"], "profiles": ["reg", "hard"],
                                                 "family": 3, "origin": "era2-direct", "authored_for": 9,
                                                 "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}}}}

    def test_trainrepair_train_cells(self):
        TR = L._trmod()
        cells = TR.train_cells(self.exam())
        self.assertEqual(len(cells), 2 * 2 * 2)
        self.assertTrue(all(c["tid"] == "T960" and 940100 <= c["seed"] <= 940999 for c in cells))

    def test_seedcheck_ft_new(self):
        from stage import seedcheck as SC
        new = SC.ft_new(self.exam())
        self.assertEqual(sorted(new), ["graduated dev", "graduated guard", "graduated train"])
        self.assertEqual(len(new["graduated dev"]), 4 * 6)
        self.assertEqual({t for t, _s in new["graduated train"]}, {"T960"})

    def test_night_trainset_accepts_its_train_scenarios(self):
        e = self.exam()
        self.assertIn("T960/v:stuck/hard", FT.graduated_scenarios(e, "train"))
        self.assertIn("T960", FT.graduated_tids(e))

    def test_graduation_moves_a_direct_task_on(self):
        e = {**self.exam(), "first_time": {"tasks": {"T961": {"conditions": ["nominal"], "profiles": ["reg"], "family": 3}},
                                           "dev": ["T961"], "reps": 2, "split_draw": {"heldout": 0}}}
        g = L.graduation_plan(9, e, Path("/nonexistent"))
        t = g["graduated"]["tasks"]["T960"]
        self.assertEqual(t["origin"], "era2-direct")
        self.assertEqual(t["offsets"]["dev"], [6, 11])
        self.assertEqual(g["graduated"]["tasks"]["T961"]["family"], 3)   # a first-time task keeps its family


class PlanStep(unittest.TestCase):
    def test_plan_lanes_reads_the_capacity_plan(self):
        """D101 addendum 1: the plan's default lanes = lanes_target of the step lineage's capacity plan (lineage 9's own;
        lineage 8 by inheritance; lineage 10's own since D114: 72 lanes, the two RTX PRO 6000 boxes out), 70 without
        any plan."""
        self.assertEqual([E2.plan_lanes(n) for n in (3, 5, 8, 9, 10)], [70, 80, 80, 80, 72])

    def test_step_exam_dollar_terms_at_the_top_time_terms_unchanged(self):
        """D101 addendum 1, ruling 2: an Era-2 step exam carries each training key's dollar term at the top of its
        validator's range and the time terms unchanged; the Era-1 exam it came from is untouched."""
        import copy
        import tempfile
        from night import trainset as TS
        from night.run import night_rule
        from scripts.tests.test_lineages import EXAM2
        from vla import key as VK
        from vlm import key as MK
        from vlm import night as VN
        e8 = json.loads((E2.REPO / "pack/exams/lineage-8.json").read_text())
        with tempfile.TemporaryDirectory() as d:
            td = Path(d) / "tasks"
            exam_m = json.loads(json.dumps(EXAM2))
            exam_m["night"] = {**(exam_m.get("night") or {}), "gpu_train": e8["night"]["gpu_train"],
                               "vlm_refresh": e8["night"]["vlm_refresh"]}
            exam_m.update(vla=e8["vla"], vlm=e8["vlm"])
            ftfakes.make_tasks(td, 2, first=401)
            frozen = copy.deepcopy(exam_m)
            out = E2.plan_step(1, 9, exam_m, td, {}, set())
            e, r = out["exam"], out["report"]
            self.assertEqual(exam_m, frozen)                                       # the Era-1 exam is untouched
            self.assertEqual(r["lanes"], 80)                                       # lineage 9's plan target
            self.assertEqual((e["night"]["gpu_train"]["max_usd_per_night"], e["night"]["vlm_refresh"]["max_usd"],
                              e["vla"]["train"]["max_usd_per_candidate"], e["vlm"]["train"]["max_usd_per_candidate"]),
                             (TS.KEY_BOUNDS["max_usd_per_night"][1], VN.KEY_BOUNDS["max_usd"][1],
                              VK.KEY_BOUNDS["train.max_usd_per_candidate"][1], MK.KEY_BOUNDS["train.max_usd_per_candidate"][1]))
            self.assertEqual((e["night"]["gpu_train"]["max_usd_per_night"], e["night"]["vlm_refresh"]["max_usd"],
                              e["vla"]["train"]["max_usd_per_candidate"], e["vlm"]["train"]["max_usd_per_candidate"]),
                             (50.0, 5.0, 50.0, 60.0))
            for blk, ks in ((e["night"]["gpu_train"], ("max_min", "max_job_min")), (e["night"]["vlm_refresh"], ("max_min",)),
                            (e["vla"]["train"], ("max_gpu_min",)), (e["vlm"]["train"], ("max_minutes",))):
                src = {id(e["night"]["gpu_train"]): e8["night"]["gpu_train"], id(e["night"]["vlm_refresh"]): e8["night"]["vlm_refresh"],
                       id(e["vla"]["train"]): e8["vla"]["train"], id(e["vlm"]["train"]): e8["vlm"]["train"]}[id(blk)]
                self.assertEqual({k: blk[k] for k in ks}, {k: src[k] for k in ks})
            self.assertEqual(sorted(k for k in e["era2"]["dollar_terms"] if k != "_doc"),
                             ["night.gpu_train.max_usd_per_night", "night.vlm_refresh.max_usd",
                              "vla.train.max_usd_per_candidate", "vlm.train.max_usd_per_candidate"])
            self.assertTrue(all("only the time term binds" in v["_doc"] for v in e["era2"]["dollar_terms"].values()
                                if isinstance(v, dict)))
            self.assertIn("only the time term binds", e["night"]["vlm_refresh"]["_doc"])
            self.assertIn("only the time term binds", e["vla"]["_doc"])
            self.assertIn("only the time term binds", e["vlm"]["_doc"])
            # every frozen validator takes the step exam's keys
            TS.check_key(e["night"]["gpu_train"])
            self.assertEqual(VN.check_key(e["night"]["vlm_refresh"]), {"max_min": 10, "max_usd": 5.0})
            self.assertEqual(VK.check_key(e["vla"])["train"]["max_usd_per_candidate"], 50.0)
            self.assertEqual(MK.check_key(e["vlm"])["train"]["max_usd_per_candidate"], 60.0)
            self.assertEqual(night_rule(e["night"])["gpu_train"]["max_usd_per_night"], 50.0)
            self.assertIn("dollar_terms", r)
            self.assertIn(E2.FAMILY_SCORE_NOTE, e["_doc"])                 # D99 note 7, humans only
        # lineage 8's own exam file still carries its frozen values
        self.assertEqual((e8["night"]["gpu_train"]["max_usd_per_night"], e8["vla"]["train"]["max_usd_per_candidate"]), (2.5, 15))

    def test_plan_step1_on_a_synthetic_pool(self):
        import tempfile
        from scripts.tests.test_lineages import EXAM2
        with tempfile.TemporaryDirectory() as d:
            td = Path(d) / "tasks"
            exam_m = json.loads(json.dumps(EXAM2))
            exam_m["conditions"] = ["nominal", "v1:a", "v1:b", "v1:c", "v2:a", "v2:b", "v2:c", "v2:d"]
            exam_m["dev_reps"] = {"default": 6, "regression": {"reps": 1, "scenarios": ["P4a/v1:a/reg", "P4a/v2:d/reg"]}}
            exam_m["seeds"] = {**exam_m.get("seeds", {}), "train_reps": 2}
            grad = ftfakes.make_tasks(td, 10, first=401)
            for i, t in enumerate(sorted(grad)):
                tj = json.loads((td / t / "task.json").read_text())
                (td / t / "task.json").write_text(json.dumps({**tj, "room": f"room{i % 4}", "title": f"{['Place', 'Push', 'Stand'][i % 3]} it"}))
            exam_m["graduated"] = {"tasks": {t: {**s, "from_lineage": 7, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}
                                             for t, s in grad.items()}}
            pool = ftfakes.make_tasks(td, 16, first=501)
            for i, t in enumerate(sorted(pool)):
                f = [0, 1, 3, 7][i % 4]
                tj = json.loads((td / t / "task.json").read_text())
                extra = {"family": f} if f else {}
                if f and i < 8:
                    extra["origin"] = "era2-direct"
                (td / t / "task.json").write_text(json.dumps({**tj, "pool": "ready", "room": f"r{i % 5}", **extra}))
            out = E2.plan_step(1, 9, exam_m, td, {}, set(grad), lanes=70, max_hours=10.0)
            e, r = out["exam"], out["report"]
            self.assertEqual(e["era"], 2)
            self.assertEqual(e["families"], [0, 1, 3, 7])         # family 8 has no READY task: held (ruling 3)
            self.assertEqual(sorted(e["era2"]["targets"]), ["0", "1", "3", "7"])
            self.assertEqual(r["held"]["8"]["direct"] + r["held"]["8"]["first_time"], 0)
            self.assertEqual((r["ready"], r["qualifying"], r["new_families"]), (True, [1, 3, 7], [1, 3, 7, 8]))
            self.assertEqual(e["era2_step"], {"n": 1, "end_after_gen": 1})
            self.assertEqual(len(e["conditions"]), 6)
            self.assertEqual(e["conditions"][0], "nominal")
            self.assertTrue(all(s.split("/")[1] in e["conditions"] for s in e["dev_reps"]["regression"]["scenarios"]))
            kept0 = [t for t, s in e["graduated"]["tasks"].items() if (s.get("family") or 0) == 0]
            self.assertEqual(len(kept0), 6)
            self.assertEqual(len({(int(t[1:]) - 401) % 4 for t in kept0}), 4)      # room-balanced: every room
            self.assertEqual(len({(int(t[1:]) - 401) % 3 for t in kept0}), 3)      # and every verb
            self.assertEqual(sorted(set(grad) - set(kept0)), sorted(e["era2"]["reserve"]))
            direct = [t for t, s in e["graduated"]["tasks"].items() if s.get("origin") == "era2-direct"]
            self.assertTrue(direct)
            self.assertTrue(all(e["graduated"]["tasks"][t]["offsets"]["dev"][0] == 0 for t in direct))
            self.assertEqual(r["per_family"]["0"]["first_time"], 3)
            self.assertNotIn("8", r["shortfall"])                    # a held family is not a shortfall of this step
            self.assertGreater(r["cells_per_library"]["total"], 0)
            self.assertEqual(FAM.check_exam(e), [])
            again = E2.plan_step(1, 9, exam_m, td, {}, set(grad), lanes=70, max_hours=10.0)
            self.assertEqual(again["exam"], e)                       # deterministic
            cut = E2.plan_step(1, 9, exam_m, td, {}, set(grad), lanes=1, max_hours=1.0)
            self.assertEqual(cut["exam"]["dev_reps"]["default"], 2)  # coverage before precision: reps cut, tasks kept
            self.assertEqual(cut["exam"]["era2"]["reps_cut"]["from"], 6)
            lh = E2.wall_hours(cut["report"]["before_cut"]["cells"]["total"], 1)
            self.assertEqual(cut["report"]["lanes_for_full_reps"], math.ceil(round(lh * 60) / 60))   # D101: lanes, not cuts
            self.assertLessEqual(E2.wall_hours(cut["report"]["before_cut"]["cells"]["total"], cut["report"]["lanes_for_full_reps"]), 1.0 + 1e-9)
            self.assertEqual(sorted(cut["exam"]["graduated"]["tasks"]), sorted(e["graduated"]["tasks"]))


class StepMinimum(unittest.TestCase):
    """D99 note 5 ruling 3: a new family enters a step exam only with >= 1 direct-known and >= 2 first-time READY tasks
    (up to its targets); the exam is ready when >= 2 new families qualify; a held family joins at the next step."""

    def world(self, d: Path, fam_tasks: dict[int, tuple[int, int, int]]):
        """fam_tasks: family -> (direct-known, first-time, unmarked) READY tasks. -> (exam_m, tasks dir, used)."""
        from scripts.tests.test_lineages import EXAM2
        td = d / "tasks"
        exam_m = json.loads(json.dumps(EXAM2))
        exam_m["conditions"] = ["nominal", "v1:a", "v1:b", "v2:a", "v2:b", "v2:c", "v2:d"]
        exam_m["dev_reps"] = {"default": 6}
        grad = ftfakes.make_tasks(td, 6, first=401)
        exam_m["graduated"] = {"tasks": {t: {**s, "from_lineage": 7, "offsets": {"dev": [0, 5], "guard": [0, 3],
                                                                                  "train": [0, 1]}}
                                         for t, s in grad.items()}}
        nxt = 501
        for f, (nd, nf, nu) in sorted(fam_tasks.items()):
            k = nd + nf + nu
            made = sorted(ftfakes.make_tasks(td, k, first=nxt)) if k else []
            nxt += k + 1
            for i, t in enumerate(made):
                tj = json.loads((td / t / "task.json").read_text())
                extra = {"family": f} if f else {}
                if i < nd:
                    extra["origin"] = "era2-direct"
                elif i < nd + nf:
                    extra["origin"] = "first-time"
                (td / t / "task.json").write_text(json.dumps({**tj, "pool": "ready", "room": f"r{nxt % 7}-{i}", **extra}))
        return exam_m, td, set(grad)

    def test_held_family_and_the_ready_line(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            exam_m, td, used = self.world(Path(d), {0: (0, 3, 0), 1: (1, 2, 0), 3: (1, 1, 0), 7: (0, 3, 0), 8: (3, 4, 0)})
            out = E2.plan_step(1, 9, exam_m, td, {}, used, lanes=70, max_hours=10.0)
            e, r = out["exam"], out["report"]
            self.assertEqual(e["families"], [0, 1, 8])
            self.assertEqual(sorted(r["held"]), ["3", "7"])
            self.assertEqual((r["held"]["3"]["direct"], r["held"]["3"]["first_time"]), (1, 1))
            fam = {t: s.get("family", 0) for t, s in e["graduated"]["tasks"].items()}
            ftf = {t: s.get("family", 0) for t, s in e["first_time"]["tasks"].items()}
            self.assertEqual(sorted(fam.values()).count(1), 1)       # 1 + 2 enters as it is
            self.assertEqual(sorted(ftf.values()).count(1), 2)
            self.assertEqual(sorted(fam.values()).count(8), 3)       # up to the targets: 3 + 3 of 3 + 4
            self.assertEqual(sorted(ftf.values()).count(8), 3)
            self.assertNotIn(3, fam.values())
            self.assertNotIn(3, ftf.values())
            self.assertNotIn(7, ftf.values())
            self.assertTrue(r["ready"])
            self.assertEqual(FAM.check_exam(e), [])
            txt = E2.text_report(r)
            self.assertIn("family 3 (articulated): 1 direct-known, 1 first-time READY: below the minimum 1 + 2, held "
                          "to the next step", txt)
            self.assertIn("family 7 (in-hand): 0 direct-known, 3 first-time READY: below the minimum 1 + 2", txt)
            self.assertTrue(txt.endswith("step exam ready: yes (2 of 4 new families qualify; needs >= 2)"), txt)
            # the Vault's stratified draw on the 1 + 2 family: 1 held out, 1 dev; family 8: 1 held out, 2 dev
            strata = FAM.strata_of(e, e["first_time"]["tasks"])
            held = FAM.strata_draw(strata, FAM.params(e)["ft_split"]["heldout"], 12345)
            self.assertEqual(sorted(strata[t] for t in held), [0, 1, 8])
            self.assertEqual(sorted(strata[t] for t in strata if t not in held), [0, 0, 1, 8, 8])
            # the step after: family 3 (now 1 + 2) is picked up with step 2's own families
            nf = sorted(ftfakes.make_tasks(td, 1, first=523))[0]
            tj = json.loads((td / nf / "task.json").read_text())
            (td / nf / "task.json").write_text(json.dumps({**tj, "pool": "ready", "room": "rz", "family": 3,
                                                           "origin": "first-time"}))
            used2 = used | set(e["graduated"]["tasks"]) | set(e["first_time"]["tasks"])
            nxt_t = ftfakes.make_tasks(td, 6, first=530)   # T5xx: authored for lineage 5, no D83 record needed
            for i, t in enumerate(sorted(nxt_t)):
                tj = json.loads((td / t / "task.json").read_text())
                (td / t / "task.json").write_text(json.dumps({**tj, "pool": "ready", "room": f"s{i}", "family": 5,
                                                              "origin": "era2-direct" if i < 2 else "first-time"}))
            out2 = E2.plan_step(2, 10, e, td, {}, used2, lanes=70, max_hours=10.0)
            e2, r2 = out2["exam"], out2["report"]
            self.assertIn(3, e2["families"])
            self.assertIn(5, e2["families"])
            self.assertEqual(r2["new_families"], [3, 5, 6, 7, 9])    # 1 and 8 entered at step 1: not new
            self.assertEqual(r2["qualifying"], [3, 5])
            self.assertIn(1, e2["families"])                          # an entered family stays, whatever is ready
            self.assertTrue(r2["ready"])

    def test_not_ready_refuses_write_and_unmarked_split(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            exam_m, td, used = self.world(Path(d), {0: (0, 3, 0), 1: (1, 2, 0), 3: (0, 0, 3)})
            out = E2.plan_step(1, 9, exam_m, td, {}, used, lanes=70, max_hours=10.0)
            r = out["report"]
            # three unmarked family-3 tasks: 2 first-time + 1 known (the minimum), not 3 first-time and no known
            self.assertEqual((r["per_family"]["3"]["known"], r["per_family"]["3"]["first_time"]), (1, 2))
            self.assertTrue(r["ready"])
            exam_m, td, used = self.world(Path(d) / "b", {0: (0, 3, 0), 1: (1, 2, 0), 3: (1, 0, 0)})
            r = E2.plan_step(1, 9, exam_m, td, {}, used, lanes=70, max_hours=10.0)["report"]
            self.assertFalse(r["ready"])
            self.assertTrue(E2.text_report(r).endswith("step exam ready: no (1 of 4 new families qualify; needs >= 2)"))
            exams = Path(d) / "exams"
            exams.mkdir()
            (exams / "lineage-8.json").write_text(json.dumps(exam_m))
            with mock.patch.object(E2, "REPO", Path(d)), mock.patch.object(E2, "used_ids", lambda *_a: used):
                (Path(d) / "pack").mkdir()
                (Path(d) / "pack" / "exams").symlink_to(exams)
                args = ["plan", "--step", "1", "--tasks-dir", str(td)]
                self.assertEqual(E2.main(args), 0)                    # the dry run always prints, exit 0
                self.assertEqual(E2.main(args + ["--write"]), 3)      # not ready: refused
                self.assertFalse((exams / "lineage-9.json").exists())


class Lineage10Freeze(unittest.TestCase):
    """Lineage 10's freeze (brief A3; D107 rule 2; D99 notes 9, 24-26; D111): an entered family held by the lighting
    gate keeps every task it had in lineage m's exam (known stay known, first-time dev graduate, a superseded task is
    replaced, carried sealed stay first-time) and only its NEW tasks are subject to the hold; --allow-short applies
    note 25; a new family's minimum counts only tasks that reach Jane; D111 cuts and withdrawals survive the driver's
    graduation."""

    def world(self, d: Path):
        from scripts.tests.test_lineages import EXAM2
        td = d / "tasks"
        ex = json.loads(json.dumps(EXAM2))
        ex["conditions"] = ["nominal", "v1:a", "v1:b", "v2:a", "v2:b", "v2:c", "v2:d"]
        ex["dev_reps"] = {"default": 6}
        p4a = ftfakes.make_tasks(td, 6, first=401)
        carried = ftfakes.make_tasks(td, 7, first=601)    # T601-T607: lineage m's Era-2 tasks
        fam = {"T601": 1, "T602": 3, "T603": 3, "T604": 3, "T605": 1, "T606": 3, "T607": 1}
        off = {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}
        ex.update({"era": 2, "families": [0, 1, 3], "task_family": 0, "era2_step": {"n": 1, "end_after_gen": 1},
                   "era2": {"known_cap": 7, "ft_split": {"dev": 2, "heldout": 1}, "reserve": {}}})
        ex["graduated"] = {"tasks": {**{t: {**sp, "family": 0, "from_lineage": 7, "offsets": off} for t, sp in p4a.items()},
                                     **{t: {**carried[t], "family": fam[t], "origin": "era2-direct", "authored_for": 9,
                                            "offsets": off} for t in ("T601", "T602", "T603")}}}
        ex["first_time"] = {"tasks": {t: {**carried[t], "family": fam[t]} for t in ("T604", "T605")},
                            "dev": ["T604", "T605"], "reps": 2}
        labels = {"T601": "dim", "T602": "normal", "T603": "dim", "T604": "dim", "T605": "normal"}
        # new READY tasks
        new = ftfakes.make_tasks(td, 4, first=701) | ftfakes.make_tasks(td, 4, first=801) | ftfakes.make_tasks(td, 3, first=811)
        spec = {"T701": (3, "first-time", "normal"), "T702": (3, "first-time", "dim"),
                "T703": (1, "era2-direct", "normal"), "T704": (1, "first-time", "normal"),
                "T801": (5, "era2-direct", "variable"), "T802": (5, "first-time", "variable"),
                "T803": (5, "first-time", "normal"), "T804": (5, "first-time", "variable"),
                "T811": (8, "era2-direct", "bright"), "T812": (8, "first-time", "bright"),
                "T813": (8, "first-time", "normal")}
        reach = {"T801": 2, "T802": 3, "T803": 1, "T804": 0, "T811": 0, "T812": 0, "T813": 0}
        for i, t in enumerate(sorted(new)):
            f, origin, lb = spec[t]
            tj = json.loads((td / t / "task.json").read_text())
            extra = {"family": f, "origin": origin, "pool": "ready", "room": f"room-{i}", "authored_for": 5}   # pre-D83
            if t == "T703":
                extra["supersedes"] = "T601"
            if t in reach:
                c = tj["conditions"][1]
                extra["jane_smoke"] = {"lab": "0c2757a", c: f"n 4: won with Jane calls {reach[t]}, won with 0 calls "
                                                           f"{4 - reach[t]}, lost with calls 0, lost with 0 calls 0"}
            (td / t / "task.json").write_text(json.dumps({**tj, **extra}))
            labels[t] = lb
        ledger = {"tasks": [{"task": t, "lighting_label": lb} for t, lb in sorted(labels.items())]}
        targets = {str(f): {"known": 5, "first_time": 3} for f in (1, 3, 5, 8)} | {"0": {"known": 7, "first_time": 3}}
        used = set(ex["graduated"]["tasks"]) | set(ex["first_time"]["tasks"]) | {"T606", "T607"}
        return ex, td, ledger, targets, used

    def test_rule_c_is_read_on_the_family_as_it_enters(self):
        """Hegemon (Nov 24 11:58Z / 13:18Z): a carried bright or variable task meets rule C for its family, so the family's
        new tasks are not held for it and no lighting miss is recorded; a family with none still misses it."""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            ex, td, ledger, tg, used = self.world(Path(d))
            for row in ledger["tasks"]:
                if row["task"] == "T605":   # family 1, lineage m's first-time dev task (comes back by graduation)
                    row["lighting_label"] = "variable"
            r = E2.plan_step(2, 10, ex, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"])["report"]
            self.assertEqual(r["lighting_c_by_carried"], {"1": ["T605"]})
            self.assertNotIn("1", r["held_new"])
            self.assertIn("3", r["held_new"])
            short = E2.plan_step(2, 10, ex, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"],
                                 allow_short="D107 rule 2: test")
            self.assertEqual(sorted(short["exam"]["era2"]["lighting_missed"]), ["3"])

    def test_a_held_family_keeps_every_task_and_only_new_tasks_wait(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            ex, td, ledger, tg, used = self.world(Path(d))
            plain = E2.plan_step(2, 10, ex, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"])
            e, r = plain["exam"], plain["report"]
            self.assertEqual(e["families"], [0, 1, 3, 5])           # 1 and 3 stay; 8 is held (D99 note 26)
            self.assertEqual(sorted(r["held_new"]), ["1", "3"])     # without the override their new tasks wait
            self.assertNotIn("T701", E2.exam_ids(e))
            self.assertNotIn("T703", E2.exam_ids(e))
            self.assertEqual((r["held"]["8"]["direct"], r["held"]["8"]["first_time"]), (0, 0))
            self.assertEqual(r["held"]["8"]["reflex_only"], ["T811", "T812", "T813"])
            self.assertEqual(r["qualifying"], [5])
            self.assertFalse(r["ready"])
            self.assertNotIn("short_step", e["era2"])
            short = E2.plan_step(2, 10, ex, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"],
                                 allow_short="D107 rule 2: test", withdrawn={"T607": "D99 note 24: fails its bar"},
                                 cuts_table={"conds": {"T603": {ex["graduated"]["tasks"]["T603"]["conditions"][1]:
                                                                "cut: no recorded win"}}})
            e, r = short["exam"], short["report"]
            self.assertEqual(e["families"], [0, 1, 3, 5])
            self.assertEqual(sorted(e["era2"]["lighting_missed"]), ["1", "3"])   # D99 note 25
            self.assertEqual(e["era2"]["short_step"]["why"], "D107 rule 2: test")
            self.assertEqual(e["era2"]["short_step"]["qualifying"], [5])
            self.assertIn("8", e["era2"]["short_step"]["held"])
            self.assertIn("T701", e["first_time"]["tasks"])          # family 3's non-dim new task goes in
            self.assertEqual(r["dim_refused"], {"3": ["T702"]})     # 3 of 5 dim would be over half
            self.assertIn("T703", e["graduated"]["tasks"])           # family 1's new direct-known task supersedes T601
            self.assertEqual(r["superseded"], {"T601": "T703"})
            self.assertIn("T804", e["first_time"]["tasks"])          # an extra of a family that qualifies without it
            self.assertEqual(e["era2"]["reflex_only"], {"T804": E2.REFLEX_LINE})
            self.assertEqual(e["era2"]["withdrawn"], {"T607": "D99 note 24: fails its bar"})
            c603 = ex["graduated"]["tasks"]["T603"]["conditions"][1]
            self.assertEqual(e["era2"]["conditions_cut"], {"T603": {c603: "D111: no recorded win on the lineage's world "
                                                                          "(no recorded win)"}})
            # the driver's graduation (scripts/lineages.py graduate): lineage m's known move on, its first-time dev
            # graduate, its never-scored held-out come back from the Vault (T606, T607), then rotation and trim
            grad = {"graduated": {"tasks": {**{t: dict(sp) for t, sp in ex["graduated"]["tasks"].items()},
                                            **{t: {**ex["first_time"]["tasks"][t], "from_lineage": 9,
                                                   "was": "first-time-dev"} for t in ("T604", "T605")}}}}
            pkgs = {t: json.loads((td / t / "task.json").read_text()) for t in ("T606", "T607")}
            carried = {t: {**L._task_spec(pkgs[t]), "family": {"T606": 3, "T607": 1}[t]} for t in pkgs}
            merged = L.merge_graduation(e, grad, carried, ex)
            rot, rinfo = E2.rotate_graduation(ex, e, merged, grad, 10)
            fin, tinfo = E2.trim_first_time(e, rot, 10)
            g = fin["graduated"]["tasks"]
            for t in ("T602", "T603", "T604", "T605", "T703"):    # known stay known, dev graduate, the new one in
                self.assertIn(t, g)
            self.assertNotIn("T601", g)                               # superseded: replaced by T703
            self.assertEqual(g["T603"]["conditions"], ["nominal"])   # the D111 cut survives the graduation's spec
            self.assertIn("T606", fin["first_time"]["tasks"])         # carried sealed: still first-time (family listed)
            self.assertNotIn("T607", E2.exam_ids(fin))                # withdrawn: neither first-time nor carried
            self.assertIn("withdrawn", fin["era2"]["reserve"]["T607"]["why"])
            self.assertNotIn("T606", (fin.get("first_time_carry") or {}).get("tasks") or {})
            self.assertEqual(FAM.check_exam(fin), [])
            self.assertEqual(E2.supersede_problems(fin, td), [])
            # idempotent: the driver may run rotation and trim again on re-entry
            self.assertEqual(E2.apply_cuts(fin, 10)[0], fin)

    def test_section_b_table(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            p.write_text(json.dumps({"tasks": {
                "T916": {"counts_toward_minimum": False, "conditions": {
                    "nominal": {"status": "needs_smoke", "why": "no record"},
                    "v:occupied": {"status": "CUT", "why": "routine fault"}, "v:tip": {"status": "CUT", "why": "fault"}}},
                "T934": {"counts_toward_minimum": True, "conditions": {"nominal": {"status": "win"},
                                                                       "v:pinned": {"status": "win"}}},
                "Sxyz": {"conditions": {}}}}))
            t = E2.read_conditions_table(p)
            self.assertEqual(t["counts"], {"T916": False, "T934": True})
            self.assertEqual(t["conds"]["T916"]["v:occupied"], "cut: routine fault")
            self.assertTrue(t["conds"]["T916"]["nominal"].startswith("open: "))
            self.assertNotIn("Sxyz", t["conds"])
            specs = {"T916": {"conditions": ["nominal", "v:occupied", "v:tip"]},
                     "T934": {"conditions": ["nominal", "v:pinned", "v:half"]}}
            self.assertEqual(sorted(E2.conditions_cut(t, specs)["T916"]), ["v:occupied", "v:tip"])
            self.assertEqual(E2.open_conditions(t, specs), {"T916": ["nominal"],
                                                            "T934": ["v:half"]})
            cut = E2.read_conditions_table(p, "cut")                 # D111 at the cut-off, if Hegemon so rules
            self.assertEqual(sorted(E2.conditions_cut(cut, specs)["T916"]), ["nominal", "v:occupied", "v:tip"])
            # a task with every condition cut leaves the exam for the reserve
            e = {"era": 2, "families": [0, 1], "graduated": {"tasks": {"T916": {**specs["T916"], "family": 1}}},
                 "era2": {"conditions_cut": E2.conditions_cut(cut, specs), "reserve": {}}}
            out, info = E2.apply_cuts(e, 10)
            self.assertEqual(out["graduated"]["tasks"], {})
            self.assertEqual(info["emptied"], ["T916"])
            self.assertIn("no condition with a recorded win", out["era2"]["reserve"]["T916"]["why"])

    def test_undecided_cut_cuts_unlisted_and_open_conditions(self):
        """D111 at the cut-off (--undecided cut): every condition without a recorded win is cut, including a task the
        records table does not list at all (e.g. lineage m's first_time_carry, which trim_first_time may draw)."""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "c.json"
            f.write_text(json.dumps({"tasks": {"T801": {"conditions": {
                "nominal": {"status": "win", "why": "w"}, "v:a": {"status": "needs_smoke", "why": "no win yet"}}}}}))
            specs = {"T801": {"conditions": ["nominal", "v:a"]}, "T802": {"conditions": ["nominal", "v:b"]}}
            keep = E2.conditions_cut(E2.read_conditions_table(f, "keep"), specs)
            self.assertEqual(keep, {})
            cut = E2.conditions_cut(E2.read_conditions_table(f, "cut"), specs)
            self.assertEqual(sorted(cut), ["T801", "T802"])
            self.assertEqual(sorted(cut["T801"]), ["v:a"])
            self.assertEqual(sorted(cut["T802"]), ["nominal", "v:b"])
            self.assertIn("not in the records table", cut["T802"]["nominal"])

    def test_sealed_cuts_file_applies_at_graduation_and_logs_counts_only(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "sealed"
            root.mkdir()
            f = root / "cuts.json"
            f.write_text(json.dumps({"tasks": {"T888": {"v:b": "no win in 8 cells"}}}))
            e = {"era": 2, "families": [0, 1], "era2": {"sealed_cuts_file": str(f), "reserve": {}},
                 "first_time": {"tasks": {"T888": {"conditions": ["nominal", "v:a", "v:b"], "family": 1}}, "dev": []}}
            self.assertEqual(E2.apply_cuts(e, 10)[0]["first_time"]["tasks"]["T888"]["conditions"], ["nominal", "v:a", "v:b"])
            with mock.patch.object(E2, "SEALED_ROOT", str(root) + "/"):
                out, info = E2.apply_cuts(e, 10)
            self.assertEqual(out["first_time"]["tasks"]["T888"]["conditions"], ["nominal", "v:a"])
            self.assertEqual((info["cut"], info.get("sealed_cut")), ({}, 1))
            self.assertNotIn("T888", json.dumps(info))

    def test_jane_reach_reads_the_record_on_the_world(self):
        tj = {"conditions": ["nominal", "v:a", "v:b"],
              "jane_smoke": {"lab": "0c2757a", "v:a": "n 4: won with Jane calls 0, won with 0 calls 4: absorbed",
                             "v:b": "n 4: won with Jane calls 2, won with 0 calls 0, lost with calls 2"}}
        self.assertEqual(E2.jane_reach(tj, ["0c2757a"])["reaches"], ["v:b"])
        self.assertEqual(E2.jane_reach(tj, ["e94bd94"])["reaches"], [])      # a Tokyo record on another lab: not counted
        self.assertEqual(E2.jane_reach({"conditions": ["nominal"]}, None)["reaches"], [])
        self.assertEqual(E2.D108_POOL_FRAMES[:2] + E2.D108_POOL_FRAMES[-1:], ("T401", "T402", "T426"))
        self.assertEqual(len(E2.D108_POOL_FRAMES), 23)

    def test_allow_short_writes_with_its_reason(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            ex, td, ledger, tg, used = self.world(Path(d))
            (td / "diversity-ledger.json").write_text(json.dumps(ledger))
            exams = Path(d) / "pack" / "exams"
            exams.mkdir(parents=True)
            (exams / "lineage-9.json").write_text(json.dumps(ex))
            with mock.patch.object(E2, "REPO", Path(d)), mock.patch.object(E2, "used_ids", lambda *_a: used):
                args = ["plan", "--step", "2", "--tasks-dir", str(td), "--targets", json.dumps(tg), "--world-labs", "0c2757a"]
                self.assertEqual(E2.main(args + ["--write"]), 3)                  # not ready: refused
                self.assertEqual(E2.main(args + ["--write", "--allow-short"]), 2)  # no reason: refused
                self.assertEqual(E2.main(args + ["--write", "--allow-short", "--why", "D107", "--withdraw", "T607:gone"]), 0)
                e = json.loads((exams / "lineage-10.json").read_text())
                self.assertEqual(e["era2"]["short_step"]["why"], "D107")
                self.assertEqual(e["era2"]["withdrawn"], {"T607": "gone"})


class ReIdLighting(unittest.TestCase):
    """D127 (Hegemon, Nov 25 03:07Z): a READY task whose task.json `derived_from` names a task that was in an earlier
    lineage's frozen exam AND is on this plan's withdrawn list takes its parent's place one for one in the note-9
    lighting rules (B, C, dim share); nothing else is exempt."""

    def world(self, d: Path, derived_from="T603", label="dim"):
        ex, td, ledger, tg, used = Lineage10Freeze().world(d)
        new = ftfakes.make_tasks(td, 1, first=705)
        tj = json.loads((td / "T705" / "task.json").read_text())
        c = tj["conditions"][1]
        (td / "T705" / "task.json").write_text(json.dumps({
            **tj, "family": 3, "origin": "era2-direct", "pool": "ready", "room": "room-T603", "authored_for": 5,
            "derived_from": {"task": derived_from, "why": "test"},
            "jane_smoke": {"lab": "0c2757a", c: "n 4: won with Jane calls 2, won with 0 calls 2, lost with calls 0, "
                                                "lost with 0 calls 0"}}))
        ledger["tasks"].append({"task": "T705", "lighting_label": label})
        assert list(new) == ["T705"]
        return ex, td, ledger, tg, used

    def plan(self, d: Path, withdrawn: dict, **kw):
        ex, td, ledger, tg, used = self.world(d, **kw)
        return E2.plan_step(2, 10, ex, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"],
                            withdrawn=withdrawn)

    def test_exempt_re_id_joins_in_its_parents_place(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            out = self.plan(Path(d), {"T603": "replaced by T705 (D127)"})
            e, r = out["exam"], out["report"]
            self.assertEqual(r["reid"], {"T705": "re-id of T603 (lighting: counted as its parent)"})
            self.assertIn("T705", e["graduated"]["tasks"])                 # joins as the family's direct-known task
            self.assertEqual(e["graduated"]["tasks"]["T705"]["origin"], "era2-direct")
            self.assertIn("3", r["held_new"])                              # family 3's NEW tasks still wait (rule C)
            self.assertEqual(r["held_new"]["3"]["waiting"], ["T701", "T702"])
            self.assertNotIn("T705", r.get("dim_refused", {}).get("3", []))
            self.assertIn("T705: re-id of T603 (lighting: counted as its parent) (D127)", E2.text_report(r))
            for row in r["lighting_mix"].get("rows", []) if isinstance(r["lighting_mix"].get("rows"), list) else []:
                self.assertNotEqual(row.get("task"), "T705")

    def test_parent_not_withdrawn_is_held_as_before(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            out = self.plan(Path(d), {})
            e, r = out["exam"], out["report"]
            self.assertNotIn("reid", r)
            self.assertNotIn("T705", E2.exam_ids(e))
            self.assertIn("T705", r["held_new"]["3"]["waiting"])

    def test_parent_never_admitted_is_held_as_before(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            out = self.plan(Path(d), {"T699": "never in an exam"}, derived_from="T699")
            e, r = out["exam"], out["report"]
            self.assertNotIn("reid", r)
            self.assertNotIn("T705", E2.exam_ids(e))
            self.assertIn("T705", r["held_new"]["3"]["waiting"])

    def test_one_for_one_and_only_new_tasks_count_in_the_mix(self):
        """The only NEW task of a family being a re-id raises no lighting rule at all; a second task naming the same
        parent goes through the gate as any new task."""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            ex, td, ledger, tg, used = self.world(Path(d))
            for t in ("T701", "T702"):   # family 3's two other new tasks leave the pool
                tj = json.loads((td / t / "task.json").read_text())
                (td / t / "task.json").write_text(json.dumps({**tj, "pool": "dropped"}))
            ftfakes.make_tasks(td, 1, first=706)
            tj = json.loads((td / "T706" / "task.json").read_text())
            (td / "T706" / "task.json").write_text(json.dumps({**tj, "family": 3, "origin": "era2-direct",
                                                               "pool": "ready", "room": "room-x", "authored_for": 5,
                                                               "derived_from": "T603"}))
            ledger["tasks"].append({"task": "T706", "lighting_label": "dim"})
            r = E2.plan_step(2, 10, ex, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"],
                             withdrawn={"T603": "replaced"})["report"]
            self.assertEqual(r["reid"], {"T705": "re-id of T603 (lighting: counted as its parent)"})
            self.assertEqual(r["held_new"]["3"]["waiting"], ["T706"])     # the second derived task is a new task
            self.assertEqual(E2.reids_of({"T707": {"derived_from": "T603"}}, {"T603"}, {"T603": "x"}),
                             {"T707": "T603"})
            self.assertEqual(E2.reids_of({"T707": {"derived_from": "nonsense"}}, {"T603"}, {"T603": "x"}), {})


class Supersedes(unittest.TestCase):
    """task.json `supersedes` (era2-f1-s2's T917 for T911, era2-f3-s2's T830 for T937): the plan retires the old task to
    the reserve (superseded_by), so neither the plan, nor the driver's graduation + rotation, nor the first-time trim
    puts both in one exam; check-ready --exam and the plan's problems name a pair that is."""
    world = StepMinimum.world

    def test_superseded_task_never_in_the_same_exam(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            exam_m, td, used = self.world(Path(d), {0: (0, 3, 0), 1: (1, 2, 0), 3: (1, 2, 0)})
            olds = sorted(exam_m["graduated"]["tasks"])
            g_old, f_old = olds[0], olds[1]
            ready = {t: json.loads((td / t / "task.json").read_text()) for t in sorted(p.name for p in td.iterdir())
                     if (td / t / "task.json").is_file()}
            d1 = next(t for t, tj in ready.items() if tj.get("family") == 1 and tj.get("origin") == "era2-direct")
            f0 = next(t for t, tj in ready.items() if tj.get("pool") == "ready" and not tj.get("family")
                      and tj.get("origin") == "first-time")
            for t, old in ((d1, g_old), (f0, [f_old])):
                (td / t / "task.json").write_text(json.dumps({**ready[t], "supersedes": old}))
            # the old first-time task: lineage m's first-time-dev in this world, graduating at the boundary
            exam_m["first_time"] = {"tasks": {f_old: exam_m["graduated"]["tasks"].pop(f_old)}, "dev": [f_old],
                                    "reps": 2}
            out = E2.plan_step(1, 9, exam_m, td, {}, used, lanes=70, max_hours=10.0)
            e, r = out["exam"], out["report"]
            self.assertEqual(r["superseded"], {g_old: d1, f_old: f0})
            for old, new in r["superseded"].items():
                self.assertEqual(e["era2"]["reserve"][old]["superseded_by"], new)
                self.assertNotIn(old, E2.exam_ids(e))
            self.assertIn(d1, e["graduated"]["tasks"])
            self.assertIn(f0, e["first_time"]["tasks"])
            self.assertEqual(E2.supersede_problems(e, td), [])
            self.assertFalse([x for x in r["problems"] if "supersedes" in x])
            self.assertIn(f"superseded: {g_old} -> reserve ({d1} supersedes it", E2.text_report(r))
            # the driver's graduation brings both old ones back (lineage m's graduated + its first-time-dev): rotation
            # drops them (reserve), the trim drops a superseded first-time task (e.g. a carried one)
            grad = {"graduated": {"tasks": {g_old: {**exam_m["graduated"]["tasks"][g_old], "family": 0},
                                            f_old: {**exam_m["first_time"]["tasks"][f_old], "was": "first-time-dev"}}}}
            merged = {**e, "graduated": {"tasks": {**e["graduated"]["tasks"], **grad["graduated"]["tasks"]}}}
            rot, info = E2.rotate_graduation(exam_m, e, merged, grad, 9)
            self.assertNotIn(g_old, rot["graduated"]["tasks"])
            self.assertNotIn(f_old, rot["graduated"]["tasks"])
            carried = {**rot, "first_time": {**rot["first_time"], "tasks": {**rot["first_time"]["tasks"],
                                                                            f_old: exam_m["first_time"]["tasks"][f_old]}}}
            trimmed, tinfo = E2.trim_first_time(e, carried, 9)
            self.assertNotIn(f_old, E2.exam_ids(trimmed))
            self.assertEqual(tinfo.get("superseded"), [f_old])
            self.assertEqual(E2.supersede_problems(trimmed, td), [])
            # a hand-made exam with both: named
            both = {**e, "graduated": {"tasks": {**e["graduated"]["tasks"], g_old: {"conditions": ["nominal"],
                                                                                    "profiles": ["reg"]}}}}
            self.assertEqual(E2.supersede_problems(both, td),
                             [f"{d1} supersedes {g_old}: both are named in the exam (one exam never holds both)"])
            # a superseding task that does not join the exam retires nothing
            self.assertEqual(E2.superseded_in(td, [t for t in ready if t not in (d1, f0)]), {})


class Reindex(unittest.TestCase):
    """From step 2 on, the plan names a kept base-task condition whose index (so its per-cell train block) moved."""

    def test_reindex_named_from_step2_only(self):
        e8 = {"conditions": ["nominal", "v1:a", "v1:b", "v2:a"], "profiles": ["reg", "hard"], "seeds": {"train_base": 940100}}
        e9 = {**e8, "era": 2, "families": [0, 1], "conditions": ["nominal", "v1:b", "v2:a"]}
        self.assertEqual(E2.reindex_problems(e8, e9), [])                 # step 1 from Era 1: the accepted cut
        self.assertEqual(E2.reindex_problems(e9, dict(e9)), [])            # step 2 keeping the list: stable
        e10 = {**e9, "conditions": ["nominal", "v2:a"]}
        self.assertEqual(len(E2.reindex_problems(e9, e10)), 1)
        self.assertIn("v2:a re-indexed 2 -> 1", E2.reindex_problems(e9, e10)[0])
        self.assertIn("train_base moved", E2.reindex_problems(e9, {**e9, "seeds": {"train_base": 940200}})[0])
        lin9 = json.loads((Path(__file__).resolve().parents[2] / "pack/exams/lineage-9.json").read_text())
        self.assertEqual(E2.p4a_keep(list(lin9["conditions"]), 6), lin9["conditions"])   # step 2 keeps lineage 9's order


if __name__ == "__main__":
    unittest.main()


class CellMinutes(unittest.TestCase):
    """era2.cell_min (family 9 long jobs): the wall plan weights each dev cell by its family's lane-minutes; absent,
    the plan is the flat ISAAC_CELL_MIN one."""

    def test_weighted_minutes(self):
        sp = {"conditions": ["nominal", "v:a"], "profiles": ["reg", "hard"]}
        ex = {"task": "P4a", "task_family": 0, "conditions": ["nominal"], "profiles": ["reg", "hard"], "reps": 4,
              "dev_reps": {"default": 2}, "dev_on_reps": [0],
              "graduated": {"tasks": {"T501": {**sp, "family": 0}, "T991": {**sp, "family": 9}}}}
        flat = E2.dev_lane_minutes(ex, {"T992": {**sp, "family": 9}}, 2, None)
        cells = E2.dev_cells_per_library(ex, {"T992": {**sp, "family": 9}}, 2)["total"]
        self.assertAlmostEqual(flat, cells * E2.ISAAC_CELL_MIN)
        w = E2.dev_lane_minutes(ex, {"T992": {**sp, "family": 9}}, 2, {"9": 25.0})
        # P4a 2 scenarios x 3 + T501 4 x 3 at 5.45; T991 4 x 3 + T992 4 x (2 + 1) at 25
        self.assertAlmostEqual(w, (6 + 12) * E2.ISAAC_CELL_MIN + (12 + 12) * 25.0)
