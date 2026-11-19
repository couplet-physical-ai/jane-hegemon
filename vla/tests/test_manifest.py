"""vla/manifest.py: the hand skill's leak check (D59). Stdlib only (fixture episodes from test_data.fake_episode)."""
import copy
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from night.trainset import LeakError
from vla import data as VD
from vla import manifest as M
from vla.tests.test_data import EXAM, FAMILIES, WO, cell, fake_episode

ARC = {"episodes": [
    {"id": "nominal/000000", "task": "P5", "seed": 3000, "holdback": False},
    {"id": "nominal/000001", "task": "P5", "seed": 3007, "holdback": True},
    {"id": "dagger/000002", "task": "P4a", "seed": 401000, "holdback": False},
]}


def shard(d: Path, aid: str, task: str, seed: int, source="archive", hold=False, **kw) -> dict:
    name = aid.replace("/", "-") + ".npz"
    meta = {"source": source, "task": task, "scenario": f"archive/x/{task}", "seed": seed, "split": "train",
            "instruction": WO, "archive_id": aid, "holdback": hold, "origin": aid, **kw}
    p = fake_episode(d / name, meta)
    return {"source": source, "task": task, "seed": seed, "split": "train", "file": name, "holdback": hold,
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "archive_id": aid}


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.runs = root / "runs"
        self.run = self.runs / "lineage-x"
        self.shards = root / "shards"
        self.old_root = M.RUNS_ROOT
        M.RUNS_ROOT = os.path.realpath(self.runs)
        self.a0 = shard(self.shards, "nominal/000000", "P5", 3000)
        self.a1 = shard(self.shards, "nominal/000001", "P5", 3007, hold=True)
        self.a2 = shard(self.shards, "dagger/000002", "P4a", 401000, source="corrections")
        cell(self.run, "day-a", "P4a/nominal/reg", 940100)
        cell(self.run, "rehearse-base-a", "P4a/nominal/hard", 940120, phase="rehearse")
        self.lin = VD.scan_run(self.run, EXAM, families=FAMILIES, ledger={})
        self.assertEqual(len(self.lin), 2)
        self.sel = {"train": [self.a0, self.a2, *self.lin], "holdback": [self.a1], "seed": 0, "rules": {}}
        self.bundle = root / "bundle"

    def tearDown(self):
        M.RUNS_ROOT = self.old_root
        self.tmp.cleanup()

    def build(self, sel=None, arc=ARC, holdback=True):
        sel = sel or self.sel
        M.stage_bundle(self.bundle, sel, self.shards, holdback=holdback)
        return M.build_manifest(self.bundle, sel, EXAM, arc)

    def refused(self, sel=None, arc=ARC, msg=None, mutate=None):
        sel = sel or self.sel
        M.stage_bundle(self.bundle, sel, self.shards, holdback=True)
        if mutate:
            mutate(self.bundle)
        with self.assertRaises(LeakError) as cm:
            M.build_manifest(self.bundle, sel, EXAM, arc)
        if msg:
            self.assertIn(msg, str(cm.exception))
        return str(cm.exception)

    def test_clean_bundle(self):
        man = self.build()
        self.assertEqual(man["counts"], {"holdback:archive": 1, "train:archive": 1, "train:corrections": 1,
                                         "train:shifts": 2})
        M.verify(self.bundle, man)
        sums = M.sha256sums(man)
        self.assertEqual(len(sums.splitlines()), 5)
        self.assertTrue(all(len(line.split("  ")[0]) == 64 for line in sums.splitlines()))
        self.assertEqual(json.loads((self.bundle / "manifest.json").read_text()), man)

    def test_tampered_file(self):
        man = self.build()
        p = self.bundle / "episodes" / self.a0["file"]
        p.write_bytes(p.read_bytes() + b"x")
        with self.assertRaises(LeakError):
            M.verify(self.bundle, man)
        with self.assertRaises(LeakError):          # and a rebuild sees it differs from the selection
            M.build_manifest(self.bundle, self.sel, EXAM, ARC)

    def test_symlink(self):
        def link(b):
            (b / "episodes" / "extra.npz").symlink_to(self.shards / self.a0["file"])
        self.refused(msg="link", mutate=link)

    def test_unknown_file(self):
        self.refused(msg="not in the selection", mutate=lambda b: (b / "episodes" / "stray.npz").write_bytes(b"x"))
        self.tearDown(), self.setUp()
        self.refused(msg="bundle carries", mutate=lambda b: (b / "notes.txt").write_text("x"))

    def test_p1_archive_episode(self):
        p1 = shard(self.shards, "nominal/000009", "P1", 3009)
        self.refused(sel={**self.sel, "train": [*self.sel["train"], p1]}, arc={"episodes": [
            *ARC["episodes"], {"id": "nominal/000009", "task": "P1", "seed": 3009}]}, msg="P1")

    def test_seed_over_900000(self):
        hi = shard(self.shards, "nominal/000010", "P5", 900123)
        self.refused(sel={**self.sel, "train": [*self.sel["train"], hi]}, arc={"episodes": [
            *ARC["episodes"], {"id": "nominal/000010", "task": "P5", "seed": 900123}]}, msg="900123")

    def test_not_in_archive(self):
        x = shard(self.shards, "nominal/000011", "P5", 3011)
        self.refused(sel={**self.sel, "train": [*self.sel["train"], x]}, msg="not a kept episode")

    def test_holdback_never_trained(self):
        self.refused(sel={**self.sel, "train": [*self.sel["train"], self.a1], "holdback": []}, msg="holdback")

    def test_dev_cell(self):
        d = cell(self.run, "day-a", "P4a/nominal/reg", 960010)
        rec = dict(self.lin[0], seed=960010, path=str(d / "vla_rec/episode.npz"),
                   sha256=hashlib.sha256((d / "vla_rec/episode.npz").read_bytes()).hexdigest())
        self.refused(sel={**self.sel, "train": [*self.sel["train"], rec]}, msg="seed")

    def test_heldout_looking_path(self):
        d = cell(self.run, "day-heldout-a", "P4a/nominal/reg", 940101)
        p = d / "vla_rec/episode.npz"
        rec = dict(self.lin[0], seed=940101, path=str(p), sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        self.refused(sel={**self.sel, "train": [*self.sel["train"], rec]}, msg="heldout")

    def test_dev_shift_dir_and_sealed(self):
        d = self.run / "rounds/g1/shifts/dev-off/P4a-nominal-reg-s940102"
        p = fake_episode(d / "vla_rec/episode.npz", {"split": "train", "seed": 940102, "scenario": "P4a/nominal/reg",
                                                     "source": "shifts"})
        rec = dict(self.lin[0], seed=940102, path=str(p), sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        self.refused(sel={**self.sel, "train": [*self.sel["train"], rec]}, msg="train shift dirs")
        self.assertIsNotNone(M._lineage_path_problem("/data/jane-hegemon/sealed/x/vla_rec/episode.npz"))

    def test_first_time_token(self):
        tok = "Fabc-0123abcd"
        p = fake_episode(self.run / "shared/day-a/ft-cell/vla_rec/episode.npz",
                         {"split": "train", "seed": 940103, "scenario": tok, "source": "shifts"})
        rec = {"source": "shifts", "task": "T401", "scenario": tok, "seed": 940103, "split": "train", "path": str(p),
               "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        self.refused(sel={**self.sel, "train": [*self.sel["train"], rec]}, msg="first-time")

    def test_archive_sha_pinned(self):
        arc = Path(self.tmp.name) / "archive.json"
        arc.write_text(json.dumps(ARC))
        exam = copy.deepcopy(EXAM)
        exam["vla"] = {"encoder": {"name": "e", "sha256": "a" * 64}, "archive": {"manifest_sha256": "f" * 64}}
        M.stage_bundle(self.bundle, self.sel, self.shards, holdback=True)
        with self.assertRaises(LeakError):
            M.build_manifest(self.bundle, self.sel, exam, arc)
        exam["vla"]["archive"]["manifest_sha256"] = hashlib.sha256(arc.read_bytes()).hexdigest()
        man = M.build_manifest(self.bundle, self.sel, exam, arc)
        self.assertEqual(len(man["files"]), 5)

    def test_missing_training_episode(self):
        def drop(b):
            (b / "episodes" / self.a0["file"]).unlink()
        self.refused(msg="missing", mutate=drop)


if __name__ == "__main__":
    unittest.main()
