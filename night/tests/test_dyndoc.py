"""L13 B9 (prereg Amendment 20 + choice C8 (i)): a night whose exam has DYNAMICS cells with a roll-stop task gets
reference/roll-stop.md (the jane section of docs/concepts/dynamics.md, its figures filled from the task package) and a
README paragraph (night/dyndoc.py); every exam through lineage 12 (no dynamics block) gives a byte-identical night.
Veil-clean, no task id, every figure from the package.

    timeout 600 python3 -m unittest night.tests.test_dyndoc
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from night import dyndoc as DD
from night import run as R
from night.tests import test_night as TN
from veil import core

REPO = Path(__file__).resolve().parents[2]
PKG = REPO / "tasks" / "T1350"
E12 = json.loads((REPO / "pack/exams/lineage-12.json").read_text())


def dyn_exam(base: dict | None = None) -> dict:
    return {**(base or E12), "dynamics": {"tasks": {"T1350": {"conditions": ["nominal", "v:lat0", "v:lat20"],
                                                               "profiles": ["reg"], "category": "roll-stop",
                                                               "task_type": "trap"}}}}


class Doc(unittest.TestCase):
    def test_only_an_exam_with_a_roll_stop_task_gets_it(self):
        for exam in (None, {}, E12, {"era": 2}, {"dynamics": {}}, {"dynamics": {"tasks": {}}}, {"dynamics": "x"},
                     {"dynamics": {"tasks": {"T9999": {}}}}, {"dynamics": {"tasks": {"T461": {}}}}):
            self.assertIsNone(DD.for_exam(exam), exam if not isinstance(exam, dict) or len(exam) < 5 else "lineage 12")
        for k in range(1, 13):
            p = REPO / f"pack/exams/lineage-{k}.json"
            if p.exists():
                self.assertIsNone(DD.for_exam(json.loads(p.read_text())), p.name)
        d = DD.for_exam(dyn_exam())
        self.assertEqual(sorted(d["reference"]), [DD.REFERENCE])
        self.assertIn(DD.REFERENCE, d["readme"])

    def test_veil_clean_and_no_task_id(self):
        d = DD.for_exam(dyn_exam())
        ref = d["reference"][DD.REFERENCE]
        self.assertEqual(core.lint(d["readme"]), [])
        self.assertEqual(core.lint(ref), [])
        for text in (d["readme"], ref):
            self.assertIsNone(re.search(r"\bT\d{3,4}\b", text))
            self.assertNotIn("{", text.replace("{lo: [six], hi: [six]}", ""))   # every field filled
            self.assertNotIn("<!--", text)
            for word in ("FR-dyn", "frdyn", "oracle", "trap04", "trap@", "judge", "PhysX", "MuJoCo", "Hegemon"):
                self.assertNotIn(word.lower(), text.lower())

    def test_practice_context_is_gated_by_station(self):
        none = DD.for_exam(dyn_exam())
        none_readme = none["readme"]
        none_ref = none["reference"][DD.REFERENCE]
        self.assertNotIn("ball-catch practice station", none_readme.lower())
        self.assertNotIn("ball-catch practice station", none_ref.lower())
        self.assertNotIn("practice order", none_readme.lower())
        plain = " ".join(none_readme.split())
        self.assertIn("Tonight's rehearsals replay the day's work orders and the ball-catch station is not among them: check a reflex with your own unit and replay tests", plain)
        self.assertIn("lib/rust/jl-skills/src/dyn_reflex.rs", none_readme)
        self.assertIn("make_reflex", none_readme)
        self.assertIn("jl_core::DynReflex", none_readme)
        self.assertIn("read-only `jl-py`", plain)
        self.assertNotIn("Today's day shifts include", none_ref)

        distinct_exam = dyn_exam()
        distinct_exam["dynamics"]["train"] = {"tasks": {"T1450": {}}, "reps": 2, "base": 941000}
        distinct = DD.for_exam(distinct_exam)
        distinct_ref = distinct["reference"][DD.REFERENCE]
        distinct_ref_plain = " ".join(distinct_ref.split())
        self.assertIn("lib/rust/jl-skills/src/dyn_reflex.rs", distinct_ref_plain)
        self.assertIn("make_reflex", distinct_ref_plain)
        self.assertIn("read-only Python shim (`lib/rust/jl-py`)", distinct_ref_plain)
        self.assertIn("Do not edit `jl-py`", distinct_ref_plain)
        self.assertEqual(core.lint(distinct["readme"]), [])
        self.assertEqual(core.lint(distinct_ref), [])
        self.assertIn("ball-catch practice station", distinct["readme"].lower())
        self.assertIn("ball-catch practice station", distinct_ref.lower())
        self.assertIn("ball speed range", distinct["readme"])
        self.assertIn("ball speed range", distinct_ref)
        self.assertIn("6 roll-stop practice orders", distinct["readme"])
        self.assertNotIn("Today's day shifts include", distinct_ref)

        same_exam = dyn_exam()
        same_exam["dynamics"]["train"] = {"tasks": {"T1350": {}}, "reps": 2, "base": 941000,
                                             "fallback_step_3_option_a": True}
        same = DD.for_exam(same_exam)
        same_ref = same["reference"][DD.REFERENCE]
        self.assertEqual(core.lint(same["readme"]), [])
        self.assertEqual(core.lint(same_ref), [])
        self.assertNotIn("ball-catch practice station", same["readme"].lower())
        self.assertNotIn("ball-catch practice station", same_ref.lower())
        self.assertIn("at the ball-catch station", same["readme"].lower())
        self.assertIn("the work order's `config_json` supplies the settings in force", " ".join(same_ref.split()).lower())
        self.assertNotIn("Today's day shifts include", same_ref)

        generic_exam = dyn_exam()
        generic_exam["dynamics"]["train"] = {"tasks": {"T1450": {}}, "reps": 2, "base": 941000}
        with tempfile.TemporaryDirectory() as tmp:
            tasks_root = Path(tmp)
            shutil.copytree(PKG, tasks_root / "T1350")
            shutil.copytree(REPO / "tasks/T1450", tasks_root / "T1450")
            exam_task = tasks_root / "T1350/task.json"
            exam_data = json.loads(exam_task.read_text())
            exam_data["station_label"] = None
            exam_task.write_text(json.dumps(exam_data))
            generic = DD.for_exam(generic_exam, tasks_root=tasks_root)
        generic_readme = generic["readme"]
        generic_ref = generic["reference"][DD.REFERENCE]
        generic_plain = " ".join(generic_readme.split())
        self.assertEqual(core.lint(generic_readme), [])
        self.assertEqual(core.lint(generic_ref), [])
        self.assertIn("Today's day shifts include", generic_readme)
        self.assertIn("Each work order supplies its station-specific settings in `config_json`", generic_plain)
        self.assertIn("tables in `reference/roll-stop.md` describe the ball-catch station", generic_plain)
        self.assertNotIn("reference tables below", generic_plain.lower())
        self.assertIn("lib/rust/jl-skills/src/dyn_reflex.rs", generic_plain)
        self.assertIn("make_reflex", generic_plain)
        self.assertIn("lib/rust/jl-py` shim is read-only", generic_plain)
        self.assertNotIn("Today's day shifts include", generic_ref)

    def test_the_figures_are_the_packages(self):
        t = json.loads((PKG / "task.json").read_text())
        d, j = t["dyn"], t["dyn"]["judge"]
        ref = DD.render(PKG)
        self.assertTrue(ref.startswith("## The roll-stop reflex"))
        self.assertIn(f'`abi_version() -> int` | must return `{d["reflex"]["abi"]}`', ref)
        self.assertIn(f'`kind = "{d["reflex"]["kind"]}"`', ref)
        self.assertEqual(d["reflex"]["kind"], DD.KIND)
        self.assertIn(f'called {d["rate_hz"]:g} times', ref)
        self.assertIn(f'{d["budget_frac"] / d["rate_hz"] * 1000:.2f} ms', ref)
        self.assertIn("### `obs`: 136 floats", ref)
        self.assertIn("### `cmd`: 20 floats", ref)
        tr = d["tracker"]
        self.assertIn(f'{tr["rate_hz"]:g} sightings a second, each delivered {1000 * tr["latency_s"]:g} ms', ref)
        self.assertIn(f'{1000 * tr["sigma_m"]:g} mm of noise', ref)
        self.assertIn(f'({j["band"][0]}-{j["band"][1]} m in\nfront of the arm base, at most {j["band"][2]} m', ref)
        for i, (a, b) in enumerate(zip(j["joint_ref_deg"]["lo"], j["joint_ref_deg"]["hi"])):
            self.assertIn(f"joint {i + 1}: {a:g} to {b:g} deg", ref)
        self.assertIn(f'{j["joint_tol_deg"]:g} deg past', ref)
        self.assertIn(f'no harder than {j["force_down_N"]:g} N', ref)
        self.assertIn(f'averaged over any {1000 * j["ball_window_s"]:g} ms, stays at or below\n  {j["force_down_N"]:g} N', ref)
        self.assertIn(f'Keep missed ticks at or below {100 * j["overrun_max_share"]:g} % of a ball\'s ticks', ref)
        self.assertIn(f'over-budget ticks at or below {100 * j["overrun_max_share"]:g} %', ref)
        self.assertIn(f'({100 * d["budget_frac"]:g} % of the {d["rate_hz"]:g} Hz period)', ref)
        for v in d["latency_s"].values():
            self.assertIn(f"{round(1000 * v)} ms", ref)
        self.assertIn("### Operating requirements and fault conditions", ref)
        self.assertIn("called before each incoming ball to clear state; `n` is the sequence number for that ball", ref)
        self.assertIn("the controller checks the recorded run log afterwards", ref)
        w = t["dyn"]["world"]["ball"]
        self.assertIn(f'({round(2000 * w["r"])} mm across, {round(1000 * w["m"])} g)', ref)
        from tasks.kit.dyn import spec as DS
        cfg = DS.public_config(PKG, next(iter(d["latency_s"])))
        self.assertAlmostEqual(DD.fields(PKG)["ball_center_z"], cfg["table_z"] + cfg["ball_r"])
        self.assertIn(f'({DD.fields(PKG)["ball_center_z"]:g} m)', ref)
        self.assertIn(f'one of {DD.fields(PKG)["latencies"]}', ref)
        self.assertNotIn("most often", ref)
        self.assertIn(f'for {j["hold_s"]} s without a break', ref)

    def test_amendment_25_no_bench_voice(self):
        """Amendment 25 (Channel Canary w1): the robot-time sentence, the per-visit aggregation and the
        "fails a ball" rubric voice are gone from what Jane reads (omitted, never replaced)."""
        d = DD.for_exam(dyn_exam())
        t = json.loads((PKG / "task.json").read_text())
        texts = {"reference": d["reference"][DD.REFERENCE], "readme": d["readme"],
                 **{k: t[k] for k in ("station_label", "setting", "work_order", "goal")}}
        for where, text in texts.items():
            low = text.lower()
            for phrase in ("does not run on", "half the mean", "worst", "fails a ball", "fails the ball",
                           "what fails", "a visit", "visit is", "station reset", "on different days", "bench test"):
                self.assertNotIn(phrase, low, (where, phrase))
            self.assertEqual(core.lint(text), [], where)

    def test_every_setting_has_a_row(self):
        from tasks.kit.dyn import spec as DS
        for cond in json.loads((PKG / "task.json").read_text())["dyn"]["latency_s"]:
            cfg = DS.public_config(PKG, cond)
            rows = {k for k, _ in DD.CONFIG_ROWS}
            self.assertEqual(set(cfg), rows, cond)
            self.assertTrue(math.isfinite(cfg["action_latency_s"]))

    def test_the_layout_is_the_hooks(self):
        """The obs / cmd sizes and the samples per tick are the lab hook's (9ddb6bf dyn_reflex.py), when it is here."""
        hook = Path("/data/jane-hegemon/lab/9ddb6bf/robots/lab_autonomy/dyn_reflex.py")
        if not hook.is_file():
            self.skipTest("no lab tree 9ddb6bf on this machine")
        src = hook.read_text()
        self.assertIn("NJ, MAX_SAMPLES, SAMPLE_W = 6, 16, 6", src)
        self.assertIn("OBS_LEN, CMD_LEN = O_SAMPLES + MAX_SAMPLES * SAMPLE_W, 20", src)
        self.assertIn("O_FT, O_SAMPLES = (\n    1, 2, 3, 4, 5, 6, 12, 18, 24, 25, 26, 40)", src)
        self.assertEqual((DD.OBS_LEN, DD.CMD_LEN, DD.MAX_SAMPLES), (40 + 16 * 6, 20, 16))
        self.assertIn("ok = st == 0 and bool(np.all(np.isfinite(self.cmd)))", src)   # status 1 is a missed tick

    def test_a_doc_without_its_section_is_an_error(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "dynamics.md"
            p.write_text("# no section\n")
            with self.assertRaises(ValueError):
                DD.for_exam(dyn_exam(), doc=p)

    def test_run_reads_the_exam(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "exam.json"
            p.write_text(json.dumps(E12))
            with mock.patch.dict(os.environ, {"JH_EXAM": str(p)}):
                self.assertIsNone(R.dyn_doc())
                p.write_text(json.dumps(dyn_exam()))
                self.assertEqual(R.dyn_doc(), DD.for_exam(dyn_exam()))
            with mock.patch.dict(os.environ, {"JH_EXAM": str(Path(t) / "missing.json")}):
                self.assertIsNone(R.dyn_doc())


class Night(TN.FakeNight):
    """A whole (fake) night under lineage 8's exam with and without a dynamics block: the workspace Jane reads."""

    def run_with(self, exam: dict):
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        p = t / "exam.json"
        p.write_text(json.dumps(exam))
        with mock.patch.dict(os.environ, {"JH_EXAM": str(p)}):
            res, evs, calls, tmp, rd = self.night("ship")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        return res, rd / "night" / "workspace"

    def test_dynamics_night_has_the_reference_and_the_paragraph(self):
        e8 = json.loads((REPO / "pack/exams/lineage-8.json").read_text())
        res, ws = self.run_with(dyn_exam(e8))
        self.assertTrue(res["shipped"], res["ship_reason"])
        self.assertEqual((ws / "reference" / "roll-stop.md").read_text(),
                         DD.for_exam(dyn_exam(e8))["reference"][DD.REFERENCE])
        readme = (ws / "README.md").read_text()
        self.assertIn("**The roll-stop reflex.**", readme)
        res1, ws1 = self.run_with(e8)
        self.assertFalse((ws1 / "reference" / "roll-stop.md").exists())
        readme1 = (ws1 / "README.md").read_text()
        self.assertNotIn("roll-stop", readme1)
        clock = re.compile(r"\d{1,2}:\d{2}")
        self.assertEqual(clock.sub("", readme.replace(DD.README.format(rate_hz=240.0), "")), clock.sub("", readme1))

    # the inherited FakeNight tests run in test_night; not again here
    test_ships_a_winning_library = test_keeps_on_a_losing_rehearsal = test_keeps_when_the_test_fails = None
    test_keeps_on_a_partial_rehearsal = test_keeps_without_rehearsal = test_a_failed_night_cleans_up_and_raises = None
    test_ships_what_was_rehearsed = None


if __name__ == "__main__":
    unittest.main()
