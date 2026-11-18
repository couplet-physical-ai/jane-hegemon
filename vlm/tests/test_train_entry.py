"""vlm/train/entry.py + vlm/train/metrics.py + vlm/base.py: the pure parts (no torch, no network, no AWS)."""
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from vlm import base as VB
from vlm import key as K
from vlm.train import entry as E
from vlm.train import metrics as M


def _tar(path: Path, members):
    """members: [(TarInfo-like spec)] -> a tarball."""
    with tarfile.open(path, "w") as tf:
        for name, kind, data in members:
            ti = tarfile.TarInfo(name)
            if kind == "file":
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            elif kind == "dir":
                ti.type = tarfile.DIRTYPE
                tf.addfile(ti)
            elif kind == "symlink":
                ti.type, ti.linkname = tarfile.SYMTYPE, data
                tf.addfile(ti)
            elif kind == "hardlink":
                ti.type, ti.linkname = tarfile.LNKTYPE, data
                tf.addfile(ti)


class MetricsTest(unittest.TestCase):
    def test_accuracy_and_balanced(self):
        truth = ["a", "a", "a", "b"]
        pred = ["a", "a", "a", "a"]
        self.assertEqual(M.accuracy(truth, pred), 0.75)
        self.assertEqual(M.balanced_accuracy(truth, pred), 0.5)     # recall a = 1, b = 0
        self.assertEqual(M.balanced_accuracy(["a", "b"], ["a", "b"]), 1.0)
        self.assertIsNone(M.balanced_accuracy([], []))

    def test_auroc(self):
        self.assertEqual(M.auroc([True, True, False, False], [0.9, 0.8, 0.2, 0.1]), 1.0)
        self.assertEqual(M.auroc([True, True, False, False], [0.1, 0.2, 0.8, 0.9]), 0.0)
        self.assertEqual(M.auroc([True, False], [0.5, 0.5]), 0.5)          # a tie counts half
        self.assertAlmostEqual(M.auroc([True, False, True, False], [0.9, 0.7, 0.6, 0.1]), 0.75)
        self.assertIsNone(M.auroc([True, True], [0.1, 0.2]))

    def test_ece(self):
        # all right at confidence 1.0 -> 0; all wrong at confidence 0.95 -> 0.95
        self.assertEqual(M.ece(["a", "b"], ["a", "b"], [1.0, 1.0]), 0.0)
        self.assertAlmostEqual(M.ece(["a", "b"], ["b", "a"], [0.95, 0.95]), 0.95)
        # two bins: [0.6] right (|1-0.6|), [0.9] wrong (|0-0.9|), equal weight
        self.assertAlmostEqual(M.ece(["a", "a"], ["a", "b"], [0.6, 0.9]), (0.4 + 0.9) / 2)

    def test_coverage_at_precision(self):
        truth = ["a"] * 20
        pred = ["a"] * 19 + ["b"]
        # the wrong answer is the least confident: 19 right first, then 19/20 = 0.95 -> everything covered
        conf = [0.99 - 0.01 * i for i in range(20)]
        self.assertEqual(M.coverage_at_precision(truth, pred, conf), 1.0)
        # the wrong answer is the most confident: top-1 precision 0, top-k = (k-1)/k >= 0.95 needs k >= 20
        conf2 = [0.5] * 19 + [0.99]
        self.assertEqual(M.coverage_at_precision(truth, pred, conf2), 1.0)
        pred3 = ["a"] * 18 + ["b", "b"]
        conf3 = [0.9] * 18 + [0.99, 0.98]
        self.assertEqual(M.coverage_at_precision(truth, pred3, conf3), 0.0)
        self.assertEqual(M.coverage_at_precision(truth, pred3, [0.9] * 18 + [0.1, 0.1]), 0.9)

    def test_at_min_p_and_table(self):
        r = M.at_min_p(["a", "a", "b"], ["a", "b", "b"], [0.9, 0.95, 0.5], 0.85)
        self.assertAlmostEqual(r["share"], 2 / 3)
        self.assertEqual(r["agreement"], 0.5)
        rows = [{"truth": "yes", "pred": "yes", "conf": 0.9, "score": 0.9},
                {"truth": "no", "pred": "no", "conf": 0.8, "score": 0.2}]
        t = M.table(rows, 0.85, positive="yes")
        self.assertEqual((t["n"], t["agreement"], t["balanced_accuracy"], t["auroc"]), (2, 1.0, 1.0, 1.0))
        self.assertEqual(t["truth_counts"], {"no": 1, "yes": 1})

    def test_enabled(self):
        two = {"truth_counts": {"yes": 8, "no": 12}}
        tuned = {"hand": {"n": 20, "balanced_accuracy": 0.9, "coverage_at_95": 0.5, **two},
                 "monitor": {"n": 20, "balanced_accuracy": 0.6, "coverage_at_95": 0.1},
                 "next": {"n": 3, "balanced_accuracy": 1.0, "coverage_at_95": 1.0},
                 "where": {"n": 20, "balanced_accuracy": 0.9, "coverage_at_95": 0.2}}
        base = {"hand": {"n": 20, "balanced_accuracy": 0.5, "coverage_at_95": 0.0},
                "monitor": {"n": 20, "balanced_accuracy": 0.7, "coverage_at_95": 0.0},
                "where": {"n": 20, "balanced_accuracy": 0.5, "coverage_at_95": 0.3}}
        for q in ("monitor", "next", "where"):
            tuned[q].update(two)
        self.assertEqual(M.enabled(tuned, base), ["hand"])   # monitor: worse; next: too few; where: less coverage
        one = {**tuned, "hand": {**tuned["hand"], "truth_counts": {"no": 20}}}
        self.assertEqual(M.enabled(one, base), [])           # one truth class: balanced accuracy says nothing
        thin = {**tuned, "hand": {**tuned["hand"], "truth_counts": {"no": 17, "yes": 3}}}
        self.assertEqual(M.enabled(thin, base), [])

    def test_argmax(self):
        self.assertEqual(M.argmax({"a": 0.2, "b": 0.5, "c": 0.3}), "b")
        self.assertEqual(M.argmax({"a": 0.5, "b": 0.5}), "a")


class EntryPureTest(unittest.TestCase):
    def test_parse_hyperparameters(self):
        cfg = {"model": {"lora_r": 8}}
        hp = E.parse_hyperparameters({"config": json.dumps(cfg), "mode": "train", "deadline_s": "1200",
                                      "min_p": "0.9", "base_sha256": "ab" * 32})
        self.assertEqual(hp["config"], cfg)
        self.assertEqual((hp["deadline_s"], hp["min_p"], hp["mode"]), (1200, 0.9, "train"))
        self.assertEqual(hp["base_sha256"], "ab" * 32)
        hp2 = E.parse_hyperparameters({"config": json.dumps(json.dumps(cfg)), "mode": '"eval"', "deadline_s": 60})
        self.assertEqual((hp2["config"], hp2["mode"]), (cfg, "eval"))
        with self.assertRaises(ValueError):
            E.parse_hyperparameters({"config": "{}", "mode": "serve"})
        with self.assertRaises(ValueError):
            E.parse_hyperparameters({"mode": "train"})

    def test_safe_extract(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            good = d / "good.tar"
            _tar(good, [("snap", "dir", None), ("snap/config.json", "file", b"{}"), ("snap/w.safetensors", "file", b"x")])
            names = E.safe_extract(good, d / "out")
            self.assertIn("snap/config.json", names)
            self.assertEqual(E.find_dir(d / "out", "config.json"), d / "out" / "snap")
            for i, bad in enumerate(([("../evil", "file", b"x")], [("/abs", "file", b"x")],
                                     [("a/../../evil", "file", b"x")], [("ln", "symlink", "/etc/passwd")],
                                     [("f", "file", b"x"), ("h", "hardlink", "f")])):
                t = d / f"bad{i}.tar"
                _tar(t, bad)
                with self.assertRaises(ValueError, msg=bad):
                    E.safe_extract(t, d / f"o{i}")
                self.assertFalse((d / "evil").exists())
            # a refused archive writes nothing (all members are checked first)
            t = d / "mixed.tar"
            _tar(t, [("ok.txt", "file", b"x"), ("../evil2", "file", b"x")])
            with self.assertRaises(ValueError):
                E.safe_extract(t, d / "om")
            self.assertFalse((d / "om" / "ok.txt").exists())

    def test_channel(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            ch = d / "data" / "dataset"
            ch.mkdir(parents=True)
            _tar(ch / "dataset-abc.tar", [("ds/train.jsonl", "file", b""), ("ds/holdback.jsonl", "file", b"")])
            got = E.channel(ch, "train.jsonl", d / "work")
            self.assertEqual(got, d / "work" / "dataset" / "ds")
            plain = d / "data" / "base"
            (plain / "snap").mkdir(parents=True)
            (plain / "snap" / "config.json").write_text("{}")
            self.assertEqual(E.channel(plain, "config.json", d / "work"), plain / "snap")
            with self.assertRaises(FileNotFoundError):
                E.channel(d / "work", "nothing.here", d / "w2")

    def test_soft_target_and_rows(self):
        row = {"id": "1", "q": "monitor", "choices": K.QUESTIONS["monitor"]["choices"],
               "target": {"CONTINUE": 2.0, "PAUSE": 1.0, "ABORT_STAGE": 1.0}}
        self.assertEqual(E.soft_target(row), [0.5, 0.25, 0.25])
        with self.assertRaises(ValueError):
            E.soft_target({**row, "choices": ["PAUSE", "CONTINUE", "ABORT_STAGE"]})
        with self.assertRaises(ValueError):
            E.soft_target({**row, "target": {}})
        cfg = K.check_config({"data": {"sources": {"jev": 2.0, "gt": 0.0}, "questions": ["monitor", "hand"]},
                              "model": {"cams": ["top", "wrist_l"]}}, {})
        rows = [{**row, "source": "jev", "weight": 0.5, "images": {"top": "a", "wrist_r": "b", "wrist_l": "c"}},
                {**row, "source": "gt", "images": {"top": "a"}},                         # source weight 0: dropped
                {**row, "source": "jev", "q": "next", "images": {"top": "a"}},          # not a config question
                {**row, "source": "jev", "images": {"wrist_l": "a"}},                   # no top camera
                {"id": "2", "q": "hand", "choices": ["yes", "no"], "target": {"yes": 1}, "source": "jev",
                 "images": {"top": "x"}}]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "train.jsonl"
            p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
            got = E.load_rows(p, cfg)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]["_cams"], ["top", "wrist_l"])
        self.assertEqual(got[0]["_w"], 1.0)
        self.assertEqual(got[1]["_t"], [1.0, 0.0])

    def test_hidden_modules(self):
        import importlib.util
        self.assertIn("tilelang", E.HIDDEN)
        with self.assertRaises(ModuleNotFoundError):
            import tilelang  # noqa: F401
        with self.assertRaises(ModuleNotFoundError) as cm:
            importlib.util.find_spec("tilelang")
        self.assertEqual(cm.exception.name, "tilelang")
        self.assertIsNotNone(importlib.util.find_spec("json"))

    def test_per_q_and_min_p(self):
        cfg = K.check_config({}, {})
        rows = [{"id": str(i), "q": "placed" if i < 30 else "hand", "choices": ["yes", "no"], "target": {"yes": 1},
                 "source": "gt" if i < 30 else "jev", "images": {"top": "x"}} for i in range(35)]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "train.jsonl"
            p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
            got = E.load_rows(p, cfg, per_q=10)
            self.assertEqual(sum(r["q"] == "placed" for r in got), 10)
            self.assertEqual(sum(r["q"] == "hand" for r in got), 5)
            self.assertEqual([r["id"] for r in got], [r["id"] for r in E.load_rows(p, cfg, per_q=10)])
            self.assertEqual(len(E.load_rows(p, cfg, limit=7)), 7)
        self.assertEqual(E.config_min_p({}), 0.85)
        self.assertEqual(E.config_min_p({"settle": {"min_p": 0.9}}), 0.9)

    def test_batches_lr_and_targets(self):
        a = E.batches(10, 4, 61, 0)
        self.assertEqual(sorted(i for b in a for i in b), list(range(10)))
        self.assertEqual([len(b) for b in a], [4, 4, 2])
        self.assertEqual(a, E.batches(10, 4, 61, 0))
        self.assertNotEqual(a, E.batches(10, 4, 61, 1))
        self.assertAlmostEqual(E.lr_at(0, 100, 1e-4), 1e-4 / 3)
        self.assertAlmostEqual(E.lr_at(3, 100, 1e-4), 1e-4)
        self.assertAlmostEqual(E.lr_at(100, 100, 1e-4), 0.0)
        import re
        rx = re.compile(E.target_regex("attn"))
        self.assertTrue(rx.match("base_model.model.model.language_model.layers.3.self_attn.q_proj"))
        self.assertTrue(rx.match("model.language_model.layers.0.linear_attn.in_proj_qkv"))
        self.assertFalse(rx.match("model.language_model.layers.0.mlp.up_proj"))
        self.assertFalse(rx.match("model.visual.blocks.0.attn.qkv"))
        self.assertFalse(rx.match("model.visual.merger.linear_fc1"))
        self.assertTrue(re.match(E.target_regex("attn_mlp"), "model.language_model.layers.0.mlp.up_proj"))
        self.assertEqual(E.pct([1, 2, 3, 4], 0.5), 2)
        self.assertEqual(E.pct(list(range(1, 101)), 0.95), 95)


class AdapterSumsTest(unittest.TestCase):
    def test_finalize_accepts_the_entry_sums(self):
        from vlm.sm import finalize as F
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "adapter").mkdir()
            (out / "adapter" / "adapter_model.safetensors").write_bytes(b"weights")
            (out / "adapter" / "adapter_config.json").write_text("{}")
            (out / "adapter" / "look.json").write_text('{"questions": ["hand"]}')
            sums = E.write_adapter_sums(out)
            self.assertEqual(sorted(sums), ["adapter_config.json", "adapter_model.safetensors", "look.json"])
            self.assertEqual(F.verify_adapter(out), sums)
            (out / "adapter" / "look.json").write_text("{}")
            with self.assertRaises(F.FinalizeError):
                F.verify_adapter(out)


class BaseTest(unittest.TestCase):
    def test_pack_is_deterministic(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "snap"
            src.mkdir()
            (src / "config.json").write_text('{"a": 1}')
            (src / "model.safetensors").write_bytes(b"\0" * 1000)
            (src / "x.part").write_text("partial")      # ignored
            s1 = VB.pack(src, "qwen", d / "a.tar")
            import os
            os.utime(src / "config.json", (1, 1))
            s2 = VB.pack(src, "qwen", d / "b.tar")
            self.assertEqual(s1, s2)
            self.assertEqual(s1, VB.sha256_file(d / "a.tar"))
            self.assertEqual(VB.tar_members(d / "a.tar"), ["qwen", "qwen/config.json", "qwen/model.safetensors"])
            with tarfile.open(d / "a.tar") as tf:
                for m in tf.getmembers():
                    self.assertEqual((m.mtime, m.uid, m.gid), (0, 0, 0))
            # the training entry can unpack it
            E.safe_extract(d / "a.tar", d / "x")
            self.assertEqual(E.find_dir(d / "x", "config.json"), d / "x" / "qwen")

    def test_wanted_and_pins(self):
        self.assertTrue(VB.wanted("model.safetensors-00001-of-00001.safetensors"))
        self.assertTrue(VB.wanted("chat_template.jinja"))
        self.assertFalse(VB.wanted("README.md"))
        self.assertFalse(VB.wanted("sub/model.safetensors"))
        for b in VB.BASES.values():
            self.assertEqual(len(b["revision"]), 40)

    def test_upload_never_overwrites(self):
        class S3:
            def __init__(self, size):
                self.size, self.put = size, []

            def head_object(self, Bucket, Key):
                if self.size is None:
                    e = Exception("404")
                    e.response = {"Error": {"Code": "404"}}
                    raise e
                return {"ContentLength": self.size}

            def upload_file(self, path, bucket, key, ExtraArgs):
                self.put.append(key)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.tar"
            p.write_bytes(b"abc")
            s3 = S3(None)
            VB.upload(p, "f" * 64, log=lambda *_: None, s3=s3)
            self.assertEqual(s3.put, [f"{VB.S3_PREFIX}{'f' * 64}.tar"])
            s3 = S3(3)
            VB.upload(p, "f" * 64, log=lambda *_: None, s3=s3)
            self.assertEqual(s3.put, [])
            with self.assertRaises(SystemExit):
                VB.upload(p, "f" * 64, log=lambda *_: None, s3=S3(4))


if __name__ == "__main__":
    unittest.main()
