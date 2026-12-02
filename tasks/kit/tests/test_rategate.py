"""tasks/kit/gates/rategate.py: gate 1's bundle-only rate and the deep-contact audit flag."""
import json
import tempfile
import unittest
from pathlib import Path

from tasks.kit.gates import rategate as RG


class RateGateTest(unittest.TestCase):
    def _bundle(self, d: Path) -> Path:
        (d / "tasks" / "T9999").mkdir(parents=True)
        tj = d / "tasks" / "T9999" / "task.json"
        tj.write_text(json.dumps({"id": "T9999", "conditions": ["nominal"]}))
        return tj

    def test_bundle_copy_gets_the_rate(self):
        with tempfile.TemporaryDirectory() as d:
            tj = self._bundle(Path(d))
            self.assertEqual(RG.set_bundle_rate(Path(d), ["T9999"], 960), [str(tj)])
            self.assertEqual(json.loads(tj.read_text())["physics_hz"], 960)

    def test_lab_rate_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            tj = self._bundle(Path(d))
            self.assertEqual(RG.set_bundle_rate(Path(d), ["T9999"], 480), [])
            self.assertEqual(RG.set_bundle_rate(Path(d), ["T9999"], None), [])
            self.assertNotIn("physics_hz", json.loads(tj.read_text()))

    def test_refuses_a_rate_the_server_cannot_run(self):
        with tempfile.TemporaryDirectory() as d:
            self._bundle(Path(d))
            with self.assertRaises(ValueError):
                RG.set_bundle_rate(Path(d), ["T9999"], 1000)

    def test_content_key_per_rate(self):
        self.assertEqual(RG.content_key("c1234", 480), "c1234")
        self.assertEqual(RG.content_key("c1234", None), "c1234")
        self.assertEqual(RG.content_key("c1234", 960), "c1234h960")
        self.assertEqual(RG.content_key("c1234", 1920), "c1234h1920")

    def test_audit_export(self):
        self.assertEqual(RG.audit_export(True), "export LAB_DEEP_CONTACT_AUDIT=1; ")
        self.assertEqual(RG.audit_export(False), "")

    def test_audit_env_is_the_stage_module_s(self):
        from stage import deepcontact as DC
        self.assertEqual(RG.AUDIT_ENV, DC.ENV)


if __name__ == "__main__":
    unittest.main()
