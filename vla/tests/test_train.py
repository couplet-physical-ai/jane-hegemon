"""vla/train.py + vla/evaluate.py: a 2-step CPU train on synthetic episodes, the checkpoint loads, the offline eval runs
(D59). Torch tests skip cleanly without torch (CI); the kappa math needs only numpy."""
import json
import os
import tempfile
import unittest

try:
    import numpy as np
except ImportError:
    np = None
try:
    import torch
except ImportError:
    torch = None

WORDS = ["pick", "push", "up", "the", "white", "ball", "from", "dish", "then", "place", "it", "in", "boat", "open",
         "door"]
SMALL = {"model": {"width": 128, "layers": 2, "expert_width": 64, "flow_steps": 2, "steps": 2, "batch": 2},
         "data": {"sources": {"archive": 1.0, "corrections": 0.0, "shifts": 1.0}}}


def episode(path, rng, *, source="archive", holdback=False, split="train", text="Pick up the white ball",
            task="P4a", verb="pick", scene="lab bench", T=40, every=2):
    from floor import vlaio
    obs = np.arange(0, T, every)
    images = {c: [vlaio.encode_jpeg(rng.integers(0, 256, (96, 96, 3), dtype=np.uint8)) for _ in obs]
              for c in ("top", "wrist_l", "wrist_r")}
    st = rng.normal(size=(T, 14)).astype(np.float32) * 0.1
    act = np.roll(st, -1, 0)
    meta = {"source": source, "task": task, "scenario": f"archive/x/{task}", "seed": 1, "split": split,
            "instruction": text, "verb": verb, "object": "ball", "scene": scene, "lighting": "normal",
            "condition": "nominal", "hz": 15, "px": 96, "success": True, "origin": "x/1", "holdback": holdback}
    return vlaio.write_episode(path, meta, st, act, images, obs)


@unittest.skipIf(np is None, "no numpy")
class KappaTest(unittest.TestCase):
    def test_nn_kappa(self):
        from vla import evaluate as V
        emb = np.array([[1, 0], [0.9, 0.1], [0, 1], [0.1, 0.9]], dtype=float)
        k = V.nn_kappa(emb, ["a", "a", "b", "b"], [0, 1, 2, 3])
        self.assertEqual((k["kappa"], k["agree"]), (1.0, 1.0))
        k = V.nn_kappa(emb, ["a", "b", "a", "b"], [0, 1, 2, 3])
        self.assertLess(k["kappa"], 0)
        self.assertIsNone(V.nn_kappa(emb, ["a"] * 4, [0, 1, 2, 3])["kappa"])
        self.assertEqual(V.clusters_by(None, 0.5), "verb (scene not testable: one scene value)")
        self.assertEqual(V.clusters_by(0.6, 0.5), "scene")
        # neighbours from the same group never count
        k = V.nn_kappa(emb, ["a", "a", "b", "b"], [0, 0, 1, 1])
        self.assertLess(k["kappa"], 0)


@unittest.skipIf(torch is None or np is None, "no torch")
class TrainTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from vla import encoder as E
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        cls.enc = os.path.join(d, "encoder.pt")
        E.fake(cls.enc, WORDS, seed=3)
        cls.eps = os.path.join(d, "eps")
        rng = np.random.default_rng(0)
        episode(f"{cls.eps}/a1.npz", rng)
        episode(f"{cls.eps}/a2.npz", rng, text="Push the white ball", verb="push", task="P4b")
        episode(f"{cls.eps}/sub/c1.npz", rng, source="corrections")            # weight 0 -> skipped
        episode(f"{cls.eps}/d1.npz", rng, split="dev")                         # never a train episode -> skipped
        episode(f"{cls.eps}/h1.npz", rng, holdback=True)
        episode(f"{cls.eps}/h2.npz", rng, holdback=True, text="Open the door", verb="open", task="P2",
                scene="dressed lab")
        cls.cfg = os.path.join(d, "vla_config.json")
        with open(cls.cfg, "w") as f:
            json.dump(SMALL, f)
        cls.out = os.path.join(d, "out")
        from vla import train as TR
        TR.main(["--episodes", cls.eps, "--config", cls.cfg, "--encoder", cls.enc, "--out", cls.out,
                 "--deadline-s", "600", "--smoke"])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_outputs(self):
        with open(os.path.join(self.out, "metrics.json")) as f:
            m = json.load(f)
        self.assertEqual((m["steps"], m["stopped"], m["smoke"]), (2, "steps", True))
        self.assertEqual(m["data"]["episodes"], 2)
        self.assertEqual(m["data"]["holdback"], 2)
        self.assertEqual(m["data"]["skipped"], {"source corrections has weight 0": 1, "not a train episode": 1})
        self.assertEqual(set(m["data"]["by_source"]), {"archive"})
        self.assertIsNotNone(m["val_loss"])
        self.assertGreater(m["params"]["trainable"], 0)
        from floor import vlanet as N
        self.assertEqual(m["ckpt_sha256"], N.sha256_file(os.path.join(self.out, "ckpt.pt")))
        self.assertEqual(m["encoder_sha256"], N.sha256_file(self.enc))
        pol = N.load_policy(os.path.join(self.out, "ckpt.pt"), self.enc, "cpu")
        self.assertEqual((pol.horizon, pol.execute), (16, 5))
        self.assertEqual(pol.ck["metrics"]["steps"], 2)

    def test_deadline_stops_before_steps(self):
        from vla import train as TR
        out = os.path.join(self.tmp.name, "out-deadline")
        cfg = os.path.join(self.tmp.name, "cfg2.json")
        with open(cfg, "w") as f:
            json.dump({**SMALL, "model": {**SMALL["model"], "steps": 1000}}, f)
        m = TR.run(TR.argparse.Namespace(episodes=self.eps, config=cfg, encoder=self.enc, out=out, deadline_s=1e-3,
                                         reserve_s=0.0, workers=0, seed=0, smoke=False,
                                         task_weight=None, action_mode="delta"))
        self.assertEqual((m["steps"], m["stopped"]), (0, "deadline"))
        self.assertTrue(os.path.exists(os.path.join(out, "ckpt.pt")))

    def test_evaluate(self):
        from vla import evaluate as V
        rep = V.evaluate(os.path.join(self.out, "ckpt.pt"), self.enc, self.eps, device="cpu", per_ep=2)
        self.assertEqual(rep["eval_episodes"], 2)
        ae = rep["action_error"]
        self.assertEqual((ae["executed"]["rows"], ae["all"]["rows"]), (5, 16))
        self.assertGreater(ae["all"]["joints_rad"], 0)
        self.assertIn("joints_rad", ae["hold_baseline"]["executed"])
        self.assertIn("p95_ms", rep["latency"]["cached"])
        self.assertIn("p95_ms", rep["latency"]["uncached"])
        self.assertFalse(rep["latency"]["cuda_graph"])
        self.assertEqual(rep["kappa"]["clips"], 8)
        self.assertIn("kappa", rep["kappa"]["vision"]["scene"])
        fn = V.make_embed_fn(self.enc, "cpu")
        e = fn([np.zeros((50, 70, 3), dtype=np.uint8)] * 3)
        self.assertEqual(e.shape, (192,))
        self.assertAlmostEqual(float(np.linalg.norm(e)), 1.0, places=4)


if __name__ == "__main__":
    unittest.main()
