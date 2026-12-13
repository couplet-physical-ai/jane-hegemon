"""Night box hold (jh-l12-nightpack; stage/nightreserve.py module doc) and the operator ceiling on non-night lanes during
nights (fleet/night-reserve.json `lanes` = N - ceiling, the code already live since the reserve landed).

The hold: while the reserve governs a non-night job, that job starts no new lane on a pool box running a fresh night
lane; off unless JH_NIGHT_BOX_HOLD=1 or fleet/night-box-hold.json {"on": true}; {"on": false} wins over the env.
"""
from __future__ import annotations

import json
import os
import time

from stage import lanes
from stage import nightreserve as NR
from stage.tests.test_night_reserve import Fleet

NIGHT_JOB = "lineage-12-g1-cand-rehearse-0a1b2c3d"


class Hold(Fleet):
    def setUp(self):
        super().setUp()
        os.environ.pop(NR.HOLD_ENV, None)
        lanes.CELLS_PER_LANE = 1

    def night_lanes(self, per_box: dict, ts: float | None = None, runner: dict | None = None) -> list[str]:
        """Night lanes in the ledger, as a night job's dispatch leaves them: {box id: lanes}."""
        led, names = lanes.Ledger(), []
        for b, n in per_box.items():
            for i in range(n):
                name = f"night-{b}-{i}"
                self.assertIsNotNone(led.reserve(NIGHT_JOB, name, b, False, 6, [f"c-{b}-{i}"], night=True))
                names.append(name)
        if ts is not None or runner is not None:
            with lanes.locked_json(led.path, led.EMPTY) as d:
                for name in names:
                    if ts is not None:
                        d["lanes"][name]["ts"] = int(ts)
                    if runner is not None:
                        d["lanes"][name]["runner"] = runner
        return names

    def nonnight_on(self, pool: set) -> dict:
        led, _ = lanes.Ledger().snapshot()
        out: dict[str, int] = {}
        for e in led["lanes"].values():
            if e.get("box") in pool and not NR.night_lane(e):
                out[e["box"]] = out.get(e["box"], 0) + 1
        return out

    def hold_file(self, **kw) -> None:
        (self.tmp / "fleet").mkdir(parents=True, exist_ok=True)
        (self.tmp / "fleet" / NR.HOLD_FILE).write_text(json.dumps(kw))

    # ------------------------------------------------------------------------------------------------ the flag
    def test_off_by_default_the_old_dispatch(self):
        """No env, no file: a non-night job takes the free lanes on night boxes exactly as before."""
        self.cfg(lanes=1)   # R 1 of N 24: the reserve leaves room 23, so nothing but the hold could keep a box free
        self.night(0)
        boxes = self.pool_fleet(4)
        pool = self.pool_ids(boxes)
        self.night_lanes({"i-1": 3, "i-2": 3})
        self.assertEqual(NR.hold_config(self.tmp / "fleet"), {"on": False, "source": "default", "why": ""})
        j = self.jr(self.job(self.cells(40), "lineage-12-g1-null-dev-off-22222222"))
        j.dispatch(boxes)
        got = self.nonnight_on(pool)
        self.assertEqual(got.get("i-1"), 3)
        self.assertEqual(got.get("i-2"), 3)
        self.assertEqual(sum(got.values()), 18)   # every free lane: 24 - 6 night lanes
        self.assertNotIn("hold", j.nr_ctx)

    def test_flag_keeps_non_night_lanes_off_night_boxes(self):
        os.environ[NR.HOLD_ENV] = "1"
        self.cfg(lanes=6)   # R 6 of N 24: room 18 for the others, so only the hold decides where they go
        self.night(0)
        boxes = self.pool_fleet(4)
        pool = self.pool_ids(boxes)
        self.night_lanes({"i-1": 3, "i-2": 3})
        j = self.jr(self.job(self.cells(40), "lineage-12-g1-null-dev-off-22222222"))
        j.dispatch(boxes)
        got = self.nonnight_on(pool)
        self.assertEqual(got, {"i-3": 6, "i-4": 6})          # the two night boxes untouched
        self.assertEqual(self.held(pool, night=False), 12)   # <= N - R = 18 (the reserve's count unchanged)
        recs = [json.loads(x) for x in (self.run / NR.RECORD).read_text().splitlines()]
        hold = [r for r in recs if r["event"] == "box-hold"]
        self.assertEqual(len(hold), 1)
        self.assertEqual(hold[0]["lanes"], 6)

    def test_file_switch_wins_over_the_env_without_a_restart(self):
        self.cfg(lanes=1)
        self.night(0)
        boxes = self.pool_fleet(2)
        pool = self.pool_ids(boxes)
        self.night_lanes({"i-1": 2})
        for env, f, want_i1 in (("1", {"on": False}, 4), (None, {"on": True}, 0), ("1", None, 0), (None, None, 4)):
            with self.subTest(env=env, file=f):
                os.environ.pop(NR.HOLD_ENV, None)
                if env:
                    os.environ[NR.HOLD_ENV] = env
                (self.tmp / "fleet" / NR.HOLD_FILE).unlink(missing_ok=True)
                if f is not None:
                    self.hold_file(**f)
                j = self.jr(self.job(self.cells(20), f"lineage-12-g1-k-dev-off-{want_i1:04x}{env or 0}{len(f or {})}00"))
                j.dispatch(boxes)
                self.assertEqual(self.nonnight_on(pool).get("i-1", 0), want_i1)
                for n in list(j.lanes):
                    lanes.Ledger().release(n)

    def test_no_night_reserved_no_hold(self):
        """Night lanes in the ledger but no night of the lineage in flight or queued: no reserve context, no hold."""
        os.environ[NR.HOLD_ENV] = "1"
        self.day_over()
        boxes = self.pool_fleet(2)
        pool = self.pool_ids(boxes)
        self.night_lanes({"i-1": 2})
        j = self.jr(self.job(self.cells(20), "lineage-12-g1-null-dev-off-22222222"))
        j.dispatch(boxes)
        self.assertEqual(self.nonnight_on(pool).get("i-1"), 4)
        self.assertIsNone(j.nr_ctx)

    # --------------------------------------------------------------------------------------------- no deadlock
    def test_waits_only_until_the_night_lanes_on_the_box_end(self):
        """Every non-night box full: the held job waits (no lane on the night box); once that box's night lanes leave the
        ledger it takes the box at its next dispatch."""
        os.environ[NR.HOLD_ENV] = "1"
        self.cfg(lanes=1)
        self.night(0)
        boxes = self.pool_fleet(2)
        pool = self.pool_ids(boxes)
        names = self.night_lanes({"i-1": 1})
        filler = self.jr(self.job(self.cells(6), "lineage-12-g0-seed-g1-champ-repeat-off-33333333",
                                  candidate="g0-seed", phase="g1-champ-repeat-off"))
        filler.dispatch(boxes)
        self.assertEqual(self.nonnight_on(pool), {"i-2": 6})
        j = self.jr(self.job(self.cells(10), "lineage-12-g1-null-dev-off-22222222"))
        j.dispatch(boxes)
        self.assertEqual(len(j.lanes), 0)              # held: i-1 runs a night lane, i-2 is full
        self.assertEqual(j.nh_back, 5)
        for n in names:                                 # the night lane ends (its job releases it)
            lanes.Ledger().release(n)
        j.dispatch(boxes)
        self.assertEqual(self.nonnight_on(pool).get("i-1"), 5)   # R 1: room = 12 - 1 - 6 = 5

    def test_stale_night_lanes_hold_nothing(self):
        os.environ[NR.HOLD_ENV] = "1"
        self.cfg(lanes=1)
        self.night(0)
        boxes = self.pool_fleet(3)
        pool = self.pool_ids(boxes)
        self.night_lanes({"i-1": 1}, ts=time.time() - NR.HOLD_MAX_S - 60)                      # too old
        self.night_lanes({"i-2": 1}, runner={"host": os.uname().nodename, "pid": 2 ** 22 + 7, "start": "1"})  # dead
        self.night_lanes({"i-3": 1})                                                          # fresh: holds
        j = self.jr(self.job(self.cells(30), "lineage-12-g1-null-dev-off-22222222"))
        j.dispatch(boxes)
        got = self.nonnight_on(pool)
        self.assertEqual(got.get("i-1"), 5)
        self.assertEqual(got.get("i-2"), 5)
        self.assertNotIn("i-3", got)

    def test_ledger_refuses_a_racing_lane_on_a_night_box(self):
        """The ledger re-checks under its lock: a night lane that lands on a box after the job's snapshot refuses the
        job's reservation there ("hold"), and only that box is dropped."""
        os.environ[NR.HOLD_ENV] = "1"
        self.cfg(lanes=1)
        self.night(0)
        boxes = self.pool_fleet(2)
        led = lanes.Ledger()
        j = self.jr(self.job(self.cells(30), "lineage-12-g1-null-dev-off-22222222"))
        ctx = j._night_reserve(boxes)
        self.assertTrue(ctx["hold"])
        self.night_lanes({"i-1": 1})
        self.assertIsNone(led.reserve(j.id, "x-1", "i-1", False, 6, ["a"], night_reserve=ctx, night=False))
        self.assertEqual(led.last_refusal(), "hold")
        self.assertIsNotNone(led.reserve(j.id, "x-2", "i-2", False, 6, ["b"], night_reserve=ctx, night=False))

    # ------------------------------------------------------------------------------------------ night unchanged
    def test_night_job_dispatch_identical_with_the_hold(self):
        """The night's own rehearsal is never held: the same lanes on the same boxes with the hold on and off."""
        placed = {}
        for on in ("0", "1"):
            os.environ[NR.HOLD_ENV] = on
            self.night(0)
            boxes = self.pool_fleet(4)
            self.night_lanes({"i-1": 2}) if on == "1" else self.night_lanes({"i-1": 2})
            self.seed[0] = 960000
            r = self.jr(self.rehearsal(16, jid=f"lineage-12-g1-cand-rehearse-0a1b2c3{on}"))
            r.dispatch(boxes)
            placed[on] = sorted((ln["box"], tuple(ln["cells"])) for ln in r.lanes.values())
            led = lanes.Ledger()
            for n in list(lanes.Ledger().snapshot()[0]["lanes"]):
                led.release(n)
        self.assertEqual(placed["0"], placed["1"])
        self.assertEqual(len(placed["1"]), 16)


class Ceiling(Fleet):
    """The no-restart lever: fleet/night-reserve.json {"lanes": N - C} caps non-night lanes on the night's kind at C while
    a night is in flight or queued (re-read at every dispatch by the code that is live now)."""

    def test_ceiling_40_48_56_on_the_live_fleet_shape(self):
        lanes.CELLS_PER_LANE = 1
        boxes = self.pool_fleet(25, other_kind=3)   # 25 x 6 = 150 night-kind lanes, plus 3 x 4 of the other kind
        pool = self.pool_ids(boxes)
        self.night(0)
        for c in (40, 48, 56, 66):
            with self.subTest(ceiling=c):
                self.cfg(lanes=150 - c, why=f"ceiling {c}")
                jobs = self.others(n_jobs=3, cells=60)
                for _ in range(3):
                    for j in jobs:
                        j.dispatch(boxes)
                self.assertEqual(self.held(pool, night=False), c)
                led = lanes.Ledger()
                for n in list(led.snapshot()[0]["lanes"]):
                    led.release(n)

    def test_lowering_the_ceiling_stops_no_running_lane(self):
        lanes.CELLS_PER_LANE = 1
        boxes = self.pool_fleet(4)
        pool = self.pool_ids(boxes)
        self.night(0)
        self.cfg(lanes=8)        # ceiling 16 of N 24
        j = self.jr(self.job(self.cells(40), "lineage-12-g1-null-dev-off-22222222"))
        j.dispatch(boxes)
        self.assertEqual(self.held(pool, night=False), 16)
        self.cfg(lanes=16)       # ceiling 8: the 16 running lanes keep running; no new lane until below 8
        j.dispatch(boxes)
        self.assertEqual(self.held(pool, night=False), 16)
        self.assertEqual(len(j.lanes), 16)
