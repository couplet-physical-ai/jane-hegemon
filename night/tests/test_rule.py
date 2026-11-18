"""The night's ship rule per lineage (D34): lineage 2 (no `night` exam key) byte for byte as before; lineage 3+
(`night: {rerun_discordant, ship_floor}`) repeats the discordant orders on both libraries, counts majorities and ships
only above a floor. Fake rigs only: no fleet, no network, no model."""
import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from night.run import night_rule, readme, ship_bar, ship_check
from night.spool import RehearsalService, majority, score_repeated, table_repeated
from night.tests import l2_golden as G
from veil.core import lint
from veil.logs import hits
from veil.tests.fixtures import make_library

RULE = {"rerun_discordant": 2, "ship_floor": 2}


class Lineage2Unchanged(unittest.TestCase):
    """Goldens written by the code before the lineage-3 rule (04966b7): the recorded lineage-2 rehearsal (84 orders,
    5 W / 2 L) and two whole fake nights give the same answer text, events, rehearsal files, README and ship decision."""

    @classmethod
    def setUpClass(cls):
        cls.golden = json.loads(G.GOLDEN.read_text())

    def test_recorded_rehearsal(self):
        got = json.loads(json.dumps(G.recorded_rehearsal()))
        want = self.golden["recorded"]
        for k in want:
            self.assertEqual(got[k], want[k], k)
        self.assertEqual(got["ship"]["0"][:2], [True, "ok"])

    def test_fake_nights(self):
        for mode in ("ship", "lose"):
            got = G.fake_night(mode)
            got.pop("res")
            got = json.loads(json.dumps(got))
            want = self.golden[f"fake_night_{mode}"]
            for k in want:
                self.assertEqual(got[k], want[k], f"{mode}: {k}")

    def test_no_key_is_the_old_rule(self):
        self.assertIsNone(night_rule(None))
        self.assertIsNone(night_rule({}))
        exam = json.loads((G.HERE.parents[1] / "pack" / "exams" / "lineage-2.json").read_text())
        self.assertNotIn("night", exam)
        recipe = {"ship": {"wins_minus_losses_min": 0}}
        self.assertEqual(readme(1, 84, recipe, "06:00", 120), readme(1, 84, recipe, "06:00", 120, None))


class Majority(unittest.TestCase):
    def test_majority_of_three(self):
        self.assertEqual(majority(["done", "not done", "done"], 3), "done")
        self.assertEqual(majority(["done", "not done", "disturbed station"], 3), "not done")        # tie of the two
        self.assertEqual(majority(["disturbed station", "disturbed station", "done"], 3), "disturbed station")
        self.assertEqual(majority(["done", "not run", "done"], 3), "done")             # 2 of 3 still a majority
        self.assertEqual(majority(["done", "not run", "not done"], 3), "not run")      # a missing run does not vote
        self.assertEqual(majority(["done"], 3), "not run")                             # no repeats ran
        self.assertEqual(majority(["done", "done", "not done", "not done", "done"], 5), "done")
        self.assertEqual(majority(["done", "done", "not done", "not done", "not run"], 5), "not run")

    def test_rule_validation(self):
        self.assertEqual(night_rule({"rerun_discordant": 2, "ship_floor": 2}), RULE)
        for bad in ({"rerun_discordant": -1}, {"ship_floor": -2}, {"rerun_discordant": 9}, {"reruns": 2}):
            with self.assertRaises(ValueError):
                night_rule(bad)


def row(c: dict, state: str) -> dict:
    return {**c, "valid": state != "inv", "success": state == "done", "strict": True, "usd": 0.05}


class RecordedRehearsalRepeated(unittest.TestCase):
    """The recorded lineage-2 rehearsal (84 orders, first pass 5 W / 2 L) under the lineage-3 rule, with a fake rig
    whose repeats confirm some discordant orders and not others."""

    def setUp(self):
        self.fx = json.loads(G.FIXTURE.read_text())
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-rule-"))
        self.work = self.tmp / "work"
        lib = make_library(self.work / "lib")
        (lib / "library" / "r2.py").write_text("from .r1 import *  # noqa\n")
        (lib / "library" / "test_r2.py").write_text("")
        self.base = make_library(self.tmp / "base")
        new = {(r["scenario"], r["seed"]): r for r in self.fx["rows"]["new"]}
        old = {(r["scenario"], r["seed"]): r for r in self.fx["rows"]["old"]}
        ok = lambda r: bool(r["valid"] and r["success"] and r.get("strict") is not False)  # noqa: E731
        keys = [(c["scenario"], c["seed"]) for c in self.fx["cells"]]
        self.wins = [k for k in keys if ok(new[k]) and not ok(old[k])]
        self.losses = [k for k in keys if ok(old[k]) and not ok(new[k])]
        self.assertEqual((len(self.wins), len(self.losses)), (5, 2))
        W, L = self.wins, self.losses
        # repeat i -> (new, old) per discordant order
        self.plan = {W[0]: {1: ("done", "nd"), 2: ("done", "nd")},       # a real win
                     W[1]: {1: ("done", "nd"), 2: ("done", "nd")},       # a real win
                     W[2]: {1: ("inv", "nd"), 2: ("done", "nd")},        # a real win, one repeat cut off: 2 of 3 done
                     W[3]: {1: ("done", "done"), 2: ("done", "done")},   # noise: the current library does it too
                     W[4]: {1: ("done", "done"), 2: ("done", "inv")},    # current: not done, done, cut off -> not run
                     L[0]: {1: ("nd", "done"), 2: ("nd", "done")},       # a real loss
                     L[1]: {1: ("done", "done"), 2: ("done", "done")}}   # noise
        self.calls, self.events = [], []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rig(self, cells, lib, base, rerun=0, deadline=None):
        self.calls.append({"n": len(cells), "rerun": rerun, "deadline": deadline, "lib": lib, "base": base,
                           "keys": sorted((c["scenario"], c["seed"]) for c in cells)})
        if not rerun:
            return {"new": [dict(r) for r in self.fx["rows"]["new"]], "old": [dict(r) for r in self.fx["rows"]["old"]]}
        out = {"new": [], "old": []}
        for c in cells:
            n, o = self.plan[(c["scenario"], c["seed"])][rerun]
            out["new"].append(row(c, n))
            out["old"].append(row(c, o))
        return out

    def rehearse(self, **kw) -> tuple[RehearsalService, dict]:
        spool = self.tmp / "spool"
        (spool / "req").mkdir(parents=True, exist_ok=True)
        svc = RehearsalService(spool=spool, orders=self.fx["orders"], rehearse_fn=self.rig, baseline_pkg=self.base,
                               snap_root=self.tmp / "snaps", copy_in=lambda s, d: shutil.copytree(s, d, symlinks=True),
                               max_rehearsals=3, max_cells=84, work_inside=str(self.work), on_event=self.events.append,
                               rerun_discordant=2, ship_bar=2, **kw)
        svc._handle("r1", {"id": "r1", "library": f"{self.work}/lib", "orders": "all"})
        return svc, json.loads((spool / "resp" / "r1.json").read_text())

    def test_discordant_orders_repeated_to_majority(self):
        svc, resp = self.rehearse()
        self.assertEqual(resp["status"], "ok", resp)
        # first pass on all 84; then two repeats, each of the 7 discordant orders only, the same library snapshot and
        # the baseline package (round.py runs that baseline fresh, never from its cache)
        calls = sorted(self.calls, key=lambda c: c["rerun"])   # the two repeats run in parallel
        self.assertEqual([(c["n"], c["rerun"]) for c in calls], [(84, 0), (7, 1), (7, 2)])
        self.assertEqual(calls[1]["keys"], sorted(self.wins + self.losses))
        self.assertEqual(calls[2]["keys"], calls[1]["keys"])
        self.assertEqual({c["lib"] for c in self.calls}, {self.calls[0]["lib"]})
        self.assertEqual({c["base"] for c in self.calls}, {str(self.base)})
        sc = svc.last_ok().score
        self.assertEqual((sc["first_pass_wins"], sc["first_pass_losses"]), (5, 2))
        self.assertEqual((sc["wins"], sc["losses"], sc["reran"], sc["repeats_run"]), (3, 1, 7, 2))
        self.assertEqual((sc["first_pass_paired"], sc["paired"]), (84, 83))           # W[4]: no majority, not run
        by = {o["work_order"]: o for o in sc["orders"]}
        wo = {(c["scenario"], c["seed"]): w for w, c in self.fx["orders"].items()}
        self.assertEqual(by[wo[self.wins[2]]]["runs_new"], ["done", "not run", "done"])
        self.assertEqual((by[wo[self.wins[3]]]["new"], by[wo[self.wins[3]]]["old"]), ("done", "done"))
        self.assertEqual(by[wo[self.wins[4]]]["old"], "not run")
        self.assertTrue(by[wo[self.losses[0]]]["loss"] and not by[wo[self.losses[1]]]["loss"])
        self.assertEqual(sum(o.get("repeated", False) for o in sc["orders"]), 7)    # concordant orders: one run
        # what Jane reads: majorities, the repeats spelled out, the note, the first-time counts and the bar; veil-clean
        text = resp["text"]
        self.assertIn(f"| {wo[self.wins[0]]} | done | not done | win, repeated: new done 3 of 3, current done 0 of 3 |",
                      text)
        self.assertIn(f"| {wo[self.wins[3]]} | done | done | repeated: new done 3 of 3, current done 2 of 3 |", text)
        self.assertIn("were run twice more on each library; the table shows what most of the 3 runs did", text)
        self.assertIn("wins 3, losses 1, wins - losses = 2; both ran: 83 of 84", text)
        self.assertIn("first time, before the repeats: wins 5, losses 2", text)
        self.assertIn("lab ops ships at wins - losses of 2 or more", text)
        self.assertEqual(lint(text), [])
        self.assertEqual(hits(json.dumps(resp)), [])
        self.assertEqual((resp["first_pass_wins"], resp["first_pass_losses"], resp["reran"]), (5, 2, 7))
        # events: the old fields (majorities) plus the first pass, the repeats and the floor
        fin = [e for e in self.events if e["what"] == "rehearsal-finished"][-1]
        for k, v in {"wins": 3, "losses": 1, "paired": 83, "first_pass_wins": 5, "first_pass_losses": 2, "reran": 7,
                     "rerun": 2, "repeats_run": 2, "ship_floor": 2, "orders": 84}.items():
            self.assertEqual(fin[k], v, k)
        self.assertIn("wall_s", fin)
        self.assertTrue(any(e["what"] == "rehearsal-repeats-started" and e["orders"] == 7 for e in self.events))
        # the rows file keeps every repeat; spend counts the repeats too
        rows = svc.last_ok().rows
        self.assertEqual((len(rows["new"]), len(rows["old"]), len(rows["reruns"])), (84, 84, 2))
        first_usd = sum(float(r["usd"] or 0) for a in ("new", "old") for r in self.fx["rows"][a])
        self.assertAlmostEqual(sc["usd"], round(first_usd + 2 * 2 * 7 * 0.05, 4), places=3)

    def test_ship_floor(self):
        svc, _ = self.rehearse()
        last = svc.last_ok()
        recipe = {"max_cells": 84, "ship": {"wins_minus_losses_min": 0, "full_set_frac": 1.0}}
        self.assertEqual(ship_check(last, 84, recipe, 1, RULE)[:2], (True, "ok"))                       # 3 - 1 >= 2
        self.assertEqual(ship_check(last, 84, recipe, 1, {"rerun_discordant": 2, "ship_floor": 3})[:2],
                         (False, "last rehearsal wins - losses = 2 < 3"))
        # the recipe's knob can raise the bar above the exam's floor, never lower it
        hi = {**recipe, "ship": {"wins_minus_losses_min": 3}}
        lo = {**recipe, "ship": {"wins_minus_losses_min": -5}}
        self.assertEqual((ship_bar(hi, RULE), ship_bar(lo, RULE), ship_bar(lo, None)), (3, 2, 0))
        self.assertFalse(ship_check(last, 84, hi, 1, RULE)[0])
        self.assertTrue(ship_check(last, 84, lo, 1, RULE)[0])
        # under the old rule this same first pass (5 W / 2 L) would have shipped even at a floor of 3
        old = json.loads(G.GOLDEN.read_text())["recorded"]["ship"]
        self.assertEqual(old["3"][:2], [True, "ok"])

    def test_no_time_left_no_repeats(self):
        svc, resp = self.rehearse(deadline=time.time() + 30)        # under rerun_min_s before the night's end
        self.assertEqual([c["rerun"] for c in self.calls], [0])
        sc = svc.last_ok().score
        self.assertEqual((sc["wins"], sc["losses"], sc["paired"], sc["repeats_run"]), (0, 0, 77, 0))
        self.assertIn("could not be repeated before the night ends; they count as not run", resp["text"])
        self.assertIn("| not run | not run | first time: new done, current not done; not repeated |", resp["text"])
        self.assertEqual(lint(resp["text"]), [])
        self.assertTrue(any(e["what"] == "rehearsal-repeats-skipped" for e in self.events))
        self.assertFalse(ship_check(svc.last_ok(), 84, {"max_cells": 84}, 1, RULE)[0])

    def test_repeats_get_the_deadline(self):
        d = time.time() + 3600
        self.rehearse(deadline=d)
        self.assertEqual([c["deadline"] for c in sorted(self.calls, key=lambda c: c["rerun"])], [None, d, d])

    def test_a_rig_failure_in_a_repeat_is_the_rigs(self):
        real = self.rig

        def broken(cells, lib, base, rerun=0, deadline=None):
            if rerun == 2:
                raise RuntimeError("rig down")
            return real(cells, lib, base, rerun, deadline)

        self.rig = broken
        svc, resp = self.rehearse()
        self.assertEqual(resp["status"], "error")
        self.assertIn("does not count", resp["text"])
        self.assertEqual(svc.used(), 0)


class TableText(unittest.TestCase):
    """Every variant of the new table text and README lines is veil-clean."""

    def test_veil_clean(self):
        orders = [{"work_order": "WO-1001", "new": "done", "old": "not done", "win": True, "loss": False,
                   "repeated": True, "runs_new": ["done", "done", "not run"], "runs_old": ["not done"] * 3},
                  {"work_order": "WO-1002", "new": "disturbed station", "old": "done", "win": False, "loss": True}]
        for reran, run_ in ((0, 0), (1, 2), (1, 0)):
            for R in (1, 2, 4):
                sc = {"orders": orders, "wins": 1, "losses": 1, "paired": 2, "first_pass_wins": 2,
                      "first_pass_losses": 1, "reran": reran, "rerun": R, "repeats_run": run_}
                t = table_repeated(sc, 2, 1, "lib", 2)
                self.assertEqual(lint(t), [], t)
                self.assertEqual(hits(t), [], t)
        for R in (0, 1, 2, 3, 5):
            t = readme(1, 84, {}, "06:00", 120, {"rerun_discordant": R, "ship_floor": 2})
            self.assertEqual(lint(t.replace("learning.novel.judges", "")), [], t)   # the one allowed module name
            self.assertIn("its wins minus losses is at least 2,", t)
            self.assertEqual("twice more" in t, R == 2)
        self.assertIn("at least 0,", readme(1, 84, {}, "06:00", 120))


class FakeNightLineage3(unittest.TestCase):
    """A whole fake night under the lineage-3 rule (fake agent through the real client, a fake rig whose repeats either
    confirm the first pass's wins or show them to be the current library's bad luck)."""

    def night(self, repeats: str) -> dict:
        firsts: dict = {}

        def rig(cells, library_pkg_dir, baseline_pkg_dir, rerun=0, deadline=None):
            bad = "BAD" in (Path(library_pkg_dir) / "library" / "r2.py").read_text()
            new = [{**c, "valid": True, "success": not bad, "strict": True, "usd": 0.07} for c in cells]
            if not rerun:
                firsts.update({(c["scenario"], c["seed"]): i % 2 == 0 for i, c in enumerate(cells)})
                old_ok = [firsts[(c["scenario"], c["seed"])] for c in cells]
            else:   # "real": the current library fails these orders again; "noise": it does them this time
                old_ok = [repeats == "noise" for _ in cells]
            old = [{**c, "valid": True, "success": o, "strict": True, "usd": 0.07} for c, o in zip(cells, old_ok)]
            return {"new": new, "old": old}

        return G.fake_night("ship", rehearse_fn=rig, rule=dict(RULE))

    def test_confirmed_wins_ship_noise_does_not(self):
        real = self.night("real")
        noise = self.night("noise")
        self.assertTrue(real["res"]["shipped"], real["res"]["ship_reason"])
        self.assertFalse(noise["res"]["shipped"])
        self.assertEqual(noise["res"]["ship_reason"], "last rehearsal wins - losses = 0 < 2")
        for got, (w, fw) in ((real, (2, 2)), (noise, (0, 2))):
            res = got["res"]
            self.assertEqual((res["rehearsal"]["wins"], res["rehearsal"]["first_pass_wins"]), (w, fw))
            self.assertEqual((res["rehearsal"]["reran"], res["rehearsal"]["ship_floor"]), (2, 2))
            self.assertEqual(res["rule"], {**RULE, "ship_bar": 2})
            self.assertEqual(res["rehearsals"][0]["first_pass_wins"], 2)
            evs = got["events"]
            rf = [e for e in evs if e["event"] == "rehearsal-finished"]
            self.assertEqual(len(rf), 1)
            self.assertEqual((rf[0]["wins"], rf[0]["first_pass_wins"], rf[0]["reran"], rf[0]["ship_floor"],
                              rf[0]["round"], rf[0]["candidate"]), (w, 2, 2, 2, 1, "c3"))
            fin = evs[-1]
            self.assertEqual(fin["event"], "dream-finished")
            self.assertEqual((fin["rehearsal_wins"], fin["rehearsal_first_pass_wins"], fin["rehearsal_reran"],
                              fin["ship_floor"], fin["rerun_discordant"]), (w, 2, 2, 2, 2))
            # Jane's README and system prompt state the bar and the repeats; the table she read is veil-clean
            self.assertIn("its wins minus losses is at least 2,", got["readme"])
            self.assertIn("runs that order twice more on each", got["readme"])
            self.assertIn("at least 2,", got["system_prompt"])
            self.assertIn("were run twice more on each library", got["report"])
            self.assertIn("first time, before the repeats: wins 2, losses 0", got["report"])
            for t in (got["readme"], got["report"]):
                self.assertEqual(lint(t.replace("learning.novel.judges", "")), [])
            self.assertEqual(len(json.loads(got["rehearsal_files"]["rehearsal-1.json"])["rows"]["reruns"]), 2)


if __name__ == "__main__":
    unittest.main()


class NightTzTest(unittest.TestCase):
    """D46: exam night.tz sets the night's TZ (lineage 3+); absent, the sandbox's UTC is unchanged."""

    def test_tz_validated_and_passed(self):
        from night import run as R
        self.assertEqual(R.night_rule({"rerun_discordant": 2, "tz": "America/New_York"})["tz"], "America/New_York")
        self.assertEqual(R.night_tz(R.night_rule({"tz": "America/New_York"})), {"TZ": "America/New_York"})
        self.assertEqual(R.night_tz(R.night_rule({"rerun_discordant": 2})), {})
        self.assertEqual(R.night_tz(None), {})
        self.assertNotIn("tz", R.night_rule({"rerun_discordant": 2}))
        for bad in ("Mars/Olympus", "../etc/passwd", "UTC; rm -rf /", 5):
            with self.assertRaises(ValueError):
                R.night_rule({"tz": bad})

    def test_lineage3_exam_sets_tz(self):
        import json
        from pathlib import Path
        from night import run as R
        ex = json.loads((Path(__file__).resolve().parents[2] / "pack/exams/lineage-3.json").read_text())
        self.assertEqual(R.night_tz(R.night_rule(ex["night"])), {"TZ": "America/New_York"})
