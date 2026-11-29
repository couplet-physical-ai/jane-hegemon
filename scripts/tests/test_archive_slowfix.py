"""scripts/archive.sh slow lane fitted to the data (jh-archive-slowfix, Nov 29 2026): Nov 27-28 the slow lane's
other/scratch sync was killed by its fixed 3 h limit four times (a full `aws s3 sync` with 1,441 --exclude globs) and
its secret scan was refused twice (find exit 1 on one mode-000 dir, through pipefail). Covered here: big slow sources
go by manifest (a staged full compare without globs, then incremental), an unreadable dir no longer blocks the scan,
a time-boxed scan syncs what it scanned and leaves the rest pending (resumed next pass), per-source limits from the
data, and `health` naming a failed source. Offline: the fake aws of test_archive.py and a fake rg."""
import json
import os
import stat
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_archive as TA  # noqa: E402

w = TA.w


class SlowFix(unittest.TestCase):
    setUp = TA.ArchiveLanes.setUp
    tearDown = TA.ArchiveLanes.tearDown
    run_sh = TA.ArchiveLanes.run_sh
    uploads = TA.ArchiveLanes.uploads
    calls = TA.ArchiveLanes.calls
    state = TA.ArchiveLanes.state

    def log(self):
        p = self.adir / "archive.log"
        return p.read_text() if p.exists() else ""

    def slow(self, env=None, **kw):
        e = dict(self.env, **(env or {}))
        e.setdefault("JH_ARCHIVE_SLOW_INCR_FILES", "0")     # every slow source by manifest (the fixture is tiny)
        return self.run_sh("sync", "--lane", "slow", "--reason", "t", env=e, **kw)

    def test_big_slow_source_full_compare_is_staged_then_incremental(self):
        w(self.root / "scratch/proj/api_key.txt", "secret", 3 * 3600)        # a name hit: never uploaded
        r = self.slow()
        self.assertEqual(r.returncode, 0, r.stderr)
        up = self.uploads()
        self.assertIn("other/scratch/proj/data.csv", up)
        self.assertIn("libs/r1.py", up)
        self.assertNotIn("other/scratch/proj/api_key.txt", up)
        self.assertNotIn("other/scratch/proj/target/debug/app", up)           # build output stays out
        calls = self.calls()
        sync = [c for c in calls if c.startswith("s3 sync") and "other/scratch" in c]
        self.assertTrue(sync, calls)
        self.assertTrue(all("--exclude" not in c and "/staging/" in c for c in sync), sync)   # staged, no globs
        st = self.state()["prefixes"]["other/scratch"]
        self.assertEqual((st["lane"], st["mode"], st["last_rc"]), ("slow", "full", 0))
        self.assertIn("last_full", st)
        self.assertTrue((self.adir / "manifests/slow/other+scratch.tsv").exists())
        # second pass: only the change, by `s3 cp` of the stage, no listing
        w(self.root / "scratch/proj/new.csv", "new")
        r = self.slow()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual({u for u in self.uploads() if u.startswith("other/scratch/")}, {"other/scratch/proj/new.csv"})
        calls = self.calls()
        self.assertFalse([c for c in calls if c.startswith("s3 sync") and "other/scratch" in c], calls)
        self.assertEqual(self.state()["prefixes"]["other/scratch"]["mode"], "incremental")
        # the full-compare interval: SLOW_FULL_EVERY=0 forces it again
        r = self.slow(env={"JH_ARCHIVE_SLOW_FULL_EVERY": "0", "JH_ARCHIVE_SLOW_FULL_SHARE": "0"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue([c for c in self.calls() if c.startswith("s3 sync") and "other/scratch" in c])

    def test_small_slow_sources_keep_the_plain_sync(self):
        r = self.run_sh("sync", "--lane", "slow", "--reason", "t",          # below the threshold: the plain sync
                        env=dict(self.env, JH_ARCHIVE_SLOW_INCR_FILES="20000"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["prefixes"]["other/scratch"]["mode"], "full")
        self.assertFalse((self.adir / "manifests/slow/other+scratch.tsv").exists())
        self.assertIn("limit=10800s", self.log())                           # floor = the old fixed value

    @unittest.skipIf(os.geteuid() == 0, "root reads mode-000 dirs")
    def test_unreadable_dir_does_not_block_the_scan_and_is_named(self):
        d = self.root / "scratch/locked/sub"
        w(d / "x.txt", "x", 3 * 3600)
        os.chmod(d, 0)
        try:
            for env in ({}, {"JH_ARCHIVE_SLOW_INCR_FILES": "999999"}):     # manifest path and plain sync
                r = self.slow(env=env)
                self.assertNotIn("content scan incomplete", self.log())
                self.assertIn("other/scratch/proj/data.csv", self.uploads() | set(TA.ArchiveLanes.keys(self)))
                st = self.state()["prefixes"]["other/scratch"]
                self.assertEqual(st.get("unreadable"), 1, st)
                self.assertIn("locked/sub", (self.adir / "excluded/other+scratch.unreadable").read_text())
                self.assertIn("1 path(s) unreadable", self.log())
        finally:
            os.chmod(d, stat.S_IRWXU)

    def fake_rg(self):
        p = self.tmp / "rg"
        p.write_text("#!/bin/bash\nfor a in \"$@\"; do case $a in *slow.txt) sleep 30;; esac; done\nexec /usr/bin/rg \"$@\"\n")
        p.chmod(0o755)
        return str(p)

    def test_scan_time_box_syncs_the_scanned_rest_and_resumes_the_remainder(self):
        w(self.root / "scratch/proj/slow.txt", "s", 3 * 3600)
        env = {"JH_ARCHIVE_RG": self.fake_rg(), "JH_ARCHIVE_SCAN_CHUNK": "1", "JH_ARCHIVE_SCAN_CHUNK_TIMEOUT": "2"}
        for path_env in ({}, {"JH_ARCHIVE_SLOW_INCR_FILES": "999999"}):
            with self.subTest(path=path_env):
                (self.adir / "stamps/other+scratch.scanned").unlink(missing_ok=True)
                (self.adir / "manifests/slow/other+scratch.tsv").unlink(missing_ok=True)
                subprocess.run(["rm", "-rf", "--", str(self.s3 / "bucket/other/scratch")], timeout=30)
                r = self.slow(env=dict(env, **path_env), timeout=300)
                self.assertNotEqual(r.returncode, 0)                          # the remainder is a failure ...
                up = self.uploads()
                self.assertIn("other/scratch/proj/data.csv", up)              # ... but the scanned rest is synced
                self.assertNotIn("other/scratch/proj/slow.txt", up)
                st = self.state()["prefixes"]["other/scratch"]
                self.assertEqual(st["scan_pending"], 1, st)
                self.assertIn("proj/slow.txt", (self.adir / "excluded/other+scratch.pending").read_text())
                self.assertIn("content scan incomplete: 1 of", self.log())
                h = subprocess.run(["bash", str(TA.SCRIPT), "health"], env=dict(self.env, JH_SYSTEMCTL="true",
                                   JH_JOURNALCTL="true"), capture_output=True, text=True, timeout=120)
                self.assertIn("archive source other/scratch: content scan incomplete", h.stdout)
                # next pass (rg fast again): the remainder is scanned first and uploaded; nothing pending
                r = self.slow(env=path_env, timeout=300)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("other/scratch/proj/slow.txt", self.uploads())
                self.assertFalse((self.adir / "excluded/other+scratch.pending").exists())
                self.assertEqual(self.state()["prefixes"]["other/scratch"]["scan_pending"], 0)

    def test_limits_fit_the_data(self):
        w(self.root / "scratch/proj/big.bin", "b" * 4000, 60)
        env = {"JH_ARCHIVE_RATE_UP_BPS": "1", "JH_ARCHIVE_SYNC_TIMEOUT": "60"}
        r = self.slow(env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        # staged full compare, nothing in S3 yet: predicted upload >= 4,000 bytes at 1 B/s -> 3 x, 5-min steps
        lim = self.state()["prefixes"]["other/scratch"]["limit_s"]
        self.assertGreaterEqual(lim, 3 * 4000)
        self.assertEqual(lim % 300, 0)
        self.assertIn(f"limit {lim}s", self.log())
        # floor: the old value when the prediction is small
        r = self.slow(env={"JH_ARCHIVE_SYNC_TIMEOUT": "7777"})
        self.assertEqual(self.state()["prefixes"]["other/scratch"]["limit_s"], 7777)


    # --- content changes with size and mtime kept (lineage-8's seed library, verify-all Nov 29) -------------------
    def rewrite_keep_mtime(self, rel, text):
        f = self.root / rel
        st = f.stat()
        self.assertEqual(len(text), st.st_size)
        time.sleep(0.05)                       # a later ctime on coarse clocks
        f.write_text(text)                     # in place (same inode), like `cp -p` over an existing file
        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual((f.stat().st_size, f.stat().st_mtime_ns), (st.st_size, st.st_mtime_ns))

    def test_same_size_and_mtime_new_content_reuploads_incremental(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        self.uploads()
        self.rewrite_keep_mtime("runs/lineage-3/rounds/r1.json", "R1")
        r = self.run_sh("sync", "--lane", "fast")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.uploads(), {"runs/lineage-3/rounds/r1.json"})
        self.assertEqual((self.s3 / "bucket/runs/lineage-3/rounds/r1.json").read_text(), "R1")
        # replaced by a new file (rename over it) with the old mtime: also caught
        f = self.root / "fleet/state.json"
        st = f.stat(); time.sleep(0.05)
        tmpf = f.with_name("state.json.new"); tmpf.write_text("F"); os.utime(tmpf, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.replace(tmpf, f)
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        self.assertEqual(self.uploads(), {"fleet/state.json"})

    def test_hard_link_staging_does_not_reupload_every_pass(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        w(self.root / "runs/lineage-3/rounds/r2.json", "r2")                 # staged by hard link (running lineage)
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        self.uploads()
        for _ in range(2):
            r = self.run_sh("sync", "--lane", "fast")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.uploads(), set())

    def test_old_manifests_without_ctime_do_not_reupload(self):
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        self.uploads()
        mf = self.adir / "manifests/runs+lineage-3.tsv"
        lines = [l.rsplit("\t", 1)[0] for l in mf.read_text().splitlines()]      # the pre-Nov 29 format
        mf.write_text("\n".join(lines) + "\n")
        r = self.run_sh("sync", "--lane", "fast")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.uploads(), set())
        self.assertTrue(all(l.count("\t") == 3 for l in mf.read_text().splitlines()))   # filled in

    def test_same_size_and_mtime_new_content_reuploads_on_a_full_compare(self):
        for lane, rel, key, env in (("slow", "scratch/proj/data.csv", "other/scratch/proj/data.csv", {}),
                                    ("fast", "runs/lineage-3/rounds/r1.json", "runs/lineage-3/rounds/r1.json", {})):
            with self.subTest(lane=lane):
                run = (lambda **kw: self.slow(**kw)) if lane == "slow" else \
                      (lambda env=None: self.run_sh("sync", "--lane", "fast", env=dict(self.env, **(env or {}))))
                self.assertEqual(run().returncode, 0)
                self.assertEqual(run().returncode, 0)                        # manifest with ctime
                self.uploads(); self.calls()
                text = (self.root / rel).read_text()
                self.rewrite_keep_mtime(rel, text.upper() if text.upper() != text else text.lower())
                full = {"JH_ARCHIVE_SLOW_FULL_EVERY": "0", "JH_ARCHIVE_SLOW_FULL_SHARE": "0", "JH_ARCHIVE_FULL_EVERY": "0"}
                r = run(env=full)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue([c for c in self.calls() if c.startswith("s3 sync")])     # it was a full compare
                self.assertIn(key, self.uploads())
                self.assertEqual((self.s3 / "bucket" / key).read_text(), (self.root / rel).read_text())
                self.assertIn("changed with size and mtime kept", self.log())


    def test_slow_lane_keeps_its_own_manifest_seeded_from_the_fast_lane(self):
        # lineage-1 ended 10 min ago: the fast lane takes it (full), then it leaves the fast set
        self.assertEqual(self.run_sh("sync", "--lane", "fast").returncode, 0)
        fastmf = self.adir / "manifests/runs+lineage-1.tsv"
        before = fastmf.read_text()
        self.uploads()
        w(self.root / "runs/lineage-1/late.json", "late")
        r = self.slow()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("runs/lineage-1: manifest seeded from the fast lane's", self.log())
        self.assertEqual({u for u in self.uploads() if u.startswith("runs/lineage-1/")}, {"runs/lineage-1/late.json"})
        self.assertEqual(fastmf.read_text(), before)                       # the fast lane's manifest untouched
        self.assertIn("late.json", (self.adir / "manifests/slow/runs+lineage-1.tsv").read_text())


class HealthNamesSource(unittest.TestCase):
    def test_failed_source_is_named_until_a_good_sync(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="jh-archive-slowfix-h-"))
        try:
            root, adir = tmp / "root", tmp / "archive"
            (root / "runs").mkdir(parents=True); (root / "scratch").mkdir(); adir.mkdir()
            now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            st = {"prefixes": {
                "other/scratch": {"source": str(root / "scratch"), "last_rc": 124, "limit_s": 10800, "lane": "slow",
                                  "last_attempt": now, "last_sync": "2026-11-25T18:57:17Z"},
                "other/gone": {"source": str(root / "gone"), "last_rc": 124},           # source removed: skipped
                "libs": {"source": str(root / "scratch"), "last_rc": 0, "unreadable": 2}}, "boundaries": {}}
            (adir / "index-state.json").write_text(json.dumps(st))
            env = dict(os.environ, JH_ROOT=str(root), JH_REPO=str(tmp), JH_ARCHIVE_DIR=str(adir), JH_ARCHIVE_SCOPED="1",
                       JH_SYSTEMCTL="true", JH_JOURNALCTL="true", JH_AWS_BIN="false")
            env.pop("JH_ARCHIVE_IN_HEALTH", None)
            h = subprocess.run(["bash", str(TA.SCRIPT), "health"], env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(h.returncode, 1, h.stdout + h.stderr)
            self.assertIn("ALERT: archive source other/scratch", h.stdout)
            self.assertIn("killed by its time limit (limit 10800 s", h.stdout)
            self.assertIn("2025" if False else "last good sync 2026-11-25T18:57:17Z", h.stdout)
            self.assertNotIn("other/gone", h.stdout)
            self.assertIn("WARN: archive source libs: 2 path(s) unreadable", h.stdout)
            st["prefixes"]["other/scratch"]["last_rc"] = 0
            (adir / "index-state.json").write_text(json.dumps(st))
            h = subprocess.run(["bash", str(TA.SCRIPT), "health"], env=env, capture_output=True, text=True, timeout=120)
            self.assertNotIn("other/scratch", h.stdout)
        finally:
            subprocess.run(["rm", "-rf", "--", str(tmp)], timeout=60)


if __name__ == "__main__":
    unittest.main()
