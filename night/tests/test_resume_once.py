"""Exam key night.resume_once (lineage 11+, ruling Nov 24 23:15Z; night/resume.py): whole fake nights on a fast clock.

(a) key absent: one launch, no `resume` record, no note event (the rest of night/tests runs unchanged);
(b) an early end below the bar with time and a rehearsal left: resumed ONCE (`--continue`, the fixed message on stdin),
    never twice; (c) an early end at or above the bar: not resumed; (d) no rehearsal left, or under min_left_min: not
    resumed; (e) the resumed part's rehearsal cut by the cap, or completed worse than the first: the pre-resume library
    ships when it passed (never a no-ship made by the resume), and the ship rule is otherwise unchanged; (f) the message
    passes the Veil lint and says nothing but time, rehearsals and the last rehearsal's own wins and losses; (g) the
    recorded end of lineage 9's champion night 0 fires the rule, its 7 good nights do not (skipped without /data);
    plus the key's validation and the night box's second launch (FakeHost). No fleet, network or model.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import night.run as NR
import night.spool as NS
from night import resume as RS
from night import resumereplay as RR
from night import sandbox as SB
from night.run import LocalIsolation, night_rule, run_night
from night.tests.test_hard_cap import FastClock
from veil.core import lint
from veil.logs import hits
from veil.tests.fixtures import make_day, make_library

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CAP_MIN, K = 20, 30.0          # a 20-minute night in ~40 s
KEY = {"min_last_wins": 8, "min_left_min": 5}
RULE = {"rerun_discordant": 0, "ship_floor": 2, "hard_cap": True}
N_ORDERS = 12


class Rig:
    """Wins / losses from the library's WINS / LOSSES; a SLOW library's job runs to the night's deadline and its cells
    end cut (as stage/round.py's lane jobs do)."""

    def __init__(self, clock: FastClock):
        self.clock, self.calls, self.release = clock, [], threading.Event()

    def __call__(self, cells, lib, base, rerun=0, deadline=None):
        text = (Path(lib) / "library" / "r2.py").read_text()
        w, l_ = int(re.search(r"WINS = (\d+)", text).group(1)), int(re.search(r"LOSSES = (\d+)", text).group(1))
        slow = "SLOW" in text
        self.calls.append({"n": len(cells), "slow": slow, "deadline": deadline})
        n = len(cells)
        new = [{**c, "valid": True, "success": i < w, "strict": True, "usd": 0.0} for i, c in enumerate(cells)]
        old = [{**c, "valid": True, "success": i >= n - l_, "strict": True, "usd": 0.0} for i, c in enumerate(cells)]
        if slow:
            end = None if deadline is None else self.clock.time() + max(60.0, deadline - self.clock.time())
            while not self.release.is_set() and (end is None or self.clock.time() < end):
                self.clock.sleep(5)
            for r in new:
                r.update(valid=False, success=False, strict=False, cutoff=True, invalid_reason="job timeout")
        return {"new": new, "old": old}


def night(tmp: Path, plan: list[dict], rule: dict | None, max_reh: int = 2, cap_min: int = CAP_MIN) -> dict:
    run = tmp / "runs" / "lineage-t"
    rd = run / "rounds" / "c3"
    day = rd / "shifts" / "day"
    make_day(day, n=N_ORDERS)
    (run / "veil").mkdir(parents=True, exist_ok=True)
    (run / "veil" / "work-orders.json").write_text(json.dumps({"salt": "00" * 16, "orders": {}}))
    lib_in = make_library(tmp / "libs" / "base-r1")
    harness = tmp / "cand"
    for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"):
        (harness / rel).parent.mkdir(parents=True, exist_ok=True)
        (harness / rel).write_text((REPO / "jane" / rel).read_text())
    recipe = {"night_max_min": cap_min, "max_rehearsals": max_reh, "max_cells": 84, "rehearse_wait_max_min": 1,
              "ship": {"wins_minus_losses_min": 0}}
    drv = {"floor_root": str(tmp / "floor"), "agent_cmd": [sys.executable, str(HERE / "fake_resume_agent.py")],
           "day": "2026-11-18", "keep_night_dir": True}
    iso = LocalIsolation(test_cmd=[sys.executable, "-m", "unittest", "discover", "-s", "library", "-p", "{test}", "-t", "."])
    clock = FastClock(K)
    rig = Rig(clock)
    env = {"JH_GEN": "5", "JH_EXAM_DIGEST": "abc123", "FAKE_PLAN": json.dumps(plan)}
    try:
        with mock.patch.dict(os.environ, env), mock.patch.object(NR, "time", clock), mock.patch.object(NS, "time", clock):
            res = run_night(rd, lib_in, [day], harness, recipe, rig, library_out=tmp / "libs" / "out",
                            events_path=run / "events.jsonl", candidate="c3", driver=drv, isolation=iso, rule=rule)
    finally:
        rig.release.set()
    nd = Path(res["night_dir"])
    launches = [json.loads(x) for x in (nd / "home" / "launches.jsonl").read_text().splitlines()]
    return {"res": res, "launches": launches, "rig": rig, "out": tmp / "libs" / "out",
            "events": [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()],
            "nj": json.loads((rd / "night" / "night.json").read_text())}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-resume-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_night(self, plan, key=KEY, **kw):
        rule = dict(RULE, **({"resume_once": key} if key is not None else {}))
        return night(self.tmp, plan, rule, **kw)

    def notes(self, got):
        return [e for e in got["events"] if e["event"] == "note"]


class KeyAbsent(Base):
    """(a) Without the key the early night below the bar ends as it always did: one launch, nothing recorded."""

    def test_no_resume_path(self):
        got = self.run_night([{"wins": 3}, {"wins": 12}], key=None)
        res = got["res"]
        self.assertEqual(len(got["launches"]), 1)
        self.assertFalse(got["launches"][0]["continue"])
        self.assertNotIn("resume", res)
        self.assertNotIn("resume", got["nj"])
        self.assertNotIn("resume_once", res["rule"])
        self.assertEqual(self.notes(got), [])
        self.assertNotIn("resumed", got["events"][-1])
        self.assertTrue(res["shipped"], res["ship_reason"])
        self.assertEqual((res["rehearsal"]["wins"], res["rehearsal"]["n"]), (3, 1))
        self.assertFalse((Path(res["night_dir"]) / "prompt" / "resume.md").exists())

    def test_l10_night_key_never_carries_it(self):
        l10 = json.loads((REPO / "pack" / "exams" / "lineage-10.json").read_text())["night"]
        self.assertNotIn("resume_once", l10)
        self.assertNotIn("resume_once", night_rule(l10))


class Resumed(Base):
    """(b) An early end below the bar with time and a rehearsal left: the same session continued once."""

    def test_resumed_once_and_the_last_rehearsal_ships(self):
        got = self.run_night([{"wins": 3}, {"wins": 12}])
        res, ln = got["res"], got["launches"]
        self.assertEqual([x["continue"] for x in ln], [False, True])
        first, second = ln
        self.assertIn("Good evening, Jane", first["stdin"])
        r = res["resume"]
        self.assertEqual((r["resumed"], r["before"]["n"], r["before"]["wins"], r["before"]["losses"]), (True, 1, 3, 0))
        self.assertEqual((r["after"]["n"], r["after"]["status"], r["after"]["wins"]), (2, "ok", 12))
        self.assertEqual((r["fallback"], r["decided_by"]["n"], r["rehearsals_left"]), (False, 2, 1))
        self.assertTrue(0 < r["at_min"] < CAP_MIN - KEY["min_left_min"], r)
        msg = RS.message(left_min=r["left_min"], ends=re.search(r"ends at (\S+)\)", second["stdin"]).group(1),
                         unused=1, last={"wins": 3, "losses": 0})
        self.assertEqual(second["stdin"], msg)
        self.assertIn("Your last rehearsal came back with 3 wins and 0 losses.", msg)
        self.assertIn("1 rehearsal left tonight", msg)
        self.assertTrue(res["shipped"], res["ship_reason"])
        self.assertEqual((res["rehearsal"]["wins"], res["rehearsal"]["n"]), (12, 2))
        self.assertEqual(res["rehearsal"]["sha"], [x for x in res["rehearsals"] if x["n"] == 2][0]["sha"])
        self.assertIn("WINS = 12", (got["out"] / "library" / "r2.py").read_text())
        notes = self.notes(got)
        self.assertEqual(len(notes), 1)
        self.assertEqual((notes[0]["side"], notes[0]["actor"], notes[0]["candidate"], notes[0]["round"]),
                         ("system", "night", "c3", 1))
        self.assertTrue(notes[0]["summary"].startswith("night resumed once at "), notes[0])
        self.assertEqual(notes[0]["resume"]["before"]["wins"], 3)
        fin = got["events"][-1]
        self.assertEqual((fin["event"], fin["resumed"]), ("dream-finished", True))
        self.assertEqual(got["nj"]["resume"]["resumed"], True)
        self.assertEqual(res["agent_rc"], 0)

    def test_never_twice(self):
        """No rehearsal at all, then the resumed part ends early below the bar again with time and a rehearsal left."""
        got = self.run_night([{"rehearse": 0}, {"wins": 3}], max_reh=3)
        self.assertEqual([x["continue"] for x in got["launches"]], [False, True])
        r = got["res"]["resume"]
        self.assertEqual((r["resumed"], r["before"], r["why"].split(",")[0]), (True, None, "no rehearsal completed"))
        self.assertIn("No rehearsal has finished tonight yet.", got["launches"][1]["stdin"])
        self.assertEqual(len(self.notes(got)), 1)
        self.assertTrue(got["res"]["shipped"])          # 3 - 0 >= the floor of 2
        self.assertEqual(got["res"]["rehearsal"]["wins"], 3)


class NotResumed(Base):
    """(c), (d): at or above the bar, no rehearsal left, under min_left_min, a crash: one launch, the reason recorded."""

    def check(self, got, why):
        self.assertEqual(len(got["launches"]), 1)
        self.assertEqual(self.notes(got), [])
        r = got["res"]["resume"]
        self.assertFalse(r["resumed"])
        self.assertIn(why, r["why"])
        self.assertEqual(got["events"][-1]["resumed"], False)

    def test_at_the_bar(self):
        got = self.run_night([{"wins": 8}, {"wins": 12}])
        self.check(got, "wins - losses 8 >= 8")
        self.assertEqual(got["res"]["rehearsal"]["wins"], 8)

    def test_no_rehearsal_left(self):
        got = self.run_night([{"wins": 3}, {"wins": 12}], max_reh=1)
        self.check(got, "no rehearsal left")

    def test_under_min_left(self):
        got = self.run_night([{"wins": 3}, {"wins": 12}], key={"min_last_wins": 8, "min_left_min": CAP_MIN - 1})
        self.check(got, f"< {CAP_MIN - 1}")

    def test_not_a_normal_end(self):
        got = self.run_night([{"wins": 3, "rc": 3}, {"wins": 12}])
        self.check(got, "did not end normally (rc 3)")


class NeverANoShip(Base):
    """(e) The resumed part cannot take away a ship the night had before it."""

    def test_resumed_rehearsal_cut_by_the_cap(self):
        got = self.run_night([{"wins": 3}, {"wins": 12, "rehearse": 0, "slow": True}])
        res = got["res"]
        self.assertEqual([x["continue"] for x in got["launches"]], [False, True])
        self.assertTrue(res["agent_killed"])
        self.assertEqual([x["status"] for x in res["rehearsals"]], ["ok", "cutoff"])
        r = res["resume"]
        self.assertEqual((r["after"]["status"], r["decided_by"]["n"], r["resumed_killed"]), ("cutoff", 1, True))
        self.assertTrue(res["shipped"], res["ship_reason"])
        self.assertEqual((res["rehearsal"]["wins"], res["rehearsal"]["n"]), (3, 2))
        self.assertIn("WINS = 3", (got["out"] / "library" / "r2.py").read_text())
        self.assertNotIn("SLOW", (got["out"] / "library" / "r2.py").read_text())

    def test_resumed_rehearsal_worse_falls_back(self):
        got = self.run_night([{"wins": 3}, {"wins": 1}])
        res = got["res"]
        r = res["resume"]
        self.assertEqual((r["after"]["n"], r["after"]["status"], r["after"]["wins"]), (2, "ok", 1))
        self.assertEqual((r["fallback"], r["decided_by"]["n"]), (True, 1))
        self.assertIn("1 < 2", r["after_reason"])
        self.assertTrue(res["shipped"], res["ship_reason"])
        self.assertEqual((res["ship_reason"], res["version_out"]), ("ok", "r2"))
        self.assertEqual((res["rehearsal"]["wins"], res["rehearsal"]["sha"]),
                         (3, [x for x in res["rehearsals"] if x["n"] == 1][0]["sha"]))
        self.assertIn("WINS = 3", (got["out"] / "library" / "r2.py").read_text())
        self.assertEqual(got["events"][-1]["rehearsal_wins"], 3)

    def test_no_fallback_when_the_first_part_did_not_pass(self):
        got = self.run_night([{"wins": 1}, {"wins": 1}])
        res = got["res"]
        self.assertTrue(res["resume"]["resumed"])
        self.assertFalse(res["resume"]["fallback"])
        self.assertFalse(res["shipped"])
        self.assertIn("1 < 2", res["ship_reason"])

    def test_worse_but_passing_still_the_last_decides(self):
        got = self.run_night([{"wins": 3}, {"wins": 2}])
        res = got["res"]
        self.assertTrue(res["shipped"])
        self.assertEqual((res["rehearsal"]["wins"], res["resume"]["fallback"]), (2, False))
        self.assertIn("WINS = 2", (got["out"] / "library" / "r2.py").read_text())


class Message(unittest.TestCase):
    """(f) Veil-clean, fixed, no score: only time, rehearsals, the last rehearsal's own wins and losses."""

    FORBIDDEN = re.compile(r"(?i)\b(exam|dev|gate|gates|lineage|candidate|simulat\w*|sim|score\w*|veil|ruling|bar|"
                           r"floor|resum\w*|operator|hegemon|digest|model)\b")

    def variants(self):
        return [RS.message(left_min=m, ends="22:40", unused=u, last=l) for m in (5, 74.9) for u in (1, 2)
                for l in (None, {"wins": 3, "losses": 0}, {"wins": 0, "losses": 2})]

    def test_lint_and_words(self):
        note = RS.NOTE.read_text()
        self.assertEqual(lint(note), [])
        self.assertEqual(hits(note), [])
        for text in self.variants():
            self.assertEqual((lint(text), hits(text)), ([], []), text)
            self.assertIsNone(self.FORBIDDEN.search(text), text)
            self.assertIn("rehearse again before you finish", text)
            self.assertEqual(len(text.splitlines()), 2)

    def test_numbers_only_from_the_night(self):
        t = RS.message(left_min=74.9, ends="22:40", unused=1, last={"wins": 3, "losses": 0})
        self.assertEqual(sorted(re.findall(r"\d+", t)), sorted(["74", "22", "40", "1", "3", "0"]))

    def test_vocabulary_word_fails_closed(self):
        bad = Path(tempfile.mkdtemp()) / "note.txt"
        bad.write_text(RS.NOTE.read_text().replace("today's log", "today's simulation log"))
        from veil.core import VeilError
        with self.assertRaises(VeilError):
            RS.message(left_min=10, ends="22:40", unused=1, last=None, path=bad)
        shutil.rmtree(bad.parent, ignore_errors=True)


class Key(unittest.TestCase):
    def test_validation(self):
        self.assertEqual(night_rule({**RULE, "resume_once": {"min_last_wins": 8, "min_left_min": 30}})["resume_once"],
                         {"min_last_wins": 8, "min_left_min": 30})
        for bad in ({"min_last_wins": 8}, {"min_last_wins": 8, "min_left_min": 0}, {"min_last_wins": -1, "min_left_min": 30},
                    {"min_last_wins": 8.5, "min_left_min": 30}, {"min_last_wins": True, "min_left_min": 30}, 8,
                    {"min_last_wins": 8, "min_left_min": 30, "x": 1}):
            with self.assertRaises(ValueError):
                night_rule({**RULE, "resume_once": bad})

    def test_decide_is_the_rule(self):
        D = lambda **kw: RS.decide({"min_last_wins": 8, "min_left_min": 30}, **{  # noqa: E731
            "rc": 0, "killed": False, "left_s": 74 * 60, "used": 1, "max_reh": 2, "last": {"wins": 3, "losses": 0}, **kw})
        self.assertTrue(D()["fire"])
        self.assertTrue(D(last=None)["fire"])
        self.assertTrue(D(last={"wins": 9, "losses": 2})["fire"])      # wins - losses 7: what the ship rule reads
        self.assertFalse(D(last={"wins": 8, "losses": 0})["fire"])
        self.assertFalse(D(used=2)["fire"])
        self.assertFalse(D(left_s=29.9 * 60)["fire"])
        self.assertTrue(D(left_s=30 * 60)["fire"])
        self.assertFalse(D(killed=True)["fire"])
        self.assertFalse(D(rc=-9)["fire"])
        self.assertFalse(D(running=1)["fire"])

    def test_l11_key_set_needs_it(self):
        from stage import l11keys as LK
        full = {"night_gate": {"sigma_n": 0.021, "repeat_nights": "all", "min_baseline_nights": 10,   # a valid set
                               "min_candidate_nights": 8}, "null_candidate": {"from_gen": 1}, "candidates_tested": 1,
                "night_counts": {"candidate": 10, "champion_g0": 10, "null": 2}, "regression_gate": {"max_lost_per_28": 3},
                "champion_repeat": {"gate": True, "from_gen": 1, "lanes": "first"}, "shared_claims": True,
                "night": {"resume_once": {"min_last_wins": 8, "min_left_min": 30}}}
        self.assertEqual(LK.key_set_problems(full), [])
        self.assertTrue(LK.key_set_problems({**full, "night": {}}))
        self.assertTrue(LK.key_set_problems({**full, "night": {"resume_once": {"min_last_wins": 8}}}))
        self.assertEqual(LK.key_set_problems({"night": {"resume_once": {"min_last_wins": 8, "min_left_min": 30}}}), [])


class NightBox(unittest.TestCase):
    """The night box (JH_NIGHT_REMOTE, lineage 10's route): the second launch moves the first part's files aside,
    starts no second relay, ships the same argv form as agent() and gives the mirror a fresh process."""

    def test_agent_again_on_the_box(self):
        from night.tests.test_remote import FakeHost
        from night import remote as R
        tmp = Path(tempfile.mkdtemp())
        try:
            with mock.patch.dict(os.environ, {"FLEET_DIR": str(tmp / "fleet")}):
                fh = FakeHost(tmp)
                puts = []
                fh.canned["put.py"] = lambda argv, data: (puts.append(json.loads(data)), (0, b"PUT_OK\n", b""))[1]
                fh.canned["bash -s"] = (0, b"pid=4343\nrc=\n", b"")
                rt = tmp / "floor" / "rt" / "abc"
                (rt / "py" / "lib" / "python3.12").mkdir(parents=True, exist_ok=True)
                nd = tmp / "floor" / "n-0123456789"
                iso = R.RemoteIsolation(rt, network=True, host=fh.host)
                iso.dir, iso.work, iso.home, iso.spool = nd, nd / "work", nd / "home", nd / "spool"
                for d in (iso.work, iso.home, iso.spool / "req", iso.spool / "resp", nd / "gw"):
                    d.mkdir(parents=True, exist_ok=True)
                for d in ("spool/req", "spool/resp", ".agent", "gw"):   # the box's side (FakeHost maps it)
                    (Path(fh.map(str(nd))) / d).mkdir(parents=True, exist_ok=True)
                iso.sandbox = SB.Sandbox(rt=iso.rt, work=iso.work, home=iso.home, uid=1002, gid=1002, gw_dir=nd / "gw",
                                         rw=[(iso.spool, iso.spool_inside)])
                first = R.RemoteProc(iso, 4242, None, None)
                first.returncode = 0
                iso.proc, iso.relay = first, R.RemoteRelay()
                relay = iso.relay
                stdin = tmp / "resume.md"
                stdin.write_text("the message")
                cmd = ["/opt/phi/phi", "-p", "--continue"]
                routes = []   # jh-tunnel-night review N1: the resumed part's own route check (test_route.py)
                with mock.patch.object(SB.Sandbox, "write_identity"), mock.patch.object(iso, "start_mirror") as sm, \
                        mock.patch.object(R, "night_route", lambda *a, **k: routes.append(k.get("night")) or {"s": 0.0}):
                    p = iso.agent_again(cmd, timeout_s=900, stdout=None, stderr=None, env={"TZ": "America/New_York"},
                                        stdin_file=stdin)
                self.assertEqual(routes, [str(nd)])
                scripts = [c[1].decode() for c in fh.calls if c[0][-1].endswith("bash -s")]
                self.assertTrue(all(f"mv -f {nd}/.agent/{n} {nd}/.agent/{n}.1" in scripts[0]
                                    for n in ("rc", "pid", "out", "err", "stdin", "argv.json")), scripts[0])
                self.assertNotIn("relay.py", "\n".join(scripts))          # the first part's relay keeps running
                self.assertIn("unshare --mount --propagation private", scripts[-1])
                self.assertIs(iso.relay, relay)
                files = puts[-1]["files"]
                spec = json.loads(base64.b64decode(files[-1]["b64"]))
                self.assertEqual(spec["argv"], iso.sandbox.argv(cmd, network=True, timeout_s=900,
                                                                env={"TZ": "America/New_York"}))
                self.assertEqual(base64.b64decode(files[0]["b64"]), b"the message")
                self.assertEqual((p.pid, p.returncode, p.off, iso.proc), (4343, None, {"out": 0, "err": 0}, p))
                sm.assert_called_once()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_failed_route_check_before_the_resume_does_not_rerun_the_night(self):
        """Re-review B1 (jh-tunnel-night): lineage 11 resumes below 5 wins and ships from 2, so the first part can hold
        a passing rehearsal. A failed route check before the resume raises nothing (stage/round.py would rerun the
        whole night and lose that library): it is recorded, and the resumed part starts on the box as before."""
        from night.tests.test_remote import FakeHost
        from night import remote as R
        tmp = Path(tempfile.mkdtemp())
        try:
            with mock.patch.dict(os.environ, {"FLEET_DIR": str(tmp / "fleet")}):
                fh = FakeHost(tmp)
                fh.canned["put.py"] = (0, b"PUT_OK\n", b"")
                fh.canned["bash -s"] = (0, b"pid=4343\nrc=\n", b"")
                rt = tmp / "floor" / "rt" / "abc"
                (rt / "py" / "lib" / "python3.12").mkdir(parents=True, exist_ok=True)
                nd = tmp / "floor" / "n-0123456789"
                iso = R.RemoteIsolation(rt, network=True, host=fh.host)
                iso.dir, iso.work, iso.home, iso.spool = nd, nd / "work", nd / "home", nd / "spool"
                for d in (iso.work, iso.home, iso.spool / "req", iso.spool / "resp", nd / "gw"):
                    d.mkdir(parents=True, exist_ok=True)
                for d in ("spool/req", "spool/resp", ".agent", "gw"):
                    (Path(fh.map(str(nd))) / d).mkdir(parents=True, exist_ok=True)
                iso.sandbox = SB.Sandbox(rt=iso.rt, work=iso.work, home=iso.home, uid=1002, gid=1002, gw_dir=nd / "gw",
                                         rw=[(iso.spool, iso.spool_inside)])
                first = R.RemoteProc(iso, 4242, None, None)
                first.returncode = 0
                iso.proc, iso.relay = first, R.RemoteRelay()

                def no_route(*a, **k):
                    raise R.NoModelRoute("night box jh-night-x: no model through its tunnel (http 529; then timed out)")
                with mock.patch.object(SB.Sandbox, "write_identity"), mock.patch.object(iso, "start_mirror") as sm, \
                        mock.patch.object(R, "night_route", no_route):
                    p = iso.agent_again(["/opt/phi/phi", "-p", "--continue"], timeout_s=900, stdout=None, stderr=None,
                                        env={})
                self.assertEqual((p.pid, iso.proc), (4343, p))            # the resumed part started
                sm.assert_called_once()
                self.assertIn("no model through its tunnel", iso.route_resume["failed"])
                self.assertIn("resume_route_s", iso.t)
                self.assertNotIn("checks", iso.route_resume)              # a failed check's record, not a passed one's
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


DATA = Path("/data/jane-hegemon/runs/lineage-9/rounds")


@unittest.skipUnless(DATA.is_dir(), "lineage 9's recorded nights are not on this machine")
class Lineage9Replay(unittest.TestCase):
    """(g) The rule at the recorded end of each of lineage 9's 8 nights (min_last_wins 8: the rule on lineage 9's own
    shipped nights; min_left_min 30): only the champion's night 0 (3 - 0 with 72 min and a rehearsal left) fires."""

    def test_only_the_champion_night_0(self):
        fired = {}
        for nj in sorted(DATA.glob("*/night/night.json")):
            out = RR.replay(nj.parent, {"min_last_wins": 8, "min_left_min": 30})
            fired[nj.parent.parent.name] = out["fire"]
        self.assertEqual(len(fired), 8)
        self.assertEqual([k for k, v in fired.items() if v], ["g0-jane-harness-seed"])


if __name__ == "__main__":
    unittest.main()
