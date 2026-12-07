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
STATION2 = "reference/roll-stop-second-ball-catch-station.md"
# R2-FA3-7-A1 a/c: words the rendered texts no longer carry (Gate 4 canary W1 root-cause note)
BANNED = ("practice", "run score", "+0.10", "regimes", "rehearsal rig", "not rehearsed")


def dyn_exam(base: dict | None = None) -> dict:
    return {**(base or E12), "dynamics": {"tasks": {"T1350": {"conditions": ["nominal", "v:lat0", "v:lat20"],
                                                               "profiles": ["reg"], "category": "roll-stop",
                                                               "task_type": "trap"}}}}


def train_exam(tid: str = "T1450", base: dict | None = None, **extra) -> dict:
    e = dyn_exam(base)
    e["dynamics"]["train"] = {"tasks": {tid: {}}, "reps": 2, "base": 941000, **extra}
    return e


def generic_render(tasks_root: Path) -> dict:
    shutil.copytree(PKG, tasks_root / "T1350")
    shutil.copytree(REPO / "tasks/T1450", tasks_root / "T1450")
    exam_task = tasks_root / "T1350/task.json"
    exam_data = json.loads(exam_task.read_text())
    exam_data["station_label"] = None
    exam_task.write_text(json.dumps(exam_data))
    return DD.for_exam(train_exam(), tasks_root=tasks_root)


def all_modes() -> dict:
    """{mode: for_exam(...)} for no-train, distinct (L14), same-station (option A) and generic."""
    out = {"no-train": DD.for_exam(dyn_exam()), "distinct": DD.for_exam(train_exam()),
           "same": DD.for_exam(train_exam("T1350", fallback_step_3_option_a=True))}
    with tempfile.TemporaryDirectory() as tmp:
        out["generic"] = generic_render(Path(tmp))
    return out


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
        self.assertNotIn("practice", distinct["readme"].lower())
        self.assertNotIn("practice", distinct_ref.lower())
        self.assertIn("second ball-catch station", distinct["readme"])
        self.assertIn("second ball-catch station", distinct_ref)
        self.assertNotIn("ball speed range", distinct["readme"])
        self.assertNotIn("ball speed range", distinct_ref)
        self.assertIn("Each station uses its own ball and settings, given in each work order's `config_json`",
                      " ".join(distinct["readme"].split()))
        self.assertIn("6 roll-stop work orders at the second ball-catch station", " ".join(distinct["readme"].split()))
        self.assertNotIn("tables in this reference describe the ball-catch station", " ".join(distinct_ref.split()))
        self.assertEqual(sorted(distinct["reference"]), sorted([DD.REFERENCE, STATION2]))
        for rel in distinct["reference"]:
            self.assertIn(f"`{rel}`", distinct["readme"])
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

    def test_each_station_sheet_is_its_own_station(self):
        """R2-FA3-7-A1 b (+ council-fable condition 1): one reference per station, each from its own package through
        fields() / public_config; the second station's sheet names its own ball, never the exam station's."""
        d = DD.for_exam(train_exam())
        t1450 = REPO / "tasks/T1450"
        for rel, td, other_rel, other in ((DD.REFERENCE, PKG, STATION2, "second ball-catch station"),
                                          (STATION2, t1450, DD.REFERENCE, "ball-catch station")):
            ref = d["reference"][rel]
            note = DD.PRACTICE_NOTE_DISTINCT.format(station=other, sheet=other_rel)
            self.assertEqual(ref, DD.render(td, practice_note=note), rel)
            t = json.loads((td / "task.json").read_text())
            f, j = DD.fields(td), t["dyn"]["judge"]
            self.assertIn(f"At the {DD.station_name(t)} a small {DD.ball_material(t)}ball "
                          f"({f['ball_mm']} mm across, {f['ball_g']} g)", ref)
            self.assertIn(f"The settings tables below describe the {DD.station_name(t)}.", ref)
            self.assertIn(f'({j["band"][0]}-{j["band"][1]} m in\nfront of the arm base, at most {j["band"][2]} m', ref)
            self.assertIn(f"at {f['pace_lo']}-{f['pace_hi']} m/s", ref)
            self.assertIn(f"within {f['limit_s']} s of being set rolling", ref)
            self.assertNotIn("stone_ball", ref)
        s2 = d["reference"][STATION2]
        self.assertIn("a small ceramic ball (30 mm across, 32 g)", s2)
        self.assertIn("(0.26-0.48 m in\nfront of the arm base, at most 0.23 m", s2)
        self.assertIn("at 0.24-0.52 m/s", s2)
        self.assertNotIn("stone", s2.lower())
        self.assertNotIn("28 mm", s2)
        ex = d["reference"][DD.REFERENCE]
        self.assertIn("a small stone ball (28 mm across, 26 g)", ex)
        self.assertNotIn("ceramic", ex.lower())
        self.assertNotIn("30 mm", ex)

    def test_sheet_names_carry_no_task_id(self):
        """Council-fable condition 2: the exam station's sheet stays reference/roll-stop.md; no file name names a task."""
        for mode, d in all_modes().items():
            self.assertIn(DD.REFERENCE, d["reference"], mode)
            self.assertEqual(DD.REFERENCE, "reference/roll-stop.md")
            for rel in d["reference"]:
                self.assertRegex(rel, r"^reference/roll-stop(-[a-z0-9]+(-[a-z0-9]+)*)?\.md$", mode)
                self.assertIsNone(re.search(r"t\d{3,4}", rel.lower()), (mode, rel))
        self.assertEqual(DD.sheet_name("T1450", set()), "reference/roll-stop-station-2.md")
        self.assertEqual(DD.sheet_name("second ball-catch station", {STATION2}), "reference/roll-stop-station-2.md")

    def test_no_test_or_rig_words_in_any_rendered_text(self):
        """R2-FA3-7-A1 a/c: no practice naming, scoring parenthetical, latency regimes or rig wording in any mode."""
        for mode, d in all_modes().items():
            for where, text in {"readme": d["readme"], **d["reference"]}.items():
                low = text.lower()
                for word in BANNED:
                    self.assertNotIn(word, low, (mode, where, word))
                for word in ("practice station", "practice order", "practice table", "-0.10", "a win", "a loss",
                             "ball type, ball speed range", "action-latency"):
                    self.assertNotIn(word, low, (mode, where, word))

    def test_every_station_reference_has_the_registration_facts(self):
        for mode, d in all_modes().items():
            for rel, ref in d["reference"].items():
                plain = " ".join(ref.split())
                for fact in ("lib/rust/jl-skills/src/dyn_reflex.rs", "make_reflex", "jl_core::DynReflex",
                             "read-only Python shim (`lib/rust/jl-py`)", "**Do not edit `jl-py`**",
                             "stays read-only and the lab keeps it unchanged.",
                             "(built from your `lib/rust/` sources)", "### What the compiled module exports"):
                    self.assertIn(fact, plain, (mode, rel, fact))

    def test_veil_clean_in_every_mode(self):
        for mode, d in all_modes().items():
            for where, text in {"readme": d["readme"], **d["reference"]}.items():
                self.assertEqual(core.lint(text), [], (mode, where))
                self.assertIsNone(re.search(r"\bT\d{3,4}\b", text), (mode, where))
                self.assertNotIn("{", text.replace("{lo: [six], hi: [six]}", ""), (mode, where))
                self.assertNotIn("<!--", text, (mode, where))
                self.assertNotIn("\n\n\n\n", text if mode in ("distinct", "same") else "", (mode, where))

    def test_no_train_night_text_is_rev_3_2_apart_from_c(self):
        """No-train: the README byte-identical to rev 3.2 (main b4ad84fa); the reference differs only by the two
        R2-FA3-7-A1 c phrases. Same-station and generic keep one reference."""
        import hashlib   # noqa: PLC0415
        d = DD.for_exam(dyn_exam())
        sha = lambda x: hashlib.sha256(x.encode()).hexdigest()   # noqa: E731
        self.assertEqual(sha(d["readme"]), "9de9efee4249b053cfdde13b7ef53593ac5b0746f3c78b257cc7273e02498b35")
        old = (d["reference"][DD.REFERENCE]
               .replace("stays read-only and the lab keeps it unchanged.",
                        "stays read-only and a library that changes it is not rehearsed.")
               .replace("(built from your `lib/rust/` sources)", "(built by the rehearsal rig from your `lib/rust/` sources)"))
        self.assertEqual(sha(old), "f327b374d8704a87c11639bc330687766978df86bc19aaa2bab53ef3359fcbaa")
        modes = all_modes()
        for mode in ("no-train", "same", "generic"):
            self.assertEqual(sorted(modes[mode]["reference"]), [DD.REFERENCE], mode)
        self.assertEqual(len(modes["distinct"]["reference"]), 2)

    def test_material_word_from_the_package_or_dropped(self):
        """The ball's material comes from the package's public objects entry, matched to its own ball; else it is
        dropped (never the internal collider name, never another station's word)."""
        t = json.loads((REPO / "tasks/T1450/task.json").read_text())
        self.assertEqual(t["dyn"]["world"]["ball"]["name"], "stone_ball")   # the shared internal collider tag
        self.assertEqual(DD.ball_material(t), "ceramic ")
        self.assertEqual(DD.station_name(t), "second ball-catch station")
        self.assertEqual(DD.ball_material(json.loads((PKG / "task.json").read_text())), "stone ")
        for objects in ([], ["ceramic ball (28 mm, 32 g)"], ["a ceramic ball"]):
            self.assertEqual(DD.ball_material({**t, "objects": objects}), "", objects)
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp) / "T1450"
            shutil.copytree(REPO / "tasks/T1450", td)
            data = json.loads((td / "task.json").read_text())
            data["objects"] = ["ball (30 mm, 32 g)"]
            data["station_label"] = None
            (td / "task.json").write_text(json.dumps(data))
            ref = DD.render(td)
        self.assertIn("At the ball-catch station a small ball (30 mm across, 32 g)", ref)
        self.assertNotIn("stone", ref.lower())

    def test_t1450_station_text(self):
        """R2-FA3-7-A1 a2: only station_label / setting / work_order changed; `title` is kept (it never reaches Jane:
        dynamics packages are not registered as kit tasks, tasks/kit/register.py)."""
        t = json.loads((REPO / "tasks/T1450/task.json").read_text())
        for k in ("station_label", "setting", "work_order"):
            self.assertNotIn("practice", t[k].lower(), k)
            self.assertIn("second ball-catch station", t[k].lower(), k)
            self.assertEqual(core.lint(t[k]), [], k)
        self.assertEqual(t["title"], "Stop a rolling ceramic ball on the practice table")
        for k in ("objects", "goal"):
            self.assertNotIn("practice", json.dumps(t[k]).lower(), k)

    def test_shift_digest_names_roll_stop_work_orders(self):
        """veil/logs.digest (shiftlogs/digest.md): the roll-stop heading is "work orders" (council-fable condition 3:
        "practice order" counts 0 in a rehearsal night's workspace)."""
        import datetime as dt   # noqa: PLC0415
        from veil import logs as VL   # noqa: PLC0415
        orders = [{"name": "WO-1234", "outcome": "passed", "kind": "dynamics", "action_latency_ms": 10, "run_score": 0.5}]
        text = VL.digest(orders, [], dt.date(2026, 12, 7))
        self.assertIn("## Roll-stop work orders", text)
        self.assertNotIn("practice", text.lower())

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


PHRASES = ("practice station", "practice order", "practice table")


def phrase_counts(root: Path) -> dict:
    """Council-fable condition 3: counts of the three phrases over every readable text file under root."""
    out = dict.fromkeys(PHRASES, 0)
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            try:
                low = p.read_text().lower()
            except (UnicodeDecodeError, OSError):
                continue
            for ph in PHRASES:
                out[ph] += low.count(ph)
    return out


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
        self.assertEqual(clock.sub("", readme.replace(DD.README.format(rate_hz=240.0, station="ball-catch station"), "")), clock.sub("", readme1))

    def test_distinct_station_night_has_one_reference_per_station(self):
        """R2-FA3-7-A1 b: a night with roll-stop practice at a second station writes both sheets into the workspace
        through night/run.py's VeilWriter; and (council-fable condition 3) no workspace text says "practice station",
        "practice order" or "practice table"."""
        e8 = json.loads((REPO / "pack/exams/lineage-8.json").read_text())
        exam = train_exam(base=e8)
        res, ws = self.run_with(exam)
        self.assertTrue(res["shipped"], res["ship_reason"])
        d = DD.for_exam(exam)
        self.assertEqual(sorted(d["reference"]), sorted([DD.REFERENCE, STATION2]))
        for rel, text in d["reference"].items():
            self.assertEqual((ws / rel).read_text(), text, rel)
        self.assertIn(d["readme"], (ws / "README.md").read_text())
        counts = phrase_counts(ws)
        self.assertEqual(counts, {"practice station": 0, "practice order": 0, "practice table": 0})

    # the inherited FakeNight tests run in test_night; not again here
    test_ships_a_winning_library = test_keeps_on_a_losing_rehearsal = test_keeps_when_the_test_fails = None
    test_keeps_on_a_partial_rehearsal = test_keeps_without_rehearsal = test_a_failed_night_cleans_up_and_raises = None
    test_ships_what_was_rehearsed = None


if __name__ == "__main__":
    unittest.main()
