"""Exam key `shared_claims` (jh-night-repeat, lineage 11+): the shared cache (the rehearsal baseline rehearse-base-<sha>,
an identical day) without the one lock held while cells run.

- absent (every exam today): shared_cells exactly as before; the second night's baseline leg waits for the first's
  whole lane job (the record of lineage 8 g1: 82 min for a 15-order leg). Documented, not changed.
- on: two nights, one start library, a cold cache: the second's baseline leg runs its own cells at once;
- a cell both want runs once; the other waits for that cell's row (it lands when the claimant's job returns) and
  never runs it;
- a claim released without a cached row (a cut row, a raising runner) or a stale claim (not refreshed for stale_s, or
  its pid gone on this host) is claimed again and the cell runs;
- the deadline still ends a wait with cut rows that are never cached;
- arm() gives each claimed job its own lane state dir; a routed job's MuJoCo part keeps its own next to it.
No fleet, no ssh, no network, no model."""
from __future__ import annotations

import json
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from stage import lanes
from stage import round as R

REPO = Path(__file__).resolve().parents[2]


def ok_rows(cells, tag="x"):
    return [{**c, "valid": True, "success": True, "by": tag} for c in cells]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-claims-"))
        self.run_dir = self.tmp / "runs" / "lineage-t"
        self.run_dir.mkdir(parents=True)
        self.cells = [{"scenario": "P4a/nominal/reg", "seed": 940100 + i, "rep": i} for i in range(6)]
        self.ran: list[tuple[str, str]] = []
        self.lock = threading.Lock()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def runner(self, tag: str, secs: float, cut: set | None = None):
        def run(miss):
            with self.lock:
                self.ran.extend((tag, R.cell_key(c)) for c in miss)
            time.sleep(secs)
            return [{**c, "valid": R.cell_key(c) not in (cut or set()), "success": True, "by": tag,
                     **({"cutoff": True, "invalid_reason": "job timeout"} if R.cell_key(c) in (cut or set()) else {})}
                    for c in miss]
        return run

    def two_nights(self, a_cells, b_cells, a_secs=1.5, b_secs=0.1, gap=0.2, deadline=None):
        """Night A starts a slow baseline job; night B asks `gap` s later. -> (rows A, rows B, seconds B took)."""
        out = {}

        def night_a():
            out["a"] = R.shared_cells(self.run_dir, "rehearse-base-x", a_cells, self.runner("A", a_secs), deadline=deadline)

        t = threading.Thread(target=night_a)
        t.start()
        time.sleep(gap)
        t0 = time.time()
        out["b"] = R.shared_cells(self.run_dir, "rehearse-base-x", b_cells, self.runner("B", b_secs), deadline=deadline)
        took = time.time() - t0
        t.join()
        return out["a"], out["b"], took

    def cache(self):
        return json.loads((self.run_dir / "shared" / "rehearse-base-x.json").read_text())


class TodaysLock(Base):
    def test_without_the_key_the_second_night_waits_for_the_first_whole_job(self):
        """Today's behaviour, kept byte for byte without the key: B's two cells share nothing with A's four, yet B waits
        for A's whole job (the lock is held while A's cells run)."""
        self.assertIsNone(R.shared_claims())
        a, b, took = self.two_nights(self.cells[:4], self.cells[4:])
        self.assertGreater(took, 1.1, took)
        self.assertEqual(len(a), 4)
        self.assertEqual(len(b), 2)
        self.assertFalse((self.run_dir / "shared" / "rehearse-base-x.claims.json").exists())


@mock.patch.dict(R.EXAM, {"shared_claims": True})
class Claims(Base):
    def test_cold_cache_second_night_does_not_wait_for_the_first_job(self):
        """The test that fails on today's main: two nights, one start library, cold cache. B's baseline leg must not
        wait for A's whole lane job."""
        a, b, took = self.two_nights(self.cells[:4], self.cells[4:])
        self.assertLess(took, 0.8, took)
        self.assertEqual([r["by"] for r in a], ["A"] * 4)
        self.assertEqual([r["by"] for r in b], ["B"] * 2)
        self.assertEqual(sorted(self.cache()), sorted(R.cell_key(c) for c in self.cells))
        self.assertEqual(len(self.ran), 6)   # every cell ran once
        self.assertEqual(json.loads((self.run_dir / "shared" / "rehearse-base-x.claims.json").read_text()), {})

    def test_a_cell_both_want_runs_once_and_the_other_waits_for_it(self):
        a, b, took = self.two_nights(self.cells[:3], self.cells[2:4])
        self.assertEqual(sorted(k for t, k in self.ran if t == "B"), [R.cell_key(self.cells[3])])   # never re-runs cell 2
        self.assertEqual([k for t, k in self.ran].count(R.cell_key(self.cells[2])), 1)
        self.assertEqual([r["by"] for r in b], ["A", "B"])   # cell 2's row is A's
        self.assertGreater(took, 1.0, took)   # it lands when A's job returns
        self.assertLess(took, 2.5, took)

    def test_a_cut_row_releases_the_claim_and_the_waiting_night_runs_the_cell(self):
        cut = {R.cell_key(self.cells[0])}
        out = {}

        def night_a():
            out["a"] = R.shared_cells(self.run_dir, "rehearse-base-x", self.cells[:2], self.runner("A", 0.8, cut))

        t = threading.Thread(target=night_a)
        t.start()
        time.sleep(0.2)
        b = R.shared_cells(self.run_dir, "rehearse-base-x", self.cells[:2], self.runner("B", 0.1))
        t.join()
        self.assertTrue(out["a"][0]["cutoff"])                      # A's own answer: its cut row (never cached)
        self.assertEqual([r["by"] for r in b], ["B", "A"])          # B ran cell 0 after A released it, reused cell 1
        self.assertEqual(self.cache()[R.cell_key(self.cells[0])]["by"], "B")

    def test_a_raising_runner_releases_its_claims(self):
        def boom(miss):
            raise RuntimeError("lane job failed")

        with self.assertRaises(RuntimeError):
            R.shared_cells(self.run_dir, "rehearse-base-x", self.cells[:2], boom)
        self.assertEqual(json.loads((self.run_dir / "shared" / "rehearse-base-x.claims.json").read_text()), {})
        rows = R.shared_cells(self.run_dir, "rehearse-base-x", self.cells[:2], self.runner("B", 0.0))
        self.assertEqual([r["by"] for r in rows], ["B", "B"])

    def claim(self, k: str, **kw):
        (self.run_dir / "shared").mkdir(parents=True, exist_ok=True)
        (self.run_dir / "shared" / "rehearse-base-x.claims.json").write_text(json.dumps(
            {k: {"owner": "other", "pid": 1, "host": "elsewhere", "ts": time.time(), **kw}}))

    def test_a_stale_claim_is_taken_over_after_the_bound(self):
        """A claimant that stopped refreshing its claim (a crashed round on another host): the cell is claimed again
        once the claim is stale_s old, never before."""
        self.claim(R.cell_key(self.cells[0]))
        t0 = time.time()
        rows = R.shared_cells_claimed(self.run_dir, "rehearse-base-x", self.cells[:2], self.runner("B", 0.0),
                                      stale_s=1.0, poll_s=0.1)
        took = time.time() - t0
        self.assertTrue(0.9 < took < 2.0, took)
        self.assertEqual([r["by"] for r in rows], ["B", "B"])

    def test_a_dead_pid_on_this_host_is_taken_over_at_once(self):
        pr = __import__("subprocess").Popen(["true"])
        pr.wait()
        self.claim(R.cell_key(self.cells[0]), host=socket.gethostname(), pid=pr.pid)
        t0 = time.time()
        rows = R.shared_cells_claimed(self.run_dir, "rehearse-base-x", self.cells[:1], self.runner("B", 0.0),
                                      stale_s=60.0, poll_s=0.1)
        self.assertLess(time.time() - t0, 0.5)
        self.assertEqual(rows[0]["by"], "B")

    def test_the_deadline_ends_a_wait_with_cut_rows_never_cached(self):
        self.claim(R.cell_key(self.cells[1]))   # a live claimant elsewhere still running cell 1
        t0 = time.time()
        rows = R.shared_cells(self.run_dir, "rehearse-base-x", self.cells[:2], self.runner("B", 0.0),
                              deadline=time.time() + 0.6)
        self.assertTrue(0.5 < time.time() - t0 < 2.0)
        self.assertEqual([(r["valid"], bool(r.get("cutoff"))) for r in rows], [(True, False), (False, True)])
        self.assertEqual(rows[1]["invalid_reason"], R.SHARED_BUSY_WHY)
        self.assertEqual(sorted(self.cache()), [R.cell_key(self.cells[0])])

    def test_no_claim_at_or_after_the_deadline(self):
        rows = R.shared_cells(self.run_dir, "rehearse-base-x", self.cells[:2], self.runner("B", 0.0),
                              deadline=time.time() - 1)
        self.assertEqual(self.ran, [])
        self.assertTrue(all(r.get("cutoff") for r in rows))

    def test_cached_cells_never_run_and_a_dropped_cell_is_left_out(self):
        (self.run_dir / "shared").mkdir(parents=True, exist_ok=True)
        (self.run_dir / "shared" / "rehearse-base-x.json").write_text(json.dumps(
            {R.cell_key(self.cells[0]): {**self.cells[0], "valid": True, "success": True, "by": "old"}}))
        rows = R.shared_cells(self.run_dir, "rehearse-base-x", self.cells[:3],
                              lambda miss: [{**miss[0], "valid": True, "success": True, "by": "B"}])
        self.assertEqual([r["by"] for r in rows], ["old", "B"])   # cell 2 returned no row: left out, as before

    def test_a_stale_claimant_that_returns_late_never_replaces_the_cached_row(self):
        """jh-lockfix-land: A stops refreshing (beat_s huge) and is taken over as stale; B runs and caches the cell;
        A's job then returns. One row for the cell in the cache (B's, the first), and A answers with that same row."""
        out = {}

        def night_a():
            out["a"] = R.shared_cells_claimed(self.run_dir, "rehearse-base-x", self.cells[:1], self.runner("A", 2.0),
                                              stale_s=1.0, beat_s=100.0, poll_s=0.1)

        t = threading.Thread(target=night_a)
        t.start()
        time.sleep(0.2)
        b = R.shared_cells_claimed(self.run_dir, "rehearse-base-x", self.cells[:1], self.runner("B", 0.1),
                                   stale_s=1.0, poll_s=0.1)
        t.join()
        self.assertEqual([r["by"] for r in b], ["B"])
        self.assertEqual([r["by"] for r in out["a"]], ["B"])
        self.assertEqual({k: v["by"] for k, v in self.cache().items()}, {R.cell_key(self.cells[0]): "B"})

    def test_three_nights_every_cell_runs_once_and_each_gets_its_rows(self):
        """jh-lockfix-land: A holds cells 0-3 (slow), B wants 2-5, C wants 0, 5, 6 a moment later."""
        out, ts = {}, {}

        def night(tag, cells, secs, delay):
            time.sleep(delay)
            t0 = time.time()
            out[tag] = R.shared_cells(self.run_dir, "rehearse-base-x", cells, self.runner(tag, secs))
            ts[tag] = time.time() - t0

        cells = self.cells + [{"scenario": "P4a/nominal/reg", "seed": 940106, "rep": 6}]
        th = [threading.Thread(target=night, args=a) for a in
              (("A", cells[:4], 1.5, 0.0), ("B", cells[2:6], 0.3, 0.2), ("C", [cells[0], cells[5], cells[6]], 0.1, 0.3))]
        for t in th:
            t.start()
        for t in th:
            t.join()
        keys = [k for _, k in self.ran]
        self.assertEqual(sorted(keys), sorted(R.cell_key(c) for c in cells))   # each of the 7 cells ran exactly once
        self.assertEqual([r["by"] for r in out["A"]], ["A"] * 4)
        self.assertEqual([r["by"] for r in out["B"]], ["A", "A", "B", "B"])
        self.assertEqual([r["by"] for r in out["C"]], ["A", "B", "C"])
        self.assertEqual(sorted(self.cache()), sorted(R.cell_key(c) for c in cells))
        self.assertEqual(json.loads((self.run_dir / "shared" / "rehearse-base-x.claims.json").read_text()), {})

    def test_the_cache_file_is_byte_equal_to_todays(self):
        """jh-lockfix-land: the same calls in sequence (cold, a cut row, a warm partial call) write the same cache
        file, byte for byte, with and without the key."""
        cut = {R.cell_key(self.cells[1])}
        calls = [(self.cells[:3], cut), (self.cells[1:5], set()), (self.cells[3:], set())]

        def play(run_dir, key_on):
            answers = []
            with mock.patch.dict(R.EXAM, {}):
                R.EXAM.pop("shared_claims", None)
                if key_on:
                    R.EXAM["shared_claims"] = True
                self.assertEqual(R.shared_claims() is not None, key_on)
                for cells, c in calls:
                    answers.append(R.shared_cells(run_dir, "rehearse-base-x", cells, self.runner("X", 0.0, c)))
            return (run_dir / "shared" / "rehearse-base-x.json").read_bytes(), answers

        old = play(self.tmp / "old", False)
        new = play(self.tmp / "new", True)
        self.assertEqual(old[0], new[0])
        self.assertEqual(old[1], new[1])

    def test_a_claims_file_left_by_a_restarted_pack_is_taken_over(self):
        """jh-lockfix-land: a pack restart leaves run/shared/<key>.claims.json with the old round's pid (gone on this
        host): the new round claims the cell at once; a claim on a cell already cached is ignored."""
        pr = __import__("subprocess").Popen(["true"])
        pr.wait()
        (self.run_dir / "shared").mkdir(parents=True, exist_ok=True)
        (self.run_dir / "shared" / "rehearse-base-x.json").write_text(json.dumps(
            {R.cell_key(self.cells[0]): {**self.cells[0], "valid": True, "success": True, "by": "old"}}))
        (self.run_dir / "shared" / "rehearse-base-x.claims.json").write_text(json.dumps(
            {R.cell_key(c): {"owner": "old", "pid": pr.pid, "host": socket.gethostname(), "ts": time.time()}
             for c in self.cells[:2]}))
        t0 = time.time()
        rows = R.shared_cells(self.run_dir, "rehearse-base-x", self.cells[:2], self.runner("B", 0.0))
        self.assertLess(time.time() - t0, 0.5)
        self.assertEqual([r["by"] for r in rows], ["old", "B"])
        self.assertEqual(self.ran, [("B", R.cell_key(self.cells[1]))])

    def test_one_row_per_listed_cell_as_before(self):
        cells = [self.cells[0], self.cells[1], self.cells[0]]
        rows = R.shared_cells(self.run_dir, "rehearse-base-x", cells, self.runner("B", 0.0))
        self.assertEqual([R.cell_key(r) for r in rows], [R.cell_key(c) for c in cells])
        self.assertEqual(len(self.ran), 2)   # the repeated cell ran once


class Key(unittest.TestCase):
    def test_values(self):
        self.assertIsNone(R.shared_claims({}))
        self.assertIsNone(R.shared_claims({"shared_claims": False}))
        self.assertEqual(R.shared_claims({"shared_claims": True}), {"stale_s": R.SHARED_CLAIM_STALE_S})
        self.assertEqual(R.shared_claims({"shared_claims": {"stale_s": 600, "_doc": "x"}}), {"stale_s": 600.0})
        for bad in ({"stale_s": 5}, {"stale_s": "x"}, {"other": 1}, "yes", 3):
            with self.assertRaises(SystemExit):
                R.shared_claims({"shared_claims": bad})

    def test_inert_on_every_exam_on_main_that_does_not_set_the_key(self):
        """Inert on every exam without `shared_claims`; lineage 11 sets {stale_s: 600} by ruling (D129's key table)
        and reads as 600 s."""
        exams = sorted((REPO / "pack" / "exams").glob("lineage-*.json"))
        self.assertTrue(exams)
        for p in exams:
            e = json.loads(p.read_text())
            if "shared_claims" not in e:
                self.assertIsNone(R.shared_claims(e), p.name)
        l11 = REPO / "pack" / "exams" / "lineage-11.json"
        self.assertEqual(R.shared_claims(json.loads(l11.read_text())), {"stale_s": 600.0})


class ArmLaneDir(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-claims-arm-"))
        self.run_dir = self.tmp / "runs" / "lineage-t"
        self.run_dir.mkdir(parents=True)
        self.cells = [{"scenario": "P4a/nominal/reg", "seed": 940100 + i, "rep": i} for i in range(3)]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def extras(self, exam_patch: dict) -> list:
        seen = []

        def fake_run_cells(run, cand_id, phase, split, cells, *a, job_extra=None, **kw):
            seen.append(job_extra)
            return [{**c, "valid": True, "success": True} for c in cells]

        with mock.patch.dict(R.EXAM, exam_patch), mock.patch.object(R, "run_cells", fake_run_cells), \
                mock.patch.object(R, "event", lambda *a, **k: None):
            R.arm(self.run_dir, "c1", "rehearse", "train", self.cells, self.tmp / "lib", False, None, False,
                  "rehearse-t-old", "rehearse-base-x")
        return seen

    def test_own_lane_state_dir_with_the_key(self):
        [jx] = self.extras({"shared_claims": True})
        self.assertTrue(jx["lanes_dir"].startswith("_lanes-"), jx)

    def test_unchanged_without_the_key(self):
        self.assertEqual(self.extras({}), [None])

    def test_mujoco_part_next_to_its_parent(self):
        job = {"id": "j", "out_dir": "/x", "cells": [], "routing": {}}
        self.assertEqual(lanes.mujoco_part(job, [], "s")["lanes_dir"], "_lanes-mujoco")
        self.assertEqual(lanes.mujoco_part({**job, "lanes_dir": "_lanes-ab12"}, [], "s")["lanes_dir"], "_lanes-ab12-mujoco")


if __name__ == "__main__":
    unittest.main()
