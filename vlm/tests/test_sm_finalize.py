"""vlm/sm/finalize.py, register.py, evaluate.py: safe extraction, adapter verification, the store, the job log."""
import hashlib
import io
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vlm.sm import config as C
from vlm.sm import evaluate as EV
from vlm.sm import finalize as FZ
from vlm.sm import register as RG
from vlm.sm import submit as S
from vlm.tests import sm_fakes as F
from vlm.tests.test_sm_submit import CFG, KEY, setup_world

W = b"weights" * 100
CONF = b'{"peft_type": "LORA"}'
EVAL = {"n": 70, "agreement": 0.8, "questions": {"hand": {"n": 40, "agreement": 0.9, "answered_share": 0.5,
                                                          "answered_agreement": 0.97}},
        "enabled": ["hand"], "latency_ms": {"p50": 12.5, "p95": 20.1}}


def h(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def model_tar(files: dict, extra=None) -> bytes:
    """A model.tar.gz like SageMaker's (members under ./), files {name: bytes}; extra(tf) adds odd members."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for n, b in files.items():
            ti = tarfile.TarInfo("./" + n)
            ti.size = len(b)
            tf.addfile(ti, io.BytesIO(b))
        if extra:
            extra(tf)
    return buf.getvalue()


def good_files(sums: str | None = None) -> dict:
    return {"adapter/adapter_model.safetensors": W, "adapter/adapter_config.json": CONF,
            "metrics.json": b'{"steps": 3}', "evaluate.json": json.dumps(EVAL).encode(),
            "adapter.sha256": (sums if sums is not None else
                               f"{h(W)}  adapter/adapter_model.safetensors\n{h(CONF)}  adapter/adapter_config.json\n").encode(),
            "junk/ignored.bin": b"x"}


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name)
        S.TMP_ROOT = self.root / "tmp"
        p = mock.patch.dict(os.environ, {"JH_MODELS_ROOT": str(self.root / "models"),
                                         "JH_VLM_JOBS": str(self.root / "jobs.jsonl")})
        p.start()
        self.addCleanup(p.stop)

    def job(self, s3, files=None, blob=None, status="Completed"):
        key = "sagemaker/vlm/jobs/jh-vlm-x-c-t-0123456789/output/model.tar.gz"
        s3.put(key, blob if blob is not None else model_tar(files or good_files()))
        return {"TrainingJobName": "jh-vlm-x-c-t-0123456789", "TrainingJobStatus": status,
                "TrainingJobArn": "arn:x", "ModelArtifacts": {"S3ModelArtifacts": C.s3_uri(key)},
                "ResourceConfig": {"InstanceType": "ml.g6.xlarge", "InstanceCount": 1},
                "BillableTimeInSeconds": 120, "TrainingTimeInSeconds": 200, "EnableManagedSpotTraining": True,
                "Tags": C.tags("jh-vlm", "smoke-vlm-sm", "c1", {"jh:mode": "train"})}


class FinalizeTest(Base):
    def test_finalize_registers(self):
        s3 = F.FakeS3()
        d = self.job(s3)
        cl = F.clients(s3=s3)
        cfg_sha = "c" * 64
        rec = FZ.finalize(d, cl, run="smoke-vlm-sm", cfg_sha=cfg_sha, extra={"diversity": {"task": 1.0}})
        p = Path(rec["path"])
        self.assertEqual(p.parent, self.root / "models" / "smoke-vlm-sm" / "vlm" / ("c" * 16))
        self.assertEqual(S.sha256_file(p), rec["sha256"])
        self.assertEqual(p.stat().st_mode & 0o777, 0o444)
        with tarfile.open(p) as tf:
            self.assertEqual(tf.getnames(), ["adapter/adapter_config.json", "adapter/adapter_model.safetensors"])
        self.assertEqual(rec["evaluate"], EVAL)
        self.assertEqual(rec["diversity"], {"task": 1.0})
        self.assertAlmostEqual(rec["meter"]["usd"], 120 * 1.127 / 3600, places=5)
        self.assertEqual(rec["archive_uri"], C.s3_uri(C.model_key("smoke-vlm-sm", cfg_sha, rec["sha256"])))
        self.assertEqual(s3.objects[(C.BUCKET, C.model_key("smoke-vlm-sm", cfg_sha, rec["sha256"]))]["meta"],
                         {"sha256": rec["sha256"]})
        ck = json.loads((p.parent / "checkpoints.json").read_text())
        self.assertEqual(ck["sha256"], rec["sha256"])
        jobs = [json.loads(x) for x in (self.root / "jobs.jsonl").read_text().splitlines()]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["campaign"], "jh-vlm")
        self.assertEqual(jobs[0]["adapter_sha256"], rec["sha256"])
        self.assertIn("hand n=40", jobs[0]["evaluate"])
        self.assertEqual(RG.cached("smoke-vlm-sm", cfg_sha)["sha256"], rec["sha256"])
        # again: the same file, never rewritten, index appended, archive not re-uploaded
        n_up = len([c for c in s3.calls if c[0] == "upload_file"])
        rec2 = FZ.finalize(d, cl, run="smoke-vlm-sm", cfg_sha=cfg_sha)
        self.assertEqual(rec2["sha256"], rec["sha256"])
        self.assertFalse(rec2["archive_uploaded"])
        self.assertEqual(len([c for c in s3.calls if c[0] == "upload_file"]), n_up)
        self.assertEqual(len((p.parent / "index.jsonl").read_text().splitlines()), 2)

    def test_single_hex_sums(self):
        s3 = F.FakeS3()
        d = self.job(s3, good_files(sums=h(W) + "\n"))
        self.assertEqual(FZ.fetch_outputs(d, s3, self.root / "w")["adapter_sums"], {"adapter_model.safetensors": h(W)})

    def test_tampered_adapter_refused(self):
        s3 = F.FakeS3()
        files = good_files()
        files["adapter/adapter_model.safetensors"] = W + b"!"
        with self.assertRaises(FZ.FinalizeError):
            FZ.finalize(self.job(s3, files), F.clients(s3=s3), run="r", cfg_sha="c" * 64)
        self.assertFalse((self.root / "models").exists())
        files = good_files(sums=f"{h(CONF)}  adapter/adapter_config.json\n")       # weights not covered
        with self.assertRaises(FZ.FinalizeError):
            FZ.fetch_outputs(self.job(s3, files), s3, self.root / "w2")
        files = good_files()
        del files["adapter.sha256"]
        with self.assertRaises(FZ.FinalizeError):
            FZ.fetch_outputs(self.job(s3, files), s3, self.root / "w3")

    def test_links_and_dotdot_refused(self):
        s3 = F.FakeS3()

        def symlink(tf):
            ti = tarfile.TarInfo("./adapter/evil")
            ti.type, ti.linkname = tarfile.SYMTYPE, "/etc/passwd"
            tf.addfile(ti)

        def hardlink(tf):
            ti = tarfile.TarInfo("./other")
            ti.type, ti.linkname = tarfile.LNKTYPE, "./metrics.json"
            tf.addfile(ti)

        def dotdot(tf):
            ti = tarfile.TarInfo("../escape.json")
            ti.size = 1
            tf.addfile(ti, io.BytesIO(b"x"))

        def absolute(tf):
            ti = tarfile.TarInfo("/tmp/abs.json")
            ti.size = 1
            tf.addfile(ti, io.BytesIO(b"x"))
        for i, bad in enumerate((symlink, hardlink, dotdot, absolute)):
            with self.assertRaises(FZ.FinalizeError, msg=bad.__name__):
                FZ.fetch_outputs(self.job(s3, blob=model_tar(good_files(), bad)), s3, self.root / f"l{i}")
        self.assertFalse((self.root / "escape.json").exists())

    def test_size_cap_and_status(self):
        s3 = F.FakeS3()
        d = self.job(s3)
        FZ.download_artifact(d, s3, self.root / "m.tar.gz")
        with self.assertRaises(FZ.FinalizeError):
            FZ.safe_extract(self.root / "m.tar.gz", self.root / "x", max_member=100)
        with self.assertRaises(FZ.FinalizeError):
            FZ.safe_extract(self.root / "m.tar.gz", self.root / "y", max_total=500)
        with self.assertRaises(FZ.FinalizeError):
            FZ.fetch_outputs({**d, "TrainingJobStatus": "Failed"}, s3, self.root / "z")

    def test_register_never_overwrites(self):
        src = self.root / "a.tar"
        src.write_bytes(b"adapter")
        sha = h(b"adapter")
        d = RG.store_dir("run1", "d" * 64)
        d.mkdir(parents=True)
        (d / sha).write_bytes(b"something else")
        with self.assertRaises(OSError):
            RG.put_adapter("run1", "d" * 64, src, {})
        self.assertEqual((d / sha).read_bytes(), b"something else")
        s3 = F.FakeS3()
        s3.put(C.model_key("run2", "d" * 64, sha), b"other", sha="0" * 64)
        with self.assertRaises(S.SubmitError):
            RG.put_adapter("run2", "d" * 64, src, {}, s3=s3)


class EvaluateTest(Base):
    def test_summary(self):
        s = EV.summary(EVAL)
        self.assertTrue(s.startswith("n=70 agree=0.800"), s)
        self.assertIn("hand n=40 agree=0.900 ans=0.50@0.970", s)
        self.assertIn("enabled=[hand]", s)
        self.assertIn("p50/p95 12.5/20.1 ms", s)
        self.assertEqual(EV.summary(None), "no evaluate.json")
        self.assertTrue(EV.summary({}).startswith("n=0"))

    def test_eval_job(self):
        cl, code, base, data = setup_world(self)
        stored = {"run": "smoke-vlm-sm", "cfg_sha": "c" * 64, "sha256": h(b"adapter")}
        akey = C.model_key("smoke-vlm-sm", "c" * 64, stored["sha256"])
        cl.s3.put(akey, b"adapter", sha=stored["sha256"])
        p = EV.plan_eval(run="smoke-vlm-sm", candidate="c1", campaign="jh-vlm", code=code, base=base, dataset=data,
                         stored=stored, config=CFG, key=KEY)
        req = p["request"]
        self.assertEqual(json.loads(req["HyperParameters"]["mode"]), "eval")
        self.assertEqual(json.loads(req["HyperParameters"]["adapter_sha256"]), stored["sha256"])
        self.assertEqual([c["ChannelName"] for c in req["InputDataConfig"]], ["code", "base", "dataset", "adapter"])
        self.assertIn("-e-", p["name"])
        self.assertEqual(S.preflight(p, cl), [])
        out_key = f"sagemaker/vlm/jobs/{p['name']}/output/model.tar.gz"
        cl.s3.put(out_key, model_tar({"evaluate.json": json.dumps(EVAL).encode(), "metrics.json": b"{}"}))
        cl.sagemaker.scripts[p["name"]] = [{"TrainingJobStatus": "Completed", "BillableTimeInSeconds": 60,
                                            "TrainingTimeInSeconds": 60,
                                            "ModelArtifacts": {"S3ModelArtifacts": C.s3_uri(out_key)}}]
        out = EV.run_eval(p, cl, poll_s=1, sleep=lambda s: None)
        self.assertEqual(out["evaluate"], EVAL)
        self.assertAlmostEqual(out["meter"]["usd"], 60 * 1.127 / 3600, places=5)
        self.assertEqual(out["job"]["mode"], "eval")
        self.assertEqual(out["job"]["adapter_sha256"], stored["sha256"])
        self.assertEqual(len((self.root / "jobs.jsonl").read_text().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
