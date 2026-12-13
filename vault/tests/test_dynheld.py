"""Unit tests for vault/dynheld.py pure sampler replay, dyn-recover, and read-only IAM policy check (Gate 6 Rev 3)."""
from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from vault import core, dynheld as dynv
from vault.store import BUCKET, PREFIX, Store
from vault.tests.fakes import FakeWorld


class TestDynSamplerReplay(unittest.TestCase):
    def test_pure_sampler_replay_256_nonces_zero_drift(self):
        """Gate 6 #1(a): 256 fixed toy nonces (no external exclusions) including duplicate-heavy draws -> 0/256 drift."""
        strata = ["mock/cond-a", "mock/cond-b", "mock/cond-c"]
        mismatches = 0
        witness_leaks = 0
        for i in range(256):
            nonce = hashlib.sha256(f"rev3-pure-replay-{i}".encode()).hexdigest()
            salt, cells, skipped = dynv.sample_dyn_cells("999", strata, 16, set(), set(), nonce)
            # With zero external exclusions, skipped_seeds MUST be empty (within-draw repeats are purely internal)
            if skipped:
                witness_leaks += 1
            r_salt, r_cells, r_skipped = dynv.sample_dyn_cells("999", strata, 16, set(skipped), set(skipped), nonce)
            if r_salt != salt or r_cells != cells or r_skipped != skipped:
                mismatches += 1
        self.assertEqual(witness_leaks, 0)
        self.assertEqual(mismatches, 0)

    def test_external_exclusion_replay_exact_witness_only(self):
        """Gate 6 #1(b): known external exclusions (layout + attempt) collide with early proposals;
        skipped_seeds records ONLY externally rejected candidates (zero selected seeds) and replay matches 100%."""
        strata = ["mock/cond-a", "mock/cond-b", "mock/cond-c"]
        # First draw with no exclusions to discover exact early proposals for a fixed nonce
        nonce = hashlib.sha256(b"rev3-ext-excl-fixture").hexdigest()
        _s0, base_cells, _sk0 = dynv.sample_dyn_cells("999", strata, 16, set(), set(), nonce)
        first_tok = sorted(base_cells)[0]
        hit_direct = base_cells[first_tok]["seeds"][0]
        hit_attempt_seed = base_cells[first_tok]["seeds"][1]

        # Block hit_direct directly in taken_initial AND block hit_attempt_seed via derived attempt seed (8*s + 2)
        taken_initial = {hit_direct}
        avoid_all = {hit_direct, hit_attempt_seed * 8 + 2}

        salt, cells, skipped = dynv.sample_dyn_cells("999", strata, 16, taken_initial, avoid_all, nonce)
        selected = {s for c in cells.values() for s in c["seeds"]}
        # Both externally blocked seeds MUST be absent from selected and present in skipped_seeds
        self.assertNotIn(hit_direct, selected)
        self.assertNotIn(hit_attempt_seed, selected)
        self.assertIn(hit_direct, skipped)
        self.assertIn(hit_attempt_seed, skipped)
        # No selected seed may ever appear in skipped_seeds
        self.assertEqual(set(skipped) & selected, set())
        # Replay with skipped_seeds ONLY reproduces salt and cells 100% bit-for-bit
        r_salt, r_cells, _ = dynv.sample_dyn_cells("999", strata, 16, set(skipped), set(skipped), nonce)
        self.assertEqual(r_salt, salt)
        self.assertEqual(r_cells, cells)

    def test_readonly_iam_policy_check_five_targets(self):
        """Fable #8: read-only IAM policy check covers all 5 new L14 Vault targets and fails on missing/denied."""
        allow_all = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Action": ["s3:GetObject", "s3:PutObject"],
                    "Resource": [
                        f"arn:aws:s3:::{BUCKET}/{PREFIX}/lineage-13/heldout.spend.json",
                        f"arn:aws:s3:::{BUCKET}/{PREFIX}/lineage-13/firsttime.spend.json",
                        f"arn:aws:s3:::{BUCKET}/{PREFIX}/lineage-14/dynamics-release.json",
                        f"arn:aws:s3:::{BUCKET}/{PREFIX}/lineage-14/dynamics-heldout.enc",
                    ],
                },
                {
                    "Effect": "Allow",
                    "Action": [
                        "secretsmanager:CreateSecret",
                        "secretsmanager:DescribeSecret",
                        "secretsmanager:GetSecretValue",
                    ],
                    "Resource": "arn:aws:secretsmanager:us-east-1:000000000000:secret:jane-hegemon/vault/lineage-14-dyn-*",
                },
            ],
        }
        res = dynv.check_iam_policy_document_readonly(allow_all, "13", "14")
        self.assertTrue(res["all_allowed"])
        self.assertEqual(res["targets_checked"], 5)

        # Explicit deny on dynamics-release.json -> fails closed
        deny_one = {
            "Version": "2012-10-17",
            "Statement": allow_all["Statement"] + [{
                "Effect": "Deny",
                "Action": "s3:PutObject",
                "Resource": f"arn:aws:s3:::{BUCKET}/{PREFIX}/lineage-14/dynamics-release.json",
            }],
        }
        res_bad = dynv.check_iam_policy_document_readonly(deny_one, "13", "14")
        self.assertFalse(res_bad["all_allowed"])


class TestDynRecover(unittest.TestCase):
    def test_dyn_recover_after_crash_before_local_write(self):
        """Fable #7: recover_local_digest restores local digest/tokens from already-sealed blob with zero resampling."""
        with tempfile.TemporaryDirectory(prefix="dyn-recover-") as td:
            tmp = Path(td)
            world = FakeWorld()
            store = Store(runner=world)
            digests = core.Digests(tmp / "digests")
            scenarios = ["T1350/nominal/reg", "T1350/v:lat0/reg", "T1350/v:lat20/reg"]
            drawn = dynv.draw("14", scenarios, 16, store=store, digests=digests, avoid={960000})
            dp = dynv.digest_path(digests, "14")
            tp = dynv.tokens_path(digests, "14")
            orig_digest = dp.read_text()
            orig_tokens_bytes = tp.read_bytes()

            # Simulate crash right before writing local digest/tokens by removing both local files
            dp.unlink()
            tp.unlink()
            # Calling draw() again MUST refuse ("already exists" / burned)
            with self.assertRaises(core.Refused):
                dynv.draw("14", scenarios, 16, store=store, digests=digests, avoid={960000})

            # Calling recover_local_digest restores BOTH files without resampling or mutating S3/ledger
            rec = dynv.recover_local_digest("14", store=store, digests=digests)
            self.assertTrue(rec["recovered"])
            self.assertEqual(rec["draw_seed_sha256"], drawn["draw_seed_sha256"])
            self.assertEqual(tp.read_bytes(), orig_tokens_bytes)
            # Recovered digest verifies cleanly against S3 blob + KMS
            ver = dynv.verify("14", store=store, digests=digests)
            self.assertEqual(ver["cells"], 48)
            self.assertTrue(len(orig_digest) > 0)


if __name__ == "__main__":
    unittest.main()
