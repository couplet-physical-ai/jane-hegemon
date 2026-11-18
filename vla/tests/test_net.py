"""floor/vlanet.py: the hand skill's network and runtime API (D59). Torch tests skip cleanly without torch (CI)."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

try:
    import numpy as np
    import torch
except ImportError:  # CI has no torch
    torch = None

from floor import vlanet as N  # noqa: E402

WORDS = ["pick", "push", "up", "the", "white", "ball", "from", "dish", "then", "place", "it", "in", "boat"]
SMALL = {"width": 128, "layers": 2, "expert_width": 64, "flow_steps": 3}


class CheapImport(unittest.TestCase):
    def test_import_does_not_need_torch(self):
        code = "import sys; import floor.vlanet as N; print('torch' in sys.modules, 'numpy' in sys.modules)"
        out = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.split(), ["False", "False"])

    def test_words(self):
        self.assertEqual(N.words("Pick up the white ball (densetone), then place-it!"),
                         ["pick", "up", "the", "white", "ball", "densetone", "then", "place", "it"])
        enc = {"words": ["ball", "pick"]}
        self.assertEqual(N.word_ids(enc, "Pick the ball"), ([1, -1, 0], 1))

    def test_default_cfg(self):
        c = N.default_cfg(width=192, cams=["top"], nope=1)
        self.assertEqual((c["width"], c["mlp"], c["expert_mlp"], c["cams"]), (192, 768, 512, ["top"]))
        self.assertNotIn("nope", c)


@unittest.skipIf(torch is None, "no torch")
class NetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from vla import encoder as E
        cls.tmp = tempfile.TemporaryDirectory()
        cls.enc_path = os.path.join(cls.tmp.name, "enc.pt")
        cls.enc_sha = E.fake(cls.enc_path, WORDS, seed=1)
        cls.enc = N.load_encoder(cls.enc_path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def net(self, **over):
        torch.manual_seed(0)
        return N.build(N.default_cfg(**{**SMALL, **over}), self.enc).eval()

    def inputs(self, net, b=2, text="pick up the white ball"):
        c = net.cfg
        ims = torch.randint(0, 256, (b, len(c["cams"]), 3, c["px"], c["px"]), dtype=torch.uint8)
        st = torch.randn(b, 14) * 0.3
        w, m, unk = N.text_batch(self.enc, [text] * b, c["instr_max"])
        return ims, st, w, m

    def test_shapes_and_cache(self):
        net = self.net()
        ims, st, w, m = self.inputs(net)
        noisy, t = torch.randn(2, 16, 14), torch.rand(2)
        self.assertEqual(tuple(net(ims, st, w, m, noisy, t).shape), (2, 16, 14))
        noise = torch.randn(2, 16, 14)
        a = net.sample(ims, st, w, m, 3, noise=noise, cached=True)
        b = net.sample(ims, st, w, m, 3, noise=noise, cached=False)
        self.assertEqual(tuple(a.shape), (2, 16, 14))
        self.assertLess(float((a - b).abs().max()), 1e-4)
        self.assertEqual(tuple(net.prefix_features(ims, st, w, m).shape), (2, 128))
        loss = net.loss(ims, st, w, m, torch.randn(2, 16, 14), torch.ones(2, 16))
        self.assertTrue(torch.isfinite(loss))

    def test_params_default_about_10m(self):
        net = N.build(N.default_cfg(), self.enc)
        c = N.parameter_counts(net)
        self.assertGreater(c["trainable"], 8_000_000)
        self.assertLess(c["trainable"], 13_000_000)
        frozen = N.build(N.default_cfg(vision="frozen"), self.enc)
        cf = N.parameter_counts(frozen)
        self.assertEqual(cf["frozen"], cf["vision"])
        self.assertEqual(cf["trainable"] + cf["frozen"], c["total"])

    def test_vision_initialised_from_encoder(self):
        net = self.net()
        for k, v in self.enc["vit_state"].items():
            self.assertTrue(torch.equal(net.vision.state_dict()[k], v.float()), k)

    def test_verb_reaches_the_model(self):
        net = self.net()
        w1, m1, _ = N.text_batch(self.enc, ["pick the white ball then place it in the boat"], 64)
        w2, m2, _ = N.text_batch(self.enc, ["push the white ball then place it in the boat"], 64)
        f1, f2 = net.embed_words(w1, m1).detach(), net.embed_words(w2, m2).detach()
        self.assertGreater(float((f1[0, 0] - f2[0, 0]).abs().max()), 1e-3)      # the verb token differs
        self.assertLess(float((f1[0, 1:] - f2[0, 1:]).abs().max()), 1e-6)     # the rest is the same
        ims, st, _, _ = self.inputs(net, 1)
        p1, p2 = net.prefix_features(ims, st, w1, m1).detach(), net.prefix_features(ims, st, w2, m2).detach()
        self.assertGreater(float((p1 - p2).abs().max()), 1e-4)
        v1, u1 = N.word_tokens(self.enc, "Pick it")
        v2, u2 = N.word_tokens(self.enc, "Push it")
        self.assertEqual((v1.shape, u1, u2), ((2, 768), 0, 0))
        self.assertFalse(np.allclose(v1[0], v2[0]))

    def test_unknown_word_uses_unk(self):
        net = self.net()
        w, m, unk = N.text_batch(self.enc, ["frobnicate the ball"], 64)
        self.assertEqual((unk, m.tolist()), ([1], [[2, 1, 1]]))
        f = net.embed_words(w, m)
        g = net.embed_words(torch.zeros_like(w), torch.full_like(m, 2))
        self.assertTrue(torch.allclose(f[0, 0], g[0, 0]))
        v, u = N.word_tokens(self.enc, "frobnicate the ball")
        self.assertEqual(u, 1)
        self.assertEqual(float(np.abs(v[0]).sum()), 0.0)

    def ckpt(self, net, path, enc_sha=None, norm=None):
        norm = norm or {"state": {"center": [0.0] * 14, "scale": [1.0] * 14},
                        "action": {"center": [0.0] * 14, "scale": [1.0] * 14}}
        return N.save_checkpoint(path, net, net.state_dict(), norm, enc_sha or self.enc_sha,
                                 {"horizon": 16, "execute": 5, "action_hz": 15}, {"steps": 0})

    def test_save_load_round_trip(self):
        net = self.net()
        p = os.path.join(self.tmp.name, "rt.pt")
        sha = self.ckpt(net, p)
        self.assertEqual(sha, N.sha256_file(p))
        net2, ck = N.load_checkpoint(p)
        self.assertEqual(ck["format"], N.CKPT_FORMAT)
        self.assertEqual((ck["cams"], ck["px"], ck["instr_max"], ck["chunk"]["execute"]),
                         (["top", "wrist_l", "wrist_r"], 96, 64, 5))
        ims, st, w, m = self.inputs(net)
        noise = torch.randn(2, 16, 14)
        self.assertTrue(torch.equal(net.sample(ims, st, w, m, 3, noise=noise), net2.sample(ims, st, w, m, 3, noise=noise)))
        pol = N.load_policy(p, self.enc_path, "cpu")
        self.assertIs(pol, N.load_policy(p, self.enc_path, "cpu"))     # cached
        self.assertEqual((pol.cams, pol.px, pol.horizon, pol.execute, pol.action_hz), (ck["cams"], 96, 16, 5, 15))
        imgs = {c: np.random.randint(0, 256, (120, 160, 3), dtype=np.uint8) for c in pol.cams}   # any size
        out = pol.chunk(imgs, np.zeros(14, dtype=np.float32), "Pick up the white ball")
        self.assertEqual((out.shape, out.dtype), ((16, 14), np.float32))
        self.assertGreater(pol.last_ms(), 0)
        with self.assertRaises(ValueError):
            pol.chunk({"top": imgs["top"]}, np.zeros(14), "x")

    @unittest.skipIf(torch is None or not torch.cuda.is_available(), "no CUDA")
    def test_cuda_graph_matches_eager(self):
        net = self.net()
        p = os.path.join(self.tmp.name, "graph.pt")
        self.ckpt(net, p)
        pol = N.load_policy(p, self.enc_path, "cuda")
        imgs = {c: np.random.randint(0, 256, (96, 96, 3), dtype=np.uint8) for c in pol.cams}
        st = np.random.default_rng(0).normal(size=14).astype(np.float32)
        outs = []
        for graph in (True, True, False):
            pol.use_graph = graph
            pol._gen.manual_seed(7)
            outs.append(pol.chunk(imgs, st, "pick up the white ball"))
        self.assertIsNone(pol.graph_error)
        self.assertEqual(len(pol._graphs), 1)
        self.assertTrue(np.array_equal(outs[0], outs[1]))
        self.assertLess(float(np.abs(outs[0] - outs[2]).max()), 1e-2 * max(1.0, float(np.abs(outs[2]).max())))
        pol._gen.manual_seed(7)
        pol.use_graph = True
        other = pol.chunk(imgs, st, "push the white ball then place it in the boat")   # another length: a new graph
        self.assertEqual(len(pol._graphs), 2)
        self.assertEqual(other.shape, (16, 14))

    def test_encoder_sha_mismatch_refused(self):
        from vla import encoder as E
        net = self.net()
        p = os.path.join(self.tmp.name, "mm.pt")
        self.ckpt(net, p)
        other = os.path.join(self.tmp.name, "other.pt")
        E.fake(other, WORDS, seed=2)
        with self.assertRaises(ValueError) as cm:
            N.load_policy(p, other, "cpu")
        self.assertIn("refused", str(cm.exception))

    def test_no_clamp_in_chunk(self):
        """A target far outside the training range comes back as is: nothing clips the model's output."""
        net = self.net()
        with torch.no_grad():
            net.action_out.weight.zero_()
            net.action_out.bias.fill_(-100.0)     # velocity -100 -> x = noise + 100 (normalised)
        p = os.path.join(self.tmp.name, "far.pt")
        norm = {"state": {"center": [0.0] * 14, "scale": [1.0] * 14},
                "action": {"center": [0.01] * 14, "scale": [0.02] * 14}}   # trained on a tiny range
        self.ckpt(net, p, norm=norm)
        pol = N.load_policy(p, self.enc_path, "cpu")
        imgs = {c: np.zeros((96, 96, 3), dtype=np.uint8) for c in pol.cams}
        out = pol.chunk(imgs, np.full(14, 50.0, dtype=np.float32), "pick up the ball")
        self.assertTrue(np.isfinite(out).all())
        self.assertGreater(float(out.min()), 50.0)     # state 50 + ~ 100 * 0.02 + 0.01, far beyond anything seen
        self.assertAlmostEqual(float(out.mean()), 52.01, delta=0.2)
        # an absolute-mode checkpoint (no action_mode field): the rows as is, no state added, still unclipped
        net.cfg.pop("action_mode")
        p2 = os.path.join(self.tmp.name, "far-abs.pt")
        self.ckpt(net, p2, norm=norm)
        pol2 = N.load_policy(p2, self.enc_path, "cpu")
        self.assertEqual(pol2.action_mode, "absolute")
        out2 = pol2.chunk(imgs, np.full(14, 50.0, dtype=np.float32), "pick up the ball")
        self.assertAlmostEqual(float(out2.mean()), 2.01, delta=0.2)


if __name__ == "__main__":
    unittest.main()
