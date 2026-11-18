"""stage/routing.py + stage/mjlanes.py + the routed run_job (D33): per-cell backend routing for lineage 3+, MuJoCo lane
ops on CPU boxes (fake fleet + fake box ops; no network, no ssh, no AWS)."""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from stage import lanes, mjlanes, routing
from stage.tests.test_lanes import FakeFleet, FakeOps, box, result, spec
from stage.tests.test_exam import fake_plan, FAM

REPO = Path(__file__).resolve().parents[2]
SHA = "4ef1f048297e1a88fb822ae4eee624bf374ff874404518f6aa472d80989596dc"
KEY = {"stack": "jane", "mujoco": "gate", "scene_sha256": SHA}
GATE = {"nominal", "v1:different_ball", "v1:friction_low", "v1:distractors_near", "v1:nudge_boat", "v2:stall_short",
        "v2:stall_long", "v2:missing_object"}          # sim/parity/jane/GATE-n20.md: the 8 that pass
ISAAC_ONLY = ("target", "stage", "out", "server_env", "server_script")


def exam_file(name: str) -> dict:
    return json.loads((REPO / "pack" / name).read_text())


def lineage3() -> dict:
    return {**exam_file("exams/lineage-2.json"), "routing": dict(KEY)}


def cpu_box(i, fit=16):
    return {"id": f"i-c{i}", "ip": f"10.0.1.{i}", "name": f"jh-jh-mj-{i}", "type": "c7i.8xlarge", "region": "us-east-2",
            "usd_h": 0.31, "lanes_fit": fit, "lanes_ours": 0, "starved": False, "role": "own"}


def isaac_spec(cond, seed, profile="reg", l2="off"):
    s = spec(cond, seed, profile)
    s["crystal"]["l2"] = l2
    s.update(target="ws://127.0.0.1:8900", stage="/tmp/stage.usda", server_env={"X": "1"}, server_script="srv.sh")
    return s


class FakeMjOps(FakeOps):
    """FakeOps (one cell per probe) that launches through the real MuJoCo lane transform and script."""

    def __init__(self, clock, sha=SHA, **kw):
        super().__init__(clock, **kw)
        self.sha = sha
        self.mj_lanes: list[dict] = []
        self.scripts: list[str] = []

    def gpu(self, box_id):
        return None

    def launch(self, b, lane):
        ml = mjlanes.mj_lane(lane, self.sha)
        script = lanes.launch_script(ml)
        self.mj_lanes.append(ml)
        self.scripts.append(script)
        return super().launch(b, lane)


class RoutingPure(unittest.TestCase):
    def test_check(self):
        self.assertIsNone(routing.check(None))
        self.assertEqual(routing.check(KEY), KEY)
        for bad in ({**KEY, "extra": 1}, {**KEY, "stack": "scripted"}, {**KEY, "mujoco": "all"},
                    {**KEY, "scene_sha256": "4ef1"}, {"stack": "jane", "mujoco": "gate"}, ["jane"]):
            with self.subTest(bad=bad), self.assertRaises(routing.RoutingError):
                routing.check(bad)

    def test_lineage1_and_2_exams_route_everything_to_isaac(self):
        for name in ("exam.json", "exams/lineage-2.json"):
            ex = exam_file(name)
            self.assertNotIn("routing", ex, name)
            t = routing.table(ex)
            self.assertEqual(len(t), 42)
            self.assertEqual({v for r in t.values() for v in r.values()}, {"isaac"}, name)

    def test_lineage3_key_routes_exactly_the_gate_set_l2_off(self):
        t = routing.table(lineage3())
        off = {s for s, r in t.items() if r["off"] == "mujoco"}
        self.assertEqual(off, {f"P4a/{c}/{p}" for c in GATE for p in ("reg", "hard")})
        self.assertEqual({r["on"] for r in t.values()}, {"isaac"})          # L2 on (day, dev-on): always Isaac
        for c in ("v1:pose_far", "v2:pose_far", "v2:cart_parked_badly", "v1:light_change", "v2:hand_block_path"):
            self.assertEqual(t[f"P4a/{c}/reg"]["off"], "isaac", c)

    def test_route_reads_only_the_real_scenario_and_l2(self):
        rng = random.Random(7)
        for cond in ("nominal", "v1:pose_far", "v2:stall_long", "v1:camera_noise"):
            for l2 in ("off", "on"):
                s = isaac_spec(cond, 960001, "hard", l2)
                want = routing.backend_for(s, KEY)
                for _ in range(20):          # everything but floor.scenario and crystal.l2 is noise to the router
                    t = json.loads(json.dumps(s))
                    t["seed"] = rng.randint(940100, 979999)
                    t["crystal"]["library"] = f"jhlib_{rng.getrandbits(32):08x}.library.r{rng.randint(1, 9)}"
                    t["floor"].update(phase=rng.choice(["dev-off", "rehearse", "g3-x-off"]), cell_seed=t["seed"])
                    t["jh"].update(scenario=f"H{rng.randint(1, 9)}-{rng.getrandbits(32):08x}", candidate=str(rng.random()),
                                   library_pkg="/x", harness_sha8="abcd1234")
                    t["cell_key"] = "k"
                    self.assertEqual(routing.backend_for(t, KEY), want)
                self.assertEqual(routing.backend_for(s, None), "isaac")

    def test_a_token_is_never_routed(self):
        with self.assertRaises(routing.RoutingError):
            routing.route_scenario("H1-abcd1234", False, KEY)


class RoutingCompiled(unittest.TestCase):
    """Real compile_cells (plan builder faked): both arms of every comparison route each cell identically."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-route-"))
        self.lab = self.tmp / "lab"
        (self.lab / "learning/chaos/v2").mkdir(parents=True)
        cells = [{"family": f, "scenario": s, "task": "P4a", "seeds": [910000]} for s, f in FAM.items()]
        (self.lab / "learning/chaos/v2/suite_cells.json").write_text(json.dumps({"meta": {}, "cells": cells}))
        self.libs = []
        for k in (1, 2):
            lib = self.tmp / f"lib{k}"
            (lib / "library").mkdir(parents=True)
            (lib / "library/__init__.py").write_text("")
            (lib / f"library/r{k}.py").write_text(f"# r{k}\n")
            self.libs.append(lib)
        self.h2 = self.tmp / "cand2"
        (self.h2 / "skills/realtime").mkdir(parents=True)
        (self.h2 / "settings.json").write_text('{"escalate": "never"}')
        (self.h2 / "skills/realtime/SKILL.md").write_text("other\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def compile(self, cells, split, phase, l2, lib, **kw):
        from stage import exam
        return exam.compile_cells(cells, split, phase, l2, library_pkg=lib, lab=self.lab, plan=fake_plan, **kw)

    def test_both_arms_route_identically(self):
        from stage import round as R
        ex = lineage3()
        scen = [f"P4a/{c}/{p}" for c in ex["conditions"] for p in ex["profiles"]]
        for split in ("dev", "guard", "train"):
            cells = [{"scenario": s, "rep": r, "seed": R.cell_seed(split, s, r, ex)} for s in scen for r in range(2)]
            for l2 in (False, True):
                a = self.compile(cells, split, "dev-off", l2, self.libs[0], candidate="g1-a")
                b = self.compile(cells, split, "g2-champ-dev-off", l2, self.libs[1], candidate="g2-b", harness_dir=self.h2)
                ra = {s["cell_key"]: routing.backend_for(s, ex["routing"]) for s in a}
                rb = {s["cell_key"]: routing.backend_for(s, ex["routing"]) for s in b}
                self.assertEqual(ra, rb, (split, l2))
                n_mj = sum(v == "mujoco" for v in ra.values())
                self.assertEqual(n_mj, 0 if l2 else 2 * 2 * len(GATE), (split, l2))
                # and the split of a job keeps the job's order within each part
                parts = routing.split(a, ex["routing"])
                self.assertEqual([s["cell_key"] for s in parts.get("mujoco", [])],
                                 [s["cell_key"] for s in a if ra[s["cell_key"]] == "mujoco"])

    def test_heldout_routes_by_the_real_scenario_and_the_lane_keeps_the_token(self):
        run = self.tmp / "run"
        (run / "heldout").mkdir(parents=True)
        rel = run / "heldout/cells.json"
        rel.write_text(json.dumps({"tokens": {"H1-abcd1234": {"scenario": "P4a/v2:stall_long/hard", "seeds": [970001]},
                                              "H2-ffff0000": {"scenario": "P4a/v1:pose_far/reg", "seeds": [970002]}}}))
        os.chmod(rel, 0o600)
        (run / "vault-release.json").write_text("{}")
        (run / "state.json").write_text(json.dumps({"finalStarted": "2026-11-17T00:00:00Z"}))
        cells = [{"scenario": "H1-abcd1234", "seed": 970001, "rep": 0}, {"scenario": "H2-ffff0000", "seed": 970002, "rep": 0}]
        specs = self.compile(cells, "heldout", "g7-final", False, self.libs[0], release=rel)
        self.assertEqual([routing.backend_for(s, KEY) for s in specs], ["mujoco", "isaac"])
        ls = mjlanes.lane_spec(specs[0], SHA)
        self.assertEqual(ls["jh"]["scenario"], "H1-abcd1234")              # rows / events keep the token
        self.assertEqual(set(ls) - set(specs[0]), {"expect_scene_sha256"})  # nothing new but the scene pin
        self.assertEqual(ls["floor"], specs[0]["floor"])                   # the box gets exactly what Isaac's would


class RoutedJobs(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-routed-"))
        self.old_env = {k: os.environ.get(k) for k in ("FLEET_DIR", "JH_STAGE_DIR", "JH_GEN", "JH_EXAM_DIGEST")}
        os.environ["FLEET_DIR"] = str(self.tmp / "fleet")
        os.environ["JH_STAGE_DIR"] = str(self.tmp / "stage")
        self.t = [1_800_000_000.0]
        self.old_cpl = lanes.CELLS_PER_LANE
        lanes.CELLS_PER_LANE = 1

    def tearDown(self):
        lanes.CELLS_PER_LANE = self.old_cpl
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def clock(self):
        return self.t[0]

    def tick(self, s):
        self.t[0] += 60

    def job(self, cells, jid="lineage-3-c1-dev-off-abc", l2=False, **kw):
        return {"id": jid, "run_dir": str(self.tmp / "run"), "phase": "dev-off", "l2_on": l2, "cells": cells,
                "out_dir": str(self.tmp / "out" / jid), "events_path": str(self.tmp / "run" / "events.jsonl"),
                "candidate": "c1", "split": "dev", "max_attempts": 2, "lab_commit": "cb81121", **kw}

    def events(self):
        p = self.tmp / "run" / "events.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def test_mixed_job_splits_and_merges_rows_in_cell_order(self):
        conds = [("nominal", "reg"), ("v1:pose_far", "reg"), ("v2:stall_short", "hard"), ("v1:light_change", "reg"),
                 ("nominal", "hard"), ("v2:cart_parked_badly", "reg"), ("v1:different_ball", "hard"), ("v2:pose_far", "hard")]
        cells = [isaac_spec(c, 960000 + i, p) for i, (c, p) in enumerate(conds)]
        want = ["mujoco", "isaac", "mujoco", "isaac", "mujoco", "isaac", "mujoco", "isaac"]
        bad = cells[2]["cell_key"]           # one MuJoCo cell invalid once: retried on the MuJoCo side
        iops, mops = FakeOps(self.clock), FakeMjOps(self.clock, results={bad: [result(valid=False, why="no result (rc=124)"),
                                                                             result()]})
        mops.results.update({c["cell_key"]: [{**result(llm=0, rt=0, rt_usd=0.0), "backend": "mujoco"}] for c in cells
                             if c["cell_key"] != bad})
        job = self.job(cells, routing=dict(KEY))
        rows = lanes.run_job(job, fleet=FakeFleet([box(1, 4)]), ops=iops, sleep=self.tick, now=self.clock,
                             mujoco=(FakeFleet([cpu_box(1), cpu_box(2)]), mops))
        self.assertEqual([r["cell_key"] for r in rows], [c["cell_key"] for c in cells])     # job order
        self.assertEqual([r["backend"] for r in rows], want)
        self.assertTrue(all(r["valid"] for r in rows))
        self.assertEqual(rows[2]["attempts"], 2)
        mj_keys = {k for _, _, ks, _ in mops.launched for k in ks}
        is_keys = {k for _, _, ks, _ in iops.launched for k in ks}
        self.assertEqual(mj_keys, {c["cell_key"] for c, w in zip(cells, want) if w == "mujoco"})
        self.assertEqual(is_keys, {c["cell_key"] for c, w in zip(cells, want) if w == "isaac"})
        self.assertTrue({b for _, b, _, _ in mops.launched} <= {"i-c1", "i-c2"})
        self.assertEqual({b for _, b, _, _ in iops.launched}, {"i-1"})
        # the MuJoCo lanes ran the gate's spec derivation: no Isaac transport, the scene pinned, L2 off, same hook
        for ml, script in zip(mops.mj_lanes, mops.scripts):
            for s in ml["specs"]:
                self.assertFalse(set(s) & set(ISAAC_ONLY))
                self.assertEqual(s["expect_scene_sha256"], SHA)
                self.assertEqual(s["crystal"]["l2"], "off")
                self.assertEqual(s["hooks"], ["floor.hook:make_hook"])
            self.assertIn("-m sim.mujoco.batch --plan", script)
            self.assertNotIn("learning.eval.batch", script)
            self.assertIn("MUJOCO_GL=osmesa", script)
            self.assertIn('/spec.in.json"', script)
            self.assertNotIn("/dev/shm/jh_env_" + ml["name"] + "; set +a", script)   # no keys ever
        # events: backend per shift
        ev = [e for e in self.events() if e["event"] == "shift-scored" and e.get("valid")]
        self.assertEqual({e["cell_key"]: e["backend"] for e in ev}, {c["cell_key"]: w for c, w in zip(cells, want)})
        self.assertEqual(len({e["shift"] for e in ev}), len(ev))
        # two parts, two state dirs, two lane prefixes, every reservation released
        out = Path(job["out_dir"])
        self.assertTrue((out / "_lanes" / "state.json").exists() and (out / "_lanes-mujoco" / "state.json").exists())
        self.assertNotEqual(lanes.lane_prefix(job["id"]), lanes.lane_prefix(job["id"] + "-mj"))
        self.assertTrue(all(n.startswith(lanes.lane_prefix(job["id"] + "-mj")) for n, _, _, _ in mops.launched))
        self.assertEqual(lanes.Ledger().snapshot()[0]["lanes"], {})
        # resumable: the same job again re-runs nothing
        n_i, n_m = len(iops.launched), len(mops.launched)
        again = lanes.run_job(job, fleet=FakeFleet([box(1, 4)]), ops=iops, sleep=self.tick, now=self.clock,
                              mujoco=(FakeFleet([cpu_box(1)]), mops))
        self.assertEqual((len(iops.launched), len(mops.launched)), (n_i, n_m))
        self.assertEqual([r["backend"] for r in again], want)

    def test_l2_on_job_never_reaches_mujoco(self):
        cells = [isaac_spec(c, 960000 + i, l2="on") for i, c in enumerate(["nominal", "v2:stall_short", "v1:friction_low"])]
        iops = FakeOps(self.clock)
        with mock.patch.object(lanes, "_mujoco_pair", side_effect=AssertionError("MuJoCo ops for an L2-on job")):
            rows = lanes.run_job(self.job(cells, l2=True, routing=dict(KEY)), fleet=FakeFleet([box(1, 4)]), ops=iops,
                                 sleep=self.tick, now=self.clock)
        self.assertEqual([r["backend"] for r in rows], ["isaac"] * 3)
        self.assertTrue(all(l2 for *_, l2 in iops.launched))

    def test_lineage2_job_never_builds_mujoco_lanes(self):
        cells = [isaac_spec(c, 960000 + i) for i, c in enumerate(sorted(GATE))]   # all gate conditions, L2 off
        iops = FakeOps(self.clock)
        job = self.job(cells)
        self.assertNotIn("routing", job)
        with mock.patch.object(lanes, "_mujoco_pair", side_effect=AssertionError("MuJoCo ops without routing")):
            rows = lanes.run_job(job, fleet=FakeFleet([box(1, 8)]), ops=iops, sleep=self.tick, now=self.clock)
        self.assertEqual([r["backend"] for r in rows], ["isaac"] * len(cells))
        self.assertTrue((Path(job["out_dir"]) / "_lanes" / "state.json").exists())
        self.assertFalse((Path(job["out_dir"]) / "_lanes-mujoco").exists())
        self.assertTrue(all(n.startswith(lanes.lane_prefix(job["id"]) + "-") for n, *_ in iops.launched))

    def test_round_puts_the_exam_key_on_the_job(self):
        from stage import round as R
        seen = []

        def fake_run_job(job, **kw):
            seen.append(job)
            return []
        cells = [{"scenario": "P4a/nominal/reg", "rep": 0, "seed": 960000}]
        for ex, want in ((exam_file("exams/lineage-2.json"), None), (exam_file("exam.json"), None), (lineage3(), KEY)):
            with mock.patch.object(R, "EXAM", ex), mock.patch("stage.exam.compile_cells", return_value=[]), \
                    mock.patch("stage.lanes.run_job", side_effect=fake_run_job):
                R.run_cells(self.tmp / "run", "c1", "dev-off", "dev", cells, self.tmp / "nolib", False, None, False,
                            self.tmp / "out")
            self.assertEqual(seen[-1].get("routing"), want)
            self.assertEqual(seen[-1]["backend"], "isaac")

    def test_arm_events_per_backend(self):
        """A routed arm declares one arm-started / arm-complete per backend with that backend's cells (the console keys
        arms by phase + backend); lineages 1-2 and L2-on arms: one isaac pair, exactly as before."""
        from stage import round as R
        cells = [{"scenario": "P4a/nominal/reg", "rep": 0, "seed": 960000},
                 {"scenario": "P4a/v1:camera_noise/reg", "rep": 0, "seed": 960240},
                 {"scenario": "P4a/nominal/hard", "rep": 1, "seed": 960021}]
        cases = ((exam_file("exams/lineage-2.json"), False, [("isaac", 3)]),
                 (lineage3(), False, [("mujoco", 2), ("isaac", 1)]),
                 (lineage3(), True, [("isaac", 3)]))
        for ex, l2, want in cases:
            run = Path(tempfile.mkdtemp(dir=self.tmp))
            with mock.patch.object(R, "EXAM", ex):
                rows = R.arm(run, "c1", "dev-off", "dev", cells, run / "nolib", l2, None, True)
            self.assertEqual(len(rows), 3)
            evs = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
            started = [e for e in evs if e["event"] == "arm-started"]
            done = [e for e in evs if e["event"] == "arm-complete"]
            self.assertEqual([(e["backend"], e["n"]) for e in started], want)
            self.assertEqual([(e["backend"], e["n"]) for e in done], want)
            self.assertEqual(sum(len(e["cells"]) for e in started), 3)
            if len(want) == 2:
                self.assertEqual(started[0]["cells"], ["P4a/nominal/reg#0", "P4a/nominal/hard#1"])
                self.assertEqual(started[1]["cells"], ["P4a/v1:camera_noise/reg#0"])
            else:   # the lineage-2 event, field for field
                self.assertEqual(list(started[0]), [*(["ts"]), *[k for k in ("gen", "examDigest") if k in started[0]],
                                                    "event", "candidate", "split", "phase", "backend", "n", "cells",
                                                    "arm"])   # + the additive arm name, appended (= phase here)
                self.assertEqual(started[0]["arm"], "dev-off")
                self.assertEqual(started[0]["cells"], [f"{c['scenario']}#{c['rep']}" for c in cells])
        held = [{"scenario": "tok1", "rep": 0, "seed": 970000, "real_scenario": "P4a/nominal/reg"}]
        with mock.patch.object(R, "EXAM", lineage3()):
            self.assertEqual([(b, len(c)) for b, c in R.arm_backends(held, False)], [("mujoco", 1)])   # by the real one

    # ------------------------------------------------------------------ MuJoCo lane ops
    def test_mj_lane_refuses_l2_on(self):
        lane = {"name": "jh-x-001", "run": "~/jh/runs/jh-x/jh-x-001", "port": 8900, "l2_on": True,
                "specs": [isaac_spec("nominal", 960000, l2="on")], "lab_commit": "cb81121", "expected_per_h": 24.0,
                "episode_timeout": 3600}
        with self.assertRaises(ValueError):
            mjlanes.mj_lane(lane, SHA)
        with self.assertRaises(ValueError):
            mjlanes.mj_lane({**lane, "l2_on": False}, SHA)

    def test_mjboxops_launch_runs_the_mujoco_script_over_ssh(self):
        from stage import box as B
        sent = []

        def ssh(bx, remote, timeout, stdin):
            sent.append((bx.ip, remote, stdin))
            return 0, "LAUNCHED=4242\n", ""
        B.set_ssh_runner(ssh)
        try:
            ops = mjlanes.MjBoxOps(SHA)
            lane = {"name": "jh-x-001", "run": "~/jh/runs/jh-x/jh-x-001", "port": 8900, "l2_on": False,
                    "specs": [isaac_spec("v2:stall_short", 960800, "hard")], "lab_commit": "cb81121",
                    "expected_per_h": 24.0, "episode_timeout": 3600}
            with mock.patch.object(mjlanes, "want_src", return_value="m0123abcd"):
                self.assertEqual(ops.launch(cpu_box(1), lane), 4242)
        finally:
            B.set_ssh_runner(None)
        (ip, remote, script), = sent
        self.assertEqual((ip, remote), ("10.0.1.1", "bash -s"))
        self.assertIn("cd $HOME/jh/srcs/m0123abcd || exit 7; export PYTHONPATH=$HOME/jh/srcs/m0123abcd:", script)
        self.assertNotIn("$HOME/jh/src:", script)
        self.assertIn("$HOME/jh/mjvenv/bin/python", script)
        self.assertIn('timeout 5100 "$PY" -u -m sim.mujoco.batch --plan "$L/plan.json" --out "$L" --lanes 1 --episode-timeout 3600 &', script)
        self.assertNotIn("isaaclab3", script)
        plan = json.loads(script.split("<<'JH_PLAN_EOF'\n", 1)[1].split("\nJH_PLAN_EOF", 1)[0])
        (ep,) = plan["episodes"]
        self.assertEqual(ep["expect_scene_sha256"], SHA)
        self.assertEqual(ep["jh"]["backend"], "mujoco")
        self.assertIsNone(ops.gpu("i-c1"))
        with self.assertRaises(ValueError):
            mjlanes.MjBoxOps("")

    def test_prepare_mj_installs_its_own_bundle_dir(self):
        """prepare_mj puts the runner's bundle in ~/jh/srcs/<m-content> (never the legacy ~/jh/src), checks it there and
        writes its record (imports, scene, render, ready) in that dir: another runner's bundle on the box is untouched."""
        from stage import box as B
        home = Path(tempfile.mkdtemp(prefix="jh-mjprep-"))
        (home / "jh").mkdir()
        sent, rsyncs = [], []

        def ssh(bx, remote, timeout, stdin):
            s = stdin or ""
            sent.append(s or remote)
            if "SETUP=" in s:
                return 0, "SETUP=4.0.1 2.15.0\n", ""
            if "MJCHECK=" in s:
                return 0, "MJCHECK=" + json.dumps({"imports": {m: "ok 0.1s" for m in mjlanes.CHECK_MODS},
                                                   "scene_sha256": SHA, "render": "ok"}) + "\n", ""
            if s.startswith("mkdir -p ~/jh/srcs/") or (remote.startswith("bash -c '") and "jh/" in remote):
                p = subprocess.run(["bash", "-s"] if remote == "bash -s" else ["bash", "-c", remote[9:-1]], input=s,
                                   capture_output=True, text=True, timeout=30,
                                   env={"HOME": str(home), "PATH": os.environ.get("PATH", "")})
                return p.returncode, p.stdout, p.stderr
            return 0, "", ""
        lab = home / "lab"
        lab.mkdir()
        (lab / ".jh-snapshot.json").write_text(json.dumps({"repo_commit": "abc"}))
        B.set_ssh_runner(ssh)
        B.set_rsync_runner(lambda argv, timeout: rsyncs.append(argv) or 0)
        try:
            with mock.patch.object(B, "build_lab", return_value=lab), \
                    mock.patch.object(B, "install_harness", return_value="h"), \
                    mock.patch.object(mjlanes, "build_mj_src",
                                      return_value=(Path(tempfile.mkdtemp()), f"m0123abcd:0123456789ab:{SHA[:12]}")):
                rep = mjlanes.prepare_mj(B.Box(id="i-c1", ip="10.0.1.1", name="jh-jh-mj-1"), "cb81121", SHA)
        finally:
            B.set_ssh_runner(None)
            B.set_rsync_runner(None)
        self.assertTrue(rep["ready"], rep.get("why"))
        self.assertNotIn("src", rep)
        dests = [a[-1] for a in rsyncs]
        self.assertTrue([d for d in dests if d.endswith(":jh/srcs/m0123abcd/")])
        self.assertFalse([d for d in dests if d.endswith(":jh/src/")])
        check = next(s for s in sent if "MJCHECK=" in s)
        self.assertIn("cd $HOME/jh/srcs/m0123abcd || exit 7", check)
        rec = json.loads((home / "jh" / "srcs" / "m0123abcd" / "IMPORTS.json").read_text())
        self.assertEqual((rec["scene_sha256"], rec["render"], rec["ready"], rec["lab_commit"]), (SHA, "ok", True, "cb81121"))
        self.assertEqual(json.loads((home / "jh" / "READY.json").read_text())["bundle"], rec["version"])

    def test_mujoco_lane_script_kills_a_wedged_episode(self):
        """The stall watchdog finds a MuJoCo episode by its spec.in.json argv (sim.mujoco.batch's `timeout ... --spec`)."""
        t = Path(tempfile.mkdtemp(prefix="jh-mjstall-"))
        L_, D = t / "run", t / "lane"
        ep = L_ / "P4a" / "nominal" / "scripted" / "s1"
        ep.mkdir(parents=True)
        D.mkdir()
        lane = mjlanes.mj_lane({"name": "jh-test-001", "run": str(L_), "port": 8900, "specs": [isaac_spec("nominal", 960000)],
                                "episode_timeout": 3600, "l2_on": False, "lab_commit": "cb81121", "expected_per_h": 24.0}, SHA)
        body = lanes.launch_script(lane).split("cat > \"$L/lane.sh\" <<'JH_LANE_EOF'\n")[1].split("JH_LANE_EOF")[0]
        body = body.replace(f"D=~/jane-lanes/{lane['name']}", f"D={D}")
        body = body.replace(mjlanes.env_prelude("cb81121"), f"PY={sys.executable}")
        fake = textwrap.dedent(f"""
            import subprocess, sys
            open("{ep}/episode.log", "w").write("start\\n")
            # like sim.mujoco.batch.run_one: `timeout -k 30 T python -u -m sim.mujoco.episode --spec <ep>/spec.in.json`
            rc = subprocess.run(["timeout", "-k", "30", "600", sys.executable, "-c", "import time; time.sleep(600)", "--spec",
                                 "{ep}/spec.in.json"]).returncode
            open("{L_}/episode_rc", "w").write(str(rc))
        """)
        (t / "fake_batch.py").write_text(fake)
        body, n = re.subn(r'"\$PY" -u -m sim\.mujoco\.batch [^&]*&', f'"$PY" {t / "fake_batch.py"} &', body)
        self.assertEqual(n, 1)
        body = body.replace(f"STALL_S={lanes.STALL_S}", "STALL_S=2").replace("while sleep 60", "while sleep 1")
        (t / "lane.sh").write_text(body)
        r = subprocess.run(["timeout", "60", "bash", str(t / "lane.sh")], capture_output=True, text=True, timeout=90)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertIn("spec.in.json", (L_ / "STALLS").read_text())
        self.assertNotEqual((L_ / "episode_rc").read_text(), "0")
        self.assertTrue((L_ / "EXIT").exists())
        shutil.rmtree(t, ignore_errors=True)

    def test_isaac_launch_script_unchanged_by_the_seam(self):
        lane = {"name": "jh-abc-001", "run": "~/jh/runs/jh-abc/jh-abc-001", "port": 8901, "l2_on": False,
                "specs": [spec("nominal", 960000)], "lab_commit": "cb81121", "expected_per_h": 12.0, "episode_timeout": 3600}
        s = lanes.launch_script(lane)
        self.assertIn('timeout 5100 python -u -m learning.eval.batch --plan "$L/plan.json" --out "$L" --lanes 1 --port0 8901 '
                      '--episode-timeout 3600 &', s)
        self.assertIn('local spec="$(dirname "$f")/spec.json"', s)
        self.assertIn("source ~/isaaclab3/env.sh", s)

    def write_fleet(self, boxes):
        fd = Path(os.environ["FLEET_DIR"])
        fd.mkdir(parents=True, exist_ok=True)
        now = self.clock()
        st = {"version": 1, "boxes": {}, "pending": {}, "campaigns": {}, "guests": {}}
        rows = []
        for bid, camp, typ in boxes:
            st["boxes"][bid] = {"id": bid, "campaign": camp, "type": typ, "state": "running", "active": True,
                                "ip": "10.0.0.9", "usd_h": 0.3, "started_at": now - 3600, "usd": 0.5}
            rows.append({"id": bid, "name": bid, "type": typ, "state": "running", "ready": True, "campaign": camp,
                         "capacity": {"lanes_fit": 16 if typ.startswith("c7") else 6, "lanes_ours": 0}})
        (fd / "state.json").write_text(json.dumps(st))
        (fd / "status.json").write_text(json.dumps({"ts": int(now), "boxes": rows}))

    def test_fleet_views_keep_classes_apart(self):
        self.write_fleet([("i-g1", "jh-l1", "g7.8xlarge"), ("i-c1", "jh-mj", "c7i.8xlarge"), ("i-c2", "jh-l1", "c7i.8xlarge"),
                          ("i-c3", "jh-parity", "c7i.8xlarge")])
        with mock.patch("time.time", return_value=self.clock()):
            self.assertEqual([b["id"] for b in lanes.FleetView(refresh=False).boxes()], ["i-g1"])
            with mock.patch.dict(os.environ, {"JH_LANE_CAMPAIGNS": "*"}):
                self.assertEqual([b["id"] for b in lanes.FleetView(refresh=False).boxes()], ["i-g1"])   # never a CPU box
            mj = mjlanes.MjFleetView(refresh=False).boxes()
        self.assertEqual([(b["id"], b["lanes_fit"]) for b in mj], [("i-c1", 16)])

    def test_autoscale_needs_the_operator_file_and_keeps_the_budget(self):
        self.write_fleet([("i-c9", "jh-mj", "c7i.8xlarge")])       # ~$0.8 spent so far (0.5 accrued + 1 h at 0.3)
        fv = mjlanes.MjFleetView(refresh=False)
        fd = Path(os.environ["FLEET_DIR"])
        with mock.patch.object(mjlanes.subprocess, "Popen") as popen:
            self.assertEqual(fv.want(12, now=self.clock()), "no-file")
            popen.assert_not_called()
            (fd / "mj-autoscale.json").write_text(json.dumps({"campaign": "jh-mj", "lanes": 16, "hours": 4,
                                                              "max_usd": 5, "max_usd_total": 5.5}))
            self.assertEqual(fv.want(12, now=self.clock()), "budget")      # 0.8 + 5 > 5.5
            popen.assert_not_called()
            (fd / "mj-autoscale.json").write_text(json.dumps({"campaign": "jh-mj", "lanes": 16, "hours": 4,
                                                              "max_usd": 5, "max_usd_total": 40}))
            popen.return_value.poll.return_value = 0
            popen.return_value.wait.return_value = 0
            popen.return_value.pid = 99
            with mock.patch.object(fv, "_refresh"):
                self.assertEqual(fv.want(12, now=self.clock()), "up")
                argv = popen.call_args[0][0]
                self.assertEqual(argv[:4], ["timeout", "2400", sys.executable, "-m"])
                self.assertEqual(argv[4:], ["fleet", "up", "--class", "cpu", "--campaign", "jh-mj", "--lanes", "16",
                                            "--hours", "4.0", "--max-usd", "5.0", "--approve"])
                self.assertEqual(fv.want(12, now=self.clock() + 60), "recent")          # one `up` per 20 min
                self.assertEqual(popen.call_count, 1)
        self.assertAlmostEqual(mjlanes.campaign_spend("jh-mj", self.clock()), 0.8, places=3)

    def test_dispatch_asks_the_mujoco_view_for_boxes(self):
        asked = []

        class Empty(FakeFleet):
            def want(self, n):
                asked.append(n)
                if len(asked) == 3:        # the box comes up on the third poll
                    self._boxes["i-c1"] = cpu_box(1)
        cells = [isaac_spec("nominal", 960000 + i) for i in range(3)]
        mops = FakeMjOps(self.clock)
        rows = lanes.run_job(self.job(cells, routing=dict(KEY)), fleet=FakeFleet([box(1, 4)]), ops=FakeOps(self.clock),
                             sleep=self.tick, now=self.clock, mujoco=(Empty([]), mops))
        self.assertEqual(asked[:3], [3, 3, 3])
        self.assertTrue(all(r["valid"] and r["backend"] == "mujoco" for r in rows))


class PackFrozen(unittest.TestCase):
    def test_routing_files_exist(self):
        """Everything pack.ts frozenFiles adds for a routed exam is in the repo (a missing file would hash as such)."""
        ex = lineage3()
        names = ["stage/routing.py", "sim/mujoco/routing.py", "sim/parity/jane/results-n20.json", "sim/mujoco/backend.py",
                 "sim/mujoco/model.py", "sim/mujoco/episode.py", "sim/mujoco/serve.py"]
        names += [f"sim/parity/results/P4a__{routing.route_name(c).replace(':', '_')}.json" for c in ex["conditions"]
                  if routing.route_scenario(f"P4a/{c}/reg", False, KEY) == "mujoco"]
        for n in names:
            self.assertTrue((REPO / n).exists(), n)


if __name__ == "__main__":
    unittest.main()
