"""jh-night-fromgen (Nov 24): night_env from_gen at the generation-0 boundary, the running label, the pack restart that
is no crash, the end rule before a crash restart, and the D105 champion repeat cut record at a driver stop.

    timeout 600 python3 -m unittest scripts.tests.test_night_fromgen

The L9 class runs on a frozen copy of lineage 9's live run files (taken 2026-11-24 ~12:45Z, generation 1 running,
the champion repeat at 185/559, 177/559, 105/108, 81/108 cells) in /data/jane-hegemon/diag/jh-night-fromgen-l9; it is
skipped where that copy is absent.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.tests import test_lineages as TL
from scripts.tests.test_lineages import L

REMOTE = {"JH_NIGHT_REMOTE": "1", "JH_NIGHT_CAMPAIGN": "jh-night"}
SNAP = Path("/data/jane-hegemon/diag/jh-night-fromgen-l9")


class Stops(TL.World_):
    """World_ with `systemctl --user stop` recorded (and the unit gone) instead of run."""

    def setUp(self):
        super().setUp()
        self.stops: list[str] = []
        self.order: list[str] = []
        orig = self.w.sh

        def sh(cmd, timeout, cwd=None, env=None, mutating=True):
            if cmd[:3] == ["systemctl", "--user", "stop"]:
                self.stops.append(cmd[3])
                self.order.append("stop")
                self.w.active.discard(cmd[3] + ".service")
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return orig(cmd, timeout, cwd, env, mutating)
        self.w.sh = sh
        L.DRIVER_DIR.mkdir(parents=True, exist_ok=True)

    def remote_file(self, n: int, **kw) -> None:
        (L.DRIVER_DIR / f"night-remote-lineage-{n}.json").write_text(json.dumps({"enabled": True, **kw}))


class NightFromGen(Stops):
    def setUp(self):
        super().setUp()
        self.run5 = self.runs / "lineage-5"
        self.run5.mkdir(parents=True)

    def test_from_gen_1_on_once_generation_0_is_finished(self):
        self.remote_file(5, from_gen=1)
        self.assertEqual(self.d.night_env(5), {})                       # gen 0 still running: no state.json
        (self.run5 / "state.json").write_text(json.dumps({"gen": 0}))   # gen 0 done (it writes no record.json)
        self.assertEqual(self.d.night_env(5), REMOTE)

    def test_from_gen_absent_is_remote_from_the_start(self):   # lineages 7-8
        self.remote_file(5)
        self.assertEqual(self.d.night_env(5), REMOTE)

    def test_from_gen_2_needs_gen_1_record(self):
        self.remote_file(5, from_gen=2)
        (self.run5 / "state.json").write_text(json.dumps({"gen": 0}))
        self.assertEqual(self.d.night_env(5), {})                       # generation 1 running
        (self.run5 / "gens/gen-1").mkdir(parents=True)
        (self.run5 / "gens/gen-1/record.json").write_text(json.dumps({"gen": 1, "winner": None}))
        self.assertEqual(self.d.night_env(5), REMOTE)

    def test_disabled_or_absent(self):
        self.assertEqual(self.d.night_env(5), {})
        (self.run5 / "state.json").write_text(json.dumps({"gen": 3}))
        (L.DRIVER_DIR / "night-remote-lineage-5.json").write_text(json.dumps({"enabled": False, "from_gen": 1}))
        self.assertEqual(self.d.night_env(5), {})


class Label(Stops):
    def test_running_label_names_the_generation_in_flight(self):
        self.w.active.add("jane-lineage-2.service")
        (self.r2 / "state.json").write_text((self.r2 / "state.json").read_text().replace('"gen": 2', '"gen": 0'))
        self.assertTrue(self.d.watch(2).startswith("lineage 2: running, gen 1 (0 verdicts written)"))
        (self.r2 / "state.json").write_text((self.r2 / "state.json").read_text().replace('"gen": 0', '"gen": 1'))
        self.assertTrue(self.d.watch(2).startswith("lineage 2: running, gen 2 (1 verdict written)"))
        (self.r2 / "state.json").unlink()
        self.assertTrue(self.d.watch(2).startswith("lineage 2: running, gen 0 (the seed's arms"))


class PackRestartNoCrash(Stops):
    """restart_for_pack's SIGTERM leaves no stop line: the next tick restarts it as a pack restart, outside the crash
    window (lineage 9's 09:38Z restart was logged as a crash)."""

    def setUp(self):
        super().setUp()
        self.w.active.add("jane-lineage-2.service")
        self.w.show["jane-lineage-2"] = {"InvocationID": "inv-1", "WorkingDirectory": str(L.LIVE),
                                         "ExecStart": "{ argv[]=node core/cli.ts run --generations 8 ; }"}
        st = self.r2 / "state.json"
        st.write_text(st.read_text().replace('"gen": 2', '"gen": 0'))
        (L.DRIVER_DIR / "pack-restart-lineage-2.json").write_text(json.dumps({"gen": 0, "why": "pack code"}))

    def test_pack_stop_is_restarted_as_pack_not_crash(self):
        t = self.w.now()
        crashes = [{"t": t - 600 * i, "at": "x", "kind": "crash", "why": "w", "argv": [], "rc": 0} for i in range(1, 5)]
        dj = json.loads((self.r2 / "driver.json").read_text()) if (self.r2 / "driver.json").exists() else {}
        dj["restarts"] = crashes
        (self.r2 / "driver.json").write_text(json.dumps(dj))
        self.d.tick()                                         # running, gen 0 done -> pack stop
        self.assertEqual(self.stops, ["jane-lineage-2"])
        self.assertEqual(self.driver_json(2)["pack_stop"]["invocation"], "inv-1")
        self.d.tick()                                         # unit gone, no stop line
        self.assertEqual(len(self.starts()), 1)
        dj = self.driver_json(2)
        self.assertEqual(dj["restarts"][-1]["kind"], "pack")
        self.assertIn("planned pack restart", dj["restarts"][-1]["why"])
        self.assertNotIn("pack_stop", dj)
        self.assertEqual(sum(1 for r in dj["restarts"] if r["kind"] == "crash"), 4)   # the window holds 4, not 5
        self.assertNotIn("BLOCKED", self.last_md())
        log = (self.r2 / "lineage.log").read_text()
        self.assertIn("(pack: the driver's planned pack restart", log)
        self.assertNotIn("restart lineage 2 (crash", log)

    def test_a_later_crash_is_still_a_crash(self):
        self.d.tick()
        self.d.tick()                                         # pack restart issued
        self.w.show["jane-lineage-2"] = dict(self.w.show["jane-lineage-2"], InvocationID="inv-2")
        self.d.tick()                                         # running again: new invocation captured
        self.w.active.discard("jane-lineage-2.service")
        with open(self.r2 / "lineage.log", "a") as f:
            f.write("hegemon: boom\n")
        self.d.tick()
        self.assertEqual([r["kind"] for r in self.driver_json(2)["restarts"]], ["pack", "crash"])


class EndRuleBeforeCrashRestart(Stops):
    """A crash after the end rule's verdict ends the lineage at once, even when the restart would be Blocked."""

    def test_end_rule_fires_in_the_not_running_branch(self):
        st = self.r2 / "state.json"
        st.write_text(st.read_text().replace('"gen": 2', '"gen": 3'))
        (self.r2 / "gens/gen-3").mkdir(parents=True)
        (self.r2 / "gens/gen-3/record.json").write_text(json.dumps({"gen": 3, "winner": None, "at": "x"}))
        (L.DRIVER_DIR / "end-rule-lineage-2.json").write_text(json.dumps({"gen": 3, "mode": "retained", "note": "t"}))
        self.w.digest2 = "0000000000000000"                    # a restart would raise Blocked (exam digest drift)
        with open(self.r2 / "lineage.log", "a") as f:
            f.write("hegemon: boom\n")
        self.d.tick()
        self.assertEqual(self.starts(), [])
        self.assertTrue((self.r2 / "END-REQUEST").exists())
        self.assertEqual(self.driver_json(2)["end_rule"]["result"], "fired")
        self.d.tick()                                          # END-REQUEST -> end
        self.assertTrue((self.r2 / "ended.json").exists() or self.w.unit_active("jane-lineage-2-final"))


def repeat_arms(run: Path, champ: str, tag: str, arms: dict[str, tuple[int, int]]) -> None:
    rd = run / "rounds" / champ
    rd.mkdir(parents=True, exist_ok=True)
    (rd / f"{tag}.scenarios.json").write_text(json.dumps({"scenarios": [], "reps": 4}))
    for arm, (done, total) in arms.items():
        p = rd / "shifts" / f"{tag}-{arm}" / "_lanes"
        p.mkdir(parents=True, exist_ok=True)
        cells = {f"c{i}": {"status": "done" if i < done else "todo"} for i in range(total)}
        (p / "state.json").write_text(json.dumps({"cells": cells, "rows": {k: {} for k in list(cells)[:done]}}))


class RepeatCut(Stops):
    """D105 (overseer, Nov 24): a driver stop never kills a champion repeat silently; never waits for it."""

    def setUp(self):
        super().setUp()
        st = self.r2 / "state.json"
        st.write_text(st.read_text().replace('"gen": 2', '"gen": 3'))
        (self.r2 / "gens/gen-3").mkdir(parents=True)
        (self.r2 / "gens/gen-3/record.json").write_text(json.dumps({"gen": 3, "winner": None, "at": "x"}))
        (L.DRIVER_DIR / "end-rule-lineage-2.json").write_text(json.dumps({"gen": 3, "mode": "retained", "note": "t"}))
        self.w.active.add("jane-lineage-2.service")
        repeat_arms(self.r2, "g0-jane-harness-seed", "g3-champ-repeat", {"off": (5, 9), "on": (2, 4)})
        orig = self.w.append

        def append(p, text):
            if Path(p).name in ("lineage.log", "events.jsonl") and "champion repeat" in text:
                self.order.append(Path(p).name)
            return orig(p, text)
        self.w.append = append

    def test_unfinished_repeat_recorded_before_the_stop(self):
        (L.DRIVER_DIR / "champion-repeat-lineage-2.json").write_text(json.dumps({"from_gen": 1}))
        out = self.d.end_rule(2, {}, "jane-lineage-2")
        self.assertIn("end rule fired at gen 3", out)
        self.assertEqual(self.order, ["lineage.log", "events.jsonl", "stop"])
        log = (self.r2 / "lineage.log").read_text()
        self.assertIn("champion repeat of generation 3 cut at the end of the lineage: N of M cells done per arm: "
                      "off 5/9, on 2/4", log)
        self.assertIn("shifts/g3-champ-repeat-*/_lanes/state.json", log)
        ev = [json.loads(x) for x in (self.r2 / "events.jsonl").read_text().splitlines()]
        self.assertTrue(any(e["event"] == "note" and "cut at the end" in e["summary"] for e in ev))
        self.assertIn("REPEAT: lineage 2: champion repeat of generation 3 cut", self.last_md())
        self.assertTrue((self.r2 / "rounds/g0-jane-harness-seed/shifts/g3-champ-repeat-off/_lanes/state.json").exists())

    def test_finished_repeat_no_record(self):
        (L.DRIVER_DIR / "champion-repeat-lineage-2.json").write_text(json.dumps({"from_gen": 1}))
        (self.r2 / "evals").mkdir()
        (self.r2 / "evals/g3-champ-repeat.json").write_text("[]")
        self.d.end_rule(2, {}, "jane-lineage-2")
        self.assertEqual(self.order, ["stop"])
        self.assertFalse((L.DRIVER_DIR / "repeat-cut-lineage-2.json").exists())

    def test_no_switch_nothing(self):
        self.d.end_rule(2, {}, "jane-lineage-2")
        self.assertEqual(self.order, ["stop"])
        self.assertFalse((L.DRIVER_DIR / "repeat-cut-lineage-2.json").exists())


def _old_lineages():
    """origin/main's lineages.py before this change (for the 'old code' side of the lineage-9 test)."""
    repo = Path(__file__).resolve().parents[2]
    r = subprocess.run(["git", "-C", str(repo), "show", "36ccfd36:scripts/lineages.py"], capture_output=True, text=True,
                       timeout=30)
    if r.returncode != 0:
        return None
    p = Path(tempfile.mkdtemp(prefix="jh-old-")) / "lineages_old.py"
    p.write_text(r.stdout)
    spec = importlib.util.spec_from_file_location("lineages_old", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(SNAP.is_dir(), "lineage 9 snapshot absent")
class L9(Stops):
    """Lineage 9 as it was at ~12:45Z (generation 1 running, the champion repeat unfinished)."""

    def setUp(self):
        super().setUp()
        self.run9 = self.runs / "lineage-9"
        shutil.copytree(SNAP / "run", self.run9)
        (self.live / "pack/exams").mkdir(parents=True, exist_ok=True)
        shutil.copy(SNAP / "exams/lineage-9.json", self.live / "pack/exams/lineage-9.json")
        for f in (SNAP / "driver").iterdir():
            shutil.copy(f, L.DRIVER_DIR / f.name)
        self.dj = json.loads((self.run9 / "driver.json").read_text())
        self.st = json.loads((self.run9 / "state.json").read_text())
        self.w.active.add("jane-lineage-9.service")

    def test_night_env_old_empty_new_remote(self):
        old = _old_lineages()
        if old is None:   # a git archive (CI's container, a fresh `git archive` copy) has no history to show it from
            self.skipTest("needs git history: 36ccfd36:scripts/lineages.py is not in this checkout")
        with mock.patch.multiple(old, RUNS=self.runs, DRIVER_DIR=L.DRIVER_DIR, LIVE=self.live):
            self.assertEqual(old.Driver(self.w).night_env(9), {})       # the fault: needs gens/gen-0/record.json
            self.assertEqual(old.Driver(self.w).night_env(10), {})
        self.assertEqual(self.d.night_env(9), REMOTE)
        r10 = self.runs / "lineage-10"                                  # lineage 10 at its 0 -> 1 restart
        r10.mkdir()
        self.assertEqual(self.d.night_env(10), {})                      # generation 0 running: devbox
        (r10 / "state.json").write_text(json.dumps({"gen": 0}))
        self.assertEqual(self.d.night_env(10), REMOTE)

    def test_now_nothing_fires_and_the_label(self):
        d = dict(self.dj)
        self.assertIsNone(self.d.end_rule(9, d, "jane-lineage-9"))
        self.assertIsNone(self.d.pack_restart(9, d, "jane-lineage-9"))
        self.assertEqual(self.stops, [])
        self.assertEqual(self.st["gen"], 0)

    def verdict(self, winner):
        (self.run9 / "gens/gen-1/record.json").write_text(json.dumps({"gen": 1, "winner": winner, "at": "x"}))
        st = dict(self.st, gen=1)
        if winner:
            st["promotions"] = [{"gen": 1, "id": winner, "label": "w"}]
            st["needsReeval"] = True
            st["champion"] = dict(st["champion"], id=winner)
        else:
            st["streak"] = 1
        (self.run9 / "state.json").write_text(json.dumps(st))

    def check_cut(self):
        log = (self.run9 / "lineage.log").read_text()
        arms = []
        for a in ("off", "off-n1", "on", "on-n1"):   # the snapshot's own counts (~185/559, 177/559, 105/108, 81/108)
            cells = json.loads((self.run9 / f"rounds/g0-jane-harness-seed/shifts/g1-champ-repeat-{a}/_lanes/state.json")
                               .read_text())["cells"]
            arms.append(f"{a} {sum(c['status'] == 'done' for c in cells.values())}/{len(cells)}")
        self.assertIn("champion repeat of generation 1 cut at the end of the lineage: N of M cells done per arm: "
                      + ", ".join(arms), log)
        self.assertIn("/559", log)
        self.assertIn("REPEAT: lineage 9", self.last_md())
        self.assertEqual(self.stops, ["jane-lineage-9"])

    def test_retained_fires_at_gen1_with_the_cut_record(self):
        self.verdict(None)
        out = self.d.end_rule(9, dict(self.dj), "jane-lineage-9")
        self.assertIn("D99 era-2 step end rule fired at gen 1", out)
        self.assertTrue((self.run9 / "END-REQUEST").exists())
        self.assertEqual(json.loads(L.override_path(10).read_text())["library_sha"][:8], "677fcd12")
        self.check_cut()

    def test_promoted_waits_for_state_then_fires(self):
        winner = "g1-6d9924408f69acc4"
        (self.run9 / "gens/gen-1/record.json").write_text(json.dumps({"gen": 1, "winner": winner, "at": "x"}))
        self.assertIsNone(self.d.end_rule(9, dict(self.dj), "jane-lineage-9"))   # state lags: no record, no stop
        self.assertEqual(self.stops, [])
        self.assertFalse((L.DRIVER_DIR / "repeat-cut-lineage-9.json").exists())
        self.verdict(winner)
        out = self.d.end_rule(9, dict(self.dj), "jane-lineage-9")
        self.assertIn("fired at gen 1", out)
        self.check_cut()

    def test_repeat_finished_no_record(self):
        (self.run9 / "evals/g1-champ-repeat.json").write_text("[]")
        self.verdict(None)
        self.d.end_rule(9, dict(self.dj), "jane-lineage-9")
        self.assertEqual(self.stops, ["jane-lineage-9"])
        self.assertNotIn("champion repeat", (self.run9 / "lineage.log").read_text()
                         if (self.run9 / "lineage.log").exists() else "")

    def test_no_switch_nothing(self):
        (L.DRIVER_DIR / "champion-repeat-lineage-9.json").unlink()
        self.verdict(None)
        self.d.end_rule(9, dict(self.dj), "jane-lineage-9")
        self.assertFalse((L.DRIVER_DIR / "repeat-cut-lineage-9.json").exists())


if __name__ == "__main__":
    unittest.main()
