"""Exam key night.cap_min (lineage 13+, Amendment 13; jh-l13-nightkey): the night's wall cap for every arm in place of
the candidate recipe's night_max_min. L13 sets 150 with night.resume_once.min_left_min 60.

(a) default path: every frozen exam (pack/exams/lineage-*.json) has no cap_min, night_rule's output carries none, and
    the cap is the recipe's night_max_min (the seed harness's 120), clamped 5-240, exactly as before; a whole fake night
    without the key records the recipe's cap and shows Jane the recipe unchanged;
(b) the key honoured: a fake night with recipe 20 and exam cap_min 150 runs to a 150-min deadline, its README says 150
    minutes and Jane's settings list night_max_min 150;
(c) the resume minimum read against the key's cap: min_left_min 60 resumes an early night under cap 150 (it could not
    under the recipe's 20), and the pure rule refuses at 59 min left and fires at 61;
plus the key's validation. No fleet, network or model.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from night import resume as RS
from night.run import RECIPE_DEFAULTS, check_cap_key, night_cap_min, night_rule
from night.tests import test_resume_once as TR

REPO = Path(__file__).resolve().parents[2]
SEED_RECIPE = json.loads((REPO / "jane" / "skills" / "crystallizer" / "recipe.json").read_text())
L13_KEY = {"cap_min": 150, "resume_once": {"min_last_wins": 8, "min_left_min": 60}}


def pre_l13_exams() -> dict[str, dict]:
    out = {}
    for p in sorted((REPO / "pack" / "exams").glob("lineage-*.json")):
        stem = p.stem.removeprefix("lineage-")
        if stem.isdigit() and int(stem) >= 13:
            continue
        out[p.name] = json.loads(p.read_text())
    return out


class DefaultPath(unittest.TestCase):
    def test_no_frozen_exam_carries_the_key(self):
        for name, e in pre_l13_exams().items():
            n = e.get("night")
            self.assertNotIn("cap_min", n or {}, name)
            if n:
                self.assertNotIn("cap_min", night_rule(n), name)

    def test_cap_is_the_recipes_without_the_key(self):
        self.assertEqual(SEED_RECIPE["night_max_min"], 120)
        self.assertEqual(RECIPE_DEFAULTS["night_max_min"], 120)
        for name, e in pre_l13_exams().items():
            n = e.get("night")
            for rule in (n, night_rule(n) if n else None):
                self.assertEqual(night_cap_min(SEED_RECIPE, rule), 120, name)
                self.assertEqual(night_cap_min({"night_max_min": 90}, rule), 90, name)
        self.assertEqual(night_cap_min({}), 120)                       # the recipe default
        self.assertEqual(night_cap_min({"night_max_min": 300}), 240)   # the old clamp, unchanged
        self.assertEqual(night_cap_min({"night_max_min": 2}), 5)
        self.assertEqual(night_cap_min({"night_max_min": 45.7}), 45)

    def test_whole_night_without_the_key(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-capkey-"))
        try:
            got = TR.night(tmp, [{"wins": 12}], dict(TR.RULE), max_reh=1, cap_min=TR.CAP_MIN)
            hc = got["nj"]["hard_cap"]
            self.assertEqual(hc["cap_min"], TR.CAP_MIN)
            self.assertNotIn("cap_min", got["res"]["rule"])
            nd = Path(got["res"]["night_dir"])
            sp = (nd / "prompt" / "system-prompt.md").read_text()
            self.assertIn(f"- night_max_min: {TR.CAP_MIN}\n", sp)
            started = [e for e in got["events"] if e["event"] == "dream-started"][0]
            self.assertEqual(started["night_max_min"], TR.CAP_MIN)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class KeyHonoured(unittest.TestCase):
    def test_rule_carries_it(self):
        out = night_rule({**TR.RULE, **L13_KEY})
        self.assertEqual((out["cap_min"], out["resume_once"]["min_left_min"]), (150, 60))
        for raw in ({**TR.RULE, **L13_KEY}, out):
            self.assertEqual(night_cap_min(SEED_RECIPE, raw), 150)
            self.assertEqual(night_cap_min({"night_max_min": 30}, raw), 150)   # the exam's cap wins over any recipe

    def test_validation(self):
        for v in (0, 4, 241, "150", 150.0, 150.5, True, None, [150]):
            with self.assertRaises(ValueError, msg=repr(v)):
                night_rule({**TR.RULE, "cap_min": v})
        self.assertEqual(check_cap_key(5), 5)
        self.assertEqual(check_cap_key(240), 240)
        with self.assertRaisesRegex(ValueError, "want < night.cap_min 150"):   # a resume that could never fire
            night_rule({**TR.RULE, "cap_min": 150, "resume_once": {"min_last_wins": 8, "min_left_min": 150}})
        night_rule({**TR.RULE, "cap_min": 150, "resume_once": {"min_last_wins": 8, "min_left_min": 149}})

    def test_whole_night_cap_150(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-capkey-"))
        try:
            got = TR.night(tmp, [{"wins": 12}], {**TR.RULE, "cap_min": 150}, max_reh=1, cap_min=TR.CAP_MIN)
            res, hc = got["res"], got["nj"]["hard_cap"]
            self.assertEqual(hc["cap_min"], 150)
            self.assertEqual(res["rule"]["cap_min"], 150)
            started = [e for e in got["events"] if e["event"] == "dream-started"][0]
            self.assertEqual(started["night_max_min"], 150)
            t0 = dt.datetime.fromisoformat(started["ts"].replace("Z", "+00:00")).timestamp()
            deadline = dt.datetime.fromisoformat(hc["deadline"]).timestamp()
            self.assertAlmostEqual(deadline - t0, 150 * 60, delta=120)   # start + 150 min, not + the recipe's 20
            self.assertTrue(all(c["deadline"] is not None and abs(c["deadline"] - deadline) < 1 for c in got["rig"].calls))
            nd = Path(res["night_dir"])
            sp = (nd / "prompt" / "system-prompt.md").read_text()
            self.assertIn("- night_max_min: 150\n", sp)
            self.assertNotIn(f"- night_max_min: {TR.CAP_MIN}\n", sp)
            self.assertIn("(150 minutes from the start)", sp)   # the README is in the system prompt's brief
            self.assertTrue(res["shipped"], res["ship_reason"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class ResumeMinimum(unittest.TestCase):
    def test_pure_rule_reads_the_keys_minimum(self):
        cfg = night_rule({**TR.RULE, **L13_KEY})["resume_once"]
        kw = dict(rc=0, killed=False, used=1, max_reh=3, last={"wins": 3, "losses": 0})
        self.assertFalse(RS.decide(cfg, left_s=59 * 60, **kw)["fire"])
        self.assertIn("59 min left < 60", RS.decide(cfg, left_s=59 * 60, **kw)["why"])
        self.assertTrue(RS.decide(cfg, left_s=61 * 60, **kw)["fire"])

    def run_rule(self, rule: dict) -> dict:
        tmp = Path(tempfile.mkdtemp(prefix="jh-capkey-"))
        try:
            return TR.night(tmp, [{"wins": 3}, {"wins": 12}], rule, max_reh=2, cap_min=TR.CAP_MIN)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_resumed_under_the_keys_cap(self):
        got = self.run_rule({**TR.RULE, **L13_KEY})
        r = got["res"]["resume"]
        self.assertTrue(r["resumed"], r)
        self.assertEqual(r["min_left_min"], 60)
        self.assertGreater(r["left_min"], 60)
        self.assertEqual([x["continue"] for x in got["launches"]], [False, True])
        self.assertEqual(got["nj"]["hard_cap"]["cap_min"], 150)

    def test_same_night_without_the_cap_key_is_not_resumed(self):
        got = self.run_rule({**TR.RULE, "resume_once": L13_KEY["resume_once"]})   # the recipe's 20-min cap
        r = got["res"]["resume"]
        self.assertFalse(r["resumed"], r)
        self.assertIn("< 60", r["why"])
        self.assertEqual(len(got["launches"]), 1)
        self.assertEqual(got["nj"]["hard_cap"]["cap_min"], TR.CAP_MIN)


if __name__ == "__main__":
    unittest.main()
