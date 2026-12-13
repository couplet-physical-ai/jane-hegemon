"""D63 speed levers in the round driver (lineage 4+): JH_DEV_PER_NIGHT, JH_GUARD_WITH_DEV, JH_NIGHT_SLOTS. Fake world
(no lanes, no LLM). The levers move only WHEN arms and nights start: the arm calls, cells, seeds, libraries and every
row must be exactly what the old round produces."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from stage import round as R

FLAGS = ("JH_DEV_PER_NIGHT", "JH_GUARD_WITH_DEV", "JH_NIGHT_SLOTS", "JH_TIMING_EVENTS")


def exam() -> dict:
    return {**R.EXAM, "nights": 2, "reps": 2, "conditions": ["nominal", "v1:nudge_ball"], "profiles": ["reg", "hard"],
            "guard_profiles": ["reg"], "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000,
                                                 "guard_base": 961000},
            "seed_scheme": {"kind": "per-cell", "stride": 20}}


def scen(e: dict, profiles: str = "profiles") -> list[str]:
    return [f"P4a/{c}/{p}" for c in e["conditions"] for p in e[profiles]]


class SpeedRound(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-speed-round-"))
        self.env = mock.patch.dict(os.environ, {})
        self.env.start()
        for f in FLAGS:
            os.environ.pop(f, None)
        self.exam = exam()
        self.p = [mock.patch.object(R, "EXAM", self.exam), mock.patch.object(R, "LIBS", self.tmp / "libs")]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cand(self, name: str = "cand") -> Path:
        c = self.tmp / name
        (c / "skills" / "crystallizer").mkdir(parents=True, exist_ok=True)
        (c / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        return c

    def round_and_evals(self, run: Path, cid: str, cand: Path, guard_req: bool = False) -> dict:
        rd = run / "rounds" / cid
        rd.mkdir(parents=True, exist_ok=True)
        g = {"scenarios": scen(self.exam, "guard_profiles"), "reps": self.exam["reps"]}
        if guard_req:
            (rd / "g0-guard.scenarios.json").write_text(json.dumps(g))
        st = R.do_round(run, cid, cand, True)
        sf = self.tmp / f"{run.name}-dev.json"
        sf.write_text(json.dumps({"scenarios": scen(self.exam), "reps": self.exam["reps"]}))
        gf = self.tmp / f"{run.name}-guard.json"
        gf.write_text(json.dumps(g))
        dev = R.do_eval(run, cid, cand, "dev", "g0-dev" if cid.startswith("g0-") else f"g1-{cid}-dev", sf, True)
        guard = R.do_eval(run, cid, cand, "guard", "g0-guard", gf, True)
        arms = {p.name: json.loads(p.read_text()) for p in sorted((rd / "arms").glob("*.json"))
                if not p.name.endswith(".cells.json")}
        return {"state": st, "arms": arms, "dev": dev, "guard": guard}

    @staticmethod
    def strip(rows: list[dict]) -> list[dict]:   # cell identity + outcome (fake rows carry no timing)
        return [{k: v for k, v in r.items() if k not in ("wall_s", "lane_s")} for r in rows]

    # ------------------------------------------------------------------ the same rows, flags on or off
    def test_flags_change_no_row(self):
        off = self.round_and_evals(self.tmp / "lineage-a", "g0-seed", self.cand())
        os.environ.update(JH_DEV_PER_NIGHT="1", JH_GUARD_WITH_DEV="1")
        on = self.round_and_evals(self.tmp / "lineage-b", "g0-seed", self.cand(), guard_req=True)
        self.assertEqual(self.strip(off["dev"]), self.strip(on["dev"]))
        self.assertEqual(self.strip(off["guard"]), self.strip(on["guard"]))
        for name in ("dev-off.json", "dev-off-n1.json", "dev-on.json", "dev-on-n1.json", "g0-guard.json", "g0-guard-n1.json"):
            self.assertEqual(self.strip(off["arms"][name]), self.strip(on["arms"][name]), name)
        self.assertEqual(off["state"]["phases"], on["state"]["phases"])
        self.assertEqual(off["state"]["overhead_usd"], on["state"]["overhead_usd"])

    def test_guard_runs_inside_the_round_only_with_flag_and_request(self):
        os.environ["JH_GUARD_WITH_DEV"] = "1"
        run = self.tmp / "lineage-g"
        rd = run / "rounds" / "g0-seed"
        rd.mkdir(parents=True)
        (rd / "g0-guard.scenarios.json").write_text(json.dumps({"scenarios": scen(self.exam, "guard_profiles"),
                                                                "reps": self.exam["reps"]}))
        R.do_round(run, "g0-seed", self.cand(), True)
        self.assertTrue((rd / "arms" / "g0-guard.json").exists())
        self.assertTrue((rd / "arms" / "g0-guard-n1.json").exists())
        self.assertEqual(len(json.loads((rd / "arms" / "g0-guard.json").read_text())), 2 * 2)   # 2 scenarios x 2 reps
        os.environ.pop("JH_GUARD_WITH_DEV")
        run2 = self.tmp / "lineage-h"
        (run2 / "rounds" / "g0-seed").mkdir(parents=True)
        (run2 / "rounds" / "g0-seed" / "g0-guard.scenarios.json").write_text("{}")
        R.do_round(run2, "g0-seed", self.cand(), True)
        self.assertFalse((run2 / "rounds" / "g0-seed" / "arms" / "g0-guard.json").exists())
        os.environ["JH_GUARD_WITH_DEV"] = "1"
        self.assertIsNone(R.guard_prefetch(rd, "g1-other"))     # only gen 0's seed

    def test_early_guard_for_other_cells_is_rerun(self):
        os.environ["JH_GUARD_WITH_DEV"] = "1"
        run = self.tmp / "lineage-s"
        rd = run / "rounds" / "g0-seed"
        rd.mkdir(parents=True)
        (rd / "g0-guard.scenarios.json").write_text(json.dumps({"scenarios": scen(self.exam, "guard_profiles"), "reps": 1}))
        cand = self.cand()
        R.do_round(run, "g0-seed", cand, True)
        self.assertEqual(len(json.loads((rd / "arms" / "g0-guard.json").read_text())), 2)
        gf = self.tmp / "g.json"
        gf.write_text(json.dumps({"scenarios": scen(self.exam, "guard_profiles"), "reps": 2}))
        rows = R.do_eval(run, "g0-seed", cand, "guard", "g0-guard", gf, True)
        self.assertEqual(len(rows), 4)                             # the request's cells, not the early arm's
        self.assertTrue(list((rd / "arms").glob("g0-guard.json.stale-*")))

    # ------------------------------------------------------------------ per-night dev
    def _ordered_round(self, settled: bool) -> list[str]:
        """Night 0 ends at once, night 1 only when night 0's dev arm has started (or after 3 s): the order of calls."""
        os.environ["JH_DEV_PER_NIGHT"] = "1"
        calls: list[str] = []
        dev0 = threading.Event()
        real_night, real_arm = R.night, R.arm

        def night(run, cand_id, cand_dir, lib_in, day_dir, fake, k=0):
            if k == 1:
                dev0.wait(3)
            res = real_night(run, cand_id, cand_dir, lib_in, day_dir, fake, k)
            calls.append(f"night{k}")
            return res

        def arm(run, cand_id, phase, *a, **kw):
            if phase.startswith("dev-"):
                calls.append(f"{phase}-n{kw.get('night')}")
                if kw.get("night") == 0:
                    dev0.set()
            return real_arm(run, cand_id, phase, *a, **kw)
        with mock.patch.object(R, "night", night), mock.patch.object(R, "arm", arm), \
                mock.patch.object(R, "d28_settled", lambda *a: settled):
            R.do_round(self.tmp / f"lineage-o{int(settled)}", "g1-x", self.cand(), True)
        return calls

    def test_night_dev_starts_when_its_night_ends(self):
        calls = self._ordered_round(True)
        self.assertLess(calls.index("dev-off-n0"), calls.index("night1"))
        self.assertLess(calls.index("night1"), calls.index("dev-off-n1"))

    def test_unsettled_d28_waits_for_every_night(self):
        calls = self._ordered_round(False)
        self.assertLess(calls.index("night1"), calls.index("dev-off-n0"))

    def test_d28_settled(self):
        run = self.tmp / "lineage-d"
        cand, champ = self.cand("c"), self.cand("ch")
        lib_a, lib_b = self.tmp / "la", self.tmp / "lb"
        for d, txt in ((lib_a, "a"), (lib_b, "b")):
            (d / "library").mkdir(parents=True)
            (d / "library" / "r.py").write_text(txt)
        self.assertTrue(R.d28_settled(run, "g1-x", cand, lib_a))              # gen 0: no champion yet
        (run / "rounds" / "g0-s").mkdir(parents=True)
        (run / "state.json").write_text(json.dumps({"champion": {"id": "g0-s", "dir": str(champ)}}))
        self.assertTrue(R.d28_settled(run, "g1-x", cand, lib_a))              # the champion has no round record
        (run / "rounds" / "g0-s" / "round.json").write_text(json.dumps({"library_outs": [str(lib_a), str(lib_a)]}))
        self.assertTrue(R.d28_settled(run, "g0-s", cand, lib_a))              # the champion itself
        self.assertFalse(R.d28_settled(run, "g1-x", cand, lib_a))             # same files, a champion library: wait
        self.assertTrue(R.d28_settled(run, "g1-x", cand, lib_b))              # a library the champion never had
        (cand / "settings.json").write_text("{}")
        self.assertTrue(R.d28_settled(run, "g1-x", cand, lib_a))              # a scored file differs
        # whenever it says settled, the end-of-nights ruling is indeed "measure"
        (cand / "settings.json").unlink()
        self.assertIsNone(R.no_change(run, "g1-x", cand, [lib_b, lib_a]))
        self.assertIsNotNone(R.no_change(run, "g1-x", cand, [lib_a, lib_a]))

    # ------------------------------------------------------------------ night slots
    def test_night_slots_cap_and_order(self):
        os.environ["JH_NIGHT_SLOTS"] = "1"
        run = self.tmp / "lineage-n"
        run.mkdir()
        (run / "capacity.json").write_text(json.dumps({"planned_lanes": 8, "nights_max": 1}))
        order: list[str] = []
        lock = threading.Lock()
        hold = threading.Event()

        def go(cid, k, delay):
            time.sleep(delay)
            with R.night_slot(run, cid, k):
                with lock:
                    order.append(f"{cid}#{k}")
                if cid == "a":
                    hold.wait(5)
        with mock.patch.object(R, "SLOT_POLL_S", 0.05):
            th = [threading.Thread(target=go, args=("a", 0, 0)), threading.Thread(target=go, args=("b", 1, 0.2)),
                  threading.Thread(target=go, args=("c", 0, 0.4))]
            [t.start() for t in th]
            time.sleep(0.8)
            self.assertEqual(order, ["a#0"])                                  # one slot: the others queue
            hold.set()
            [t.join(10) for t in th]
        self.assertEqual(order, ["a#0", "c#0", "b#1"])                       # every night 0 before any night 1
        ev = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
        self.assertEqual(sorted(e["candidate"] for e in ev if e["event"] == "night-queued"), ["b", "c"])
        self.assertEqual(sorted(e["candidate"] for e in ev if e["event"] == "night-slot"), ["b", "c"])
        s = json.loads((run / "night-slots.json").read_text())
        self.assertEqual((s["running"], s["queue"]), ({}, {}))

    def test_night_slots_off_without_flag_or_cap(self):
        run = self.tmp / "lineage-m"
        run.mkdir()
        (run / "capacity.json").write_text(json.dumps({"nights_max": 1}))
        with R.night_slot(run, "a", 0), R.night_slot(run, "b", 0):            # no flag: both at once
            pass
        os.environ["JH_NIGHT_SLOTS"] = "1"
        (run / "capacity.json").write_text(json.dumps({"planned_lanes": 48}))
        with R.night_slot(run, "a", 0), R.night_slot(run, "b", 0):            # no nights_max: no cap
            pass
        self.assertFalse((run / "night-slots.json").exists())
        self.assertIsNone(R.night_cap(self.tmp / "nowhere"))

    def test_devbox_cap_two_nights(self):
        """the operator's devbox rule (Nov 20): with nights in the devbox slice, at most DEVBOX_NIGHTS_MAX (2) at once,
        whatever the capacity plan says, flag or not."""
        from unittest import mock
        run = self.tmp / "lineage-dv"
        run.mkdir()
        (run / "capacity.json").write_text(json.dumps({"nights_max": 6}))
        with mock.patch.dict(os.environ, {"JH_NIGHT_SLICE": "jh-lineage-6.slice"}):
            os.environ.pop("JH_NIGHT_SLOTS", None)
            self.assertEqual(R.night_cap(run), 2)
            self.assertEqual(R.night_cap(self.tmp / "nowhere"), 2)
            (run / "capacity.json").write_text(json.dumps({"nights_max": 1}))
            self.assertEqual(R.night_cap(run), 1)
        self.assertEqual(R.night_cap(run), 1)
        (run / "capacity.json").write_text(json.dumps({"nights_max": 6}))
        self.assertEqual(R.night_cap(run), 6)    # off the devbox: the plan's cap

    def test_dead_holder_frees_its_slot(self):
        os.environ["JH_NIGHT_SLOTS"] = "1"
        run = self.tmp / "lineage-p"
        run.mkdir()
        (run / "capacity.json").write_text(json.dumps({"nights_max": 1}))
        (run / "night-slots.json").write_text(json.dumps({"running": {"gone#0": {"k": 0, "ts": 1, "pid": 2 ** 22 + 7}},
                                                          "queue": {}}))
        with mock.patch.object(R, "SLOT_POLL_S", 0.05):
            t0 = time.time()
            with R.night_slot(run, "a", 0):
                pass
            self.assertLess(time.time() - t0, 2)

    def test_dead_thread_entry_in_live_process_is_dropped(self):
        """L14 g1 (Dec 10): a queued night's thread died, its release failed, and its entry (this live pid) held the
        head of the queue forever. An entry of this process whose thread is gone no longer blocks anyone."""
        os.environ["JH_NIGHT_SLOTS"] = "1"
        run = self.tmp / "lineage-dt"
        run.mkdir()
        (run / "capacity.json").write_text(json.dumps({"nights_max": 2}))
        dead = threading.Thread(target=lambda: None)
        dead.start()
        dead.join()
        (run / "night-slots.json").write_text(json.dumps({"running": {}, "queue": {
            "c#2": {"k": 2, "ts": 1, "pid": os.getpid(), "tid": dead.ident}}}))
        with mock.patch.object(R, "SLOT_POLL_S", 0.05):
            t0 = time.time()
            with R.night_slot(run, "c", 3):
                pass
            self.assertLess(time.time() - t0, 2)
        s = json.loads((run / "night-slots.json").read_text())
        self.assertEqual((s["running"], s["queue"]), ({}, {}))

    def test_enospc_keeps_polling_and_release_retries(self):
        """L14 g1: a transient ENOSPC on the slot file must not kill a queued night nor orphan its entry."""
        os.environ["JH_NIGHT_SLOTS"] = "1"
        run = self.tmp / "lineage-ns"
        run.mkdir()
        (run / "capacity.json").write_text(json.dumps({"nights_max": 1}))
        real = R._slots
        fails = {"n": 0}

        import contextlib as _cl

        @_cl.contextmanager
        def flaky(r, name="night-slots.json"):
            with real(r, name) as s:
                yield s
                if fails["n"] < 3:   # the 2nd-4th writes fail (in the poll loop, and in the release)
                    fails["n"] += 1
                    if fails["n"] > 1:
                        raise OSError(28, "No space left on device")
        with mock.patch.object(R, "SLOT_POLL_S", 0.05), mock.patch.object(R, "_slots", flaky):
            with R.night_slot(run, "a", 0):
                pass
        s = json.loads((run / "night-slots.json").read_text())
        self.assertEqual((s["running"], s["queue"]), ({}, {}))
        self.assertGreaterEqual(fails["n"], 3)

    def test_night_result_logs_the_exception(self):
        import concurrent.futures as cf
        logged: list[str] = []
        with mock.patch.object(R, "log", logged.append), cf.ThreadPoolExecutor(1) as ex:
            f = ex.submit(lambda: (_ for _ in ()).throw(OSError(28, "No space left on device")))
            with self.assertRaises(OSError):
                R._night_result("g1-x", 11, f)
        self.assertTrue(any("g1-x #11: ended with OSError" in m for m in logged))


if __name__ == "__main__":
    unittest.main()
