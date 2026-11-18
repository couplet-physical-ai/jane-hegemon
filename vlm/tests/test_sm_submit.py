"""vlm/sm/submit.py: tarballs, request shapes, preflight refusals, idempotent submit, bounded wait, meter (fakes)."""
import gzip
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vlm import key as K
from vlm.sm import config as C
from vlm.sm import role as R
from vlm.sm import submit as S
from vlm.tests import sm_fakes as F

KEY = K.check_key({"base": {"name": "smolvlm-500m", "hf": "HuggingFaceTB/SmolVLM-500M-Instruct", "revision": "b" * 40,
                            "sha256": "a" * 64}, "train": {"spot": True}})   # these cases exercise the spot path
CFG = K.check_config({}, KEY)


def _tmp(t):
    d = tempfile.TemporaryDirectory()
    t.addCleanup(d.cleanup)
    os.environ["JH_VLM_TMP"] = d.name
    S.TMP_ROOT = Path(d.name) / "tmp"
    return Path(d.name)


def setup_world(t, **over):
    """Fakes with the role ensured and code/base/dataset uploaded; -> (clients, code, base, data)."""
    root = _tmp(t)
    cl = F.clients(**over)
    R.ensure(cl.iam)
    (root / "base").mkdir()
    (root / "base" / "config.json").write_text("{}")
    (root / "data" / "images").mkdir(parents=True)
    (root / "data" / "train.jsonl").write_text('{"id": "1"}\n')
    (root / "data" / "images" / "x.jpg").write_bytes(b"\xff\xd8jpg")
    base = S.upload_tar(root / "base", "base", cl.s3)
    data = S.upload_tar(root / "data", "data", cl.s3)
    code = S.upload_code(["vlm/__init__.py", "vlm/key.py", "vlm/sm"], "vlm.sm.probe_entry", cl.s3)
    return cl, code, base, data


def plan_of(cl, code, base, data, **kw):
    return S.plan_job(run="lineage-4", candidate="c1", campaign="jh-vlm", code=code, base=base, dataset=data,
                      config=CFG, key=KEY, **kw)


class TarTest(unittest.TestCase):
    def test_deterministic_and_safe(self):
        root = _tmp(self)
        src = root / "src"
        (src / "b").mkdir(parents=True)
        (src / "a.txt").write_text("a")
        (src / "b" / "c.bin").write_bytes(b"\0" * 10)
        one = S.deterministic_tar(S._members(src), root / "1.tar")
        os.utime(src / "a.txt", (1, 1))
        os.chmod(src / "a.txt", 0o600)
        two = S.deterministic_tar(S._members(src), root / "2.tar")
        self.assertEqual(one["sha256"], two["sha256"])
        g1 = S.deterministic_tar([("x", b"1")], root / "1.tgz", gz=True)
        g2 = S.deterministic_tar([("x", b"1")], root / "2.tgz", gz=True)
        self.assertEqual(g1["sha256"], g2["sha256"])
        with tarfile.open(root / "1.tar") as tf:
            self.assertEqual([m.name for m in tf.getmembers()], ["a.txt", "b/c.bin"])
            self.assertTrue(all(m.mtime == 0 and m.uid == 0 and m.isfile() for m in tf.getmembers()))
        os.symlink(src / "a.txt", src / "link")
        with self.assertRaises(S.SubmitError):
            S._members(src)
        with self.assertRaises(S.SubmitError):
            S.deterministic_tar([("../x", b"1")], root / "3.tar")

    def test_put_once_never_overwrites(self):
        root = _tmp(self)
        s3 = F.FakeS3()
        p = root / "f"
        p.write_bytes(b"hello")
        sha = S.sha256_file(p)
        key = C.tar_key("data", sha)
        self.assertTrue(S.put_once(s3, p, key, sha)["uploaded"])
        self.assertFalse(S.put_once(s3, p, key, sha)["uploaded"])
        self.assertEqual(len([c for c in s3.calls if c[0] == "upload_file"]), 1)
        s3.objects[(C.BUCKET, key)]["meta"]["sha256"] = "f" * 64
        with self.assertRaises(S.SubmitError):
            S.put_once(s3, p, key, sha)

    def test_code_tarball_and_shim(self):
        root = _tmp(self)
        info = S.code_tarball(["vlm/__init__.py", "vlm/key.py", "vlm/sm"], "vlm.sm.probe_entry", root / "s.tar.gz")
        with tarfile.open(root / "s.tar.gz", "r:gz") as tf:
            names = tf.getnames()
            tf.extractall(root / "code", filter="data")
        self.assertIn(S.SHIM, names)
        self.assertIn("vlm/sm/probe_entry.py", names)
        self.assertFalse(any("__pycache__" in n for n in names))
        self.assertEqual(info["sha256"], S.code_tarball(["vlm/__init__.py", "vlm/key.py", "vlm/sm"], "vlm.sm.probe_entry",
                                                        root / "t.tar.gz")["sha256"])
        with gzip.open(root / "s.tar.gz") as g:
            g.read(10)
        with self.assertRaises(S.SubmitError):
            S.code_tarball(["../etc/passwd"], "m", root / "x.tgz")
        with self.assertRaises(S.SubmitError):
            S.shim_source("os; import sys")
        # the shim runs the probe with no argv, from any cwd, and writes the contract's outputs
        ml = root / "ml"
        (ml / "input/config").mkdir(parents=True)
        (ml / "input/data/base").mkdir(parents=True)
        (ml / "input/data/base" / "b.tar").write_bytes(b"base")
        bsha = S.sha256_file(ml / "input/data/base" / "b.tar")
        (ml / "input/config/hyperparameters.json").write_text(json.dumps(
            {"mode": '"train"', "base_sha256": json.dumps(bsha), "config": json.dumps("{}")}))
        import subprocess
        import sys
        env = {**os.environ, "SM_ML_ROOT": str(ml), "JH_PROBE_SKIP_NET": "1", "PYTHONPATH": ""}
        r = subprocess.run([sys.executable, str(root / "code" / S.SHIM), "--config", "junk"], cwd=str(root),
                           env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        m = json.loads((ml / "model/metrics.json").read_text())
        self.assertEqual(m["channel_sha_ok"], {"base": True})
        self.assertEqual(len(m["argv"]), 1)
        self.assertTrue((ml / "model/adapter/adapter_model.safetensors").is_file())
        self.assertIn("adapter/adapter_model.safetensors", (ml / "model/adapter.sha256").read_text())


class RequestTest(unittest.TestCase):
    def test_job_request_shape(self):
        cl, code, base, data = setup_world(self)
        p = plan_of(cl, code, base, data)
        req = p["request"]
        self.assertTrue(req["EnableNetworkIsolation"])
        self.assertTrue(req["EnableManagedSpotTraining"])
        sc = req["StoppingCondition"]
        self.assertEqual(sc["MaxRuntimeInSeconds"], 3600)
        self.assertGreaterEqual(sc["MaxWaitTimeInSeconds"], sc["MaxRuntimeInSeconds"])
        self.assertIn("CheckpointConfig", req)
        self.assertEqual(req["AlgorithmSpecification"]["TrainingImage"], C.IMAGE)
        self.assertIn("@sha256:", C.IMAGE)
        self.assertEqual(req["ResourceConfig"], {"InstanceType": "ml.g6.xlarge", "InstanceCount": 1, "VolumeSizeInGB": 50})
        self.assertNotIn("KeepAlivePeriodInSeconds", req["ResourceConfig"])
        self.assertEqual(req["RoleArn"], C.ROLE_ARN)
        hp = req["HyperParameters"]
        self.assertTrue(all(isinstance(v, str) for v in hp.values()))
        dec = {k: json.loads(v) for k, v in hp.items()}
        self.assertEqual(dec["mode"], "train")
        self.assertEqual(json.loads(dec["config"]), CFG)
        self.assertEqual(dec["base_sha256"], base["sha256"])
        self.assertEqual(dec["dataset_sha256"], data["sha256"])
        self.assertEqual(dec["sagemaker_submit_directory"], "/opt/ml/input/data/code/sourcedir.tar.gz")
        self.assertEqual(dec["sagemaker_program"], S.SHIM)
        self.assertLess(dec["deadline_s"], 3600)
        self.assertEqual([c["ChannelName"] for c in req["InputDataConfig"]], ["code", "base", "dataset"])
        tags = {t["Key"]: t["Value"] for t in req["Tags"]}
        for k in ("jh:campaign", "jh:run", "jh:candidate", "exowatt:project", "exowatt:owner"):
            self.assertIn(k, tags)
        self.assertTrue(req["OutputDataConfig"]["S3OutputPath"].endswith("/sagemaker/vlm/jobs/"))
        # same inputs -> same name (idempotent resume); another attempt -> another name
        self.assertEqual(plan_of(cl, code, base, data)["name"], p["name"])
        self.assertNotEqual(plan_of(cl, code, base, data, attempt=1)["name"], p["name"])
        ondemand = S.job_request(name="n", run="r", candidate="c", campaign="x", instance="ml.g6.xlarge", spot=False,
                                 max_minutes=10, code=code, base=base, dataset=data, config=CFG)
        self.assertNotIn("MaxWaitTimeInSeconds", ondemand["StoppingCondition"])
        self.assertNotIn("CheckpointConfig", ondemand)
        with self.assertRaises(S.SubmitError):
            S.job_request(name="n", run="r", candidate="c", campaign="x", instance="ml.g6.xlarge", spot=False,
                          max_minutes=10, code=code, base=base, dataset=data, config=CFG, mode="eval")

    def test_serverless_request(self):
        hub = {"HubContentArn": "arn:aws:sagemaker:us-east-1:aws:hub-content/SageMakerPublicHub/Model/"
                                "huggingface-vlm-gemma-4-e2b-instruct/1.2.0", "HubContentVersion": "1.2.0",
               "HubContentDocument": json.dumps({"RecipeCollection": [
                   {"Name": "verl-sft-gemma-4-e2b-it-fft", "Type": "FineTuning", "CustomizationTechnique": "SFT"},
                   {"Name": "verl-sft-gemma-4-e2b-it-lora", "Type": "FineTuning", "CustomizationTechnique": "SFT",
                    "Peft": "LORA", "SequenceLength": "32K", "ServerlessMeteringType": "Token-based"}]})}
        rec = S.recipe_from_hub(hub)
        self.assertEqual(rec["version"], "1.2.0")
        with self.assertRaises(S.SubmitError):
            S.recipe_from_hub(hub, "verl-sft-gemma-4-e2b-it-fft")
        cl, code, base, data = setup_world(self, sagemaker=F.FakeSageMaker(hub=hub))
        tr = {"uri": data["uri"], "sha256": data["sha256"]}
        p = S.plan_serverless(run="lineage-4", candidate="c1", campaign="jh-vlm", recipe=rec, train=tr,
                              validation=tr, config=CFG, key=KEY)
        req = p["request"]
        self.assertNotIn("ResourceConfig", req)
        self.assertNotIn("AlgorithmSpecification", req)
        self.assertEqual(req["ServerlessJobConfig"]["JobType"], "FineTuning")
        self.assertEqual(req["ServerlessJobConfig"]["Peft"], "LORA")
        self.assertEqual(req["ServerlessJobConfig"]["BaseModelArn"], rec["arn"])
        self.assertTrue(req["ModelPackageConfig"]["ModelPackageGroupArn"].endswith("model-package-group/jh-vlm-models"))
        self.assertEqual(req["HyperParameters"]["lora_rank"], "16")
        self.assertTrue(all(isinstance(v, str) for v in req["HyperParameters"].values()))
        probs = S.preflight(p, cl)
        self.assertEqual(len(probs), 1, probs)          # only the unknown token price: fail closed
        self.assertIn("price unknown", probs[0])


class PreflightSubmitTest(unittest.TestCase):
    def test_all_good_then_refusals(self):
        cl, code, base, data = setup_world(self)
        p = plan_of(cl, code, base, data)
        self.assertEqual(S.preflight(p, cl), [])
        self.assertAlmostEqual(S.worst_case_usd(p), 1.127)
        # missing object
        o = cl.s3.objects.pop((C.BUCKET, data["key"]))
        self.assertTrue(any("missing" in x for x in S.preflight(p, cl)))
        # wrong sha256 metadata
        cl.s3.objects[(C.BUCKET, data["key"])] = {"body": o["body"], "meta": {"sha256": "e" * 64}}
        self.assertTrue(any("sha256" in x and "dataset" in x for x in S.preflight(p, cl)))
        cl.s3.objects[(C.BUCKET, data["key"])] = o
        # cap exceeded
        p2 = {**p, "max_usd": 1.0}
        self.assertTrue(any("exceeds the cap" in x for x in S.preflight(p2, cl)))
        # unknown price
        p3 = json.loads(json.dumps(p))
        p3["price"] = {"usd_h": None}
        self.assertTrue(any("price unknown" in x for x in S.preflight(p3, cl)))
        # image not found
        self.assertTrue(any("image" in x for x in S.preflight(p, F.clients(**{**cl._given, "ecr": F.FakeECR(())}))))
        # role missing
        self.assertTrue(any("does not exist" in x for x in S.preflight(p, F.clients(**{**cl._given, "iam": F.FakeIAM()}))))
        # quota 0
        q0 = F.FakeQuotas({"ml.g6.xlarge for spot training job usage": 0.0})
        self.assertTrue(any("quota" in x for x in S.preflight(p, F.clients(**{**cl._given, "service_quotas": q0}))))
        # our own active job uses the only slot
        cl.sagemaker.jobs["jh-vlm-other-c-t-0123456789"] = {"TrainingJobName": "jh-vlm-other-c-t-0123456789",
                                                           "TrainingJobStatus": "InProgress",
                                                           "ResourceConfig": {"InstanceType": "ml.g6.xlarge"}}
        self.assertEqual(S.preflight(p, cl), [])          # an on-demand job does not use the spot quota
        cl.sagemaker.jobs["jh-vlm-other-c-t-0123456789"]["EnableManagedSpotTraining"] = True
        self.assertTrue(any("used by our active jobs" in x for x in S.preflight(p, cl)))
        del cl.sagemaker.jobs["jh-vlm-other-c-t-0123456789"]
        # job exists
        S.submit(p, cl)
        self.assertTrue(any("already exists" in x for x in S.preflight(p, cl)))

    def test_submit_idempotent(self):
        cl, code, base, data = setup_world(self)
        p = plan_of(cl, code, base, data)
        self.assertEqual(S.submit(p, cl)["status"], "submitted")
        self.assertEqual(S.submit(p, cl)["status"], "exists")
        self.assertEqual(len(cl.sagemaker.created), 1)
        claim = json.loads(cl.s3.objects[(C.BUCKET, C.job_prefix(p["name"]) + "request.json")]["body"])
        self.assertEqual(claim["plan"]["request"], p["request"])
        cl.sagemaker.jobs[p["name"]]["TrainingJobStatus"] = "Completed"      # frees the one quota slot
        # a crash after the claim, before CreateTrainingJob: the same request proceeds
        p2 = plan_of(cl, code, base, data, attempt=2)
        S._claim(cl, p2, C.BUCKET)
        self.assertEqual(S.submit(p2, cl)["status"], "submitted")
        # a different request under a claimed name is refused
        p3 = plan_of(cl, code, base, data, attempt=3)
        S._claim(cl, p3, C.BUCKET)
        p3["request"]["HyperParameters"]["mode"] = '"eval"'
        with self.assertRaises(S.SubmitError):
            S.submit(p3, cl)
        # refusal on a preflight problem: nothing created
        cl.sagemaker.jobs[p2["name"]]["TrainingJobStatus"] = "Completed"
        p4 = {**plan_of(cl, code, base, data, attempt=4), "max_usd": 0.5}
        with self.assertRaises(S.SubmitError):
            S.submit(p4, cl)
        self.assertNotIn(p4["name"], cl.sagemaker.jobs)

    def test_resource_in_use_is_exists(self):
        cl, code, base, data = setup_world(self)
        p = plan_of(cl, code, base, data)
        real = cl.sagemaker.describe_training_job
        calls = {"n": 0}

        def racy(TrainingJobName):     # the first describe misses a job another caller creates right after
            calls["n"] += 1
            if calls["n"] == 1:
                raise F.FakeError("ValidationException", "Requested resource not found.")
            return real(TrainingJobName=TrainingJobName)
        cl.sagemaker.create_training_job(**p["request"])
        cl.sagemaker.describe_training_job = racy
        with mock.patch.object(S, "preflight", return_value=[]):
            self.assertEqual(S.submit(p, cl)["status"], "exists")
        self.assertEqual(len(cl.sagemaker.created), 1)


class WaitMeterTest(unittest.TestCase):
    def test_wait_completes(self):
        sm = F.FakeSageMaker()
        sm.jobs["j"] = {"TrainingJobName": "j", "TrainingJobStatus": "InProgress"}
        sm.scripts["j"] = [{}, {"TrainingJobStatus": "Completed"}]
        clock = {"t": 0.0}
        d = S.wait(sm, "j", 100, poll_s=10, clock=lambda: clock["t"], sleep=lambda s: clock.__setitem__("t", clock["t"] + s))
        self.assertEqual(d["TrainingJobStatus"], "Completed")
        self.assertFalse(d["_jh"]["stopped_by_wait"])
        self.assertEqual(sm.stopped, [])

    def test_wait_timeout_stops(self):
        sm = F.FakeSageMaker()
        sm.jobs["j"] = {"TrainingJobName": "j", "TrainingJobStatus": "InProgress"}
        clock = {"t": 0.0}
        d = S.wait(sm, "j", 60, poll_s=30, clock=lambda: clock["t"], sleep=lambda s: clock.__setitem__("t", clock["t"] + s))
        self.assertEqual(sm.stopped, ["j"])
        self.assertEqual(d["TrainingJobStatus"], "Stopped")
        self.assertTrue(d["_jh"]["stopped_by_wait"])
        self.assertFalse(d["_jh"]["stop_timeout"])

    def test_wait_stop_bounded(self):
        sm = F.FakeSageMaker()
        sm.jobs["j"] = {"TrainingJobName": "j", "TrainingJobStatus": "InProgress"}
        sm.stop_training_job = lambda TrainingJobName: sm.stopped.append(TrainingJobName)   # never stops
        clock = {"t": 0.0}
        d = S.wait(sm, "j", 60, poll_s=30, stop_wait_s=120, clock=lambda: clock["t"],
                   sleep=lambda s: clock.__setitem__("t", clock["t"] + s))
        self.assertTrue(d["_jh"]["stop_timeout"])
        self.assertLessEqual(clock["t"], 60 + 120 + 30)

    def test_meter(self):
        d = {"ResourceConfig": {"InstanceType": "ml.g6.xlarge", "InstanceCount": 1}, "BillableTimeInSeconds": 360,
             "TrainingTimeInSeconds": 600, "EnableManagedSpotTraining": True}
        m = S.meter(d, 1.127)
        self.assertAlmostEqual(m["usd"], 360 * 1.127 / 3600, places=5)
        self.assertAlmostEqual(m["spot_savings"], 0.4)
        self.assertEqual(m["billable_s"], 360)
        self.assertEqual(S.meter(d)["price_usd_h"], 1.127)          # pinned when not given
        self.assertIsNone(S.meter({**d, "ResourceConfig": {"InstanceType": "ml.zz.xlarge"}})["usd"])
        sv = S.meter({"ServerlessJobConfig": {"BaseModelArn": "arn:x"}, "BillableTokenCount": 1234})
        self.assertEqual(sv["metered"], "tokens")
        self.assertEqual(sv["billable_tokens"], 1234)
        self.assertIsNone(sv["usd"])


class MotoS3Test(unittest.TestCase):
    def test_upload_and_claim_on_moto(self):
        try:
            import boto3
            from moto import mock_aws
        except ImportError:
            self.skipTest("boto3/moto not installed (CI image is stdlib only)")
        root = _tmp(self)
        (root / "d").mkdir()
        (root / "d" / "train.jsonl").write_text("{}\n")
        with mock_aws():
            s3 = boto3.client("s3", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
            s3.create_bucket(Bucket=C.BUCKET)
            a = S.upload_tar(root / "d", "data", s3)
            b = S.upload_tar(root / "d", "data", s3)
            self.assertTrue(a["uploaded"])
            self.assertFalse(b["uploaded"])
            self.assertEqual(s3.head_object(Bucket=C.BUCKET, Key=a["key"])["Metadata"]["sha256"], a["sha256"])


if __name__ == "__main__":
    unittest.main()
