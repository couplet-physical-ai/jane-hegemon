"""vlm/key.py: the exam key, the candidate config, the question enum and the prompt (D61)."""
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest import mock

from vlm import key as K

BASE = {"name": "qwen3.5-2b", "hf": "Qwen/Qwen3.5-2B", "revision": "b" * 40, "sha256": "a" * 64}
KEY = {"base": BASE}


class KeyTest(unittest.TestCase):
    def test_defaults_and_bounds(self):
        k = K.check_key(KEY)
        self.assertEqual(k["train"]["backend"], "sagemaker-job")
        self.assertEqual(k["train"]["instance"], "ml.g6.xlarge")
        self.assertFalse(k["train"]["spot"])   # on-demand: spot capacity was not there on Nov 18
        self.assertEqual(k["serve"]["inline"], ["monitor", "hand", "next", "go_on"])
        self.assertEqual(k["serve"]["background"], ["where", "placed"])
        self.assertEqual(k["base"], BASE)
        for bad in ({**KEY, "per_gen": 2}, {"base": {**BASE, "revision": "main"}}, {"base": {**BASE, "x": 1}}, {},
                    {**KEY, "train": {"backend": "ec2"}}, {**KEY, "train": {"instance": "g6.xlarge"}},
                    {**KEY, "train": {"max_usd_per_candidate": 500}}, {**KEY, "serve": {"inline": ["think"]}},
                    {**KEY, "serve": {"inline": ["label"]}}, {**KEY, "serve": {"inline": ["where"]}},
                    {**KEY, "nope": 1}, {**KEY, "train": {"spot": "yes"}}, {**KEY, "train": {"region": "eu-west-1"}}):
            with self.assertRaises(ValueError, msg=bad):
                K.check_key(bad)

    def test_exam_key_absent(self):
        self.assertIsNone(K.exam_key({"task": "P4a"}))
        self.assertIsNone(K.exam_key({"vla": {"encoder": {}}}))
        self.assertIsNotNone(K.exam_key({"vlm": KEY}))

    def test_config(self):
        k = K.check_key(KEY)
        c = K.check_config({}, k)
        self.assertEqual(c["settle"]["min_p"], 0.85)
        self.assertEqual(K.questions_of(c), list(K.TRAINED))
        self.assertNotIn("label", K.TRAINED)
        self.assertEqual(c["data"]["sources"], {"jev": 1.0, "jane": 1.0, "gt": 0.5, "teacher": 1.0})
        self.assertIn("teacher", K.SOURCES)
        self.assertEqual(K.check_config({"data": {"sources": {"teacher": 2.0}}}, k)["data"]["sources"], {"teacher": 2.0})
        c2 = K.check_config({"settle": {"kinds": []}, "data": {"questions": ["where", "placed"]}}, k)
        self.assertEqual(K.questions_of(c2), ["where", "placed"])
        for bad in ({"settle": {"kinds": ["think"]}}, {"settle": {"min_p": 1.5}}, {"data": {"sources": {"l1": 1}}},
                    {"data": {"sources": {"jev": 0}}}, {"data": {"questions": ["label"]}}, {"model": {"cams": ["wrist_l"]}},
                    {"model": {"lora_r": 1024}}, {"model": {"base": "other"}}, {"extra": 1}, []):
            with self.assertRaises(ValueError, msg=bad):
                K.check_config(bad, k)
        with self.assertRaises(ValueError):
            K.check_config({}, None)

    def test_config_sha(self):
        a = K.config_sha('{"settle": {"min_p": 0.9}, "data": {}}', "x")
        self.assertEqual(a, K.config_sha('{"data":{},"settle":{"min_p":0.9}}', "x"))
        self.assertNotEqual(a, K.config_sha('{"data":{},"settle":{"min_p":0.9}}', "y"))

    def test_prompt(self):
        p = K.prompt("next", {"task": "carry the ball", "stage": "grasp", "failure": "slipped", "check": "ignored"})
        self.assertIn("A) RETRY_STAGE", p)
        self.assertIn("E) GIVE_UP", p)
        self.assertIn("Why the program stopped: slipped", p)
        self.assertNotIn("ignored", p)
        self.assertTrue(p.endswith("Answer with one letter."))
        self.assertIn("left gripper camera", p)
        self.assertNotIn("left gripper", K.prompt("hand", {}, cams=("top",)))
        self.assertEqual(len(K.prompt("where", {"stage": "x" * 999}).splitlines()[1]), len("Robot's current step: ") + 240)
        for q, spec in K.QUESTIONS.items():
            self.assertLessEqual(len(spec["choices"]), len(K.LETTERS), q)
        self.assertEqual(set(K.KIND_QUESTION.values()) - set(K.QUESTIONS), set())

    def test_prompts_are_veil_clean(self):
        try:
            from veil.core import lint
        except Exception as e:  # noqa: BLE001
            self.skipTest(f"veil.core: {e}")
        for q, spec in K.QUESTIONS.items():
            self.assertEqual(lint(K.prompt(q, {}), where=q), [], q)
            self.assertEqual(lint(" ".join(spec["choices"]), where=q), [], q)
        self.assertEqual(lint(f"the {K.JANE_NAME} skill"), [])

    def test_cli(self):
        for req, rc in (({"config": "{}", "key": KEY}, 0), ({"config": "{", "key": KEY}, 1), ({"config": "{}", "key": None}, 1)):
            buf = io.StringIO()
            with mock.patch("sys.stdin", io.StringIO(json.dumps(req))), redirect_stdout(buf):
                self.assertEqual(K._cli(["check-config"]), rc, buf.getvalue())


if __name__ == "__main__":
    unittest.main()
