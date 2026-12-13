"""night/scripted_agent.py (JANE_NIGHT_AGENT=scripted): the deterministic crystallizer. Mining rules, the generated
library and its tests, and a whole night through night.run.run_night + local_night (LocalIsolation, the real rehearse
spool client, a fake rehearsal rig): it ships r2 at cost 0. No network, no sudo, no model."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from night import run as NR
from night import scripted_agent as S
from veil.core import lint
from veil.logs import OUTSIDE
from veil.tests.fixtures import make_library, make_shift

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CLEAR = ("JANE_LLM_API", "JANE_NIGHT_AGENT", "JH_NIGHT_ISOLATION", "JH_DEMO_NIGHT_MIN", "JANE_AGENT_DEADLINE")


def row(kind="decide", who="you", choice="REGRASP", fk="grasp missed", done=True, **kw) -> dict:
    return {"kind": kind, "who": who, "ok": True, "choice": choice, "failure_kind": fk,
            "next_attempt": {"done": done, "reason": ""}, **kw}


class Mining(unittest.TestCase):
    def test_learns_the_answer_that_worked(self):
        calls = [row(), row(), row(done=False), row(choice="REPLAN_TO_OBSERVED", done=False),
                 row(who="Jev", choice="REPLAN_TO_OBSERVED", fk="no ball in view at # mm"),
                 row(who="fast layer", choice="RETRY_STAGE", fk="arm stalled"),            # the fast layer: not evidence
                 row(choice="GIVE_UP", fk="lid stuck"),                                    # never learned
                 row(choice="WAIT_CLEAR", fk="hand in the way", done=False),               # never worked
                 row(choice="RETRY_STAGE", fk="replaced", replaced_by="you"),              # not the step taken
                 row(kind="accept", fk="grasp missed"), {"kind": "decide", "who": "you"}]
        learned, tally = S.mine(calls)
        self.assertEqual(learned, {"grasp missed": {"action": "REGRASP", "worked": 2, "given": 3},
                                   "no ball in view at # mm": {"action": "REPLAN_TO_OBSERVED", "worked": 1, "given": 1}})
        self.assertEqual(tally["grasp missed"]["REPLAN_TO_OBSERVED"], [0, 1])
        self.assertNotIn("arm stalled", tally)
        self.assertNotIn("lid stuck", tally)

    def test_half_the_time_at_least(self):
        learned, _ = S.mine([row(), row(done=False), row(done=False)])
        self.assertEqual(learned, {})
        learned, _ = S.mine([row(), row(done=False)])
        self.assertEqual(learned["grasp missed"]["action"], "REGRASP")

    def test_deterministic(self):
        calls = [row(fk=f"kind {i}", choice=c) for i in range(20) for c in ("REGRASP", "RETRY_STAGE")]
        self.assertEqual(S.mine(calls), S.mine(list(reversed(calls))))
        self.assertEqual(len(S.mine(calls)[0]), S.MAX_LEARNED)


def workspace(tmp: Path, calls: list[dict], k: int = 1) -> Path:
    work = tmp / "work"
    make_library(work / "lib", k=k)
    (work / "shiftlogs").mkdir(parents=True)
    (work / "shiftlogs" / "calls.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls))
    (work / "shiftlogs" / "index.md").write_text("# Shift logs\n\n- WO-0001 2026-11-17 07:00 bench 1: done\n")
    return work


class Library(unittest.TestCase):
    def run_agent(self, work: Path, *extra) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(REPO / "night" / "scripted_agent.py"), "--work", str(work),
                               "--no-rehearse", *extra], input="Good evening.", capture_output=True, text=True,
                              timeout=300)

    def test_writes_a_library_that_passes_its_tests_and_the_veil(self):
        tmp = Path(tempfile.mkdtemp())
        work = workspace(tmp, [row(), row(fk="no straight-line path (descend to hover)", choice="RETRY_STAGE")], k=3)
        r = self.run_agent(work)
        self.assertEqual(r.returncode, 0, r.stderr)
        lib = work / "lib" / "library"
        src = (lib / "r4.py").read_text()
        self.assertIn("from . import r3 as _prev", src)
        for p in (lib / "r4.py", lib / "test_r4.py", work / "night-report.md"):
            text = p.read_text()
            self.assertEqual([h.word for h in lint(text)], [], p.name)
            self.assertIsNone(OUTSIDE.search(text), p.name)
        report = (work / "night-report.md").read_text()
        self.assertIn("Library r3 -> r4.", report)
        self.assertIn("| grasp missed | REGRASP | 1 / 1 |", report)
        self.assertIn("test_r4: pass", report)
        # the library itself: r3's class underneath, the learned answers on top
        env = {**os.environ, "PYTHONPATH": str(work / "lib")}
        code = ("from library import r4\n"
                "lib = r4.make(None)\n"
                "assert lib.version == 'r4' and lib.default_decide('P4a', {}, {})['action'] == 'RETRY_STAGE'\n"
                "d = lib.decide('P4a', {}, {'reason': 'Grasp missed (2 tries)'}, [], {}, {}, 'grasp')\n"
                "assert d == {'action': 'REGRASP', 'confident': True, 'reflex': 'r4:learned:regrasp'}, d\n"
                "d = lib.decide('P4a', {}, {'reason': 'pick: no straight-line path (descend to hover)'}, [], {}, {}, '')\n"
                "assert d['action'] == 'RETRY_STAGE', d\n"
                "assert lib.decide('P4a', {'reason': 'something new'}, {}, [], {}, {}, '') is None\n")
        p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60, cwd=tmp)
        self.assertEqual(p.returncode, 0, p.stderr)
        # the event stream prices at 0 with night.run's own parser
        stream = tmp / "phi.jsonl"
        stream.write_text(r.stdout)
        u = NR.phi_usage(stream)
        self.assertEqual((u["usd"], u["errors"]), (0.0, 0))
        self.assertGreaterEqual(u["tool_calls"], 5)

    def test_nothing_learned_is_still_a_valid_library(self):
        tmp = Path(tempfile.mkdtemp())
        work = workspace(tmp, [row(who="fast layer")])
        r = self.run_agent(work)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("LEARNED = {}", (work / "lib" / "library" / "r2.py").read_text())
        self.assertIn("unchanged in behaviour", (work / "night-report.md").read_text())

    def test_same_logs_same_bytes(self):
        a, b = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        calls = [row(), row(fk="no ball in view", choice="REPLAN_TO_OBSERVED")]
        for t in (a, b):
            self.assertEqual(self.run_agent(workspace(t, calls)).returncode, 0)
        for rel in ("lib/library/r2.py", "lib/library/test_r2.py"):
            self.assertEqual((a / "work" / rel).read_bytes(), (b / "work" / rel).read_bytes())


class WholeNight(unittest.TestCase):
    def test_a_scripted_night_ships_at_cost_zero(self):
        tmp = Path(tempfile.mkdtemp())
        run = tmp / "runs" / "demo-1"
        rd = run / "rounds" / "c3"
        day = rd / "shifts" / "day"
        jane = [{"kind": "decide", "src": "l2j", "t_apply": 4.0, "ok": True, "choice": "REGRASP",
                 "why": "the ball is still in the dish", "failure": "grasp missed", "log": []}]
        for i, seed in enumerate((940101, 940102, 940103)):
            make_shift(day, "P4a/v2:stall_long/hard", seed, rep=i, calls=jane, floor_wo=f"WO-{7001 + i}")
        lib_in = make_library(tmp / "libs" / "base-r1")
        harness = tmp / "cand"
        for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"):
            (harness / rel).parent.mkdir(parents=True, exist_ok=True)
            (harness / rel).write_text((REPO / "jane" / rel).read_text())
        seen = []

        def rehearse_fn(cells, library_pkg_dir, baseline_pkg_dir):
            seen.append(sorted(p.name for p in (Path(library_pkg_dir) / "library").glob("r*.py")))
            new = [{**c, "valid": True, "success": True, "strict": True, "usd": 0.0} for c in cells]
            old = [{**c, "valid": True, "success": i % 2 == 0, "strict": True, "usd": 0.0} for i, c in enumerate(cells)]
            return {"new": new, "old": old}

        recipe = {"night_max_min": 5, "max_rehearsals": 2, "max_cells": 84, "ship": {"wins_minus_losses_min": 0}}
        env = {k: v for k, v in os.environ.items() if k not in CLEAR}
        env.update(JH_NIGHT_ISOLATION="local", JANE_LLM_API="scripted", JH_DEMO_NIGHT_MIN="3")
        err = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stderr(err):
            iso, drv = NR.local_night(tmp / "floor")
            iso.test_cmd = [sys.executable, "-m", "unittest", "discover", "-s", "library", "-p", "{test}", "-t", "."]
            res = NR.run_night(rd, lib_in, [day], harness, recipe, rehearse_fn, library_out=tmp / "libs" / "out",
                               events_path=run / "events.jsonl", candidate="c3",
                               driver={**drv, "day": "2026-11-17"}, isolation=iso)
        self.assertEqual(drv["night_agent"], "scripted")
        self.assertTrue(res["shipped"], (res["ship_reason"], (rd / "night" / "agent.stderr.log").read_text()[-2000:]))
        self.assertEqual(res["version_out"], "r2")
        self.assertEqual(res["usd"], 0.0)
        self.assertIn("cap 3 min", err.getvalue())   # JH_DEMO_NIGHT_MIN on a demo run dir
        self.assertEqual(seen, [["r1.py", "r2.py"]])
        out = Path(res["library_out"]) / "library" / "r2.py"
        self.assertIn('"grasp missed"', out.read_text())
        self.assertIn('"action": "REGRASP"', out.read_text())
        report = Path(res["report"]).read_text()
        self.assertIn("| grasp missed | REGRASP | 3 / 3 |", report)
        self.assertIn("wins 1, losses 0", report)


if __name__ == "__main__":
    unittest.main()
