"""The serverless lane's Qwen3.5-4B entry, its role, token-priced worst case, and the image probe's rows (fakes; no AWS,
no boto3)."""
import base64
import json
import tempfile
import unittest
from pathlib import Path

from vlm import key as K
from vlm.sm import config as C
from vlm.sm import role as R
from vlm.sm import serverless_probe as P
from vlm.sm import submit as S
from vlm.tests import sm_fakes as F
from vlm.tests.test_sm_submit import setup_world

ARN = "arn:aws:sagemaker:us-east-1:aws:hub-content/SageMakerPublicHub/Model/huggingface-vlm-qwen3-5-4b/1.15.1"
HUB = {"HubContentArn": ARN, "HubContentVersion": "1.15.1", "HubContentDocument": json.dumps({"RecipeCollection": [
    {"Name": "verl-sft-qwen-3-dot-5-4b-fft", "Type": "FineTuning", "CustomizationTechnique": "SFT"},
    {"Name": "verl-sft-qwen-3-dot-5-4b-lora", "Type": "FineTuning", "CustomizationTechnique": "SFT", "Peft": "LORA",
     "SequenceLength": "16K", "ServerlessMeteringType": "Token-based"}]})}


class ConfigTest(unittest.TestCase):
    def test_models_and_price(self):
        self.assertIs(C.serverless_model(None), C.SERVERLESS)
        self.assertIs(C.serverless_model("gemma-4-e2b"), C.SERVERLESS)
        with self.assertRaises(C.ConfigError):
            C.serverless_model("qwen-9000")
        self.assertAlmostEqual(C.serverless_token_price(ARN), 0.5e-6)
        self.assertIsNone(C.serverless_token_price("arn:aws:sagemaker:us-east-1:aws:hub-content/SageMakerPublicHub/"
                                                   "Model/huggingface-vlm-gemma-4-e2b-instruct/1.2.0"))
        self.assertIsNone(C.serverless_token_price(""))


class RoleTest(unittest.TestCase):
    def test_serverless_role(self):
        iam = F.FakeIAM()
        out = R.ensure(iam, C.SERVERLESS_ROLE_NAME)
        self.assertEqual(out["problems"], [])
        self.assertIn(R.SERVERLESS_POLICY_NAME, iam.roles[C.SERVERLESS_ROLE_NAME]["inline"])
        self.assertEqual(R.ensure(iam, C.SERVERLESS_ROLE_NAME)["changed"], [])
        pol = R.serverless_policy()
        acts = {a for s in pol["Statement"] for a in ([s["Action"]] if isinstance(s["Action"], str) else s["Action"])}
        self.assertNotIn("ecr:BatchGetImage", acts)
        self.assertNotIn("iam:PassRole", acts)
        self.assertIn("sagemaker:CreateModelPackage", acts)
        res = [r for s in pol["Statement"] if s["Sid"] == "CreateOutputPackages" for r in s["Resource"]]
        self.assertTrue(all("jh-vlm-models" in r for r in res), res)
        # the instance-job role is unchanged and its check does not accept the serverless policy
        self.assertEqual(R.problems(R.show(iam), C.ROLE_NAME)[0],
                         f"role {C.ROLE_NAME} does not exist (python -m vlm.sm.role ensure)")


class PlanTest(unittest.TestCase):
    def test_qwen_plan_preflight(self):
        cl, code, base, data = setup_world(self, sagemaker=F.FakeSageMaker(hub=HUB))
        R.ensure(cl.iam, C.SERVERLESS_ROLE_NAME)
        rec = S.recipe_from_hub(HUB, "verl-sft-qwen-3-dot-5-4b-lora")
        tr = {"uri": data["uri"], "sha256": data["sha256"]}
        cfg = P.PROBE_CFG
        p = S.plan_serverless(run=P.RUN, candidate="qwen3-5-4b", campaign="jh-vlm", recipe=rec, train=tr,
                              validation=tr, config=cfg, key={"train": {}}, model="qwen3-5-4b", est_tokens=100000,
                              max_usd=3.0, extra_hp={"dataset_max_len": 2048})
        req = p["request"]
        self.assertEqual(req["RoleArn"], C.SERVERLESS_ROLE_ARN)
        self.assertEqual(req["HyperParameters"]["global_batch_size"], "64")
        self.assertEqual(req["HyperParameters"]["lora_rank"], "8")
        self.assertEqual(req["HyperParameters"]["dataset_max_len"], "2048")
        self.assertEqual(req["ServerlessJobConfig"]["BaseModelArn"], ARN)
        self.assertAlmostEqual(S.worst_case_usd(p), 100000 * 0.5e-6 * S.SERVERLESS_SAFETY)
        self.assertEqual(S.preflight(p, cl), [])
        p2 = dict(p, est_tokens=10 ** 10)
        self.assertTrue(any("exceeds the cap" in x for x in S.preflight(p2, cl)))
        p3 = {k: v for k, v in p.items() if k != "est_tokens"}
        self.assertTrue(any("price unknown" in x for x in S.preflight(p3, cl)))
        # D101: the probe without --max-usd has no dollar cap (no worst-case refusal); a key's own cap still binds
        p4 = S.plan_serverless(run=P.RUN, candidate="qwen3-5-4b", campaign="jh-vlm", recipe=rec, train=tr,
                               validation=tr, config=cfg, key={"train": {"max_usd_per_candidate": None}},
                               model="qwen3-5-4b", est_tokens=10 ** 10, extra_hp={"dataset_max_len": 2048})
        self.assertIsNone(p4["max_usd"])
        self.assertEqual(S.preflight(p4, cl), [])
        self.assertTrue(any("exceeds the cap" in x for x in S.preflight(dict(p4, max_usd=3.0), cl)))
        self.assertEqual(S.submit(p, cl)["status"], "submitted")
        m = S.meter({"ServerlessJobConfig": {"BaseModelArn": ARN}, "BillableTokenCount": 2_000_000})
        self.assertAlmostEqual(m["usd"], 1.0)

    def test_gemma_plan_unchanged(self):
        rec = {"arn": "arn:x", "version": "1", "recipe": "r", "sequence_length": None}
        tr = {"uri": "s3://b/k", "sha256": "a" * 64}
        a = S.plan_serverless(run="r", candidate="c", campaign="x", recipe=rec, train=tr, validation=tr,
                              config=P.PROBE_CFG, key={"train": {"max_usd_per_candidate": 5}})
        self.assertEqual(a["request"]["RoleArn"], C.ROLE_ARN)
        self.assertNotIn("serverless_model", a)
        self.assertEqual(a["request"]["HyperParameters"]["global_batch_size"], "128")


class ProbeRowsTest(unittest.TestCase):
    def test_build(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        ds = Path(d.name) / "ds"
        (ds / "images").mkdir(parents=True)
        exs = []
        for i in range(12):
            q = ["placed", "hand", "where"][i % 3]
            ch = K.QUESTIONS[q]["choices"]
            tgt = {c: 0.0 for c in ch}
            tgt[ch[i % len(ch)]] = 1.0
            imgs = {}
            for c in (("top", "wrist_r") if i % 2 else ("top",)):
                b = bytes([0xFF, 0xD8, i, len(c)])
                (ds / "images" / f"{i}{c}.jpg").write_bytes(b)
                imgs[c] = f"images/{i}{c}.jpg"
            exs.append({"id": f"{i:016x}", "q": q, "choices": ch, "target": tgt, "images": imgs,
                        "ctx": {"task": "move the ball", "stage": "grasp"}})
        (ds / "train.jsonl").write_text("".join(json.dumps(e) + "\n" for e in exs))
        (ds / "holdback.jsonl").write_text('{"id": "never"}\n')
        out = P.build(ds, Path(d.name) / "out", n_train=8, n_val=4)
        tr, va = out["files"]["train"], out["files"]["validation"]
        self.assertEqual((tr["rows"], va["rows"]), (8, 4))
        self.assertFalse(set(tr["ids"]) & set(va["ids"]))
        rows = [json.loads(x) for x in Path(tr["path"]).read_text().splitlines()]
        for r in rows:
            u, a = r["messages"]
            self.assertEqual((u["role"], a["role"]), ("user", "assistant"))
            self.assertEqual(u["content"].count("<image>"), len(r["images"]))
            self.assertIn(a["content"], K.LETTERS)
            self.assertTrue(u["content"].endswith("Answer with one letter."))
        first = next(e for e in exs if e["id"] == tr["ids"][0])
        self.assertEqual(base64.b64decode(rows[0]["images"][0]["image"].split("base64,", 1)[1]),
                         (ds / first["images"]["top"]).read_bytes())
        self.assertEqual(P.build(ds, Path(d.name) / "out2", n_train=8, n_val=4)["files"]["train"]["sha256"],
                         tr["sha256"])
        with self.assertRaises(ValueError):
            P.build(ds, Path(d.name) / "out3", n_train=64, n_val=16)

    def test_answer_letter(self):
        ex = {"q": "placed", "target": {"yes": 0.3, "no": 0.7}}
        self.assertEqual(P.answer_letter(ex), K.options("placed")[[c for _, c in K.options("placed")].index("no")][0])
        tie = {"q": "placed", "target": {"yes": 0.5, "no": 0.5}}
        self.assertEqual(P.answer_letter(tie), "A")


if __name__ == "__main__":
    unittest.main()
