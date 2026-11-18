"""vlm/data.py: train cells only, label mapping per kind, ground truth, holdback by whole cell, dedupe, determinism."""
import json
import re
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from vlm import data as D
from vlm import key as K
from vlm.tests import fixture as F


def _argmax(t):
    return max(t, key=t.get)


class DataTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = F.make(Path(self.tmp.name))
        self.kw = dict(exams_dir=self.fx["exams"], sealed_roots=(str(self.fx["sealed"]),))

    def tearDown(self):
        self.tmp.cleanup()

    def scan(self, **kw):
        ref, probs = Counter(), []
        cells = D.scan(self.fx["runs"], self.fx["exam"], [F.LIN], refused=ref, problems=probs, **{**self.kw, **kw})
        return cells, ref, probs

    def test_only_train_cells(self):
        read = []
        real_rows = D._rows

        def spy(p):
            read.append(str(p))
            return real_rows(p)
        with mock.patch.object(D, "_rows", spy):
            cells, ref, probs = self.scan()
            for c in cells:
                D.cell_examples(c)
        names = sorted(c["cell"] for c in cells)
        self.assertEqual(names, sorted([F.MAIN] + [f"{F.LIN}/{F.REH}/P4a-nominal-reg-s94010{i}" for i in range(8)]))
        reasons = {p["path"].rsplit("/", 1)[-1]: p["reason"] for p in probs}
        self.assertIn("split word 'dev-'", reasons["P4a-nominal-reg-s960010"])               # dev shift dir
        self.assertEqual(reasons["P4a-nominal-hard-s960011"], "cell_problem (exam)")       # dev seed in rehearsals
        self.assertIn("guard", reasons["P4a-nominal-reg-s961010"])
        self.assertEqual(reasons["T401-nominal-reg-s940100"], "cell_problem (exam)")       # first-time task
        self.assertEqual(reasons["P1-nominal-reg-s940100"], "cell_problem (exam)")
        self.assertEqual(reasons["P4a-nominal-hard-s940120"], "sealed")
        # the day linked from rounds/*/shifts/day is one cell (by realpath), named by its real path
        self.assertEqual(sum(1 for c in cells if "/shared/day-aaa/" in c["cell"]), 1)
        # labels / frames of refused cells are never opened
        for p in read:
            self.assertTrue(any(p.startswith(c["dir"]) for c in cells), p)

    def test_dev_seed_refused_even_with_train_spec(self):
        why = D.TS.cell_problem({"scenario": "P4a/nominal/reg", "seed": 960010}, self.fx["exam"])
        self.assertIn("outside the train split", why)

    def test_own_lineage_exam_required(self):
        (self.fx["exams"] / f"{F.LIN}.json").unlink()
        cells, ref, _ = self.scan()
        self.assertEqual(cells, [])
        self.assertGreater(ref["no exam for its lineage"], 0)
        # the own exam is checked too: a narrower lineage exam refuses what the default exam allows
        (self.fx["exams"] / f"{F.LIN}.json").write_text(json.dumps({**F.EXAM, "profiles": ["hard"]}))
        cells, ref, _ = self.scan()
        self.assertEqual(cells, [])
        self.assertGreater(ref["cell_problem (own lineage's exam)"], 0)

    def main_examples(self):
        cells, _, _ = self.scan()
        main = next(c for c in cells if c["cell"] == F.MAIN)
        sk = Counter()
        return D.cell_examples(main, sk), sk

    def test_label_mapping_per_kind(self):
        exs, sk = self.main_examples()
        by = {}
        for e in exs:
            by.setdefault((e["meta"]["t_obs"], e["q"], e["source"]), e)
        m = by[(1.0, "monitor", "jev")]
        self.assertEqual(m["target"], {"CONTINUE": 0.5, "PAUSE": 0.25, "ABORT_STAGE": 0.25})
        self.assertEqual(m["choices"], K.QUESTIONS["monitor"]["choices"])
        self.assertEqual(m["ctx"], {"task": D.TASK_TEXT["P4a"], "stage": "grasp: approach", "failure": "",
                                    "check": ""})
        self.assertEqual(by[(1.0, "hand", "jev")]["target"], {"yes": 0.25, "no": 0.75})
        nx = by[(2.0, "next", "jev")]
        self.assertEqual(_argmax(nx["target"]), "REGRASP")
        self.assertEqual(nx["ctx"]["failure"], "slipped")
        self.assertEqual(by[(2.0, "hand", "jev")]["target"], {"yes": 0.1, "no": 0.9})
        self.assertEqual(by[(3.0, "next", "jev")]["target"]["REGRASP"], 1.0)                   # one-hot choice
        self.assertNotIn((3.0, "hand", "jev"), by)
        g = by[(4.0, "go_on", "jev")]
        self.assertEqual(g["target"], {"GO_ON": 0.7, "STOP": 0.3})
        self.assertEqual(g["ctx"]["check"], "ball 3 mm off")
        self.assertEqual(by[(5.0, "hand", "jev")]["target"], {"yes": 0.2, "no": 0.8})           # hold
        j = by[(6.0, "next", "jane")]
        self.assertEqual(j["target"]["REPLAN_TO_OBSERVED"], 1.0)
        self.assertNotIn((7.0, "monitor", "jev"), by)                                         # L1: never a label
        self.assertNotIn((8.0, "monitor", "jev"), by)                                         # ok false
        self.assertEqual(sk["jev: ok false"], 1)
        for e in exs:
            self.assertAlmostEqual(sum(e["target"].values()), 1.0, places=5)
            self.assertEqual(set(e["target"]), set(e["choices"]))
            self.assertEqual(set(e["_frames"]), {"top", "wrist_l", "wrist_r"})
            self.assertRegex(e["id"], r"^[0-9a-f]{16}$")
            self.assertEqual(e["meta"]["lineage"], F.LIN)
            self.assertEqual(e["meta"]["condition"], "nominal")
            self.assertIn(K.prompt(e["q"], e["ctx"]).splitlines()[-1], ("Answer with one letter.",))

    def test_ground_truth(self):
        exs, sk = self.main_examples()
        gt = {(e["meta"]["t_obs"], e["q"]): _argmax(e["target"]) for e in exs if e["source"] == "gt"}
        want_where = {1.0: "source", 2.0: "gripper", 3.0: "bench", 4.0: "target", 5.0: "target", 6.0: "target",
                      7.0: "unseen", 8.0: "unseen"}
        want_placed = {1.0: "no", 2.0: "no", 3.0: "no", 4.0: "no", 5.0: "yes", 6.0: "no", 7.0: "no"}
        self.assertEqual({t: v for (t, q), v in gt.items() if q == "where"}, want_where)
        self.assertEqual({t: v for (t, q), v in gt.items() if q == "placed"}, want_placed)   # moving boat = no
        self.assertNotIn((50.0, "where"), gt)                                                  # |dt| > 0.15 s
        self.assertEqual(sk["gt: no trace entry within 0.15 s"], 1)
        self.assertFalse(any(e["q"] == "upright" for e in exs))

    def test_gt_edges(self):
        tr = F.trace()["trace"]
        self.assertEqual(D.gt_at(tr, 1.14)["where"], "source")
        self.assertIsNone(D.gt_at(tr, 10.16))
        sk = Counter()
        self.assertIsNone(D.gt_at([{"t": 0.0, "p": [0, 0, 0], "region": "shelf"}], 0.0, sk))
        self.assertEqual(sk["gt: unknown region 'shelf'"], 1)
        self.assertIsNone(D.gt_at([{"t": 0.0, "p": [0, 0, 0], "region": "boat"}], 0.0)["placed"])   # no speed

    def test_select_holdback_whole_cells_and_caps(self):
        cells, _, _ = self.scan()
        exs = [e for c in cells for e in D.cell_examples(c)]
        cfg = D._check_config_nokey({"data": {"max_per_cell": 2, "sources": {"jev": 1.0, "gt": 0.5}}})
        key = {"data": {"holdback_mod": 3}}
        sel = D.select(cfg, key, self.fx["exam"], exs)
        tc, hc = {e["cell"] for e in sel["train"]}, {e["cell"] for e in sel["holdback"]}
        self.assertTrue(tc and hc, (tc, hc))
        self.assertFalse(tc & hc)
        for e in sel["train"] + sel["holdback"]:
            self.assertEqual(e["cell"] in hc, D.holdback_of(e["cell"], 3))
        per = Counter((e["cell"], e["q"]) for e in sel["train"] + sel["holdback"])
        self.assertLessEqual(max(per.values()), 2)
        self.assertFalse(any(e["source"] == "jane" for e in sel["train"] + sel["holdback"]))   # weight 0 / absent
        self.assertTrue(all(e["weight"] == (0.5 if e["source"] == "gt" else 1.0) for e in sel["train"]))
        # Jev before ground truth inside the cap
        main = [e for e in sel["train"] + sel["holdback"] if e["cell"] == F.MAIN and e["q"] == "hand"]
        self.assertTrue(all(e["source"] == "jev" for e in main))
        self.assertEqual(D.select(cfg, key, self.fx["exam"], exs), sel)                       # deterministic

    def test_rebalance_by_condition(self):
        base = {"q": "where", "source": "gt", "choices": [], "target": {}, "ctx": {}, "_frames": {}}
        exs = []
        for i in range(30):
            cond = "nominal" if i < 24 else ("v1:nudge_ball" if i < 27 else "v1:pose_far")
            exs.append({**base, "id": f"{i:016x}", "cell": f"lineage-3/shared/day-a/c{i}",
                        "meta": {"task": "P4a", "condition": cond, "profile": "reg"}})
        cfg = D._check_config_nokey({"data": {"max_share": 0.5}})
        sel = D.select(cfg, {"data": {"holdback_mod": 50}}, None, exs)
        allx = sel["train"]
        share = Counter(e["meta"]["condition"] for e in allx)["nominal"] / len(allx)
        self.assertLessEqual(share, 0.5 + 1e-9)
        self.assertGreater(sel["dropped"]["rebalance by condition"], 0)

    def test_build_dedupe_and_deterministic(self):
        out = Path(self.tmp.name)
        a = D.build(out / "a", self.fx["runs"], {}, self.fx["exam"], [F.LIN], embed=False, ledger={}, **self.kw)
        b = D.build(out / "b", self.fx["runs"], {}, self.fx["exam"], [F.LIN], embed=False, ledger={}, **self.kw)
        self.assertEqual(a["manifest_sha256"], b["manifest_sha256"])
        self.assertEqual((out / "a" / "train.jsonl").read_bytes(), (out / "b" / "train.jsonl").read_bytes())
        imgs = list((out / "a" / "images").iterdir())
        refs = set()
        for s in ("train", "holdback"):
            for line in (out / "a" / f"{s}.jsonl").read_text().splitlines():
                e = json.loads(line)
                refs |= set(e["images"].values())
                self.assertEqual(set(e) - {"weight"}, {"id", "q", "choices", "target", "images", "ctx", "source",
                                                       "cell", "meta"})
        self.assertEqual({f"images/{p.name}" for p in imgs}, refs)
        # 8 rehearsal cells log the same 9 frames: stored once
        self.assertEqual(len(imgs), 8 * 3 + 9)       # main: 8 labelled rows x 3 (t=50 has none); rehearsals: 9 shared
        for p in imgs:
            self.assertRegex(p.name, r"^[0-9a-f]{64}\.jpg$")
        man = json.loads((out / "a" / "manifest.json").read_text())
        self.assertEqual(man["schema"], "vlm-dataset/1")
        self.assertEqual(man["refused"]["sealed"], 1)
        self.assertIn("data_diversity", man)
        self.assertEqual(man["data_diversity"]["by"], "examples")
        self.assertIn("question", man["data_diversity"]["effective"])
        ids = [json.loads(x)["id"] for x in (out / "a" / "train.jsonl").read_text().splitlines()]
        self.assertEqual(ids, sorted(ids))
        st = D.stats(out / "a")
        self.assertEqual(st["cells"]["train"] + st["cells"]["holdback"], 9)
        with self.assertRaises(FileExistsError):
            D.build(out / "a", self.fx["runs"], {}, self.fx["exam"], [F.LIN], embed=False, **self.kw)

    def test_task_text_mirrors_the_lab(self):
        p = Path("/data/jane-hegemon/lab/cb81121/learning/vla/jev/supervisor.py")
        if not p.is_file():
            self.skipTest("lab tree not here")
        m = re.search(r'"P4a":\s*"([^"]+)"', p.read_text())
        self.assertEqual(D.TASK_TEXT["P4a"], m.group(1))

    def test_pick_vendi_frames(self):
        exs = [{"id": f"{i:016x}", "cell": f"c{i % 3}", "images": {"top": f"images/{i % 5}.jpg"}} for i in range(30)]
        got = D.pick_vendi_frames(exs, 4)
        self.assertEqual(len(got), 4)
        self.assertEqual(len({r for _, r in got}), 4)
        self.assertEqual(len({c for c, _ in got}), 3)


if __name__ == "__main__":
    unittest.main()
