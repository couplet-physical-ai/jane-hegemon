"""scripts/archive.sh lanes (Nov 25: one pass over everything took ~5 h, so a running lineage's run dir reached S3 once
per pass): fast-lane selection and incremental uploads, the slow lane, the boundary scope, build-output exclusions, the
lag check's exit codes, the private bandwidth config and the index lock. Offline: a fake `aws` (JH_AWS_BIN)."""
import fcntl
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "archive.sh"
FAKE = HERE / "fixtures" / "archive" / "fake_aws.py"


def w(p: Path, text="x", age=None):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    if age is not None:
        t = time.time() - age
        os.utime(p, (t, t))
    return p


class ArchiveLanes(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-archive-test-"))
        r = self.root = self.tmp / "root"
        old = 3 * 3600
        w(r / "runs/lineage-3/ADOPTION-RULE.md", "rule", old)               # running
        w(r / "runs/lineage-3/rounds/r1.json", "r1", old)
        os.symlink("rounds/r1.json", r / "runs/lineage-3/day")
        w(r / "runs/lineage-2/ADOPTION-RULE.md", "rule", old)               # ended long ago, synced since
        w(r / "runs/lineage-2/ended.json", "{}", old)
        w(r / "runs/lineage-1/ended.json", "{}", 600)                       # ended 10 min ago, never fully synced
        w(r / "runs/lineage-1/events.jsonl", "e", 600)
        w(r / "fleet/state.json", "f", old)
        w(r / "libs/r1.py", "lib", old)                                      # slow lane
        w(r / "cache/blob", "c", old)                                        # slow lane (other/cache)
        w(r / "scratch/proj/data.csv", "data", old)
        w(r / "scratch/proj/target/CACHEDIR.TAG", "tag", old)                # cargo target dir
        w(r / "scratch/proj/target/debug/app", "bin", old)
        w(r / "scratch/web/node_modules/m/index.js", "js", old)
        w(r / "scratch/env/pyvenv.cfg", "venv", old)
        w(r / "scratch/env/lib/site.py", "py", old)
        w(r / "scratch/pkg/__pycache__/a.pyc", "pyc", old)
        w(r / "scratch/clone/.git/HEAD", "ref", old)                         # nested git checkout
        w(r / "scratch/clone/README", "readme", old)
        (self.tmp / "repo").mkdir()
        self.adir = self.tmp / "archive"
        self.s3 = self.tmp / "s3"
        # lineage-2 was completely synced after it ended
        self.adir.mkdir()
        st = {"prefixes": {"runs/lineage-2": {"last_sync": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                              "last_rc": 0}}, "boundaries": {}}
        (self.adir / "index-state.json").write_text(json.dumps(st))
        cfg = self.tmp / "awsconfig"
        cfg.write_text("[profile exowatt-sso]\nsso_session = exowatt-sso\ns3 =\n  max_bandwidth = 1MB/s\n"
                       "region = us-east-1\n[sso-session exowatt-sso]\nsso_region = us-east-2\n")
        self.env = dict(os.environ, JH_ROOT=str(r), JH_REPO=str(self.tmp / "repo"), JH_ARCHIVE_DIR=str(self.adir),
                        JH_AWS_BIN=str(FAKE), FAKE_S3=str(self.s3), JH_ARCHIVE_SCOPED="1", JH_AWS_CONFIG_SRC=str(cfg),
                        AWS_PROFILE="exowatt-sso")

    def tearDown(self):
        subprocess.run(["rm", "-rf", "--", str(self.tmp)], timeout=60)

    def run_sh(self, *args, env=None, timeout=120):
        return subprocess.run(["bash", str(SCRIPT), *args], env=env or self.env, capture_output=True, text=True,
                              timeout=timeout)

    def keys(self):
        b = self.s3 / "bucket"
        return {str(p.relative_to(b)) for p in b.rglob("*") if p.is_file()} if b.exists() else set()

    def uploads(self):
        f = self.s3 / "uploads.log"
        out = f.read_text().split() if f.exists() else []
        f.unlink(missing_ok=True)
        return {u.split("/", 3)[3] for u in out}

    def calls(self):
        f = self.s3 / "calls.log"
        out = f.read_text().splitlines() if f.exists() else []
        f.unlink(missing_ok=True)
        return out

    def state(self):
        return json.loads((self.adir / "index-state.json").read_text())

    # --- lane selection ---------------------------------------------------------------------------------------
    def test_fast_lane_selects_running_recently_ended_and_small_prefixes_only(self):
        r = self.run_sh("sync", "--lane", "fast", "--reason", "t")
        self.assertEqual(r.returncode, 0, r.stderr)
        up = self.uploads()
        self.assertIn("runs/lineage-3/rounds/r1.json", up)       # running lineage
        self.assertIn("runs/lineage-1/events.jsonl", up)         # ended since its last complete sync
        self.assertIn("fleet/state.json", up)                    # small prefix
        self.assertNotIn("runs/lineage-3/day", up)               # symlinks are recorded, not uploaded
        for slow in ("runs/lineage-2/ended.json", "libs/r1.py", "other/cache/blob", "other/scratch/proj/data.csv"):
            self.assertNotIn(slow, up)
        self.assertNotIn("vault-sealed", " ".join(self.calls()))
        st = self.state()["prefixes"]
        self.assertEqual(st["runs/lineage-3"]["lane"], "fast")
        self.assertIn("last_full", st["runs/lineage-1"])         # first pass of a prefix is a full compare

    def test_fast_lane_second_pass_uploads_only_changes_without_listing(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        self.uploads(); self.calls()
        w(self.root / "runs/lineage-3/rounds/r2.json", "r2")
        w(self.root / "runs/lineage-3/rounds/r1.json", "r1-longer")
        r = self.run_sh("sync", "--lane", "fast")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.uploads(), {"runs/lineage-3/rounds/r1.json", "runs/lineage-3/rounds/r2.json"})
        calls = self.calls()
        self.assertFalse([c for c in calls if c.startswith("s3 sync") and "lineage-3" in c], calls)
        self.assertTrue([c for c in calls if c.startswith("s3 cp") and "--recursive" in c and "lineage-3" in c])
        self.assertEqual((self.s3 / "bucket/runs/lineage-3/rounds/r1.json").read_text(), "r1-longer")
        # lineage 1 dropped out of the fast lane after its complete sync
        self.assertNotIn("lineage-1", " ".join(calls))

    def test_live_rewrite_during_upload_is_retried_not_failed(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        self.uploads()
        w(self.root / "runs/lineage-3/rounds/state.json", "s1")
        w(self.root / "runs/lineage-3/rounds/r2.json", "r2")
        env = dict(self.env, FAKE_AWS_FAIL_GLOB="rounds/state.json", FAKE_AWS_FAIL_REWRITE="1")
        r = self.run_sh("sync", "--lane", "fast", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)                        # soft: the file changed meanwhile
        self.assertEqual(self.uploads(), {"runs/lineage-3/rounds/r2.json"})
        r = self.run_sh("sync", "--lane", "fast")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.uploads(), {"runs/lineage-3/rounds/state.json"})   # retried, r2 not re-sent

    def test_hard_upload_failure_fails_the_pass_but_keeps_the_rest(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        self.uploads()
        w(self.root / "runs/lineage-3/rounds/a.json", "a")
        w(self.root / "runs/lineage-3/rounds/b.json", "b")
        r = self.run_sh("sync", "--lane", "fast", env=dict(self.env, FAKE_AWS_FAIL_GLOB="rounds/a.json"))
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.uploads(), {"runs/lineage-3/rounds/b.json"})
        self.assertEqual(self.state()["prefixes"]["runs/lineage-3"]["last_rc"], 1)
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        self.assertEqual(self.uploads(), {"runs/lineage-3/rounds/a.json"})

    def test_full_compare_every_period_and_with_flag(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        self.calls()
        self.assertEqual(self.run_sh("sync", "--lane", "fast", "--full").returncode, 0)
        self.assertTrue([c for c in self.calls() if c.startswith("s3 sync") and "lineage-3" in c])
        env = dict(self.env, JH_ARCHIVE_FULL_EVERY="0")
        self.assertEqual(self.run_sh("sync", "--lane", "fast", env=env).returncode, 0)
        self.assertTrue([c for c in self.calls() if c.startswith("s3 sync") and "lineage-3" in c])

    def test_slow_lane_skips_fast_prefixes(self):
        r = self.run_sh("sync", "--lane", "slow", "--reason", "t")
        self.assertEqual(r.returncode, 0, r.stderr)
        up = self.uploads()
        self.assertIn("libs/r1.py", up)
        self.assertIn("other/cache/blob", up)
        self.assertIn("runs/lineage-2/ended.json", up)
        for fast in ("runs/lineage-3/rounds/r1.json", "runs/lineage-1/events.jsonl", "fleet/state.json"):
            self.assertNotIn(fast, up)

    # --- boundary scope ---------------------------------------------------------------------------------------
    def test_boundary_syncs_lineage_and_fast_prefixes_completely_and_records_it(self):
        w(self.root / "runs/lineage-2/late.json", "late")
        r = self.run_sh("sync", "--reason", "lineage-2-end")          # as lineages.py starts it: implies --lineage
        self.assertEqual(r.returncode, 0, r.stderr)
        up = self.uploads()
        self.assertIn("runs/lineage-2/late.json", up)
        self.assertIn("runs/lineage-3/rounds/r1.json", up)
        self.assertIn("fleet/state.json", up)
        self.assertNotIn("libs/r1.py", up)
        self.assertNotIn("other/cache/blob", up)
        calls = self.calls()
        self.assertFalse([c for c in calls if "vault-sealed" in c], calls)
        self.assertTrue([c for c in calls if c.startswith("s3 sync") and "runs/lineage-3/" in c])   # full compare
        b = self.state()["boundaries"]["lineage-2"][-1]
        self.assertEqual(b["reason"], "lineage-2-end")
        self.assertIn("lineage-2", (self.adir / "INDEX.md").read_text())
        r = self.run_sh("sync", "--reason", "boundary-lineage-3", "--lineage", "lineage-3")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["boundaries"]["lineage-3"][-1]["reason"], "boundary-lineage-3")

    # --- exclusions -------------------------------------------------------------------------------------------
    def test_build_output_is_left_out_and_listed(self):
        self.assertEqual(self.run_sh("sync", "--lane", "slow").returncode, 0)
        keys = self.keys()
        self.assertIn("other/scratch/proj/data.csv", keys)
        for k in keys:
            self.assertNotRegex(k, r"other/scratch/(proj/target|web/node_modules|env|pkg/__pycache__|clone)/", k)
        listed = (self.adir / "excluded/other+scratch.build.txt").read_text().split()
        self.assertEqual(sorted(listed), ["clone/", "env/", "pkg/__pycache__/", "proj/target/", "web/node_modules/"])
        self.assertIn("meta/excluded/other+scratch.build.txt", keys)
        self.assertNotIn("meta/excluded/other+cache.build.txt", keys)        # nothing to list: no file

    def test_secret_name_hit_stays_out_of_the_fast_lane(self):
        w(self.root / "runs/lineage-3/api_key.txt", "nothing")
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        w(self.root / "runs/lineage-3/rounds/my-secret.json", "nothing")
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        keys = self.keys()
        self.assertNotIn("runs/lineage-3/api_key.txt", keys)
        self.assertNotIn("runs/lineage-3/rounds/my-secret.json", keys)

    # --- lag --------------------------------------------------------------------------------------------------
    def test_lag_exit_codes(self):
        r = self.run_sh("lag")
        self.assertEqual(r.returncode, 1)                               # never synced, files present
        self.assertTrue(r.stdout.startswith("archive lag: BEHIND runs/lineage-3 "), r.stdout)
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        r = self.run_sh("lag")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(r.stdout.splitlines()[0], "archive lag: OK")
        self.assertTrue(any(l.startswith("runs/lineage-3 last sync") for l in r.stdout.splitlines()))
        # the running lineage's last sync 2 h ago with a newer file -> BEHIND, exit 1
        st = self.state()
        two_h = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 7200))
        st["prefixes"]["runs/lineage-3"]["synced_through"] = two_h
        st["prefixes"]["fleet"]["synced_through"] = two_h
        (self.adir / "index-state.json").write_text(json.dumps(st))
        w(self.root / "runs/lineage-3/rounds/r9.json", "new")
        r = self.run_sh("lag")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stdout.splitlines()[0], r"^archive lag: BEHIND runs/lineage-3 1[12]\d$")
        # another prefix behind does not fail the check
        st["prefixes"]["runs/lineage-3"]["synced_through"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 5))
        (self.adir / "index-state.json").write_text(json.dumps(st))
        w(self.root / "fleet/new.json", "n")
        r = self.run_sh("lag")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("BEHIND", [l for l in r.stdout.splitlines() if l.startswith("fleet ")][0])

    # --- bandwidth config ------------------------------------------------------------------------------------
    def test_private_aws_config_caps_bandwidth_per_lane(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        self.assertEqual(self.run_sh("sync", "--lane", "slow", env=dict(self.env, JH_ARCHIVE_SLOW_BW="7MB/s")).returncode, 0)
        fast = (self.adir / "aws-config-fast").read_text()
        slow = (self.adir / "aws-config-slow").read_text()
        self.assertIn("max_bandwidth = 15MB/s", fast)
        self.assertNotIn("1MB/s", fast)
        self.assertIn("sso_session = exowatt-sso", fast)
        self.assertIn("[sso-session exowatt-sso]", fast)
        self.assertIn("max_bandwidth = 7MB/s", slow)

    # --- index lock -------------------------------------------------------------------------------------------
    def test_index_written_under_its_own_lock(self):
        self.adir.mkdir(exist_ok=True)
        lk = open(self.adir / "index.lock", "w")
        fcntl.flock(lk, fcntl.LOCK_EX)
        p = subprocess.Popen(["bash", str(SCRIPT), "sync", "--lane", "fast"], env=self.env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(4)
            self.assertNotIn("runs/lineage-3", self.state()["prefixes"])   # waiting on index.lock
            self.assertIsNone(p.poll())
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN); lk.close()
        self.assertEqual(p.wait(timeout=120), 0)
        self.assertIn("runs/lineage-3", self.state()["prefixes"])
        self.assertIn("runs/lineage-2", self.state()["prefixes"])             # the earlier entry is kept

    def test_compare_listing_proof(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        r = self.run_sh("compare", str(self.root / "runs/lineage-3"), "runs/lineage-3")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual((res["local_files"], res["s3_objects"], res["local_missing_in_s3"]), (2, 2, 0))
        time.sleep(1.1)
        w(self.root / "runs/lineage-3/rounds/r4.json", "r4")             # written after the last sync: live
        r = self.run_sh("compare", str(self.root / "runs/lineage-3"), "runs/lineage-3")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(json.loads(r.stdout)["written_since_last_sync"]["files"], 1)
        st = self.state()                                                   # pretend the last sync walk was later
        st["prefixes"]["runs/lineage-3"]["synced_through"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 5))
        (self.adir / "index-state.json").write_text(json.dumps(st))
        r = self.run_sh("compare", str(self.root / "runs/lineage-3"), "runs/lineage-3")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["gap_sample"], ["rounds/r4.json"])


# The overseer's ruling (Nov 25 2026), as the real CLI prints it (scratch/ops/s3versions/lifecycle-new.json + the
# default AWS adds): glacier-ir-after-30d + runs/ noncurrent versions expire after 14 days, newest 2 kept.
GLACIER = {"ID": "glacier-ir-after-30d", "Filter": {"Prefix": ""}, "Status": "Enabled",
           "Transitions": [{"Days": 30, "StorageClass": "GLACIER_IR"}],
           "NoncurrentVersionTransitions": [{"NoncurrentDays": 30, "StorageClass": "GLACIER_IR"}]}
RUNS = {"ID": "runs-noncurrent-expire-14d-keep-2", "Filter": {"Prefix": "runs/"}, "Status": "Enabled",
        "NoncurrentVersionExpiration": {"NoncurrentDays": 14, "NewerNoncurrentVersions": 2}}


class LifecycleCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-archive-lc-"))
        self.s3 = self.tmp / "s3"
        self.s3.mkdir()
        self.env = dict(os.environ, JH_ROOT=str(self.tmp / "root"), JH_REPO=str(self.tmp / "repo"),
                        JH_ARCHIVE_DIR=str(self.tmp / "archive"), JH_AWS_BIN=str(FAKE), FAKE_S3=str(self.s3),
                        AWS_PROFILE="exowatt-sso")

    def tearDown(self):
        subprocess.run(["rm", "-rf", "--", str(self.tmp)], timeout=60)

    def check(self, rules):
        if rules is not None:
            (self.s3 / "lifecycle.json").write_text(json.dumps(
                {"TransitionDefaultMinimumObjectSize": "all_storage_classes_128K", "Rules": rules}, indent=4))
        r = subprocess.run(["bash", str(SCRIPT), "lifecycle-check"], env=self.env, capture_output=True, text=True,
                           timeout=60)
        calls = (self.s3 / "calls.log").read_text().splitlines()
        self.assertEqual([c.split()[:2] for c in calls], [["s3api", "get-bucket-lifecycle-configuration"]])  # read-only
        return r

    def test_equal_is_ok_in_any_rule_order(self):
        r = self.check([RUNS, GLACIER])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK", r.stdout)

    def test_old_one_rule_configuration_differs(self):
        r = self.check([GLACIER])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("differs", r.stdout)
        self.assertIn("missing in the bucket", r.stdout)
        self.assertIn("runs-noncurrent-expire-14d-keep-2", r.stdout)

    def test_current_version_expiration_fails(self):
        r = self.check([GLACIER, dict(RUNS, Expiration={"Days": 30})])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("Expiration of current versions", r.stdout)

    def test_delete_marker_and_noncurrent_expiration_outside_runs_fail(self):
        r = self.check([GLACIER, RUNS, {"ID": "dm", "Filter": {"Prefix": "runs/"}, "Status": "Enabled",
                                        "Expiration": {"ExpiredObjectDeleteMarker": True}}])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("ExpiredObjectDeleteMarker", r.stdout)
        self.tearDown(); self.setUp()
        r = self.check([GLACIER, dict(RUNS, Filter={"Prefix": ""})])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("NoncurrentVersionExpiration on prefix ''", r.stdout)

    def test_no_configuration_differs(self):
        r = self.check(None)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("differs", r.stdout)

    def test_ensure_bucket_applies_exactly_the_ruled_configuration(self):
        src = SCRIPT.read_text()
        body = src.split("lifecycle_json() {\n  cat <<'EOF'\n", 1)[1].split("\nEOF\n", 1)[0]
        key = lambda r: json.dumps(r, sort_keys=True)
        self.assertEqual(sorted(json.loads(body)["Rules"], key=key), sorted([GLACIER, RUNS], key=key))
        self.assertIn('lifecycle_json > "$tmp/lc.json"', src.split("cmd_ensure_bucket() {", 1)[1])


if __name__ == "__main__":
    unittest.main()
