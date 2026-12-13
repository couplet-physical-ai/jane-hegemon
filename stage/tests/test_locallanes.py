"""stage/locallanes.py (JH_LANES=local): rows in job order, installs, retries, resume, the machine-wide slot pool, the job
bounds and refusals, with a stand-in episode script (no MuJoCo). Stdlib only."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from stage import exam as X
from stage import locallanes as LL

EPISODE = r'''
import json, os, sys, time
from pathlib import Path
spec = json.loads(Path(sys.argv[sys.argv.index("--spec") + 1]).read_text())
out = Path(spec["out"])
log = Path(os.environ["LL_TEST_LOG"])
with open(log, "a") as f:
    f.write(json.dumps({"cell": out.name, "t0": time.time(), "pid": os.getpid()}) + "\n")
mode = (spec.get("jh") or {}).get("mode", "ok")
marker = out.parent / (out.name + ".seen")
if mode == "sleep":
    time.sleep(60)
if mode == "flaky" and not marker.exists():
    marker.write_text("1")
    (out / "result.json").write_text(json.dumps({"valid": False, "invalid_reason": "server lost", "backend": "mujoco"}))
    sys.exit(0)
if mode == "crash":
    sys.exit(3)
time.sleep(float(os.environ.get("LL_TEST_SLEEP", "0")))
res = {"valid": True, "success_referee": mode != "fail", "success_referee_strict": mode != "fail", "backend": "mujoco",
       "wall_s": 1.0, "failure_mode": None if mode != "fail" else "dropped",
       "spec_seen": {"expect_scene_sha256": spec.get("expect_scene_sha256"), "out": spec["out"],
                     "transport": [k for k in ("target", "stage", "server_env") if k in spec]}}
(out / "result.json").write_text(json.dumps(res))
with open(log, "a") as f:
    f.write(json.dumps({"cell": out.name, "t1": time.time()}) + "\n")
'''


def spec(seed: int, mode: str = "ok", lib: str = "jhlib_00000000", scen: str = "P4a/nominal/reg", rep: int = 0) -> dict:
    return {"task": "P4a", "policy": "scripted", "seed": seed, "cell_key": X.cell_key(scen, seed),
            "target": "isaac", "server_env": {"X": "1"},
            "jh": {"scenario": scen, "rep": rep, "phase": "dev-off", "mode": mode},
            "floor": {"scenario": scen, "realtime": {"on": False}},
            "crystal": {"library": f"{lib}.library.r1", "l2": "off"}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="locallanes-"))
        self.home = self.tmp / "box"
        self.slots = self.tmp / "slots"
        self.slots.mkdir()
        self.script = self.tmp / "episode.py"
        self.script.write_text(EPISODE)
        self.log = self.tmp / "episodes.jsonl"
        self.lib = self.tmp / "lib"
        (self.lib / "library").mkdir(parents=True)
        (self.lib / "models").mkdir()
        (self.lib / "library" / "r1.py").write_text("X = 1\n")
        self.prefix = f"jhlib_{X.files_sha(self.lib)}"
        self.harness = self.tmp / "harness"
        (self.harness / "skills" / "realtime").mkdir(parents=True)
        (self.harness / "settings.json").write_text("{}\n")
        (self.harness / "skills" / "realtime" / "SKILL.md").write_text("realtime\n")
        self.env = mock.patch.dict(os.environ, {"LL_TEST_LOG": str(self.log), "JH_LAB_DIR": str(self.tmp / "lab"),
                                                "LL_TEST_SLEEP": "0", "MUJOCO_GL": "egl"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def job(self, cells: list[dict], **kw) -> dict:
        return {"id": "demo-1-cand-dev-off", "run_dir": str(self.tmp / "run"), "phase": "dev-off", "l2_on": False,
                "cells": cells, "out_dir": str(self.tmp / "out"), "events_path": str(self.tmp / "events.jsonl"),
                "candidate": "c1", "split": "dev", "max_attempts": 2, "library_pkg": str(self.lib),
                "harness_dir": str(self.harness), "backend": "mujoco", "scene_sha256": "f" * 64, **kw}

    def run_job(self, job: dict, n: int = 2) -> list[dict]:
        return LL.run_job(job, n_lanes=n, episode_argv=[sys.executable, str(self.script)],
                          slots=LL.Slots(n, self.slots), home=self.home)

    def episodes(self) -> list[dict]:
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []

    def events(self) -> list[dict]:
        p = self.tmp / "events.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


class TestRun(Base):
    def test_rows_in_job_order_installs_specs_and_events(self):
        cells = [spec(960002, "fail", self.prefix), spec(960000, "ok", self.prefix), spec(960001, "ok", self.prefix)]
        rows = self.run_job(self.job(cells))
        self.assertEqual([r["seed"] for r in rows], [960002, 960000, 960001])
        self.assertEqual([r["valid"] for r in rows], [True, True, True])
        self.assertEqual([r["success"] for r in rows], [False, True, True])
        self.assertTrue(all(r["backend"] == "mujoco" and r["box"] == "local" and r["usd"] == 0.0 for r in rows))
        self.assertTrue(all(r["attempts"] == 1 for r in rows))
        lib = self.home / "jh" / "libs" / self.prefix
        self.assertTrue((lib / "__init__.py").is_file() and (lib / "library" / "r1.py").is_file())
        hs = X.harness_sha8(self.harness)
        self.assertTrue((self.home / "jh" / "harness" / hs / "skills" / "realtime" / "SKILL.md").is_file())
        res = json.loads((self.tmp / "out" / cells[1]["cell_key"] / "result.json").read_text())
        self.assertEqual(res["spec_seen"]["expect_scene_sha256"], "f" * 64)
        self.assertEqual(res["spec_seen"]["out"], str((self.tmp / "out" / cells[1]["cell_key"]).resolve()))
        self.assertEqual(res["spec_seen"]["transport"], [], "the Isaac transport is dropped (sim.parity.jane.lane_spec)")
        evs = self.events()
        self.assertEqual(sorted(e["event"] for e in evs), ["shift-scored"] * 3 + ["shift-started"] * 3)
        sc = [e for e in evs if e["event"] == "shift-scored"]
        self.assertTrue(all(e["backend"] == "mujoco" and e["box"] == "local" and e["lane"].startswith("local-")
                            and e["candidate"] == "c1" and e["split"] == "dev" for e in sc))
        self.assertEqual(len({e["id"] for e in evs}), 6)

    def test_an_invalid_attempt_is_retried_once_in_a_fresh_dir(self):
        cells = [spec(960000, "flaky", self.prefix), spec(960001, "crash", self.prefix)]
        rows = self.run_job(self.job(cells))
        self.assertTrue(rows[0]["valid"])
        self.assertEqual(rows[0]["attempts"], 2)
        self.assertFalse(rows[1]["valid"])
        self.assertEqual(rows[1]["attempts"], 2)
        self.assertIn("no result (rc=3", rows[1]["invalid_reason"])
        aside = self.tmp / "out" / "_attempts"
        self.assertTrue((aside / f"{cells[0]['cell_key']}.a1" / "result.json").is_file())
        self.assertTrue((aside / f"{cells[1]['cell_key']}.a1").is_dir())
        self.assertEqual(len([e for e in self.episodes() if "t0" in e]), 4)

    def test_resume_reads_finished_cells_and_runs_only_the_rest(self):
        cells = [spec(960000, "ok", self.prefix), spec(960001, "flaky", self.prefix)]
        first = self.run_job(self.job(cells))
        n = len([e for e in self.episodes() if "t0" in e])
        again = self.run_job(self.job(cells))
        self.assertEqual(len([e for e in self.episodes() if "t0" in e]), n, "nothing ran again")
        self.assertEqual([(r["valid"], r["attempts"]) for r in again], [(r["valid"], r["attempts"]) for r in first])
        # a cell whose dir has no result.json (a crash mid-episode) runs again, in a clean dir
        shutil.rmtree(self.tmp / "out" / cells[0]["cell_key"])
        (self.tmp / "out" / cells[0]["cell_key"]).mkdir()
        (self.tmp / "out" / cells[0]["cell_key"] / "episode.log").write_text("half\n")
        third = self.run_job(self.job(cells))
        self.assertEqual(len([e for e in self.episodes() if "t0" in e]), n + 1)
        self.assertTrue(third[0]["valid"])

    def test_the_slot_pool_bounds_concurrency_across_jobs(self):
        os.environ["LL_TEST_SLEEP"] = "0.6"
        import threading
        a = [spec(960000 + i, "ok", self.prefix) for i in range(3)]
        b = [spec(961000 + i, "ok", self.prefix, rep=i) for i in range(3)]
        out: dict = {}
        jb = {**self.job(b), "id": "other", "out_dir": str(self.tmp / "out-b")}
        t = threading.Thread(target=lambda: out.setdefault("b", self.run_job(jb, n=2)))
        t.start()
        out["a"] = self.run_job(self.job(a), n=2)
        t.join(60)
        self.assertTrue(all(r["valid"] for r in out["a"] + out["b"]))
        spans = {}
        for e in self.episodes():
            spans.setdefault(e["cell"], {}).update({k: v for k, v in e.items() if k in ("t0", "t1")})
        edges = sorted([(s["t0"], 1) for s in spans.values()] + [(s["t1"], -1) for s in spans.values()])
        live = peak = 0
        for _, d in edges:
            live += d
            peak = max(peak, live)
        self.assertLessEqual(peak, 2, "two jobs, two machine-wide slots")
        self.assertEqual(len(spans), 6)

    def test_job_timeout_cuts_unfinished_cells(self):
        cells = [spec(960000, "sleep", self.prefix), spec(960001, "sleep", self.prefix), spec(960002, "sleep", self.prefix)]
        t0 = time.time()
        rows = self.run_job(self.job(cells, timeout_s=2), n=2)
        self.assertLess(time.time() - t0, 30)
        self.assertEqual([r["valid"] for r in rows], [False] * 3)
        self.assertTrue(all(r.get("cutoff") and r["invalid_reason"] == "job timeout" for r in rows))
        self.assertEqual(len([e for e in self.episodes() if "t0" in e]), 2, "the queued cell never started")

    def test_episode_timeout_is_an_invalid_attempt(self):
        with mock.patch.dict(os.environ, {"JH_LOCAL_EPISODE_TIMEOUT_S": "1"}):
            rows = self.run_job(self.job([spec(960000, "sleep", self.prefix)], max_attempts=1))
        self.assertFalse(rows[0]["valid"])
        self.assertIn("timeout", rows[0]["invalid_reason"])

    def test_exclude_makes_rows_without_running(self):
        cells = [spec(960000, "ok", self.prefix), spec(960001, "ok", self.prefix)]
        rows = self.run_job(self.job(cells, exclude=[cells[1]["cell_key"]]))
        self.assertTrue(rows[0]["valid"])
        self.assertTrue(rows[1]["excluded"] and not rows[1]["valid"])
        self.assertEqual(len([e for e in self.episodes() if "t0" in e]), 1)


class TestReuse(Base):
    def test_identical_episodes_are_served_once_run_and_labels_do_not_matter(self):
        stage = self.tmp / "stage"
        with mock.patch.dict(os.environ, {"JH_LOCAL_REUSE": "1", "JH_STAGE_DIR": str(stage)}):
            a = [spec(960000, "ok", self.prefix), spec(960001, "fail", self.prefix)]
            first = self.run_job(self.job(a))
            n = len([e for e in self.episodes() if "t0" in e])
            b = [dict(s, jh={**s["jh"], "phase": "final-champ-dev-off"}, floor={**s["floor"], "shift_id": "x"}) for s in a]
            again = self.run_job({**self.job(b), "id": "final", "out_dir": str(self.tmp / "out-final")})
            self.assertEqual(len([e for e in self.episodes() if "t0" in e]), n, "nothing ran: both served")
            self.assertEqual([(r["valid"], r["success"]) for r in again], [(r["valid"], r["success"]) for r in first])
            self.assertTrue(all(r.get("reused_from") for r in again))
            sc = [e for e in self.events() if e["event"] == "shift-scored" and e.get("reused_from")]
            self.assertEqual(len(sc), 2)
            # another seed (or another library) is another episode
            c = [spec(960002, "ok", self.prefix)]
            self.run_job({**self.job(c), "id": "other", "out_dir": str(self.tmp / "out-c")})
            self.assertEqual(len([e for e in self.episodes() if "t0" in e]), n + 1)
            # resumed after a reuse: the row still says so
            res = self.run_job({**self.job(b), "id": "final", "out_dir": str(self.tmp / "out-final")})
            self.assertTrue(all(r.get("reused_from") for r in res))

    def test_l2_on_cells_reuse_only_with_the_scripted_model_and_never_without_the_switch(self):
        on = dict(spec(960000, "ok", self.prefix), crystal={"library": f"{self.prefix}.library.r1", "l2": "on"})
        with mock.patch.dict(os.environ, {"JH_LOCAL_REUSE": "1", "JANE_LLM_API": "openai"}):
            self.assertFalse(LL.reuse_on(on))
            self.assertTrue(LL.reuse_on(spec(960000)))
        with mock.patch.dict(os.environ, {"JH_LOCAL_REUSE": "1", "JANE_LLM_API": "scripted"}):
            self.assertTrue(LL.reuse_on(on))
        with mock.patch.dict(os.environ, {"JH_LOCAL_REUSE": ""}):
            self.assertFalse(LL.reuse_on(spec(960000)))
        k1 = LL.reuse_key({**spec(960000), "out": "/a"})
        self.assertEqual(k1, LL.reuse_key({**spec(960000), "out": "/b", "suite": "x"}))
        self.assertNotEqual(k1, LL.reuse_key({**spec(960000, lib="jhlib_11111111"), "out": "/a"}))


class TestRefusals(Base):
    def test_unsupported_keys_backends_and_libraries(self):
        c = [spec(960000, "ok", self.prefix)]
        for extra in ({"vla_skill": {"x": 1}}, {"blowup_check": "v2"}, {"episode_wall": "480x64"}):
            with self.assertRaises(NotImplementedError):
                self.run_job(self.job(c, **extra))
        with self.assertRaises(NotImplementedError):
            self.run_job(self.job(c, backend="isaac"))
        with self.assertRaises(RuntimeError):   # the cells import another library than the job installs
            self.run_job(self.job([spec(960000, "ok", "jhlib_deadbeef")]))
        (self.lib / "library" / "build.json").write_text("{}")
        with self.assertRaises(RuntimeError):
            LL.install_library(self.lib, self.home)

    def test_box_home_is_required_and_lanes_parse(self):
        with mock.patch.dict(os.environ, {"JH_BOX_HOME": ""}):
            with self.assertRaises(RuntimeError):
                LL.box_home()
        with mock.patch.dict(os.environ, {"JH_LOCAL_LANES": "3"}):
            self.assertEqual(LL.lanes(), 3)
        with mock.patch.dict(os.environ, {"JH_LOCAL_LANES": "0"}):
            with self.assertRaises(ValueError):
                LL.lanes()
        with mock.patch.dict(os.environ, {"JH_LANES": "local"}):
            self.assertTrue(LL.on())
        with mock.patch.dict(os.environ, {"JH_LANES": ""}):
            self.assertFalse(LL.on())

    def test_env_has_the_lab_paths_and_one_thread(self):
        env = LL.episode_env(self.tmp / "lab", self.home / "jh" / "libs")
        pp = env["PYTHONPATH"].split(os.pathsep)
        self.assertEqual(pp[1:], [str(self.tmp / "lab"), str(self.tmp / "lab" / "robots" / "vendor" / "openyam-bench"),
                                  str(self.tmp / "lab" / "robots"), str(self.home / "jh" / "libs")])
        self.assertEqual(env["MUJOCO_GL"], "egl")
        self.assertEqual(env["OMP_NUM_THREADS"] if "OMP_NUM_THREADS" not in os.environ else "1", "1")


if __name__ == "__main__":
    unittest.main()
