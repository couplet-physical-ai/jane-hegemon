"""scripts/quota_sweep.py is read-only by construction (D102): no mutating AWS verb, no boto3, no fleet mutation path."""
from __future__ import annotations

import ast
import importlib.util
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "quota_sweep.py"
spec = importlib.util.spec_from_file_location("quota_sweep", SRC)
Q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(Q)


class ReadOnly(unittest.TestCase):
    def test_every_aws_verb_in_the_source_is_a_read(self):
        tree = ast.parse(SRC.read_text())
        verbs = [n.args[1].value for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and getattr(n.func, "id", None) == "call" and len(n.args) > 1 and isinstance(n.args[1], ast.Constant)]
        self.assertGreaterEqual(len(verbs), 7)
        for v in verbs:
            self.assertTrue(v.startswith(("describe-", "get-", "list-")), v)

    def test_no_mutating_imports_or_words(self):
        tree = ast.parse(SRC.read_text())
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        for bad in ("boto3", "botocore", "fleet", "fleet.ops", "fleet.aws"):
            self.assertNotIn(bad, mods)
        src = SRC.read_text().replace('"request-service-quota-increase"', "")
        for word in ("request-service-quota-increase", "run-instances", "terminate-instances", "stop-instances",
                     "create-", "put-", "delete-", "modify-", "copy-image", "create-case"):
            self.assertNotIn(word, src)

    def test_call_refuses_mutating_verbs_before_running(self):
        for svc, verb in (("service-quotas", "request-service-quota-increase"), ("ec2", "run-instances"),
                          ("ec2", "terminate-instances"), ("support", "create-case")):
            with self.subTest(verb=verb), self.assertRaises(Q.Refused):
                Q.call(svc, verb, [], "us-east-1")

    def test_family_and_fit(self):
        self.assertEqual([Q.family_of(t) for t in ("g7.8xlarge", "vt1.3xlarge", "p5.4xlarge", "dl1.24xlarge",
                                                   "f2.6xlarge", "x2iedn.xlarge", "c7i.8xlarge")],
                         ["G", "G", "P", "DL", "F", "X", None])
        self.assertEqual(Q.fits(8), ["2xlarge"])
        self.assertEqual(Q.fits(24), ["4xlarge", "2xlarge"])


if __name__ == "__main__":
    unittest.main()
