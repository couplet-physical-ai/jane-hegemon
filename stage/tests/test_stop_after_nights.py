"""R2-FA4-A2 (Gate 5 rehearsal scope): JH_REHEARSE_STOP_AFTER_NIGHTS=1 (scripts/rehearse.py --stop-after-nights).
The round runs its day and its nights, then exits before any dev / guard arm; unset, the round is exactly as before.
Fake world (no lanes, no LLM), the same harness as test_speed_round."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import rehearsecap as RC
from stage import round as R

FLAGS = ("JH_DEV_PER_NIGHT", "JH_GUARD_WITH_DEV", "JH_NIGHT_SLOTS", "JH_TIMING_EVENTS", "JH_DEV_SPECULATE",
         "JH_REHEARSE_STOP_AFTER_NIGHTS", "JH_REHEARSE_OUT", *RC.KNOBS)
LEVERS = {"JH_DEV_PER_NIGHT": "1", "JH_GUARD_WITH_DEV": "1", "JH_TIMING_EVENTS": "1"}   # as scripts/rehearse.py sets them


def exam() -> dict:
    return {**R.EXAM, "nights": 2, "reps": 2, "conditions": ["nominal", "v1:nudge_ball"], "profiles": ["reg", "hard"],
            "guard_profiles": ["reg"], "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000,
                                                 "guard_base": 961000},
            "seed_scheme": {"kind": "per-cell", "stride": 20}}


def scen(e: dict, profiles: str = "profiles") -> list[str]:
    return [f"P4a/{c}/{p}" for c in e["conditions"] for p in e[profiles]]


class StopAfterNights(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-stop-nights-"))
        self.env = mock.patch.dict(os.environ, {})
        self.env.start()
        for f in FLAGS:
            os.environ.pop(f, None)
        self.exam = exam()
        self.p = [mock.patch.object(R, "EXAM", self.exam), mock.patch.object(R, "LIBS", self.tmp / "libs")]
        for p in self.p:
            p.start()
        self.out = self.tmp / "rehearse-out"
        self.out.mkdir()
        (self.out / RC.MARKER).write_text("{}")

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

    def run_dir(self, name: str, guard_req: bool = True) -> tuple[Path, Path]:
        run = self.tmp / name
        rd = run / "rounds" / "g0-seed"
        rd.mkdir(parents=True)
        if guard_req:   # the pack writes gen 0's guard request before the round (pack.ts, JH_GUARD_WITH_DEV)
            (rd / "g0-guard.scenarios.json").write_text(json.dumps({"scenarios": scen(self.exam, "guard_profiles"),
                                                                    "reps": self.exam["reps"]}))
        return run, rd

    @staticmethod
    def events(run: Path) -> list[dict]:
        p = run / "events.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []

    @staticmethod
    def strip(rows: list[dict]) -> list[dict]:
        return [{k: v for k, v in r.items() if k not in ("wall_s", "lane_s")} for r in rows]

    def test_day_and_both_nights_then_exit_before_any_dev_or_guard_arm(self):
        os.environ.update(LEVERS, JH_REHEARSE_OUT=str(self.out), JH_REHEARSE_STOP_AFTER_NIGHTS="1")
        run, rd = self.run_dir("lineage-stop")
        with self.assertRaises(SystemExit) as cm:
            R.do_round(run, "g0-seed", self.cand(), True)
        self.assertEqual(cm.exception.code, RC.STOP_AFTER_NIGHTS_RC)
        arms = sorted(p.name for p in (rd / "arms").glob("*.json"))
        self.assertEqual(arms, ["day.json"])                       # no dev-off*, dev-on*, g0-guard*, spec-* arm
        self.assertFalse((rd / "spec").exists())
        ev = self.events(run)
        self.assertEqual([e for e in ev if e.get("event") == "arm-started" and e.get("split") != "train"], [])
        self.assertEqual(sorted(e.get("night") for e in ev if e.get("event") == "dream-finished"), [0, 1])   # both nights
        self.assertFalse(any(e.get("event") == "dev-early" for e in ev))
        self.assertEqual(sum(e.get("event") == "rehearse-stopped-after-nights" for e in ev), 1)
        mk = json.loads((rd / RC.STOP_MARKER).read_text())
        self.assertEqual(mk["nights"], 2)
        self.assertEqual(len(mk["library_outs"]), 2)
        self.assertEqual(mk["night_dirs"], [str(rd / "night"), str(run / "rounds" / "g0-seed.n1" / "night")])
        st = json.loads((rd / "round.json").read_text())
        self.assertNotIn("dev-off", st["phases"])
        self.assertFalse(st.get("done"))                            # never a finished round: the core cannot score it
        self.assertEqual(len(st["library_outs"]), 2)

    def test_the_day_and_the_nights_are_those_of_the_full_round(self):
        os.environ.update(LEVERS)
        full_run, full_rd = self.run_dir("lineage-full")
        st = R.do_round(full_run, "g0-seed", self.cand("a"), True)   # unset: the round as before, dev + guard inside
        self.assertTrue(st["done"])
        self.assertTrue((full_rd / "arms" / "dev-off.json").exists())
        self.assertTrue((full_rd / "arms" / "g0-guard-n1.json").exists())
        os.environ.update(JH_REHEARSE_OUT=str(self.out), JH_REHEARSE_STOP_AFTER_NIGHTS="1")
        stop_run, stop_rd = self.run_dir("lineage-stop2")
        with self.assertRaises(SystemExit):
            R.do_round(stop_run, "g0-seed", self.cand("a"), True)
        day = lambda rd: self.strip(json.loads((rd / "arms" / "day.json").read_text()))  # noqa: E731
        self.assertEqual(day(full_rd), day(stop_rd))
        night = lambda run: [{k: v for k, v in e.items() if k not in ("ts",)} for e in self.events(run)  # noqa: E731
                             if e.get("event") in ("dream-started", "dream-finished")]
        self.assertEqual(sorted(map(json.dumps, night(full_run))), sorted(map(json.dumps, night(stop_run))))
        st_stop = json.loads((stop_rd / "round.json").read_text())
        self.assertEqual(st["nights"], st_stop["nights"])

    def test_unset_is_off_and_never_reads_the_marker(self):
        self.assertFalse(R.stop_after_nights(self.tmp / "x"))
        self.assertFalse(RC.stop_after_nights())

    def test_refused_outside_a_rehearsal_before_the_day(self):
        os.environ["JH_REHEARSE_STOP_AFTER_NIGHTS"] = "1"           # no JH_REHEARSE_OUT marker
        run, rd = self.run_dir("lineage-x", guard_req=False)
        with self.assertRaises(RC.RehearsalRefused):
            R.do_round(run, "g0-seed", self.cand(), True)
        self.assertFalse((rd / "arms").exists())                    # refused before the day arm
        os.environ["JH_REHEARSE_OUT"] = str(self.out)
        with self.assertRaises(RC.RehearsalRefused):
            RC.stop_after_nights(Path("/data/jane-hegemon/runs/lineage-14"))   # never on a lineage's run dir
        os.environ["JH_REHEARSE_STOP_AFTER_NIGHTS"] = "yes"
        with self.assertRaises(RC.RehearsalRefused):
            RC.stop_after_nights(run)                              # a typo is not "off"


if __name__ == "__main__":
    unittest.main()
