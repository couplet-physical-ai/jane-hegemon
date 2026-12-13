"""D60 training-data diversity for GPU training jobs (lineage 4, exam night.gpu_train): the manifest's effective numbers,
the Jane-facing line and files (Veil-clean, numbers only), the box pre-step's sandbox (encoder bound read-only, nothing
of the bundle importable, fails open), the pinned encoder's frame picking (and its forward pass against the HF model
when torch is installed), and a whole night with the key: night.json, train.log, checkpoints.json, README, bin/."""
from __future__ import annotations

import json
import tempfile
import types
import unittest
from pathlib import Path

from night import divjob as DJ
from night import embed as EMB
from night import gpu as GT
from night.tests import test_gpu_train as TG
from veil.core import lint
from veil.logs import OUTSIDE, hits

try:
    import torch  # noqa: F401
except ImportError:
    torch = None


def manifest(scens: list[tuple[str, str, int]]) -> dict:
    files = []
    for scen, wo, n in scens:
        files += [{"path": f"shiftlogs/{wo}/frames/{i:05d}_m1_top.jpg", "kind": "frame", "order": wo, "scenario": scen,
                   "seed": 940000, "split": "train"} for i in range(n)]
        files.append({"path": f"shiftlogs/{wo}/shift.log", "kind": "log", "order": wo, "scenario": scen})
    return {"files": files, "cells": [{"scenario": s, "seed": 940000 + i} for i, (s, _, _) in enumerate(scens)]}


class Measure(unittest.TestCase):
    def test_frames_weighted_axes(self):
        m = DJ.measure_manifest(manifest([("P4a/nominal/reg", "WO-1", 6), ("P4a/v1:nudge_ball/hard", "WO-2", 6)]))
        self.assertEqual((m["by"], m["n"]), ("frames", 12))
        ax = m["axes"]
        for a in ("task", "scene", "lighting", "verb"):
            self.assertEqual(ax[a]["effective"], 1.0, a)          # one known task: one room, one light, one action
        for a in ("condition", "profile", "clip"):
            self.assertEqual(ax[a]["effective"], 2.0, a)          # two equal halves
        self.assertEqual(ax["scene"]["largest"], "lab bench")     # from the ledger

    def test_cells_fallback_and_weights(self):
        m = DJ.measure_cells([{"scenario": "P4a/nominal/reg"}, {"scenario": "T302/v:full/hard"}], weights=[3, 1])
        self.assertEqual(m["by"], "cells")
        self.assertLess(m["axes"]["task"]["effective"], 2.0)
        self.assertGreater(m["axes"]["task"]["effective"], 1.0)
        self.assertEqual(m["axes"]["scene"]["distinct"], 2)     # lab bench, warehouse
        m2 = DJ.measure_manifest({"files": [], "cells": [{"scenario": "P4a/nominal/reg", "seed": 1}]})
        self.assertEqual(m2["by"], "cells")

    def test_public_and_line_carry_no_label(self):
        m = DJ.measure_manifest(manifest([("P4a/nominal/reg", "WO-1", 4), ("T302/v:full/hard", "WO-2", 4)]))
        m["visual"] = {"vendi_frames": 3.21, "vendi_clips": 1.9, "frames": 8, "clips": 2, "encoder": "dinov2-small",
                       "encoder_sha256": EMB.WEIGHTS_SHA256, "error": "x at /home/ubuntu/jh/train"}
        pub = json.dumps(DJ.public(m))
        line = DJ.log_line(m)
        for s in ("P4a", "T302", "v:full", "WO-", "warehouse", "/home/"):
            self.assertNotIn(s, pub + line)
        self.assertEqual(hits(line), [])
        self.assertIn("picture variety", line)
        self.assertIn("3.2", line)
        self.assertIsNone(DJ.public({"error": "boom"}))
        self.assertEqual(DJ.log_line(None), "data variety: not measured\n")

    def test_jane_module_is_the_math(self):
        self.assertIn("def rebalance", DJ.jane_module())
        self.assertEqual(hits(DJ.jane_module()), [])


class ReadmeParagraph(unittest.TestCase):
    def test_lineage4_readme_says_it(self):
        t = GT.readme(TS_KEY, {}, 1)
        self.assertIn("## Variety of training data", t)
        self.assertIn("rebalance", t)
        self.assertIn("learns the room, not the action", t)
        self.assertEqual(lint(t), [])


TS_KEY = {"max_usd_per_night": 2.5, "max_min": 60, "max_job_min": 30, "box_class": "gpu", "min_gpu_gb": 8,
          "max_library_mb": 200}


class PreStep(unittest.TestCase):
    """BoxRunner.diversity with stage.box's ssh/rsync runners replaced: what it would run on the box."""

    def setUp(self):
        from stage import box as B
        self.B = B
        self.scripts, self.rsyncs = [], []
        self.enc = Path(tempfile.mkdtemp(prefix="jh-enc-"))
        (self.enc / "weights.npz").write_bytes(b"w")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.enc, True))

        def ssh(box, remote, timeout, stdin=None):
            s = stdin if stdin is not None else remote
            self.scripts.append(s)
            if "ENC_CODE_OK" in s:
                return 0, "ENC_CODE_OK\n" + EMB.WEIGHTS_SHA256 + "\n", ""
            if "sha256sum" in s:
                return 0, EMB.WEIGHTS_SHA256 + "\n", ""
            if "/opt/enc/embed.py" in s:
                return 0, 'DIVERSITY {"vendi_frames": 4.5, "frames": 12, "clips": 3}\n', ""
            return 0, "", ""

        def rsync(argv, timeout):
            self.rsyncs.append(argv)
            return 0
        self._old = (B._ssh_runner, B._rsync_runner)
        B._ssh_runner, B._rsync_runner = ssh, rsync
        self.addCleanup(lambda: setattr(B, "_ssh_runner", self._old[0]) or setattr(B, "_rsync_runner", self._old[1]))

    def runner(self):
        return GT.BoxRunner(rt_lab=self.enc, rt_key="k", encoder_dir=self.enc)

    def slot(self):
        box = types.SimpleNamespace(name="gpu-a", id="i-1", target=lambda: "ubuntu@1.2.3.4", ssh_cmd=lambda: "ssh",
                                    argv=lambda remote, timeout: ["true"])
        return GT.Slot(box=box, usd_h=2.0, gpu_free_gb=20.0, devices=["/dev/nvidia0", "/dev/nvidiactl"], name="gpu-a")

    def test_runs_in_the_sandbox_with_the_encoder_read_only(self):
        r = self.runner()
        rt = f"{GT.BOX_ROOT}/rt/{r.key}"
        jd = f"{GT.BOX_ROOT}/jobs/n1-abc"
        out = r.diversity(self.slot(), jd, rt, "head")
        self.assertEqual(out["vendi_frames"], 4.5)
        cmd = next(s for s in self.scripts if "/opt/enc/embed.py" in s)
        self.assertIn(f"--ro-bind {rt}/enc /opt/enc", cmd)
        self.assertIn("--unshare-net", cmd)
        self.assertIn("--setenv PYTHONPATH /opt/enc", cmd)          # nothing of the bundle is importable
        self.assertIn("--reuid=jtrain", cmd)
        self.assertIn(f"--pin {EMB.WEIGHTS_SHA256}", cmd)
        self.assertNotIn("train.py", cmd)
        self.assertEqual(self.rsyncs, [])                           # the weights were already there (sha matched)
        r.diversity(self.slot(), jd, rt, "head")
        self.assertEqual(sum("ENC_CODE_OK" in s for s in self.scripts), 1)   # once per box

    def test_fails_open(self):
        self.B._ssh_runner = lambda box, remote, timeout, stdin=None: (255, "", "ssh: connection refused")
        out = self.runner().diversity(self.slot(), f"{GT.BOX_ROOT}/jobs/x", f"{GT.BOX_ROOT}/rt/k", "head")
        self.assertIn("error", out)

    def test_no_encoder_no_prestep(self):
        r = GT.BoxRunner(rt_lab=self.enc, rt_key="k", encoder_dir=self.enc / "absent")
        self.assertIsNone(r.encoder_dir)

    def test_code_script_carries_both_files(self):
        s = GT.enc_code_script("/home/ubuntu/jh/train/rt/k/enc")
        self.assertIn("embed.py", s)
        self.assertIn("diversity.py", s)
        self.assertTrue(s.rstrip().endswith("|| true"))

    def test_reserve_covers_the_steps(self):
        self.assertLessEqual(sum(GT.STEP_S.values()) + 15 * (len(GT.STEP_S) + 1), GT.RESERVE_S)
        self.assertLess(GT.DIV_RUN_S, GT.STEP_S["diversity"])


class Frames(unittest.TestCase):
    def test_pick_prefers_top_and_spreads(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for wo, n in (("WO-1", 30), ("WO-2", 4), ("WO-3", 0)):
                f = root / wo / "frames"
                f.mkdir(parents=True)
                for i in range(n):
                    (f / f"{i:05d}_m1_top.jpg").write_bytes(b"x")
                    (f / f"{i:05d}_m1_wrist_l.jpg").write_bytes(b"x")
            (root / "WO-3" / "frames" / "00000_m1_wrist_r.jpg").write_bytes(b"x")   # no top camera: all pictures
            got = EMB.pick_frames(root, 10)
            self.assertEqual(len(got), 10)
            by = {}
            for c, p in got:
                by.setdefault(c, []).append(p.name)
            self.assertEqual(len(by["WO-2"]), 4)
            self.assertEqual(by["WO-3"], ["00000_m1_wrist_r.jpg"])
            self.assertTrue(all("_top." in n for n in by["WO-1"]))
            self.assertEqual(len(EMB.pick_frames(root, 1000)), 35)

    @unittest.skipIf(torch is None, "torch not installed")
    def test_pinned_weights_refused_when_changed(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "weights.npz").write_bytes(b"not the encoder")
            with self.assertRaises(ValueError):
                EMB.Encoder.load(d)

    @unittest.skipIf(torch is None or not (EMB.ASSET_DIR / "weights.npz").exists(), "torch or the encoder asset missing")
    def test_identical_pictures_vendi_one(self):
        import numpy as np
        from PIL import Image
        enc = EMB.Encoder.load(device="cpu")
        with tempfile.TemporaryDirectory() as d:
            for wo in ("WO-1", "WO-2"):
                (Path(d) / wo).mkdir()
                for i in range(3):
                    Image.fromarray(np.full((240, 320, 3), 120, np.uint8)).save(Path(d) / wo / f"{i}_top.jpg")
            r = EMB.measure_frames(enc, Path(d), 16)
            self.assertEqual((r["frames"], r["clips"]), (6, 2))
            self.assertAlmostEqual(r["vendi_frames_raw"], 1.0, places=3)


class Night(unittest.TestCase):
    """A whole lineage-4 night with the key (test_gpu_train's harness) and a box that reports a picture score."""

    def test_logged_everywhere(self):
        class Box(TG.LocalBox):
            def run(self, *a, **k):
                r = super().run(*a, **k)
                r["diversity"] = {"encoder": "dinov2-small", "encoder_sha256": EMB.WEIGHTS_SHA256,
                                  "frames": 8, "clips": 4, "vendi_frames": 2.5, "vendi_frames_raw": 1.4,
                                  "vendi_clips": 1.7}
                return r
        res, evs, tmp, rd = TG.GpuNight.night(self, "train", runner=Box())
        self.assertTrue(res["shipped"], res["ship_reason"])
        job = res["gpu_train"]["jobs"][0]
        self.assertEqual(job["diversity"]["vendi"]["vendi_frames"], 2.5)
        self.assertEqual(job["diversity"]["effective"]["task"], 1.0)
        ws = rd / "night" / "workspace"
        log = (ws / "jobs" / "head" / "train.log").read_text()
        self.assertTrue(log.startswith("data variety ("), log[:200])
        self.assertIn("picture variety", log)
        self.assertIn("## Variety of training data", (ws / "README.md").read_text())
        self.assertIn("def rebalance", (ws / "bin" / "diversity.py").read_text())
        refs = json.loads((tmp / "libs" / "out" / "models" / "checkpoints.json").read_text())["files"]
        self.assertEqual(refs["models/head_r2.pt"]["data_diversity"]["vendi"]["vendi_frames"], 2.5)
        kept = json.loads(next((rd / "night" / "train").glob("*/diversity.json")).read_text())
        self.assertEqual(kept["axes"]["task"]["largest"], "P4a")      # driver side keeps the labels
        fin = [e for e in evs if e["event"] == "gpu-train-finished"]
        self.assertEqual(fin[0]["diversity"]["vendi"]["vendi_frames"], 2.5)     # the console's event
        self.assertIn("gpu-train-diversity", [e["what"] for e in res["gpu_train"]["events"]])
        for p in ws.rglob("*"):
            if p.is_file() and p.suffix not in (".jpg", ".pt"):
                t = p.read_text(errors="replace").replace("learning.novel.judges", "")
                self.assertEqual(lint(t), [], p)
                self.assertIsNone(OUTSIDE.search(t), p)


if __name__ == "__main__":
    unittest.main()
