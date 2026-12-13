"""jh-archive-gate (overseer, Nov 28 22:25Z): "make the driver's boundary step refuse to start the next lineage until the
previous lineage's archive is verified". scripts/lineages.py step 6a in the fake world of test_lineages (fake units,
real git, temp run dirs), with ARCHIVE_GATE_FROM patched to 2 (the test world's lineage m): no stamp -> BLOCKED; a stamp
that is not ok or older than the end sync -> BLOCKED; a fresh ok stamp -> freeze and start; the waiver file; steps 1-6
are not redone while blocked (and the hourly gate never holds it); an archive verified before the boundary skips the
end sync; a sync already running is not doubled; the hold no longer rewrites lineage m's driver.json every tick;
LAST.md shows archive.sh health's first ALERT; the end sync's unit carries RuntimeMaxSec.

    timeout 600 python3 -m unittest scripts.tests.test_archive_gate
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    from scripts.tests import test_lineages as TL
except ImportError:   # discovered with -t scripts/tests (gap-suite.sh: scripts/tests is not a package)
    import test_lineages as TL

L = TL.L


class GateWorld(TL.FakeWorld):
    def __init__(self):
        super().__init__()
        self.proc_argv: list[list[str]] = []

    def procs(self):
        return list(self.proc_argv)

    def archive_sync(self, m):
        self.calls.append(("archive", m))
        self.active.add(f"jh-archive-lineage-{m}-end.service")
        return "archive sync started (fake)"

    def archive_refresh(self, m, attempt):
        self.calls.append(("refresh", m, attempt))
        self.active.add(f"jh-archive-refresh-lineage-{m}-{attempt}.service")
        return f"refresh started (fake {attempt})"

    def archive_verify(self, m, attempt, out):
        self.calls.append(("verify", m, attempt, str(out)))
        self.active.add(f"jh-archive-verify-lineage-{m}-{attempt}.service")
        return f"verifier started (fake {attempt})"


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class Gate(TL.World_):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(L, "ARCHIVE_GATE_FROM", 2)
        p.start()
        self.addCleanup(p.stop)
        self.w = GateWorld()
        self.d = L.Driver(self.w)
        self.adir = self.tmp / "archive"
        (self.adir / "verified").mkdir(parents=True)

    end_with = TL.RealEnd.end_with

    # ---- helpers
    def ended_mtime(self) -> float:
        return (self.r2 / "ended.json").stat().st_mtime

    def end_sync_row(self, dt: float = 120) -> str:
        """lineage 2's end sync finished: its unit is gone and INDEX.json has the lineage-2-end row."""
        self.w.active.discard("jh-archive-lineage-2-end.service")
        ts = iso(self.ended_mtime() + dt)
        idx = json.loads((self.adir / "INDEX.json").read_text()) if (self.adir / "INDEX.json").exists() else {}
        idx.setdefault("boundaries", {}).setdefault("lineage-2", []).append({"generation": 4, "ts": ts,
                                                                          "reason": "lineage-2-end"})
        (self.adir / "INDEX.json").write_text(json.dumps(idx))
        return ts

    def stamp(self, ok: bool, dt: float, end_ts: str | None, why=()) -> None:
        for u in [u for u in self.w.active if u.startswith("jh-archive-verify-lineage-2")]:
            self.w.active.discard(u)
        st = {"lineage": "lineage-2", "ok": ok, "ts": iso(self.ended_mtime() + dt), "files": 10, "mismatch": 0,
              "missing": 0, "not_ok_because": list(why), "verify_out": str(self.tmp / "vout"),
              "end_sync": {"reason": "lineage-2-end", "ts": end_ts, "failures": 0} if end_ts else None}
        (self.adir / "verified/lineage-2.json").write_text(json.dumps(st))

    def refresh(self, ok: bool = True, bad=(), allowlisted=(), dt: float = 1):
        """verify_refresh.py ran (started dt s after the fake now): its result in the stamp."""
        for u in [u for u in self.w.active if u.startswith("jh-archive-refresh-lineage-2")]:
            self.w.active.discard(u)
        sp = self.adir / "verified/lineage-2.json"
        st = json.loads(sp.read_text())
        st["refresh"] = {"started": iso(self.w.t + dt), "finished": iso(self.w.t + dt + 5), "changed": len(bad) + len(allowlisted),
                         "allowlisted": [{"path": a, "mtime": "x", "s3_current": False} for a in allowlisted],
                         "rehashed": len(bad), "ok": ok, "bad": [{"path": b, "why": "md5 differs"} for b in bad],
                         "bad_count": len(bad)}
        sp.write_text(json.dumps(st))

    def to_gate(self):
        """lineage 2 ends; the boundary runs steps 1-6 and stops at the gate."""
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()          # ended.json
        self.d.tick()          # the boundary: steps 1-6, then the gate

    def froze(self) -> list:
        return [c for c in self.w.calls if c[0] == "freeze"]

    # ---- tests
    def test_blocks_without_a_stamp_starts_the_verifier_and_passes_on_a_fresh_ok_stamp(self):
        self.to_gate()
        self.assertIn(("archive", 2), self.w.calls)
        self.assertEqual(self.froze(), [])
        self.assertEqual(self.starts(), [])
        md = self.last_md()
        self.assertTrue(md.startswith("BLOCKED: lineage 2's archive not verified: its archive sync is running "
                                      "(jh-archive-lineage-2-end.service)"), md[:300])
        self.assertTrue((self.tmp / "driver/BLOCKED").exists())
        row_ts = self.end_sync_row()
        self.d.tick()          # the end sync is done, no stamp: the driver starts the verifier itself
        v = [c for c in self.w.calls if c[0] == "verify"]
        self.assertEqual(len(v), 1)
        self.assertIn("no stamp", self.last_md().splitlines()[0])
        self.assertIn("verifier started (fake 1)", self.last_md().splitlines()[0])
        self.d.tick()          # the verifier runs: nothing new is started
        self.assertEqual(len([c for c in self.w.calls if c[0] == "verify"]), 1)
        self.assertIn("the checksum verifier is running (jh-archive-verify-lineage-2-1.service)", self.last_md())
        self.stamp(True, 300, row_ts)
        self.d.tick()          # verified; the refresh (files changed since the verification) is started
        self.assertEqual(self.froze(), [])
        self.assertEqual([c for c in self.w.calls if c[0] == "refresh"], [("refresh", 2, 1)])
        self.assertIn("waiting for a refresh started after", self.last_md().splitlines()[0])
        self.d.tick()
        self.assertIn("its refresh is running (jh-archive-refresh-lineage-2-1.service)", self.last_md().splitlines()[0])
        self.refresh(ok=True, allowlisted=["driver.json", "events.jsonl"])
        self.d.tick()
        self.assertEqual([c[1] for c in self.froze()], [3])
        self.assertEqual(list(self.starts()[-1][1:3]), ["start", "3"])
        b = self.driver_json(2)["boundary"]
        self.assertIn("verified: lineage-2.json ok", b["archive_verified"]["how"])
        self.assertIn("2 allow-listed driver files, 0 re-verified", b["archive_verified"]["how"])
        self.assertFalse(self.last_md().startswith("BLOCKED"))
        self.assertNotIn("boundary_blocked", self.driver_json(2))
        gate = json.loads((self.tmp / "driver/archive-gate-lineage-2.json").read_text())
        self.assertIn("passed", gate)

    def test_a_stamp_that_is_not_ok_or_older_than_the_end_sync_blocks(self):
        self.to_gate()
        row_ts = self.end_sync_row()
        self.stamp(False, 300, row_ts, why=["3 mismatch"])
        self.d.tick()          # not ok (an object differs): the end sync is re-run (6 h after step 6's own start)
        self.assertEqual(self.froze(), [])
        self.assertIn("not ok: 3 mismatch", self.last_md().splitlines()[0])
        self.assertIn("the end sync is re-run at", self.last_md().splitlines()[0])
        self.assertEqual(self.w.calls.count(("archive", 2)), 1)
        self.w.t += L.END_RESYNC_S + 60
        self.d.tick()
        self.assertEqual(self.w.calls.count(("archive", 2)), 2)
        self.assertIn("end sync re-run (archive sync started (fake))", self.last_md().splitlines()[0])
        new_ts = self.end_sync_row(dt=900)   # the re-run is done: the old stamp is older than its row
        self.d.tick()
        self.assertEqual(self.froze(), [])
        first = self.last_md().splitlines()[0]
        self.assertIn(f"is older than lineage 2's end sync {new_ts}", first)
        self.assertIn("verifier started (fake 1)", first)
        self.assertEqual([c[2] for c in self.w.calls if c[0] == "verify"], [1])
        self.assertEqual([c[3] for c in self.w.calls if c[0] == "verify"], [str(self.tmp / "vout")])   # resumed
        self.stamp(True, 1000, row_ts)      # ok and newer, but it verified the earlier end sync: still stale
        self.d.tick()
        self.assertEqual(self.froze(), [])
        self.assertIn(f"verified an earlier end sync ({row_ts}; the latest is {new_ts})", self.last_md().splitlines()[0])
        self.stamp(True, 1000, new_ts)
        self.refresh(ok=False, bad=["rounds/x/late.json"])      # a file written after the verification, not in S3
        self.d.tick()
        self.assertEqual(self.froze(), [])
        self.assertIn("1 file(s) changed since the verification are not in S3 as they are now (rounds/x/late.json: md5 "
                      "differs)", self.last_md().splitlines()[0])
        self.refresh(ok=True)
        self.d.tick()
        self.assertEqual([c[1] for c in self.froze()], [3])

    def test_the_stamps_end_sync_may_be_its_done_line_a_second_after_the_row(self):
        """verify_sums.py takes end_sync.ts from archive.log's `sync done` line, a second after the INDEX row."""
        self.to_gate()
        row_ts = self.end_sync_row()
        self.stamp(True, 300, iso(L.parse_iso(row_ts) + 1))
        self.refresh()
        self.d.tick()
        self.assertEqual([c[1] for c in self.froze()], [3])

    def test_a_refresh_from_before_the_boundary_steps_does_not_count(self):
        self.to_gate()
        row_ts = self.end_sync_row()
        self.stamp(True, 300, row_ts)
        self.refresh(dt=-3600)          # it ran before step 6: the driver wrote since
        self.d.tick()
        self.assertEqual(self.froze(), [])
        self.assertEqual([c for c in self.w.calls if c[0] == "refresh"], [("refresh", 2, 1)])
        self.w.t += 60
        self.d.tick()                   # started 60 s ago, still running: not started again
        self.assertEqual(len([c for c in self.w.calls if c[0] == "refresh"]), 1)
        self.w.active.clear()           # it died without a result: started again after REFRESH_RETRY_S
        self.w.t += L.REFRESH_RETRY_S
        self.d.tick()
        self.assertEqual([c[2] for c in self.w.calls if c[0] == "refresh"], [1, 2])

    def test_archive_check_cli_and_the_freeze_guard(self):
        """`lineages.py archive-check M` (read-only, exit 0 / 4) is what scripts/freeze.sh runs before freezing lineage
        M+1 (12 on), before the Vault draws: a driver process that predates the gate meets it there."""
        self.to_gate()
        env = {**os.environ, "JH_ROOT": str(self.tmp), "JH_RUNS": str(self.runs), "JH_DRIVER_DIR": str(self.tmp / "driver"),
               "JH_ARCHIVE_DIR": str(self.adir)}
        run = lambda: subprocess.run(["python3", str(TL.REPO / "scripts/lineages.py"), "archive-check", "2"], env=env,
                                     capture_output=True, text=True, timeout=120)
        r = run()
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("lineage 2's archive: NOT verified: no lineage-2-end sync recorded"), r.stdout)
        row_ts = self.end_sync_row()
        self.stamp(True, 300, row_ts)
        r = run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("lineage 2's archive: verified: lineage-2.json ok at"), r.stdout)
        self.refresh(ok=False, bad=["rounds/x/late.json"])
        r = run()
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("changed since the verification are not in S3", r.stdout)
        fz = (TL.REPO / "scripts/freeze.sh").read_text()
        guard = fz.index("python3 scripts/lineages.py archive-check")
        self.assertLess(guard, fz.index("python3 -m vault ft-draw"))
        self.assertIn('if [ "$N" -ge 12 ] && [ -f "$JH_ROOT/runs/lineage-$((N - 1))/ended.json" ]; then', fz)

    def test_a_live_file_only_needs_the_verifier_again(self):
        self.to_gate()
        row_ts = self.end_sync_row()
        self.stamp(False, 300, row_ts, why=["1 live files after ended.json"])
        self.d.tick()
        self.assertEqual(self.w.calls.count(("archive", 2)), 1)            # no re-sync
        self.assertEqual(len([c for c in self.w.calls if c[0] == "verify"]), 1)

    def test_the_waiver_passes_and_is_logged(self):
        self.to_gate()
        wv = self.tmp / "driver/ARCHIVE-WAIVED-lineage-2"
        wv.write_text("\n")
        self.d.tick()
        self.assertEqual(self.froze(), [])
        self.assertIn("is empty: a waiver needs a reason", self.last_md().splitlines()[0])
        wv.write_text("overseer 23:00Z: start lineage 3 now; the verification finishes in its first hours\n")
        self.d.tick()
        self.assertEqual([c[1] for c in self.froze()], [3])
        self.assertTrue(self.starts())
        led = [json.loads(x) for x in (self.r2 / "change-ledger.jsonl").read_text().splitlines()]
        rows = [r for r in led if r.get("subject") == "archive-gate"]
        self.assertEqual(len(rows), 1)
        self.assertIn("lineage 3 starts without a verified archive of lineage 2: WAIVED by", rows[0]["summary"])
        self.assertIn("overseer 23:00Z", rows[0]["summary"])
        self.assertIn("archive gate 2 -> 3: WAIVED by", (self.tmp / "driver/driver.log").read_text())

    def test_while_blocked_steps_1_to_6_are_not_redone_and_every_tick_rechecks(self):
        self.to_gate()
        commits = subprocess.run(["git", "--git-dir", str(self.origin), "rev-list", "--count", "main"],
                                 capture_output=True, text=True).stdout.strip()
        dj_before = (self.r2 / "driver.json").read_bytes()
        mt_before = (self.r2 / "driver.json").stat().st_mtime_ns
        with mock.patch.object(self.d, "live_sync", wraps=self.d.live_sync) as ls, \
                mock.patch.object(self.d, "scratch_sync", wraps=self.d.scratch_sync) as ss, \
                mock.patch.object(self.d, "commit_push", wraps=self.d.commit_push) as cp, \
                mock.patch.object(self.d, "seed", wraps=self.d.seed) as sd, \
                mock.patch.object(self.d, "archive_verdict", wraps=self.d.archive_verdict) as av:
            for _ in range(3):
                self.w.t += 60
                self.d.tick()
            self.assertEqual((ls.call_count, ss.call_count, cp.call_count, sd.call_count), (0, 0, 0, 0))
            self.assertEqual(av.call_count, 3)                  # re-checked on every tick (no hourly gate)
        self.assertEqual(self.w.calls.count(("archive", 2)), 1)
        self.assertEqual(self.froze(), [])
        self.assertEqual(subprocess.run(["git", "--git-dir", str(self.origin), "rev-list", "--count", "main"],
                                        capture_output=True, text=True).stdout.strip(), commits)
        self.assertNotIn("boundary_blocked", self.driver_json(2))
        self.assertEqual((self.r2 / "driver.json").read_bytes(), dj_before)       # lineage 2's run dir stays still
        self.assertEqual((self.r2 / "driver.json").stat().st_mtime_ns, mt_before)
        self.assertTrue(self.last_md().startswith("BLOCKED: lineage 2's archive not verified"))

    def test_an_archive_verified_before_the_boundary_skips_the_end_sync(self):
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        row_ts = self.end_sync_row()          # e.g. jh-disk-l11: the end sync and the verifier ran by hand
        self.stamp(True, 300, row_ts)
        self.d.tick()
        self.assertNotIn(("archive", 2), self.w.calls)
        b = self.driver_json(2)["boundary"]
        self.assertTrue(b["archive"].startswith("end sync not started: lineage 2's archive is already verified"))
        self.assertEqual([c for c in self.w.calls if c[0] == "refresh"], [("refresh", 2, 1)])   # only the refresh
        self.assertEqual(self.froze(), [])
        self.refresh()
        self.d.tick()
        self.assertEqual([c[1] for c in self.froze()], [3])
        self.assertTrue(self.starts())

    def test_a_sync_running_by_hand_is_not_doubled(self):
        self.w.proc_argv = [["/bin/bash", "/data/jane-hegemon/archive/bin/archive.sh", "sync", "--lineage", "lineage-2",
                             "--reason", "lineage-2-end"]]
        self.to_gate()
        self.assertNotIn(("archive", 2), self.w.calls)
        self.assertTrue(self.driver_json(2)["boundary"]["archive"].startswith(
            "end sync not started: a sync of lineage 2 is running (pid of `/bin/bash /data/jane-hegemon/archive/bin/"))
        self.assertIn("its archive sync is running (pid of", self.last_md().splitlines()[0])
        self.w.proc_argv = [["python3", "/data/jane-hegemon/archive/bin/verify_sums.py", "--lineage", "2", "--out", "x"]]
        self.end_sync_row()
        self.d.tick()
        self.assertIn("the checksum verifier is running (pid of `python3", self.last_md().splitlines()[0])
        self.assertEqual([c for c in self.w.calls if c[0] == "verify"], [])

    def test_off_before_the_gate_lineage(self):
        with mock.patch.object(L, "ARCHIVE_GATE_FROM", 11):
            self.end_with("plateau: 3 generations without a promotion")
            self.d.tick()
            self.d.tick()
        self.assertIn(("archive", 2), self.w.calls)
        self.assertEqual([c[1] for c in self.froze()], [3])

    def test_a_dry_tick_says_it_and_goes_on(self):
        said = []
        dw = L.World(dry=True, out=said.append)
        d = L.Driver(dw)
        with mock.patch.object(L.World, "procs", lambda self: []), \
                mock.patch.object(L.World, "active_units", lambda self, *p: []):
            d.archive_gate(2, {"archive": "x"}, lambda: None)
        self.assertTrue(any(s.startswith("ARCHIVE GATE (dry run; a real tick blocks here): lineage 2's archive not "
                                         "verified") for s in said), said)

    def test_the_hold_no_longer_rewrites_driver_json_every_tick(self):
        hold = self.tmp / "driver/HOLD-boundary"
        hold.parent.mkdir(parents=True, exist_ok=True)
        hold.write_text("lineage 3 exam: being finished\nmax_h: 10\n")
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        self.d.tick()          # held: the hold is noted once (driver.json written)
        self.assertIn("hold_noted", self.driver_json(2))
        mt = (self.r2 / "driver.json").stat().st_mtime_ns
        time.sleep(0.02)
        for _ in range(3):
            self.w.t += 60
            self.d.tick()
        self.assertEqual((self.r2 / "driver.json").stat().st_mtime_ns, mt)
        self.assertIn("held by HOLD-boundary", self.last_md())

    def test_last_md_headline_is_the_first_health_alert(self):
        self.w.active.add("jane-lineage-2.service")
        h = {"ts": iso(time.time() - 60), "alerts": ["jh-archive-boundary@lineage-9.service failed: Result=timeout",
                                                    "second"], "warns": [], "notes": [], "rc": 1}
        (self.adir / "health.json").write_text(json.dumps(h))
        self.d.tick()
        lines = self.last_md().splitlines()
        self.assertEqual(lines[0], "ARCHIVE ALERT: jh-archive-boundary@lineage-9.service failed: Result=timeout (+1 more) "
                                   f"(archive.sh health, {h['ts']})")
        self.assertIn("; health: 2 ALERT(s), 0 warning(s)", self.last_md())
        h["ts"] = iso(time.time() - L.HEALTH_FRESH_S - 60)
        (self.adir / "health.json").write_text(json.dumps(h))
        self.d.tick()
        self.assertTrue(self.last_md().startswith("# Lineage driver"))
        self.assertIn("archive health check stale", self.last_md())
        h.update(ts=iso(time.time()), alerts=[])
        (self.adir / "health.json").write_text(json.dumps(h))
        self.d.tick()
        self.assertTrue(self.last_md().startswith("# Lineage driver"))
        self.assertIn("; health: OK at", self.last_md())


class Commands(unittest.TestCase):
    """The units the driver starts: the end sync and the verifier carry RuntimeMaxSec (fit_timeouts), the end sync
    stays in its own cgroup (JH_ARCHIVE_SCOPED=1) and names its lineage; the verifier has a fresh name per attempt and
    no --collect (a failure stays visible to archive.sh health)."""

    def world(self, cmds):
        class Rec(L.World):
            def sh(self, cmd, timeout, cwd=None, env=None, mutating=True):
                cmds.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, "", "")
        return Rec(dry=False, out=lambda m: None)

    def test_end_sync_and_verifier_units(self):
        cmds = []
        tmp = Path(tempfile.mkdtemp(prefix="jh-gate-cmd-"))
        try:
            (tmp / "archive/bin").mkdir(parents=True)
            (tmp / "archive/bin/verify_sums.py").write_text("#\n")
            (tmp / "archive/bin/archive.sh").write_text("#\n")
            (tmp / "runs").mkdir()
            with mock.patch.multiple(L, ARCHIVE_DIR=tmp / "archive", RUNS=tmp / "runs", LIVE=tmp / "live"):
                w = self.world(cmds)
                self.assertIn("RuntimeMaxSec=", w.archive_sync(11))
                w.archive_verify(11, 2, tmp / "out")
                lim = w.archive_limit(11)
        finally:
            subprocess.run(["rm", "-rf", "--", str(tmp)], timeout=60)
        sync, ver = cmds
        self.assertIn("--unit=jh-archive-lineage-11-end", sync)
        self.assertIn("--collect", sync)
        self.assertIn("--setenv=JH_ARCHIVE_SCOPED=1", sync)
        self.assertIn(f"RuntimeMaxSec={lim}", sync)
        self.assertGreaterEqual(lim, 4 * 3600)
        self.assertEqual(sync[sync.index("sync"):], ["sync", "--lineage", "lineage-11", "--reason", "lineage-11-end"])
        self.assertTrue(sync[sync.index("sync") - 1].endswith("archive/bin/archive.sh"))   # the newer (only) copy
        self.assertIn("--unit=jh-archive-verify-lineage-11-2", ver)
        self.assertNotIn("--collect", ver)
        self.assertTrue(any(x.startswith("RuntimeMaxSec=") for x in ver))
        self.assertEqual(ver[ver.index("--lineage"):], ["--lineage", "11", "--out", str(tmp / "out"), "--stamp",
                                                         *[x for f in L.ARCHIVE_ALLOW for x in ("--live-allow", f)]])
        self.assertEqual(L.ARCHIVE_ALLOW, ("driver.json", "events.jsonl", "change-ledger.jsonl", "NOTES.md", "STATUS.md"))

    def test_the_limit_falls_back_when_the_tool_cannot_predict(self):
        w = L.World(dry=True, out=lambda m: None)
        with mock.patch("importlib.util.spec_from_file_location", side_effect=OSError("x")):
            self.assertEqual(w.archive_limit(11), L.ARCHIVE_LIMIT_FALLBACK_S)


if __name__ == "__main__":
    unittest.main()
