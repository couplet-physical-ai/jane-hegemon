"""D64 speculative dev (JH_DEV_SPECULATE, lineage 4+). Lane runner: a speculative arm takes only lanes nothing else
wants (one cell per lane, never while another job of its backend waits, never an autoscale request, its started cells
run to their end); its promote file makes it an ordinary arm and its cancel file stops it unread. Round driver (fake
world): one pair per candidate on library_in; the first finished night that kept library_in adopts it; the rows of
every arm, the D28 ruling and the RunScores are exactly what the round produces without the flag."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import lanes
from stage import round as R
from stage.tests.test_lanes import FakeFleet, FakeOps, box, spec

FLAGS = ("JH_REHEARSAL_FIRST", "JH_TAIL_PACK", "JH_TAIL_DUP", "JH_TIMING_EVENTS", "JH_DEV_SPECULATE", "JH_DEV_PER_NIGHT",
         "JH_GUARD_WITH_DEV", "JH_NIGHT_SLOTS", "JH_FAKE_NIGHT_SHIP")


class SpecLanes(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-spec-"))
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet"),
                                                "JH_STAGE_DIR": str(self.tmp / "stage")})
        self.env.start()
        for f in FLAGS:
            os.environ.pop(f, None)
        os.environ["JH_DEV_SPECULATE"] = "1"
        self.t = [1_800_000_000.0]
        self.old_cpl = lanes.CELLS_PER_LANE
        lanes.CELLS_PER_LANE = 2

    def tearDown(self):
        lanes.CELLS_PER_LANE = self.old_cpl
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def clock(self):
        return self.t[0]

    def tick(self, _s):
        self.t[0] += 30

    def job(self, cells, jid="run4-c1-dev-off-spec", phase="dev-off", split="dev", l2=False, spec_=True, **kw):
        j = {"id": jid, "run_dir": str(self.tmp / "run"), "phase": phase, "l2_on": l2, "cells": cells,
             "out_dir": str(self.tmp / "out" / jid), "events_path": str(self.tmp / "run" / "events.jsonl"),
             "candidate": "c1", "split": split, "max_attempts": 2, "lab_commit": "cb81121", **kw}
        if spec_:
            j["speculative"] = {"promote_file": str(self.tmp / "spec" / "promote"),
                                "cancel_file": str(self.tmp / "spec" / "cancel")}
        return j

    def jr(self, job, fleet, ops):
        return lanes.JobRun(job, fleet=fleet, ops=ops, sleep=self.tick, now=self.clock)

    def mark(self, path, jid="run4-c2-rehearse-b", backend="isaac"):
        with lanes.locked_json(path, {"jobs": {}}) as w:
            w["jobs"][jid] = {"ts": self.clock(), "cells": 3, "backend": backend}

    def test_one_cell_per_lane_when_nothing_waits(self):
        ops = FakeOps(self.clock)
        jr = self.jr(self.job([spec("nominal", 960000 + i) for i in range(4)]), FakeFleet([box(1, 4)]), ops)
        jr.resume()
        jr.dispatch({"i-1": box(1, 4)})
        self.assertEqual([len(k) for _, _, k, _ in ops.launched], [1, 1, 1, 1])
        self.assertFalse(lanes.lanes_waiting_path().exists())    # a speculative arm never marks itself waiting

    def test_never_dispatches_while_a_rehearsal_or_any_other_job_waits(self):
        for path, backend, blocks in ((lanes.waiting_path(), "isaac", True), (lanes.lanes_waiting_path(), "isaac", True),
                                      (lanes.lanes_waiting_path(), "mujoco", False)):
            with self.subTest(path=path.name, backend=backend):
                for p in (lanes.waiting_path(), lanes.lanes_waiting_path()):
                    p.unlink(missing_ok=True)
                ops = FakeOps(self.clock)
                jr = self.jr(self.job([spec("nominal", 960000)], jid=f"run4-c1-spec-{backend}-{path.stem}"),
                             FakeFleet([box(1, 2)]), ops)
                jr.resume()
                self.mark(path, backend=backend)
                jr.dispatch({"i-1": box(1, 2)})
                self.assertEqual(len(ops.launched), 0 if blocks else 1)
        # a stale mark (> 90 s) no longer holds it back
        for p in (lanes.waiting_path(), lanes.lanes_waiting_path()):
            p.unlink(missing_ok=True)
        ops = FakeOps(self.clock)
        jr = self.jr(self.job([spec("nominal", 960001)], jid="run4-c1-spec-stale"), FakeFleet([box(1, 2)]), ops)
        jr.resume()
        self.mark(lanes.lanes_waiting_path())
        self.t[0] += lanes.REHEARSAL_WAIT_FRESH_S + 1
        jr.dispatch({"i-1": box(1, 2)})
        self.assertEqual(len(ops.launched), 1)

    def test_other_jobs_mark_lanes_waiting_only_with_the_flag(self):
        led = lanes.Ledger()
        led.reserve("someone-else", "jh-x-001", "i-1", False, 1, ["z"])
        full = box(1, 1)
        dev = self.jr(self.job([spec("nominal", 960000)], jid="run4-c2-dev-off-a", spec_=False), FakeFleet([full]),
                      FakeOps(self.clock))
        dev.resume()
        dev.dispatch({"i-1": full})
        self.assertEqual(lanes.jobs_waiting("isaac", self.clock()), ["run4-c2-dev-off-a"])
        led.release("jh-x-001")
        dev.dispatch({"i-1": full})
        self.assertEqual(lanes.jobs_waiting("isaac", self.clock()), [])
        os.environ.pop("JH_DEV_SPECULATE")
        lanes.lanes_waiting_path().unlink(missing_ok=True)
        led.reserve("someone-else", "jh-x-002", "i-1", False, 1, ["z"])
        dev2 = self.jr(self.job([spec("nominal", 960001)], jid="run4-c2-dev-off-b", spec_=False), FakeFleet([full]),
                       FakeOps(self.clock))
        dev2.resume()
        dev2.dispatch({"i-1": full})
        self.assertFalse(lanes.lanes_waiting_path().exists())     # lineages 1-3: not one byte

    def test_l2_cap_waiter_holds_back_speculation(self):
        lanes.Ledger(cap=1)
        with lanes.locked_json(lanes.l2on_path(), {"cap": 1, "lanes": {}}) as l2:
            l2["cap"] = 1
            l2["lanes"]["someone"] = {"job": "x", "box": "i-9", "ts": 0, "runner": {}}
        on = self.jr(self.job([spec("nominal", 960000)], jid="run4-c2-dev-on-a", phase="dev-on", l2=True, spec_=False),
                     FakeFleet([box(1, 2)]), FakeOps(self.clock))
        on.ledger = lanes.Ledger(cap=1)
        on.resume()
        on.dispatch({"i-1": box(1, 2)})
        self.assertEqual(lanes.jobs_waiting("isaac", self.clock()), ["run4-c2-dev-on-a"])

    def test_no_autoscale_request(self):
        class WantFleet(FakeFleet):
            asked = 0

            def want(self, n):
                WantFleet.asked += 1
                return "x"
        jr = self.jr(self.job([spec("nominal", 960000)]), WantFleet([box(1, 0)]), FakeOps(self.clock))
        jr.resume()
        jr.dispatch({"i-1": box(1, 0)})
        self.assertEqual(WantFleet.asked, 0)
        plain = self.jr(self.job([spec("nominal", 960001)], jid="run4-c1-plain", spec_=False), WantFleet([box(1, 0)]),
                        FakeOps(self.clock))
        plain.resume()
        plain.dispatch({"i-1": box(1, 0)})
        self.assertEqual(WantFleet.asked, 1)

    def test_started_cells_run_to_their_end_when_a_job_starts_waiting(self):
        """No preemption: a killed-and-requeued cell would favour short episodes (episode length correlates with the
        outcome), so a cell the speculative arm started is never stopped by another job's demand."""
        ops = FakeOps(self.clock)
        cells = [spec("nominal", 960000 + i) for i in range(4)]
        jr = self.jr(self.job(cells), FakeFleet([box(1, 2)]), ops)
        jr.resume()
        jr.dispatch({"i-1": box(1, 2)})
        self.assertEqual(len(ops.launched), 2)
        self.mark(lanes.waiting_path())
        rows = None
        for _ in range(6):   # the two started cells finish; nothing new starts while the night waits
            jr.poll({"i-1": box(1, 2)})
            jr.dispatch({"i-1": box(1, 2)})
            self.mark(lanes.waiting_path())
            self.tick(30)
        self.assertEqual(ops.stopped, [])
        self.assertEqual(len(ops.launched), 2)
        self.assertEqual(sum(1 for c in jr.cells.values() if c["status"] == "done"), 2)
        lanes.waiting_path().unlink()
        rows = jr.run()
        self.assertTrue(all(r["valid"] for r in rows))

    def test_promote_makes_it_an_ordinary_arm(self):
        (self.tmp / "spec").mkdir(parents=True)
        (self.tmp / "spec" / "promote").touch()
        ops = FakeOps(self.clock)
        jr = self.jr(self.job([spec("nominal", 960000 + i) for i in range(4)]), FakeFleet([box(1, 2)]), ops)
        jr.resume()
        self.mark(lanes.lanes_waiting_path())
        jr.dispatch({"i-1": box(1, 2)})
        self.assertEqual([len(k) for _, _, k, _ in ops.launched], [2, 2])   # CELLS_PER_LANE, no waiting check

    def test_cancel_stops_lanes_and_reads_nothing(self):
        ops = FakeOps(self.clock)
        cells = [spec("nominal", 960000 + i) for i in range(3)]
        jr = self.jr(self.job(cells), FakeFleet([box(1, 3)]), ops)
        jr.resume()
        jr.dispatch({"i-1": box(1, 3)})
        (self.tmp / "spec").mkdir(parents=True)
        (self.tmp / "spec" / "cancel").touch()
        rows = jr.run()
        self.assertTrue(all(r.get("cutoff") and not r["valid"] for r in rows))
        self.assertEqual(sorted(ops.stopped), sorted(n for n, *_ in ops.launched))
        self.assertEqual(lanes.Ledger().snapshot()[0]["lanes"], {})


def exam() -> dict:
    return {**R.EXAM, "nights": 2, "reps": 2, "conditions": ["nominal", "v1:nudge_ball"], "profiles": ["reg", "hard"],
            "guard_profiles": ["reg"], "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000,
                                                 "guard_base": 961000},
            "seed_scheme": {"kind": "per-cell", "stride": 20}}


def scen(e: dict) -> list[str]:
    return [f"P4a/{c}/{p}" for c in e["conditions"] for p in e["profiles"]]


class SpecRound(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-spec-round-"))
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

    def round_and_dev(self, run: Path, cid: str, cand: Path) -> dict:
        rd = run / "rounds" / cid
        rd.mkdir(parents=True, exist_ok=True)
        st = R.do_round(run, cid, cand, True)
        sf = self.tmp / f"{run.name}-dev.json"
        sf.write_text(json.dumps({"scenarios": scen(self.exam), "reps": self.exam["reps"]}))
        dev = R.do_eval(run, cid, cand, "dev", "g0-dev" if cid.startswith("g0-") else f"g1-{cid}-dev", sf, True)
        arms = {p.name: json.loads(p.read_text()) for p in sorted((rd / "arms").glob("*.json"))}
        ev = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
        return {"state": st, "arms": arms, "dev": dev, "rd": rd, "events": ev}

    @staticmethod
    def strip(rows: list[dict]) -> list[dict]:
        return [{k: v for k, v in r.items() if k not in ("wall_s", "lane_s")} for r in rows]

    def test_rows_identical_flag_on_or_off_whatever_the_nights_ship(self):
        for ship in (None, "", "1", "0"):
            with self.subTest(ship=ship):
                if ship is None:
                    os.environ.pop("JH_FAKE_NIGHT_SHIP", None)
                else:
                    os.environ["JH_FAKE_NIGHT_SHIP"] = ship
                for f in ("JH_DEV_SPECULATE", "JH_DEV_PER_NIGHT"):
                    os.environ.pop(f, None)
                tag = "x" if ship is None else (ship or "none")
                off = self.round_and_dev(self.tmp / f"lineage-off-{tag}", "g0-seed", self.cand(f"c-off-{tag}"))
                os.environ.update(JH_DEV_SPECULATE="1", JH_DEV_PER_NIGHT="1")
                on = self.round_and_dev(self.tmp / f"lineage-on-{tag}", "g0-seed", self.cand(f"c-on-{tag}"))
                self.assertEqual(self.strip(off["dev"]), self.strip(on["dev"]))
                for name in ("dev-off.json", "dev-off-n1.json", "dev-on.json", "dev-on-n1.json"):
                    self.assertEqual(self.strip(off["arms"][name]), self.strip(on["arms"][name]), name)
                self.assertEqual(off["state"]["phases"], on["state"]["phases"])
                self.assertEqual(off["state"]["overhead_usd"], on["state"]["overhead_usd"])
                sp = json.loads((on["rd"] / "spec" / "spec.json").read_text())
                kept = [k for k in (0, 1) if ship is not None and str(k) not in ship.split(",")]
                states = [e["state"] for e in on["events"] if e["event"] == "dev-speculate"]
                if kept:   # the first night that kept library_in adopted the pair; its caches moved there
                    self.assertEqual(sp["state"], "assigned")
                    self.assertIn(sp["night"], kept)
                    self.assertEqual(states, ["started", "adopted"])
                    self.assertFalse((on["rd"] / "arms" / "spec-dev-off.json").exists())
                    self.assertEqual(sorted(p.name for p in (on["rd"] / "arms").glob("spec-*")), [])
                else:      # every night shipped: discarded, kept under another name, never read
                    self.assertEqual(sp["state"], "discarded")
                    self.assertEqual(states, ["started", "discarded"])
                    self.assertEqual(len(list((on["rd"] / "arms").glob("spec-dev-*.discarded-*.json"))), 2)
                    self.assertEqual(sp["cells_done"], len(off["arms"]["dev-off.json"]) + len(off["arms"]["dev-on.json"]))
                self.assertFalse(any(p.name.startswith("dev-off") and "spec" in p.name for p in (on["rd"] / "arms").iterdir()))

    def test_d28_unmeasured_discards_an_adopted_pair(self):
        """The candidate equals the champion in every scored file and its nights kept the champion's library: D28 rules
        it unmeasured (no dev arm at all). The pair a night adopted is discarded unread; flag on or off, the same ruling."""
        res = {}
        for flag in ("0", "1"):
            os.environ.update(JH_DEV_SPECULATE=flag, JH_FAKE_NIGHT_SHIP="")
            run = self.tmp / f"lineage-d28-{flag}"
            champ = self.cand(f"champ-{flag}")
            R.do_round(run, "g0-champ", champ, True)
            (run / "state.json").write_text(json.dumps({"champion": {"id": "g0-champ", "dir": str(champ)}}))
            cand = self.cand(f"same-{flag}")
            res[flag] = R.do_round(run, "g1-same", cand, True)
            ev = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
            states = [e["state"] for e in ev if e["event"] == "dev-speculate" and e["candidate"] == "g1-same"]
            arms = sorted(p.name for p in (run / "rounds" / "g1-same" / "arms").iterdir())
            if flag == "1":
                self.assertEqual(states, ["started", "adopted", "discarded"])
                self.assertEqual(json.loads((run / "rounds/g1-same/spec/spec.json").read_text())["state"], "discarded")
                self.assertEqual([a for a in arms if not a.startswith("day")], sorted(
                    a for a in arms if ".discarded-" in a))
            else:
                self.assertEqual(states, [])
                self.assertEqual([a for a in arms if not a.startswith("day")], [])
        def ruling(st):
            nc = st["no_change"]
            return json.loads(json.dumps(nc).replace("lineage-d28-0", "X").replace("lineage-d28-1", "X")
                              .replace("champ-0", "C").replace("champ-1", "C").replace("same-0", "S").replace("same-1", "S"))
        self.assertTrue(res["1"].get("no_change"))
        self.assertEqual({k: v for k, v in ruling(res["0"]).items() if k != "ts"},
                         {k: v for k, v in ruling(res["1"]).items() if k != "ts"})

    def test_dev_on_keyed_on_the_round_not_the_utc_date(self):
        """Nov 20 (overseer): a speculative dev-on whose cells span a UTC midnight is still used (keyed on the round, as
        the arm it replaces, which has no date gate); the dates are recorded in spec.json. Every row equals the
        flag-off round's."""
        os.environ["JH_FAKE_NIGHT_SHIP"] = ""
        off = self.round_and_dev(self.tmp / "lineage-date-off", "g0-seed", self.cand("c-date-off"))
        os.environ.update(JH_DEV_SPECULATE="1", JH_DEV_PER_NIGHT="1")
        clock = iter([1795046000.0] + [1795046000.0 + 86400] * 1000)   # t0 on Nov 18; everything after on Nov 19
        with mock.patch.object(R, "_now", lambda: next(clock)):
            on = self.round_and_dev(self.tmp / "lineage-date-on", "g0-seed", self.cand("c-date-on"))
        states = [e["state"] for e in on["events"] if e["event"] == "dev-speculate"]
        self.assertEqual(states, ["started", "adopted"])
        self.assertEqual(list((on["rd"] / "arms").glob("spec-*.discarded-*.json")), [])
        spec = json.loads((on["rd"] / "spec" / "spec.json").read_text())
        self.assertEqual(len(spec["dev_on_days"]), 2)
        for name in ("dev-off.json", "dev-off-n1.json", "dev-on.json", "dev-on-n1.json"):
            self.assertEqual(self.strip(off["arms"][name]), self.strip(on["arms"][name]), name)
        self.assertEqual(self.strip(off["dev"]), self.strip(on["dev"]))

    def test_offer_once_and_by_files(self):
        run = self.tmp / "lineage-o"
        rd = run / "rounds" / "c"
        lib = R._fake_base()
        sp = R.Speculation(run, rd, "c", self.cand(), lib, True, [], [], 2)
        (run).mkdir(parents=True, exist_ok=True)
        other = self.tmp / "other-lib"
        shutil.copytree(lib, other)
        (other / "models" / "x.txt").write_text("shipped")
        self.assertFalse(sp.offer(0, other))                 # night 0 shipped: another library
        same = self.tmp / "same-lib"
        shutil.copytree(lib, same)
        self.assertTrue(sp.offer(1, same))                   # night 1 kept library_in's files (another path)
        self.assertFalse(sp.offer(0, same))                  # once
        again = R.Speculation(run, rd, "c", self.cand(), lib, True, [], [], 2)
        self.assertEqual(again.night, 1)                     # a restarted round keeps the assignment
        self.assertFalse(again.offer(0, same))

    def test_a_restart_never_reruns_a_discarded_pair(self):
        os.environ["JH_DEV_SPECULATE"] = "1"
        run = self.tmp / "lineage-r"
        rd = run / "rounds" / "c"
        (rd / "arms").mkdir(parents=True)
        run.mkdir(exist_ok=True)
        lib = R._fake_base()
        sp = R.Speculation(run, rd, "c", self.cand(), lib, True, [], [], 2)
        sp.discard("test")
        self.assertIsNone(R.Speculation.start(run, rd, "c", self.cand(), lib, True, None, [], [], 2))

    def test_stops_once_every_night_shows_its_ship_margin(self):
        """Nov 20 (overseer): the pair stops, discarded unread, once every night's latest finished rehearsal passes
        its ship test (wins - losses >= floor, defer gate not failed); a night that then keeps library_in is not
        offered it (it runs its own pair). Events before the watcher started, other candidates and a failing
        latest rehearsal never stop it."""
        run = self.tmp / "lineage-m"
        rd = run / "rounds" / "c"
        (rd / "arms").mkdir(parents=True)
        lib = R._fake_base()
        evp = run / "events.jsonl"

        def ev(**kw):
            with open(evp, "a") as f:
                f.write(json.dumps({"ts": "x", "event": "rehearsal-finished", "ship_floor": 2, **kw}) + "\n")
        ev(candidate="c", night=0, n=1, wins=9, losses=0)        # an earlier process of this round: ignored
        ev(candidate="c", night=1, n=1, wins=9, losses=0)
        sp = R.Speculation(run, rd, "c", self.cand(), lib, True, [], [], 2)
        sp.watch_from_now()
        self.assertFalse(sp.check_margins())
        ev(candidate="other", night=0, n=1, wins=9, losses=0)
        ev(candidate="c", night=0, n=1, wins=3, losses=0)
        self.assertFalse(sp.check_margins())                     # one night only
        ev(candidate="c", night=1, n=1, wins=3, losses=2)        # margin 1 < 2
        self.assertFalse(sp.check_margins())
        ev(candidate="c", night=1, n=2, wins=7, losses=2, defer={"ok": False})   # defer gate failed
        self.assertFalse(sp.check_margins())
        ev(candidate="c", night=0, n=2, wins=2, losses=1)        # night 0's latest now fails
        ev(candidate="c", night=1, n=3, wins=7, losses=2, defer={"ok": True})
        self.assertFalse(sp.check_margins())
        ev(candidate="c", night=0, n=3, wins=4, losses=1)
        self.assertTrue(sp.check_margins())
        self.assertTrue(sp.closed)
        st = json.loads((rd / "spec" / "spec.json").read_text())
        self.assertEqual(st["state"], "discarded")
        self.assertIn("night 0 4-1, night 1 7-2", st["why"])
        self.assertFalse(sp.offer(0, lib))                       # a night keeping library_in runs its own pair
        evs = [json.loads(x) for x in evp.read_text().splitlines()]
        self.assertEqual([e["state"] for e in evs if e.get("event") == "dev-speculate"], ["early-stop", "discarded"])

    def test_an_adopted_pair_is_never_stopped_by_margins(self):
        run = self.tmp / "lineage-a"
        rd = run / "rounds" / "c"
        (rd / "arms").mkdir(parents=True)
        run.mkdir(exist_ok=True)
        (run / "events.jsonl").write_text("")
        lib = R._fake_base()
        sp = R.Speculation(run, rd, "c", self.cand(), lib, True, [], [], 2)
        sp.watch_from_now()
        same = self.tmp / "same-lib-a"
        shutil.copytree(lib, same)
        self.assertTrue(sp.offer(1, same))
        with open(run / "events.jsonl", "a") as f:
            for k in (0, 1):
                f.write(json.dumps({"event": "rehearsal-finished", "candidate": "c", "night": k, "wins": 9, "losses": 0,
                                    "ship_floor": 2}) + "\n")
        self.assertFalse(sp.check_margins())
        self.assertEqual(sp.night, 1)


if __name__ == "__main__":
    unittest.main()
