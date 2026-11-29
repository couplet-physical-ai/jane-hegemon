"""scripts/night_timing.py RECLAIM-REDUCED (jh-l12-reclaimflag, overseer ruling 18:32Z Nov 29): a lineage-12 night whose
repeats a spot reclaim cut is flagged, with the evidence, and its discordant orders are listed as reduced (evidence for
neither arm). Synthetic night records, events, round logs and fleet files only.

    timeout 120 python3 -m unittest discover -s scripts/tests -p test_night_timing_reclaim.py
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "night_timing.py"

START = dt.datetime(2026, 12, 1, 2, 0, 0, tzinfo=dt.timezone.utc)
SPOT, OD = "i-0aaaaaaaaaaaaaaa1", "i-0bbbbbbbbbbbbbbb2"


def iso(minutes: float) -> str:
    return (START + dt.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def epoch(minutes: float) -> int:
    return int((START + dt.timedelta(minutes=minutes)).timestamp())


def hms(minutes: float) -> str:
    return (START + dt.timedelta(minutes=minutes)).strftime("%H:%M:%S")


def disc(seed: int, first: str, result: str, unfinished: int) -> dict:
    return {"scenario": "P4a/nominal/reg", "seed": seed, "first": first, "result": result,
            "runs_new": ["done"], "runs_old": ["not done"], "repeats_unfinished": unfinished}


def timing(cut: int = 0, skipped: int = 0) -> dict:
    d = [disc(940100, "win", "win" if not cut else "none", 4 if cut else 0), disc(940101, "loss", "loss", 0)]
    return {"started_at": START.isoformat(timespec="seconds"), "finish_min": 120.4, "cap_min": 120,
            "deciding_rehearsal": 1, "first_pass_cut": 0, "repeat_cells_cut": cut, "repeat_orders_skipped": skipped,
            "rehearsals": [{"n": 1, "status": "ok", "first_pass_done_min": 60.0, "repeats_done_min": 120.0,
                            "first_pass": {"orders": 76, "done": 76, "cut": 0},
                            "repeats": {"orders": 2, "cells": 8, "done": 8 - cut, "cut": cut,
                                        "skipped_orders": skipped},
                            "discordant": d}]}


class Run:
    """A run dir + fleet dir with one lineage-12 night of round `g1-cand` (night 0)."""

    def __init__(self, tmp: Path, t: dict | None, rid: str = "g1-cand"):
        self.run, self.fleet = tmp / "lineage-t", tmp / "fleet"
        (self.run / "rounds" / rid / "night").mkdir(parents=True)
        self.fleet.mkdir()
        (self.run / "rounds" / rid / "night" / "night.json").write_text(json.dumps(
            {"shipped": True, "wall_s": 7224, "hard_cap": {"cap_min": 120, "deadline": (START + dt.timedelta(minutes=120)).isoformat()},
             **({"timing": t} if t else {})}))
        (self.fleet / "state.json").write_text(json.dumps({"boxes": {
            SPOT: {"id": SPOT, "name": "jh-jh-l1-7", "lifecycle": "spot", "started_at": epoch(-600)},
            OD: {"id": OD, "name": "jh-jh-l1-13", "lifecycle": "on-demand", "started_at": epoch(-600)}}}))
        self.events: list[dict] = []
        self.log: list[str] = []
        self.muts: list[dict] = []
        self.launch("jh-11111111-001", SPOT, 10)

    def launch(self, lane: str, box: str, minute: float, cand: str = "g1-cand", night: int = 0) -> None:
        self.events.append({"ts": iso(minute), "event": "lane-launched", "candidate": cand, "phase": "rehearse",
                            "arm": "rehearse-abcdef12-new-r1", "night": night, "lane": lane, "box": box, "cells": 2})

    def lose(self, lane: str, box: str, minute: float, why: str = "box left the fleet (spot interruption / stopped)",
             started: bool = True, cand: str = "g1-cand", night: int = 0) -> None:
        self.log.append(f"[{hms(minute)}Z] lanes: lineage-t-{cand}-rehearse-9: lane {lane} on {box} lost: {why}")
        if started:
            self.events.append({"ts": iso(minute), "event": "shift-scored", "candidate": cand, "phase": "rehearse",
                                "arm": "rehearse-abcdef12-new-r1", "night": night, "lane": lane, "box": box,
                                "cell": "P4a/nominal/reg#0", "valid": False, "invalid_reason": f"lost: {why}"})

    def go(self, *extra: str) -> tuple[str, list]:
        (self.run / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in self.events))
        (self.run / "rounds" / "g1-cand" / "round.log").write_text("".join(x + "\n" for x in self.log))
        (self.fleet / "mutations.jsonl").write_text("".join(json.dumps(m) + "\n" for m in self.muts))
        argv = [sys.executable, str(SCRIPT), str(self.run), "--fleet", str(self.fleet)]
        out = subprocess.run(argv + list(extra), capture_output=True, text=True, timeout=60)
        js = subprocess.run(argv + ["--json"], capture_output=True, text=True, timeout=60)
        assert out.returncode == 0 and js.returncode == 0, out.stderr + js.stderr
        return out.stdout, json.loads(js.stdout)


class Reclaim(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-rc-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_reclaim_and_cut_repeats_is_flagged_and_reduced(self):
        r = Run(self.tmp, timing(cut=4))
        r.launch("jh-11111111-002", SPOT, 70)
        r.lose("jh-11111111-001", SPOT, 95.5)
        r.lose("jh-11111111-002", SPOT, 95.6, started=False)   # a lane whose cell had not started: round.log only
        text, js = r.go()
        rc = js[0]["reclaim"]
        self.assertTrue(rc["reclaim_reduced"])
        (g,) = rc["reclaims"]
        self.assertEqual((g["box"], g["box_name"], g["lifecycle"], g["at_min"], g["started_cells_lost"]),
                         (SPOT, "jh-jh-l1-7", "spot", 95.5, 1))
        self.assertEqual(sorted(g["lanes_lost"]), ["jh-11111111-001", "jh-11111111-002"])
        self.assertEqual(g["first_lost"], iso(95.5)[:19] + "Z")
        self.assertEqual(rc["repeats_cut"], [{"n": 1, "status": "ok", "cells_cut": 4, "orders_skipped": 0,
                                              "orders": 2, "ended_min": None}])
        self.assertEqual([(o["order"], o["first"], o["result"]) for o in rc["reduced_orders"]],
                         [("P4a/nominal/reg#940100", "win", "none"), ("P4a/nominal/reg#940101", "loss", "loss")])
        self.assertIn("RECLAIM-REDUCED", text)
        self.assertIn("### reclaim-reduced nights: 1", text)
        self.assertIn("reduced orders (2; evidence for neither arm)", text)
        self.assertIn("candidate  1  1  0  0  0  2", text)   # per arm: the reduced orders apart, none as W or L
        red, _ = r.go("--reduced")
        self.assertIn("P4a/nominal/reg#940101  first loss", red)
        self.assertNotIn("## candidate", red)

    def test_skipped_repeats_count_as_cut(self):
        r = Run(self.tmp, timing(skipped=2))
        r.lose("jh-11111111-001", SPOT, 100)
        _, js = r.go()
        self.assertTrue(js[0]["reclaim"]["reclaim_reduced"])

    def test_unreachable_then_restarted_by_itself_is_a_reclaim(self):
        r = Run(self.tmp, timing(cut=2))
        st = json.loads((r.fleet / "state.json").read_text())
        st["boxes"][SPOT]["started_at"] = epoch(150)   # the persistent spot request restarted it; no controller start
        (r.fleet / "state.json").write_text(json.dumps(st))
        r.lose("jh-11111111-001", SPOT, 90, why="box unreachable for 312 s")
        _, js = r.go()
        self.assertTrue(js[0]["reclaim"]["reclaim_reduced"])
        self.assertIn("restarted by itself", js[0]["reclaim"]["reclaims"][0]["what"])

    def test_cut_repeats_without_a_reclaim_are_not_flagged(self):
        cases = {
            "no loss at all": lambda r: None,
            "controller stop": lambda r: (r.lose("jh-11111111-001", SPOT, 95),
                                          r.muts.append({"ts": epoch(88), "op": "ec2 stop-instances", "ids": [SPOT],
                                                         "rc": 0})),
            "on-demand box": lambda r: (r.launch("jh-11111111-003", OD, 20), r.lose("jh-11111111-003", OD, 95)),
            "unreachable, network": lambda r: r.lose("jh-11111111-001", SPOT, 95, why="box unreachable for 366 s"),
            "lane ended": lambda r: r.lose("jh-11111111-001", SPOT, 95, why="lane ended without a result (exit 1)"),
            "outside the window": lambda r: r.lose("jh-11111111-001", SPOT, 125),
            "another night's lane": lambda r: (r.launch("jh-22222222-001", SPOT, 10, night=1),
                                               r.lose("jh-22222222-001", SPOT, 95, night=1)),
        }
        for name, setup in cases.items():
            with self.subTest(name):
                sub = self.tmp / name.replace(" ", "_").replace(",", "").replace("'", "")
                sub.mkdir()
                r = Run(sub, timing(cut=4))
                setup(r)
                text, js = r.go()
                rc = js[0]["reclaim"]
                self.assertFalse(rc["reclaim_reduced"], rc)
                self.assertEqual(rc["reduced_orders"], [])
                self.assertNotIn("RECLAIM-REDUCED", text)
                self.assertIn("### reclaim-reduced nights: 0", text)
                self.assertIn("candidate  1  0  0  1  1  0", text)   # deciding rehearsal: L 1, the cut order none
                if name in ("controller stop", "on-demand box", "unreachable, network", "lane ended"):
                    self.assertEqual(len(rc["lost_other"]), 1)   # printed as evidence, never a flag

    def test_a_reclaim_without_cut_repeats_is_not_flagged(self):
        r = Run(self.tmp, timing())
        r.lose("jh-11111111-001", SPOT, 95)
        text, js = r.go()
        rc = js[0]["reclaim"]
        self.assertFalse(rc["reclaim_reduced"])
        self.assertEqual(len(rc["reclaims"]), 1)
        self.assertIn("(reclaim, no repeats cut)", text)

    def test_no_reclaim_leaves_the_table_unchanged(self):
        r = Run(self.tmp, timing())
        text, js = r.go()
        self.assertIn("g1-cand  0  120.4  True  1  #1 ok fp 76/76 @60.0, rep 8/8 @120.0, cut 0, skipped 0\n", text)
        self.assertEqual(js[0]["reclaim"], {"reclaim_reduced": False, "repeats_cut": [], "reclaims": [],
                                            "lost_other": [], "reduced_orders": []})

    def test_a_night_before_the_timing_block_is_never_flagged(self):
        r = Run(self.tmp, None)
        r.lose("jh-11111111-001", SPOT, 95)
        text, js = r.go()
        self.assertIsNone(js[0]["reclaim"])
        self.assertIn("g1-cand  0  120.4  True  -  -\n", text)

    def test_start_from_the_hard_cap_when_started_at_is_missing(self):
        t = timing(cut=4)
        del t["started_at"]
        r = Run(self.tmp, t)
        r.lose("jh-11111111-001", SPOT, 95)
        _, js = r.go()
        self.assertTrue(js[0]["reclaim"]["reclaim_reduced"])
        self.assertEqual(js[0]["start"], iso(0)[:19] + "Z")


if __name__ == "__main__":
    unittest.main()
