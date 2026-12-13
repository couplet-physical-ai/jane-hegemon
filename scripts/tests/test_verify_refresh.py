"""scripts/verify_refresh.py (jh-archive-gate; Hegemon Nov 28 23:00Z): the quick refresh of a verified-archive stamp.
Files changed since the stamp's verify_started: the allow-listed top-level driver files are listed (with s3_current),
never failed; any other changed file is re-verified against S3 (size + md5 / multipart ETag; sealed paths size only,
never opened); the result goes into the stamp as `refresh`, the rest of the stamp kept. Offline: a fake `aws`
(JH_AWS_BIN) serving head-object from a directory.

    timeout 300 python3 -m unittest scripts.tests.test_verify_refresh
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "scripts/verify_refresh.py"
FAKE = r'''#!/usr/bin/env python3
import hashlib, json, os, sys
a = [x for x in sys.argv[1:] if x != "--no-cli-pager"]
if a[:2] != ["s3api", "head-object"]:
    sys.exit(2)
p = os.path.join(os.environ["FAKE_S3"], a[a.index("--key") + 1])
if not os.path.isfile(p):
    print("An error occurred (404)", file=sys.stderr); sys.exit(254)
b = open(p, "rb").read()
print(json.dumps({"ContentLength": len(b), "ETag": '"' + hashlib.md5(b).hexdigest() + '"'}))
'''


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class Refresh(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-refresh-"))
        self.root, self.adir, self.s3 = self.tmp / "root", self.tmp / "archive", self.tmp / "s3"
        self.run_dir = self.root / "runs/lineage-11"
        self.put("ended.json", "{}", s3=True)
        self.put("rounds/r1/old.json", "old", s3=True)
        time.sleep(1.2)
        self.since = iso(time.time())
        time.sleep(1.2)
        (self.adir / "verified").mkdir(parents=True)
        self.stamp = {"lineage": 11, "ok": True, "ts": iso(time.time()), "verify_started": self.since, "files": 2}
        (self.adir / "verified/lineage-11.json").write_text(json.dumps(self.stamp))
        fake = self.tmp / "aws"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        self.env = dict(os.environ, JH_ROOT=str(self.root), JH_ARCHIVE_DIR=str(self.adir), JH_AWS_BIN=str(fake),
                        FAKE_S3=str(self.s3))

    def tearDown(self):
        subprocess.run(["chmod", "-R", "u+rwX", str(self.tmp)], timeout=60)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, rel: str, text: str, s3: bool | str = False):
        p = self.run_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        if s3:
            k = self.s3 / "runs/lineage-11" / rel
            k.parent.mkdir(parents=True, exist_ok=True)
            k.write_text(text if s3 is True else s3)

    def run_tool(self, *args):
        r = subprocess.run([sys.executable, str(TOOL), "--lineage", "11", *args], env=self.env, capture_output=True,
                           text=True, timeout=120)
        st = json.loads((self.adir / "verified/lineage-11.json").read_text())
        return r.returncode, st, r

    def test_allow_listed_driver_files_pass_and_others_are_reverified(self):
        self.put("driver.json", '{"boundary": 1}')                    # the driver's, not in S3 as it is now
        self.put("events.jsonl", "e\n", s3=True)
        self.put("rounds/r2/late.json", "late", s3=True)               # uploaded after the change: same bytes
        rc, st, r = self.run_tool()
        self.assertEqual(rc, 0, r.stdout + r.stderr)
        ref = st["refresh"]
        self.assertTrue(ref["ok"])
        self.assertEqual((ref["changed"], ref["rehashed"], ref["bad"]), (3, 1, []))
        self.assertEqual({a["path"]: a["s3_current"] for a in ref["allowlisted"]},
                         {"driver.json": False, "events.jsonl": True})
        self.assertEqual(ref["since"], self.since)
        self.assertEqual({k: st[k] for k in self.stamp}, self.stamp)    # the rest of the stamp kept

    def test_a_changed_file_not_in_s3_as_it_is_fails(self):
        self.put("rounds/r2/late.json", "late v22", s3="late v1")
        self.put("rounds/r3/new.json", "new")                          # not in S3 at all
        rc, st, _ = self.run_tool()
        self.assertEqual(rc, 1)
        ref = st["refresh"]
        self.assertFalse(ref["ok"])
        self.assertEqual(ref["bad_count"], 2)
        why = {b["path"]: b["why"] for b in ref["bad"]}
        self.assertIn("size", why["rounds/r2/late.json"])
        self.assertTrue(why["rounds/r3/new.json"].startswith("not in S3"))
        self.put("rounds/r2/late.json", "late v3", s3="late v4")       # same size, other bytes
        (self.run_dir / "rounds/r3/new.json").unlink()
        rc, st, _ = self.run_tool()
        self.assertEqual([(b["path"], b["why"]) for b in st["refresh"]["bad"]], [("rounds/r2/late.json", "md5 differs")])

    def test_a_sealed_path_is_size_only_and_never_opened(self):
        self.put("heldout/cell/s.json", "sealed!", s3=True)
        (self.run_dir / "heldout/cell/s.json").chmod(0)
        rc, st, r = self.run_tool()
        self.assertEqual(rc, 0, r.stdout + r.stderr)
        self.assertEqual(st["refresh"]["rehashed"], 1)

    def test_dry_run_and_no_stamp(self):
        self.put("rounds/r2/late.json", "late")
        r = subprocess.run([sys.executable, str(TOOL), "--lineage", "11", "--dry-run"], env=self.env,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("refresh", json.loads((self.adir / "verified/lineage-11.json").read_text()))
        (self.adir / "verified/lineage-11.json").unlink()
        r = subprocess.run([sys.executable, str(TOOL), "--lineage", "11"], env=self.env, capture_output=True,
                           text=True, timeout=120)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
