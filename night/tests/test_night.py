"""The night driver offline: sandbox command construction, the rehearse spool, the ship rule, and a whole fake night
(a fake agent that writes r2 + its test and rehearses through the real client; a fake rehearse_fn). No network, no
GPU, no sudo."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from night import sandbox as SB
from night.run import LocalIsolation, phi_usage, run_night, ship_check
from night.spool import CLIENT, Rehearsal, RehearsalService, check_snapshot, score, SnapshotError
from veil.core import lint
from veil.logs import OUTSIDE
from veil.tests.fixtures import make_day, make_library

HERE = Path(__file__).resolve().parent


class SandboxCommand(unittest.TestCase):
    def sb(self, **kw):
        return SB.Sandbox(rt=Path("/data/floor/rt/abc"), work=Path("/data/floor/n-1/work"),
                          home=Path("/data/floor/n-1/home"), uid=1002, gid=1002, gw_dir=Path("/data/floor/n-1/gw"), **kw)

    def binds(self, argv):
        out = []
        for i, a in enumerate(argv):
            if a in ("--bind", "--ro-bind"):
                out.append((a, argv[i + 1], argv[i + 2]))
        return out

    def test_memory_scope_only_when_the_lineage_sets_it(self):
        """Each night's own memory slice (Nov 18): unset, the argv starts with sudo as before; set, the sandbox runs in
        its own transient scope with that MemoryMax inside the lineage's slice, and the README says the limit."""
        from unittest import mock
        from night import run as NR
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JH_NIGHT_MEMORY_MAX", None)
            os.environ.pop("JH_NIGHT_SLICE", None)
            self.assertEqual(self.sb().argv(["true"])[:3], ["sudo", "-n", "--"])
            self.assertNotIn("Memory:", NR.readme(1, 84, {}, "03:00", 120, {"rerun_discordant": 2, "ship_floor": 2}))
            os.environ.update({"JH_NIGHT_MEMORY_MAX": "1792M", "JH_NIGHT_SLICE": "jh-lineage-3.slice"})
            a = self.sb().argv(["true"], timeout_s=60)   # Nov 20: a lineage started with 1792M gets the 3G floor
            self.assertEqual(a[:9], ["systemd-run", "--user", "--scope", "--quiet", "--collect",
                                     "--slice=jh-lineage-3.slice", "-p", "MemoryMax=3G", "--"])
            self.assertEqual(a[9:12], ["sudo", "-n", "--"])
            t = NR.readme(1, 84, {}, "03:00", 120, {"rerun_discordant": 2, "ship_floor": 2})
            self.assertIn("shares 3 GB", t)
            self.assertIn("2.75 GB at most", t)
            os.environ["JH_NIGHT_MEMORY_MAX"] = "4G"   # above the floor: kept
            self.assertIn("MemoryMax=4G", self.sb().argv(["true"], timeout_s=60))
            para = t[t.index("Memory:"):t.index("is stopped.") + len("is stopped.")]
            self.assertEqual(lint(para), [])

    def test_only_clean_paths_and_no_forbidden_dirs(self):
        argv = self.sb().argv(["/opt/phi/phi", "-p", "hi"], network=True, timeout_s=600)
        self.assertEqual(argv[:3], ["sudo", "-n", "--"])
        self.assertIn("--unshare-net", argv)
        self.assertIn("--unshare-pid", argv)
        self.assertIn("--clearenv", argv)
        self.assertIn("--die-with-parent", argv)
        for kind, host, inside in self.binds(argv):
            for bad in SB.FORBIDDEN:
                self.assertFalse(host.startswith(bad), host)
            self.assertEqual(lint(host), [], host)
            self.assertEqual(lint(inside), [], inside)
        rw = [(h, i) for k, h, i in self.binds(argv) if k == "--bind"]
        self.assertEqual(rw, [("/data/floor/n-1/work", "/work"), ("/data/floor/n-1/home", "/home/jane")])
        joined = " ".join(argv)
        for bad in ("/data/jane-hegemon", "/data/robo-novel", "/data/vla-bakeoff", "/home/operator"):
            self.assertNotIn(bad, joined)
        # setpriv drops to jane before the command; the launcher is the sandbox's entry point
        i = len(argv) - 1 - argv[::-1].index("--")
        self.assertEqual(argv[i + 1:i + 6], ["/bin/sh", "/opt/net/launch.sh", "1002", "1002", "on"])
        self.assertIn("setpriv", SB.LAUNCH_SH)
        self.assertIn("--no-new-privs", SB.LAUNCH_SH)
        self.assertTrue(any(a == "PHI_CODING_AGENT_DIR" for a in argv))

    def test_network_off_has_no_route(self):
        argv = self.sb().argv(["true"], network=False)
        self.assertNotIn("/run/gw", argv)
        self.assertIn("/data/floor/rt/abc/etc/hosts-offline", argv)
        self.assertIn("off", argv)
        argv = self.sb().argv(["true"], network=True)
        self.assertIn("/run/gw", argv)
        self.assertIn("/data/floor/rt/abc/etc/hosts", argv)

    def test_refuses_leaky_binds(self):
        for host in ("/data/jane-hegemon/runs/lineage-1", "/data/robo-novel/venv", "/home/operator/src",
                     "/data/floor/x/heldout", "/data/floor/sim-cache", "/data/vla-bakeoff/x"):
            with self.subTest(host=host):
                with self.assertRaises(SB.SandboxError):
                    self.sb(ro=[(Path(host), "/opt/x")]).argv(["true"])
        with self.assertRaises(SB.SandboxError):
            self.sb(ro=[(Path("/data/floor/ok"), "/opt/scenario")]).argv(["true"])

    def test_timeout_wraps_bwrap(self):
        argv = self.sb().argv(["true"], timeout_s=120)
        self.assertEqual(argv[3:7], ["timeout", "--kill-after=30", "120", "bwrap"])


class Spool(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.work = self.tmp / "work"
        (self.work / "bin").mkdir(parents=True)
        (self.work / "bin" / "rehearse").write_text(CLIENT)
        make_library(self.work / "lib")
        self.base = make_library(self.tmp / "base")
        self.spool = self.tmp / "spool"
        (self.spool / "req").mkdir(parents=True)
        self.orders = {"WO-1001": {"scenario": "P4a/nominal/reg", "seed": 940100, "rep": 0},
                       "WO-1002": {"scenario": "P4a/nominal/hard", "seed": 940100, "rep": 0},
                       "WO-1003": {"scenario": "P4a/v2:stall_long/reg", "seed": 940101, "rep": 1}}
        self.calls = []

        def fn(cells, lib, base):
            self.calls.append((cells, lib, base))
            new = [{**c, "valid": True, "success": True, "strict": True, "usd": 0.1} for c in cells]
            old = [{**c, "valid": True, "success": c["scenario"].endswith("reg"), "strict": True, "usd": 0.1} for c in cells]
            return {"new": new, "old": old}

        def copy_in(inside, dst):
            import shutil
            shutil.copytree(inside, dst, symlinks=True)

        self.svc = RehearsalService(spool=self.spool, orders=self.orders, rehearse_fn=fn, baseline_pkg=self.base,
                                    snap_root=self.tmp / "snaps", copy_in=copy_in, max_rehearsals=2, max_cells=2,
                                    work_inside=str(self.work))
        self.stop = threading.Event()
        self.t = threading.Thread(target=self._serve, daemon=True)
        self.t.start()

    def tearDown(self):
        self.stop.set()
        self.t.join(timeout=5)

    def _serve(self):
        while not self.stop.is_set():
            self.svc.poll()
            time.sleep(0.05)

    def client(self, *args):
        env = {**os.environ, "REHEARSE_SPOOL": str(self.spool), "REHEARSE_WORK": str(self.work)}
        return subprocess.run([sys.executable, str(self.work / "bin" / "rehearse"), *args, "--wait-min", "0.5"],
                              capture_output=True, text=True, timeout=60, env=env)

    def test_protocol_budget_and_veiled_table(self):
        r = self.client("--orders", "WO-1001,WO-1002")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("| WO-1002 | done | not done | win |", r.stdout)
        self.assertIn("wins 1, losses 0", r.stdout)
        self.assertEqual(lint(r.stdout), [])
        cells, lib, base = self.calls[0]
        self.assertEqual(sorted(c["scenario"] for c in cells), ["P4a/nominal/hard", "P4a/nominal/reg"])
        self.assertTrue(all(set(c) == {"scenario", "seed", "rep"} for c in cells))
        self.assertEqual(Path(base), self.base)
        self.assertTrue((Path(lib) / "library" / "r1.py").exists())
        # too many orders for one rehearsal: refused, no rehearsal used
        r = self.client("--all")
        self.assertEqual(r.returncode, 2)
        self.assertIn("at most 2 orders", r.stdout)
        r = self.client("--orders", "WO-9999")
        self.assertIn("unknown work orders", r.stdout)
        r = self.client("--orders", "WO-1003")
        self.assertEqual(r.returncode, 0)
        r = self.client("--orders", "WO-1003")
        self.assertIn("rehearsals are used up", r.stdout)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.svc.last_ok().n, 2)
        st = json.loads((self.spool / "status.json").read_text())
        self.assertEqual(st["rehearsals_left"], 0)

    def test_duplicate_jobs_rehearse_once_and_rig_errors_are_free(self):
        self.svc.orders["WO-1004"] = {"scenario": "P4a/nominal/reg", "seed": 940100, "rep": 0}   # same job as WO-1001
        self.svc.wo_of = {(str(c["scenario"]), int(c["seed"])): o for o, c in sorted(self.svc.orders.items(), reverse=True)}
        r = self.client("--orders", "WO-1001,WO-1004")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(self.calls[0][0]), 1)                       # one job, one cell
        real = self.svc.rehearse_fn
        self.svc.rehearse_fn = lambda *a: (_ for _ in ()).throw(RuntimeError("rig down"))
        r = self.client("--orders", "WO-1002")
        self.assertIn("does not count", r.stdout)
        self.svc.rehearse_fn = real
        self.assertEqual(self.svc.used(), 1)                             # the rig's failure is not Jane's
        r = self.client("--orders", "WO-1002")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_library_the_robot_would_not_load_is_refused_with_the_reason(self):
        """Nov 21: rehearse_fn's install check raises SnapshotError -> "not run: <reason>" at once, not counted."""
        from night.spool import SnapshotError
        real = self.svc.rehearse_fn
        self.svc.rehearse_fn = lambda *a, **k: (_ for _ in ()).throw(
            SnapshotError("the robot would not load this library: checkpoint files without models/checkpoints.json"))
        r = self.client("--orders", "WO-1001")
        self.assertIn("not run: the robot would not load this library", r.stdout)
        self.assertEqual(self.svc.used(), 0)
        self.svc.rehearse_fn = real
        r = self.client("--orders", "WO-1001")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_library_outside_or_with_links_refused(self):
        r = subprocess.run([sys.executable, str(self.work / "bin" / "rehearse"), "--library", "/etc", "--orders",
                            "WO-1001", "--wait-min", "0.5"], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "REHEARSE_SPOOL": str(self.spool), "REHEARSE_WORK": str(self.work)})
        self.assertIn("must be a folder under", r.stdout)
        os.symlink("/etc/passwd", self.work / "lib" / "models" / "leak.json")
        r = self.client("--orders", "WO-1001")
        self.assertIn("is a link", r.stdout)
        self.assertEqual(self.calls, [])


class Score(unittest.TestCase):
    def test_pairs_and_invalid(self):
        cells = [{"scenario": "a", "seed": 1}, {"scenario": "b", "seed": 1}, {"scenario": "c", "seed": 1}]
        wo = {("a", 1): "WO-1", ("b", 1): "WO-2", ("c", 1): "WO-3"}
        res = [{"arm": "new", "scenario": "a", "seed": 1, "valid": True, "success": True, "strict": True},
               {"arm": "old", "scenario": "a", "seed": 1, "valid": True, "success": False},
               {"arm": "new", "scenario": "b", "seed": 1, "valid": True, "success": True, "strict": False},
               {"arm": "old", "scenario": "b", "seed": 1, "valid": True, "success": True, "strict": True},
               {"arm": "new", "scenario": "c", "seed": 1, "valid": False},
               {"arm": "old", "scenario": "c", "seed": 1, "valid": True, "success": True, "strict": True}]
        sc = score(cells, res, wo)
        self.assertEqual((sc["wins"], sc["losses"], sc["paired"]), (1, 1, 2))
        self.assertEqual([o["new"] for o in sc["orders"]], ["done", "disturbed station", "not run"])


class ShipRule(unittest.TestCase):
    def reh(self, wins, losses, n, k=2, test=True):
        snap = Path(tempfile.mkdtemp())
        make_library(snap, 1)
        if k:
            (snap / "library" / f"r{k}.py").write_text("x = 1\n")
            if test:
                (snap / "library" / f"test_r{k}.py").write_text("")
        r = Rehearsal(1, "x", snap, "sha", [f"WO-{i}" for i in range(n)], [])
        r.score = {"wins": wins, "losses": losses}
        return r

    def test_rule(self):
        recipe = {"max_cells": 84, "ship": {"wins_minus_losses_min": 0, "full_set_frac": 1.0}}
        self.assertEqual(ship_check(self.reh(3, 3, 84), 84, recipe, 1)[:2], (True, "ok"))
        self.assertFalse(ship_check(self.reh(3, 4, 84), 84, recipe, 1)[0])
        self.assertFalse(ship_check(self.reh(5, 0, 10), 84, recipe, 1)[0])            # not the whole set
        self.assertTrue(ship_check(self.reh(5, 0, 42), 84, {**recipe, "ship": {"full_set_frac": 0.5}}, 1)[0])
        self.assertFalse(ship_check(self.reh(5, 0, 84, k=None), 84, recipe, 1)[0])   # no new version
        self.assertFalse(ship_check(self.reh(5, 0, 84, test=False), 84, recipe, 1)[0])
        self.assertFalse(ship_check(None, 84, recipe, 1)[0])
        # Nov 17 (g1-5e75): 87 day orders were 84 distinct jobs; with max_cells 96 the old rule asked for 87 and no
        # rehearsal could ever cover them. run_night now passes the distinct-job count.
        self.assertTrue(ship_check(self.reh(3, 3, 84), 84, {**recipe, "max_cells": 96}, 1)[0])
        self.assertFalse(ship_check(self.reh(3, 3, 84), 87, {**recipe, "max_cells": 96}, 1)[0])
        # the floor cannot be lowered below 0 by a recipe
        self.assertFalse(ship_check(self.reh(0, 2, 84), 84, {**recipe, "ship": {"wins_minus_losses_min": -5}}, 1)[0])
        # max_cells caps the full set
        self.assertTrue(ship_check(self.reh(1, 0, 21), 84, {"max_cells": 21}, 1)[0])

    def test_snapshot_checks(self):
        d = Path(tempfile.mkdtemp())
        with self.assertRaises(SnapshotError):
            check_snapshot(d)
        make_library(d)
        check_snapshot(d)


class Usage(unittest.TestCase):
    def test_usage_from_stream(self):
        p = Path(tempfile.mkdtemp()) / "s.jsonl"
        p.write_text("\n".join([
            json.dumps({"type": "message_update", "usage": {"cost": {"total": 9}}}),
            json.dumps({"type": "message_end", "message": {"role": "assistant", "usage": {"input": 5, "output": 7,
                                                                                         "cost": {"total": 0.25}}}}),
            json.dumps({"type": "message_end", "message": {"role": "user"}}),
            json.dumps({"type": "compaction_end", "result": {"usage": {"cost": {"total": 0.05}}}}),
            "not json"]))
        u = phi_usage(p)
        self.assertEqual((u["usd"], u["input"], u["output"], u["messages"]), (0.3, 5, 7, 1))


class FakeNight(unittest.TestCase):
    """A whole night with a fake agent and a fake rehearsal rig."""

    def night(self, mode="ship", break_harness=False, **kw):
        tmp = Path(tempfile.mkdtemp())
        run = tmp / "runs" / "lineage-1"
        self.last_run = run
        rd = run / "rounds" / "c3"
        day = rd / "shifts" / "day"
        make_day(day, n=4)
        lib_in = make_library(tmp / "libs" / "base-r1")
        harness = tmp / "cand"
        for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"):
            (harness / rel).parent.mkdir(parents=True, exist_ok=True)
            (harness / rel).write_text((SB.Path(__file__).resolve().parents[2] / "jane" / rel).read_text())
        if break_harness:  # a candidate whose skill breaks the Veil never gets a night
            (harness / "skills/crystallizer/SKILL.md").write_text("Rehearse on the simulator, then ship.\n")
        calls = []

        def rehearse_fn(cells, library_pkg_dir, baseline_pkg_dir):
            calls.append((cells, library_pkg_dir, baseline_pkg_dir))
            bad = "BAD" in (Path(library_pkg_dir) / "library" / "r2.py").read_text()
            new = [{**c, "valid": True, "success": not bad, "strict": True, "usd": 0.07} for c in cells]
            old = [{**c, "valid": True, "success": i % 2 == 0, "strict": True, "usd": 0.07} for i, c in enumerate(cells)]
            return {"new": new, "old": old}

        recipe = {"night_max_min": 5, "max_rehearsals": 2, "max_cells": 84, "ship": {"wins_minus_losses_min": 0},
                  "checker": {"backbone": "resnet18-frozen", "band": [0.05, 0.5]}}
        os.environ["JH_GEN"] = "4"
        os.environ["JH_EXAM_DIGEST"] = "abc123"
        os.environ["FAKE_MODE"] = mode
        drv = {"floor_root": str(tmp / "floor"), "agent_cmd": [sys.executable, str(HERE / "fake_agent.py")],
               "day": "2026-11-17", "keep_night_dir": not break_harness}
        iso = LocalIsolation(test_cmd=[sys.executable, "-m", "unittest", "discover", "-s", "library", "-p", "{test}",
                                       "-t", "."])
        res = run_night(rd, lib_in, [day], harness, recipe, rehearse_fn, library_out=tmp / "libs" / "out",
                        events_path=run / "events.jsonl", candidate="c3", driver=drv, isolation=iso)
        evs = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
        return res, evs, calls, tmp, rd

    def test_ships_a_winning_library(self):
        res, evs, calls, tmp, rd = self.night("ship")
        self.assertTrue(res["shipped"], res["ship_reason"])
        self.assertEqual(res["version_out"], "r2")
        self.assertEqual(res["rehearsal"], {"wins": 2, "losses": 0, "n": 1, "orders": 4, "sha": res["rehearsal"]["sha"]})
        self.assertTrue((tmp / "libs" / "out" / "library" / "r2.py").exists())
        self.assertTrue(res["tests"]["ok"], res["tests"])
        self.assertEqual(res["usd"], round(0.5 + 8 * 0.07, 4))
        self.assertEqual(len(calls), 1)
        cells = calls[0][0]
        self.assertEqual(len(cells), 4)
        self.assertTrue(all(c["seed"] in (940100, 940101) and c["scenario"].startswith("P4a/") for c in cells))
        self.assertEqual(sorted(c["rep"] for c in cells), [0, 0, 1, 1])
        names = [e["event"] for e in evs]
        self.assertEqual(names[0], "dream-started")
        self.assertEqual(names[-1], "dream-finished")
        fin = evs[-1]
        for k in ("ts", "event", "gen", "examDigest", "candidate", "round", "library_sha", "rehearsal_wins",
                  "rehearsal_losses", "shipped", "usd", "wall_s"):
            self.assertIn(k, fin)
        self.assertEqual((fin["gen"], fin["examDigest"], fin["candidate"], fin["shipped"]), (4, "abc123", "c3", True))
        self.assertTrue(any(e["event"] == "veil-violation" and e["surface"] == "night-workspace" for e in evs))
        # the workspace Jane saw (copied back): nothing forbidden in it
        ws = rd / "night" / "workspace"
        for p in ws.rglob("*"):
            if p.is_file() and p.suffix != ".jpg":
                t = p.read_text(errors="replace").replace("learning.novel.judges", "")
                self.assertEqual(lint(t), [], p)
                self.assertIsNone(OUTSIDE.search(t), p)
        self.assertTrue((rd / "night" / "report.md").read_text().startswith("# Night report"))
        sp = (rd / "night" / "system-prompt.md").read_text()
        self.assertIn("# Jane", sp)
        self.assertIn("checker.backbone", sp)
        self.assertTrue((rd / "night" / "night.json").exists())

    def test_keeps_on_a_losing_rehearsal(self):
        res, evs, calls, tmp, rd = self.night("lose")
        self.assertFalse(res["shipped"])
        self.assertIn("wins - losses", res["ship_reason"])
        self.assertFalse((tmp / "libs" / "out" / "library" / "r2.py").exists())
        self.assertTrue((tmp / "libs" / "out" / "library" / "r1.py").exists())
        self.assertEqual(res["library_sha_out"], res["library_sha_in"])
        self.assertFalse(evs[-1]["shipped"])

    def test_keeps_when_the_test_fails(self):
        res, *_ = self.night("badtest")
        self.assertFalse(res["shipped"])
        self.assertIn("failed in the sandbox", res["ship_reason"])

    def test_keeps_on_a_partial_rehearsal(self):
        res, *_ = self.night("subset")
        self.assertFalse(res["shipped"])
        self.assertIn("covered 1 orders", res["ship_reason"])

    def test_keeps_without_rehearsal(self):
        res, *_ = self.night("norehearse")
        self.assertFalse(res["shipped"])
        self.assertEqual(res["ship_reason"], "no completed rehearsal")

    def test_a_failed_night_cleans_up_and_raises(self):
        from veil.core import VeilError
        with self.assertRaises(VeilError):
            self.night("ship", break_harness=True)
        evs = [json.loads(x) for x in (self.last_run / "events.jsonl").read_text().splitlines()]
        self.assertEqual([e["event"] for e in evs], ["dream-started", "dream-finished"])
        self.assertFalse(evs[-1]["shipped"])
        self.assertIn("forbidden words", evs[-1]["error"])

    def test_ships_what_was_rehearsed(self):
        res, *_ = self.night("revise_after")
        self.assertTrue(res["shipped"])
        self.assertFalse(res["shipped_is_final"])


if __name__ == "__main__":
    unittest.main()
