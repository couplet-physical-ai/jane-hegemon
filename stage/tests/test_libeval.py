"""stage/libeval.py (jl C2): the cell set, arm compilation (only the library differs), interleaving, the multi-library
box check, the no-autoscale MuJoCo view, the lane round trip of prefixed cell keys and the paired scoring (no network,
no ssh, no fleet)."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import exam as X
from stage import firsttime as FT
from stage import lanes
from stage import libeval as LE
from stage import round as RD
from stage.tests import ftfakes
from stage.tests.test_exam import FAM, fake_plan
from stage.tests.test_lanes import FakeFleet, FakeOps, box

REPO = Path(__file__).resolve().parents[2]
L3 = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())


def lib_dir(root: Path, name: str) -> Path:
    d = root / name
    (d / "library").mkdir(parents=True)
    (d / "models").mkdir()
    (d / "library" / "__init__.py").write_text("")
    (d / "library" / "r1.py").write_text(f"# {name}\ndef make(sup):\n    return None\n")
    return d


class Cells(unittest.TestCase):
    def test_lineage3_c2_cells(self):
        cells = LE.make_cells(L3, 2)
        known = [c for c in cells if c["part"] == "known"]
        ft = [c for c in cells if c["part"] == "first_time"]
        self.assertEqual(len(known), 84)                      # 42 scenarios x reps 0, 1
        self.assertEqual(len({c["scenario"] for c in known}), 42)
        self.assertEqual({c["seed"] % 20 for c in known}, {4, 5})   # lineage 3's own dev offsets
        for c in known:
            self.assertEqual(c["seed"], RD.cell_seed("dev", c["scenario"], c["rep"], L3))
        self.assertEqual(ft, [{**c, "part": "first_time"} for c in FT.dev_off_cells(L3)])
        self.assertEqual(len(ft), 72)

    def test_validation_cells_sit_at_the_d41_offsets(self):
        cells = LE.make_cells(L3, 2, validation=True, ft_reps=2)
        self.assertTrue(all(FT.is_validation_offset(c["seed"]) for c in cells))
        self.assertEqual({c["seed"] % 20 for c in cells}, {16, 17})
        same = {c["scenario"]: c["seed"] for c in LE.make_cells(L3, 1)}
        for c in cells:
            if c["rep"] == 0:
                self.assertEqual(c["seed"], same[c["scenario"]] - same[c["scenario"]] % 20 + 16)


class Compile(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-libeval-"))
        self.lab = self.tmp / "lab"
        (self.lab / "learning/chaos/v2").mkdir(parents=True)
        cells = [{"family": f, "scenario": s, "task": "P4a", "seeds": [910000]} for s, f in FAM.items()]
        (self.lab / "learning/chaos/v2/suite_cells.json").write_text(json.dumps({"meta": {}, "cells": cells}))
        self.a, self.b = lib_dir(self.tmp, "a"), lib_dir(self.tmp, "b")
        self.cells = [c for c in LE.make_cells(L3, 1) if c["scenario"] in ("P4a/nominal/reg", "P4a/v2:stall_long/hard")]
        self.cells += [c for c in LE.make_cells(L3, 1) if c["part"] == "first_time"][:1]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def arm(self, lib):
        return LE.compile_arm(L3, self.cells, lib, None, lab=self.lab, plan=fake_plan, ft_base=ftfakes.fake_base_episode)

    def test_arms_differ_only_in_the_library(self):
        sa, sb = self.arm(self.a), self.arm(self.b)
        self.assertEqual(len(sa), 3)
        for x, y in zip(sa, sb):
            self.assertEqual(LE.spec_diff(x, y), ["crystal"])
            self.assertNotEqual(x["crystal"]["library"], y["crystal"]["library"])
            self.assertEqual(x["floor"]["shift_id"], y["floor"]["shift_id"])   # same candidate + phase for every arm
            self.assertEqual(x["hooks"], ["floor.escalation:make_hook"])     # lineage 3's exam_hooks
        self.assertEqual(LE.spec_diff(sa[0], {**sa[0], "out": "/x", "target": "ws://y", "floor": {**sa[0]["floor"],
                                                                                              "shift_id": "z"}}), [])
        self.assertEqual(LE.spec_diff(sa[0], {**sa[0], "params": {"seed": 1}}), ["params"])

    def test_interleave(self):
        arms = {"r1-py": self.arm(self.a), "gen-py": self.arm(self.b)}
        out = LE.interleave(arms)
        self.assertEqual(len(out), 6)
        first = [LE.split_key(s["cell_key"])[0] for s in out]
        self.assertEqual(first, ["r1-py", "gen-py", "gen-py", "r1-py", "r1-py", "gen-py"])   # rotated per cell
        k0 = arms["r1-py"][0]["cell_key"]
        self.assertEqual({s["cell_key"] for s in out[:2]}, {f"r1-py.{k0}", f"gen-py.{k0}"})
        self.assertEqual(LE.split_key(f"gen-py.{k0}"), ("gen-py", k0))
        with self.assertRaises(ValueError):
            LE.interleave({"x": arms["r1-py"], "y": arms["gen-py"][:2]})


class Ops(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-libeval-ops-"))
        self.libs = [lib_dir(self.tmp, "a"), lib_dir(self.tmp, "b")]
        self.env = {k: os.environ.get(k) for k in ("FLEET_DIR", "JH_STAGE_DIR")}
        os.environ["FLEET_DIR"] = str(self.tmp / "fleet")
        os.environ["JH_STAGE_DIR"] = str(self.tmp / "stage")

    def tearDown(self):
        for k, v in self.env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def check(self, make_ok: bool):
        class Base:
            def __init__(self):
                self.ready_calls = 0

            def ensure_ready(self, b, job, probe=None):
                self.ready_calls += 1
                return True

        ops = LE.multi_lib(Base)(self.libs)
        ops.env_for = lambda job: "PYBIN=python"
        mods = [X.library_module(p) for p in self.libs]
        res = {m: {"import": "ok 0.1s", "make": make_ok or i == 0} for i, m in enumerate(mods)}
        out = "LIBCHECK=" + json.dumps({**res, "_torch": {"torch": "2.x", "cuda": True}})
        with mock.patch("stage.box.install_library", side_effect=lambda bx, lib: X.library_module(lib).split(".")[0]) as inst, \
                mock.patch("stage.box.bash", return_value=(0, out, "")) as bash:
            b = box(1, 4)
            first = ops.ensure_ready(b, {"lab_commit": "cb81121"})
            again = ops.ensure_ready(b, {"lab_commit": "cb81121"})
        self.assertEqual(inst.call_count, 2)          # every arm's library installed, once per box
        self.assertEqual(bash.call_count, 1)          # the import check runs once per box
        self.assertEqual(first, again)
        return first, ops

    def test_every_library_installed_and_checked(self):
        ok, ops = self.check(True)
        self.assertTrue(ok)
        self.assertTrue(ops.checks["i-1"]["ok"])

    def test_a_library_without_make_keeps_the_box_out(self):
        ok, ops = self.check(False)
        self.assertFalse(ok)
        self.assertFalse(ops.checks["i-1"]["ok"])

    def device_check(self, rust_log: list[str] | None, gate: str = "strict", cuda: bool = True):
        self.n = getattr(self, "n", 0) + 1
        rs = lib_dir(self.tmp, f"rs{self.n}")
        (rs / "library" / "jl_py.abi3.so").write_bytes(b"\x7fELF")
        arms = {"py": self.libs[0], "rs": rs}

        class Base:
            def ensure_ready(self, b, job, probe=None):
                return True

        ops = LE.multi_lib(Base)(arms, device_gate=gate)
        ops.env_for = lambda job: "PYBIN=python"
        self.assertEqual(ops.compiled, {"py": False, "rs": True})
        mods = {a: X.library_module(p) for a, p in arms.items()}
        res = {m: {"import": "ok", "make": True, "log": (rust_log or []) if a == "rs" else []} for a, m in mods.items()}
        out = "LIBCHECK=" + json.dumps({**res, "_torch": {"torch": "2.x", "cuda": cuda}})
        with mock.patch("stage.box.install_library", side_effect=lambda bx, lib: X.library_module(lib).split(".")[0]), \
                mock.patch("stage.box.bash", return_value=(0, out, "")):
            ok = ops.ensure_ready(box(1, 4), {"lab_commit": "cb81121"})
        return ok, ops.checks["i-1"]

    def test_device_gate_m19(self):
        ok, c = self.device_check(["jane_lib INFO hand checker on gpu NVIDIA RTX (12 MB of weights)"])
        self.assertTrue(ok)
        self.assertEqual(c["devices"], {"py": "gpu", "rs": "gpu"})
        ok, c = self.device_check(["jane_lib WARNING hand checker on cpu, 8 threads (gpu unavailable: no CUDA driver)"])
        self.assertFalse(ok)                                   # torch would use CUDA, the Rust checker the CPU
        self.assertIn("M19", c["err"])
        ok, c = self.device_check(["jane_lib WARNING hand checker on cpu, 8 threads (gpu unavailable: x)"], cuda=False)
        self.assertTrue(ok)                                    # a CPU box: both on the CPU
        ok, c = self.device_check([])                          # the compiled library says nothing: unknown
        self.assertFalse(ok)
        self.assertEqual(c["devices"]["rs"], "unknown")
        self.assertEqual(LE.stats_class({"device": "gpu NVIDIA (42 MB)"}), "gpu")
        self.assertEqual(LE.stats_class({"device": "cuda"}), "gpu")
        self.assertEqual(LE.stats_class({"device": "cpu, 2 threads"}), "cpu")
        self.assertIsNone(LE.stats_class(None))
        self.assertEqual(LE.box_devices({"m": {"log": [], "checker_stats": {"device": "gpu X"}}, "_torch": {"cuda": True}},
                                        {"rs": "m"}, {"rs": True}), {"rs": "gpu"})   # a compiled library silent at make
        ok, c = self.device_check([], gate="record")           # record: run, but say so
        self.assertTrue(ok)
        self.assertFalse(c["devices_agree"])

    def test_lanes_export_the_pinned_checker_settings(self):
        from stage import mjlanes
        from stage.tests.test_lanes import spec
        lane = {"name": "jh-abc-001", "run": "~/jh/runs/jh-abc/jh-abc-001", "port": 8901, "l2_on": False,
                "specs": [spec("nominal", 960000)], "lab_commit": "cb81121", "expected_per_h": 6.0, "episode_timeout": 3600}
        seen = []

        def bash(bx, script, timeout=60):
            seen.append(script)
            return 0, "LAUNCHED=4242\n", ""

        with mock.patch("stage.box.bash", side_effect=bash), mock.patch("stage.box.want_src", return_value="c0ffee"), \
                mock.patch("stage.mjlanes.want_src", return_value="m0123abcd"):
            self.assertEqual(LE.multi_lib(lanes.BoxOps)({"a": self.libs[0]}).launch(box(1, 4), dict(lane)), 4242)
            mj = LE.multi_lib(mjlanes.MjBoxOps)({"a": self.libs[0]}, scene_sha256="4ef1" + "0" * 60)
            self.assertEqual(mj.launch(box(2, 4), dict(lane)), 4242)
        isaac, muj = seen
        self.assertIn("PYTHONDONTWRITEBYTECODE=1; export JL_CHECKER_REUSE=exact\n", isaac)
        self.assertIn("$HOME/jh/srcs/c0ffee", isaac)
        self.assertIn("python -u -m learning.eval.batch", isaac)
        self.assertIn("/bin/python; export JL_CHECKER_REUSE=exact\n", muj)
        self.assertIn("-m sim.mujoco.batch", muj)
        self.assertEqual(LE.log_class(["jane_lib hand checker on gpu X (12 MB)", "jane_lib gpu failed at run time: oom"]),
                         "gpu>cpu")

    def test_mujoco_view_never_brings_boxes_up(self):
        fd = self.tmp / "fleet"
        fd.mkdir(parents=True)
        (fd / "mj-autoscale.json").write_text(json.dumps({"campaign": "jh-mj", "lanes": 16, "max_usd": 5, "max_usd_total": 40}))
        fl = LE.mj_fleet("jh-test")
        self.assertEqual(fl.campaigns, "jh-test")
        with mock.patch("subprocess.Popen") as po:
            self.assertEqual(fl.want(5), "no-up")
        po.assert_not_called()


class LaneRoundTrip(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-libeval-job-"))
        self.env = {k: os.environ.get(k) for k in ("FLEET_DIR", "JH_STAGE_DIR")}
        os.environ["FLEET_DIR"] = str(self.tmp / "fleet")
        os.environ["JH_STAGE_DIR"] = str(self.tmp / "stage")
        self.t = [1_800_000_000.0]

    def tearDown(self):
        for k, v in self.env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_prefixed_cells_run_and_split_back_by_arm(self):
        from stage.tests.test_lanes import spec
        base = [spec("nominal", 960004), spec("v1:nudge_ball", 960044, rep=0)]
        specs = LE.interleave({"a": [dict(s) for s in base], "b": [dict(s) for s in base], "c": [dict(s) for s in base]})
        job = {"id": "jlib-test", "run_dir": str(self.tmp / "run"), "phase": "dev-off", "l2_on": False, "cells": specs,
               "out_dir": str(self.tmp / "out"), "events_path": str(self.tmp / "ev.jsonl"), "candidate": "libeval",
               "split": "dev", "max_attempts": 2, "lab_commit": "cb81121"}
        ops = FakeOps(lambda: self.t[0])
        rows = lanes.run_job(job, fleet=FakeFleet([box(1, 2), box(2, 2)]), ops=ops,
                             sleep=lambda s: self.t.__setitem__(0, self.t[0] + 60), now=lambda: self.t[0])
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(r["valid"] for r in rows))
        arms = [LE.split_key(r["cell_key"])[0] for r in rows]
        self.assertEqual(sorted(arms), ["a", "a", "b", "b", "c", "c"])
        for name, _box, keys, _l2 in ops.launched:   # one episode dir per lane: two arms of a cell never share a lane
            rels = [lanes.ep_rel(next(s for s in specs if s["cell_key"] == k)) for k in keys]
            self.assertEqual(len(rels), len(set(rels)))


class Score(unittest.TestCase):
    ARMS = ["r1-py", "r1-rs", "gen-py", "gen-rs"]

    def rows(self):
        """Known: 4 scenarios x 2 cells; first-time: 3 scenarios x 2 cells. gen-* succeed on every first-time cell,
        r1-* on none; known: every arm succeeds on every cell but one gen-rs cell, which is invalid in r1-rs."""
        out = []
        for part, scen in (("known", [f"P4a/c{i}/reg" for i in range(4)]), ("first_time", [f"T30{i}/nominal/reg" for i in range(3)])):
            for s in scen:
                for seed in (1, 2):
                    for a in self.ARMS:
                        ok = (part == "known") or a.startswith("gen")
                        valid = True
                        if part == "known" and s == "P4a/c0/reg" and seed == 1:
                            ok = a != "gen-rs"
                            valid = a != "r1-rs"
                        out.append({"arm": a, "part": part, "scenario": s, "seed": seed, "valid": valid,
                                    "success": ok and valid, "llm_calls": 0, "l1_ms_p95": 2.0 if a.endswith("rs") else 9.0})
        return out

    def test_per_arm_and_contrasts(self):
        rows = self.rows()
        rep = LE.score(rows, self.ARMS, LE.two_by_two(*self.ARMS), n_boot=500)
        a = rep["arms"]
        self.assertAlmostEqual(a["gen-py"]["F"], 1.0)
        self.assertAlmostEqual(a["r1-py"]["F"], 0.0)
        self.assertAlmostEqual(a["gen-rs"]["K"], (0.5 + 3) / 4)
        self.assertEqual(a["r1-rs"]["K_valid"], 7)
        self.assertEqual(a["r1-py"]["llm_calls"], 0)
        self.assertEqual(a["gen-rs"]["l1_ms_p95"]["median"], 2.0)
        f = rep["contrasts"]["F"]
        self.assertAlmostEqual(f["headline: generic-rs - r1-py"]["est"], 1.0)
        self.assertAlmostEqual(f["design main (mean of both)"]["est"], 1.0)
        self.assertAlmostEqual(f["language main (mean of both)"]["est"], 0.0)
        self.assertAlmostEqual(f["interaction: (generic-rs - r1-rs) - (generic-py - r1-py)"]["est"], 0.0)
        self.assertEqual(f["headline: generic-rs - r1-py"]["scenarios"], 3)
        k = rep["contrasts"]["K"]
        # the cell invalid in r1-rs is dropped from every arm (paired cells only): no difference left on K
        self.assertAlmostEqual(k["headline: generic-rs - r1-py"]["est"], 0.0)
        self.assertEqual(rep["paired_cells"], {"K": 7, "F": 6})

    def test_devices_per_cell(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-libeval-dev-"))
        try:
            rows = [{"arm": a, "cell_key": "P4a-nominal-reg-s960004", "scenario": "P4a/nominal/reg", "seed": 960004,
                     "box": "jh-g", "backend": "isaac", "valid": True, "success": True, "l1_ms_p95": 3.0, "part": "known"}
                    for a in ("py", "rs", "rs2")]
            d = tmp / "rs.P4a-nominal-reg-s960004"
            d.mkdir()
            (d / "episode.log").write_text("2026-11-19 01:00:00,000 jane_lib hand checker on gpu NVIDIA (12 MB)\n")
            LE.annotate_devices(rows, tmp, {"py": False, "rs": True, "rs2": True}, {"jh-g": {"py": "gpu", "rs": "cpu", "rs2": "cpu"}})
            self.assertEqual([r["checker_device"] for r in rows], ["gpu", "gpu", "cpu"])   # the episode log wins
            self.assertEqual([r["checker_device_src"] for r in rows], ["box-preflight", "episode-log", "box-preflight"])
            rep = LE.score(rows, ["py", "rs", "rs2"], {"rs - py": {"rs": 1, "py": -1}}, n_boot=50)
            self.assertEqual(rep["device_mismatch_cells"], 1)
            self.assertEqual(rep["arms"]["rs"]["checker_device"], {"gpu": 1})
            self.assertEqual(rep["arms"]["py"]["by_backend"]["isaac"]["devices"], {"gpu": 1})
            self.assertEqual(rep["arms"]["py"]["by_backend"]["isaac"]["l1_ms_p95_median"], 3.0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bootstrap_ci_brackets_the_estimate(self):
        tab = {f"s{i}": {"x": float(i % 2), "y": 0.0} for i in range(10)}
        b = LE.bootstrap(tab, {"x-y": {"x": 1, "y": -1}}, n=2000)["x-y"]
        self.assertAlmostEqual(b["est"], 0.5)
        self.assertLess(b["lo"], 0.5)
        self.assertGreater(b["hi"], 0.5)
        self.assertEqual(LE.bootstrap(tab, {"x-y": {"x": 1, "y": -1}}, n=2000), LE.bootstrap(tab, {"x-y": {"x": 1, "y": -1}}, n=2000))


if __name__ == "__main__":
    unittest.main()
