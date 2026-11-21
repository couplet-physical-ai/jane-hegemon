"""D42 on stage/'s side: a hard-capped night's rehearsal jobs are bounded by the night's deadline, first pass included.

- round.night's rehearse_fn hands the deadline to both first-pass arms (a lineage-2 night: the same two calls as ever);
- arm() turns it into the lane job's timeout_s when the job starts (a shared baseline arm: once it holds the cache lock,
  which it waits for only until the deadline);
- shared_cells never caches a cut row;
- lanes.JobRun.give_up at the job's timeout stops its lanes by their recorded names, releases them, ends the
  unfinished cells invalid and `cutoff` with no retry and closes their open shifts;
- end to end on a fast clock (night.run + the spool + round.night's rehearse_fn + arm + run_cells + lanes.JobRun on
  fake boxes): a rehearsal still running at the night's deadline is cut there, the night ships on the last rehearsal
  that finished, and when run_night returns no rehearsal thread is alive and the lane ledger is empty.
No fleet, no ssh, no network, no model."""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import night.run as NR
import night.spool as NS
from night.tests.test_hard_cap import FastClock, rehearse_threads
from stage import lanes
from stage import round as R
from stage.tests.test_lanes import FakeFleet, FakeOps, box, result, spec
from veil.tests.fixtures import make_day, make_library

REPO = Path(__file__).resolve().parents[2]
L2 = json.loads((REPO / "pack" / "exams" / "lineage-2.json").read_text())
L3 = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-hcs-"))
        self.run_dir = self.tmp / "runs" / "lineage-t"
        self.run_dir.mkdir(parents=True)
        self.cells = [{"scenario": "P4a/nominal/reg", "seed": 940100 + i, "rep": i} for i in range(4)]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class RehearseFn(Tmp):
    """round.night's rehearse_fn: the deadline reaches both first-pass arms only when the night passes one."""

    def calls(self, exam: dict, deadline: float | None) -> list:
        cand = self.tmp / "cand"
        (cand / "skills" / "crystallizer").mkdir(parents=True)
        (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        lib_in = make_library(self.tmp / "base-r1")
        snap = self.tmp / "snap"
        shutil.copytree(lib_in, snap)
        out = []

        def fake_arm(*a, **kw):
            out.append((a, kw))
            return [{**c, "valid": True, "success": True, "strict": True} for c in a[4]]

        def fake_run_night(**kw):
            fn = kw["rehearse_fn"]
            fn(self.cells, str(snap), str(lib_in), **({"deadline": deadline} if deadline is not None else {}))
            return {"library_out": str(lib_in), "shipped": False, "usage": {"output": 5, "messages": 1}}

        with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "LIBS", self.tmp / "libs"), \
                mock.patch.object(R, "arm", fake_arm), mock.patch.object(R, "night_preflight", lambda: None), \
                mock.patch("night.run.run_night", fake_run_night):
            R.night(self.run_dir, "g3-x", cand, lib_in, self.tmp / "day", False, 0)
        self.base_name = f"rehearse-base-{R.files_sha(lib_in)}"
        return out

    def test_first_pass_arms_get_the_deadline(self):
        d = time.time() + 1800
        calls = self.calls(L3, d)
        self.assertEqual(len(calls), 2)
        by = {a[9].rsplit("-", 1)[1]: (a, kw) for a, kw in calls}
        (na, nkw), (oa, okw) = by["new"], by["old"]
        self.assertEqual((nkw, okw), ({"night": 0, "deadline": d}, {"night": 0, "deadline": d}))
        self.assertEqual(oa[10], self.base_name)                 # the old arm still reads the shared baseline cache

    def test_remote_night_lost_reruns_on_the_devbox(self):
        """Remote nights' fallback (overseer, Nov 21): a RemoteError/BoxLost from the night box -> one event, one ledger
        row and the same night from scratch on the devbox (driver force_local) inside a devbox slot; flag off or any
        other error: raised as before."""
        from night.remote import BoxLost
        cand = self.tmp / "cand"
        (cand / "skills" / "crystallizer").mkdir(parents=True)
        (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        lib_in = make_library(self.tmp / "base-r1")
        calls = []

        def fake_run_night(**kw):
            calls.append(kw.get("driver"))
            if len(calls) == 1:
                raise BoxLost("night box i-x lost: no answer for 300 s")
            slots = json.loads((self.run_dir / "devbox-night-slots.json").read_text())
            self.assertEqual(list(slots["running"]), ["g3-x#0"])
            return {"library_out": str(lib_in), "shipped": False, "usage": {"output": 5, "messages": 1}}

        with mock.patch.object(R, "EXAM", L3), mock.patch.object(R, "LIBS", self.tmp / "libs"), \
                mock.patch.object(R, "night_preflight", lambda: None), mock.patch("night.run.run_night", fake_run_night), \
                mock.patch.dict(os.environ, {"JH_NIGHT_REMOTE": "1"}):
            R.night(self.run_dir, "g3-x", cand, lib_in, self.tmp / "day", False, 0)
        self.assertEqual(calls, [None, {"force_local": True}])
        ev = [json.loads(x) for x in (self.run_dir / "events.jsonl").read_text().splitlines()]
        self.assertEqual([e["to"] for e in ev if e["event"] == "night-fallback"], ["devbox"])
        led = [json.loads(x) for x in (self.run_dir / "change-ledger.jsonl").read_text().splitlines()]
        self.assertIn("rerun from scratch on the devbox", led[-1]["summary"])
        self.assertEqual(json.loads((self.run_dir / "devbox-night-slots.json").read_text())["running"], {})
        # flag off: a RemoteError is not caught
        calls.clear()
        (self.run_dir / "rounds" / "g3-x" / "night" / "night.json").unlink()
        with mock.patch.object(R, "EXAM", L3), mock.patch.object(R, "LIBS", self.tmp / "libs"), \
                mock.patch.object(R, "night_preflight", lambda: None), mock.patch("night.run.run_night", fake_run_night), \
                mock.patch.dict(os.environ, {"JH_NIGHT_REMOTE": "0"}):
            with self.assertRaises(BoxLost):
                R.night(self.run_dir, "g3-x", cand, lib_in, self.tmp / "day", False, 0)

    def test_library_no_box_would_install_is_refused_at_once(self):
        """Nov 21: rehearse_fn runs the box-side install checks first; a library no box would install raises the spool's
        SnapshotError (Jane reads "not run: ...") and no arm is submitted."""
        from night.spool import SnapshotError
        from stage import box as B
        out = []

        def bad(_lib):
            raise ValueError("library rehearsal-1: checkpoint files without models/checkpoints.json")

        def refused_night(**kw):
            with self.assertRaises(SnapshotError) as cm:
                kw["rehearse_fn"](self.cells, str(self.tmp / "snap"), str(self.tmp / "base-r1"))
            out.append(str(cm.exception))
            return {"library_out": "", "shipped": False, "usage": {"output": 5, "messages": 1}}

        cand = self.tmp / "cand"
        (cand / "skills" / "crystallizer").mkdir(parents=True)
        (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        lib_in = make_library(self.tmp / "base-r1")
        arms = []
        with mock.patch.object(R, "EXAM", L3), mock.patch.object(R, "LIBS", self.tmp / "libs"), \
                mock.patch.object(R, "arm", lambda *a, **k: arms.append(a)), \
                mock.patch.object(R, "night_preflight", lambda: None), mock.patch.object(B, "check_library", bad), \
                mock.patch("night.run.run_night", refused_night):
            R.night(self.run_dir, "g3-x", cand, lib_in, self.tmp / "day", False, 0)
        self.assertEqual(arms, [])
        self.assertIn("the robot would not load this library", out[0])
        self.assertIn("checkpoints.json", out[0])

    def test_lineage2_calls_unchanged(self):
        for a, kw in self.calls(L2, None):
            self.assertEqual(kw, {"night": 0})


class ArmTimeout(Tmp):
    """arm(deadline=D): the lane job's timeout_s is max(60, D - now) when the job starts; without it, None (as before)."""

    def arm(self, **kw) -> list:
        seen = []

        def fake_run_cells(run, cand_id, phase, split, cells, lib_pkg, l2_on, cand_dir, fake, out_dir, timeout_s=None,
                           tags=None):
            seen.append((out_dir.name, timeout_s))
            return [{**c, "valid": True, "success": True, "strict": True} for c in cells]

        with mock.patch.object(R, "run_cells", fake_run_cells), mock.patch.object(R, "EXAM", L2):
            R.arm(self.run_dir, "c1", "rehearse", "train", self.cells, self.tmp / "lib", False, None, False,
                  "rehearse-t-new", **kw)
            R.arm(self.run_dir, "c1", "rehearse", "train", self.cells, self.tmp / "base", False, None, False,
                  "rehearse-t-old", "rehearse-base-x", **kw)
        return seen

    def test_deadline_becomes_the_job_timeout(self):
        seen = self.arm(deadline=time.time() + 900)
        self.assertEqual([n for n, _ in seen], ["rehearse-t-new", "rehearse-base-x"])
        for _, t in seen:
            self.assertTrue(895 < t <= 900, t)
        shutil.rmtree(self.run_dir)
        self.run_dir.mkdir(parents=True)
        self.assertEqual([t for _, t in self.arm(deadline=time.time() + 5)], [60.0, 60.0])   # the 60 s floor

    def test_without_a_deadline_no_timeout(self):
        self.assertEqual([t for _, t in self.arm()], [None, None])


class SharedCache(Tmp):
    def test_cut_rows_are_never_cached(self):
        def runner(miss):
            return [{**c, "valid": i % 2 == 0, "success": i % 2 == 0, **({} if i % 2 == 0 else
                     {"cutoff": True, "invalid_reason": "job timeout"})} for i, c in enumerate(miss)]

        rows = R.shared_cells(self.run_dir, "rehearse-base-x", self.cells, runner, deadline=time.time() + 600)
        self.assertEqual([bool(r.get("cutoff")) for r in rows], [False, True, False, True])
        cache = json.loads((self.run_dir / "shared" / "rehearse-base-x.json").read_text())
        self.assertEqual(sorted(cache), sorted(R.cell_key(c) for c in self.cells[0::2]))
        # the next rehearsal runs only the two cut cells again
        again = []
        R.shared_cells(self.run_dir, "rehearse-base-x", self.cells,
                       lambda miss: again.extend(miss) or [{**c, "valid": True, "success": True} for c in miss])
        self.assertEqual(again, self.cells[1::2])

    def hold_lock(self, key: str, seconds: float) -> threading.Thread:
        (self.run_dir / "shared").mkdir(parents=True, exist_ok=True)
        ready = threading.Event()

        def hold():
            with open(self.run_dir / "shared" / f"{key}.lock", "w") as lk:
                fcntl.flock(lk, fcntl.LOCK_EX)
                ready.set()
                time.sleep(seconds)

        t = threading.Thread(target=hold, daemon=True)
        t.start()
        ready.wait(5)
        return t

    def test_busy_baseline_ends_cut_at_the_deadline(self):
        """Another night holds the baseline lock (running its own missing cells): this night waits only until its
        deadline, then its missing cells end cut without running; cells already cached are still answered."""
        key = "rehearse-base-x"
        (self.run_dir / "shared").mkdir(parents=True, exist_ok=True)
        (self.run_dir / "shared" / f"{key}.json").write_text(json.dumps(
            {R.cell_key(self.cells[0]): {**self.cells[0], "valid": True, "success": True}}))
        t = self.hold_lock(key, 3.0)
        ran = []
        t0 = time.time()
        rows = R.shared_cells(self.run_dir, key, self.cells, lambda miss: ran.extend(miss) or [], deadline=time.time() + 0.5)
        took = time.time() - t0
        t.join()
        self.assertEqual(ran, [])
        self.assertTrue(0.4 < took < 2.5, took)
        self.assertEqual([(r["valid"], bool(r.get("cutoff"))) for r in rows],
                         [(True, False), (False, True), (False, True), (False, True)])
        self.assertIn("night deadline", rows[1]["invalid_reason"])
        self.assertEqual(len(json.loads((self.run_dir / "shared" / f"{key}.json").read_text())), 1)

    def test_without_a_deadline_the_lock_is_waited_for(self):
        t = self.hold_lock("rehearse-base-y", 0.5)
        rows = R.shared_cells(self.run_dir, "rehearse-base-y", self.cells,
                              lambda miss: [{**c, "valid": True, "success": True} for c in miss])
        t.join()
        self.assertTrue(all(r["valid"] for r in rows))


class GiveUp(unittest.TestCase):
    """lanes.JobRun at its timeout_s (fake fleet, fake clock): as tail_cutoff, never a pattern kill."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-gu-"))
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet"), "JH_STAGE_DIR": str(self.tmp / "stage")})
        self.env.start()
        self.t = [1_800_000_000.0]

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def clock(self):
        return self.t[0]

    def tick(self, s):
        self.t[0] += 60

    def test_timeout_stops_releases_and_cuts(self):
        fleet = FakeFleet([box(1, 10)])
        ops = FakeOps(self.clock)
        cells = [spec("nominal", 940100 + i, rep=i) for i in range(6)]
        stuck = {c["cell_key"] for c in cells[3:]}
        orig = ops.probe

        def probe(b, q):          # the lanes of the last three cells start them and never finish
            out = orig(b, q)
            for name, lr in (out or {}).get("lanes", {}).items():
                ln = ops.lanes.get(name) or {}
                for k in stuck & set(ln.get("cells") or []):
                    ln["done"].pop(k, None)
                    if name not in ops.stopped:
                        ln["alive"] = True
                        lr.update(alive=True, exit=None)
                    (lr.get("cells") or {}).get(k, {}).pop("result", None)
            return out
        ops.probe = probe
        ledger = lanes.Ledger()
        job = {"id": "lineage-t-c1-rehearse-abc", "run_dir": str(self.tmp / "run"), "phase": "rehearse", "l2_on": False,
               "cells": cells, "out_dir": str(self.tmp / "out"), "events_path": str(self.tmp / "run" / "events.jsonl"),
               "candidate": "c1", "split": "train", "max_attempts": 2, "lab_commit": "cb81121", "timeout_s": 900.0,
               "tail_cutoff": {"after_s": 1200}}
        with mock.patch.object(lanes, "CELLS_PER_LANE", 1):
            rows = lanes.run_job(job, fleet=fleet, ops=ops, ledger=ledger, sleep=self.tick, now=self.clock)
        by = {r["cell_key"]: r for r in rows}
        for c in cells[:3]:
            self.assertTrue(by[c["cell_key"]]["valid"] and not by[c["cell_key"]].get("cutoff"))
        for k in stuck:
            self.assertEqual((by[k]["valid"], by[k]["cutoff"], by[k]["invalid_reason"]), (False, True, "job timeout"))
            self.assertEqual(sum(1 for n, _, ks, _ in ops.launched if k in ks), 1)          # no retry
        stuck_lanes = {n for n, _, ks, _ in ops.launched if stuck & set(ks)}
        self.assertTrue(stuck_lanes <= set(ops.stopped))                                   # stopped by recorded name
        led, _ = ledger.snapshot()
        self.assertEqual([n for n, e in led["lanes"].items() if e.get("job") == job["id"]], [])
        evs = [json.loads(x) for x in (self.tmp / "run" / "events.jsonl").read_text().splitlines()]
        closed = [e for e in evs if e["event"] == "shift-scored" and e.get("invalid_reason") == "job timeout"]
        self.assertEqual(sorted(e["cell_key"] for e in closed), sorted(stuck))
        started = {e["shift"] for e in evs if e["event"] == "shift-started"}
        scored = {e["shift"] for e in evs if e["event"] == "shift-scored"}
        self.assertEqual(started - scored, set())                                         # no shift left open


# ---------------------------------------------------------------------------------------------------- end to end
class LibOps:
    """Fake boxes that know which library a lane runs: one cell per probe (start, then result); the lanes of a library
    whose r2.py says SLOW start their cells and never finish. The baseline (no r2.py) does even seeds only."""

    def __init__(self, clock):
        self.clock, self.lanes, self.launched, self.stopped = clock, {}, [], []
        self.lock = threading.Lock()

    def ensure_ready(self, b, job, probe=None):
        return True

    def gpu(self, box_id):
        return "fake"

    def launch(self, b, lane):
        r2 = Path(lane["specs"][0]["crystal"]["library"]) / "library" / "r2.py"
        with self.lock:
            self.lanes[lane["name"]] = {"cells": [s["cell_key"] for s in lane["specs"]], "started": {}, "done": {},
                                        "alive": True, "slow": r2.exists() and "SLOW" in r2.read_text(), "t0": self.clock(),
                                        "new": r2.exists(), "seed": {s["cell_key"]: s["seed"] for s in lane["specs"]}}
            self.launched.append(lane["name"])
        return 1

    def probe(self, b, q):
        out = {"hydrated": True, "ready": {"ready": True}, "lanes": {}}
        with self.lock:
            for name in q:
                ln = self.lanes.get(name)
                if ln is None:
                    out["lanes"][name] = {"pid": None, "alive": False, "cells": {}}
                    continue
                todo = [k for k in ln["cells"] if k not in ln["done"]]
                if todo and ln["alive"]:
                    if todo[0] not in ln["started"]:
                        ln["started"][todo[0]] = self.clock()
                    elif not ln["slow"] or self.clock() > ln["t0"] + 1800:   # (a SLOW lane ends 30 min later: a
                        ln["done"][todo[0]] = self.clock()                      # regression fails, never hangs)
                ln["alive"] = ln["alive"] and len(ln["done"]) < len(ln["cells"])
                cells = {k: {"claim": t, "spec": t, "result": ln["done"].get(k)} for k, t in ln["started"].items()}
                out["lanes"][name] = {"pid": 1, "alive": ln["alive"], "exit": None if ln["alive"] else "0", "cells": cells}
        return out

    def pull(self, b, run, rel, dest):
        ln = self.lanes[run.rsplit("/", 1)[1]]
        ok = ln["new"] or ln["seed"][dest.name] % 2 == 0
        res = result(success=ok, strict=ok, llm=0, rt=0, rt_usd=0.0)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "result.json").write_text(json.dumps(res))
        return res

    def stop(self, b, lanes_):
        with self.lock:
            for n in lanes_:
                self.stopped.append(n)
                if n in self.lanes:
                    self.lanes[n]["alive"] = False

    def cleanup(self, b, name):
        pass


def fake_specs(cells, split, phase, l2_on, library_pkg=None, **kw):
    return [{"task": "P4a", "policy": "scripted", "seed": int(c["seed"]), "chaos": None, "params": {},
             "hooks": ["floor.hook:make_hook"], "crystal": {"library": str(library_pkg), "l2": "on" if l2_on else "off"},
             "floor": {"scenario": c["scenario"], "profile": c["scenario"].rsplit("/", 1)[1], "cell_seed": int(c["seed"])},
             "cell_key": f"{c['scenario'].replace('/', '-').replace(':', '_')}-s{c['seed']}",
             "jh": {"scenario": c["scenario"], "rep": int(c["rep"]), "seed": int(c["seed"]), "phase": phase, "split": split}}
            for c in cells]


class EndToEnd(unittest.TestCase):
    """A lineage-3 night with the hard cap (D34's rule off, so only D42 acts) through stage.round, the lanes and fake
    boxes, on a fast clock: 10 minutes in ~10 s."""

    def test_no_orphans(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-hce2e-"))
        clock = FastClock(60)
        run = tmp / "runs" / "lineage-t"
        cand = tmp / "cand"
        rd = run / "rounds" / "c3"
        day = rd / "shifts" / "day"
        make_day(day, n=4)
        (run / "veil").mkdir(parents=True, exist_ok=True)
        (run / "veil" / "work-orders.json").write_text(json.dumps({"salt": "00" * 16, "orders": {}}))
        for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"):
            (cand / rel).parent.mkdir(parents=True, exist_ok=True)
            (cand / rel).write_text((REPO / "jane" / rel).read_text())
        (cand / "skills/crystallizer/recipe.json").write_text(json.dumps(
            {"night_max_min": 10, "max_rehearsals": 3, "max_cells": 84, "ship": {"wins_minus_losses_min": 0}}))
        lib_in = make_library(tmp / "libs" / "base-r1")
        exam = {**{k: v for k, v in L3.items() if k not in ("routing", "escalation_triggers", "blowup")}, "nights": 1,
                "night": {"rerun_discordant": 0, "ship_floor": 0, "hard_cap": True}}
        fleet, ops = FakeFleet([box(1, 16)]), LibOps(clock.time)
        real_run_night = NR.run_night
        drv = {"floor_root": str(tmp / "floor"), "agent_cmd": [sys.executable, str(REPO / "night/tests/fake_agent.py")],
               "day": "2026-11-18", "keep_night_dir": True}

        def run_night(**kw):
            iso = NR.LocalIsolation(test_cmd=[sys.executable, "-m", "unittest", "discover", "-s", "library", "-p", "{test}",
                                              "-t", "."])
            return real_run_night(**kw, driver=drv, isolation=iso)

        env = {"FLEET_DIR": str(tmp / "fleet"), "JH_STAGE_DIR": str(tmp / "stage"), "JH_GEN": "5",
               "JH_EXAM_DIGEST": "abc123", "FAKE_MODE": "overrun", "JH_LAB_COMMIT": "cb81121"}
        try:
            with mock.patch.dict(os.environ, env):
                ledger = lanes.Ledger()
                job_run = lambda job: lanes.JobRun(job, fleet=fleet, ops=ops, ledger=ledger, sleep=clock.sleep,  # noqa: E731
                                                   now=clock.time).run()
                with mock.patch.object(NR, "time", clock), mock.patch.object(NS, "time", clock), \
                        mock.patch.object(R, "time", clock), mock.patch.object(R, "EXAM", exam), \
                        mock.patch.object(R, "LIBS", tmp / "libs"), mock.patch.object(R, "night_preflight", lambda: None), \
                        mock.patch("night.run.run_night", run_night), mock.patch("stage.exam.compile_cells", fake_specs), \
                        mock.patch("stage.lanes.run_job", job_run), mock.patch.object(lanes, "POLL_S", 10), \
                        mock.patch.object(lanes, "CELLS_PER_LANE", 1):
                    res = R.night(run, "c3", cand, lib_in, day, False, 0)
                threads = rehearse_threads()
                led, _ = ledger.snapshot()
            # no orphans: no rehearsal thread alive, nothing of the night in the lane ledger, every lane of the cut job
            # stopped (by its recorded name)
            self.assertEqual(threads, [])
            self.assertEqual(led.get("lanes") or {}, {})
            self.assertEqual(res["hard_cap"]["threads_alive"], 0)
            r1, r2 = res["rehearsals"]
            self.assertEqual((r1["status"], r1["wins"], r1["losses"]), ("ok", 2, 0))
            self.assertEqual((r2["status"], r2["cutoff"], r2["cells_cut"]), ("cutoff", True, 4))
            self.assertTrue(res["shipped"], res["ship_reason"])
            self.assertEqual(res["rehearsal"]["sha"], r1["sha"])
            slow = {n for n, ln in ops.lanes.items() if ln["slow"]}
            self.assertEqual(len(slow), 4)
            self.assertTrue(slow <= set(ops.stopped))
            # the cut arm's rows: invalid, cutoff, "job timeout"; the shared baseline cache holds only finished rows
            arms = rd / "arms"
            cut_new = [p for p in arms.glob("rehearse-*-new.json")
                       if all(r.get("cutoff") for r in json.loads(p.read_text()))]
            self.assertEqual(len(cut_new), 1)
            self.assertEqual({r["invalid_reason"] for r in json.loads(cut_new[0].read_text())}, {"job timeout"})
            base = json.loads(next((run / "shared").glob("rehearse-base-*.json")).read_text())
            self.assertEqual(len(base), 4)
            self.assertFalse(any(r.get("cutoff") for r in base.values()))
            evs = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
            closed = [e for e in evs if e["event"] == "shift-scored" and e.get("invalid_reason") == "job timeout"]
            self.assertEqual(len(closed), 4)
            self.assertEqual({e["shift"] for e in evs if e["event"] == "shift-started"}
                             - {e["shift"] for e in evs if e["event"] == "shift-scored"}, set())
            self.assertEqual([e["event"] for e in evs if e["event"].startswith("rehearsal-")],
                             ["rehearsal-finished", "rehearsal-cutoff"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
