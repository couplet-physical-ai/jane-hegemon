"""vlm/sm/config.py and vlm/sm/role.py against fakes (no AWS, no boto3)."""
import json
import re
import unittest

from vlm.sm import config as C
from vlm.sm import role as R
from vlm.tests import sm_fakes as F


class ConfigTest(unittest.TestCase):
    def test_price_pinned_live_unknown(self):
        self.assertEqual(C.price("ml.g6.xlarge"), 1.127)
        self.assertEqual(C.price("ml.g6.xlarge", F.FakePricing(usd=1.2)), 1.2)
        self.assertEqual(C.price("ml.g6.xlarge", F.FakePricing(fail=True)), 1.127)   # unreachable -> pinned
        self.assertEqual(C.price("ml.g6.xlarge", F.FakePricing(usd=None)), 1.127)
        self.assertEqual(C.price_info("ml.g5.xlarge")["source"], C.PRICES_SOURCE)
        with self.assertRaises(ValueError):
            C.price("ml.p5.48xlarge")
        with self.assertRaises(ValueError):
            C.price("ml.p5.48xlarge", F.FakePricing(usd=98.0))   # unknown stays refused even if the API knows it

    def test_job_name(self):
        n = C.job_name("lineage-4", "cand_07.vlm", "ab" * 32, "train")
        self.assertTrue(n.startswith("jh-vlm-lineage-4-cand-07-vlm-t-abababab"))
        self.assertLessEqual(len(n), 63)
        self.assertEqual(n, C.job_name("lineage-4", "cand_07.vlm", "ab" * 32, "train"))   # deterministic
        self.assertNotEqual(n, C.job_name("lineage-4", "cand_07.vlm", "cd" * 32, "train"))
        self.assertIn("-e-", C.job_name("lineage-4", "c", "ab" * 32, "eval"))
        long = C.job_name("r" * 200, "c" * 200, "f" * 64, "eval")
        self.assertLessEqual(len(long), 63)
        self.assertTrue(re.match(r"^[a-z0-9-]+$", long))
        for bad in (("r", "c", "xyz", "train"), ("r", "c", "ab" * 32, "serve")):
            with self.assertRaises(ValueError):
                C.job_name(*bad)

    def test_tags_and_keys(self):
        t = {d["Key"]: d["Value"] for d in C.tags("jh-vlm", "smoke-vlm-sm", "c1", {"x": "a,b"})}
        self.assertEqual(t["jh:campaign"], "jh-vlm")
        self.assertEqual(t["exowatt:project"], "jane-hegemon")
        self.assertEqual(t["exowatt:owner"], "operator")
        self.assertEqual(t["ManagedBy"], "jane-hegemon-vlm")
        self.assertEqual(t["x"], "a_b")
        sha = "0" * 64
        self.assertEqual(C.tar_key("base", sha), f"sagemaker/vlm/assets/bases/{sha}.tar")
        self.assertEqual(C.tar_key("data", sha), f"sagemaker/vlm/data/dataset-{sha}.tar")
        self.assertEqual(C.code_key(sha), f"sagemaker/vlm/code/{sha}/sourcedir.tar.gz")
        self.assertEqual(C.model_key("lineage-4", "1" * 64, sha), f"models/lineage-4/vlm/{'1' * 16}/{sha}")
        for bad in (lambda: C.tar_key("x", sha), lambda: C.tar_key("data", "abc"), lambda: C.model_key("../x", sha, sha)):
            with self.assertRaises(ValueError):
                bad()
        self.assertEqual(C.image_parts(C.IMAGE)[3], C.IMAGES[C.IMAGE_TAG])
        with self.assertRaises(ValueError):
            C.image_parts("763104351884.dkr.ecr.us-east-1.amazonaws.com/huggingface-pytorch-training:latest")

    def test_not_found(self):
        self.assertTrue(C.is_not_found(F.FakeError("ValidationException", "Requested resource not found.")))
        self.assertFalse(C.is_not_found(F.FakeError("ValidationException", "bad name")))
        self.assertFalse(C.is_not_found(F.FakeError("AccessDenied")))


class RoleTest(unittest.TestCase):
    def test_policies_least_privilege(self):
        trust = R.trust_policy()
        st = trust["Statement"][0]
        self.assertEqual(st["Principal"], {"Service": "sagemaker.amazonaws.com"})
        self.assertEqual(st["Condition"], {"StringEquals": {"aws:SourceAccount": C.ACCOUNT}})
        pol = R.access_policy()
        s3 = [s for s in pol["Statement"] if any(str(a).startswith("s3:") for a in
                                                 (s["Action"] if isinstance(s["Action"], list) else [s["Action"]]))]
        res = [r for s in s3 for r in (s["Resource"] if isinstance(s["Resource"], list) else [s["Resource"]])]
        self.assertEqual(sorted(r for r in res if r.endswith("*")),
                         [f"arn:aws:s3:::{C.BUCKET}/models/*", f"arn:aws:s3:::{C.BUCKET}/sagemaker/vlm/*"])
        self.assertNotIn("*", res)
        lst = [s for s in pol["Statement"] if s["Action"] == "s3:ListBucket"][0]
        self.assertTrue(all(p.startswith(("sagemaker/vlm/", "models/")) for p in lst["Condition"]["StringLike"]["s3:prefix"]))
        acts = {a for s in pol["Statement"] for a in (s["Action"] if isinstance(s["Action"], list) else [s["Action"]])}
        self.assertFalse({a for a in acts if a.startswith(("iam:", "sts:", "sagemaker:")) or a.endswith(":*")})
        self.assertNotIn("s3:DeleteObject", acts)
        ecr = [s for s in pol["Statement"] if s["Sid"] == "EcrPullDlc"][0]
        self.assertEqual(ecr["Resource"], "arn:aws:ecr:us-east-1:763104351884:repository/*")
        logs = [s for s in pol["Statement"] if s["Sid"] == "Logs"][0]
        self.assertTrue(all("/aws/sagemaker/" in r for r in logs["Resource"]))

    def test_ensure_idempotent(self):
        iam = F.FakeIAM()
        self.assertEqual(R.problems(R.show(iam)), [f"role {C.ROLE_NAME} does not exist (python -m vlm.sm.role ensure)"])
        out = R.ensure(iam)
        self.assertEqual(out["changed"], ["created", "policy"])
        self.assertEqual(out["problems"], [])
        self.assertEqual(out["arn"], C.ROLE_ARN)
        tags = {t["Key"]: t["Value"] for t in iam.roles[C.ROLE_NAME]["tags"]}
        self.assertEqual(tags["exowatt:project"], "jane-hegemon")
        iam.calls.clear()
        self.assertEqual(R.ensure(iam)["changed"], [])
        self.assertEqual(iam.calls, [])
        iam.roles[C.ROLE_NAME]["trust"] = json.dumps({"Version": "2012-10-17", "Statement": []})
        self.assertEqual(R.ensure(iam)["changed"], ["trust"])
        iam.roles[C.ROLE_NAME]["attached"].append("arn:aws:iam::aws:policy/AmazonSageMakerFullAccess")
        probs = R.problems(R.show(iam))
        self.assertTrue(any("extra policies" in p for p in probs), probs)
        self.assertEqual(iam.roles[C.ROLE_NAME]["attached"], ["arn:aws:iam::aws:policy/AmazonSageMakerFullAccess"])


class MotoRoleTest(unittest.TestCase):
    def test_ensure_on_moto(self):
        try:
            import boto3
            from moto import mock_aws
        except ImportError:
            self.skipTest("boto3/moto not installed (CI image is stdlib only)")
        with mock_aws():
            iam = boto3.client("iam", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
            out = R.ensure(iam)
            self.assertEqual(out["problems"], [], out)
            self.assertEqual(R.ensure(iam)["changed"], [])


if __name__ == "__main__":
    unittest.main()
