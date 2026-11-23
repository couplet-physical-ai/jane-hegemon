"""D83 in the lineage driver (scripts/lineages.py): the ready-pool join admits a task authored for lineage >= 6 only with
a passing frozen-reference record (refused tasks are logged and stay in the pool), and F_ref (stage/refarm.py's result)
is shown next to F in STATUS and lineages/FIRST-TIME.md (a new column; existing rows keep their content) with one
`first-time-reference` event. Reporting never raises in a tick.

    timeout 300 python3 -m unittest scripts.tests.test_d83
"""
from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path
from unittest import mock

from scripts.tests.test_graduation import FT_TABLE, GradWorld
from scripts.tests.test_lineages import L, git
from stage.tests import ftfakes
from tasks import reference as TR

REPO = Path(__file__).resolve().parents[2]


def rec(**kw) -> dict:
    r = {"library_sha": TR.LIBRARY_SHA, "harness_sha": TR.HARNESS_SHA, "cells": 16, "success": 6, "mean": 0.375,
         "bar": 0.60, "pass": True}
    r.update(kw)
    return r


class Rule(unittest.TestCase):
    def test_the_driver_rule_equals_tasks_reference(self):
        led = {"tasks": [{"task": "T470", "lineage": 6}, {"task": "T457", "lineage": 5}, {"task": "T601", "lineage": 5}]}
        cases = []
        for tid in ("T457", "T470", "T601", "T612", "T301"):
            for extra in ({}, {"authored_for": 6}, {"authored_for": 5}, {"authored_for": True}, {"authored_for": 9},
                          {"origin": "era2-direct"}, {"origin": "era2-direct", "authored_for": 9},
                          {"origin": "era2-direct", "authored_for": 8}, {"origin": "first-time", "authored_for": 9}):
                for r in (None, rec(), rec(mean=0.61), rec(mean=0.6), rec(cells=15), rec(fake=True), rec(library_sha="x"),
                          rec(harness_sha="y"), rec(bar=0.5), rec(**{"pass": False}), {"cells": "x"},
                          rec(bar=0.9), rec(bar=0.9, mean=0.75), rec(bar=0.9, mean=0.9), rec(bar=0.9, mean=0.95),
                          rec(mean=0.75, **{"pass": False})):
                    tj = {"id": tid, "pool": "ready", **extra, **({"validation": {"reference": r}} if r is not None else {})}
                    cases.append(tj)
        for tj in cases:
            self.assertEqual(L.d83_admits(tj, led), TR.admits(tj, led), tj)
        # D99 note 5 ruling 1: a direct-known Era-2 task at 0.90, everything else at 0.60
        t911 = {"id": "T911", "origin": "era2-direct", "validation": {"reference": rec(bar=0.9, mean=0.75, success=12)}}
        self.assertEqual(L.d83_admits(t911, led), (True, ""))
        self.assertFalse(L.d83_admits({**t911, "origin": None}, led)[0])
        self.assertFalse(L.d83_admits({**t911, "id": "T812"}, led)[0])
        self.assertEqual((L.D83_LIBRARY_SHA, L.D83_HARNESS_SHA, L.D83_BAR, L.D83_MIN_CELLS, L.D83_FROM_LINEAGE),
                         (TR.LIBRARY_SHA, TR.HARNESS_SHA, TR.BAR, TR.MIN_CELLS, TR.FROM_LINEAGE))


class Join(GradWorld):
    def test_the_pool_join_refuses_a_batch_6_task_without_a_passing_record(self):
        repo = self.tmp / "hegemon"
        git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        ftfakes.make_tasks(repo / "tasks", 4, first=301)
        marks = {"T301": {"authored_for": 6},                                            # no record: refused
                 "T302": {"authored_for": 6, "validation": {"reference": rec()}},        # passing: joins
                 "T303": {"authored_for": 6, "validation": {"reference": rec(mean=0.75, **{"pass": False})}},  # too easy
                 "T304": {}}                                                             # T3xx, lineage 3: unchanged
        for t, extra in marks.items():
            p = repo / "tasks" / t / "task.json"
            tj = json.loads(p.read_text())
            if "validation" in extra:
                extra = {**extra, "validation": {**tj.get("validation", {}), **extra["validation"]}}
            p.write_text(json.dumps({**tj, **extra, "pool": "ready"}))
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "four ready tasks, two of them batch 6 without a passing reference record")
        git(repo, "push", "-q", "origin", "main")
        self.end_with("plateau: 3 generations without a promotion")
        for _ in range(4):
            self.d.tick()
        e3 = json.loads(self.origin_file("pack/exams/lineage-3.json"))
        self.assertEqual(sorted(e3["first_time"]["tasks"]), ["T302", "T304", "T905", "T906"])
        for t in ("T301", "T303"):   # still ready in the pool (task.json untouched)
            self.assertEqual(json.loads(self.origin_file(f"tasks/{t}/task.json"))["pool"], "ready")
        self.assertIn("POOL: the 2 -> 3 join refused T301, T303 (D83", self.last_md())
        log = (self.tmp / "driver" / "driver.log").read_text()
        self.assertEqual(log.count("D83 pool join refused"), 1)   # once per boundary and set
        self.assertIn("T301: no validation.reference record", log)
        self.assertIn("T303: reference mean 0.750 > 0.6", log)
        led = [json.loads(x) for x in (self.r2 / "change-ledger.jsonl").read_text().splitlines()]
        self.assertTrue(any("refused 2 task(s)" in r.get("summary", "") for r in led))


TABLE5 = (REPO / "lineages" / "FIRST-TIME.md").read_text()


class Table(unittest.TestCase):
    def rows(self, text: str) -> list[list[str]]:
        out = []
        for ln in text.splitlines():
            if ln.startswith("| ") and not ln.startswith("| lineage") and "---" not in ln:
                out.append([c.strip() for c in ln.strip().strip("|").split("|")])
        return out

    def test_the_new_column_keeps_every_row(self):
        old = FT_TABLE
        new = L.ft_table_with_ref(old)
        self.assertIn("| F dev, final champion | F_ref dev (D83 frozen reference) | F held-out, final |", new)
        self.assertEqual(L.ft_table_with_ref(new), new)   # idempotent
        o, n = self.rows(old), self.rows(new)
        self.assertEqual(len(o), len(n))
        for a, b in zip(o, n):
            self.assertEqual(a[:4] + [""] + a[4:], b)

    def test_the_real_table_migrates_without_losing_content(self):
        new = L.ft_table_with_ref(TABLE5)
        head = next(ln for ln in new.splitlines() if ln.startswith("| lineage"))
        self.assertEqual(len(L.ft_cols(new)), 8)
        self.assertIn("F_ref", head)
        for ln in TABLE5.splitlines():   # every cell of every lineage row is still there
            if ln.startswith("| ") and not ln.startswith("| lineage"):
                for c in [c.strip() for c in ln.strip().strip("|").split("|")]:
                    self.assertIn(c, new)
        rest = TABLE5.split("## Task pipeline yield", 1)[1]
        self.assertTrue(new.endswith(rest))   # the later tables are untouched

    def s(self, **kw) -> dict:
        return {"dev_tasks": 4, "heldout_tasks": 2, "R": 8, "f_gen0": 0.922, "f_champion": 0.95, "gen": 1,
                "champion": "c", **kw}

    def test_f_ref_next_to_f(self):
        t = L.first_time_row(FT_TABLE, 3, self.s(f_ref=0.5, f_ref_cells=128, f_ref_valid=127, f_ref_at="x"))
        row = next(ln for ln in t.splitlines() if ln.startswith("| 3 |"))
        c = [x.strip() for x in row.strip().strip("|").split("|")]
        self.assertEqual(c[4], "0.500 (127/128 cells; F − F_ref +0.450 champion, +0.422 seed)")
        self.assertEqual(c[3], "0.950 (gen 1, `c`)")
        # a summary without F_ref keeps a hand-written cell (retro anchors)
        hand = t.replace("0.500 (127/128 cells; F − F_ref +0.450 champion, +0.422 seed)", "~0.51 (retro, C2)")
        t2 = L.first_time_row(hand, 3, self.s())
        self.assertIn("~0.51 (retro, C2)", t2)
        self.assertIn("3 0.410", L.trend_line(L.first_time_row(t2, 3, self.s(f_heldout=0.41))))

    def test_old_layout_rows_fill_too(self):
        t = L.first_time_row(FT_TABLE, 2, self.s())
        row = next(ln for ln in t.splitlines() if ln.startswith("| 2 |"))
        self.assertIn("≥ +0.10 over gen 0", row)
        self.assertEqual(len(row.strip().strip("|").split("|")), 8)


class Reporting(GradWorld):
    def setUp(self):
        super().setUp()
        self.res = self.tmp / "refresults"
        self.p = mock.patch.object(L, "REF_RESULTS", self.res)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        super().tearDown()

    def events(self, kind: str) -> list[dict]:
        p = self.r2 / "events.jsonl"
        return [e for e in (json.loads(x) for x in p.read_text().splitlines()) if e.get("event") == kind] if p.exists() else []

    def test_f_ref_in_status_first_time_and_one_event(self):
        self.w.active.add("jane-lineage-2.service")
        self.d.tick()                                        # gen 2's F without F_ref
        self.assertNotIn("F_ref", self.origin_file("lineages/lineage-2/STATUS.md"))
        self.assertEqual(self.events("first-time-reference"), [])
        self.res.mkdir(parents=True)
        (self.res / "lineage-2.json").write_text(json.dumps({"lineage": 2, "f_ref": 0.25, "cells": 16, "valid": 16,
                                                             "at": "2026-11-20T09:00:00Z"}))
        self.d.tick()                                        # F_ref arrives mid-generation: the rows refresh
        st = self.origin_file("lineages/lineage-2/STATUS.md")
        self.assertIn("**F_ref 0.250**", st)
        self.assertIn("F − F_ref +0.750 (champion), +0.250 (seed gen 0)", st)
        row = next(ln for ln in self.origin_file("lineages/FIRST-TIME.md").splitlines() if ln.startswith("| 2 |"))
        self.assertIn("0.250 (16/16 cells; F − F_ref +0.750 champion, +0.250 seed)", row)
        ev = self.events("first-time-reference")
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["f_ref"], ev[0]["f_champion"], ev[0]["cells"], ev[0]["lineage"]), (0.25, 1.0, 16, "lineage-2"))
        n = len(git(self.tmp, "--git-dir", str(self.origin), "log", "--oneline").splitlines())
        self.d.tick()                                        # nothing new: no commit, no event
        self.assertEqual(len(git(self.tmp, "--git-dir", str(self.origin), "log", "--oneline").splitlines()), n)
        self.assertEqual(len(self.events("first-time-reference")), 1)

    def test_a_fake_or_broken_result_is_ignored_and_never_raises(self):
        self.res.mkdir(parents=True)
        (self.res / "lineage-2.json").write_text(json.dumps({"f_ref": 0.3, "fake": True, "at": "x"}))
        self.assertIsNone(L.ft_ref(2))
        (self.res / "lineage-2.json").write_text("{not json")
        self.assertIsNone(L.ft_ref(2))
        self.w.active.add("jane-lineage-2.service")
        self.d.tick()
        self.assertNotIn("F_ref", self.origin_file("lineages/lineage-2/STATUS.md"))

    def test_the_ended_summary_carries_f_ref(self):
        self.res.mkdir(parents=True)
        (self.res / "lineage-2.json").write_text(json.dumps({"f_ref": 0.5, "cells": 16, "valid": 16, "at": "y"}))
        s = L.ft_summary(self.r2, self.e2)
        self.assertEqual((s["f_ref"], s["f_ref_cells"]), (0.5, 16))


if __name__ == "__main__":
    unittest.main()
