"""night.json `timing` (jh-l12-basefill, overseer 18:00Z item C): per night, its finish minute and, per rehearsal, when
its first pass and its repeat stage came back (minutes from the night's start) with first-pass and repeat counts,
including cut repeat cells and repeats skipped under rerun_min_s. The record only: never in a response or status.json."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from night.run import night_timing
from night.spool import Rehearsal, rehearsal_progress

T = 1_800_000_000.0
CELLS = [{"scenario": "P4a/nominal/reg", "seed": 940100 + i, "rep": 0} for i in range(4)]


def row(c: dict, ok: bool = True, cut: bool = False) -> dict:
    r = {"scenario": c["scenario"], "seed": c["seed"], "rep": 0, "valid": not cut, "success": ok, "strict": True}
    return {**r, "cutoff": True, "invalid_reason": "job timeout"} if cut else r


def reh(status: str = "ok", **kw) -> Rehearsal:
    r = Rehearsal(1, "a", None, "sha", [f"WO-{i}" for i in range(4)], CELLS, status=status, t0=T + 60, t1=T + 600)
    for k, v in kw.items():
        setattr(r, k, v)
    return r


class Timing(unittest.TestCase):
    def test_ok_with_repeats(self):
        disc = CELLS[:2]
        rr = {"new": [row(c) for c in disc], "old": [row(c, ok=False) for c in disc]}
        r = reh(pass_t0=T + 120, pass_t1=T + 300, repeats_t1=T + 590, repeats_orders=2,
                rows={"new": [row(c) for c in CELLS], "old": [row(c, ok=i >= 2) for i, c in enumerate(CELLS)],
                      "reruns": [rr, rr]}, score={"wins": 2})
        tm = night_timing(SimpleNamespace(done=[r]), T, 900.0, 120, 2, r)
        self.assertEqual((tm["finish_min"], tm["cap_min"], tm["deciding_rehearsal"]), (15.0, 120, 1))
        x = tm["rehearsals"][0]
        self.assertEqual((x["asked_min"], x["first_pass_started_min"], x["first_pass_done_min"], x["repeats_done_min"],
                          x["ended_min"]), (1.0, 2.0, 5.0, 9.8, 10.0))
        self.assertEqual(x["first_pass"], {"orders": 4, "done": 4, "cut": 0})
        self.assertEqual(x["repeats"], {"orders": 2, "cells": 8, "done": 8, "cut": 0, "skipped_orders": 0})
        self.assertEqual((tm["first_pass_cut"], tm["repeat_cells_cut"], tm["repeat_orders_skipped"]), (0, 0, 0))

    def test_cut_repeats_are_counted(self):
        disc = CELLS[:2]
        r1 = {"new": [row(disc[0]), row(disc[1], cut=True)], "old": [row(disc[0], ok=False), row(disc[1], cut=True)]}
        r = reh("cutoff", pass_t0=T + 120, pass_t1=T + 300, repeats_t1=T + 7200, repeats_orders=2,
                rows={"new": [row(c) for c in CELLS], "old": [row(c, ok=i >= 2) for i, c in enumerate(CELLS)],
                      "reruns": [r1, None]})
        tm = night_timing(SimpleNamespace(done=[r]), T, 7230.0, 120, 2, None)
        x = tm["rehearsals"][0]
        self.assertEqual(x["repeats"], {"orders": 2, "cells": 8, "done": 2, "cut": 6, "skipped_orders": 0})
        self.assertEqual((tm["repeat_cells_cut"], tm["deciding_rehearsal"], tm["finish_min"]), (6, None, 120.5))

    def test_skipped_repeats_and_a_cut_first_pass(self):
        r = reh("cutoff", pass_t0=T + 120, pass_t1=T + 7190, repeats_orders=0,
                rows={"new": [row(c) for c in CELLS], "old": [row(c, cut=i == 3) for i, c in enumerate(CELLS)]})
        s = reh("ok", repeats_skipped=True, repeats_orders=3, pass_t0=T, pass_t1=T + 60,
                rows={"new": [row(c) for c in CELLS], "old": [row(c, ok=False) for c in CELLS]})
        s.n = 2
        f = reh("refused")
        f.n = 3
        tm = night_timing(SimpleNamespace(done=[r, s, f]), T, 7200.0, 120, 2, s)
        a, b, c = tm["rehearsals"]
        self.assertEqual(a["first_pass"], {"orders": 4, "done": 3, "cut": 1})
        self.assertEqual(b["repeats"], {"orders": 3, "cells": 0, "done": 0, "cut": 0, "skipped_orders": 3})
        self.assertEqual(b["repeats_done_min"], None)
        self.assertEqual(c, {"n": 3, "status": "refused"})
        self.assertEqual((tm["first_pass_cut"], tm["repeat_orders_skipped"], tm["deciding_rehearsal"]), (1, 3, 2))

    def test_progress_reads_a_list_answer_and_no_rows(self):
        r = reh(rows=[{**row(c), "arm": a} for c in CELLS for a in ("new", "old")])
        self.assertEqual(rehearsal_progress(r, 2)["first_pass"], {"orders": 4, "done": 4, "cut": 0})
        self.assertEqual(rehearsal_progress(reh("error", rows=None), 2)["first_pass"], {"orders": 4, "done": 0, "cut": 4})


if __name__ == "__main__":
    unittest.main()
