"""L12 boundary, exam key `episode_wall: "480x64"` (stage/wallcap.py, tasks/kit/wallbatch.py): every wall cap the
lane path and the validation batch set is today's x the measured 480 x 64 slowdown; a cut episode is a TIMED-OUT
INVALID attempt, retried in a fresh dir up to max_attempts (the cut attempt kept aside, never overwritten), unless its
own time accounting says the POLICY ran out of time (then a scored failure, never retried; overseer split Nov 28
~11:45Z: policy / apparatus / unattributed, counted per arm). Without the key every cap, lane script and row is exactly
as before."""
from __future__ import annotations

import os
import unittest
from unittest import mock

from stage import lanes as L
from stage import round as R
from stage import wallcap as WC


def _lane(**kw) -> dict:
    spec = {"task": "T965", "seed": 940100, "policy": "scripted", "chaos": {"name": "nominal"}, "cell_key": "k1",
            "batch_module": "tasks.kit.batch", "episode_timeout_s": 2400}
    lane = {"name": "jh-x-001", "run": "~/jh/runs/x/jh-x-001", "port": 8901, "l2_on": False, "specs": [spec],
            "lab_commit": "0c3f528", "src_content": "abc", "expected_per_h": 12.0, "episode_timeout": 3600}
    lane.update(kw)
    return lane


class Caps(unittest.TestCase):
    def test_key(self):
        self.assertIsNone(WC.key({}))
        self.assertEqual(WC.key({"episode_wall": "480x64"}), "480x64")
        for bad in ("480", 480, True, "960x128"):
            with self.assertRaises(ValueError):
                WC.key({"episode_wall": bad})

    def test_derived_caps_from_the_measured_slowdown(self):
        self.assertEqual(WC.SLOWDOWN, 4.03)
        self.assertEqual(WC.scaled(3600), 14520)
        self.assertEqual(WC.STALL_S, 2460)
        self.assertEqual(WC.TAIL_S, 4860)
        self.assertEqual(WC.VALIDATE_EPISODE_S, 9720)
        self.assertEqual(WC.VALIDATE_BUDGET_S, 21780)
        self.assertEqual(WC.EXPECTED_EPISODE_S, 1080)
        self.assertEqual(WC.LANE_EPISODE_S_240, L.EPISODE_TIMEOUT_S)    # today's caps, read from where they live
        self.assertEqual(WC.STALL_S_240, int(os.environ.get("JH_STALL_S", "600")))
        self.assertEqual(WC.EXPECTED_EPISODE_S_240, 300)
        # a task's own cap (240-world) is scaled too; the lane takes the larger, never under today's lane cap scaled
        self.assertEqual(WC.episode_cap_s([{"episode_timeout_s": 2400}]), 14520)
        self.assertEqual(WC.episode_cap_s([{"episode_timeout_s": 7200}]), WC.scaled(7200))
        # the measured worst 480 s-horizon episode (24.38 wall-s per sim-s x 480) fits with margin
        self.assertLess(24.38 * 480, WC.scaled(3600))

    def test_lane_keys_and_job_keys(self):
        self.assertEqual(WC.lane_keys({}, []), {})
        k = WC.lane_keys({"episode_wall": "480x64"}, [{"episode_timeout_s": 2400}])
        self.assertEqual(k, {"episode_timeout": 14520, "stall_s": 2460, "expected_per_h": 3600.0 / 1080, "wall_cap": "480x64"})
        self.assertEqual(R.exam_job_keys({"episode_wall": "480x64"})["episode_wall"], "480x64")
        self.assertNotIn("episode_wall", R.exam_job_keys({}))


class LaneScript(unittest.TestCase):
    def test_without_the_key_the_script_is_unchanged(self):
        s = L.launch_script(_lane())
        self.assertIn('python -u -m tasks.kit.batch --plan "$L/plan.json"', s)
        self.assertIn("--episode-timeout 3600", s)
        self.assertIn(f"STALL_S={L.STALL_S}\n", s)
        self.assertNotIn("wallbatch", s)
        self.assertEqual(s, L.launch_script({**_lane(), **WC.lane_keys({}, _lane()["specs"])}))

    def test_with_the_key(self):
        lane = _lane()
        lane.update(WC.lane_keys({"episode_wall": "480x64"}, lane["specs"]))
        s = L.launch_script(lane)
        self.assertIn('python -u -m tasks.kit.wallbatch --inner tasks.kit.batch --plan "$L/plan.json"', s)
        self.assertIn("--episode-timeout 14520", s)
        self.assertIn("STALL_S=2460\n", s)
        self.assertIn(f"timeout {1 * (14520 + 900) + 600} ", s)        # the run cap follows the episode cap
        self.assertIn('"expected_per_h": %s', s)
        self.assertIn(f"{3600.0 / 1080:.3f}", s)
        with self.assertRaises(ValueError):
            L.launch_script({**lane, "batch": "python -u -m sim.mujoco.batch"})
        sb = L.launch_script({**lane, "epsb": True})   # the episode sandbox runs the wall batch, which runs the inner one
        self.assertRegex(sb, r'python -u \$HOME/jh/epsb-bin/[0-9a-f]+\.py tasks\.kit\.wallbatch --inner tasks\.kit\.batch ')
        self.assertNotIn("python -u -m tasks.kit.wallbatch", sb)

    def test_timed_out_rows_are_final_only_under_the_key(self):
        why = "timed out (apparatus): the episode's wall cap 14520 s cut it after 14521 s; the sim side ran slower"
        self.assertFalse(L.final_invalid({"episode_wall": "480x64"}, why))   # retried in a fresh dir (Hegemon Nov 28)
        self.assertFalse(L.final_invalid({}, why))
        self.assertTrue(L.final_invalid({}, L.BLOWUP_INVALID))
        self.assertTrue(L.final_invalid({}, "apparatus: integrity: tether_intact false"))
        self.assertFalse(L.final_invalid({"episode_wall": "480x64"}, "infra: server did not start"))
        res = {"valid": False, "success": False, "timed_out": True, "wall_cap_s": 14520, "invalid_reason": why}
        spec = {"seed": 1, "cell_key": "k", "jh": {"scenario": "T965/nominal/reg", "rep": 0}}
        row = L.build_row(spec, res, {}, "invalid", None)
        self.assertFalse(row["valid"])
        self.assertEqual(row["invalid_reason"], why)


def _cut(cause: str, **kw) -> dict:
    """A TIMED-OUT result as tasks/kit/wallbatch.py mark() writes it."""
    base = {"task": "P4a", "policy": "scripted", "seed": 1, "timed_out": True, "timed_out_cause": cause,
            "wall_cap_s": 14520, "wall_s": 14520.0, "exit": 124, "policy_s": 12004.5, "apparatus_s": 2515.5,
            "sim_reached_s": 100.0, "allowance_s": 3122.0, "accounting": {"complete": cause != "unattributed"}}
    if cause == "policy":
        base.update(valid=True, success=False, success_referee=False, success_strict=False,
                    failure_mode="timed_out_policy", invalid_reason=None, timed_out_reason="timed out (policy): ...",
                    lane_boot="paused", boot_steps=0)
    else:
        base.update(valid=False, success=False, failure_mode="timed_out", invalid_reason=f"{WC.CAUSE_PREFIX[cause]}: x")
    return {**base, **kw}


class Split(unittest.TestCase):
    """The lane row, the retry rule and the gate's counting of the three causes (stage/wallcap.py "TIMED-OUT split")."""
    SPEC = {"seed": 1, "cell_key": "k", "jh": {"scenario": "P4a/nominal/reg", "rep": 0}}
    JOB = {"episode_wall": "480x64"}

    def test_constants(self):
        from tasks.kit import wallbatch as W
        self.assertEqual((WC.R_APP, WC.SETUP_S), (30.37, 85))
        self.assertEqual((W.R_APP, W.SETUP_S, W.CAUSE_PREFIX), (WC.R_APP, WC.SETUP_S, WC.CAUSE_PREFIX))
        self.assertEqual(WC.cause_of({"timed_out": True, "invalid_reason": "timed out: old mark"}), "apparatus")
        self.assertIsNone(WC.cause_of({"valid": True}))

    def test_policy_row_is_a_scored_failure_never_retried(self):
        row = L.build_row(self.SPEC, _cut("policy"), {}, "invalid", "paused")
        self.assertEqual((row["valid"], row["success"], row["strict"], row["invalid_reason"], row["failure_mode"]),
                         (True, False, False, None, "timed_out_policy"))
        self.assertEqual(row["timed_out_cause"], "policy")
        self.assertEqual(row["timed_out_acct"], {"wall_s": 14520.0, "wall_cap_s": 14520, "policy_s": 12004.5,
                                                 "apparatus_s": 2515.5, "sim_reached_s": 100.0, "allowance_s": 3122.0})
        self.assertEqual((row["lane_boot"], row["boot_steps"]), ("paused", 0))
        # the boot is checked like any row's: a cut whose server log did not show the paused boot is not proven
        bad = L.build_row(self.SPEC, _cut("policy", boot_steps=None), {}, "invalid", "paused")
        self.assertFalse(bad["valid"])
        self.assertTrue(bad["invalid_reason"].startswith(L.BOOT_INVALID))
        # a missing trace.json is no blow-up: the scan of a cut dir (server-log digest, episode.log, no trace) is ok
        import json
        import tempfile
        from pathlib import Path
        from stage import blowupcheck as BC
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / BC.DIGEST).write_text(json.dumps({"v": 3, "files": [{"name": "server_9100.log", "lines": 10, "warn": 0,
                                                                       "errors": 0, "overflow": 0}]}))
            (d / "episode.log").write_text("2026-11-28 12:00:01,000 lab_autonomy.transfer [t=1.0] plan {'plan_ms': 5.0}\n")
            scan = BC.scan(d, _cut("policy"), "isaac", "v2", spec={"params": {}})
            self.assertEqual(scan["verdict"], "ok", scan)
            ok = L.build_row(self.SPEC, _cut("policy"), {"blowup_scan": scan}, "invalid", "paused")
            self.assertTrue(ok["valid"])
        # a blow-up before the cut is INVALID as always, and final
        blow = {"verdict": "blowup", "why": ["P at 7.1 m/s"], "m": {}, "reason": BC.REASON_PHYSICS}
        b = L.build_row(self.SPEC, _cut("policy"), {"blowup_scan": blow}, "invalid", "paused")
        self.assertEqual((b["valid"], b["invalid_reason"]), (False, L.BLOWUP_INVALID))
        self.assertTrue(L.final_invalid(self.JOB, b["invalid_reason"]))
        a = L.build_row(self.SPEC, _cut("apparatus"), {"blowup_scan": blow}, "invalid", "paused")
        self.assertEqual(a["invalid_reason"], L.BLOWUP_INVALID)

    def test_apparatus_and_unattributed_rows_are_invalid_and_retried(self):
        for cause in ("apparatus", "unattributed"):
            row = L.build_row(self.SPEC, _cut(cause), {}, "invalid", "paused")   # the boot check never masks the reason
            self.assertFalse(row["valid"])
            self.assertEqual(row["invalid_reason"], f"{WC.CAUSE_PREFIX[cause]}: x")
            self.assertEqual(row["timed_out_cause"], cause)
            self.assertFalse(L.final_invalid(self.JOB, row["invalid_reason"]))
        self.assertTrue(WC.CAUSE_PREFIX["unattributed"].startswith("timed out (unattributed; treated as apparatus)"))

    def test_rows_without_a_cut_are_unchanged(self):
        from stage.tests.test_lanes import result
        row = L.build_row(self.SPEC, result(), {}, "invalid", None)
        self.assertFalse({"timed_out_cause", "timed_out_acct", "timed_out_attempts"} & set(row))
        self.assertNotIn("timed_out", R.episode_counts([row]))

    def test_gate_counts_per_cause(self):
        rows = [{"valid": True, "timed_out_cause": "policy", "timed_out_attempts": {"policy": 1}},
                {"valid": True, "timed_out_attempts": {"apparatus": 1}},                       # retried, then valid
                {"valid": False, "invalid_reason": "timed out (unattributed; treated as apparatus): x",
                 "timed_out_cause": "unattributed", "timed_out_attempts": {"unattributed": 2}},
                {"valid": False, "invalid_reason": "timed out (apparatus): y", "timed_out_cause": "apparatus"}]
        c = R.episode_counts(rows)
        self.assertEqual((c["episodes"], c["episodes_invalid"]), (4, 2))   # policy-caused: a scored failure, not INVALID
        self.assertEqual(c["timed_out"], {"apparatus": 2, "policy": 1, "unattributed": 2})
        with mock.patch.object(R, "invalid_gate", return_value=0.05):
            off = [{"scenario": "P4a/nominal/reg", "rep": 0, "valid": True, "success": False, "usd": 0,
                    "timed_out_cause": "policy", "timed_out_attempts": {"policy": 1}}]
            n1 = R.to_runscores(off, [], "t")
            n2 = R.to_runscores([{**off[0], "timed_out_cause": None, "timed_out_attempts": {"apparatus": 1}}], [], "t")
            self.assertEqual(n1[0]["metrics"]["timed_out"], {"policy": 1})
            self.assertEqual((n1[0]["valid"], n1[0]["score"]), (True, 0.0))
            both = R.to_runscores_nights([off, [{**off[0], "timed_out_cause": None, "timed_out_attempts": {"apparatus": 1}}]],
                                         [], "t")
            self.assertEqual(both[0]["metrics"]["timed_out"], {"apparatus": 1, "policy": 1})
            self.assertEqual(n2[0]["metrics"]["episodes_invalid"], 0)


class SplitLanes(unittest.TestCase):
    """The lane loop: an apparatus cut is retried in a fresh dir and counted on the cell; a policy cut is final."""
    from stage.tests import test_lanes as _TL
    setUp, tearDown, clock, tick = _TL.LanesTest.setUp, _TL.LanesTest.tearDown, _TL.LanesTest.clock, _TL.LanesTest.tick
    job, run_job, events = _TL.LanesTest.job, _TL.LanesTest.run_job, _TL.LanesTest.events

    def test_retry_and_counts(self):
        from stage.tests.test_lanes import FakeFleet, FakeOps, box, result, spec
        a, b, c = spec("nominal", 960000), spec("nominal", 960001), spec("nominal", 960002)
        res = {a["cell_key"]: [_cut("apparatus"), result()], b["cell_key"]: [_cut("policy")],
               c["cell_key"]: [_cut("unattributed"), _cut("unattributed")]}
        ops = FakeOps(self.clock, res)
        rows = {r["seed"]: r for r in self.run_job(self.job([a, b, c]), FakeFleet([box(1, 3), box(2, 3)]), ops)}
        self.assertEqual(len(ops.launched) >= 2, True)
        ra, rb, rc = rows[960000], rows[960001], rows[960002]
        self.assertEqual((ra["valid"], ra["attempts"], ra["timed_out_attempts"]), (True, 2, {"apparatus": 1}))
        self.assertNotIn("timed_out_cause", ra)
        self.assertEqual((rb["valid"], rb["success"], rb["attempts"], rb["timed_out_cause"]), (True, False, 1, "policy"))
        self.assertEqual((rc["valid"], rc["attempts"], rc["timed_out_attempts"]), (False, 2, {"unattributed": 2}))
        self.assertTrue(rc["invalid_reason"].startswith("timed out (unattributed; treated as apparatus)"))
        scored = [e for e in self.events() if e["event"] == "shift-scored"]
        self.assertEqual(sorted(e.get("timed_out_cause") or "-" for e in scored),
                         ["-", "apparatus", "policy", "unattributed", "unattributed"])
        self.assertEqual(R.episode_counts(list(rows.values()))["timed_out"], {"apparatus": 1, "policy": 1, "unattributed": 2})


class Rehearsal(unittest.TestCase):
    """stage/round.py run_cells builds the lane job: under the key the rehearsal tail cut-off is scaled and the job
    carries episode_wall; without it the job is as before (stage/tests/test_rehearsal_backend.py's harness)."""

    def jobs(self, ex: dict, phase: str) -> dict:
        import shutil
        import tempfile
        from pathlib import Path

        from stage.tests import test_rehearsal_backend as TRB
        tmp = Path(tempfile.mkdtemp(prefix="jh-wallcap-"))
        seen = []
        try:
            with mock.patch.object(R, "EXAM", ex), mock.patch("stage.exam.compile_cells", return_value=[]), \
                    mock.patch("stage.lanes.run_job", side_effect=lambda job, **kw: seen.append(job) or []):
                R.run_cells(tmp / "run", "c1", phase, "train" if phase == "rehearse" else "dev", TRB.CELLS,
                            tmp / "nolib", False, None, False, tmp / "out" / phase)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return seen[-1]

    def test_tail_cutoff_scaled(self):
        from stage.tests import test_rehearsal_backend as TRB
        ex = TRB.with_key(4)
        plain = self.jobs(ex, "rehearse")
        keyed = self.jobs({**ex, "episode_wall": "480x64"}, "rehearse")
        self.assertEqual(plain["tail_cutoff"], {"after_s": R.REHEARSAL_TAIL_S})
        self.assertNotIn("episode_wall", plain)
        self.assertEqual(keyed["tail_cutoff"], {"after_s": WC.scaled(R.REHEARSAL_TAIL_S)})
        self.assertEqual(keyed["episode_wall"], "480x64")
        self.assertEqual(sorted(set(keyed) - {"episode_wall"}), sorted(plain))   # nothing else added (ids, dirs: per run)


class Validate(unittest.TestCase):
    def test_validation_caps(self):
        from tasks import validate as V
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JH_EPISODE_WALL", None)
            self.assertEqual(V.wall_caps(), (2400, 5400, "tasks.kit.batch"))
            self.assertEqual(V.wall_caps(3000), (2400, 3000, "tasks.kit.batch"))
            os.environ["JH_EPISODE_WALL"] = "480x64"
            self.assertEqual(V.wall_caps(), (9720, 21780, "tasks.kit.wallbatch --inner tasks.kit.batch"))
            os.environ["JH_EPISODE_WALL"] = "960"
            with self.assertRaises(ValueError):
                V.wall_caps()


class Lineage11(unittest.TestCase):
    def test_lineage_11_exam_names_no_l12_boundary_key(self):
        import json
        from pathlib import Path
        e = json.loads((Path(__file__).resolve().parents[2] / "pack/exams/lineage-11.json").read_text())
        for k in ("episode_wall", "invalid_task_gate", "blowup_check"):
            self.assertNotIn(k, e)
        self.assertEqual(WC.job_keys(e), {})
        self.assertIsNone(R.invalid_gate(e))


if __name__ == "__main__":
    unittest.main()
