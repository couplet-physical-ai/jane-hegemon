"""D90 (Hegemon, Nov 22): train cells unreachable by construction are repaired at each boundary from 7 -> 8 on.

scripts/trainrepair.py on synthetic run dirs (the records rule), the offline pose screen and the draws, the exam key,
lineages/lineage-8/boundary.patch's stage/firsttime.py graduated_cells (applied to a temp copy), graduation_plan
(the D90 page stays free, the key is never carried) and Driver.d90_repair's logging.

    timeout 300 python3 -m unittest discover -s scripts/tests -p test_trainrepair.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO))
import lineages as L  # noqa: E402
import trainrepair as TR  # noqa: E402

# a graduated jam task: dock centre x 0.42, the jam box laid at 0.42 +- 4 mm (seed-deterministic, tasks.kit.layout)
TASK = {"id": "T901", "conditions": ["nominal", "v:jam"], "profiles": ["reg", "hard"],
        "layout": {"items": {"box": {"at": [0.46, 0.0, 0.81], "jitter_xy": [0.01, 0.01]}},
                   "conditions": {"v:jam": {"items": {"box": {"at": [0.42, -0.34, 0.84], "yaw_deg": -30,
                                                              "jitter_xy": [0.004, 0.004], "jitter_yaw_deg": 4}}}}},
        "routine_cfg": {"target": {"name": "box"}, "place": {"center": [0.42, -0.34]}}}
SPEC = {"conditions": ["nominal", "v:jam"], "profiles": ["reg", "hard"], "backend": {}}


def exam(train=(0, 1), tasks=None, repair=None) -> dict:
    g = {t: {**SPEC, "from_lineage": 6, "was": "first-time-dev",
             "offsets": {"dev": [0, 5], "guard": [4, 7], "train": list(train)}} for t in (tasks or ["T901"])}
    if repair:
        g["T901"]["train_repair"] = repair
    return {"task": "P4a", "conditions": ["nominal"], "profiles": ["reg", "hard"], "reps": 4,
            "seeds": {"train_base": 940100, "train_reps": 2, "dev_base": 964000, "guard_base": 965004},
            "graduated": {"tasks": g}, "first_time": {"tasks": {"T950": SPEC}, "dev": ["T950"], "reps": 4}}


def episode(runs: Path, lin: int, name: str, tid: str, cond: str, prof: str, seed: int, lib: str, *,
            success=False, valid=True, unreach=True, result=True) -> Path:
    d = runs / f"lineage-{lin}" / "rounds" / name / f"{tid}-{cond.replace(':', '_')}-{prof}-s{seed}"
    d.mkdir(parents=True)
    (d / "spec.json").write_text(json.dumps({"task": tid, "seed": seed, "ft_condition": cond, "ft_profile": prof,
                                             "params": {"kit": {"tid": tid, "condition": cond, "profile": prof,
                                                                "seed": seed}},
                                             "crystal": {"library": lib}}))
    if result:
        (d / "result.json").write_text(json.dumps({"valid": valid, "success": success,
                                                   "failure_mode": "success" if success else "gt_fail:seated"}))
    (d / "episode.log").write_text("[t] reseat {'item': {'c': [0.41, -0.34]}}\n"
                                   + ("[t] release_unreachable side=left\n" if unreach else "[t] release ok\n"))
    return d


class Records(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trainrepair-"))
        self.runs = self.tmp / "runs"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fill(self, seed, n, libs, prof="hard", tag="r", **kw):
        for i in range(n):
            episode(self.runs, 6 + i % 2, f"{tag}{seed}-{i}", "T901", "v:jam", prof, seed, f"lib{i % libs}", **kw)

    def dead(self, ex=None):
        return {TR.cell_key(c) for c in TR.dead_cells(ex or exam(), 7, self.runs)[0]}

    def test_the_rule(self):
        # train cells of T901 at [0, 1]: v:jam/reg 940140/940141, v:jam/hard 940160/940161
        self.fill(940160, 8, 3)                       # dead: 8 episodes, 3 libraries, all release_unreachable
        self.fill(940161, 7, 3)                       # 7 episodes: not enough
        self.fill(940140, 9, 2, prof="reg")           # 2 libraries: not enough
        self.fill(940141, 9, 3, prof="reg")
        episode(self.runs, 7, "ok", "T901", "v:jam", "reg", 940141, "libX", success=True, unreach=False)
        self.assertEqual(self.dead(), {"T901/v:jam/hard|940160"})

    def test_invalid_and_unrecorded_episodes_do_not_count_and_one_other_failure_saves_the_cell(self):
        self.fill(940160, 8, 3)
        episode(self.runs, 7, "inv", "T901", "v:jam", "hard", 940160, "libY", valid=False, unreach=False)
        episode(self.runs, 7, "nores", "T901", "v:jam", "hard", 940160, "libZ", unreach=False, result=False)
        self.assertEqual(self.dead(), {"T901/v:jam/hard|940160"})
        episode(self.runs, 6, "other", "T901", "v:jam", "hard", 940160, "libW", unreach=False)
        self.assertEqual(self.dead(), set())

    def test_lineage_before_last_only_and_links_counted_once(self):
        self.fill(940160, 6, 3)
        d = episode(self.runs, 5, "old", "T901", "v:jam", "hard", 940160, "libQ")      # lineage 5: not read at 7
        (self.runs / "lineage-7" / "shared").mkdir(parents=True)
        os.symlink(d, self.runs / "lineage-7" / "shared" / d.name)                       # a link: not followed
        os.symlink(self.runs / "lineage-6" / "rounds", self.runs / "lineage-7" / "rounds-link")
        self.assertEqual(self.dead(), set())
        self.fill(940160, 2, 1, tag="more")   # 8 episodes now
        self.assertEqual(self.dead(), {"T901/v:jam/hard|940160"})

    def test_only_train_cells_of_graduated_tasks(self):
        # a dev seed and a first-time task's cells are never read
        for i in range(9):
            episode(self.runs, 7, f"d{i}", "T901", "v:jam", "hard", 964060, f"l{i}")
            episode(self.runs, 7, f"f{i}", "T950", "v:jam", "hard", 940160, f"l{i}")
        self.assertEqual(self.dead(), set())

    def test_cli_report(self):
        self.fill(940160, 8, 3)
        ex = self.tmp / "exams"
        ex.mkdir()
        (ex / "lineage-7.json").write_text(json.dumps(exam()))
        out = self.tmp / "dead.json"
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            TR.main(["--lineage", "7", "--runs", str(self.runs), "--exams", str(ex), "--out", str(out)])
        self.assertEqual([TR.cell_key(c) for c in json.loads(out.read_text())], ["T901/v:jam/hard|940160"])


class Screen(unittest.TestCase):
    def test_pose_is_the_layout(self):
        from tasks.kit import layout
        for s in (940160, 940161, 940977):
            x = layout(TASK, "v:jam", s)["items"]["box"]["at"][0]
            self.assertAlmostEqual(TR.pose_dx_mm(TASK, "v:jam", s), round((x - 0.42) * 1000, 2))
        self.assertIsNone(TR.pose_dx_mm(TASK, "nominal", 940100))
        self.assertIsNone(TR.pose_dx_mm(None, "v:jam", 940160))
        self.assertIsNone(TR.pose_dx_mm({**TASK, "routine_cfg": {}}, "v:jam", 940160))

    def test_real_jam_cells_reproduce_the_recorded_layouts(self):
        """The dead L7 cells (diag/jam-reach-l7.md, recorded spawn x) from the committed task packages (6 of the 7: the
        seventh is a held-out task's, withheld from the public release)."""
        want = {("T458", "hard", 940162): -3.8, ("T458", "hard", 940163): -2.7,
                ("T461", "hard", 940160): -3.5, ("T461", "reg", 940141): -3.8, ("T474", "hard", 940160): -1.1,
                ("T474", "hard", 940161): -2.7}
        # The recorded spawns are lineage 7's layouts. Since then, the restcheck fixes (90513e4, overseer ruling 06:58Z
        # Nov 29) re-authored T461's v:jam start pose to the settled level pose (at x 0.42 -> 0.4171, rpy removed), so
        # the current package lays the pack 2.9 mm shorter. Lineage 7 laid it out from its authored x: put that back
        # so the per-seed jitter, the dock and pose_dx_mm itself are still checked exactly against the recording.
        l7_jam_x = {"T461": 0.42}
        for (tid, _p, seed), dx in want.items():
            if WH.missing(REPO / "tasks" / tid / "task.json"):   # a held-out task's package: only its cells skip
                with self.subTest(tid=tid, seed=seed):
                    self.skipTest(WH.reason(f"held-out task package {tid}", [REPO / "tasks" / tid]))
                continue
            t = json.loads((REPO / "tasks" / tid / "task.json").read_text())
            if tid in l7_jam_x:
                t["layout"]["conditions"]["v:jam"]["items"][t["routine_cfg"]["target"]["name"]]["at"][0] = l7_jam_x[tid]
            self.assertAlmostEqual(TR.pose_dx_mm(t, "v:jam", seed), dx, delta=0.051, msg=f"{tid} {_p} {seed}")


class Plan(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trainrepair-"))
        self.runs = self.tmp / "runs"
        for i in range(8):   # lineage 7's T901 v:jam/hard rep 0 (940160) is dead
            episode(self.runs, 6 + i % 2, f"r{i}", "T901", "v:jam", "hard", 940160, f"lib{i % 3}")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def plan(self, task=TASK, prior=None, n=8):
        return TR.plan(7, n, exam((0, 1)), exam((2, 3)), lambda tid: task if tid == "T901" else None, self.runs, prior)

    def test_slot_repair_and_screen(self):
        p = self.plan()
        self.assertEqual([TR.cell_key(c) for c in p["dead"]], ["T901/v:jam/hard|940160"])
        slots = {(r["profile"], r["rep"]): r for r in p["repairs"]}
        self.assertEqual(p["rotated_dead"], ["T901/v:jam/hard|940160"])   # amendment 2: rotated out, pose-judged
        self.assertEqual(len(p["screen"]), 4)                             # every incoming jam train seed is screened
        for s in p["screen"]:
            self.assertEqual(s["flagged"], s["pose_dx_mm"] <= -TR.D90_SHORT_MM)
        flagged = {(s["cell"].split("/")[2].split("|")[0], s["rep"]) for s in p["screen"] if s["flagged"]}
        self.assertEqual(set(slots), flagged)                              # the flagged slots only
        for r in p["repairs"]:
            self.assertLessEqual(len(r["draws"]), TR.D90_MAX_DRAWS)
            for d in r["draws"]:
                self.assertEqual(d["ok"], d["pose_dx_mm"] >= TR.D90_PAST_MM)
                self.assertFalse(16 <= d["offset"] <= 19)
                self.assertEqual(d["page"], 10)                           # the top train page (2 conditions: 0..10)
                self.assertEqual(d["seed"] % 20, d["offset"])
            if r["status"] == "replaced":
                self.assertTrue(r["draws"][-1]["ok"] and r["seed"] == r["draws"][-1]["seed"])
                self.assertTrue(r["teacher"].startswith("pending"))
        self.assertEqual(self.plan(), p)                                  # deterministic

    def test_success_floor_spares_seeds_inside_the_observed_range(self):
        """Amendment 2: a recorded success at -3 mm spares every seed laid shorter than 1 mm but not shorter than -3 mm,
        and a draw within 0.5 mm of that floor is accepted."""
        succ = next(s for s in range(940500, 940999) if (TR.pose_dx_mm(TASK, "v:jam", s) or 0) <= -3.0)
        fl = TR.pose_dx_mm(TASK, "v:jam", succ)
        for i in range(2):
            episode(self.runs, 7, f"ok{i}", "T901", "v:jam", "reg", succ, "libX", success=True, unreach=False)
        p = self.plan()
        for s in p["screen"]:
            self.assertEqual(s["success_floor_mm"], fl)
            self.assertEqual(s["flagged"], s["pose_dx_mm"] <= -TR.D90_SHORT_MM and s["pose_dx_mm"] < fl)
        for r in p["repairs"]:
            for d in r["draws"]:
                self.assertEqual(d["ok"], d["pose_dx_mm"] >= TR.D90_PAST_MM or d["pose_dx_mm"] >= fl + 0.5)
        bad = TR.success_floor(self.runs, [6, 7], {"T901"}, lambda tid: TASK)          # failures never set a floor
        self.assertEqual(bad, {("T901", "v:jam"): fl})

    def test_drop_after_five_draws(self):
        short = json.loads(json.dumps(TASK))
        short["layout"]["conditions"]["v:jam"]["items"]["box"]["at"][0] = 0.415   # every pose >= 1 mm short
        p = self.plan(short)
        self.assertTrue(p["repairs"])
        for r in p["repairs"]:
            self.assertEqual((r["status"], r["seed"], len(r["draws"])), ("dropped", None, 5))
        cells = TR.train_cells(p["exam"])
        self.assertFalse([c for c in cells if c["condition"] == "v:jam"])   # every jam train slot dropped
        self.assertEqual(len([c for c in cells if c["condition"] == "nominal"]), 4)

    def test_prior_draws_are_never_reused(self):
        p1 = self.plan()
        used = {("T901", d["seed"]) for r in p1["repairs"] for d in r["draws"]}
        p2 = self.plan(prior=used)
        self.assertFalse(used & {("T901", d["seed"]) for r in p2["repairs"] for d in r["draws"]})
        self.assertEqual(TR.prior_repair_seeds([p1["exam"]]), used)

    def test_the_exam_changes_only_train_repair(self):
        for i in range(8):   # a records-dead non-jam slot (no pose model: repaired from records)
            episode(self.runs, 6 + i % 2, f"x{i}", "T901", "nominal", "reg", 940100, f"lib{i % 3}")
        p = self.plan()
        self.assertTrue(p["repairs"])
        cells = {(c["condition"], c["profile"], c["rep"]): c["seed"] for c in TR.train_cells(p["exam"])}
        for r in p["repairs"]:
            self.assertEqual(cells.get((r["condition"], r["profile"], r["rep"])), r["seed"])
        e, before = json.loads(json.dumps(p["exam"])), exam((2, 3))
        tr = e["graduated"]["tasks"]["T901"].pop("train_repair")
        self.assertEqual(e, before)                                       # dev, guard, first-time: untouched
        self.assertEqual(set(tr), {f"{r['condition']}/{r['profile']}" for r in p["repairs"]})

    def test_non_jam_cells_take_the_first_draw(self):
        for i in range(8):
            episode(self.runs, 7, f"n{i}", "T901", "nominal", "reg", 940100, f"lib{i % 3}")
        r = [r for r in self.plan()["repairs"] if r["condition"] == "nominal"]
        self.assertEqual(len(r), 1)
        self.assertEqual((r[0]["status"], len(r[0]["draws"]), r[0]["draws"][0]["pose_dx_mm"]), ("replaced", 1, None))


class BoundaryPatch(unittest.TestCase):
    """lineages/lineage-8/boundary.patch on a temp copy of stage/: applied there before the 7 -> 8 boundary; after it
    (80e516b) main already has it, so the copy is used as it is (applied or applies, as D81's tests do)."""

    PATCH = REPO / "lineages/lineage-8/boundary.patch"

    @staticmethod
    def applied_or_applies(cwd: Path) -> str:
        """'applies' (the patch applies cleanly) or 'applied' (it reverses cleanly: main already has it); else fail."""
        fwd = subprocess.run(["git", "apply", "--check", str(BoundaryPatch.PATCH)], cwd=cwd,
                             capture_output=True, text=True, timeout=60)
        if fwd.returncode == 0:
            return "applies"
        rev = subprocess.run(["git", "apply", "--check", "--reverse", str(BoundaryPatch.PATCH)], cwd=cwd,
                             capture_output=True, text=True, timeout=60)
        if rev.returncode:
            raise AssertionError(f"boundary.patch neither applies nor is applied: {fwd.stderr}")
        return "applied"

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="trainrepair-patch-"))
        shutil.copytree(REPO / "stage", cls.tmp / "stage", ignore=shutil.ignore_patterns("__pycache__", "tests"))
        # stage/ before the patch (cls.FT0) and after it (cls.FT), whichever side main is on
        before = cls.tmp / "before"
        shutil.copytree(cls.tmp / "stage", before / "stage")
        if cls.applied_or_applies(cls.tmp) == "applies":
            r = subprocess.run(["git", "apply", str(cls.PATCH)], cwd=cls.tmp, capture_output=True, text=True, timeout=60)
            if r.returncode:
                raise AssertionError(f"boundary.patch does not apply: {r.stderr}")
        else:
            r = subprocess.run(["git", "apply", "--reverse", str(cls.PATCH)], cwd=before, capture_output=True, text=True,
                               timeout=60)
            if r.returncode:
                raise AssertionError(f"boundary.patch does not reverse: {r.stderr}")
        spec0 = importlib.util.spec_from_file_location("ft_unpatched", before / "stage" / "firsttime.py")
        cls.FT0 = importlib.util.module_from_spec(spec0)
        spec0.loader.exec_module(cls.FT0)
        spec = importlib.util.spec_from_file_location("ft_patched", cls.tmp / "stage" / "firsttime.py")
        cls.FT = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.FT)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_patch_applies_to_this_checkout(self):
        self.assertIn(self.applied_or_applies(REPO), ("applies", "applied"))
        self.assertEqual(L.patch_files((REPO / "lineages/lineage-8/boundary.patch").read_text()), ["stage/firsttime.py"])

    def test_graduated_cells_honour_train_repair_only(self):
        FT0 = self.FT0
        repair = {"v:jam/hard": {"0": {"seed": 940973}, "1": {"seed": None}}}
        plain, fixed = exam((2, 3)), exam((2, 3), repair=repair)
        scen = self.FT.graduated_scenarios(plain)
        for split, k in (("dev", 4), ("guard", 4), ("train", 2)):
            sc = self.FT.graduated_scenarios(plain, split)
            self.assertEqual(self.FT.graduated_cells(plain, split, sc, lambda _s: k),
                             FT0.graduated_cells(plain, split, sc, lambda _s: k))   # no key: exactly as before
        self.assertEqual(self.FT.graduated_cells(fixed, "dev", scen, lambda _s: 4),
                         FT0.graduated_cells(plain, "dev", scen, lambda _s: 4))
        got = {(c["scenario"], c["rep"]): c["seed"] for c in self.FT.graduated_cells(fixed, "train", scen, lambda _s: 2)}
        self.assertEqual(got[("T901/v:jam/hard", 0)], 940973)
        self.assertNotIn(("T901/v:jam/hard", 1), got)
        self.assertEqual(got[("T901/v:jam/reg", 0)], 940142)
        self.assertEqual({(c["tid"], c["condition"], c["profile"], c["rep"], c["seed"]) for c in TR.train_cells(fixed)},
                         {(s.split("/")[0], *s.split("/")[1:], r, v) for (s, r), v in got.items()})
        with self.assertRaises(self.FT.FirstTimeError):
            self.FT.graduated_cells(exam((2, 3), repair={"v:jam/hard": {"0": {"seed": 940977}}}), "train", scen,
                                    lambda _s: 2)   # +17: D41's


class Graduation(unittest.TestCase):
    def test_train_repair_is_never_carried_and_the_top_train_page_is_kept(self):
        e7 = exam((2, 3), repair={"v:jam/hard": {"0": {"seed": 940973}}})
        e7["first_time"] = {"tasks": {}, "dev": ["T950"], "reps": 4}
        e7["first_time"]["tasks"]["T950"] = SPEC
        from unittest import mock
        with mock.patch.object(L, "ft_drawn", lambda e: True):
            g = L.graduation_plan(8, e7, Path("/nonexistent"))
        self.assertNotIn("train_repair", g["graduated"]["tasks"]["T901"])
        self.assertEqual(g["graduated"]["tasks"]["T901"]["offsets"]["train"], [4, 5])
        # at the last offsets of the page before the D90 page: the next lineage (>= 8) is Blocked, never on page 10
        e7["graduated"]["tasks"]["T901"].update({"offsets": {"dev": [0, 5], "guard": [4, 7], "train": [14, 15]},
                                                 "pages": {"train": 9}})
        with mock.patch.object(L, "ft_drawn", lambda e: True), self.assertRaises(L.Blocked):
            L.graduation_plan(8, e7, Path("/nonexistent"))
        with mock.patch.object(L, "ft_drawn", lambda e: True):   # before D90 (into lineage 7): page 10 as before
            self.assertEqual(L.graduation_plan(6, e7, Path("/nonexistent"))["graduated"]["tasks"]["T901"]["pages"],
                             {"train": 10})


class Hook(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trainrepair-hook-"))
        self.runs = self.tmp / "runs"
        for i in range(8):
            episode(self.runs, 6 + i % 2, f"r{i}", "T901", "v:jam", "hard", 940160, f"lib{i % 3}")
            episode(self.runs, 6 + i % 2, f"x{i}", "T901", "nominal", "reg", 940100, f"lib{i % 3}")
        self.saved = (L.RUNS, L.DRIVER_DIR)
        L.RUNS, L.DRIVER_DIR = self.runs, self.tmp / "driver"
        self.events = []
        d = L.Driver.__new__(L.Driver)
        files: dict[str, str] = {}

        def append(p, text):
            files[str(p)] = files.get(str(p), "") + text

        def write(p, text):
            files[str(p)] = text
        d.w = types.SimpleNamespace(now=lambda: 1795000000.0, dry=False, append=append, write=write)
        d.say = lambda msg: None
        d.event = lambda m, ev: self.events.append((m, ev))
        d.show_main = lambda path: json.dumps(TASK) if path == "tasks/T901/task.json" else None
        self.d, self.files = d, files

    def tearDown(self):
        L.RUNS, L.DRIVER_DIR = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_logged_once_per_boundary(self):
        b: dict = {}
        out = self.d.d90_repair(7, 8, exam((0, 1)), exam((2, 3)), {"released": {}}, b)
        self.assertIn("train_repair", out["graduated"]["tasks"]["T901"])
        rec = json.loads(self.files[str(L.DRIVER_DIR / "train-repair-lineage-8.json")])
        self.assertEqual((rec["boundary"], rec["rule"], rec["seed"]), ("7 -> 8", "D90", TR.D90_SEED))
        self.assertEqual([TR.cell_key(c) for c in rec["dead"]], ["T901/nominal/reg|940100", "T901/v:jam/hard|940160"])
        self.assertIn("D90 at the 7 -> 8 boundary", self.files[str(L.DRIVER_DIR / "driver.log")])
        row = json.loads(self.files[str(self.runs / "lineage-7" / "change-ledger.jsonl")])
        self.assertEqual((row["subject"], row["kind"]), ("train-repair", "note"))
        self.assertEqual(len(self.events), 1)
        self.assertEqual(self.d.d90_repair(7, 8, exam((0, 1)), exam((2, 3)), {"released": {}}, b), out)
        self.assertEqual((len(self.events), self.files[str(L.DRIVER_DIR / "driver.log")].count("D90")), (1, 1))

    def test_before_lineage_8_nothing(self):
        e = exam((2, 3))
        self.assertIs(self.d.d90_repair(6, 7, exam((0, 1)), e, {"released": {}}, {}), e)
        self.assertEqual((self.files, self.events), ({}, []))

    def test_fails_open(self):
        from unittest import mock
        e = exam((2, 3))
        with mock.patch.object(TR, "plan", side_effect=RuntimeError("boom")), \
                mock.patch.object(L, "_trmod", lambda: TR):
            self.assertIs(self.d.d90_repair(7, 8, exam((0, 1)), e, {"released": {}}, {}), e)
        self.assertIn("FAILED", self.files[str(L.DRIVER_DIR / "driver.log")])

    def test_constants_fixed(self):
        self.assertEqual((TR.D90_FROM_LINEAGE, L.D90_FROM_LINEAGE, TR.D90_SEED, TR.D90_REASONS, TR.D90_MIN_EPISODES,
                          TR.D90_MIN_LIBRARIES, TR.D90_MAX_DRAWS, TR.D90_SHORT_MM, TR.D90_PAST_MM),
                         (8, 8, "D90-18ac744e90759323", ("release_unreachable",), 8, 3, 5, 1.0, 1.0))


if __name__ == "__main__":
    unittest.main()
