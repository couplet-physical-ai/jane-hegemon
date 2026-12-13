"""scripts/archive.sh health (jh-archive-gate; overseer, Nov 28 22:25Z: "make a killed or missing sync raise an ALERT"):
exit 0 and `archive health: OK` when healthy; one `ALERT: ...` line per problem and exit 1 for a failed archive unit,
a boundary sync that died (start without done; the journal's timeout named), a collected unit's journal timeout, lag
failing, an ended lineage (>= 11) without a fresh ok stamp 2 h after its end; WARN past 80 % of a unit's limit;
health.json written; a waiver note; the re-entry guard. Offline: fake systemctl / journalctl / aws, temp dirs.

    timeout 300 python3 -m unittest scripts.tests.test_archive_health
"""
from __future__ import annotations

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
FIX = HERE / "fixtures" / "archive"


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def w(p: Path, text="x", age=None) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    if age is not None:
        t = time.time() - age
        os.utime(p, (t, t))
    return p


class Health(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-health-test-"))
        r = self.root = self.tmp / "root"
        old = 6 * 3600
        w(r / "runs/lineage-12/ADOPTION-RULE.md", "rule", old)            # running
        w(r / "runs/lineage-12/rounds/r1.json", "r1", old)
        w(r / "runs/lineage-11/ADOPTION-RULE.md", "rule", old)            # ended 3 h ago
        self.ended = w(r / "runs/lineage-11/ended.json", "{}", 3 * 3600)
        w(r / "runs/lineage-10/ended.json", "{}", old)                     # before the stamp rule
        self.adir = self.tmp / "archive"
        (self.adir / "verified").mkdir(parents=True)
        now = iso(time.time() + 5)
        st = {"prefixes": {p: {"last_sync": now, "synced_through": now, "last_full": now, "last_rc": 0}
                           for p in ("runs/lineage-12", "runs/lineage-11", "runs/lineage-10")}, "boundaries": {}}
        (self.adir / "index-state.json").write_text(json.dumps(st))
        self.sd = self.tmp / "sd.json"
        self.sd.write_text(json.dumps({"units": {}}))
        self.journal = self.tmp / "journal.txt"
        self.env = dict(os.environ, JH_ROOT=str(r), JH_REPO=str(self.tmp / "repo"), JH_ARCHIVE_DIR=str(self.adir),
                        JH_AWS_BIN=str(FIX / "fake_aws.py"), FAKE_S3=str(self.tmp / "s3"), JH_ARCHIVE_SCOPED="1",
                        AWS_PROFILE="example-sso", JH_SYSTEMCTL=str(FIX / "fake_systemctl.py"),
                        JH_JOURNALCTL=str(FIX / "fake_journalctl.py"), FAKE_SD=str(self.sd),
                        FAKE_JOURNAL=str(self.journal))
        self.env.pop("JH_ARCHIVE_IN_HEALTH", None)
        self.ok_stamp()

    def tearDown(self):
        subprocess.run(["rm", "-rf", "--", str(self.tmp)], timeout=60)

    def ok_stamp(self, **kw):
        st = {"lineage": "lineage-11", "ok": True, "ts": iso(time.time() - 600), "not_ok_because": [], **kw}
        (self.adir / "verified/lineage-11.json").write_text(json.dumps(st))

    def log(self, text: str):
        (self.adir / "archive.log").write_text(text)

    def units(self, **units):
        self.sd.write_text(json.dumps({"units": units}))

    def health(self, env=None):
        r = subprocess.run(["bash", str(SCRIPT), "health"], env=env or self.env, capture_output=True, text=True,
                           timeout=120)
        return r.returncode, r.stdout.splitlines(), r.stderr

    def alerts(self, lines):
        return [l for l in lines if l.startswith("ALERT: ")]

    # ---- tests
    def test_healthy(self):
        t = time.time() - 3600
        self.log(f"[{iso(t)}] sync start lane=boundary reason=boundary-lineage-12 lineage=lineage-12\n"
                 f"[{iso(t + 60)}] sync done lane=boundary reason=boundary-lineage-12 failures=0 secs=60\n"
                 f"[{iso(t + 120)}] sync start lane=fast reason=timer-fast\n"
                 f"[{iso(t + 180)}] sync done lane=fast reason=timer-fast failures=0 secs=60\n")
        rc, out, err = self.health()
        self.assertEqual(rc, 0, out + [err])
        self.assertEqual(out[-1], "archive health: OK")
        h = json.loads((self.adir / "health.json").read_text())
        self.assertEqual((h["alerts"], h["warns"], h["rc"]), ([], [], 0))

    def test_failed_unit(self):
        self.units(**{"jh-archive-boundary@lineage-8.service": {"state": "failed", "props": {
            "Result": "exit-code", "ExecMainStatus": "1", "InactiveEnterTimestamp": "Tue 2026-11-24 06:55:44 UTC"}}})
        rc, out, _ = self.health()
        self.assertEqual(rc, 1)
        a = self.alerts(out)
        self.assertEqual(len(a), 1, out)
        self.assertTrue(a[0].startswith("ALERT: jh-archive-boundary@lineage-8.service failed: Result=exit-code "
                                        "(exited non-zero), status 1, at Tue 2026-11-24 06:55:44 UTC"), a[0])
        self.assertEqual(out[-1], "archive health: 1 alert(s), 0 warning(s)")
        self.assertEqual(json.loads((self.adir / "health.json").read_text())["alerts"][0], a[0][len("ALERT: "):])

    def test_boundary_sync_that_died_then_superseded(self):
        t = time.time() - 6 * 3600
        died = (f"[{iso(t)}] sync start lane=boundary reason=boundary-lineage-12 lineage=lineage-12\n"
                f"[{iso(t + 3600)}] sync start lane=fast reason=timer-fast\n"
                f"[{iso(t + 3660)}] sync done lane=fast reason=timer-fast failures=0 secs=60\n")
        self.log(died)
        jt = time.strftime("%Y-%m-%dT%H:%M:%S+0000", time.gmtime(t + 3000))
        self.journal.write_text(f"{jt} devbox systemd[1026]: jh-archive-boundary@lineage-12.service: start "
                                f"operation timed out. Terminating.\n")
        rc, out, _ = self.health()
        a = self.alerts(out)
        self.assertEqual(rc, 1)
        self.assertEqual(len(a), 1, out)
        self.assertIn(f"boundary sync of lineage-12 (reason=boundary-lineage-12) started {iso(t)} never finished: "
                      f"killed by its time limit (jh-archive-boundary@lineage-12.service, journal", a[0])
        self.log(died + f"[{iso(t + 4000)}] sync start lane=boundary reason=lineage-12-end lineage=lineage-12\n"
                        f"[{iso(t + 5000)}] sync done lane=boundary reason=lineage-12-end failures=0 secs=1000\n")
        rc, out, _ = self.health()
        self.assertEqual((rc, self.alerts(out)), (0, []), out)

    def test_boundary_sync_open_at_the_end_is_running_while_the_lock_is_held(self):
        t = time.time() - 600
        self.log(f"[{iso(t)}] sync start lane=boundary reason=lineage-11-end lineage=lineage-11\n")
        with open(self.adir / "fast.lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            rc, out, _ = self.health()
            self.assertEqual((rc, self.alerts(out)), (0, []), out)
        rc, out, _ = self.health()                      # the lock is free: the sync is gone without its done line
        self.assertEqual(rc, 1)
        self.assertIn("never finished: no 'sync done' line: killed or crashed", self.alerts(out)[0])

    def test_boundary_sync_with_failures(self):
        t = time.time() - 3600
        self.log(f"[{iso(t)}] sync start lane=boundary reason=lineage-11-end lineage=lineage-11\n"
                 f"[{iso(t + 60)}] sync done lane=boundary reason=lineage-11-end failures=2 secs=60\n")
        rc, out, _ = self.health()
        self.assertEqual(rc, 1)
        self.assertIn("ended " + iso(t + 60) + " with failures=2", self.alerts(out)[0])

    def test_collected_units_journal_timeout(self):
        t = time.time() - 3600
        jt = time.strftime("%Y-%m-%dT%H:%M:%S+0000", time.gmtime(t))
        self.journal.write_text(f"{jt} devbox systemd[1026]: jh-archive-lineage-12-end.service: Service reached "
                                f"runtime time limit. Stopping.\n"
                                f"{jt} devbox systemd[1026]: jh-archive-lineage-12-end.service: Failed with result "
                                f"'timeout'.\n")
        rc, out, _ = self.health()
        self.assertEqual(rc, 1)
        self.assertIn("jh-archive-lineage-12-end.service was killed by its time limit at", self.alerts(out)[0])

    def test_lag_failing(self):
        st = json.loads((self.adir / "index-state.json").read_text())
        st["prefixes"]["runs/lineage-12"]["synced_through"] = iso(time.time() - 7200)
        (self.adir / "index-state.json").write_text(json.dumps(st))
        w(self.root / "runs/lineage-12/rounds/r2.json", "new")
        rc, out, _ = self.health()
        self.assertEqual(rc, 1)
        self.assertTrue(self.alerts(out)[0].startswith("ALERT: archive.sh lag exit 1: archive lag: BEHIND "
                                                       "runs/lineage-12"), out)

    def test_ended_lineage_stamp(self):
        (self.adir / "verified/lineage-11.json").unlink()
        rc, out, _ = self.health()
        self.assertEqual(rc, 1)
        self.assertRegex(self.alerts(out)[0], r"^ALERT: lineage 11 ended 3\.0 h ago and its archive is not verified: "
                                              r"no stamp .*/verified/lineage-11\.json$")
        self.ok_stamp(ok=False, not_ok_because=["3 mismatch"])
        self.assertIn("stamp not ok: 3 mismatch", self.alerts(self.health()[1])[0])
        self.ok_stamp(ts=iso(time.time() - 4 * 3600))
        self.assertIn("is older than ended.json", self.alerts(self.health()[1])[0])
        # files changed after the verification: the allow-listed driver files never alert; a re-verify failure does
        self.ok_stamp(refresh={"started": iso(time.time() - 60), "ok": True, "allowlisted": [
            {"path": "driver.json", "s3_current": False}, {"path": "events.jsonl", "s3_current": False}]})
        self.assertEqual(self.health()[0], 0)
        self.ok_stamp(refresh={"started": iso(time.time() - 60), "ok": False, "bad_count": 1,
                               "bad": [{"path": "rounds/x/late.json", "why": "md5 differs"}]})
        self.assertIn("1 file(s) changed since the verification are not in S3 as they are now (refresh ",
                      self.alerts(self.health()[1])[0])
        (self.tmp / "driver").mkdir()
        (self.tmp / "driver/ARCHIVE-WAIVED-lineage-11").write_text("overseer: start 12 now\n")
        rc, out, _ = self.health()
        self.assertEqual((rc, self.alerts(out)), (0, []), out)
        self.assertTrue(any(l.startswith("note: lineage 11: archive not verified (") and "waived by" in l for l in out))
        os.utime(self.ended, (time.time() - 3600, time.time() - 3600))   # ended 1 h ago: inside the 2 h grace
        (self.tmp / "driver/ARCHIVE-WAIVED-lineage-11").unlink()
        self.assertEqual(self.health()[0], 0)

    def test_warn_past_80_percent_of_the_limit(self):
        # a stand-in monotonic "now" (passed as JH_HEALTH_MONO): a fresh CI runner has been up for less than the 5 h
        # the units below claim, and a negative start stamp would be skipped as unreadable
        mono = time.clock_gettime(time.CLOCK_MONOTONIC) + 24 * 3600
        self.units(**{
            "jh-archive-boundary@lineage-12.service": {"state": "activating", "props": {
                "ActiveState": "activating", "TimeoutStartUSec": "4h", "RuntimeMaxUSec": "infinity",
                "InactiveExitTimestampMonotonic": str(int((mono - 3.5 * 3600) * 1e6)),
                "InactiveExitTimestamp": "Sat 2026-11-28 10:07:17 UTC"}},
            "jh-archive-lineage-11-end.service": {"state": "active", "props": {
                "ActiveState": "active", "TimeoutStartUSec": "1min 30s", "RuntimeMaxUSec": "16h 30min",
                "InactiveExitTimestampMonotonic": str(int((mono - 3600) * 1e6))}},
            "jh-archive-lineage-10-end.service": {"state": "active", "props": {
                "ActiveState": "active", "TimeoutStartUSec": "1min 30s", "RuntimeMaxUSec": "infinity",
                "InactiveExitTimestampMonotonic": str(int((mono - 5 * 3600) * 1e6))}}})
        env = dict(self.env, JH_HEALTH_MONO=str(mono))
        rc, out, _ = self.health(env)
        warns = [l for l in out if l.startswith("WARN: ")]
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(warns), 2, out)
        self.assertIn("WARN: jh-archive-boundary@lineage-12.service running 3.5 h, 88 % of its 4.0 h limit", warns[0])
        self.assertIn("WARN: jh-archive-lineage-10-end.service running 5.0 h without a time limit", warns[1])
        self.assertEqual(out[-1], "archive health: 0 alert(s), 2 warning(s)")

    def test_the_watch_timers_fit(self):
        (self.adir / "fit.json").write_text(json.dumps({"ts": iso(time.time() - 60), "ok": False, "error": "OSError: x"}))
        rc, out, _ = self.health()
        self.assertEqual(rc, 1)
        self.assertIn("fit_timeouts.py --apply failed at", self.alerts(out)[0])
        (self.adir / "fit.json").write_text(json.dumps({"ts": iso(time.time() - 3 * 3600), "ok": True}))
        rc, out, _ = self.health()
        self.assertEqual(rc, 0)
        self.assertTrue(any(l.startswith("WARN: fit_timeouts.py --apply last ran") for l in out), out)
        (self.adir / "fit.json").write_text(json.dumps({"ts": iso(time.time() - 60), "ok": True}))
        self.assertEqual(self.health()[1][-1], "archive health: OK")

    def test_reentry_guard(self):
        rc, out, _ = self.health(dict(self.env, JH_ARCHIVE_IN_HEALTH="1"))
        self.assertEqual((rc, out), (0, ["archive health: re-entered from a health check; skipped"]))
        with open(self.adir / "health.lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            rc, out, _ = self.health(dict(self.env, JH_ARCHIVE_HEALTH_WAIT="1"))
        self.assertEqual((rc, out), (0, ["archive health: another health check is running; skipped"]))


if __name__ == "__main__":
    unittest.main()
