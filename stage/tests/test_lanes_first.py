"""Job key `lanes_first` (D105, lineage 10+: the champion repeat's arms, exam champion_repeat.lanes = "first"): first among
scored arms. Order: a night's rehearsal, the first job, the other scored arms, a speculative arm. Bounded (YIELD_MAX_S),
no preemption, off without the key. Fake fleet + fake box ops (stage/tests/test_lanes.py); no network, no ssh."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import lanes
from stage.tests.test_lanes import FakeFleet, FakeOps, box, spec

FLAGS = ("JH_REHEARSAL_FIRST", "JH_TAIL_PACK", "JH_TAIL_DUP", "JH_TIMING_EVENTS", "JH_DEV_SPECULATE", "JH_REHEARSE_BOXES",
         "JH_REHEARSE_OUT", "JH_REFERENCE_ARM_BOXES")


class LanesFirst(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-first-"))
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet"),
                                                "JH_STAGE_DIR": str(self.tmp / "stage")})
        self.env.start()
        for f in FLAGS:
            os.environ.pop(f, None)
        self.t = [1_800_000_000.0]
        self.old_cpl = lanes.CELLS_PER_LANE
        lanes.CELLS_PER_LANE = 1

    def tearDown(self):
        lanes.CELLS_PER_LANE = self.old_cpl
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def clock(self):
        return self.t[0]

    def tick(self, _s):
        self.t[0] += 30

    def job(self, cells, jid="run10-c1-dev-off-abc", phase="dev-off", split="dev", l2=False, **kw):
        return {"id": jid, "run_dir": str(self.tmp / "run"), "phase": phase, "l2_on": l2, "cells": cells,
                "out_dir": str(self.tmp / "out" / jid), "events_path": str(self.tmp / "run" / "events.jsonl"),
                "candidate": "c1", "split": split, "max_attempts": 2, "lab_commit": "cb81121", **kw}

    def jr(self, job, fleet=None, ops=None):
        j = lanes.JobRun(job, fleet=fleet or FakeFleet([]), ops=ops or FakeOps(self.clock), sleep=self.tick, now=self.clock)
        j.resume()
        return j

    def repeat(self, n=3, l2=False, jid="run10-g0seed-g1-champ-repeat-off-x"):
        return self.jr(self.job([spec("nominal", 970000 + i) for i in range(n)], jid=jid, phase="g1-champ-repeat-off",
                                l2=l2, candidate="g0-seed", lanes_first=True))

    def fill(self, box_id="i-1", n=1, l2=False, job="someone-else"):
        led = lanes.Ledger()
        names = [f"jh-x-{box_id}-{i}" for i in range(n)]
        for nm in names:
            led.reserve(job, nm, box_id, l2, 99, ["z"])
        return names

    # ------------------------------------------------------------------ off without the key
    def test_key_absent_no_file_and_old_dispatch(self):
        """No job has the key: first-waiting.json never exists and an arm takes a freed lane at once."""
        b = box(1, 1)
        os.environ["JH_REHEARSAL_FIRST"] = "1"
        names = self.fill()
        a = self.jr(self.job([spec("nominal", 960000 + i) for i in range(2)], jid="run10-c2-dev-off-q"))
        a.dispatch({"i-1": b})                 # full: waits (and marks nothing first)
        lanes.Ledger().release(names[0])
        ops = FakeOps(self.clock)
        dev = self.jr(self.job([spec("nominal", 960000)]), ops=ops)
        dev.dispatch({"i-1": b})
        self.assertEqual(len(ops.launched), 1)
        self.assertFalse(lanes.first_waiting_path().exists())
        self.assertEqual(lanes.firsts_waiting("isaac", self.clock(), True), [])

    def test_key_adds_nothing_to_the_lane_or_its_specs(self):
        """The key is scheduling only: the launched lane (specs, script) is identical with and without it."""
        b = box(1, 1)
        got = []
        for extra in ({}, {"lanes_first": True}):
            ops = FakeOps(self.clock)
            seen = {}
            real = ops.launch

            def launch(bx, lane, real=real, seen=seen):
                seen["lane"] = {k: v for k, v in lane.items() if k not in ("name", "run", "port")}
                seen["script"] = lanes.launch_script(lane).replace(lane["name"], "N").replace(lane["run"], "R")
                return real(bx, lane)
            ops.launch = launch
            j = self.jr(self.job([spec("nominal", 960000)], jid=f"run10-x-{len(got)}", **extra), ops=ops)
            j.dispatch({"i-1": b})
            got.append(seen)
            for n in list(j.lanes):
                lanes.Ledger().release(n)
        self.assertEqual(got[0]["lane"], got[1]["lane"])
        self.assertEqual(json.dumps(got[0]["lane"]["specs"], sort_keys=True), json.dumps(got[1]["lane"]["specs"], sort_keys=True))

    # ------------------------------------------------------------------ the first job marks itself
    def test_first_job_marks_lanes_then_clears(self):
        b = box(1, 1)
        names = self.fill()
        rep = self.repeat(n=1)
        rep.dispatch({"i-1": b})
        self.assertEqual(lanes.firsts_waiting("isaac", self.clock(), False), [rep.id])
        e = json.loads(lanes.first_waiting_path().read_text())["jobs"][rep.id]
        self.assertEqual((e["why"], e["scope"], e["backend"], e["cells"]), ("lanes", "", "isaac", 1))
        self.assertEqual(lanes.firsts_waiting("mujoco", self.clock(), False), [])
        lanes.Ledger().release(names[0])
        rep.dispatch({"i-1": b})
        self.assertEqual(len(rep.lanes), 1)
        self.assertEqual(lanes.firsts_waiting("isaac", self.clock(), True), [])

    def test_first_job_marks_l2cap_only_l2on_arms_yield(self):
        b = box(1, 4)
        led = lanes.Ledger(cap=1)
        led.reserve("other", "jh-l2-1", "i-2", True, 9, ["z"])        # the one L2-on slot is held elsewhere
        rep = lanes.JobRun(self.job([spec("nominal", 970000)], jid="rep-on", phase="g1-champ-repeat-on", l2=True,
                                    lanes_first=True), fleet=FakeFleet([]), ops=FakeOps(self.clock), ledger=led,
                           sleep=self.tick, now=self.clock)
        rep.resume()
        rep.dispatch({"i-1": b})
        self.assertEqual(rep.lanes, {})
        self.assertEqual(json.loads(lanes.first_waiting_path().read_text())["jobs"]["rep-on"]["why"], "l2cap")
        self.assertEqual(lanes.firsts_waiting("isaac", self.clock(), l2_on=True), ["rep-on"])
        self.assertEqual(lanes.firsts_waiting("isaac", self.clock(), l2_on=False), [])
        led.release("jh-l2-1")                                          # an L2-on slot frees
        on_ops, off_ops = FakeOps(self.clock), FakeOps(self.clock)
        on = lanes.JobRun(self.job([spec("nominal", 960000)], jid="c1-on", phase="dev-on", l2=True), fleet=FakeFleet([]),
                          ops=on_ops, ledger=led, sleep=self.tick, now=self.clock)
        off = lanes.JobRun(self.job([spec("nominal", 960001)], jid="c1-off"), fleet=FakeFleet([]), ops=off_ops, ledger=led,
                           sleep=self.tick, now=self.clock)
        on.resume(), off.resume()
        on.dispatch({"i-1": b})
        off.dispatch({"i-1": b})
        self.assertEqual(on_ops.launched, [])                             # the L2-on candidate arm leaves the slot
        self.assertEqual(len(off_ops.launched), 1)                        # an L2-off arm needs no slot: not held back
        rep.dispatch({"i-1": b})
        self.assertEqual(len(rep.lanes), 1)                               # the repeat takes the slot

    # ------------------------------------------------------------------ ordinary scored arms yield, bounded
    def test_scored_arm_yields_freed_lanes_at_most_90_s(self):
        b = box(1, 1)
        names = self.fill()
        rep = self.repeat()
        rep.dispatch({"i-1": b})                                          # marks itself waiting
        lanes.Ledger().release(names[0])                                  # a lane frees
        ops = FakeOps(self.clock)
        dev = self.jr(self.job([spec("nominal", 960000)]), ops=ops)
        dev.dispatch({"i-1": b})
        self.assertEqual(ops.launched, [])                                # left to the champion repeat
        for _ in range(3):                                                # 30, 60, 90 s: still left (mark refreshed)
            self.t[0] += 30
            rep._mark_first(3)
            dev.dispatch({"i-1": b})
            self.assertEqual(ops.launched, [], self.t[0])
        self.t[0] += 1                                                    # 91 s: the repeat evidently cannot use it
        rep._mark_first(3)
        dev.dispatch({"i-1": b})
        self.assertEqual(len(ops.launched), 1)

    def test_freed_lane_goes_to_the_repeat_not_the_arm(self):
        b = box(1, 1)
        names = self.fill()
        rep = self.repeat()
        rep.dispatch({"i-1": b})
        lanes.Ledger().release(names[0])
        ops = FakeOps(self.clock)
        dev = self.jr(self.job([spec("nominal", 960000)]), ops=ops)
        dev.dispatch({"i-1": b})                                          # the arm polls first: yields
        rep.dispatch({"i-1": b})                                          # the repeat takes it
        self.assertEqual(len(rep.lanes), 1)
        self.assertEqual(ops.launched, [])
        dev.dispatch({"i-1": b})                                          # box full again: the arm just waits
        self.assertEqual(ops.launched, [])
        self.assertIsNone(dev.first_since)

    def test_stale_other_backend_other_scope_marks_ignored(self):
        b = box(1, 1)
        with lanes.locked_json(lanes.first_waiting_path(), {"jobs": {}}) as w:
            w["jobs"]["old"] = {"ts": self.clock() - 600, "cells": 3, "backend": "isaac", "why": "lanes", "scope": ""}
            w["jobs"]["mj"] = {"ts": self.clock(), "cells": 3, "backend": "mujoco", "why": "lanes", "scope": ""}
            w["jobs"]["dry"] = {"ts": self.clock(), "cells": 3, "backend": "isaac", "why": "lanes", "scope": "/x/rehearsal"}
        ops = FakeOps(self.clock)
        dev = self.jr(self.job([spec("nominal", 960000)]), ops=ops)
        dev.dispatch({"i-1": b})
        self.assertEqual(len(ops.launched), 1)

    def test_day_rehearsal_and_first_jobs_never_yield_to_a_first_mark(self):
        b = box(1, 3)
        with lanes.locked_json(lanes.first_waiting_path(), {"jobs": {}}) as w:
            w["jobs"]["another-first"] = {"ts": self.clock(), "cells": 3, "backend": "isaac", "why": "lanes", "scope": ""}
        for jid, phase, split, extra in (("d", "day", "train", {}), ("r", "rehearse", "train", {}),
                                         ("f", "g1-champ-repeat-on", "dev", {"lanes_first": True})):
            ops = FakeOps(self.clock)
            j = self.jr(self.job([spec("nominal", 940100)], jid=jid, phase=phase, split=split, **extra), ops=ops)
            j.dispatch({"i-1": b})
            self.assertEqual(len(ops.launched), 1, phase)

    def test_guard_and_heldout_arms_yield_too(self):
        b = box(1, 2)
        with lanes.locked_json(lanes.first_waiting_path(), {"jobs": {}}) as w:
            w["jobs"]["rep"] = {"ts": self.clock(), "cells": 3, "backend": "isaac", "why": "lanes", "scope": ""}
        for split in ("guard", "heldout"):
            ops = FakeOps(self.clock)
            j = self.jr(self.job([spec("nominal", 961000)], jid=f"x-{split}", phase=split, split=split), ops=ops)
            j.dispatch({"i-1": b})
            self.assertEqual(ops.launched, [], split)

    # ------------------------------------------------------------------ rehearsal ahead, speculative last
    def test_rehearsal_stays_ahead_of_the_repeat(self):
        """A night's rehearsal waits: the repeat yields to it (as any scored arm), keeps its own mark fresh, so the
        other arms yield as well; the rehearsal never yields to the repeat."""
        os.environ["JH_REHEARSAL_FIRST"] = "1"
        b = box(1, 1)
        with lanes.locked_json(lanes.waiting_path(), {"jobs": {}}) as w:
            w["jobs"]["run10-c3-rehearse-b"] = {"ts": self.clock(), "cells": 3, "backend": "isaac"}
        rops = FakeOps(self.clock)
        rep = self.jr(self.job([spec("nominal", 970000)], jid="rep", phase="g1-champ-repeat-off", lanes_first=True), ops=rops)
        rep.dispatch({"i-1": b})
        self.assertEqual(rops.launched, [])                               # behind the night
        self.assertEqual(lanes.firsts_waiting("isaac", self.clock(), False), ["rep"])
        dops = FakeOps(self.clock)
        dev = self.jr(self.job([spec("nominal", 960000)]), ops=dops)
        dev.dispatch({"i-1": b})
        self.assertEqual(dops.launched, [])                               # behind both
        hops = FakeOps(self.clock)
        reh = self.jr(self.job([spec("nominal", 940100)], jid="run10-c3-rehearse-b", phase="rehearse", split="train"),
                      ops=hops)
        reh.dispatch({"i-1": b})
        self.assertEqual(len(hops.launched), 1)                           # the night takes it

    def test_speculative_still_last(self):
        os.environ["JH_DEV_SPECULATE"] = "1"
        b = box(1, 1)
        names = self.fill()
        rep = self.repeat(n=1)
        rep.dispatch({"i-1": b})                                          # waits: in lanes-waiting.json too
        self.assertIn(rep.id, lanes.jobs_waiting("isaac", self.clock()))
        lanes.Ledger().release(names[0])
        sops = FakeOps(self.clock)
        sp = self.jr(self.job([spec("nominal", 960000)], jid="spec-dev-off-x",
                              speculative={"promote_file": str(self.tmp / "p"), "cancel_file": str(self.tmp / "c")}), ops=sops)
        sp.dispatch({"i-1": b})
        self.assertEqual(sops.launched, [])
        self.t[0] += 200                                                  # even past the 90 s bound: it waits for every job
        rep._mark_waiting(1)
        sp.dispatch({"i-1": b})
        self.assertEqual(sops.launched, [])

    # ------------------------------------------------------------------ no preemption, no duplicates, whole run
    def test_no_preemption_of_a_running_cell(self):
        b = box(1, 1)
        ops = FakeOps(self.clock)
        dev = self.jr(self.job([spec("nominal", 960000), spec("nominal", 960001)]), ops=ops)
        dev.dispatch({"i-1": b})
        self.assertEqual(len(dev.lanes), 1)
        rep = self.repeat(n=1)
        rep.dispatch({"i-1": b})                                          # waits; the arm's lane keeps running
        self.assertEqual(ops.stopped, [])
        dev.poll({"i-1": b})
        self.assertEqual(len(dev.lanes), 1)

    def test_no_tail_duplicate_while_the_repeat_waits(self):
        os.environ["JH_TAIL_DUP"] = "1"
        fleet, ops = FakeFleet([box(1, 1), box(2, 1)]), FakeOps(self.clock)
        boxes = {x["id"]: x for x in fleet.boxes()}
        dev = self.jr(self.job([spec("nominal", 960000)]), fleet=fleet, ops=ops)
        dev.dispatch(boxes)
        dev.poll(boxes)
        with lanes.locked_json(lanes.first_waiting_path(), {"jobs": {}}) as w:
            w["jobs"]["rep"] = {"ts": self.clock(), "cells": 3, "backend": "isaac", "why": "lanes", "scope": ""}
        dev.tail_dups(boxes)
        self.assertEqual(dev.dups, {})
        lanes.first_waiting_path().unlink()
        dev.tail_dups(boxes)
        self.assertEqual(len(dev.dups), 1)

    def test_whole_job_runs_and_leaves_no_mark(self):
        fleet, ops = FakeFleet([box(1, 1)]), FakeOps(self.clock)
        names = self.fill()
        rep = lanes.JobRun(self.job([spec("nominal", 970000 + i) for i in range(2)], jid="rep", lanes_first=True),
                           fleet=fleet, ops=ops, sleep=lambda s: (self.tick(s), self.t[0] > 1_800_000_100
                                                                   and lanes.Ledger().release(names[0])), now=self.clock)
        rows = rep.run()
        self.assertTrue(all(r["valid"] for r in rows))
        self.assertEqual(json.loads(lanes.first_waiting_path().read_text())["jobs"], {})

    def test_reference_arm_neither_marks_nor_yields(self):
        b = box(1, 1)
        with mock.patch.object(lanes, "reference_tag", lambda: "refarm:/x"):
            rep = self.repeat(n=1)
            self.assertFalse(rep._first())
            with lanes.locked_json(lanes.first_waiting_path(), {"jobs": {}}) as w:
                w["jobs"]["rep"] = {"ts": self.clock(), "cells": 3, "backend": "isaac", "why": "lanes", "scope": ""}
            dev = self.jr(self.job([spec("nominal", 960000)]))
            self.assertEqual(dev._firsts_ahead(), [])
            self.assertFalse(dev._yield_to_first(1))
        del b


class Simulation(unittest.TestCase):
    """lineages/lineage-10/repeat-first-tools/sim.py --small (16 lanes, L2-on cap 8, three candidates' dev arms, the
    champion repeat, a night's rehearsal; the real JobRun dispatch): with the key the repeat finishes before every
    candidate, earlier than without it, and the night is not slowed."""

    def test_small_simulation(self):
        import importlib.util
        path = Path(__file__).resolve().parents[2] / "lineages" / "lineage-10" / "repeat-first-tools" / "sim.py"
        sp = importlib.util.spec_from_file_location("jh_first_sim", path)
        sim = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(sim)
        off, on = sim.simulate(False, small=True), sim.simulate(True, small=True)
        rep_off, rep_on = off["groups"]["repeat"]["end_min"], on["groups"]["repeat"]["end_min"]
        self.assertLess(rep_on, rep_off)
        self.assertTrue(all(rep_on < on["groups"][c]["end_min"] for c in ("cA", "cB", "cC")), on)
        self.assertLessEqual(on["groups"]["night"]["end_min"], off["groups"]["night"]["end_min"] + 1.0)


class RoundLanesFirst(unittest.TestCase):
    """stage.round eval --lanes-first: the re-score's dev arms (off and on, every kept night) get job_extra
    {"lanes_first": True}; without the flag the arm calls are exactly as before (no job_extra)."""

    def _eval(self, lanes_first):
        from stage import round as R
        tmp = Path(tempfile.mkdtemp(prefix="jh-first-round-"))
        try:
            run, cand = tmp / "lineage-t", tmp / "cand"
            (cand / "skills" / "crystallizer").mkdir(parents=True)
            (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
            exam = {**R.EXAM, "nights": 2, "reps": 2, "conditions": ["nominal"], "profiles": ["reg"],
                    "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000, "guard_base": 961000},
                    "seed_scheme": {"kind": "per-cell", "stride": 20}}
            sf = tmp / "scen.json"
            sf.write_text(json.dumps({"scenarios": ["P4a/nominal/reg"], "reps": 2}))
            seen = []
            real = R.arm

            def arm(*a, **kw):
                seen.append((a[3], a[2], kw.get("job_extra")))
                return real(*a, **kw)
            with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "LIBS", tmp / "libs"), \
                    mock.patch.object(R, "arm", arm):
                R.do_round(run, "g0-seed", cand, True)
                seen.clear()
                kw = {"lanes_first": True} if lanes_first else {}
                rows = R.do_eval(run, "g0-seed", cand, "dev", "g1-champ-repeat", sf, True, **kw)
                g = R.do_eval(run, "g0-seed", cand, "guard", "g1-champ-repeat-guard", sf, True)
            return rows, g, seen
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_flag_sets_job_extra_on_the_dev_arms_only(self):
        rows, g, seen = self._eval(True)
        dev = [s for s in seen if s[0] == "dev"]
        self.assertEqual(sorted(p for _, p, _ in dev), ["g1-champ-repeat-off", "g1-champ-repeat-off",
                                                        "g1-champ-repeat-on", "g1-champ-repeat-on"])   # 2 nights
        self.assertTrue(all(x == {"lanes_first": True} for _, _, x in dev))
        self.assertTrue(all(x is None for s, _, x in seen if s == "guard"))
        self.assertTrue(rows and g)

    def test_without_flag_no_job_extra(self):
        rows, _, seen = self._eval(False)
        self.assertTrue(seen and all(x is None for _, _, x in seen))
        rows2, _, _ = self._eval(True)
        strip = lambda rs: [{k: v for k, v in r.items() if k != "runId"} for r in rs]  # noqa: E731
        self.assertEqual(json.dumps(strip(rows), sort_keys=True), json.dumps(strip(rows2), sort_keys=True))

    def test_cli_flag(self):
        from stage import round as R
        got = {}
        with mock.patch.object(R, "do_eval", lambda *a, **kw: got.update(a=a, kw=kw) or []), \
                mock.patch("builtins.print"):
            R.main(["eval", "--run", "/tmp/x", "--cand-id", "c", "--cand-dir", "/tmp/c", "--split", "dev", "--tag", "t",
                    "--scenarios", "/tmp/s", "--fake", "--lanes-first"])
            self.assertEqual(got["kw"], {"lanes_first": True})
            R.main(["eval", "--run", "/tmp/x", "--cand-id", "c", "--cand-dir", "/tmp/c", "--split", "dev", "--tag", "t",
                    "--scenarios", "/tmp/s", "--fake"])
            self.assertEqual(got["kw"], {})


class RunCellsJobKey(unittest.TestCase):
    def test_job_extra_reaches_the_lane_job(self):
        """The real path: run_cells puts job_extra on the lane job (as D64's `speculative`), nothing in the specs."""
        from stage import round as R
        jobs = []
        compiled = [spec("nominal", 960000)]
        with mock.patch("stage.lanes.run_job", lambda job: jobs.append(job) or []), \
                mock.patch("stage.exam.compile_cells", lambda **kw: [dict(x) for x in compiled]), \
                mock.patch.object(R, "boot_check", lambda job, rows: rows):
            for extra in ({}, {"job_extra": {"lanes_first": True}}):
                R.run_cells(Path("/tmp/jh-first-x"), "c", "g1-champ-repeat-off", "dev",
                            [{"scenario": "P4a/nominal/reg", "rep": 0, "seed": 960000}], Path("/tmp/jh-first-lib"),
                            False, None, False, Path("/tmp/jh-first-x/out"), **extra)
        self.assertEqual(len(jobs), 2)
        self.assertNotIn("lanes_first", jobs[0])
        self.assertTrue(jobs[1]["lanes_first"])
        self.assertEqual(json.dumps(jobs[0]["cells"], sort_keys=True), json.dumps(jobs[1]["cells"], sort_keys=True))


if __name__ == "__main__":
    unittest.main()
