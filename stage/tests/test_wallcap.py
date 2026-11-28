"""L12 boundary, exam key `episode_wall: "480x64"` (stage/wallcap.py, tasks/kit/wallbatch.py): every wall cap the
lane path and the validation batch set is today's x the measured 480 x 64 slowdown; a cut episode is a TIMED-OUT
INVALID attempt, retried in a fresh dir up to max_attempts (the cut attempt kept aside, never overwritten). Without the key every cap, lane script and row is exactly as before."""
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
        why = "timed out: the episode's wall cap 14520 s cut it after 14521 s (exam episode_wall; never re-run in place)"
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
