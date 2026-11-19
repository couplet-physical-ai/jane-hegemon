"""floor/vlmnet.py: the pure parts (letters, the readout, frames, adapter hashing); torch cases skip without torch."""
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from floor import vlmnet as N
from vlm import key as K

HAS_PIL = importlib.util.find_spec("PIL") is not None
HAS_NP = importlib.util.find_spec("numpy") is not None


class PureTest(unittest.TestCase):
    def test_import_is_cheap(self):
        import subprocess
        out = subprocess.run([sys.executable, "-c", "import sys, floor.vlmnet, vlm.train.entry, vlm.bench; "
                              "print(sorted(m for m in ('torch', 'transformers', 'peft', 'PIL', 'numpy') if m in sys.modules))"],
                             capture_output=True, text=True, timeout=60, cwd=str(Path(__file__).resolve().parents[2]))
        self.assertEqual(out.stdout.strip(), "[]", out.stderr)

    def test_letters_and_answer(self):
        self.assertEqual(N.letters("monitor"), ["A", "B", "C"])
        self.assertEqual(N.letters("next"), ["A", "B", "C", "D", "E"])
        r = N.answer("hand", [2.0, 0.0])
        self.assertEqual(r["choice"], "yes")
        self.assertAlmostEqual(r["p"], 1 / (1 + 2.718281828459045 ** -2), places=6)
        self.assertAlmostEqual(sum(r["probs"].values()), 1.0)
        # extra letters beyond the question's choices are ignored
        r2 = N.answer("go_on", [0.0, 1.0, 50.0, 50.0])
        self.assertEqual(r2["choice"], "STOP")
        self.assertEqual(set(r2["probs"]), {"GO_ON", "STOP"})
        p = N.softmax([1000.0, 1000.0])          # no overflow
        self.assertEqual(p, [0.5, 0.5])

    def test_letter_ids_single_tokens(self):
        class Tok:
            def encode(self, s, add_special_tokens=False):
                return [ord(s)] if len(s) == 1 else [1, 2]
        self.assertEqual(N.letter_ids(Tok()), [ord(a) for a in K.LETTERS])

        class Bad(Tok):
            def encode(self, s, add_special_tokens=False):
                return [1, 2]
        with self.assertRaises(ValueError):
            N.letter_ids(Bad())

    def test_order_cams_and_messages(self):
        self.assertEqual(N.order_cams(None, {"wrist_r": 1, "top": 1}), ["top", "wrist_r"])
        self.assertEqual(N.order_cams(["wrist_l", "top"], {"wrist_r": 1, "top": 1, "wrist_l": 1}), ["top", "wrist_l"])
        with self.assertRaises(ValueError):
            N.order_cams(None, {"wrist_l": 1})
        m = N.messages("hand", {"task": "carry"}, ["top", "wrist_l"])
        content = m[0]["content"]
        self.assertEqual([c["type"] for c in content], ["image", "image", "text"])
        self.assertEqual(content[-1]["text"], K.prompt("hand", {"task": "carry"}, ("top", "wrist_l")))

    def test_size_kwargs(self):
        s = N.size_kwargs(256)["size"]
        self.assertEqual(s["longest_edge"], 256 * 256)
        self.assertLessEqual(s["shortest_edge"], 32 * 32)    # 256 x 192 is never upscaled

    def test_adapter_sha256(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "adapter_model.safetensors").write_bytes(b"w")
            (d / "adapter_config.json").write_text("{}")
            a = N.adapter_sha256(d)
            self.assertEqual(a, N.adapter_sha256(d))
            (d / "look.json").write_text("{}")
            b = N.adapter_sha256(d)
            self.assertNotEqual(a, b)
            (d / "adapter_config.json").write_text('{"r": 8}')
            self.assertNotEqual(b, N.adapter_sha256(d))

    def test_snapshot_dir(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "qwen").mkdir()
            (d / "qwen" / "config.json").write_text("{}")
            self.assertEqual(N.snapshot_dir(d), d / "qwen")
            self.assertEqual(N.snapshot_dir(d / "qwen"), d / "qwen")
            (d / "other").mkdir()
            (d / "other" / "config.json").write_text("{}")
            with self.assertRaises(FileNotFoundError):
                N.snapshot_dir(d)

    def test_load_refuses_wrong_adapter_sha(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "snap").mkdir()
            (d / "snap" / "config.json").write_text("{}")
            (d / "ad").mkdir()
            (d / "ad" / "adapter_config.json").write_text("{}")
            with self.assertRaises(ValueError):       # checked before any model is loaded
                N.load(d / "snap", d / "ad", "cpu", sha256="0" * 64)


@unittest.skipUnless(HAS_PIL and HAS_NP, "needs PIL and numpy")
class PrepTest(unittest.TestCase):
    def test_prep_matches_the_logger(self):
        import numpy as np
        from PIL import Image
        rng = np.random.default_rng(0)
        rgb = rng.integers(0, 255, (480, 640, 3), dtype=np.uint8)
        # the lab logger (learning/novel/crystal.py _log_frames): resize to 256 max side, save JPEG q88
        im = Image.fromarray(rgb)
        s = 256 / max(im.size)
        im = im.resize((max(1, int(im.size[0] * s)), max(1, int(im.size[1] * s))))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=88)
        logged = np.asarray(Image.open(io.BytesIO(buf.getvalue())).convert("RGB"))
        got = N.prep(rgb)
        self.assertEqual(got.size, (256, 192))
        self.assertTrue(np.array_equal(np.asarray(got), logged))
        # the logged JPEG bytes decode to the same pixels (no second JPEG pass)
        self.assertTrue(np.array_equal(np.asarray(N.prep(buf.getvalue())), logged))
        # an RGBA frame drops alpha; a small frame is not upscaled
        small = N.prep(rng.integers(0, 255, (100, 120, 4), dtype=np.uint8))
        self.assertEqual(small.size, (120, 100))
        self.assertEqual(N.prep(rgb, px=512).size, (512, 384))


if __name__ == "__main__":
    unittest.main()
