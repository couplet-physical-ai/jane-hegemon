"""D59: the learned skills' training phase in a round (stage/round.py skill_phase; the hand skill: vla/job.py). Without the exam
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
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
L4 = WH.exam(4)
KEY = {"encoder": {"name": "siglip-b16-distill-v1", "sha256": "b" * 64}, "train": {"max_usd_per_candidate": 15, "max_gpu_min": 120}}
L4K = WH.derive(lambda L4: {**{k: v for k, v in L4.items() if k != "vla"}, "vla": KEY}, L4)
L4N = WH.derive(lambda L4: {k: v for k, v in L4.items() if k != "vla"}, L4)


def known(e: dict) -> dict:
    return {k: v for k, v in e.items() if k != "first_time"}


class VlaRound(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-vla-round-"))
        self.run, self.cand = self.tmp / "lineage-t", self.tmp / "cand"
        (self.cand / "skills" / "crystallizer").mkdir(parents=True)
        (self.cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")

    def lib(self) -> Path:   # a base library without the lab tree (CI has none); the skill phase fails before it is used
        d = self.tmp / "libs" / "base-x"
        (d / "library").mkdir(parents=True, exist_ok=True)
        return d

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def with_config(self, cfg: dict | None = None):
        (self.cand / "vla").mkdir(exist_ok=True)
        (self.cand / "vla" / "config.json").write_text(json.dumps(cfg if cfg is not None else {"scope": "recovery"}))

    def test_no_key_or_no_config_is_the_old_round(self):
        self.assertEqual(R.day_key(self.cand, self.tmp / "nolib"), R.day_key(self.cand, self.tmp / "nolib", {}))
        with mock.patch.object(R, "EXAM", known(L4N)):
            self.assertEqual(R.skill_phase(self.run, "g1-a", self.cand, True), {})
            self.with_config()
            self.assertEqual(R.skill_phase(self.run, "g1-a", self.cand, True), {})   # a config without the key
        with mock.patch.object(R, "EXAM", known(L4K)):
            (self.cand / "vla" / "config.json").unlink()
            self.assertEqual(R.skill_phase(self.run, "g1-a", self.cand, True), {})
        self.assertFalse((self.run / "rounds").exists())

    def test_fake_round_with_a_skill_runs_and_meters(self):
        self.with_config()
        with mock.patch.object(R, "EXAM", known(L4K)), mock.patch.object(R, "LIBS", self.tmp / "libs"):
            st = R.do_round(self.run, "g1-v", self.cand, True)
        self.assertTrue(st["done"])
        self.assertTrue(st["skills"]["vla"]["ok"])
        self.assertIn("dev-off", st["phases"])
        rec = json.loads((self.run / "rounds" / "g1-v" / "vla.json").read_text())
        self.assertTrue(rec["fake"])
        self.assertEqual(rec["config"]["scope"], "recovery")

    def test_failed_job_is_invalid_and_never_scored(self):
        self.with_config()

        def failing(run, cand_id, cand_dir, exam, fake=False, runner=None, event=None):
            return VJ.invalid(Path(run) / "rounds" / cand_id, "no GPU box with room for the job", usd=0.12)

        with mock.patch.object(R, "EXAM", known(L4K)), mock.patch.object(R, "base_library", self.lib), \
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
        self.assertIn("learned skill not trained: vla: no GPU box", rows[0]["metrics"]["invalid_reason"])

    def test_skill_keys_the_shared_day(self):
        a = R.day_key(self.cand, self.tmp / "nolib")
        self.assertNotEqual(a, R.day_key(self.cand, self.tmp / "nolib", {"vla": "c" * 64}))
        # several skills (a combination candidate, D62): order-free
        self.assertEqual(R.day_key(self.cand, self.tmp / "nolib", {"vla": "c" * 64, "vlm": "d" * 64}),
                         R.day_key(self.cand, self.tmp / "nolib", {"vlm": "d" * 64, "vla": "c" * 64}))

    def test_two_skills_both_train_and_either_failing_invalidates(self):
        self.with_config()
        (self.cand / "vlm").mkdir()
        (self.cand / "vlm" / "config.json").write_text("{}")
        calls = []

        def ok(name, usd):
            def f(run, cand_id, cand_dir, exam, fake=False, runner=None, event=None):
                calls.append(name)
                return {"ok": True, "usd": usd, "ckpt_sha256": name[0] * 64}
            return f

        def bad(run, cand_id, cand_dir, exam, fake=False, runner=None, event=None):
            calls.append("vlm")
            return {"ok": False, "why": "over its cap", "usd": 0.5}
        fake_vlm = type("M", (), {"run_for_round": staticmethod(ok("vlm", 2.0))})
        jobs = {**R.SKILL_JOBS, "vlm": ("vlm", "vlm/config.json", "fake_vlm_job")}
        exam = {**known(L4K), "vlm": {"x": 1}}
        with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "SKILL_JOBS", jobs), \
                mock.patch.object(VJ, "run_for_round", ok("vla", 1.0)), mock.patch.dict("sys.modules", {"fake_vlm_job": fake_vlm}):
            out = R.skill_phase(self.run, "g1-c", self.cand, False)
        self.assertEqual(sorted(out), ["vla", "vlm"])
        fake_vlm.run_for_round = staticmethod(bad)
        with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "SKILL_JOBS", jobs), mock.patch.object(R, "base_library", self.lib), \
                mock.patch.object(VJ, "run_for_round", ok("vla", 1.0)), mock.patch.dict("sys.modules", {"fake_vlm_job": fake_vlm}):
            st = R.do_round(self.run, "g1-d", self.cand, False)
        self.assertIn("vlm: over its cap", st["skills_invalid"])
        self.assertAlmostEqual(st["overhead_usd"], 1.5)
        self.assertNotIn("day", st["phases"])

    def test_a_standalone_job_records_the_checkpoint_and_its_diversity(self):
        """vla.job run (no round made rounds/<id> yet): the job's output -> the models store (checkpoints.json with
        data_diversity, D60's form), vla.json, vla-diversity.json and the job log."""
        self.with_config({"scope": "recovery"})
        enc = self.tmp / "models" / "vla-encoder" / ("b" * 64)
        enc.parent.mkdir(parents=True)
        enc.write_bytes(b"enc")
        sel = {"train": [{"source": "archive", "task": "P4a", "verbs": ["place"], "objects": ["ball"], "scene": "lab bench",
                          "lighting": "lab", "condition": "nominal", "rows": 10, "weight": 1.0}] * 3,
               "holdback": [], "counts": {"train": 3}, "rules": {}, "scan_problems": 0}

        class Slot:
            box, usd_h, name, devices = None, 0.9, "box-a", []

        class Stub:
            def acquire(self, gb):
                return Slot()

            def run(self, slot, bundle, jid, sums, run_s, back):
                back.mkdir(parents=True)
                (back / "ckpt.pt").write_bytes(b"weights")
                (back / "metrics.json").write_text(json.dumps({"val_loss": 0.03}))
                (back / "diversity_visual.json").write_text(json.dumps({"vendi_frames": 4.5, "frames": 9, "clips": 3,
                                                                        "encoder": "dinov2-small"}))
                return {"rc": 0, "timed_out": False, "log": "trained\n", "error": None}
        with mock.patch.object(VJ, "MODELS_ROOT", self.tmp / "models"), mock.patch.object(VJ, "ENCODER_STORE", enc.parent), \
                mock.patch.object(VJ, "STAGE_ROOT", self.tmp / "stage"), mock.patch.object(VJ, "_select", lambda *a: sel), \
                mock.patch.object(VJ, "build_bundle", lambda *a: ({"files": [], "counts": {"train:archive": 3}}, "")):
            rec = VJ.run_for_round(self.tmp / "standalone", "g0-s", self.cand, known(L4K), runner=Stub())
        self.assertTrue(rec["ok"], rec)
        rd = self.tmp / "standalone" / "rounds" / "g0-s"
        self.assertEqual((rd / "vla-train.log").read_text(), "trained\n")
        dd = rec["data_diversity"]
        self.assertEqual((dd["by"], dd["n"], dd["vendi"]["vendi_frames"]), ("episodes", 3, 4.5))
        self.assertEqual(dd["effective"]["verb"], 1.0)
        ck = json.loads((Path(rec["ckpt_local"]).parent / "checkpoints.json").read_text())
        self.assertEqual((ck["data_diversity"], ck["sha256"]), (dd, rec["ckpt_sha256"]))
        self.assertEqual(json.loads((rd / "vla-diversity.json").read_text())["data_diversity"], dd)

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
