"""Night lane reserve (overseer ruling 2, Nov 30; lineage 12+; stage/nightreserve.py + stage/lanes.py): while a night of
the lineage is in flight (RUN/night-slots.json `running`), non-night jobs never hold more than N - R lanes of the
night's rehearsal kind; a rehearsal of C <= R cells dispatches every cell, one per lane, in one dispatch pass; outside
nights nothing changes; no running cell is ever stopped; the promoted speculative arm, the reference arm and
scripts/rehearse.py keep their behaviour; and the rows (every result field) are bit-identical with and without it: only
when / where a cell runs moves. Fake fleet + fake box ops (stage/tests/test_lanes.py); no network, no ssh."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from stage import lanes
from stage import nightreserve as NR
from stage.tests.test_lanes import FakeFleet, FakeOps, box, result, spec

FLAGS = ("JH_REHEARSAL_FIRST", "JH_TAIL_PACK", "JH_TAIL_DUP", "JH_TIMING_EVENTS", "JH_DEV_SPECULATE", "JH_REHEARSE_BOXES",
         "JH_REHEARSE_OUT", "JH_REFERENCE_ARM_BOXES")
L12_FLAGS = {"JH_REHEARSAL_FIRST": "1", "JH_TAIL_PACK": "1", "JH_TAIL_DUP": "1", "JH_DEV_SPECULATE": "1"}


def kinds_block(share: dict | None = None) -> dict:
    """The lineage-12 exam's gpu_kinds (default 4500 = g7.8xlarge; 6000 = g7e.4xlarge; rehearsals on the default)."""
    return {"kinds": {"4500": {"types": ["g7.8xlarge"], "model": "NVIDIA RTX PRO 4500 Blackwell Server Edition"},
                      "6000": {"types": ["g7e.4xlarge"], "model": "NVIDIA RTX PRO 6000 Blackwell Server Edition"}},
            "default": "4500", "share": {} if share is None else share, "salt": "lineage-12", "rehearsal": {},
            "max_wait_min": 120, "void_after_min": 720}


class KOps(FakeOps):
    """FakeOps whose boxes report no GPU model: a box's kind is its instance type's (stage/gpukind.py box_kind)."""

    def gpu(self, box_id):
        return None


def kbox(i: int, fit: int, typ: str = "g7.8xlarge") -> dict:
    return {**box(i, fit), "type": typ}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-nightres-"))
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet"),
                                                "JH_STAGE_DIR": str(self.tmp / "stage")})
        self.env.start()
        for f in FLAGS:
            os.environ.pop(f, None)
        os.environ.update(L12_FLAGS)
        self.t = [1_800_000_000.0]
        self.run = self.tmp / "lineage-12"
        self.run.mkdir(parents=True)
        self.old_cpl = lanes.CELLS_PER_LANE
        self.seed = [960000]

    def tearDown(self):
        lanes.CELLS_PER_LANE = self.old_cpl
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def clock(self):
        return self.t[0]

    def tick(self, _s=None):
        self.t[0] += 30

    # ------------------------------------------------------------------ world
    def night(self, k: int = 0, alive: bool = True, run: Path | None = None) -> None:
        """A night of the lineage in flight: night_slot's own record (a live pid holds the slot)."""
        (run or self.run).mkdir(parents=True, exist_ok=True)
        pid = os.getpid() if alive else 2 ** 22 + 12345
        ((run or self.run) / "night-slots.json").write_text(json.dumps(
            {"queue": {}, "running": {f"g1-cand#{k}": {"k": k, "pid": pid, "ts": self.clock()}}}))

    def day_over(self, run: Path | None = None) -> None:
        ((run or self.run) / "night-slots.json").write_text(json.dumps({"queue": {}, "running": {}}))

    def cfg(self, **kw) -> None:
        (self.tmp / "fleet").mkdir(parents=True, exist_ok=True)
        (self.tmp / "fleet" / NR.FILE).write_text(json.dumps(kw))

    def cells(self, n: int) -> list[dict]:
        out = []
        for _ in range(n):
            out.append(spec("nominal", self.seed[0]))
            self.seed[0] += 1
        return out

    def job(self, cells, jid, phase="dev-off", split="dev", l2=False, run: Path | None = None, share=None, **kw):
        return {"id": jid, "run_dir": str(run or self.run), "phase": phase, "l2_on": l2, "cells": cells,
                "out_dir": str(self.tmp / "out" / jid), "events_path": str((run or self.run) / "events.jsonl"),
                "candidate": kw.pop("candidate", "c1"), "split": split, "max_attempts": 2, "lab_commit": "cb81121",
                "backend": "isaac", "gpu_kinds": kinds_block(share), "arm": kw.pop("arm", phase), **kw}

    def jr(self, job, ops=None, fleet=None, ledger=None):
        j = lanes.JobRun(job, fleet=fleet or FakeFleet([]), ops=ops or KOps(self.clock), ledger=ledger,
                         sleep=self.tick, now=self.clock)
        j.resume()
        return j

    def rehearsal(self, n: int, jid: str = "lineage-12-g1-cand-rehearse-0a1b2c3d", **kw):
        kw.setdefault("arm", "rehearse-0a1b2c3d-new")
        return self.job(self.cells(n), jid, phase="rehearse", split="train", gpu_kind="4500", night=0,
                        tail_cutoff={"after_s": 600}, **kw)

    @staticmethod
    def held(pool: set, night: bool | None = None) -> int:
        led, _ = lanes.Ledger().snapshot()
        return sum(int(e.get("w", 1)) for e in led["lanes"].values() if e.get("box") in pool
                   and (night is None or NR.night_lane(e) == night))

    @staticmethod
    def boxes_of(*bs) -> dict:
        return {b["id"]: b for b in bs}

    def finish_all(self, ops: KOps) -> None:
        """Every launched fake lane runs its cells to the end on the next probes (the box world moves on)."""
        for _ in range(4):
            with ops.lock:
                for ln in ops.lanes.values():
                    for k in ln["cells"]:
                        ln["started"].setdefault(k, self.clock())
            self.tick()


class Scope(Base):
    def test_scope_lineage_phase_backend_tags(self):
        j = self.job([], "lineage-12-g1-c-dev-off-aaaaaaaa")
        self.assertTrue(NR.in_scope(j, None, None))
        self.assertFalse(NR.in_scope({**j, "phase": "rehearse"}, None, None))                 # a night's own work
        self.assertFalse(NR.in_scope({**j, "run_dir": str(self.tmp / "lineage-11")}, None, None))   # lineage 1-11
        self.assertFalse(NR.in_scope({**j, "run_dir": str(self.tmp / "run")}, None, None))   # smoke / tests
        ref = {**j, "id": "ref-lineage-12-ref-ft-dev-off-abcd1234", "run_dir": "/data/jane-hegemon/reference/runs/lineage-12"}
        self.assertFalse(NR.in_scope(ref, None, None))       # the reference arm without booked boxes: its own work dir
        self.assertIsNone(NR.mark(ref, None, None))           # ... and its ledger entries exactly as before
        self.assertFalse(NR.in_scope({**j, "backend": "mujoco"}, None, None))
        self.assertFalse(NR.in_scope(j, "rehearse-out", None))                                 # scripts/rehearse.py
        self.assertFalse(NR.in_scope(j, None, "ref-r1rs"))                                     # the reference arm
        self.assertTrue(NR.in_scope({**j, "run_dir": str(self.tmp / "lineage-13")}, None, None))

    def test_night_lane_by_job_id(self):
        self.assertTrue(NR.night_lane({"job": "lineage-12-g0-jane-harness-seed-rehearse-3e4ad42c"}))
        self.assertTrue(NR.night_lane({"job": "lineage-12-g1-x-rehearse-3e4ad42c-mj"}))
        self.assertFalse(NR.night_lane({"job": "lineage-12-g1-rehearse-more-dev-off-3e4ad42c"}))   # a slug, not the phase
        self.assertFalse(NR.night_lane({"job": "lineage-12-g0-jane-harness-seed-dev-off-4952de79"}))

    def test_night_mark_wins_over_the_job_id(self):
        """A lineage-12+ runner marks its entries (`night`); an older runner's entry (no mark) is judged by its job id;
        basefill (phase rehearse, arm basefill-*) is not night work; lineages 1-11 get no mark (entries as before)."""
        self.assertFalse(NR.night_lane({"job": "lineage-12-g1-null-rehearse-3e4ad42c", "night": False}))
        self.assertTrue(NR.night_lane({"job": "lineage-12-g1-null-dev-off-3e4ad42c", "night": True}))
        j = self.job([], "lineage-12-g1-null-rehearse-5555aaaa", phase="rehearse", split="train", arm="basefill-gpu4500")
        self.assertFalse(NR.night_job(j))
        self.assertTrue(NR.in_scope(j, None, None))
        self.assertIs(NR.mark(j, None, None), False)
        self.assertIs(NR.mark({**j, "arm": "rehearse-3f92ba6a-old"}, None, None), True)
        self.assertIsNone(NR.mark({**j, "run_dir": str(self.tmp / "lineage-11")}, None, None))
        self.assertIsNone(NR.mark(j, None, "ref-r1rs"))
        ops = KOps(self.clock)
        old = self.jr(self.job(self.cells(1), "lineage-11-g1-c-dev-off-12345678", run=self.tmp / "lineage-11"), ops=ops)
        old.dispatch(self.boxes_of(kbox(1, 2)))
        led, _ = lanes.Ledger().snapshot()
        self.assertEqual([("night" in e) for e in led["lanes"].values()], [False])   # lineage 11: the entry as before

    def test_config_default_file_and_kill_switch(self):
        self.assertEqual(NR.config(self.tmp / "fleet"), {"lanes": 84, "off": False, "why": "", "source": "default"})
        self.cfg(lanes=60, why="x")
        self.assertEqual((NR.config(self.tmp / "fleet")["lanes"], NR.config(self.tmp / "fleet")["off"]), (60, False))
        self.cfg(off=True, why="kill switch")
        self.assertTrue(NR.config(self.tmp / "fleet")["off"])
        self.cfg(lanes=0)
        self.assertTrue(NR.config(self.tmp / "fleet")["off"])
        (self.tmp / "fleet" / NR.FILE).write_text("{not json")
        self.assertEqual(NR.config(self.tmp / "fleet")["lanes"], 84)   # unreadable = the default, never silently off

    def test_in_flight_needs_a_live_holder(self):
        self.assertEqual(NR.nights_in_flight(self.run), [])
        self.night(3)
        self.assertEqual([x["k"] for x in NR.nights_in_flight(self.run)], [3])
        self.night(3, alive=False)
        self.assertEqual(NR.nights_in_flight(self.run), [])
        self.day_over()
        self.assertEqual(NR.nights_in_flight(self.run), [])


class Fleet(Base):
    def pool_fleet(self, n_boxes: int = 4, fit: int = 6, other_kind: int = 0) -> dict:
        bs = [kbox(i, fit) for i in range(1, n_boxes + 1)]
        bs += [kbox(100 + i, 4, "g7e.4xlarge") for i in range(1, other_kind + 1)]
        return self.boxes_of(*bs)

    @staticmethod
    def pool_ids(boxes: dict) -> set:
        return {b for b, x in boxes.items() if x["type"] == "g7.8xlarge"}

    def others(self, n_jobs: int = 4, cells: int = 30, run: Path | None = None) -> list:
        """Non-night jobs of >= 2 rounds: a candidate's speculative pair, the null's dev arm, the champion repeat
        "paired", the other round's (L2-on) day."""
        spf = self.tmp / "spec"
        spf.mkdir(exist_ok=True)
        kinds = [dict(jid="lineage-12-g1-cand-dev-off-11111111", candidate="g1-cand",
                      speculative={"promote_file": str(spf / "promote"), "cancel_file": str(spf / "cancel")}),
                 dict(jid="lineage-12-g1-null-dev-off-22222222", candidate="g1-null"),
                 dict(jid="lineage-12-g0-seed-g1-champ-repeat-off-33333333", candidate="g0-seed",
                      phase="g1-champ-repeat-off"),
                 dict(jid="lineage-12-g1-null-day-44444444", candidate="g1-null", phase="day", split="train", l2=True)]
        out = []
        for kw in kinds[:n_jobs]:
            kw = dict(kw)
            jid = kw.pop("jid")
            out.append(self.jr(self.job(self.cells(cells), jid, run=run, **kw)))
        return out



class S1(Fleet):
    """The pre-registered S1 (a)-(f) (l12-world/exam.md, 06:35Z Nov 30)."""

    # ---------------------------------------------------------------------------------------------- (a)
    def test_a_others_never_hold_more_than_n_minus_r_across_rounds(self):
        """4 non-night jobs of 3 rounds, polled and dispatched in turn over a night: non-night lanes on the night's
        kind never exceed N - R = 24 - 16 = 8, while the cells keep finishing and starting."""
        self.cfg(lanes=16)
        self.night(0)
        boxes = self.pool_fleet()
        pool = self.pool_ids(boxes)
        jobs = self.others()
        peak, launched = 0, 0
        for _ in range(40):
            for j in jobs:
                j.poll(boxes)
                j.dispatch(boxes)
                peak = max(peak, self.held(pool, night=False))
                self.assertLessEqual(self.held(pool, night=False), 24 - 16)
            self.tick()
        launched = sum(len(j.lanes) for j in jobs) + sum(1 for j in jobs for c in j.cells.values() if c["status"] == "done")
        self.assertEqual(peak, 8)
        self.assertGreater(launched, 20)   # throughput continued on the 8 lanes the night leaves

    def test_a_concurrent_reservations_never_overshoot(self):
        """6 jobs, each with its own Ledger instance (separate processes share only the flock'd files), dispatch at the
        same instant: the cap is checked under the ledger lock, so N - R holds exactly."""
        self.cfg(lanes=16)
        self.night(0)
        boxes = self.pool_fleet()
        pool = self.pool_ids(boxes)
        lanes.CELLS_PER_LANE = 1
        jobs = [self.jr(self.job(self.cells(10), f"lineage-12-g1-r{i}-dev-off-{i:08x}", candidate=f"g1-r{i}"),
                        ledger=lanes.Ledger()) for i in range(6)]
        bar = threading.Barrier(len(jobs))
        errs = []

        def go(j):
            try:
                bar.wait()
                j.dispatch(boxes)
            except Exception as e:  # noqa: BLE001
                errs.append(e)
        th = [threading.Thread(target=go, args=(j,)) for j in jobs]
        for t in th:
            t.start()
        for t in th:
            t.join()
        self.assertEqual(errs, [])
        self.assertEqual(self.held(pool, night=False), 8)

    # ---------------------------------------------------------------------------------------------- (b)
    def test_b_rehearsal_dispatches_every_cell_one_per_lane_in_one_pass(self):
        """Lineage 12's fleet (20 x g7.8xlarge x 6 = 120 lanes of the rehearsal kind, 3 x g7e.4xlarge x 4), R = 84: the
        others filled what the reserve leaves before the send; a rehearsal of 84 cells (and one of 70, the g0 night-1
        size) gets all its cells on 84 (70) lanes, one cell per lane, in ONE dispatch, at CELLS_PER_LANE 2."""
        for c in (84, 70):
            with self.subTest(cells=c):
                for p in (self.tmp / "fleet").glob("*.json"):
                    p.unlink()
                self.night(1)
                boxes = self.boxes_of(*[kbox(i, 6) for i in range(1, 21)], *[kbox(100 + i, 4, "g7e.4xlarge")
                                                                             for i in range(1, 4)])
                pool = self.pool_ids(boxes)
                others = self.others(cells=60)
                for _ in range(3):
                    for j in others:
                        j.dispatch(boxes)
                self.assertEqual(self.held(pool, night=False), 120 - 84)
                ops = KOps(self.clock)
                reh = self.jr(self.rehearsal(c, jid=f"lineage-12-g1-cand-rehearse-{c:08x}"), ops=ops)
                reh.dispatch(boxes)
                self.assertEqual(len(ops.launched), c)
                self.assertTrue(all(len(cells) == 1 for _n, _b, cells, _l2 in ops.launched))
                self.assertTrue(all(b in pool for _n, b, _c, _l2 in ops.launched))
                self.assertFalse([k for k, x in reh.cells.items() if x["status"] == "todo"])
                for j in [*others, reh]:   # next subtest: a clean ledger
                    for n in list(j.lanes):
                        lanes.Ledger().release(n)

    def test_b_without_the_reserve_the_g0_failure(self):
        """Control (today's dispatch, kill switch on): the others take every lane during Jane's coding; at the send the
        rehearsal finds none (g0 night 1: ~5 of 132 free)."""
        self.cfg(off=True)
        self.night(1)
        boxes = self.pool_fleet()
        for _ in range(3):
            for j in self.others(cells=30):
                j.dispatch(boxes)
        ops = KOps(self.clock)
        reh = self.jr(self.rehearsal(16), ops=ops)
        reh.dispatch(boxes)
        self.assertEqual(ops.launched, [])

    # ---------------------------------------------------------------------------------------------- (c)
    def test_c_no_night_in_flight_others_fill_every_lane_as_today(self):
        """No night in flight (no slot file, an empty `running`, or a dead holder): the dispatch is today's, launch for
        launch (compared with the kill switch on)."""
        def launches(setup) -> list:
            for p in list((self.tmp / "fleet").glob("*")) + list(self.run.glob("night-slots.json")):
                p.unlink() if p.is_file() else shutil.rmtree(p)
            setup()
            ops = KOps(self.clock)
            j = self.jr(self.job(self.cells(40), f"lineage-12-g1-null-dev-off-{len(seen):08x}"), ops=ops)
            j.dispatch(self.pool_fleet(other_kind=1))
            for n in list(j.lanes):
                lanes.Ledger().release(n)
            return [(b, len(c)) for _n, b, c, _l2 in ops.launched]
        seen: list = []
        self.seed = [960000]
        seen.append(launches(lambda: self.cfg(off=True)))
        for setup in (lambda: None, self.day_over, lambda: self.night(0, alive=False)):
            self.seed = [960000]
            seen.append(launches(setup))
        self.assertTrue(all(s == seen[0] for s in seen))
        self.assertEqual(sum(n for _b, n in seen[0]), 40)
        self.assertEqual(len(seen[0]), 20)   # 40 cells, 2 per lane, every one of the 28 lanes free: 20 lanes

    # ---------------------------------------------------------------------------------------------- (d)
    def test_d_a_reclaim_rederives_the_cap(self):
        """N falls under a running night (boxes reclaimed): the cap follows at the next dispatch, R_eff = min(R, N)."""
        self.cfg(lanes=16)
        self.night(0)
        boxes = self.pool_fleet(6)          # 36 pool lanes: others <= 20
        lanes.CELLS_PER_LANE = 1
        j = self.jr(self.job(self.cells(60), "lineage-12-g1-null-dev-off-55555555"))
        j.dispatch(boxes)
        self.assertEqual((j.nr_ctx["n"], j.nr_ctx["r"], len(j.lanes)), (36, 16, 20))
        small = {b: x for b, x in boxes.items() if b in ("i-1", "i-2", "i-3", "i-4")}   # 2 boxes reclaimed: N 24
        j2 = self.jr(self.job(self.cells(5), "lineage-12-g1-cand-dev-off-66666666"))
        j2.dispatch(small)
        self.assertEqual((j2.nr_ctx["n"], j2.nr_ctx["r"], len(j2.lanes)), (24, 16, 0))   # others already over 8
        tiny = {b: x for b, x in boxes.items() if b == "i-1"}                            # N 6 < R: R_eff 6
        j2.dispatch(tiny)
        self.assertEqual((j2.nr_ctx["n"], j2.nr_ctx["r"], len(j2.lanes)), (6, 6, 0))
        for n in list(j.lanes):            # the first job's cells end; its lanes free on the small fleet
            lanes.Ledger().release(n)
        j2.dispatch(small)
        self.assertEqual(len(j2.lanes), 5)   # 5 cells, room 8

    # ---------------------------------------------------------------------------------------------- (e)
    def test_e_no_running_cell_is_ever_stopped(self):
        """The others fill all 24 lanes before the night; the night starts: every running cell runs to its end (no
        stop, no requeue), no new lane starts until they are down to N - R, and everything finishes."""
        self.cfg(lanes=16)
        boxes = self.pool_fleet()
        pool = self.pool_ids(boxes)
        lanes.CELLS_PER_LANE = 1
        ops = [KOps(self.clock) for _ in range(2)]
        jobs = [self.jr(self.job(self.cells(30), f"lineage-12-g1-x{i}-dev-off-{i + 7:08x}", candidate=f"g1-x{i}"), ops=o)
                for i, o in enumerate(ops)]
        for j in jobs:
            j.dispatch(boxes)
        self.assertEqual(self.held(pool), 24)
        running_at_night = {k for j in jobs for k, c in j.cells.items() if c["status"] == "running"}
        self.night(0)
        n0 = sum(len(o.launched) for o in ops)
        for _ in range(60):
            for j in jobs:
                j.poll(boxes)
                before = sum(len(o.launched) for o in ops)
                j.dispatch(boxes)
                if sum(len(o.launched) for o in ops) > before:   # a new lane under the night: only within N - R
                    self.assertLessEqual(self.held(pool, night=False), 8)
            starts = [n for o in ops for n, *_ in o.launched]
            self.tick()
            if self.held(pool, night=False) <= 8 and sum(len(o.launched) for o in ops) > n0:
                break
        self.assertGreater(sum(len(o.launched) for o in ops), n0)   # the others went on, within the 8 lanes
        self.assertEqual([s for o in ops for s in o.stopped], [])
        self.assertTrue(all(j.cells[k]["status"] == "done" for j in jobs for k in running_at_night if k in j.cells))
        self.assertTrue(all(j.cells[k]["attempts"] <= 1 for j in jobs for k in j.cells))
        self.assertEqual(len(starts), len(set(starts)))
        self.day_over()
        for _ in range(80):
            for j in jobs:
                j.poll(boxes)
                j.dispatch(boxes)
            self.tick()
        self.assertTrue(all(j.done() for j in jobs))
        self.assertEqual([s for o in ops for s in o.stopped], [])

    # ---------------------------------------------------------------------------------------------- (f)
    def test_f_promoted_spec_arm_is_an_ordinary_arm_as_today(self):
        """D64: an unpromoted speculative arm still waits for every waiting job; once promoted it dispatches like any
        ordinary arm (the reserve holds it like every non-night arm, nothing more); outside nights both are today's."""
        spf = self.tmp / "spec"
        spf.mkdir()
        sp = {"promote_file": str(spf / "promote"), "cancel_file": str(spf / "cancel")}
        boxes = self.pool_fleet()
        with lanes.locked_json(lanes.lanes_waiting_path(), {"jobs": {}}) as w:   # another job waits for a lane
            w["jobs"]["lineage-12-g1-null-dev-on-77777777"] = {"ts": self.clock(), "cells": 3, "backend": "isaac"}
        ops = KOps(self.clock)
        s = self.jr(self.job(self.cells(10), "lineage-12-g1-cand-dev-off-88888888", speculative=sp), ops=ops)
        s.dispatch(boxes)
        self.assertEqual(ops.launched, [])                       # speculative: waits, as today
        (spf / "promote").touch()
        s.dispatch(boxes)
        self.assertEqual(len(ops.launched), 10)                  # promoted: an ordinary arm (10 cells, 24 free lanes)
        for n in list(s.lanes):
            lanes.Ledger().release(n)
        self.cfg(lanes=20)
        self.night(0)
        ops2 = KOps(self.clock)
        s2 = self.jr(self.job(self.cells(10), "lineage-12-g1-cand-dev-off-99999999", speculative=sp), ops=ops2)
        s2.dispatch(boxes)
        self.assertEqual(sum(len(c) for *_x, c, _l in ops2.launched), 8)   # held to N - R = 4 lanes (2 cells each)

    def test_f_reference_arm_and_rehearse_py_unchanged(self):
        """The reference arm (JH_REFERENCE_ARM_BOXES) and scripts/rehearse.py (JH_REHEARSE_BOXES) are never held: their
        dispatch with a night in flight is their dispatch without one."""
        boxes = self.pool_fleet()
        for patch in ({"reference_tag": lambda: "ref-r1rs-x"}, {"rehearsal_tag": lambda: "/tmp/rehearse-out"}):
            got = []
            for night in (False, True):
                if night:
                    self.cfg(lanes=20)
                    self.night(0)
                else:
                    self.day_over()
                self.seed = [970000]
                ops = KOps(self.clock)
                with mock.patch.multiple(lanes, **patch):
                    j = self.jr(self.job(self.cells(30), f"lineage-12-ref-dev-off-{len(got):08x}"), ops=ops)
                    j.dispatch(boxes)
                    self.assertIsNone(j.nr_ctx)
                    got.append([(b, len(c)) for _n, b, c, _l in ops.launched])
                    for n in list(j.lanes):
                        lanes.Ledger().release(n)
            self.assertEqual(got[0], got[1])
            self.assertEqual(sum(n for _b, n in got[0]), 30)


class More(Fleet):
    def test_kill_switch_and_operator_lanes(self):
        boxes = self.pool_fleet()
        pool = self.pool_ids(boxes)
        lanes.CELLS_PER_LANE = 1
        self.night(0)
        for cfg, want in (({"off": True}, 24), ({"lanes": 20}, 4), ({"lanes": 100}, 0), ({}, 0)):
            with self.subTest(cfg=cfg):
                (self.tmp / "fleet").mkdir(exist_ok=True)
                (self.tmp / "fleet" / NR.FILE).unlink(missing_ok=True)
                if cfg:
                    self.cfg(**cfg)
                j = self.jr(self.job(self.cells(30), f"lineage-12-g1-k-dev-off-{want:08x}{len(cfg)}"))
                j.dispatch(boxes)
                self.assertEqual(self.held(pool, night=False), want)   # {}: the default 84 > N 24: R_eff 24
                for n in list(j.lanes):
                    lanes.Ledger().release(n)

    def test_other_kind_boxes_stay_open(self):
        """A rehearsal cannot use the other kind's boxes: the reserve leaves them alone (an unrouted day arm fills them)
        while it holds the rehearsal kind; a night whose rehearsal kind is 6000 reserves the 6000 boxes instead."""
        self.cfg(lanes=16)
        self.night(0)
        boxes = self.pool_fleet(other_kind=2)
        lanes.CELLS_PER_LANE = 1
        day = self.jr(self.job(self.cells(40), "lineage-12-g1-null-day-aaaaaaaa", phase="day", split="train", l2=False))
        day.dispatch(boxes)
        on = {b: 0 for b in boxes}
        for ln in day.lanes.values():
            on[ln["box"]] += 1
        self.assertEqual(sum(v for b, v in on.items() if b in self.pool_ids(boxes)), 8)
        self.assertEqual(sum(v for b, v in on.items() if b not in self.pool_ids(boxes)), 8)
        j = self.job([], "lineage-12-g1-c-dev-off-bbbbbbbb")
        j["gpu_kinds"] = {**kinds_block(), "rehearsal": {"6000": [0]}}
        jr = self.jr(j)
        self.assertEqual(jr._night_reserve(boxes)["pool"], sorted(b for b in boxes if b not in self.pool_ids(boxes)))

    def test_s4_records(self):
        """RUN/night-reserve.jsonl: a night job's first dispatch (pool free / night / other at its send) and one `held`
        line per wait of a non-night job; never a line in events.jsonl."""
        self.cfg(lanes=16)
        self.night(0)
        boxes = self.pool_fleet()
        lanes.CELLS_PER_LANE = 1
        j = self.jr(self.job(self.cells(30), "lineage-12-g1-null-dev-off-cccccccc"))
        for _ in range(3):
            j.dispatch(boxes)
        reh = self.jr(self.rehearsal(12))
        reh.dispatch(boxes)
        reh.dispatch(boxes)
        recs = [json.loads(x) for x in (self.run / NR.RECORD).read_text().splitlines()]
        self.assertEqual([r["event"] for r in recs], ["held", "night-dispatch"])
        nd = recs[1]
        self.assertEqual((nd["n_pool"], nd["r"], nd["other_lanes"], nd["night_lanes"], nd["free"], nd["cells"]),
                         (24, 16, 8, 0, 16, 12))
        self.assertEqual((recs[0]["held_back"], recs[0]["r"], recs[0]["n_pool"]), (16, 16, 24))
        evs = (self.run / "events.jsonl").read_text() if (self.run / "events.jsonl").exists() else ""
        self.assertNotIn("night-reserve", evs)
        self.assertNotIn("night-dispatch", evs)

    def test_another_rounds_basefill_is_held_and_counts_as_other(self):
        """The null's basefill (phase rehearse, arm basefill-*) during the candidate's night: held to N - R like any
        other job, its lanes marked night False; the candidate's rehearsal still finds R free lanes at its send."""
        self.cfg(lanes=16)
        self.night(0)
        boxes = self.pool_fleet()
        pool = self.pool_ids(boxes)
        bf = self.jr(self.job(self.cells(60), "lineage-12-g1-null-rehearse-5555aaaa", phase="rehearse", split="train",
                              arm="basefill-gpu4500", gpu_kind="4500", night=0, candidate="g1-null"))
        for _ in range(3):
            bf.dispatch(boxes)
        self.assertEqual(self.held(pool, night=False), 8)
        led, _ = lanes.Ledger().snapshot()
        self.assertTrue(all(e.get("night") is False for e in led["lanes"].values()))
        ops = KOps(self.clock)
        reh = self.jr(self.rehearsal(16), ops=ops)
        reh.dispatch(boxes)
        self.assertEqual(len(ops.launched), 16)
        led, _ = lanes.Ledger().snapshot()
        self.assertEqual(sum(1 for e in led["lanes"].values() if e.get("night") is True), 16)

    def test_tail_duplicates_respect_the_reserve(self):
        """JH_TAIL_DUP: a scored arm's tail duplicate is a non-night lane: none while it would cut into R."""
        self.cfg(lanes=23)
        self.night(0)
        boxes = self.pool_fleet()
        lanes.CELLS_PER_LANE = 1
        ops = KOps(self.clock)
        j = self.jr(self.job(self.cells(1), "lineage-12-g1-null-dev-off-dddddddd"), ops=ops)
        j.dispatch(boxes)
        self.assertEqual(len(j.lanes), 1)   # N - R = 1: the cell runs; nothing left for a duplicate
        j.tail_dups(boxes)
        self.assertEqual(j.dups, {})
        self.cfg(off=True)
        j.tail_dups(boxes)
        self.assertGreater(len(j.dups), 0)  # today's behaviour with the kill switch


class Neutral(Base):
    """Overseer condition 3 / S3: the same cells with and without the reserve give bit-identical results; only start
    times, lanes and boxes move (and the box-rental share of usd, which follows lane time on any two runs)."""

    TIMING = ("box", "box_id", "gpu", "lane_s", "usd", "usd_box")

    def results(self, cells: list[dict]) -> dict:
        out = {}
        for i, c in enumerate(cells):
            k = c["cell_key"]
            seq = [result(valid=(i % 7 != 3), success=(i % 3 != 0), strict=(i % 5 != 0), llm=i % 4, rt=i % 2, wall=100.0 + i)]
            if i % 7 == 3:   # an invalid first attempt is retried once (on another box when one has room)
                seq.append(result(success=(i % 2 == 0), strict=False, llm=1, rt=0, wall=150.0 + i, why=None))
            out[k] = seq
        return out

    def run_world(self, reserve: bool) -> dict:
        lanes.CELLS_PER_LANE = 2
        for p in list(self.tmp.glob("out")) + list(self.tmp.glob("fleet")):
            shutil.rmtree(p, ignore_errors=True)
        (self.run / "night-slots.json").unlink(missing_ok=True)
        if reserve:
            self.cfg(lanes=8)
            self.night(0)
        self.seed = [960000]
        specs = {n: self.cells(18) for n in ("cand-dev-off", "null-dev-off", "repeat-off", "null-day")}
        boxes = self.boxes_of(*[kbox(i, 3) for i in range(1, 5)])   # N 12; reserve on: others <= 4
        jobs = {}
        for name, cells in specs.items():
            ops = KOps(self.clock, results=self.results(cells))
            ph = "day" if name.endswith("day") else "dev-off"
            jobs[name] = self.jr(self.job(cells, f"lineage-12-g1-{name}-{len(jobs):08x}", phase=ph,
                                          split="train" if ph == "day" else "dev"), ops=ops)
        peak = 0
        for _ in range(400):
            for j in jobs.values():
                j.poll(boxes)
                j.dispatch(boxes)
                peak = max(peak, self.held(set(boxes), night=False))
            self.tick()
            if all(j.done() for j in jobs.values()):
                break
        self.assertTrue(all(j.done() for j in jobs.values()))
        self.peak = peak
        if reserve:
            self.assertLessEqual(peak, 4)
        return {n: [j.rows[k] for k in j.order] for n, j in jobs.items()}

    def test_rows_bit_identical_with_and_without_the_reserve(self):
        old = self.run_world(False)
        self.assertGreater(self.peak, 4)   # without the reserve the others use more than N - R: it binds below
        new = self.run_world(True)
        moved = 0
        for name in old:
            self.assertEqual(len(old[name]), len(new[name]))
            for a, b in zip(old[name], new[name]):
                ka = {k: v for k, v in a.items() if k not in self.TIMING}
                kb = {k: v for k, v in b.items() if k not in self.TIMING}
                self.assertEqual(json.dumps(ka, sort_keys=True), json.dumps(kb, sort_keys=True))
                for f in ("valid", "success", "strict", "llm_calls", "realtime_calls", "l1_ms_p95", "wall_s", "attempts",
                          "invalid_reason", "failure_mode", "seed", "scenario", "rep", "cell_key"):
                    self.assertEqual(a.get(f), b.get(f))
                moved += a.get("box") != b.get("box")
        self.assertEqual(set(old), set(new))

    def test_launched_lane_specs_identical(self):
        """What a lane is told to run (its specs, the launch script) does not depend on the reserve."""
        got = []
        boxes = self.boxes_of(kbox(1, 6))
        for reserve in (False, True):
            for p in self.tmp.glob("fleet"):
                shutil.rmtree(p, ignore_errors=True)
            if reserve:
                self.cfg(lanes=2)
                self.night(0)
            else:
                self.day_over()
            self.seed = [960000]
            ops = KOps(self.clock)
            seen = []
            real = ops.launch

            def launch(bx, lane, real=real, seen=seen):
                seen.append((json.dumps(lane["specs"], sort_keys=True),
                             lanes.launch_script(lane).replace(lane["name"], "N").replace(lane["run"], "R")
                             .replace(f":{lane['port']}", ":P").replace(str(lane["port"]), "P")))
                return real(bx, lane)
            ops.launch = launch
            lanes.CELLS_PER_LANE = 1
            j = self.jr(self.job(self.cells(4), "lineage-12-g1-null-dev-off-eeeeeeee"), ops=ops)
            j.dispatch(boxes)
            got.append(sorted(seen))
            for n in list(j.lanes):
                lanes.Ledger().release(n)
        self.assertEqual(len(got[0]), 4)
        self.assertEqual(len(got[1]), 4)   # 6 lanes, R 2: room 4
        self.assertEqual(got[0], got[1])


class RoundNeutral(Base):
    """S3 at the round level: a fake round (stage/round.py do_round + its dev and guard evals; fake nights) whose every
    arm runs through the real lane scheduler (JobRun over the fake fleet), with and without the reserve binding for the
    whole round: identical arms (cells, seeds, reps, results), identical phases; only boxes and lane times move."""

    def setUp(self):
        super().setUp()
        from stage import round as R  # noqa: PLC0415
        from stage.tests.test_speed_round import exam  # noqa: PLC0415
        self.R = R
        self.ex = exam()
        self.p = [mock.patch.object(R, "EXAM", self.ex), mock.patch.object(R, "LIBS", self.tmp / "libs")]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        super().tearDown()

    def via_lanes(self, boxes: dict):
        R = self.R

        def run_cells(run, cand_id, phase, split, cells, lib_pkg, l2_on, cand_dir, fake, out_dir, timeout_s=None,
                      tags=None, skill=None, look=None, job_extra=None):
            lib_sha = lib_pkg.name if not lib_pkg.exists() else R.files_sha(lib_pkg)
            truth = R._fake_rows(cells, cand_id, lib_sha, l2_on, phase)   # what the box world returns for each cell
            specs, results = [], {}
            for c, t in zip(cells, truth):
                sid = c["scenario"]
                key = f"{sid.replace('/', '-').replace(':', '_')}-s{c['seed']}-r{c['rep']}"
                specs.append({"task": sid.split("/")[0], "policy": "scripted", "seed": int(c["seed"]), "chaos": None,
                              "params": {}, "hooks": ["floor.hook:make_hook"], "crystal": {"library": "x", "l2": "off"},
                              "floor": {"scenario": sid, "profile": sid.split("/")[-1], "cell_seed": int(c["seed"])},
                              "cell_key": key, "jh": {"scenario": sid, "rep": int(c["rep"]), "seed": int(c["seed"]),
                                                      "phase": phase, "split": split}})
                results[key] = [result(valid=True, success=t["success"], strict=t["strict"], llm=int(t["llm_calls"]),
                                       rt=int(t["realtime_calls"]), wall=100.0)]
            kw = {**(tags or {}), **(job_extra or {})}
            job = self.job(specs, R.job_id(run, cand_id, phase, cells, lib_pkg, out_dir), phase=phase, split=split,
                           l2=l2_on, run=run, candidate=cand_id, **kw)
            job["out_dir"] = str(out_dir)
            rows = lanes.JobRun(job, fleet=FakeFleet(list(boxes.values())), ops=KOps(self.clock, results=results),
                                sleep=self.tick, now=self.clock).run()
            return [{**c, "phase": phase, **{k: r[k] for k in ("valid", "success", "strict", "llm_calls", "realtime_calls",
                                                                  "box", "lane_s", "attempts")}} for c, r in zip(cells, rows)]
        return run_cells

    def one(self, where: str, reserve: bool) -> dict:
        R = self.R
        run = self.tmp / where / "lineage-12"
        run.mkdir(parents=True)
        for p in self.tmp.glob("fleet"):
            shutil.rmtree(p, ignore_errors=True)
        if reserve:
            self.cfg(lanes=4)
            self.night(0, run=run)   # another round's night in flight for the whole round
        cand = self.tmp / where / "cand"
        (cand / "skills" / "crystallizer").mkdir(parents=True)
        (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        boxes = self.boxes_of(kbox(1, 3), kbox(2, 3))   # N 6; reserve on: non-night jobs <= 2 lanes
        cid = "g1-cand"
        with mock.patch.object(R, "run_cells", self.via_lanes(boxes)):
            st = R.do_round(run, cid, cand, True)
            sf = self.tmp / where / "dev.json"
            sf.write_text(json.dumps({"scenarios": R.known_scenarios("dev"), "reps": self.ex["reps"]}))
            gf = self.tmp / where / "guard.json"
            gf.write_text(json.dumps({"scenarios": R.known_scenarios("guard"), "reps": self.ex["reps"]}))
            dev = R.do_eval(run, cid, cand, "dev", f"g1-{cid}-dev", sf, True)
            guard = R.do_eval(run, cid, cand, "guard", "g1-guard", gf, True)
        rd = run / "rounds" / cid
        arms = {p.name: json.loads(p.read_text()) for p in sorted((rd / "arms").glob("*.json"))
                if not p.name.endswith(".cells.json") and ".discarded-" not in p.name}
        held = [json.loads(x) for x in (run / NR.RECORD).read_text().splitlines()] if (run / NR.RECORD).exists() else []
        return {"state": st, "arms": arms, "dev": dev, "guard": guard, "held": held}

    @staticmethod
    def strip(rows):
        return [{k: v for k, v in r.items() if k not in ("box", "lane_s", "usd", "wall_s")} for r in rows]

    def test_fake_round_identical_with_and_without(self):
        off = self.one("off", False)
        on = self.one("on", True)
        self.assertEqual(off["held"], [])
        self.assertTrue([h for h in on["held"] if h["event"] == "held"])   # the reserve bound during the round
        self.assertEqual(sorted(off["arms"]), sorted(on["arms"]))
        self.assertIn("dev-off.json", off["arms"])
        for name in off["arms"]:
            self.assertEqual(self.strip(off["arms"][name]), self.strip(on["arms"][name]), name)
            self.assertEqual([(r["scenario"], r["rep"], r["seed"]) for r in off["arms"][name]],
                             [(r["scenario"], r["rep"], r["seed"]) for r in on["arms"][name]], name)
        self.assertEqual(json.dumps(off["dev"], sort_keys=True, default=str), json.dumps(on["dev"], sort_keys=True, default=str))
        self.assertEqual(json.dumps(off["guard"], sort_keys=True, default=str),
                         json.dumps(on["guard"], sort_keys=True, default=str))
        self.assertEqual(off["state"]["phases"], on["state"]["phases"])


if __name__ == "__main__":
    unittest.main()
