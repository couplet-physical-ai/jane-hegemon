"""L13 (Amendment 8): stage/toplines.py and stage/round.py's part tagging from each run's suite. The static-only path
(no `dynamics` block) is pinned to the base commit e2bb06b2's rows, events and log lines (toplines_baseline.py)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import round as R
from stage import toplines as TL
from stage.tests import toplines_baseline as TB
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
L12 = WH.exam(12)
DYN = {"tasks": {"T1390": {"conditions": ["nominal", "v:lat20"], "profiles": ["reg", "hard"], "guard_profiles": ["reg"],
                           "category": "roll-stop", "task_type": "trap"},
                 "T1391": {"conditions": ["nominal"], "profiles": ["reg"], "category": "roll-stop", "task_type": "zone"}},
       "reps": 3, "regression": {"scenarios": ["T1391/nominal/reg"], "reps": 4},
       "plan": {"tol_kd": 0.111, "tol_kd_heldout": 0.122}}   # placeholders: B8 fills the real values


def l13() -> dict:
    return {**json.loads(json.dumps(L12)), "dynamics": json.loads(json.dumps(DYN))}


class StaticPathUnchanged(unittest.TestCase):
    def test_every_exam_rows_events_and_log_lines_are_the_base_commits(self):
        devlists = json.loads((REPO / "pack" / "test" / "fixtures" / "toplines-static-baseline.json").read_text())
        WH.require_withheld([REPO / "pack" / "exams" / f for f in devlists], "the frozen exams the baseline replays")
        want = json.loads((Path(__file__).parent / "fixtures_toplines" / "static_baseline.json").read_text())
        got = TB.pins(TB.baseline(devlists))
        self.assertEqual(sorted(got), sorted(want))
        for f in want:
            self.assertEqual(got[f], want[f], f)
        self.assertEqual(want["lineage-12.json"]["parts"].keys(), {"known", "first_time"})

    def test_no_dynamics_key_or_an_empty_one_is_off(self):
        for f in WH.all_exams():
            stem = f.stem.removeprefix("lineage-")
            if stem.isdigit() and int(stem) >= 13:
                continue
            self.assertFalse(TL.on(json.loads(f.read_text())), f.name)
        e = {**L12, "dynamics": {"tasks": {}}}
        self.assertFalse(TL.on(e))
        self.assertFalse(TL.is_dyn("T1390/nominal/reg", e))
        with self.assertRaises(ValueError):
            TL.tag_parts(L12, [])


def row(s: str, score: float, rep: int = 0, valid: bool = True) -> dict:
    return {"scenarioId": s, "rep": rep, "runId": f"g1-x-dev:{s}#{rep}", "score": score, "valid": valid, "metrics": {"strict": 1}}


class Tagging(unittest.TestCase):
    def setUp(self):
        self.e = l13()
        self.grad = sorted(self.e["graduated"]["tasks"])[0]
        self.ft = self.e["first_time"]["dev"][0]

    def test_part_from_the_suite(self):
        rows = [row("P4a/nominal/reg", 1), row(f"{self.grad}/nominal/reg", 1), row(f"{self.ft}/nominal/reg", 0),
                row("T1390/nominal/reg", 0.4), row("T1391/nominal/reg", 0.6), row("Fl12-0123abcd", 0)]
        got = TL.tag_parts(self.e, rows)
        self.assertEqual([r["part"] for r in got], ["static_known", "static_known", "static_first_time", "dyn_known",
                                                     "dyn_known", "static_first_time"])
        self.assertEqual([r["metrics"]["suite"] for r in got], ["static"] * 3 + ["dynamics"] * 2 + ["static"])
        self.assertEqual([r["scenarioId"] for r in got], [r["scenarioId"] for r in rows], "order kept")
        self.assertNotIn("part", rows[0], "input rows untouched")
        # the static view is firsttime.py's own tagging of the static rows, in the old names
        from stage import firsttime as FT
        sv = TL.static_view(got)
        want = FT.tag_parts(self.e, [r for r in rows if not TL.is_dyn(r["scenarioId"], self.e)])
        self.assertEqual([(r["scenarioId"], r["part"]) for r in sv], [(r["scenarioId"], r["part"]) for r in want])
        plain = [row("P4a/x/reg", 1)]
        self.assertIs(TL.static_view(plain), plain)

    def test_without_a_frozen_first_time_block_static_is_known(self):
        e = {k: v for k, v in self.e.items() if k != "first_time"}
        got = TL.tag_parts(e, [row("P4a/nominal/reg", 1), row("T1390/nominal/reg", 1)])
        self.assertEqual([r["part"] for r in got], ["static_known", "dyn_known"])

    def test_dev_reps(self):
        self.assertEqual(R.dev_reps_of("T1390/nominal/reg", self.e), 3)
        self.assertEqual(R.dev_reps_of("T1391/nominal/reg", self.e), 4)
        for s in ("P4a/nominal/reg", f"{self.grad}/nominal/reg", f"{self.ft}/nominal/reg"):
            self.assertEqual(R.dev_reps_of(s, self.e), R.dev_reps_of(s, L12), s)
        self.assertEqual(TL.dyn_reps({**self.e, "dynamics": {"tasks": DYN["tasks"]}}, "T1390/nominal/reg"),
                         self.e["dev_reps"]["default"])


class Report(unittest.TestCase):
    def test_top_lines_and_nodes(self):
        e = l13()
        rows = TL.tag_parts(e, [row("P4a/a/reg", 1), row("P4a/b/reg", 0.5), row(f"{e['first_time']['dev'][0]}/a/reg", 0.5),
                                row("T1390/a/reg", 0.2), row("T1391/a/reg", 0.2), row("T1390/b/reg", 0.9, valid=False)])
        s = TL.summary(rows, e)
        self.assertEqual(s["top_lines"], {"OVERALL": 0.4125, "STATIC": 0.625, "DYNAMICS": 0.2, "K_S": 0.75, "F_S": 0.5,
                                          "K_D": 0.2})
        dyn = [n for n in s["nodes"] if n["line"] == "DYNAMICS"]
        self.assertEqual([(n["category"], n["task_type"], n["value"], n["scenarios"], n["valid_pct"]) for n in dyn],
                         [("roll-stop", "trap", 0.2, 2, 50.0), ("roll-stop", "zone", 0.2, 1, 100.0)])
        self.assertTrue(all(n["line"] == "STATIC" for n in s["nodes"] if n not in dyn))
        line = TL.line(s, "head: ")
        self.assertTrue(line.startswith("head: OVERALL 0.412 = 1/2 STATIC 0.625 (K_S 0.750, F_S 0.500) + 1/2 DYNAMICS 0.200"))
        self.assertIn("DYNAMICS roll-stop / trap 0.200 (2)", line)

    def test_do_eval_tags_and_reports_without_touching_the_static_event(self):
        e = l13()
        ft = e["first_time"]["dev"][0]
        static = [row("P4a/nominal/reg", 1), row(f"{ft}/nominal/reg", 0)]
        dyn = [row("T1390/nominal/reg", 0.3), row("T1391/nominal/reg", 0.5)]

        def go(exam, rows):
            with tempfile.TemporaryDirectory() as d, mock.patch.object(R, "EXAM", exam), \
                    mock.patch.object(R, "_do_eval", lambda *a, **k: [dict(r) for r in rows]), \
                    mock.patch.object(R, "ctx", lambda: {"gen": 1}):
                got = R.do_eval(Path(d), "g1-x", Path(d), "dev", "g1-x-dev", Path(d) / "s.json", True)
                evs = [json.loads(x) for x in (Path(d) / "events.jsonl").read_text().splitlines()]
                return got, evs, (Path(d) / "lineage.log").read_text()

        got, evs, log = go(e, static + dyn)
        self.assertEqual([r["part"] for r in got], ["static_known", "static_first_time", "dyn_known", "dyn_known"])
        _, evs12, log12 = go(L12, static)
        ft_ev = [x for x in evs if x["event"] == "first-time"]
        ft12 = [x for x in evs12 if x["event"] == "first-time"]
        strip = lambda xs: [{k: v for k, v in x.items() if k not in ("ts", "at")} for x in xs]  # noqa: E731
        self.assertEqual(strip(ft_ev), strip(ft12), "the static first-time event reads the static half as before")
        tl = [x for x in evs if x["event"] == "top-lines"]
        self.assertEqual(len(tl), 1)
        self.assertEqual((tl[0]["OVERALL"], tl[0]["STATIC"], tl[0]["DYNAMICS"]), (0.45, 0.5, 0.4))
        self.assertEqual(tl[0]["cells"], {"static_known": 1, "static_first_time": 1, "dyn_known": 2})
        self.assertNotIn("T1390", json.dumps(tl[0]))
        self.assertNotIn(ft, json.dumps(tl[0]))
        self.assertIn("OVERALL 0.450 = 1/2 STATIC 0.500", log)
        # the Era-2 line of the static half is the static-only exam's line, word for word
        self.assertLessEqual(set(TB.TS.sub("<ts>", log12).splitlines()), set(TB.TS.sub("<ts>", log).splitlines()))


if __name__ == "__main__":
    unittest.main()
