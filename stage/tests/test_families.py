"""D99 (Era 2): stage/families.py, the family of a scenario or a token, per-family scoring, the Era-1 line, the
direct-known tasks, the known cap's rotation and the family-stratified Vault draw. Synthetic exams only; no network.
Lineage 8's exam (Era 1) must get nothing Era 2 from any of it."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from stage import families as FAM
from stage import firsttime as FT

REPO = Path(__file__).resolve().parents[2]
L8 = json.loads((REPO / "pack" / "exams" / "lineage-8.json").read_text())


def spec(family: int | None = None, **kw) -> dict:
    s = {"conditions": ["nominal", "v:jam"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac"}}
    if family is not None:
        s["family"] = family
    return {**s, **kw}


def era2_exam(**kw) -> dict:
    e = {"task": "P4a", "conditions": ["nominal", "v1:pose_far"], "profiles": ["reg", "hard"], "reps": 4,
         "era": 2, "families": [0, 1, 3], "era2_step": {"n": 1, "end_after_gen": 1},
         "era2": {"known_cap": 3, "ft_split": {"dev": 2, "heldout": 1}},
         "graduated": {"tasks": {
             "T501": spec(0, from_lineage=7, offsets={"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}),
             "T901": spec(1, origin="era2-direct", authored_for=9, offsets={"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}),
             "T902": spec(3, origin="era2-direct", authored_for=9, offsets={"dev": [0, 5], "guard": [0, 3], "train": [0, 1]})}},
         "first_time": {"tasks": {"T911": spec(1), "T912": spec(1), "T913": spec(3), "T914": spec(0)},
                        "dev": ["T911", "T913", "T914"], "reps": 2, "heldout_reps": 2}}
    e.update(kw)
    return e


def run(s: str, score: float, part: str, rep: int = 0, valid: bool = True) -> dict:
    return {"scenarioId": s, "rep": rep, "score": score, "valid": valid, "part": part}


class Era1Untouched(unittest.TestCase):
    def test_lineage8_is_not_era2(self):
        self.assertFalse(FAM.era2(L8))
        self.assertEqual(FAM.families(L8), [])
        self.assertIsNone(FAM.summary([run("P4a/nominal/reg", 1.0, "known")], L8))
        self.assertIsNone(FAM.step(L8))
        self.assertIsNone(FAM.strata_of(L8, {"T506": {}}))
        self.assertEqual(FAM.check_exam(L8), [])


class FamilyOf(unittest.TestCase):
    def test_scenarios_tokens_and_task_json(self):
        e = era2_exam()
        self.assertEqual(FAM.family_of("P4a/nominal/reg", e), 0)
        self.assertEqual(FAM.family_of("T901/nominal/reg", e), 1)
        self.assertEqual(FAM.family_of("T913/v:jam/hard", e), 3)
        tok = "F9-0123abcd"
        self.assertIsNone(FAM.family_of(tok, e))                 # sealed: no family before the release
        self.assertEqual(FAM.family_of(tok, e, {tok: 7}), 7)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "T777").mkdir()
            (Path(d) / "T777" / "task.json").write_text(json.dumps({"id": "T777", "family": 8}))
            (Path(d) / "T778").mkdir()
            (Path(d) / "T778" / "task.json").write_text(json.dumps({"id": "T778"}))
            self.assertEqual(FAM.family_of("T777/nominal/reg", e, tasks_dir=Path(d)), 8)
            self.assertEqual(FAM.family_of("T778/nominal/reg", e, tasks_dir=Path(d)), 0)   # absent = pick-and-place
        with self.assertRaises(FAM.Era2Error):
            FAM.task_family({"family": 10})
        with self.assertRaises(FAM.Era2Error):
            FAM.task_family({"family": True})

    def test_released_families_only_after_the_release(self):
        with tempfile.TemporaryDirectory() as d:
            r = Path(d)
            (r / "heldout" / "tasks" / "T950").mkdir(parents=True)
            (r / "heldout" / "tasks" / "T950" / "task.json").write_text(json.dumps({"id": "T950", "family": 7}))
            (r / "heldout" / "ft-cells.json").write_text(json.dumps({"F9-aaaaaaaa": {"scenario": "T950/nominal/reg", "seeds": [970001]}}))
            self.assertEqual(FAM.released_families(r), {})       # no vault-ft-release.json: still sealed
            (r / "vault-ft-release.json").write_text("{}")
            self.assertEqual(FAM.released_families(r), {"F9-aaaaaaaa": 7})


class Scoring(unittest.TestCase):
    def test_per_family_headline_and_era1_line(self):
        e = era2_exam()
        rows = [run("P4a/nominal/reg", 1.0, "known"), run("P4a/nominal/reg", 0.0, "known", 1),
                run("T501/nominal/reg", 1.0, "known"), run("T901/nominal/reg", 0.0, "known"),
                run("T911/nominal/reg", 0.0, "first_time"), run("T913/v:jam/hard", 1.0, "first_time"),
                run("T914/nominal/hard", 1.0, "first_time"), run("F9-0123abcd", 1.0, "first_time"),
                run("T902/nominal/reg", 1.0, "known", valid=False)]
        s = FAM.summary(rows, e)
        fam = s["families"]
        self.assertEqual(sorted(fam), ["0", "1", "3"])
        self.assertEqual(fam["0"]["K"], 0.75)        # P4a 0.5, T501 1.0
        self.assertEqual(fam["0"]["F"], 1.0)
        self.assertEqual(fam["0"]["O"], 0.875)
        self.assertEqual(fam["1"], {"name": "insertion and assembly", "K": 0.0, "F": 0.0, "O": 0.0, "k_scenarios": 1, "f_scenarios": 1})
        self.assertIsNone(fam["3"]["K"])              # the only known run is invalid
        self.assertEqual(fam["3"]["F"], 1.0)
        # the headline is the promotion statistic (all scenarios, the sealed token included)
        self.assertEqual(s["headline"]["K"], round((0.5 + 1.0 + 0.0) / 3, 4))
        self.assertEqual(s["headline"]["F"], round((0 + 1 + 1 + 1) / 4, 4))
        self.assertEqual(s["era1"], {"K": 0.75, "scenarios": 2, "of": 4 + 4})
        line = FAM.line(s, "gen 1 g1-x-dev: ")
        self.assertIn("Era 2 O", line)
        self.assertIn("pick-place O 0.875", line)
        self.assertNotIn("T9", line)                   # no task id
        self.assertNotIn("F9-", line)

    def test_untagged_graduated_rows_are_known(self):
        e = era2_exam()
        s = FAM.summary([{"scenarioId": "T501/nominal/reg", "rep": 0, "score": 1.0, "valid": True}], e)
        self.assertEqual(s["families"]["0"]["K"], 1.0)

    def test_era1_line_on_lineage8_rows_is_the_same_statistic(self):
        sc = ["P4a/nominal/reg", "T302/nominal/reg"]
        rows = [run("P4a/nominal/reg", 1.0, "known"), run("T302/nominal/reg", 0.0, "known"), run("T303/nominal/reg", 1.0, "known")]
        self.assertEqual(FAM.era1_line(rows, sc), {"K": 0.5, "scenarios": 2, "of": 2})


class DirectKnown(unittest.TestCase):
    def test_check_exam_accepts_direct_and_caps(self):
        e = era2_exam()
        self.assertEqual(FAM.check_exam(e), [])
        bad = era2_exam()
        bad["graduated"]["tasks"]["T903"] = spec(1, origin="era2-direct", offsets={"dev": [14, 17], "guard": [0, 3], "train": [0, 1]})
        p = FAM.check_exam(bad)
        self.assertTrue(any("+16..+19" in x for x in p), p)
        over = era2_exam()
        over["graduated"]["tasks"]["T502"] = spec(0, from_lineage=8, offsets={"dev": [0, 5], "guard": [0, 3], "train": [0, 1]})
        over["graduated"]["tasks"]["T503"] = spec(0, from_lineage=8, offsets={"dev": [0, 5], "guard": [0, 3], "train": [0, 1]})
        self.assertTrue(any("> the cap 3" in x for x in FAM.check_exam(over)))   # P4a + 3 graduated pick-and-place
        e1 = json.loads(json.dumps(L8))
        e1["graduated"]["tasks"]["T999"] = spec(1, origin="era2-direct")
        self.assertTrue(FAM.check_exam(e1))

    def test_graduated_machinery_takes_a_direct_task(self):
        e = era2_exam()
        self.assertIn("T901", FT.graduated_tids(e))
        cells = FT.graduated_cells(e, "train", [s for s in FT.graduated_scenarios(e) if s.startswith("T901/")], lambda _s: 2)
        self.assertEqual(len(cells), 4 * 2)
        self.assertTrue(all(940100 <= c["seed"] <= 940999 and not FT.is_validation_offset(c["seed"]) for c in cells))
        dev = FT.graduated_cells(e, "dev", [s for s in FT.graduated_scenarios(e) if s.startswith("T901/")], lambda _s: 6)
        self.assertEqual(sorted({c["seed"] % 20 for c in dev}), [0, 1, 2, 3, 4, 5])
        runs = FT.tag_parts({**e, "first_time": {**e["first_time"], "plan": {}}}, [{"scenarioId": "T901/nominal/reg"}])
        self.assertEqual(runs[0]["part"], "known")


class Rotation(unittest.TestCase):
    def test_newest_in_oldest_out_with_pins_and_the_base_task(self):
        tasks = {"T301": spec(0, from_lineage=3), "T401": spec(0, from_lineage=4), "T501": spec(0, from_lineage=5),
                 "T801": spec(0, from_lineage=8), "T901": spec(1, origin="era2-direct", authored_for=9),
                 "T902": spec(1, origin="era2-direct", authored_for=9)}
        kept, out = FAM.rotate(tasks, cap=3, base_family=0)
        self.assertEqual(sorted(kept), ["T501", "T801", "T901", "T902"])     # family 0: P4a + 2 newest
        self.assertEqual(out, {"T301": 0, "T401": 0})
        kept, out = FAM.rotate(tasks, cap=3, pinned=["T301"], base_family=0)
        self.assertEqual(sorted(k for k in kept if tasks[k]["family"] == 0), ["T301", "T801"])
        kept, out = FAM.rotate(tasks, cap=3, newest=["T401"], base_family=None)
        self.assertEqual(sorted(k for k in kept if tasks[k]["family"] == 0), ["T401", "T501", "T801"])


class RoundReport(unittest.TestCase):
    def test_era2_report_line_and_event_fields(self):
        from unittest import mock
        from stage import round as R
        rows = [run("P4a/nominal/reg", 1.0, "known"), run("T911/nominal/reg", 0.0, "first_time")]
        with tempfile.TemporaryDirectory() as d:
            r = Path(d)
            with mock.patch.object(R, "EXAM", L8):
                self.assertIsNone(R.era2_report(r, "g1-x", "dev", "g1-x-dev", rows))
            self.assertFalse((r / "lineage.log").exists())          # Era 1: nothing written
            with mock.patch.object(R, "EXAM", era2_exam()):
                ex = R.era2_report(r, "g1-x", "dev", "g1-x-dev", rows)
                R.ft_event(r, "g1-x", "dev", "g1-x-dev", rows, ex)
            log = (r / "lineage.log").read_text()
            self.assertIn("g1-x-dev (dev, g1-x): Era 2 O 0.500 (K 1.000, F 0.000)", log)
            ev = json.loads((r / "events.jsonl").read_text().splitlines()[-1])
            self.assertEqual(ev["event"], "first-time")
            self.assertEqual(ev["era"], 2)
            self.assertEqual(ev["families"]["1"]["F"], 0.0)
            self.assertEqual(ev["era2"], {"O": 0.5, "K": 1.0, "F": 0.0})
            self.assertNotIn("T911", json.dumps(ev))


class RefArm(unittest.TestCase):
    def test_f_ref_per_family_only_in_era2(self):
        from stage import refarm as RA
        rows = [{"scenario": "T911/nominal/reg", "rep": 0, "valid": True, "success": False},
                {"scenario": "T913/nominal/reg", "rep": 0, "valid": True, "success": True},
                {"scenario": "T913/nominal/reg", "rep": 1, "valid": False, "success": False},
                {"scenario": "T914/nominal/hard", "rep": 0, "valid": True, "success": True}]
        runs = RA.runscores(rows)
        pf = RA.per_family(runs, era2_exam())
        self.assertEqual(pf["1"], {"name": "insertion and assembly", "f_ref": 0.0, "scenarios": 1, "cells": 1, "valid": 1})
        self.assertEqual(pf["3"]["f_ref"], 1.0)
        self.assertEqual(pf["0"]["f_ref"], 1.0)
        self.assertEqual(RA.per_family(runs, L8), {})
        res = RA.summarize(9, {**era2_exam(), "lab_commit": "x"}, rows, {"id": "ref"})
        self.assertIn("per_family", res)
        self.assertNotIn("per_family", RA.summarize(8, L8, [{"scenario": "T506/nominal/reg", "rep": 0, "valid": True,
                                                            "success": True}], {"id": "ref"}))


class StratifiedDraw(unittest.TestCase):
    def test_every_family_holds_out_one(self):
        strata = {"T911": 1, "T912": 1, "T913": 1, "T921": 3, "T922": 3, "T923": 3, "T931": 0, "T932": 0, "T933": 0}
        for seed in range(50):
            held = FAM.strata_draw(strata, 1, seed)
            self.assertEqual(sorted(strata[t] for t in held), [0, 1, 3])
            self.assertEqual(held, FAM.strata_draw(strata, 1, seed))   # checkable from the seed
        held = FAM.strata_draw(strata, 1, 7, forced=["T912"])
        self.assertIn("T912", held)
        self.assertEqual(sorted(strata[t] for t in held), [0, 1, 3])
        self.assertEqual(FAM.strata_draw({"T1": 5}, 1, 3), ["T1"])          # a family of one: held out

    def test_strata_of(self):
        self.assertEqual(FAM.strata_of(era2_exam(), {"T911": spec(1), "T914": spec()}), {"T911": 1, "T914": 0})


if __name__ == "__main__":
    unittest.main()
