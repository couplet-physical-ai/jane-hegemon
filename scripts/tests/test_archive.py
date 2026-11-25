"""scripts/archive.sh lanes (Nov 25: one pass over everything took ~5 h, so a running lineage's run dir reached S3 once
per pass): fast-lane selection and incremental uploads, the slow lane, the boundary scope, build-output exclusions, the
lag check's exit codes, the private bandwidth config and the index lock; whole files (hard-link staging, the same-pass
size check, parse-check). Offline: a fake `aws` (JH_AWS_BIN) that, like aws, takes sizes first and reads later."""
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

    # --- whole files (Nov 25: state.json rewritten by tmp + rename went up cut off through a symlink stage) ----------
    def l3(self, rel):
        return self.root / "runs/lineage-3" / rel

    def obj(self, key):
        return (self.s3 / "bucket" / key).read_bytes()

    def versions(self, key):
        d = self.s3 / "versions" / key
        return [p.read_bytes() for p in sorted(d.iterdir())] if d.exists() else []

    def put_version(self, key, data: bytes):
        t = self.s3 / "bucket" / key
        t.parent.mkdir(parents=True, exist_ok=True)
        t.write_bytes(data)
        v = self.s3 / "versions" / key
        v.mkdir(parents=True, exist_ok=True)
        (v / f"{len(list(v.iterdir())):06d}").write_bytes(data)

    def pass_line(self, prefix="runs/lineage-3"):
        ls = [l for l in (self.adir / "archive.log").read_text().splitlines() if f"] fast {prefix} <- " in l]
        return ls[-1]

    def hook_py(self, code):
        f = self.tmp / f"hook{len(list(self.tmp.glob('hook*.py')))}.py"
        f.write_text(code)
        return f"python3 {f}"

    def test_file_replaced_between_walk_and_upload_reaches_the_bucket_whole(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        p = self.l3("rounds/s/_lanes/state.json")
        w(p, json.dumps({"v": 1, "x": "a" * 50}))
        repl = self.hook_py(f"import json, os\np = {str(p)!r}\njson.dump({{'v': 2, 'x': 'b' * 300}}, open(p + '.tmp', 'w'))\n"
                            "os.replace(p + '.tmp', p)\n")
        env = dict(self.env, FAKE_AWS_HOOK=repl, FAKE_AWS_HOOK_ONCE="1")
        r = self.run_sh("sync", "--lane", "fast", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        key = "runs/lineage-3/rounds/s/_lanes/state.json"
        self.assertEqual(json.loads(self.obj(key))["v"], 1)                  # the old file, whole (hard link)
        self.assertTrue(all(json.loads(v) for v in self.versions(key)))
        self.assertRegex(self.pass_line(), r" reup=0 still=0 link=hard ")
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)   # the new one next pass
        self.assertEqual(json.loads(self.obj(key))["v"], 2)

    def test_symlink_stage_cut_off_is_uploaded_again_in_the_same_pass(self):
        # the old symlink stage (still the fallback across filesystems) reproduces the cut; the size rule heals it
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        p = self.l3("rounds/s/_lanes/state.json")
        w(p, json.dumps({"v": 1, "x": "a" * 50}))
        repl = self.hook_py(f"import json, os\np = {str(p)!r}\njson.dump({{'v': 2, 'x': 'b' * 300}}, open(p + '.tmp', 'w'))\n"
                            "os.replace(p + '.tmp', p)\n")
        env = dict(self.env, FAKE_AWS_HOOK=repl, FAKE_AWS_HOOK_ONCE="1", JH_ARCHIVE_STAGE_LINK="symlink")
        r = self.run_sh("sync", "--lane", "fast", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        key = "runs/lineage-3/rounds/s/_lanes/state.json"
        vs = self.versions(key)
        self.assertEqual(len(vs), 2)
        with self.assertRaises(ValueError):
            json.loads(vs[0])                                                 # first upload: new bytes, old size
        self.assertEqual(json.loads(self.obj(key))["v"], 2)                  # second upload, same pass: whole
        self.assertRegex(self.pass_line(), r" reup=1 still=0 ")
        self.assertIn("as symlinks, not hard links", (self.adir / "archive.log").read_text())

    def test_in_place_rewrite_during_upload_is_uploaded_again_in_the_same_pass(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        p = self.l3("rounds/s/summary.json")
        w(p, json.dumps({"v": 1, "x": "a" * 50}))
        inplace = self.hook_py(f"import json\njson.dump({{'v': 2, 'x': 'c' * 200}}, open({str(p)!r}, 'w'))\n")
        r = self.run_sh("sync", "--lane", "fast", env=dict(self.env, FAKE_AWS_HOOK=inplace, FAKE_AWS_HOOK_ONCE="1"))
        self.assertEqual(r.returncode, 0, r.stderr)
        key = "runs/lineage-3/rounds/s/summary.json"
        self.assertEqual(len(self.versions(key)), 2)
        with self.assertRaises(ValueError):
            json.loads(self.versions(key)[0])
        self.assertEqual(json.loads(self.obj(key))["v"], 2)
        self.assertRegex(self.pass_line(), r" reup=1 still=0 ")
        self.uploads()
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        self.assertNotIn(key, self.uploads())                                # the manifest holds what S3 holds

    def test_file_that_keeps_changing_is_counted_still_and_left_out_of_the_manifest(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        p = self.l3("rounds/s/summary.json")
        w(p, json.dumps({"n": 1, "x": "a" * 50}))
        grow = self.hook_py(f"import json\np = {str(p)!r}\nn = json.load(open(p))['n'] + 1\n"
                            "json.dump({'n': n, 'x': 'a' * (50 + 100 * n)}, open(p, 'w'))\n")
        r = self.run_sh("sync", "--lane", "fast", env=dict(self.env, FAKE_AWS_HOOK=grow))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(self.pass_line(), r" reup=1 still=1 ")
        key = "runs/lineage-3/rounds/s/summary.json"
        mf = (self.adir / "manifests/runs+lineage-3.tsv").read_text()
        self.assertNotIn("rounds/s/summary.json", mf)
        self.assertIn("rounds/r1.json", mf)
        self.uploads()
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)  # the next pass takes it
        self.assertIn(key, self.uploads())
        self.assertEqual(json.loads(self.obj(key))["n"], 3)

    def test_appended_jsonl_uploads_a_whole_beginning(self):
        p = self.l3("events.jsonl")
        w(p, '{"a": 1}\n{"a": 2}\n')
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        with open(p, "a") as f:
            f.write('{"a": 3}\n')
        app = self.hook_py(f"open({str(p)!r}, 'a').write('{{\"a\": 4}}\\n')\n")
        r = self.run_sh("sync", "--lane", "fast", env=dict(self.env, FAKE_AWS_HOOK=app, FAKE_AWS_HOOK_ONCE="1"))
        self.assertEqual(r.returncode, 0, r.stderr)
        got = self.obj("runs/lineage-3/events.jsonl").decode()
        self.assertEqual(got, '{"a": 1}\n{"a": 2}\n{"a": 3}\n')               # whole lines, a beginning of the file
        self.assertTrue(p.read_text().startswith(got))
        self.assertRegex(self.pass_line(), r" reup=0 still=0 ")

    def test_staging_cleanup_never_touches_source_data(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        src = [w(self.l3(f"rounds/c{i}.json"), json.dumps({"i": i})) for i in range(3)]
        leftover = self.adir / "staging/runs+lineage-3.d/rounds"               # a crashed pass's stage, hard links
        leftover.mkdir(parents=True, exist_ok=True)
        os.link(src[0], leftover / "c0.json")
        self.assertEqual(os.stat(src[0]).st_nlink, 2)
        r = self.run_sh("sync", "--lane", "fast")
        self.assertEqual(r.returncode, 0, r.stderr)
        for i, p in enumerate(src):
            self.assertEqual(os.stat(p).st_nlink, 1)
            self.assertEqual(json.loads(p.read_text()), {"i": i})
        self.assertEqual(self.l3("rounds/r1.json").read_text(), "r1")
        self.assertFalse((self.adir / "staging/runs+lineage-3.d").exists())
        self.assertFalse((self.adir / "staging/runs+lineage-3.re.d").exists())

    def test_parse_check(self):
        good, cut = b'{"a": 1, "b": [1, 2, 3]}', b'{"a": 1, "b": [1,'
        w(self.root / "runs/lineage-1/x.json", good.decode())
        w(self.root / "runs/lineage-1/y.json", good.decode())
        w(self.root / "runs/lineage-1/z.json", "not json")                    # the file itself is not json
        self.put_version("runs/lineage-1/x.json", cut)                         # a cut-off OLD version
        self.put_version("runs/lineage-1/x.json", good)
        self.put_version("runs/lineage-1/y.json", good)                        # one version only: not read
        self.put_version("runs/lineage-1/z.json", b"not json")
        self.put_version("runs/lineage-1/z.json", b"not json")
        deep = "runs/lineage-1/a/b/c/d/e/f[1]*.json"                            # a directory group, glob characters
        w(self.root / deep, good.decode())
        self.put_version(deep, cut)
        self.put_version(deep, good)
        r = self.run_sh("parse-check", "runs/lineage-1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("3 json with more than one version, read 3", r.stdout)
        self.assertIn("whole 2, cut off 0, live 0, not json locally either 1, unread 0 -> OK", r.stdout)
        self.put_version("runs/lineage-1/x.json", cut)                         # a cut-off CURRENT version
        now = dict(self.env, FAKE_AWS_LM=time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()))  # uploaded now
        r = self.run_sh("parse-check", "runs/lineage-1", env=now)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("cut off: runs/lineage-1/x.json", r.stdout)
        # on a running lineage, a file changed in the last 20 min is live, not a failure
        w(self.l3("rounds/live.json"), good.decode())
        self.put_version("runs/lineage-3/rounds/live.json", good)
        self.put_version("runs/lineage-3/rounds/live.json", cut)
        r = self.run_sh("parse-check", "runs/lineage-3")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("live (changed in the last 20 min): runs/lineage-3/rounds/live.json", r.stdout)
        # --fix: re-uploaded from the local file, checked again
        r = self.run_sh("parse-check", "runs/lineage-1", "--fix", env=now)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.obj("runs/lineage-1/x.json"), good)
        self.assertEqual(os.stat(self.root / "runs/lineage-1/x.json").st_nlink, 1)

    def test_lineage_end_sync_runs_parse_check_and_records_it(self):
        good = b'{"a": 1, "b": [1, 2, 3]}'
        same_size_cut = b'{"a": 1, "b": [1, 2, 3'.ljust(len(good), b" ")    # same size: a size compare cannot see it
        w(self.root / "runs/lineage-1/x.json", good.decode(), 600)
        self.put_version("runs/lineage-1/x.json", good)
        self.put_version("runs/lineage-1/x.json", same_size_cut)
        r = self.run_sh("sync", "--reason", "lineage-1-end")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.obj("runs/lineage-1/x.json"), good)
        row = self.state()["boundaries"]["lineage-1"][-1]
        self.assertEqual((row["parse_check"]["cut_off"], row["parse_check"]["parse_ok"]), (0, 1))
        log = (self.adir / "archive.log").read_text()
        self.assertIn("re-uploading 1 from local", log)
        self.assertIn("(with --fix)", log)

    # --- parse-check: only what changed since the last OK check; full at lineage end (overseer, Nov 25) -----------
    def pc_stamp(self, prefix="runs/lineage-1"):
        p = self.adir / "stamps" / (prefix.replace("/", "+") + ".parsecheck")
        return p.read_text() if p.exists() else None

    def pc_setup(self):
        good, cut = b'{"a": 1, "b": [1, 2, 3]}', b'{"a": 1, "b": [1,'
        for k in ("x", "y"):
            w(self.root / f"runs/lineage-1/{k}.json", good.decode())
            self.put_version(f"runs/lineage-1/{k}.json", cut)
            self.put_version(f"runs/lineage-1/{k}.json", good)
        return good, cut

    def test_parse_check_incremental_skips_unchanged_and_catches_changed(self):
        good, cut = self.pc_setup()
        old = dict(self.env, FAKE_AWS_LM="2026-11-25T14:00:00+00:00")
        r = self.run_sh("parse-check", "runs/lineage-1", env=old)               # no stamp: full
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("mode=full, skipped 0 unchanged; 2 json with more than one version, read 2", r.stdout)
        st = json.loads(self.pc_stamp())
        self.assertLess(abs(st["since"] - (time.time() - 900)), 60)           # listing start minus the margin
        self.calls()
        r = self.run_sh("parse-check", "runs/lineage-1", env=old)               # nothing uploaded since: all skipped
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"mode=incremental since {st['since_iso']}, skipped 2 unchanged; 0 json", r.stdout)
        self.assertEqual([c for c in self.calls() if c.startswith("s3 cp s3://")], [])   # nothing read
        # a cut CURRENT version uploaded after the stamp: read and failed exactly as a full run fails
        self.put_version("runs/lineage-1/x.json", cut)
        before = self.pc_stamp()
        now = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
        r = self.run_sh("parse-check", "runs/lineage-1", env=dict(self.env, FAKE_AWS_LM=now))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("mode=incremental since", r.stdout)
        self.assertIn("cut off: runs/lineage-1/x.json", r.stdout)
        self.assertEqual(self.pc_stamp(), before)                                # a failed run does not advance it
        r = self.run_sh("parse-check", "runs/lineage-1", env=old)               # still before the stamp: skipped
        self.assertEqual(r.returncode, 0, r.stdout)
        before = self.pc_stamp()
        r = self.run_sh("parse-check", "runs/lineage-1", "--full", env=old)     # --full ignores the stamp
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("mode=full, skipped 0 unchanged; 2 json with more than one version, read 2", r.stdout)
        self.assertIn("cut off: runs/lineage-1/x.json", r.stdout)
        self.assertEqual(self.pc_stamp(), before)
        # a missing or unreadable stamp is a full run
        (self.adir / "stamps/runs+lineage-1.parsecheck").write_text("garbage")
        r = self.run_sh("parse-check", "runs/lineage-1", env=old)
        self.assertIn("mode=full", r.stdout)
        self.assertIn("parsecheck unreadable; full run", (self.adir / "archive.log").read_text())
        (self.adir / "stamps/runs+lineage-1.parsecheck").unlink()
        r = self.run_sh("parse-check", "runs/lineage-1", env=old)
        self.assertIn("mode=full", r.stdout)

    def test_parse_plan_keeps_only_keys_uploaded_since_the_stamp(self):
        # mixed LastModified (the fake bucket gives one for all): the plan step alone
        src = SCRIPT.read_text()
        pyh = src.split("read -r -d '' PYH <<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        d = self.tmp / "plan"
        d.mkdir()
        rows = [("False", 5, "2026-11-25T14:00:00+00:00", "runs/lineage-1/old.json"),
                ("True", 9, "2026-11-25T15:00:00+00:00", "runs/lineage-1/old.json"),     # current before the stamp
                ("False", 5, "2026-11-25T15:00:00+00:00", "runs/lineage-1/new.json"),
                ("True", 9, "2026-11-25T16:30:00+00:00", "runs/lineage-1/new.json"),     # current after it
                ("True", 9, "2026-11-25T16:30:00+00:00", "runs/lineage-1/one.json")]     # one version: never read
        (d / "v.tsv").write_text("".join("\t".join(map(str, r)) + "\n" for r in rows))
        import calendar
        since = str(calendar.timegm(time.strptime("2026-11-25T16:00:00", "%Y-%m-%dT%H:%M:%S")))
        for s, want, skipped in ((since, ["runs/lineage-1/new.json"], "1"), ("", ["runs/lineage-1/new.json",
                                                                              "runs/lineage-1/old.json"], "0")):
            p = subprocess.run(["python3", "-c", pyh, "parseplan", str(d / "v.tsv"), str(d / "inc"), str(d / "keys")],
                               env=dict(os.environ, PC_PREFIX="runs/lineage-1", PC_SINCE=s), capture_output=True,
                               text=True, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.split()[3], skipped)
            self.assertEqual([json.loads(l)[0] for l in (d / "keys").read_text().splitlines()], want)

    def test_lineage_end_sync_parse_check_is_full(self):
        good, cut = self.pc_setup()
        same_size_cut = b'{"a": 1, "b": [1, 2, 3'.ljust(len(good), b" ")    # the boundary's s3 sync cannot see it
        w(self.root / "runs/lineage-1/y.json", good.decode(), 600)
        self.put_version("runs/lineage-1/y.json", same_size_cut)                 # cut current, uploaded "long ago"
        sd = self.adir / "stamps"
        sd.mkdir(parents=True, exist_ok=True)
        (sd / "runs+lineage-1.parsecheck").write_text(json.dumps({"since": int(time.time()) + 3600}) + "\n")
        r = self.run_sh("sync", "--reason", "lineage-1-end")
        self.assertEqual(r.returncode, 0, r.stderr)
        row = self.state()["boundaries"]["lineage-1"][-1]["parse_check"]
        self.assertEqual((row["mode"], row["skipped_unchanged"], row["multi_version_json"], row["cut_off"]), ("full", 0, 2, 0))
        self.assertEqual(self.obj("runs/lineage-1/y.json"), good)               # found despite the future stamp, fixed
        self.assertIn("re-uploading 1 from local", (self.adir / "archive.log").read_text())
        self.assertIn('"mode": "full"', self.pc_stamp())                         # OK after --fix: stamp written

    # --- staging: hard links only where a file can still be replaced (Hegemon, Nov 25: seedcheck keys on ctime) ----
    def test_ended_lineage_is_staged_by_symlink_and_keeps_its_ctime(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)   # lineage 1: first pass, full
        p = w(self.root / "runs/lineage-1/late/x.json", '{"late": 1}')
        t = time.time() + 120                                                     # back in the fast lane (ended again)
        os.utime(self.root / "runs/lineage-1/ended.json", (t, t))
        q = w(self.l3("rounds/new.json"), '{"n": 1}')
        before, qbefore = os.stat(p), os.stat(q)
        time.sleep(0.05)
        r = self.run_sh("sync", "--lane", "fast")
        self.assertEqual(r.returncode, 0, r.stderr)
        after = os.stat(p)
        self.assertEqual((after.st_ctime_ns, after.st_nlink, after.st_ino), (before.st_ctime_ns, 1, before.st_ino))
        self.assertEqual(self.obj("runs/lineage-1/late/x.json"), b'{"late": 1}')
        self.assertRegex(self.pass_line("runs/lineage-1"), r"mode=incremental .* uploaded=2 .* link=symlink ")   # x.json + ended.json
        self.assertRegex(self.pass_line(), r"mode=incremental .* link=hard ")
        self.assertNotEqual(os.stat(q).st_ctime_ns, qbefore.st_ctime_ns)          # the running lineage: hard link
        self.assertEqual(os.stat(q).st_nlink, 1)
        self.assertNotIn("as symlinks, not hard links", (self.adir / "archive.log").read_text())

    def test_running_lineage_and_live_state_use_hard_links(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        w(self.root / "fleet/new.json", "{}")
        w(self.l3("rounds/r5.json"), "{}")
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        self.assertRegex(self.pass_line("fleet"), r" link=hard ")
        self.assertRegex(self.pass_line(), r" link=hard ")

    def test_parse_check_fix_on_an_ended_lineage_keeps_ctime(self):
        good, cut = self.pc_setup()
        self.put_version("runs/lineage-1/x.json", cut)
        p = self.root / "runs/lineage-1/x.json"
        before = os.stat(p)
        time.sleep(0.05)
        r = self.run_sh("parse-check", "runs/lineage-1", "--fix")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.obj("runs/lineage-1/x.json"), good)
        self.assertEqual((os.stat(p).st_ctime_ns, os.stat(p).st_nlink), (before.st_ctime_ns, 1))


# The bucket's one rule, as the real CLI prints it (scratch/ops/s3versions/lifecycle-before.json). Overseer, Nov 25 2026
# 16:08Z: no expiry rule, ever (the noncurrent versions include the only copies of earlier attempts' logs). RUNS is
# the rule of ef92d07d that was ruled out: a configuration WITH it must fail.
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

    def test_the_one_rule_is_ok(self):
        r = self.check([GLACIER])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK (1 rule(s)", r.stdout)

    def test_the_ruled_out_runs_expiry_fails(self):
        r = self.check([RUNS, GLACIER])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("differs", r.stdout)
        self.assertIn("NoncurrentVersionExpiration on prefix 'runs/'", r.stdout)
        self.assertIn("in the bucket, not in ensure-bucket", r.stdout)

    def test_current_version_expiration_fails(self):
        r = self.check([dict(GLACIER, Expiration={"Days": 30})])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("Expiration of current versions", r.stdout)

    def test_delete_marker_and_any_noncurrent_expiration_fail(self):
        r = self.check([GLACIER, {"ID": "dm", "Filter": {"Prefix": "runs/"}, "Status": "Enabled",
                                  "Expiration": {"ExpiredObjectDeleteMarker": True}}])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("ExpiredObjectDeleteMarker", r.stdout)
        self.tearDown(); self.setUp()
        r = self.check([dict(GLACIER, NoncurrentVersionExpiration={"NoncurrentDays": 3650})])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("NoncurrentVersionExpiration on prefix ''", r.stdout)

    def test_no_configuration_differs(self):
        r = self.check(None)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("differs", r.stdout)

    def test_ensure_bucket_applies_exactly_the_one_rule(self):
        src = SCRIPT.read_text()
        body = src.split("lifecycle_json() {\n  cat <<'EOF'\n", 1)[1].split("\nEOF\n", 1)[0]
        self.assertEqual(json.loads(body)["Rules"], [GLACIER])
        self.assertEqual(json.loads(body)["Rules"],
                         json.load(open("/data/jane-hegemon/scratch/ops/s3versions/lifecycle-before.json"))["Rules"]
                         if os.path.exists("/data/jane-hegemon/scratch/ops/s3versions/lifecycle-before.json") else [GLACIER])
        self.assertNotIn("Expiration", body)
        self.assertIn('lifecycle_json > "$tmp/lc.json"', src.split("cmd_ensure_bucket() {", 1)[1])

if __name__ == "__main__":
    unittest.main()
