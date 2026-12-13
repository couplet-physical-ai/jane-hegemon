"""The night reserve at the handover between two serial nights (jh-l12-handover, Dec 1; stage/nightreserve.py,
stage/lanes.py, stage/round.py night_slot): lineage 12 runs one night at a time (RUN/capacity.json nights_max 1), the
candidate's and the null's nights in one queue (RUN/night-slots.json). When night j ends, night_slot frees its slot and
the next queued night takes it at its own next poll, up to SLOT_POLL_S (30 s) later. With the reserve keyed on `running`
alone, nothing is in flight in that gap: a waiting non-night job dispatching then takes the lanes night j's rehearsal
just freed (2 cells per lane, ~30 min), and the next night's first send finds more than N - R non-night lanes busy
(S4 (i) MISS). The reserve must hold for the whole nights phase: while a night of the run is queued for a slot too.

Real night_slot (threads, its poll sleep gated per thread so the gap is deterministic), real lane scheduler (JobRun over
the fake fleet of stage/tests/test_lanes.py), the real S4 report (scripts/night_reserve_report.py). No network, no ssh,
no simulation."""
from __future__ import annotations

import json
import os
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from stage import lanes
from stage import nightreserve as NR
from stage.tests.test_night_reserve import Fleet, KOps, kbox, kinds_block

import importlib.util

_spec = importlib.util.spec_from_file_location(
    "night_reserve_report", Path(__file__).resolve().parents[2] / "scripts" / "night_reserve_report.py")
REPORT = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(REPORT)

R84 = 84


class SlotWorld(Fleet):
    """Lineage 12's live shape: 20 x g7.8xlarge x 6 = 120 lanes of the rehearsal kind (4500) + 3 x g7e.4xlarge x 4,
    R = 84 (the default: no fleet/night-reserve.json), N - R = 36, nights_max 1, devbox slice (as the live rounds)."""

    def setUp(self):
        super().setUp()
        from stage import round as R  # noqa: PLC0415
        self.R = R
        for k in ("JH_NIGHT_REMOTE", "JH_NIGHT_SLOT_POLL_S"):
            os.environ.pop(k, None)
        os.environ.update({"JH_NIGHT_SLOTS": "1", "JH_NIGHT_SLICE": "jh-lineage-12.slice"})
        (self.run / "capacity.json").write_text(json.dumps({"nights_max": 1}))
        self.gates: dict[str, threading.Semaphore] = {}
        real = time

        def gated_sleep(_s):   # night_slot's poll sleep: a queued night polls again only when the test lets it
            g = self.gates.get(threading.current_thread().name)
            if g is None:
                real.sleep(0.01)
                return
            if not g.acquire(timeout=20):
                raise RuntimeError("gate never opened")
        fake_time = types.SimpleNamespace(**{n: getattr(real, n) for n in dir(real) if not n.startswith("_")})
        fake_time.sleep = gated_sleep
        self.p = mock.patch.object(R, "time", fake_time)
        self.p.start()
        self.threads: list[threading.Thread] = []
        self.states: list[dict] = []
        self.boxes = self.boxes_of(*[kbox(i, 6) for i in range(1, 21)],
                                   *[kbox(100 + i, 4, "g7e.4xlarge") for i in range(1, 4)])
        self.pool = self.pool_ids(self.boxes)

    def tearDown(self):
        for st in self.states:
            st["leave"].set()
        for g in self.gates.values():
            for _ in range(50):
                g.release()
        for t in self.threads:
            t.join(timeout=10)
        self.p.stop()
        super().tearDown()

    # ------------------------------------------------------------------ nights through the real night_slot
    def slots(self) -> dict:
        try:
            return json.loads((self.run / "night-slots.json").read_text())
        except (OSError, ValueError):
            return {}

    def wait_for(self, pred, what: str) -> None:
        t0 = time.time()
        while not pred():
            if time.time() - t0 > 10:
                self.fail(f"timed out waiting for {what}: {self.slots()}")
            time.sleep(0.01)

    def queued_night(self, cand: str, k: int) -> dict:
        """A night of `cand` that enters night_slot in its own thread (as round.night does, one thread per night) and
        waits there; {entered, leave} events. Its poll sleep is gated: it polls again only on self.poll(key)."""
        key = f"{cand}#{k}"
        st = {"entered": threading.Event(), "leave": threading.Event(), "key": key}
        self.gates[key] = threading.Semaphore(0)

        def body():
            with self.R.night_slot(self.run, cand, k):
                st["entered"].set()
                st["leave"].wait(timeout=30)
        t = threading.Thread(target=body, name=key, daemon=True)
        st["thread"] = t
        self.states.append(st)
        self.threads.append(t)
        t.start()
        return st

    def poll(self, st: dict) -> None:
        """The queued night's next poll (SLOT_POLL_S later in life)."""
        self.gates[st["key"]].release()

    # ------------------------------------------------------------------ lanes
    def waiting_jobs(self) -> list:
        """Non-night work queued during the nights (the pernight hole's case, flag off or on): the null's dev-off and
        the champion repeat "paired", each far more cells than lanes."""
        return [self.jr(self.job(self.cells(600), "lineage-12-g1-null-dev-off-22222222", candidate="g1-null")),
                self.jr(self.job(self.cells(600), "lineage-12-g0-seed-g1-champ-repeat-off-33333333", candidate="g0-seed",
                                 phase="g1-champ-repeat-off"))]

    def send(self, cand: str, k: int, tag: str):
        """Night k's rehearsal send: its first-pass job (84 cells, kind 4500) dispatches once."""
        ops = KOps(self.clock)
        reh = self.jr(self.job(self.cells(R84), f"lineage-12-{cand}-rehearse-{tag}", phase="rehearse", split="train",
                               gpu_kind="4500", night=k, candidate=cand, arm=f"rehearse-{tag}-new",
                               tail_cutoff={"after_s": 600}), ops=ops)
        reh.dispatch(self.boxes)
        return reh, ops

    def night_over(self, reh) -> None:
        """The night's rehearsal finished: its lanes are released (the ~84 the next poll can take)."""
        for n in list(reh.lanes):
            lanes.Ledger().release(n)

    def other(self) -> int:
        return self.held(self.pool, night=False)


class Handover(SlotWorld):
    maxDiff = None

    def test_handover_gap_keeps_the_reserve_two_rounds_one_slot(self):
        """Candidate night 0 -> null night 0 -> candidate night 1 (two rounds, one slot, serial): at each handover the
        waiting non-night jobs poll in the gap (slot freed, next night not yet polled). Non-night lanes on the rehearsal
        kind stay <= N - R = 36 in the gap, every send finds 84 free lanes and dispatches all 84 cells one per lane, and
        the S4 report's (i) passes at every send. After the last night (queue empty) they fill every lane as today."""
        R = self.R
        jobs = self.waiting_jobs()
        a = R.night_slot(self.run, "g1-cand", 0)
        a.__enter__()                                          # candidate night 0 in flight
        b = self.queued_night("g1-null", 0)                    # the null's night 0 waits for the slot
        c = self.queued_night("g1-cand", 1)                    # the candidate's night 1 too
        self.wait_for(lambda: set(self.slots().get("queue", {})) == {"g1-null#0", "g1-cand#1"}, "both nights queued")
        for j in jobs:
            j.dispatch(self.boxes)
        self.assertEqual(self.other(), 120 - R84)              # during a night: the reserve as today
        reh_a, ops_a = self.send("g1-cand", 0, "aaaaaaa0")
        self.assertEqual(len(ops_a.launched), R84)

        # handover 1: candidate night 0 ends, the null's night 0 has not polled yet
        self.night_over(reh_a)
        a.__exit__(None, None, None)
        self.assertEqual(self.slots()["running"], {})          # the gap: no night in flight
        self.assertEqual(set(self.slots()["queue"]), {"g1-null#0", "g1-cand#1"})
        for j in jobs:                                         # a waiting job's 30-s poll lands in the gap
            j.dispatch(self.boxes)
        gap1 = self.other()
        self.poll(b)
        self.assertTrue(b["entered"].wait(10))
        reh_b, ops_b = self.send("g1-null", 0, "bbbbbbb0")
        sent_b = len(ops_b.launched)

        # handover 2: the null's night 0 ends, the candidate's night 1 has not polled yet
        self.night_over(reh_b)
        b["leave"].set()
        b["thread"].join(10)
        self.assertEqual(self.slots()["running"], {})
        self.assertEqual(set(self.slots()["queue"]), {"g1-cand#1"})
        for j in jobs:
            j.dispatch(self.boxes)
        gap2 = self.other()
        self.poll(c)
        self.assertTrue(c["entered"].wait(10))
        reh_c, ops_c = self.send("g1-cand", 1, "ccccccc1")
        sent_c = len(ops_c.launched)

        rows = {x["arm"]: x for x in REPORT.report(self.run)}
        seen = {"non-night lanes after the gap (handover 1, 2)": (gap1, gap2),
                "first-pass cells dispatched at the next send (null n0, cand n1)": (sent_b, sent_c),
                "S4 (i) per send: (other_lanes, N-R, pass)": {a: (x["other_lanes"], x["i_cap"], x["i_pass"])
                                                               for a, x in sorted(rows.items())}}
        want = {"non-night lanes after the gap (handover 1, 2)": (120 - R84, 120 - R84),
                "first-pass cells dispatched at the next send (null n0, cand n1)": (R84, R84),
                "S4 (i) per send: (other_lanes, N-R, pass)": {f"rehearse-{t}-new": (120 - R84, 120 - R84, True)
                                                               for t in ("aaaaaaa0", "bbbbbbb0", "ccccccc1")}}
        self.assertEqual(seen, want)
        self.assertTrue(all(len(cells) == 1 for o in (ops_b, ops_c) for _n, _b, cells, _l2 in o.launched))
        held = [json.loads(x) for x in (self.run / NR.RECORD).read_text().splitlines()
                if json.loads(x).get("event") == "held"]
        self.assertTrue(any(h.get("handover") for h in held))   # the gap's holds are visible in the S4 record

        # the last night of the phase ends: nothing queued -> no reserve, every lane as today
        self.night_over(reh_c)
        c["leave"].set()
        c["thread"].join(10)
        self.assertEqual(self.slots(), {"queue": {}, "running": {}})
        for j in jobs:
            j.dispatch(self.boxes)
        self.assertEqual(self.other(), 120)

    def test_crashed_round_releases_the_reserve(self):
        """A round process that died with its nights queued (or one in flight) holds nothing: its pid is dead, so the
        reserve is off and the waiting jobs fill every lane (the same live-pid test night_slot uses; no lease to wait
        out, nothing to clean by hand)."""
        dead = 2 ** 22 + 12345
        (self.run / "night-slots.json").write_text(json.dumps(
            {"running": {"g1-cand#3": {"k": 3, "pid": dead, "ts": self.clock()}},
             "queue": {"g1-cand#4": {"k": 4, "pid": dead, "ts": self.clock()},
                       "g1-null#1": {"k": 1, "pid": dead, "ts": self.clock()}}}))
        self.assertEqual(NR.nights_reserved(self.run), [])
        for j in self.waiting_jobs():
            j.dispatch(self.boxes)
        self.assertEqual(self.other(), 120)

    def test_queued_alone_holds_running_decides_the_pool(self):
        """While a night is in flight the reserve is exactly today's (its kind's pool only), whatever is queued; only
        with none in flight do the queued nights hold it (their kind's pool). Exam with night 1 rehearsing on 6000."""
        gk = {**kinds_block({"6000": 0.5}), "rehearsal": {"6000": [1]}}
        alive = os.getpid()
        p6000 = {b for b, x in self.boxes.items() if x["type"] == "g7e.4xlarge"}
        (self.run / "night-slots.json").write_text(json.dumps(
            {"running": {"g1-cand#0": {"k": 0, "pid": alive, "ts": self.clock()}},
             "queue": {"g1-cand#1": {"k": 1, "pid": alive, "ts": self.clock()}}}))
        self.assertEqual([(x["key"], x.get("queued", False)) for x in NR.nights_reserved(self.run)], [("g1-cand#0", False)])
        self.cfg(lanes=8)
        j = self.jr(self.job(self.cells(600), "lineage-12-g1-null-dev-off-55555555", candidate="g1-null", gpu_kinds=gk))
        j.dispatch(self.boxes)
        self.assertEqual((self.other(), self.held(p6000, night=False)), (120 - 8, 12))   # 6000 boxes not reserved
        for n in list(j.lanes):
            lanes.Ledger().release(n)
        (self.run / "night-slots.json").write_text(json.dumps(
            {"running": {}, "queue": {"g1-cand#1": {"k": 1, "pid": alive, "ts": self.clock()}}}))
        self.assertEqual([(x["key"], x.get("queued")) for x in NR.nights_reserved(self.run)], [("g1-cand#1", True)])
        self.assertEqual(NR.nights_in_flight(self.run), [])    # in flight: unchanged meaning (running only)
        j2 = self.jr(self.job(self.cells(600), "lineage-12-g1-null-dev-off-66666666", candidate="g1-null", gpu_kinds=gk))
        j2.dispatch(self.boxes)
        self.assertEqual((self.other(), self.held(p6000, night=False)), (120, 12 - 8))   # the queued night's kind held


if __name__ == "__main__":
    unittest.main()
