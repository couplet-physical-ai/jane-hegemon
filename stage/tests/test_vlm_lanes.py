"""D76: a VLM arm's lanes. A cell of an arm whose candidate has the look skill (its spec carries `floor.vlm`) that ran
without the skill (it did not load: out of GPU memory, no look server, missing deps; or a call failed during the shift)
ends invalid (apparatus: "look skill unavailable: <cause>") and is retried like any apparatus failure; its row says per
cell whether the skill was there; the arm-complete event counts them. Every other cell is exactly as before: no `look`
field, the same row, the same launch script. The lane script asks the box's look server to be up before the batch.
STOP also stops the lane's `timeout <batch>` and the batch under it (GNU timeout leaves the leader's process group).
Fakes only (no ssh, no GPU)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from stage import lanes
from stage import round as RD
from stage.tests import test_lanes as TL
from stage.tests.test_lanes import FakeFleet, FakeOps, box, result, spec

LOOK = {"base": "/home/ubuntu/jh/vlm/bff7c59a/x", "base_sha256": "b" * 64, "adapter": "/home/ubuntu/jh/vlm/61f83acb/x",
        "adapter_sha256": "a" * 64, "config": {"model": {"image_px": 256}}, "serve": {}, "enabled": ["monitor"],
        "server": {"base_sha256": "b" * 64}}


def vspec(cond, seed):
    s = spec(cond, seed)
    s["floor"] = {**s.get("floor", {}), "scenario": s["floor"]["scenario"], "vlm": dict(LOOK)}
    return s


def vres(loaded=True, load_error=None, unavailable=None, valid=True, success=True):
    r = result(valid=valid, success=success)
    r["hook_results"]["crystal"]["vlm"] = {
        "asked": 2, "settled": 1, "bg_asked": 9, "abstain": 0, "errors": 0 if not unavailable else 1,
        "look_ms_p95": 38.0, "look_ms_bg_p95": 61.0, "load_error": load_error, "unavailable": unavailable,
        "loaded": loaded, "via": "server", "server_pid": 4242, "adapter": "a" * 12}
    return r


class FailClosed(unittest.TestCase):
    # test_lanes.LanesTest's fixture (its tests are not inherited: they run once, there)
    setUp, tearDown, clock, tick = TL.LanesTest.setUp, TL.LanesTest.tearDown, TL.LanesTest.clock, TL.LanesTest.tick
    job, run_job, events = TL.LanesTest.job, TL.LanesTest.run_job, TL.LanesTest.events

    def test_skill_missing_is_apparatus_retried_and_counted(self):
        fleet = FakeFleet([box(1, 1), box(2, 1)])
        c = vspec("nominal", 960000)
        oom = vres(loaded=False, load_error="OutOfMemoryError: CUDA out of memory. Tried to allocate 20.00 MiB")
        ops = FakeOps(self.clock, {c["cell_key"]: [oom, vres()]})
        rows = self.run_job(self.job([c]), fleet, ops)
        self.assertEqual(len(ops.launched), 2)                  # retried, like a lost box
        r = rows[0]
        self.assertTrue(r["valid"] and r["success"])
        self.assertEqual(r["attempts"], 2)
        self.assertEqual(r["look"]["loaded"], True)
        self.assertEqual(r["look"]["problem"], None)
        self.assertEqual(r["look_invalid_attempts"], 1)
        scored = [e for e in self.events() if e["event"] == "shift-scored"]
        self.assertEqual([e["valid"] for e in scored], [False, True])
        self.assertIn("look skill unavailable: did not load: OutOfMemoryError", scored[0]["invalid_reason"])
        self.assertEqual(RD.look_counts(rows), {"look_cells": 1, "look_loaded": 1, "look_invalid": 0,
                                                "look_lost_attempts": 1})

    def test_twice_without_the_skill_stays_invalid_never_scored(self):
        fleet = FakeFleet([box(1, 2)])
        c, d, e = vspec("nominal", 960000), vspec("nominal", 960001), vspec("nominal", 960002)
        res = {c["cell_key"]: [vres(unavailable="LookUnavailable: look: ConnectionError: closed")] * 3,
               d["cell_key"]: [vres()],
               e["cell_key"]: [{**result(), "hook_results": {"crystal": {}}}] * 3}     # no record at all
        rows = self.run_job(self.job([c, d, e]), fleet, FakeOps(self.clock, res))
        by = {r["seed"]: r for r in rows}
        r = by[960000]
        self.assertFalse(r["valid"])
        self.assertFalse(r["success"])                          # the lab said success: not the candidate's score
        self.assertTrue(r["invalid_reason"].startswith(lanes.LOOK_INVALID))
        self.assertIn("failed during the shift: LookUnavailable", r["invalid_reason"])
        self.assertEqual(r["look"]["problem"][:24], "failed during the shift:")
        self.assertIn("the hook kept no record", by[960002]["invalid_reason"])
        self.assertEqual(RD.look_counts(rows), {"look_cells": 3, "look_loaded": 1, "look_invalid": 2,
                                                "look_lost_attempts": 4})
        rs = RD.to_runscores([r for r in rows], [], "t")
        self.assertEqual(sorted(x["valid"] for x in rs), [False, False, True])

    def test_non_vlm_rows_are_exactly_as_before(self):
        s = spec("nominal", 960000)
        for res in (result(), vres(), vres(loaded=False, load_error="OOM")):   # a stray record never matters there
            row = lanes.build_row(s, res, {"attempts": 1})
            self.assertNotIn("look", row)
            self.assertTrue(row["valid"])
        self.assertEqual(lanes.look_problem(s, vres(load_error="x")), None)
        self.assertEqual(RD.look_counts([lanes.build_row(s, result(), {})]), {})

    def test_mujoco_cells_are_not_held_to_it(self):
        v = vspec("nominal", 960000)
        r = {**vres(loaded=None), "backend": "mujoco"}
        r["hook_results"]["crystal"]["vlm"]["load_error"] = None
        self.assertIsNone(lanes.look_problem(v, r))

    def test_launch_script_starts_the_look_server_only_for_vlm_lanes(self):
        base = {"name": "jh-x-001", "run": "~/jh/runs/x/jh-x-001", "port": 8211, "l2_on": False,
                "lab_commit": "cb81121", "src_content": "cabcdef12", "expected_per_h": 12.0, "episode_timeout": 1800,
                "env": "true"}
        plain = lanes.launch_script({**base, "specs": [spec("nominal", 960000)]})
        self.assertNotIn("lookserve", plain)
        self.assertEqual(lanes.JobRun._look_lane([spec("nominal", 960000)]), {})
        sp = [vspec("nominal", 960000), vspec("nominal", 960001)]
        extra = lanes.JobRun._look_lane(sp)
        self.assertEqual(len(extra["look"]), 1)                 # one server per base, the adapter registered once
        s = lanes.launch_script({**base, "specs": sp, **extra})
        self.assertIn("python -u -m floor.lookserve ensure --base /home/ubuntu/jh/vlm/bff7c59a/x", s)
        self.assertIn(f"--adapter-sha {'a' * 64} --px 256", s)
        self.assertLess(s.index("lookserve ensure"), s.index("learning.eval.batch"))
        self.assertEqual(s.replace(lanes.look_lines(extra["look"]), ""), lanes.launch_script({**base, "specs": sp}))


class Diagnostics(unittest.TestCase):
    def test_look_skill_findings(self):
        import importlib.util
        spec_ = importlib.util.spec_from_file_location("diag_look", Path(__file__).resolve().parents[2] / "pack" / "diagnostics.py")
        D = importlib.util.module_from_spec(spec_)
        spec_.loader.exec_module(D)
        run = Path(tempfile.mkdtemp(prefix="jh-look-"))
        try:
            ev = [{"event": "arm-complete", "gen": 1, "candidate": "g1-v", "split": "dev", "phase": "dev-off",
                   "backend": "isaac", "look_cells": 4, "look_loaded": 3, "look_invalid": 1, "look_lost_attempts": 3},
                  {"event": "arm-complete", "gen": 1, "candidate": "g1-v", "split": "guard", "phase": "guard-off",
                   "backend": "isaac", "look_cells": 4, "look_loaded": 4, "look_invalid": 0, "look_lost_attempts": 1},
                  {"event": "arm-complete", "gen": 1, "candidate": "g0-seed", "split": "dev", "phase": "dev-off",
                   "backend": "isaac", "n": 4, "valid": 4}]
            (run / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in ev))
            (run / "rounds" / "g1-v" / "arms").mkdir(parents=True)
            ok = {"scenario": "P4a/a/reg", "seed": 1, "valid": True, "look": {"loaded": True, "problem": None}}
            silent = {"scenario": "P4a/b/reg", "seed": 2, "valid": True, "look": {"loaded": False, "problem": None}}
            (run / "rounds" / "g1-v" / "arms" / "dev-off.json").write_text(json.dumps([ok, silent]))
            (run / "rounds" / "g1-v" / "arms" / "guard-off.json").write_text(json.dumps([ok]))
            f = sorted((x["severity"], x["arm"]) for x in D.look_findings(run, 1))
            self.assertEqual(f, [("critical", "g1-v:dev-off"), ("info", "g1:g1-v:guard:guard-off:isaac"),
                                 ("warning", "g1:g1-v:dev:dev-off:isaac")])
        finally:
            shutil.rmtree(run, ignore_errors=True)


class StopSurvivors(unittest.TestCase):
    """The night's cutoff (D42) stops a lane by its recorded leader pid. GNU `timeout` moves itself into its own process
    group, so killpg(leader) left `timeout <batch>` and the batch running: the batch booted a new server and ran the
    lane's next cell (D67's smoke). STOP now also signals every process of the lane's session below its leader."""

    def test_timeout_children_are_stopped(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            home = tmp / "home"
            (home / "jane-lanes/jh-x-001").mkdir(parents=True)
            run = home / "jh/runs/jh-x/jh-x-001"
            (run / "servers").mkdir(parents=True)
            script = tmp / "lane.sh"     # the lane's shape: `timeout N <batch> &` under a setsid leader
            script.write_text("#!/bin/bash\ntimeout 60 bash -c 'sleep 50 & wait' &\nwait\n")
            lead = subprocess.Popen(["bash", str(script)], start_new_session=True)
            (home / "jane-lanes/jh-x-001/pid").write_text(str(lead.pid))
            deadline = time.time() + 10
            kids = []
            while time.time() < deadline:
                kids = [int(p) for p in os.listdir("/proc") if p.isdigit() and _sid(int(p)) == lead.pid and int(p) != lead.pid]
                if len(kids) >= 3:
                    break
                time.sleep(0.1)
            self.assertGreaterEqual(len(kids), 3, kids)          # timeout, bash -c, sleep
            self.assertTrue(any(os.getpgid(k) != lead.pid for k in kids))   # timeout left the leader's group
            env = {**os.environ, "HOME": str(home)}
            out = subprocess.run([sys.executable, "-"], input=lanes.STOP.replace("QJSON", repr(json.dumps(
                {"jh-x-001": "~/jh/runs/jh-x/jh-x-001"}))), capture_output=True, text=True, env=env, timeout=60).stdout
            res = json.loads(out.split("JHSTOP=", 1)[1])
            self.assertIn(lead.pid, res["signalled"])
            self.assertEqual(sorted(res["tree"]), sorted(kids))
            lead.wait(timeout=10)
            time.sleep(0.3)
            alive = [k for k in kids if _alive(k)]
            self.assertEqual(alive, [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_box_service_in_its_own_session_is_left_alone(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            home = tmp / "home"
            (home / "jane-lanes/jh-x-001").mkdir(parents=True)
            (home / "jh/runs/jh-x/jh-x-001").mkdir(parents=True)
            script = tmp / "lane.sh"     # the lane starts a detached service (its own session), like lookserve ensure
            script.write_text("#!/bin/bash\nsetsid sleep 40 &\necho $! > %s/svc\nsleep 40 &\nwait\n" % tmp)
            lead = subprocess.Popen(["bash", str(script)], start_new_session=True)
            (home / "jane-lanes/jh-x-001/pid").write_text(str(lead.pid))
            for _ in range(100):
                if (tmp / "svc").exists() and (tmp / "svc").read_text().strip():
                    break
                time.sleep(0.05)
            time.sleep(0.3)
            svc = int((tmp / "svc").read_text())
            env = {**os.environ, "HOME": str(home)}
            subprocess.run([sys.executable, "-"], input=lanes.STOP.replace("QJSON", repr(json.dumps(
                {"jh-x-001": "~/jh/runs/jh-x/jh-x-001"}))), capture_output=True, text=True, env=env, timeout=60)
            lead.wait(timeout=10)
            self.assertTrue(_alive(svc))
            os.kill(svc, 15)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def _stat(pid):
    with open(f"/proc/{pid}/stat") as f:
        return f.read()


def _sid(pid):
    try:
        s = _stat(pid)
        return int(s[s.rindex(")") + 2:].split()[3])
    except Exception:  # noqa: BLE001
        return None


def _alive(pid):
    try:
        s = _stat(pid)
        return s[s.rindex(")") + 2] != "Z"
    except Exception:  # noqa: BLE001
        return False


if __name__ == "__main__":
    unittest.main()
