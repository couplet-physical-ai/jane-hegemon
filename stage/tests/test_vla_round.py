"""D59: the hand skill's training phase in a round (stage/round.py vla_phase, vla/job.py run_for_round). Without the exam
key, or without vla/config.json in the candidate, a round is exactly as before; a failed job makes the candidate
invalid (no day, night or dev; never scored); a trained skill keys the shared day by its checkpoint."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import round as R
from vla import job as VJ

REPO = Path(__file__).resolve().parents[2]
L4 = json.loads((REPO / "pack" / "exams" / "lineage-4.json").read_text())
KEY = {"encoder": {"name": "siglip-b16-distill-v1", "sha256": "b" * 64}, "train": {"max_usd_per_candidate": 15, "max_gpu_min": 120}}
L4K = {**{k: v for k, v in L4.items() if k != "vla"}, "vla": KEY}
L4N = {k: v for k, v in L4.items() if k != "vla"}


def known(e: dict) -> dict:
    return {k: v for k, v in e.items() if k != "first_time"}


class VlaRound(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-vla-round-"))
        self.run, self.cand = self.tmp / "lineage-t", self.tmp / "cand"
        (self.cand / "skills" / "crystallizer").mkdir(parents=True)
        (self.cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def with_config(self, cfg: dict | None = None):
        (self.cand / "vla").mkdir(exist_ok=True)
        (self.cand / "vla" / "config.json").write_text(json.dumps(cfg if cfg is not None else {"scope": "recovery"}))

    def test_no_key_or_no_config_is_the_old_round(self):
        self.assertEqual(R.day_key(self.cand, self.tmp / "nolib"), R.day_key(self.cand, self.tmp / "nolib", ""))
        with mock.patch.object(R, "EXAM", known(L4N)):
            self.assertIsNone(R.vla_phase(self.run, "g1-a", self.cand, True))
            self.with_config()
            self.assertIsNone(R.vla_phase(self.run, "g1-a", self.cand, True))   # a config without the key: ignored here
        with mock.patch.object(R, "EXAM", known(L4K)):
            (self.cand / "vla" / "config.json").unlink()
            self.assertIsNone(R.vla_phase(self.run, "g1-a", self.cand, True))
        self.assertFalse((self.run / "rounds").exists())

    def test_fake_round_with_a_skill_runs_and_meters(self):
        self.with_config()
        with mock.patch.object(R, "EXAM", known(L4K)), mock.patch.object(R, "LIBS", self.tmp / "libs"):
            st = R.do_round(self.run, "g1-v", self.cand, True)
        self.assertTrue(st["done"])
        self.assertTrue(st["vla"]["ok"])
        self.assertIn("dev-off", st["phases"])
        rec = json.loads((self.run / "rounds" / "g1-v" / "vla.json").read_text())
        self.assertTrue(rec["fake"])
        self.assertEqual(rec["config"]["scope"], "recovery")

    def test_failed_job_is_invalid_and_never_scored(self):
        self.with_config()

        def failing(run, cand_id, cand_dir, exam, fake=False, runner=None, event=None):
            return VJ.invalid(Path(run) / "rounds" / cand_id, "no GPU box with room for the job", usd=0.12)

        with mock.patch.object(R, "EXAM", known(L4K)), mock.patch.object(R, "LIBS", self.tmp / "libs"), \
                mock.patch.object(VJ, "run_for_round", failing):
            st = R.do_round(self.run, "g1-w", self.cand, False)
            self.assertTrue(st["done"])
            self.assertNotIn("day", st["phases"])
            self.assertAlmostEqual(st["overhead_usd"], 0.12)
            self.assertTrue((self.run / "rounds" / "g1-w" / "vla-invalid.json").exists())
            sf = self.tmp / "scen.json"
            sf.write_text(json.dumps({"scenarios": ["P4a/nominal/reg"], "reps": 2}))
            rows = R.do_eval(self.run, "g1-w", self.cand, "dev", "g1-g1-w-dev", sf, False)
        self.assertTrue(rows and all(not r["valid"] and r["score"] == 0.0 for r in rows))
        self.assertIn("hand skill not trained", rows[0]["metrics"]["invalid_reason"])

    def test_skill_keys_the_shared_day(self):
        a = R.day_key(self.cand, self.tmp / "nolib")
        self.assertNotEqual(a, R.day_key(self.cand, self.tmp / "nolib", "c" * 64))

    def test_grant_and_bad_config(self):
        k = VJ.VK.check_key(KEY)
        run_s, why = VJ.grant(k, 0.87)
        self.assertEqual(run_s, int(120 * 60 - VJ.RESERVE_S))
        self.assertIsNone(VJ.grant(k, None)[0])
        self.assertIsNone(VJ.grant(VJ.VK.check_key({**KEY, "train": {"max_usd_per_candidate": 0.5}}), 0.87)[0])
        self.with_config({"scope": "everything"})
        rec = VJ.run_for_round(self.run, "g1-z", self.cand, known(L4K), fake=True)
        self.assertFalse(rec["ok"])
        self.assertIn("scope", rec["why"])


if __name__ == "__main__":
    unittest.main()
