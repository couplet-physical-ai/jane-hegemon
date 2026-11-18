"""vlm/job.py (D61): the look skill's gen-level job phase, with a fake pipeline (no AWS, no data build). No key or no
config: None (the round is as before); fake rounds; the cache (a promoted config reuses its adapter: no job, no spend);
too little data, a failed / stopped job, a job without an adapter and any exception: vlm-invalid.json with the reason
and the metered cost; a finished job: vlm.json with the stored adapter, the enabled questions and the cost; resumable."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vlm import job as MJ
from vlm import key as K

REPO = Path(__file__).resolve().parents[2]
BASE_SHA = "a" * 64
KEY = {"base": {"name": "qwen3.5-2b", "hf": "Qwen/Qwen3.5-2B", "revision": "b" * 40, "sha256": BASE_SHA},
       "data": {"min_examples": 10}}
EXAM = {"task": "P4a", "vlm": KEY}


class FakePipe:
    def __init__(self, n_train=50, status="Completed", stored=True, usd=0.42):
        self.n, self.status, self.stored, self.usd = n_train, status, stored, usd
        self.trained = []

    def dataset(self, dest, cfg, exam):
        return {"dest": str(dest), "manifest_sha256": "m" * 64, "counts": {"examples": {"train": self.n, "holdback": 5}},
                "data_diversity": {"labels": {"question": 4.2}}}

    def train(self, **kw):
        self.trained.append(kw)
        out = {"job": "jh-vlm-x", "status": self.status, "failure": None if self.status == "Completed" else "boom",
               "meter": {"usd": self.usd, "billable_s": 600, "instance": "ml.g6.xlarge", "price_usd_h": 1.127}}
        if self.stored and self.status == "Completed":
            out["stored"] = {"sha256": "c" * 64, "path": "/models/x/vlm/c", "archive_uri": "s3://b/models/x",
                             "evaluate": {"enabled": ["next", "where", "bogus"]}, "metrics": {"steps": 10}}
        return out


class Job(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-vlmjob-"))
        self.run, self.cand = self.tmp / "lineage-4", self.tmp / "cand"
        (self.cand / "vlm").mkdir(parents=True)
        (self.cand / "vlm" / "config.json").write_text(json.dumps({"settle": {"min_p": 0.9}}))
        self.bases = self.tmp / "bases"
        self.bases.mkdir()
        (self.bases / f"{BASE_SHA}.tar").write_bytes(b"base")
        self.p = [mock.patch.object(MJ, "BASES", self.bases), mock.patch.object(MJ, "STAGE_ROOT", self.tmp / "stage"),
                  mock.patch.dict("os.environ", {"JH_MODELS_ROOT": str(self.tmp / "models")})]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rd(self, cid="g1-v"):
        return self.run / "rounds" / cid

    def test_no_key_or_no_config(self):
        self.assertIsNone(MJ.run_for_round(self.run, "g1-v", self.cand, {"task": "P4a"}, runner=FakePipe()))
        self.assertIsNone(MJ.run_for_round(self.run, "g1-v", self.tmp / "nocfg", EXAM, runner=FakePipe()))
        self.assertFalse(self.run.exists())

    def test_fake_round(self):
        rec = MJ.run_for_round(self.run, "g1-v", self.cand, EXAM, fake=True)
        self.assertTrue(rec["ok"] and rec["fake"])
        self.assertEqual(rec["config"]["settle"]["min_p"], 0.9)

    def test_trained(self):
        ev, pipe = [], FakePipe()
        rec = MJ.run_for_round(self.run, "g1-v", self.cand, EXAM, runner=pipe, event=ev.append)
        self.assertTrue(rec["ok"])
        self.assertEqual((rec["ckpt_sha256"], rec["enabled"], rec["usd"], rec["gpu_min"]), ("c" * 64, ["next", "where"], 0.42, 10.0))
        self.assertEqual(rec["billing"], "service")
        self.assertEqual(rec["base_local"], str(self.bases / f"{BASE_SHA}.tar"))
        self.assertEqual(rec["config_sha256"], K.config_sha(K.check_config({"settle": {"min_p": 0.9}}, K.check_key(KEY)), BASE_SHA))
        self.assertEqual(pipe.trained[0]["campaign"], "jh-l4")
        self.assertEqual(json.loads((self.rd() / "vlm.json").read_text())["ckpt_sha256"], "c" * 64)
        self.assertEqual(ev[-1]["event"], "vlm-train")
        # resumable: the finished record is returned as is, no second job
        again = MJ.run_for_round(self.run, "g1-v", self.cand, EXAM, runner=pipe)
        self.assertEqual((again["ckpt_sha256"], len(pipe.trained)), ("c" * 64, 1))

    def test_invalid_cases(self):
        for cid, pipe, why in (("g1-a", FakePipe(n_train=3), "too little training data"),
                               ("g1-b", FakePipe(status="Failed"), "boom"),
                               ("g1-c", FakePipe(stored=False), "without an adapter"),
                               ("g1-d", FakePipe(status="Stopped"), "boom")):
            rec = MJ.run_for_round(self.run, cid, self.cand, EXAM, runner=pipe)
            self.assertFalse(rec["ok"], cid)
            self.assertIn(why, rec["why"], cid)
            self.assertTrue((self.rd(cid) / "vlm-invalid.json").exists())
            self.assertFalse((self.rd(cid) / "vlm.json").exists())
        self.assertEqual(json.loads((self.rd("g1-b") / "vlm-invalid.json").read_text())["usd"], 0.42)   # metered anyway

    def test_bad_config_missing_base_and_exceptions(self):
        (self.cand / "vlm" / "config.json").write_text(json.dumps({"settle": {"min_p": 7}}))
        self.assertIn("min_p", MJ.run_for_round(self.run, "g1-e", self.cand, EXAM, runner=FakePipe())["why"])
        (self.cand / "vlm" / "config.json").write_text("{}")
        (self.bases / f"{BASE_SHA}.tar").unlink()
        self.assertIn("not in", MJ.run_for_round(self.run, "g1-f", self.cand, EXAM, runner=FakePipe())["why"])
        boom = FakePipe()
        boom.train = mock.Mock(side_effect=RuntimeError("preflight refused"))
        (self.bases / f"{BASE_SHA}.tar").write_bytes(b"base")
        self.assertIn("preflight refused", MJ.run_for_round(self.run, "g1-g", self.cand, EXAM, runner=boom)["why"])

    def test_cache_reuses_the_adapter(self):
        cfg = K.check_config({"settle": {"min_p": 0.9}}, K.check_key(KEY))
        hit = {"sha256": "d" * 64, "path": "/models/x/vlm/d", "evaluate": {"enabled": ["hand"]}}
        try:
            from vlm.sm import register as RG  # noqa: F401
        except Exception as e:  # noqa: BLE001
            self.skipTest(f"vlm.sm: {e}")
        with mock.patch("vlm.sm.register.cached", lambda run, sha: hit if sha == K.config_sha(cfg, BASE_SHA) else None):
            pipe = FakePipe()
            rec = MJ.run_for_round(self.run, "g2-v", self.cand, EXAM, runner=pipe)
        self.assertEqual((rec["cached"], rec["ckpt_sha256"], rec["enabled"], rec["usd"], pipe.trained), (True, "d" * 64, ["hand"], 0.0, []))

    def test_campaign(self):
        self.assertEqual((MJ.campaign_of(Path("/r/lineage-4")), MJ.campaign_of(Path("/r/smoke-vlm"))), ("jh-l4", "jh-vlm"))


if __name__ == "__main__":
    unittest.main()
