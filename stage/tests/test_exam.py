"""stage/exam.py: refusals, profiles, spec shape (no network, no lab tree: the plan builder is faked)."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from stage import exam

FAM = {"v2:camera_dropouts": "sensing", "v2:cart_parked_badly": "scene", "v2:hand_block_path": "hand",
       "v2:hand_steal_relocate": "hand", "v2:light_flicker": "sensing", "v2:missing_object": "scene",
       "v2:pose_far": "scene", "v2:stall_long": "temporal", "v2:stall_short": "temporal",
       "v2:ball_size_large": "physics", "v2:cmp_greasy_gloves": "compound"}


def fake_plan(seeds, lab, python=None, timeout=300):
    return {int(s): {"task": "P4a", "policy": "scripted", "seed": int(s), "holdout_index": None,
                     "params": {"seed": int(s), "cart": {"xy": [0, 0]}}, "chaos": None, "video": True, "round": None,
                     "dev": True} for s in seeds}


class ExamTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-exam-"))
        self.lab = self.tmp / "lab"
        (self.lab / "learning/chaos/v2").mkdir(parents=True)
        cells = [{"family": f, "scenario": s, "task": "P4a", "seeds": [910000]} for s, f in FAM.items()]
        (self.lab / "learning/chaos/v2/suite_cells.json").write_text(json.dumps({"meta": {}, "cells": cells}))
        self.lib = self.tmp / "lib"
        (self.lib / "library").mkdir(parents=True)
        (self.lib / "models").mkdir()
        (self.lib / "library/__init__.py").write_text("")
        (self.lib / "library/r1.py").write_text("# r1\n")
        (self.lib / "library/r2.py").write_text("# r2\n")
        (self.lib / "library/test_r2.py").write_text("# t\n")
        (self.lib / "models/hand_r1.json").write_text("{}")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def compile(self, cells, split="dev", phase="dev-on", l2=True, **kw):
        kw.setdefault("library_pkg", self.lib)
        return exam.compile_cells(cells, split, phase, l2, lab=self.lab, plan=fake_plan, **kw)

    # ------------------------------------------------------------------ refusals
    def test_sealed_seeds_refused(self):
        for split, seed in [("dev", 900000), ("dev", 929999), ("guard", 930000), ("dev", 930999), ("train", 940000),
                            ("train", 940099), ("dev", 950000), ("dev", 959999), ("train", 960000), ("dev", 940100),
                            ("dev", 961000), ("guard", 962000), ("heldout", 960001), ("dev", 899999), ("dev", 0)]:
            with self.subTest(split=split, seed=seed):
                with self.assertRaises(exam.Refused):
                    exam.check_seed(seed, split)
        for split, seed in [("train", 940100), ("train", 940999), ("dev", 960000), ("dev", 960999), ("guard", 961002),
                            ("heldout", 970000), ("heldout", 979999)]:
            exam.check_seed(seed, split)

    def test_task_and_condition_refused(self):
        for sid in ["P1/nominal/reg", "P2/nominal/reg", "P4a/v2:restart_mid_place/reg", "P4a/v2:ball_size_large/reg",
                    "P4a/v2:cmp_greasy_gloves/hard", "P4a/v1:unknown/reg", "P4a/nominal/kind", "P4a/nominal"]:
            with self.subTest(sid=sid):
                with self.assertRaises(exam.Refused):
                    self.compile([{"scenario": sid, "seed": 960000, "rep": 0}])
        with self.assertRaisesRegex(exam.Refused, "P1"):
            exam.parse_scenario("P1/nominal/reg")
        with self.assertRaisesRegex(exam.Refused, "held out"):
            exam.check_family("v2:ball_size_large", FAM)

    def test_all_21_conditions_compile(self):
        self.assertEqual(len(exam.CONDITIONS), 21)
        cells = [{"scenario": f"P4a/{c}/{p}", "seed": 960000, "rep": 0} for c in exam.CONDITIONS for p in exam.PROFILES]
        specs = self.compile(cells)
        self.assertEqual(len(specs), 42)
        self.assertEqual(len({s["cell_key"] for s in specs}), 42)

    def test_heldout_needs_release(self):
        cells = [{"scenario": "H1-abcd1234", "seed": 970001, "rep": 0}]
        with self.assertRaisesRegex(exam.Refused, "release"):
            self.compile(cells, split="heldout", phase="heldout", l2=False)
        run = self.tmp / "run"
        (run / "heldout").mkdir(parents=True)
        rel = run / "heldout/cells.json"
        rel.write_text(json.dumps({"tokens": {"H1-abcd1234": {"scenario": "P4a/v2:stall_long/hard", "seeds": [970001]}}}))
        os.chmod(rel, 0o600)
        with self.assertRaisesRegex(exam.Refused, "Vault release"):     # no marker
            self.compile(cells, split="heldout", phase="heldout", l2=False, release=rel)
        (run / "vault-release.json").write_text("{}")
        with self.assertRaisesRegex(exam.Refused, "final has not started"):
            self.compile(cells, split="heldout", phase="heldout", l2=False, release=rel)
        (run / "state.json").write_text(json.dumps({"finalStarted": "2026-11-17T00:00:00Z"}))
        specs = self.compile(cells, split="heldout", phase="heldout", l2=False, release=rel)
        self.assertEqual(specs[0]["floor"]["scenario"], "P4a/v2:stall_long/hard")
        self.assertEqual(specs[0]["jh"]["scenario"], "H1-abcd1234")       # rows keep the token
        self.assertEqual(specs[0]["chaos"], {"name": "v2:stall_long", "params": None})
        with self.assertRaisesRegex(exam.Refused, "not released"):
            self.compile([{"scenario": "H1-abcd1234", "seed": 970002, "rep": 1}], split="heldout", phase="h", l2=False,
                         release=rel)
        with self.assertRaisesRegex(exam.Refused, "not in the release"):
            self.compile([{"scenario": "H1-ffff0000", "seed": 970001, "rep": 0}], split="heldout", phase="h", l2=False,
                         release=rel)
        os.chmod(rel, 0o644)
        with self.assertRaisesRegex(exam.Refused, "mode 600"):
            self.compile(cells, split="heldout", phase="heldout", l2=False, release=rel)

    def test_duplicate_cells_refused(self):
        c = {"scenario": "P4a/nominal/reg", "seed": 960000, "rep": 0}
        with self.assertRaisesRegex(exam.Refused, "duplicate"):
            self.compile([c, dict(c)])

    # ------------------------------------------------------------------ profiles
    def test_profiles(self):
        reg, hard = exam.load_profile("reg"), exam.load_profile("hard")

        def keys(d, p=""):
            return sorted(sum(([f"{p}{k}"] if not isinstance(v, dict) else keys(v, f"{p}{k}.") for k, v in d.items()), []))
        self.assertEqual(keys(reg), keys(exam.DEFAULT_FAULTS))
        self.assertEqual(keys(hard), keys(exam.DEFAULT_FAULTS))
        self.assertEqual(reg["l2"]["latency_ms"], {"p50": 120, "p95": 210, "floor": 96, "tail_p": 0.0, "tail_ms": [400, 1500]})
        self.assertEqual(reg["l2"]["outage"]["rate_per_min"], 0.0)
        self.assertEqual(reg["l2"]["r429"]["rate_per_min"], 0.0)
        self.assertIsNone(reg["sense"]["jpeg_q"])
        self.assertIsNone(reg["sense"]["blur_px"])
        self.assertEqual(reg["sense"]["grip_noise_mm"], 0.0)
        self.assertEqual(hard["l2"]["latency_ms"]["tail_p"], 0.08)
        self.assertEqual(hard["l2"]["outage"]["rate_per_min"], 1.0)
        self.assertEqual(hard["l2"]["r429"]["rate_per_min"], 0.5)
        self.assertEqual(hard["sense"], {"jpeg_q": [35, 60], "blur_px": [0.5, 1.2], "freeze_p_per_s": 0.02,
                                         "freeze_s": [0.5, 1.5], "grip_noise_mm": 0.6, "grip_bias_mm": 1.0,
                                         "effort_noise": 0.05})
        with self.assertRaisesRegex(exam.Refused, "unknown key"):
            exam._merge(exam.DEFAULT_FAULTS, {"l2": {"latency_ms": {"p99": 3}}})
        with self.assertRaises(exam.Refused):
            exam._merge(exam.DEFAULT_FAULTS, {"sense": {"jpeg_q": "high"}})
        self.assertEqual(len(exam.variants_digest()), 64)

    # ------------------------------------------------------------------ spec shape
    def test_spec_shape(self):
        specs = self.compile([{"scenario": "P4a/v2:stall_long/hard", "seed": 960001, "rep": 1},
                              {"scenario": "P4a/v1:nudge_ball/reg", "seed": 960001, "rep": 1},
                              {"scenario": "P4a/nominal/reg", "seed": 960002, "rep": 2}], candidate="c7")
        s, v1, nom = specs
        self.assertEqual(s["hooks"], ["floor.hook:make_hook"])
        self.assertEqual(s["jev"], {"mode": "jev"})
        self.assertEqual(s["chaos"], {"name": "v2:stall_long", "params": None})
        self.assertEqual(s["family"], "temporal")
        self.assertEqual(v1["chaos"], {"name": "nudge_ball", "params": None})
        self.assertIsNone(nom["chaos"])
        self.assertEqual(s["crystal"], {"library": f"jhlib_{exam.files_sha(self.lib)}.library.r2", "l2": "on",
                                        "log_frames": True, "log_side": 256, "log_l1_every": 6})
        f = s["floor"]
        self.assertEqual(set(f), {"scenario", "profile", "cell_seed", "realtime", "faults", "split", "phase", "shift_id"})
        self.assertEqual((f["scenario"], f["profile"], f["cell_seed"], f["split"], f["phase"]),
                         ("P4a/v2:stall_long/hard", "hard", 960001, "dev", "dev-on"))
        self.assertEqual(f["faults"], exam.load_profile("hard"))
        self.assertTrue(f["realtime"]["on"])
        self.assertEqual(f["realtime"]["harness_dir"], f"~/jh/harness/{f['realtime']['harness_sha8']}")
        self.assertEqual(f["realtime"]["jane_dir"], f"/home/ubuntu/jh/harness/{f['realtime']['harness_sha8']}")
        self.assertEqual(len(f["shift_id"]), 8)
        self.assertNotEqual(f["shift_id"], specs[1]["floor"]["shift_id"])
        self.assertEqual(s["cell_key"], "P4a-v2_stall_long-hard-s960001")
        self.assertEqual(s["jh"]["rep"], 1)
        self.assertFalse(s["video"])
        self.assertTrue(s["dev"])
        self.assertEqual(s["params"], {"seed": 960001, "cart": {"xy": [0, 0]}})
        off = self.compile([{"scenario": "P4a/nominal/hard", "seed": 960000, "rep": 0}], phase="dev-off", l2=False)[0]
        self.assertEqual(off["crystal"]["l2"], "off")
        self.assertFalse(off["floor"]["realtime"]["on"])     # L2 off: nothing calls Jev or Jane

    def test_library_name_matches_round(self):
        from stage import round as R
        self.assertEqual(exam.library_module(self.lib), R.library_module(self.lib))
        self.assertEqual(exam.files_sha(self.lib), R.files_sha(self.lib))

    def test_harness_settings(self):
        h = self.tmp / "cand"
        (h / "skills/realtime").mkdir(parents=True)
        (h / "skills/crystallizer").mkdir(parents=True)
        (h / "settings.json").write_text(json.dumps({"escalate": {"after_s": 3}}))
        (h / "skills/realtime/SKILL.md").write_text("realtime\n")
        (h / "skills/crystallizer/SKILL.md").write_text("night\n")
        s = self.compile([{"scenario": "P4a/nominal/reg", "seed": 960000, "rep": 0}], harness_dir=h)[0]
        self.assertEqual(s["floor"]["realtime"]["settings"], {"escalate": {"after_s": 3}})
        sha = s["floor"]["realtime"]["harness_sha8"]
        (h / "skills/crystallizer/SKILL.md").write_text("night 2\n")     # not a box file: same harness sha
        self.assertEqual(exam.harness_sha8(h), sha)
        (h / "skills/realtime/SKILL.md").write_text("realtime 2\n")
        self.assertNotEqual(exam.harness_sha8(h), sha)


class BoxBuildTest(unittest.TestCase):
    def test_concurrent_build_src_dirs_are_private(self):
        import threading
        from stage import box
        tmp = Path(tempfile.mkdtemp(prefix="jh-src-"))
        old = os.environ.get("JH_STAGE_DIR")
        os.environ["JH_STAGE_DIR"] = str(tmp)
        try:
            out, errs = [], []

            def go():
                try:
                    out.append(box.build_src("origin/main", src_dir=exam.REPO)[0])
                except Exception as e:  # noqa: BLE001
                    errs.append(e)
            th = [threading.Thread(target=go) for _ in range(6)]
            [t.start() for t in th]
            [t.join() for t in th]
            self.assertEqual(errs, [])
            self.assertEqual(len({str(d) for d in out}), 6)
            for d in out:
                self.assertTrue((d / "veil" / "core.py").exists() and (d / "jane" / "AGENT.md").exists())
                self.assertFalse((d / "jane" / "skills" / "crystallizer").exists())   # never the night's skill
        finally:
            if old is None:
                os.environ.pop("JH_STAGE_DIR", None)
            else:
                os.environ["JH_STAGE_DIR"] = old
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
