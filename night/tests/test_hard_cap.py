"""D42: the night's wall cap is hard and includes in-flight rehearsals (lineage 3+, exam `night.hard_cap`).

The service (first pass bounded by the deadline, a late answer ends "cutoff", the client is answered, nothing starts
after the night), the README line, and whole fake nights on a fast clock (the night's 10 minutes pass in ~10 s): with the
key, Jane stops at the deadline, a rehearsal still running there is cut (recorded, never counted: the night ships on the
last rehearsal that finished) and no rehearsal thread outlives run_night holding a lane; without it (lineage 2), the
same night keeps the old soft cap: the agent stops at its own start + cap + 90 s, the driver waits
rehearse_wait_max_min, the rig never sees a deadline, and the late rehearsal is still running (holding its lane) when
run_night returns. No fleet, network or model."""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time as _time
import unittest
from pathlib import Path
from unittest import mock

import night.run as NR
import night.spool as NS
from night.run import LocalIsolation, hard_cap, night_rule, readme, run_night
from night.spool import CLIENT, RehearsalService
from veil.core import lint
from veil.logs import hits
from veil.tests.fixtures import make_day, make_library
from ci import withheld as WH

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
L3_NIGHT = WH.derive(lambda e: e["night"], WH.exam(3))
L3_HC = WH.derive(lambda n: {k: v for k, v in n.items() if k != "defer_gate"}, L3_NIGHT)   # D34 + D42 (D43's gate: test_defer.py)


class FastClock:
    """`time` for night.run / night.spool (and stage.round in stage/tests): wall time running k times faster."""

    def __init__(self, k: float):
        self.k, self.r0 = float(k), _time.time()

    def time(self) -> float:
        return self.r0 + (_time.time() - self.r0) * self.k

    def sleep(self, s: float) -> None:
        _time.sleep(max(0.0, float(s)) / self.k)

    def __getattr__(self, name):   # strftime, gmtime, ...
        return getattr(_time, name)


def rehearse_threads() -> list[str]:
    return [t.name for t in threading.enumerate() if t.name.startswith("rehearse-")]


class Rule(unittest.TestCase):
    def test_exam_key(self):
        self.assertEqual(L3_NIGHT, {"rerun_discordant": 2, "ship_floor": 2, "hard_cap": True,
                                    "defer_gate": {"ratio": 1.25, "slack": 0.5}, "tz": "America/New_York"})
        self.assertEqual(night_rule(L3_NIGHT), L3_NIGHT)
        self.assertEqual(night_rule(L3_HC), L3_HC)
        self.assertTrue(hard_cap(night_rule(L3_NIGHT)))
        # without the key (lineage 2: no rule at all; D34's rule alone): the soft cap, and the rule dict is unchanged
        self.assertFalse(hard_cap(None) or hard_cap(night_rule({"rerun_discordant": 2, "ship_floor": 2})))
        self.assertEqual(night_rule({"rerun_discordant": 2, "ship_floor": 2, "hard_cap": False}),
                         {"rerun_discordant": 2, "ship_floor": 2})
        self.assertEqual(night_rule({"hard_cap": True}), {"rerun_discordant": 0, "ship_floor": 0, "hard_cap": True})
        for bad in ({"hard_cap": 1}, {"hard_cap": "yes"}, {"hardcap": True}):
            with self.assertRaises(ValueError):
                night_rule(bad)

    def test_readme(self):
        line = "A rehearsal still running when the night ends is stopped there and does not count"
        t = readme(1, 84, {}, "06:00", 120, night_rule(L3_HC))
        self.assertIn(line, t)
        self.assertEqual(lint(t.replace("learning.novel.judges", "")), [])
        self.assertEqual(hits(t.replace("learning.novel.judges", "")), [])
        for rule in (None, {"rerun_discordant": 2, "ship_floor": 2}):
            self.assertNotIn(line, readme(1, 84, {}, "06:00", 120, rule))
        # only that sentence differs from D34's README
        self.assertEqual(t.replace("\n" + line + "; lab ops then goes by the last\nrehearsal that finished.", ""),
                         readme(1, 84, {}, "06:00", 120, {"rerun_discordant": 2, "ship_floor": 2}))


class Service(unittest.TestCase):
    """RehearsalService with and without the hard cap (real time; the rig decides when its answer comes back)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-hc-"))
        self.work = self.tmp / "work"
        (self.work / "bin").mkdir(parents=True)
        (self.work / "bin" / "rehearse").write_text(CLIENT)
        make_library(self.work / "lib")
        self.base = make_library(self.tmp / "base")
        self.spool = self.tmp / "spool"
        (self.spool / "req").mkdir(parents=True)
        self.orders = {f"WO-100{i}": {"scenario": f"P4a/nominal/{p}", "seed": 940100 + s, "rep": s}
                       for i, (p, s) in enumerate([("reg", 0), ("reg", 1), ("hard", 0), ("hard", 1)])}
        self.calls, self.events = [], []
        self.late = 0.0    # the rig's answer comes this long after the deadline (0: before it)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rig(self, cells, lib, base, rerun=0, deadline=None, **kw):
        self.calls.append({"args": 3, "rerun": rerun, "deadline": deadline, "kw": kw})
        new = [{**c, "valid": True, "success": True, "strict": True, "usd": 0.1} for c in cells]
        old = [{**c, "valid": True, "success": i % 2 == 0, "strict": True, "usd": 0.1} for i, c in enumerate(cells)]
        if self.late and deadline is not None:   # the lanes stop at the deadline: two cells never finished
            _time.sleep(max(0.0, deadline - _time.time()) + self.late)
            for r in new[2:]:
                r.update(valid=False, success=False, cutoff=True, invalid_reason="job timeout")
        return {"new": new, "old": old}

    def svc(self, **kw) -> RehearsalService:
        return RehearsalService(spool=self.spool, orders=self.orders, rehearse_fn=self.rig, baseline_pkg=self.base,
                                snap_root=self.tmp / "snaps", copy_in=lambda s, d: shutil.copytree(s, d, symlinks=True),
                                max_rehearsals=3, max_cells=84, work_inside=str(self.work), on_event=self.events.append,
                                **kw)

    def resp(self, rid: str) -> dict:
        return json.loads((self.spool / "resp" / f"{rid}.json").read_text())

    def test_without_the_key_the_first_pass_has_no_deadline(self):
        s = self.svc()                        # lineage 2 (and D34 without hard_cap): rehearse_fn(cells, lib, base)
        s._handle("r1", {"id": "r1", "library": f"{self.work}/lib", "orders": "all"})
        self.assertEqual([(c["deadline"], c["kw"]) for c in self.calls], [(None, {})])
        s = self.svc(deadline=_time.time() - 10)   # a past deadline without hard_cap changes nothing either
        s._handle("r2", {"id": "r2", "library": f"{self.work}/lib", "orders": "all"})
        self.assertEqual(s.last_ok().status, "ok")

    def test_first_pass_gets_the_deadline(self):
        d = _time.time() + 3600
        s = self.svc(deadline=d, hard_cap=True)
        s._handle("r1", {"id": "r1", "library": f"{self.work}/lib", "orders": "all"})
        self.assertEqual([c["deadline"] for c in self.calls], [d])
        self.assertEqual((self.resp("r1")["status"], s.last_ok().n), ("ok", 1))

    def test_answer_after_the_deadline_is_cutoff(self):
        s = self.svc(deadline=_time.time() + 0.3, hard_cap=True)
        self.late = 0.2
        s._handle("r1", {"id": "r1", "library": f"{self.work}/lib", "orders": "all"})
        r = s.done[0]
        self.assertEqual((r.status, {k: r.cut[k] for k in ("cells_done", "cells_cut")}),
                         ("cutoff", {"cells_done": 2, "cells_cut": 2}))
        # D131: the record splits first-pass and repeat cells; a first pass the night cut is never decided
        self.assertEqual((r.cut["first_pass"], r.cut["repeats"], r.cut["decided"]),
                         ({"orders": 4, "done": 2, "cut": 2}, {"cells": 0, "done": 0, "cut": 0}, None))
        self.assertIsNone(s.last_ok())                     # never counts toward shipping
        self.assertEqual(s.used(), 1)                      # it used one of tonight's rehearsals (and its lanes)
        self.assertEqual((r.score["wins"], r.score["losses"], r.score["paired"]), (1, 0, 2))   # recorded only
        resp = self.resp("r1")
        self.assertEqual(resp["status"], "cutoff")
        self.assertIn("the night ended before this rehearsal finished (2 of 4 orders done on both libraries)", resp["text"])
        self.assertIn("does not count", resp["text"])
        self.assertEqual((lint(resp["text"]), hits(json.dumps(resp))), ([], []))
        ev = [e for e in self.events if e["what"] == "rehearsal-cutoff"]
        self.assertEqual([(e["n"], e["orders"], e["cells_done"], e["cells_cut"]) for e in ev], [(1, 4, 2, 2)])
        self.assertFalse(any(e["what"] == "rehearsal-finished" for e in self.events))

    def test_repeats_cut_by_the_deadline(self):
        """Lineage 3's rule: the first pass is in before the deadline, the repeats' answer comes after it. D131 (amends
        D42 item 8): every cell finished, so the result can no longer change: it counts, here as a decided loss
        (wins - losses 1 < the floor 2; before D131 it was cut and not counted)."""
        s = self.svc(deadline=_time.time() + 0.6, hard_cap=True, rerun_discordant=2, ship_bar=2, rerun_min_s=0.1)
        real = self.rig

        def rig(cells, lib, base, rerun=0, deadline=None):
            if rerun:
                self.late = 0.1
            return real(cells, lib, base, rerun, deadline)

        s.rehearse_fn = rig
        s._handle("r1", {"id": "r1", "library": f"{self.work}/lib", "orders": "all"})
        self.assertEqual(sorted(c["rerun"] for c in self.calls), [0, 1, 2])
        self.assertEqual({c["deadline"] for c in self.calls}, {s.deadline})
        r = s.done[0]
        self.assertEqual((r.status, {k: r.cut[k] for k in ("cells_done", "cells_cut", "decided", "repeats")}),
                         ("ok", {"cells_done": 4, "cells_cut": 0, "decided": "loss",
                                 "repeats": {"cells": 8, "done": 8, "cut": 0}}))
        self.assertEqual((r.score["first_pass_wins"], r.score["wins"] - r.score["losses"]), (2, 1))
        self.assertIs(s.last_ok(), r)
        self.assertEqual((self.resp("r1")["status"], self.resp("r1")["decided"]), ("ok", "loss"))

    def test_nothing_starts_after_the_night(self):
        s = self.svc(deadline=_time.time() - 1, hard_cap=True)
        s._handle("r1", {"id": "r1", "library": f"{self.work}/lib", "orders": "all"})
        self.assertEqual(self.calls, [])
        self.assertEqual((s.done[0].status, s.used()), ("refused", 0))
        self.assertEqual(self.resp("r1"), {"id": "r1", "status": "refused", "text": "not run: the night has ended\n"})

    def test_waiting_client_gets_the_cutoff_answer(self):
        """The client inside the workspace (`rehearse --all`, a 30-minute wait) gets the cutoff answer as soon as the
        rehearsal is cut, instead of waiting out its --wait-min."""
        s = self.svc(deadline=_time.time() + 2.0, hard_cap=True)
        self.late = 0.1
        stop = threading.Event()

        def serve():
            while not stop.is_set():
                s.poll()
                _time.sleep(0.05)

        t = threading.Thread(target=serve, daemon=True)
        t.start()
        try:
            t0 = _time.time()
            r = subprocess.run([sys.executable, str(self.work / "bin" / "rehearse"), "--all", "--wait-min", "30"],
                               capture_output=True, text=True, timeout=120,
                               env={**os.environ, "REHEARSE_SPOOL": str(self.spool), "REHEARSE_WORK": str(self.work)})
            took = _time.time() - t0
        finally:
            stop.set()
            t.join(timeout=5)
            s.wait_until(_time.time() + 10)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("the night ended before this rehearsal finished", r.stdout)
        self.assertLess(took, 15)
        self.assertEqual(s.alive(), 0)


# ---------------------------------------------------------------------------------------------------- whole nights
class SlowRig:
    """A fake rehearsal rig with fake lanes: a rehearsal holds a lane while it runs; a library marked SLOW never
    finishes, so its job runs to its timeout (max(60, deadline - start), lanes' timeout_s) and its cells end cut. Without
    a deadline (lineage 2) the job has no timeout: it runs until the test releases it."""

    def __init__(self, clock: FastClock):
        self.clock, self.held, self.calls = clock, set(), []
        self.lock, self.release = threading.Lock(), threading.Event()

    def __call__(self, cells, lib, base, rerun=0, deadline=None):
        slow = "SLOW" in (Path(lib) / "library" / "r2.py").read_text()
        self.calls.append({"n": len(cells), "rerun": rerun, "deadline": deadline, "slow": slow, "t": self.clock.time()})
        token = object()
        with self.lock:
            self.held.add(token)
        try:
            new = [{**c, "valid": True, "success": True, "strict": True, "usd": 0.07} for c in cells]
            if rerun:   # the current library fails the discordant orders again: the wins hold
                old = [{**c, "valid": True, "success": False, "strict": True, "usd": 0.07} for c in cells]
            else:
                old = [{**c, "valid": True, "success": i % 2 == 0, "strict": True, "usd": 0.07} for i, c in enumerate(cells)]
            if slow:
                end = None if deadline is None else self.clock.time() + max(60.0, deadline - self.clock.time())
                while not self.release.is_set() and (end is None or self.clock.time() < end):
                    self.clock.sleep(5)
                for r in new:
                    r.update(valid=False, success=False, strict=False, cutoff=True, invalid_reason="job timeout")
            return {"new": new, "old": old}
        finally:
            with self.lock:
                self.held.discard(token)


def overrun_night(tmp: Path, clock: FastClock, rig, rule: dict | None, cap_min: int = 10, wait_min: float = 1) -> dict:
    """A whole night on `clock`: the fake agent rehearses once (it finishes), marks r2 SLOW and rehearses again, then
    waits on that answer until the night stops it."""
    run = tmp / "runs" / "lineage-t"
    rd = run / "rounds" / "c3"
    day = rd / "shifts" / "day"
    make_day(day, n=4)
    (run / "veil").mkdir(parents=True, exist_ok=True)
    (run / "veil" / "work-orders.json").write_text(json.dumps({"salt": "00" * 16, "orders": {}}))
    lib_in = make_library(tmp / "libs" / "base-r1")
    harness = tmp / "cand"
    for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"):
        (harness / rel).parent.mkdir(parents=True, exist_ok=True)
        (harness / rel).write_text((REPO / "jane" / rel).read_text())
    recipe = {"night_max_min": cap_min, "max_rehearsals": 3, "max_cells": 84, "rehearse_wait_max_min": wait_min,
              "ship": {"wins_minus_losses_min": 0}}
    drv = {"floor_root": str(tmp / "floor"), "agent_cmd": [sys.executable, str(HERE / "fake_agent.py")],
           "day": "2026-11-18", "keep_night_dir": True}
    iso = LocalIsolation(test_cmd=[sys.executable, "-m", "unittest", "discover", "-s", "library", "-p", "{test}", "-t", "."])
    env = {"JH_GEN": "5", "JH_EXAM_DIGEST": "abc123", "FAKE_MODE": "overrun"}
    with mock.patch.dict(os.environ, env), mock.patch.object(NR, "time", clock), mock.patch.object(NS, "time", clock):
        res = run_night(rd, lib_in, [day], harness, recipe, rig, library_out=tmp / "libs" / "out",
                        events_path=run / "events.jsonl", candidate="c3", driver=drv, isolation=iso, rule=rule)
    nd = Path(res["night_dir"])
    return {"res": res, "events": [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()],
            "resp": {p.stem: json.loads(p.read_text()) for p in sorted((nd / "spool" / "resp").glob("*.json"))
                     if p.stem != "status"},
            "readme": (rd / "night" / "workspace" / "README.md").read_text(), "out": tmp / "libs" / "out"}


class HardCapNight(unittest.TestCase):
    """Lineage 3's own night block (rerun_discordant 2, ship_floor 2, hard_cap), a 10-minute night in ~10 s."""

    def test_cut_rehearsal_does_not_count_and_nothing_outlives_the_night(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-hcn-"))
        clock = FastClock(60)
        rig = SlowRig(clock)
        try:
            got = overrun_night(tmp, clock, rig, dict(L3_HC))
            held, threads = set(rig.held), rehearse_threads()
        finally:
            rig.release.set()
        try:
            res, cap_s = got["res"], 600
            # no orphans: run_night returned with no rehearsal thread alive and no lane held
            self.assertEqual((held, threads), (set(), []))
            hc = res["hard_cap"]
            self.assertEqual((hc["cap_min"], hc["rehearsals_cut"], hc["rehearsals_running"], hc["threads_alive"]),
                             (10, 1, 0, 0))
            # one deadline: Jane stopped there, every rehearsal job (first passes and repeats) got it
            D = dt.datetime.fromisoformat(hc["deadline"]).timestamp()
            self.assertEqual(len({c["deadline"] for c in rig.calls}), 1)
            self.assertAlmostEqual(rig.calls[0]["deadline"], D, delta=1e-3)    # (isoformat keeps microseconds)
            self.assertTrue(res["agent_killed"] and hc["agent_stopped_at_deadline"])
            self.assertLessEqual(res["agent_wall_s"], cap_s + 10)
            self.assertEqual(sorted((c["slow"], c["rerun"]) for c in rig.calls),
                             [(False, 0), (False, 1), (False, 2), (True, 0)])
            # the late rehearsal: cut at the deadline (well within the 2 min the driver waits), recorded, not counted
            r1, r2 = res["rehearsals"]
            self.assertEqual((r1["status"], r1["cutoff"], r1["wins"], r1["losses"]), ("ok", False, 2, 0))
            self.assertEqual((r2["status"], r2["cutoff"], r2["cells_done"], r2["cells_cut"], r2["orders"]),
                             ("cutoff", True, 0, 4, 4))
            cut_ev = [e for e in res["events"] if e.get("what") == "rehearsal-cutoff"]
            self.assertEqual(len(cut_ev), 1)
            self.assertTrue(cap_s <= cut_ev[0]["t"] <= cap_s + 120, cut_ev[0]["t"])
            # the ship decision: the last rehearsal that finished (#1: majority 2 W / 0 L >= the floor of 2)
            self.assertTrue(res["shipped"], res["ship_reason"])
            self.assertEqual((res["rehearsal"]["n"], res["rehearsal"]["sha"]), (2, r1["sha"]))
            self.assertEqual((res["rehearsal"]["wins"], res["version_out"], res["shipped_is_final"]), (2, "r2", False))
            self.assertNotIn("SLOW", (got["out"] / "library" / "r2.py").read_text())
            # what Jane's client got for the cut rehearsal, and what the console gets
            cut = [r for r in got["resp"].values() if r["status"] == "cutoff"]
            self.assertEqual(len(cut), 1)
            self.assertIn("the night ended before this rehearsal finished (0 of 4 orders", cut[0]["text"])
            self.assertEqual(lint(cut[0]["text"]), [])
            ev = got["events"]
            ce = [e for e in ev if e["event"] == "rehearsal-cutoff"]
            self.assertEqual([(e["n"], e["cells_cut"], e["round"], e["candidate"]) for e in ce], [(2, 4, 1, "c3")])
            self.assertEqual([e["event"] for e in ev if e["event"].startswith("rehearsal-")],
                             ["rehearsal-finished", "rehearsal-cutoff"])
            fin = ev[-1]
            self.assertEqual((fin["event"], fin["rehearsals_cut"], fin["shipped"], fin["rehearsal_wins"]),
                             ("dream-finished", 1, True, 2))
            self.assertIn("A rehearsal still running when the night ends is stopped there", got["readme"])
            self.assertEqual(lint(got["readme"].replace("learning.novel.judges", "")), [])
            nj = json.loads((tmp / "runs" / "lineage-t" / "rounds" / "c3" / "night" / "night.json").read_text())
            self.assertEqual(nj["rule"], {**L3_HC, "ship_bar": 2})
            self.assertEqual(json.loads((tmp / "runs" / "lineage-t" / "rounds" / "c3" / "night" / "rehearsals" /
                                         "rehearsal-2.json").read_text())["rows"]["new"][0]["cutoff"], True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class Lineage2SoftCap(unittest.TestCase):
    """The same night without the key: exactly the old timing (and its orphan, which D42 removes in lineage 3)."""

    def test_old_cap_wait_and_orphan(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-l2sc-"))
        clock = FastClock(60)
        rig = SlowRig(clock)
        try:
            # a 6 s wait: the old wait joins with its timeout in real seconds, so keep it short on the fast clock
            got = overrun_night(tmp, clock, rig, None, cap_min=10, wait_min=0.1)
            held, threads = len(rig.held), rehearse_threads()
        finally:
            rig.release.set()
            for t in threading.enumerate():
                if t.name.startswith("rehearse-"):
                    t.join(timeout=30)
        try:
            res = got["res"]
            self.assertNotIn("hard_cap", res)
            self.assertNotIn("rule", res)
            self.assertEqual({c["deadline"] for c in rig.calls}, {None})          # no deadline ever reaches the rig
            self.assertTrue(res["agent_killed"])
            self.assertGreater(res["agent_wall_s"], 600 + 60)                    # its own start + cap + 90 s
            self.assertEqual([r["status"] for r in res["rehearsals"]], ["ok", "running"])
            self.assertFalse(any("cutoff" in r for r in res["rehearsals"]))
            self.assertEqual((held, len(threads)), (1, 1))                       # the late rehearsal outlived the night
            self.assertTrue(res["shipped"])                                     # on #1, the last one that finished
            self.assertNotIn("stopped there and does not count", got["readme"])
            self.assertFalse(any(r["status"] == "cutoff" for r in got["resp"].values()))
            self.assertFalse(any(e["event"] == "rehearsal-cutoff" for e in got["events"]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
