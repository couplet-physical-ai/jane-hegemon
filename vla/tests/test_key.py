"""vla/key.py: the exam key and the candidate config (D59)."""
import json
import unittest

from vla import key as VK

SHA = "a" * 64
KEY = {"encoder": {"name": "siglip-b16-distill-v1", "sha256": SHA}}


class KeyTest(unittest.TestCase):
    def test_defaults_and_bounds(self):
        k = VK.check_key(KEY)
        self.assertEqual(k["train"]["max_usd_per_candidate"], 15.0)
        self.assertEqual(k["chunk"], {"horizon": 16, "execute": 5, "action_hz": 15})
        self.assertEqual(k["per_gen"], 1)
        self.assertFalse(k["record"]["train_cells"])
        for bad in ({**KEY, "per_gen": 2}, {**KEY, "chunk": {"horizon": 4, "execute": 5}}, {"encoder": {"name": "x"}},
                    {**KEY, "train": {"box_class": "cpu"}}, {**KEY, "nope": 1}, {**KEY, "archive": {"x": SHA}},
                    {**KEY, "train": {"max_usd_per_candidate": 500}}):
            with self.assertRaises(ValueError, msg=bad):
                VK.check_key(bad)

    def test_exam_key_absent(self):
        self.assertIsNone(VK.exam_key({"task": "P4a"}))
        self.assertIsNotNone(VK.exam_key({"vla": KEY}))

    def test_config(self):
        k = VK.check_key(KEY)
        c = VK.check_config({}, k)
        self.assertEqual(c["scope"], "recovery")
        self.assertEqual(c["model"]["cams"], ["top", "wrist_l", "wrist_r"])
        with self.assertRaises(ValueError):
            VK.check_config({}, None)   # no key: no hand skill in this lineage
        for bad in ({"scope": "everything"}, {"invoke": {"on": ["always"]}}, {"model": {"width": 4096}},
                    {"model": {"cams": ["wrist_l"]}}, {"data": {"sources": {"dev": 1}}},
                    {"data": {"sources": {"teacher": 0}}}, {"extra": 1}, {"invoke": {"goal": "dance"}}):
            with self.assertRaises(ValueError, msg=bad):
                VK.check_config(bad, k)

    def test_config_sha_ignores_layout(self):
        a = json.dumps({"scope": "recovery", "max_s": 10})
        b = '{ "max_s": 10,\n "scope": "recovery" }'
        self.assertEqual(VK.config_sha(a), VK.config_sha(b))

    def test_instruction_keeps_the_verb(self):
        wo = "Pick up the white ball from the dish, then place the ball in the alumina boat"
        self.assertEqual(VK.instruction(wo, "work_order"), wo)
        self.assertTrue(VK.instruction(wo, "regrasp").startswith("Grasp"))


if __name__ == "__main__":
    unittest.main()
