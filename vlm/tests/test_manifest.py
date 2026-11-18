"""vlm/manifest.py: every file by sha256, every cell train, holdback never in train; verify fails closed."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from vlm import data as D
from vlm import manifest as M
from vlm.tests import fixture as F


class ManifestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.fx = F.make(root)
        cls.kw = dict(exams_dir=cls.fx["exams"], sealed_roots=(str(cls.fx["sealed"]),))
        cls.ref = root / "ref"
        cls.res = D.build(cls.ref, cls.fx["runs"], {}, cls.fx["exam"], [F.LIN], embed=False, ledger={}, **cls.kw)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(dir=self.tmp.name))
        shutil.rmtree(self.d)
        shutil.copytree(self.ref, self.d)
        self.man = json.loads((self.d / "manifest.json").read_text())

    def verify(self, man=None):
        M.verify(self.d, man or self.man, self.fx["exam"])

    def test_ok_and_sums(self):
        self.verify()
        sums = M.sha256sums(self.man)
        self.assertEqual(len(sums.splitlines()), len(self.man["files"]))
        line = next(x for x in sums.splitlines() if x.endswith("  train.jsonl"))
        self.assertEqual(line.split()[0], hashlib.sha256((self.d / "train.jsonl").read_bytes()).hexdigest())
        for c in self.man["cells"].values():
            self.assertEqual(c["split"], "train")
            self.assertEqual(c["check"], "ok")
            name = next(k for k, v in self.man["cells"].items() if v is c)
            self.assertEqual(c["holdback"], M.holdback_of(name, 7, c["scenario"], c["seed"]))
        self.assertEqual(self.man["holdback_by"], "scenario#seed")

    def test_scene_in_both_splits_refused(self):
        # MAIN (the day) and rehearsal s940100 replay one scene: flip one cell's split -> refused
        cells = self.man["cells"]
        same = [k for k, c in cells.items() if c["scenario"] == "P4a/nominal/reg" and c["seed"] == 940100]
        self.assertEqual(len(same), 2)
        man = json.loads(json.dumps(self.man))
        man["holdback_mod"] = None              # past the per-cell rule: the scene check still holds
        man["cells"][same[0]]["holdback"] = not man["cells"][same[0]]["holdback"]
        rows = {s: [json.loads(x) for x in (self.d / f"{s}.jsonl").read_text().splitlines()] for s in ("train", "holdback")}
        moved = [e for s in rows for e in rows[s] if e["cell"] == same[0]]
        for s in rows:
            rows[s] = [e for e in rows[s] if e["cell"] != same[0]]
        rows["holdback" if man["cells"][same[0]]["holdback"] else "train"] += moved
        for s in rows:
            self._rewrite(s, rows[s], man)
        with self.assertRaisesRegex(M.LeakError, "in both splits"):
            self.verify(man)

    def test_old_manifest_by_cell(self):
        man = json.loads(json.dumps(self.man))
        del man["holdback_by"]
        for name, c in man["cells"].items():
            if c["holdback"] != M.holdback_of(name, 7):
                with self.assertRaisesRegex(M.LeakError, "holdback rule"):
                    self.verify(man)
                return

    def test_tampered_file(self):
        img = next((self.d / "images").iterdir())
        img.write_bytes(img.read_bytes() + b"x")
        with self.assertRaises(M.LeakError):
            self.verify()

    def test_extra_file(self):
        (self.d / "notes.txt").write_text("hi")
        with self.assertRaises(M.LeakError):
            self.verify()
        (self.d / "notes.txt").unlink()
        data = F.jpeg("extra")
        (self.d / "images" / f"{hashlib.sha256(data).hexdigest()}.jpg").write_bytes(data)
        with self.assertRaisesRegex(M.LeakError, "added"):
            self.verify()

    def test_link(self):
        img = sorted((self.d / "images").iterdir())[0]
        target = self.d.parent / "outside.jpg"
        shutil.copyfile(img, target)
        img.unlink()
        os.symlink(target, img)
        with self.assertRaisesRegex(M.LeakError, "link"):
            self.verify()

    def test_bad_paths_in_manifest(self):
        for rel in ("/etc/passwd", "../x.jpg", "images/../train.jsonl"):
            man = json.loads(json.dumps(self.man))
            man["files"][rel] = {"sha256": "0" * 64, "bytes": 1}
            with self.assertRaises(M.LeakError, msg=rel):
                self.verify(man)

    def _rewrite(self, split, rows, man):
        p = self.d / f"{split}.jsonl"
        p.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
        man["files"][f"{split}.jsonl"] = {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                                         "bytes": p.stat().st_size}

    def test_dev_cell_smuggled_into_train(self):
        rows = [json.loads(x) for x in (self.d / "train.jsonl").read_text().splitlines()]
        dev = f"{F.LIN}/{F.REH}/P4a-nominal-hard-s960011"
        bad = dict(rows[0], id="f" * 16, cell=dev)
        man = json.loads(json.dumps(self.man))
        self._rewrite("train", rows + [bad], man)
        with self.assertRaisesRegex(M.LeakError, "not a checked train cell"):
            self.verify(man)
        man["cells"][dev] = {"lineage": F.LIN, "split": "train", "seed": 960011, "scenario": "P4a/nominal/hard",
                             "task": "P4a", "phase": "rehearse", "holdback": M.holdback_of(dev, 7), "n": 1,
                             "check": "ok"}
        with self.assertRaisesRegex(M.LeakError, "outside the train split"):
            self.verify(man)
        dev2 = f"{F.LIN}/rounds/g1-x/shifts/dev-off/P4a-nominal-reg-s940101"
        man["cells"][dev2] = dict(man["cells"].pop(dev), seed=940101, scenario="P4a/nominal/reg")
        with self.assertRaises(M.LeakError):
            self.verify(man)

    def test_holdback_never_in_train(self):
        hold = [json.loads(x) for x in (self.d / "holdback.jsonl").read_text().splitlines()]
        train = [json.loads(x) for x in (self.d / "train.jsonl").read_text().splitlines()]
        self.assertTrue(hold and train)
        man = json.loads(json.dumps(self.man))
        self._rewrite("train", train + hold[:1], man)
        self._rewrite("holdback", hold[1:], man)
        with self.assertRaisesRegex(M.LeakError, "held back"):
            self.verify(man)
        # flipping the cell's flag in the manifest breaks the holdback rule instead
        man["cells"][hold[0]["cell"]]["holdback"] = False
        if all(h["cell"] != hold[0]["cell"] for h in hold[1:]):
            with self.assertRaisesRegex(M.LeakError, "holdback rule"):
                self.verify(man)

    def test_build_manifest_refuses_non_train_cell(self):
        rows = [json.loads(x) for s in ("train", "holdback") for x in (self.d / f"{s}.jsonl").read_text().splitlines()]
        cells = {c: {"scenario": v["scenario"], "seed": v["seed"], "split": "train", "lineage": F.LIN}
                 for c, v in self.man["cells"].items()}
        M.build_manifest(self.d, rows, self.fx["exam"], cells=cells, holdback_mod=7)
        c0 = rows[0]["cell"]
        bad = dict(cells, **{c0: dict(cells[c0], seed=961010)})
        with self.assertRaisesRegex(M.LeakError, "guard|outside"):
            M.build_manifest(self.d, rows, self.fx["exam"], cells=bad, holdback_mod=7)
        sealed = dict(cells, **{c0: dict(cells[c0], dir=os.path.realpath("/data/jane-hegemon/sealed/x"))})
        with self.assertRaisesRegex(M.LeakError, "sealed"):
            M.build_manifest(self.d, rows, self.fx["exam"], cells=sealed, holdback_mod=7)
        with self.assertRaisesRegex(M.LeakError, "not the examples"):
            M.build_manifest(self.d, rows[1:], self.fx["exam"], cells=cells, holdback_mod=7)
        # without the cell records: each cell's spec.json is read under the runs root
        M.build_manifest(self.d, rows, self.fx["exam"], holdback_mod=7, runs_root=self.fx["runs"])

    def test_cell_path_problem(self):
        self.assertIsNone(M.cell_path_problem(F.MAIN))
        for bad in ("lineage-3/rounds/g1/shifts/dev-off/c", "lineage-3/rounds/g1/shifts/g0-guard/c", "/abs/x",
                    "lineage-3/../x/y", "lineage-3/shared/heldout-1/c", "lineage-3/rounds/g1/night/x/c"):
            self.assertIsNotNone(M.cell_path_problem(bad), bad)


if __name__ == "__main__":
    unittest.main()
