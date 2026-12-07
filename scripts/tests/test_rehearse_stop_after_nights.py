"""scripts/rehearse.py --stop-after-nights (R2-FA4-A2): the core gets JH_REHEARSE_STOP_AFTER_NIGHTS=1 (only with the
flag); the poll stops on the round's marker; the rows say every night ran, the stop held (no dev / guard / gen-1
artefact) and the skipped arms have a reason; without the flag the core's env and the rows are as before. v2 (Astra
HOLD on d4a380a5): the night count is the settings', never the marker's; both run paths need valid records; the marker,
the core's own exit (bounded wait) and a real `stage.round round exited 86` line are all required; the forbidden-arms
row stands on its own. Each of Astra's two false greens has a test that is now red."""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("rehearse_stop", REPO / "scripts" / "rehearse.py")
RH = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RH)
SEED = "g0-jane-harness-seed"


def exam_file(d: Path, n: int = 14, nights: int = 14) -> Path:
    p = d / "exam" / f"lineage-{n}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"nights": nights, "lab_commit": "9ddb6bf", "night": {"cap_min": 150}}))
    return p


def args(out: Path, exam: Path, **kw) -> argparse.Namespace:
    a = dict(exam=str(exam), seed_harness="/nonexistent/h", seed_library="/nonexistent/l", out=str(out), repo=str(REPO),
             lanes_campaign="jh-era2-rehearse-g5", boxes=None, book=0, worker="t", lab_commit=None, cap=100000,
             night_min=150, candidates=3, refarm_lanes=1, refarm_cap=8, max_min=900, carry=None, champion_repeat=False,
             allow_start_library=False, stage=None, resume=False, min_lanes=3, wait_lanes=0, no_live_operator_files=True,
             nights=2, gen1_night=False, redo_gen1=False, stop_after_nights=False)
    a.update(kw)
    return argparse.Namespace(**a)


def night_json(lib: Path, cap: int = 150, finish: float = 128.6, rehearsals: int = 2) -> dict:
    return {"library_out": str(lib), "wall_s": 7716, "timing": {"cap_min": cap, "finish_min": finish},
            "hard_cap": {"threads_alive": 0, "rehearsals_running": 0}, "rehearsals": [{"status": "ok"}] * rehearsals,
            "code": {"n": 1, "passed": 1}, "shipped": True, "orders": 382, "shift_rows": 382}


class Constants(unittest.TestCase):
    def test_same_stop_code_and_marker_as_the_round(self):
        from stage import rehearsecap as RC
        self.assertEqual(RH.STOP_AFTER_NIGHTS_RC, RC.STOP_AFTER_NIGHTS_RC)
        self.assertEqual(RH.STOP_MARKER, RC.STOP_MARKER)
        self.assertIn("JH_REHEARSE_STOP_AFTER_NIGHTS", RC.KNOBS)


class Flag(unittest.TestCase):
    def test_default_is_off(self):
        a = None

        def grab(x):
            nonlocal a
            a = x
            raise SystemExit(0)
        with mock.patch.object(RH, "Rehearsal", side_effect=grab):
            with self.assertRaises(SystemExit):
                RH.main(["--exam", "e", "--seed-harness", "h", "--seed-library", "l", "--out", "o"])
        self.assertFalse(a.stop_after_nights)
        with mock.patch.object(RH, "Rehearsal", side_effect=grab):
            with self.assertRaises(SystemExit):
                RH.main(["--exam", "e", "--seed-harness", "h", "--seed-library", "l", "--out", "o", "--stop-after-nights"])
        self.assertTrue(a.stop_after_nights)

    def test_refused_with_gen1_options(self):
        for extra in (["--gen1-night"], ["--resume", "--redo-gen1"]):
            with mock.patch.object(RH, "Rehearsal", side_effect=AssertionError("constructed")):
                with self.assertRaises(SystemExit) as cm:
                    RH.main(["--exam", "e", "--seed-harness", "h", "--seed-library", "l", "--out", "o",
                             "--stop-after-nights", *extra])
            self.assertIn("--stop-after-nights", str(cm.exception.code))


class Core(unittest.TestCase):
    """core() with systemd-run, systemctl and the sleep faked: the env it starts the core with, and its rows."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name)
        self.out = self.d / "out"
        (self.out / "run").mkdir(parents=True)
        (self.out / "src-ref").write_text("c3f5fd36\n")
        self.exam = exam_file(self.d)
        self.rd = self.out / "run" / "rounds" / SEED

    def tearDown(self):
        self.td.cleanup()

    def lay_nights(self, stop: bool = True, n: int = 2, marker_nights: int | None = None,
                   exit_line: str | None = "default") -> None:
        """n real night records; with `stop`, the marker stage.round writes (its nights = marker_nights, default n) and
        the core.log line of a real exit 86 (exit_line None: no core.log at all; any other text: that line instead)."""
        (self.rd / "arms").mkdir(parents=True)
        (self.rd / "arms" / "day.json").write_text(json.dumps([{"scenario": "T1450/nominal/reg", "valid": True,
                                                                "success": True, "phase": "day"}]))
        dirs, libs = [], []
        for k in range(n):
            nd = (self.rd if k == 0 else self.rd.parent / f"{SEED}.n{k}") / "night"
            (nd / "train").mkdir(parents=True)
            (nd / "train" / "trainset.json").write_text(json.dumps({"files": ["shifts/day/x/result.json"]}))
            lib = self.d / "libs" / f"n{k}" / "library"
            lib.mkdir(parents=True)
            (lib / "r1.py").write_text("# r1\n")
            (nd / "night.json").write_text(json.dumps(night_json(lib.parent)))
            dirs.append(str(nd))
            libs.append(str(lib.parent))
        if stop:
            mn = n if marker_nights is None else marker_nights
            (self.rd / RH.STOP_MARKER).write_text(json.dumps({
                "ts": "2026-12-08T03:00:00Z", "candidate": SEED, "nights": mn, "night_dirs": dirs[:mn],
                "library_outs": libs[:mn], "exit": 86}))
            if exit_line == "default":
                exit_line = f"hegemon: stage.round round exited {RH.STOP_AFTER_NIGHTS_RC} (log {self.rd}/round.log)"
            if exit_line is not None:
                (self.out / "run" / "core.log").write_text(exit_line + "\n")
        with (self.out / "run" / "events.jsonl").open("w") as f:
            for e in ({"event": "arm-started", "candidate": SEED, "split": "train", "phase": "day", "n": 382},
                      {"event": "arm-started", "candidate": SEED, "split": "train", "phase": "rehearse", "n": 84}):
                f.write(json.dumps(e) + "\n")

    def run_core(self, unit_state: str = "inactive", **kw) -> tuple[list, "RH.Rehearsal"]:
        r = RH.Rehearsal(args(self.out, self.exam, **kw))
        r.table = RH.Table(self.out)
        r.campaigns.add("jh-era2-rehearse-g5")
        calls: list = []
        clock = [1_800_000_000.0]   # a fake clock: each 30 s poll sleep advances it (the bounded exit wait)

        def sh(argv, timeout, cwd=None, env=None, check=False):
            calls.append([str(x) for x in argv])
            out = unit_state if argv[:3] == ["systemctl", "--user", "is-active"] else ""
            return subprocess.CompletedProcess(argv, 0, out, "")

        def sleep(sec):
            clock[0] += sec
        with mock.patch.object(r, "sh", sh), mock.patch.object(RH.time, "sleep", sleep), \
                mock.patch.object(RH.time, "time", lambda: clock[0]), \
                mock.patch.object(r, "farm", lambda: self.out / "farm"):
            r.core()
        return calls, r

    def rows(self, **kw) -> dict:
        _, r = self.run_core(stop_after_nights=True, **kw)
        return {x["stage"]: x for x in r.table.rows}

    @staticmethod
    def setenv(calls: list) -> list[str]:
        run = next(c for c in calls if c and c[0] == "systemd-run")
        return [x for x in run if x.startswith("--setenv=JH_REHEARSE_STOP")]

    def test_flag_sets_the_knob_on_the_core_only_with_the_flag(self):
        self.lay_nights()
        calls, _ = self.run_core(stop_after_nights=True)
        self.assertEqual(self.setenv(calls), ["--setenv=JH_REHEARSE_STOP_AFTER_NIGHTS=1"])
        calls, _ = self.run_core()
        self.assertEqual(self.setenv(calls), [])

    def test_rows_when_the_stop_held(self):
        self.lay_nights()
        _, r = self.run_core(stop_after_nights=True)
        t = {x["stage"]: x for x in r.table.rows}
        self.assertTrue(t["gen0-day"]["ok"])
        self.assertTrue(t["gen0-night"]["ok"], t["gen0-night"]["result"])
        self.assertTrue(t["gen0-nights"]["ok"], t["gen0-nights"]["result"])
        self.assertIn("night 1: wall 7716 s, finish 128.6 of 150 min, 2 rehearsal(s)", t["gen0-nights"]["result"])
        self.assertTrue(t["stop-after-nights"]["ok"], t["stop-after-nights"]["result"])
        self.assertTrue(all(t["stop-after-nights"]["detail"]["checks"].values()), t["stop-after-nights"]["detail"])
        self.assertTrue(t["stop-forbidden-arms"]["ok"], t["stop-forbidden-arms"]["result"])
        self.assertEqual(t["stop-forbidden-arms"]["detail"]["forbidden"], [])
        self.assertEqual(t["gen0-nights"]["detail"]["expected"], 2)
        self.assertEqual(t["gen0-nights"]["detail"]["found"], 2)
        self.assertTrue(t["core"]["ok"], t["core"]["result"])
        for s in ("gen0-dev-off", "gen0-dev-on", "gen0-guard", "gen0-state", "gen1-required", "gen1-draft", "gen1-day-start"):
            self.assertIsNone(t[s]["ok"], s)
            self.assertTrue(t[s]["detail"]["reason"], s)
        self.assertNotIn("gen1-night", t)

    def test_a_dev_arm_or_gen1_artefact_fails_the_stop(self):
        self.lay_nights()
        (self.rd / "arms" / "dev-off.json").write_text("[]")
        (self.out / "run" / "gens" / "gen-1").mkdir(parents=True)
        with (self.out / "run" / "events.jsonl").open("a") as f:
            f.write(json.dumps({"event": "arm-started", "candidate": SEED, "split": "guard", "phase": "g0-guard"}) + "\n")
        _, r = self.run_core(stop_after_nights=True)
        t = {x["stage"]: x for x in r.table.rows}
        self.assertFalse(t["stop-after-nights"]["ok"])
        self.assertFalse(t["stop-forbidden-arms"]["ok"])
        bad = t["stop-forbidden-arms"]["detail"]["forbidden"]
        self.assertTrue(any("guard" in b for b in bad) and any("dev-off.json" in b for b in bad)
                        and any("gen-1" in b for b in bad), bad)
        self.assertTrue(t["gen0-nights"]["ok"], t["gen0-nights"]["result"])   # the nights themselves are fine
        self.assertFalse(t["core"]["ok"])

    def test_a_missing_night_or_marker_fails(self):
        self.lay_nights(stop=False, n=1)
        _, r = self.run_core(stop_after_nights=True)
        t = {x["stage"]: x for x in r.table.rows}
        self.assertFalse(t["gen0-nights"]["ok"])                 # night 1 of 2 never ran
        self.assertFalse(t["stop-after-nights"]["ok"])           # no marker: the core ended some other way
        self.assertFalse(t["core"]["ok"])
        self.assertTrue(t["stop-forbidden-arms"]["ok"])          # independent: nothing forbidden exists

    # -------------------------------------------------------------- v2: Astra's two false greens on d4a380a5, now red
    def test_false_green_1_one_night_record_and_marker_nights_1_under_nights_2(self):
        self.lay_nights(n=1, marker_nights=1)        # --nights 2 (args), exam 14: 2 nights expected from the settings
        t = self.rows()
        for s in ("gen0-nights", "stop-after-nights", "core"):
            self.assertIs(t[s]["ok"], False, (s, t[s]["result"]))
        self.assertEqual(t["gen0-nights"]["detail"]["expected"], 2)
        self.assertIn("night 1: no night.json", t["gen0-nights"]["result"])
        self.assertFalse(t["stop-after-nights"]["detail"]["checks"]["marker nights == 2 (settings)"])
        self.assertTrue(t["stop-forbidden-arms"]["ok"])

    def test_false_green_2_two_records_and_no_exit86_line(self):
        self.lay_nights(exit_line=None)              # no core.log at all
        t = self.rows()
        for s in ("gen0-nights", "stop-after-nights", "core"):
            if s == "gen0-nights":
                self.assertTrue(t[s]["ok"], t[s]["result"])      # both records are real: that row is right to pass
                continue
            self.assertIs(t[s]["ok"], False, (s, t[s]["result"]))
        ck = t["stop-after-nights"]["detail"]["checks"]
        self.assertFalse(ck[f"core.log: stage.round round exited 86 for {SEED}"])
        self.assertTrue(t["stop-forbidden-arms"]["ok"])

    def test_false_green_2_core_log_without_a_real_exit86_for_this_round(self):
        for line in ("hegemon: stage.round round exited 1 (log {rd}/round.log)",       # another exit code
                     "hegemon: stage.round round exited 86 (log {rd}.n1/round.log)",   # another round's log
                     "core: round exited 86"):                                          # not the core's error line
            with self.subTest(line=line):
                self.tearDown()
                self.setUp()
                self.lay_nights(exit_line=line.format(rd=self.rd))
                t = self.rows()
                self.assertIs(t["stop-after-nights"]["ok"], False, t["stop-after-nights"]["result"])
                self.assertIs(t["core"]["ok"], False, t["core"]["result"])

    def test_marker_nights_never_set_the_expected_count(self):
        self.lay_nights(n=2, marker_nights=1)        # two real records, the marker understates: still red
        t = self.rows()
        self.assertTrue(t["gen0-nights"]["ok"], t["gen0-nights"]["result"])
        self.assertIs(t["stop-after-nights"]["ok"], False)
        self.assertIs(t["core"]["ok"], False)

    def test_a_night_record_beyond_the_expected_count_fails(self):
        self.lay_nights(n=2)
        t = self.rows(nights=1)                      # --nights 1: one night expected, two records exist
        self.assertIs(t["gen0-nights"]["ok"], False, t["gen0-nights"]["result"])
        self.assertIs(t["stop-after-nights"]["ok"], False)
        self.assertIs(t["core"]["ok"], False)

    def test_an_invalid_night_record_fails(self):
        self.lay_nights()
        nj = self.rd.parent / f"{SEED}.n1" / "night" / "night.json"
        nj.write_text(json.dumps({**json.loads(nj.read_text()), "library_out": str(self.d / "gone")}))
        t = self.rows()
        self.assertIs(t["gen0-nights"]["ok"], False, t["gen0-nights"]["result"])
        self.assertIs(t["stop-after-nights"]["ok"], False)
        self.assertIs(t["core"]["ok"], False)
        nj.write_text("{not json")
        t = self.rows()
        self.assertIs(t["gen0-nights"]["ok"], False, t["gen0-nights"]["result"])

    def test_the_marker_alone_is_not_enough_the_core_must_exit_within_the_bound(self):
        self.lay_nights()
        calls, r = self.run_core(unit_state="active", stop_after_nights=True)
        t = {x["stage"]: x for x in r.table.rows}
        self.assertIs(t["stop-after-nights"]["ok"], False, t["stop-after-nights"]["result"])
        self.assertIs(t["core"]["ok"], False)
        self.assertIn("FAULT: the core was still active", t["core"]["result"])
        w = t["stop-after-nights"]["detail"]["wait"]
        self.assertTrue(w["marker_seen"] and not w["exited_by_itself"], w)
        self.assertLessEqual(w["waited_s"], RH.STOP_EXIT_WAIT_S + 60)     # bounded: one poll past the bound at most
        self.assertIn(["systemctl", "--user", "stop", f"jh-rehearse-{self.out.name}"], calls)

    def test_expected_nights_come_from_the_settings(self):
        r = RH.Rehearsal(args(self.out, self.exam, nights=2))
        self.assertEqual(r.expected_nights(), 2)
        r = RH.Rehearsal(args(self.out, exam_file(self.d / "e1", nights=1), nights=2))
        self.assertEqual(r.expected_nights(), 1)                          # never more than the exam's own
        p = exam_file(self.d / "e2", nights=14)
        p.write_text(json.dumps({**json.loads(p.read_text()), "night_counts": {"champion_g0": 3, "candidate": 2,
                                                                              "null": 1}}))
        self.assertEqual(RH.Rehearsal(args(self.out, p, nights=5)).expected_nights(), 3)   # stage.round arm_nights
        self.assertEqual(RH.Rehearsal(args(self.out, p, nights=2)).expected_nights(), 2)

    def test_without_the_flag_the_rows_are_as_before(self):
        self.lay_nights(stop=False)
        _, r = self.run_core()
        t = {x["stage"]: x for x in r.table.rows}
        for s in ("gen0-nights", "stop-after-nights"):
            self.assertNotIn(s, t)
        for s in ("gen0-dev-off", "gen0-dev-on", "gen0-guard", "gen0-state"):
            self.assertIs(t[s]["ok"], False, s)                   # not reached is a FAIL row, as before
        self.assertIn("unit ended inactive", t["core"]["result"])

    def test_report_passes_with_the_skips(self):
        self.lay_nights()
        _, r = self.run_core(stop_after_nights=True)
        for s in ("pack-side", "conformance-g1"):   # main() writes these skips under the flag
            r.table.put(s, "not run", r.STOP_REASON, 0, None, {"reason": "--stop-after-nights"})
        with mock.patch.object(r, "box_lines", lambda: []), mock.patch.object(r, "coverage_lines", lambda: []):
            rc = r.report()
        txt = (self.out / "TABLE.md").read_text()
        self.assertEqual(rc, 0, txt)                                # the skips carry their reason: not a failure
        self.assertIn("REHEARSAL PASSED", txt)
        self.assertIn("| stop-after-nights |", txt)


if __name__ == "__main__":
    unittest.main()
