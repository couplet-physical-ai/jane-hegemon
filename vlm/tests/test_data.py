"""vlm/data.py: train cells only, label mapping per kind, ground truth, holdback by whole scene (scenario#seed), teacher labels, dedupe, determinism."""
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
            self.assertEqual(e["cell"] in hc, D.holdback_of(e["cell"], 3, e["_scenario"], e["_seed"]))
        self.assertEqual(sel["holdback_fallback_cells"], 0)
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

    def test_hand_ground_truth_from_the_hand_events(self):
        import json as _j
        import tempfile as _t
        with _t.TemporaryDirectory() as td:
            ev = [{"t": 2.0, "event": "chaos_tick", "info": {"hand": "hand_block_path", "t_rel": 1.0, "plan": {"t_end": 4.0}}},
                  {"t": 5.0, "event": "chaos_tick", "info": {"hand_done": "hand_block_path"}},
                  {"t": 9.0, "event": "chaos_tick", "info": {"hand": "hand_block_path", "skip": "no clear pose"}},
                  {"t": 12.0, "event": "chaos_tick", "info": {"hand": "hand_steal_relocate", "t_rel": 0.0, "plan": {"t_end": 2.0}}}]
            Path(td, "trace.json").write_text(_j.dumps({"trace": [], "events": ev}))
            w = D.hand_windows(Path(td))
            self.assertEqual(w, [(2.0, 5.0), (12.0, 14.0)])                 # skipped start: no window; no end: plan
            self.assertEqual([D.hand_at(w, t) for t in (0.5, 1.5, 2.6, 4.4, 4.8, 6.5, 9.0, 12.6)],
                             ["no", None, "yes", "yes", None, "no", "no", "yes"])
            Path(td, "trace.json").write_text(_j.dumps({"trace": [], "events": [{"t": 1.0, "event": "perceive"}]}))
            self.assertIsNone(D.hand_windows(Path(td)))                      # no hand event: no ground truth

    def test_per_question_caps_keep_answers_first(self):
        base = {"choices": [], "target": {}, "ctx": {}, "_frames": {}, "meta": {"task": "P4a", "condition": "nominal",
                                                                             "profile": "reg"}}
        exs = []
        for i in range(40):
            src = "jev" if i % 10 == 0 else "gt"
            exs.append({**base, "q": "hand", "source": src, "id": f"{i:016x}", "cell": f"lineage-3/shared/day-a/c{i}"})
        cfg = D._check_config_nokey({"data": {"max_per_question": 12, "rebalance": "none"}})
        sel = D.select(cfg, {"data": {"holdback_mod": 50, "holdback_per_question": 20}}, None, exs)
        self.assertEqual(len(sel["train"]), 12)
        self.assertEqual(sum(1 for e in sel["train"] if e["source"] == "jev"),
                         sum(1 for e in exs if e["source"] == "jev" and not D.holdback_of(e["cell"], 50)))
        self.assertGreater(sel["dropped"]["max per question (train)"], 0)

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


class SceneHoldbackTest(unittest.TestCase):
    """Rehearsals replay a day's (scenario, seed): every replay of a scene is in one split (honest holdback)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = F.make(Path(self.tmp.name))
        self.kw = dict(exams_dir=self.fx["exams"], sealed_roots=(str(self.fx["sealed"]),))

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_scene_in_both_splits(self):
        run = self.fx["runs"] / F.LIN
        l1 = [{"kind": "monitor", "src": "l1", "ok": True, "t_obs": 1.0, "_log": True}]
        for k in range(12):      # the day's scene replayed in 12 rehearsal dirs (different cell paths)
            F.cell(run, f"rounds/g{k}-x/shifts/rehearse-r{k}-new/P4a-nominal-reg-s940100", "P4a/nominal/reg", 940100,
                   l1, phase="rehearse", frame_tag=f"r{k}")
        cells = D.scan(self.fx["runs"], self.fx["exam"], [F.LIN], **self.kw)
        exs = [e for c in cells for e in D.cell_examples(c)]
        cfg = D._check_config_nokey({})
        for mod in (3, 4, 5, 7):
            sel = D.select(cfg, {"data": {"holdback_mod": mod}}, self.fx["exam"], exs)
            scene = lambda e: (e["meta"]["task"], e["meta"]["condition"], e["meta"]["profile"], e["_seed"])  # noqa: E731
            tr, ho = {scene(e) for e in sel["train"]}, {scene(e) for e in sel["holdback"]}
            self.assertFalse(tr & ho, mod)
            self.assertTrue(tr, mod)
        # the scene's cells by path alone would straddle the splits
        paths = {c["cell"] for c in cells if c["seed"] == 940100}
        self.assertGreater(len(paths), 10)
        self.assertEqual(len({D.holdback_of(p, 3) for p in paths}), 2)
        self.assertEqual(len({D.holdback_of(p, 3, "P4a/nominal/reg", 940100) for p in paths}), 1)
        out = D.build(Path(self.tmp.name) / "ds", self.fx["runs"], {}, self.fx["exam"], [F.LIN], embed=False,
                      ledger={}, **self.kw)
        man = json.loads((Path(out["dest"]) / "manifest.json").read_text())
        self.assertEqual(man["holdback_by"], "scenario#seed")
        self.assertEqual(man["holdback_fallback"], 0)


class TeacherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = F.make(Path(self.tmp.name))
        self.kw = dict(exams_dir=self.fx["exams"], sealed_roots=(str(self.fx["sealed"]),))

    def tearDown(self):
        self.tmp.cleanup()

    def _labels(self, extra=()):
        import hashlib
        cells = D.scan(self.fx["runs"], self.fx["exam"], [F.LIN], **self.kw)
        main = next(c for c in cells if c["cell"] == F.MAIN)
        exs = D.cell_examples(main)
        dec = next(e for e in exs if e["ctx"]["failure"] == "slipped")
        mon = next(e for e in exs if e["q"] == "monitor")
        key = lambda e: ":".join(hashlib.sha256(Path(e["_frames"][c]).read_bytes()).hexdigest() for c in K.CAMS)  # noqa: E731
        tch = {"monitor": {"CONTINUE": 0.1, "PAUSE": 0.8, "ABORT_STAGE": 0.1}, "hand": 0.9, "where": "source",
               "placed": "no"}
        rows = [
            {"key": key(dec), "cell": F.MAIN, "status": "ok", "agree": True,
             "teacher": dict(tch, next={"RETRY_STAGE": 0.0, "REGRASP": 0.0, "REPLAN_TO_OBSERVED": 0.0,
                                        "WAIT_CLEAR": 1.0, "GIVE_UP": 0.0})},
            {"key": key(mon), "cell": F.MAIN, "status": "ok", "agree": True, "teacher": tch},
            {"key": key(mon), "cell": F.MAIN, "status": "error"},                          # a later error row: no
            {"key": "0" * 64 + "::", "cell": F.MAIN, "status": "ok", "agree": True, "teacher": tch},   # not logged
            {"key": key(dec), "cell": "lineage-3/shared/day-aaa/nope", "status": "ok", "agree": True,
             "teacher": tch},                                                              # not a cell of the set
            {"key": "1" * 64 + "::", "cell": F.MAIN, "status": "ok", "agree": False, "teacher": tch},  # disagrees
        ] + list(extra)
        p = Path(self.tmp.name) / "labels.jsonl"
        p.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return p, key(dec), key(mon)

    def test_agreement_rules(self):
        t = {"monitor": {}, "hand": 0.9, "where": "unseen", "placed": "no"}
        occl = {"status": "ok", "agree": False, "teacher": t, "gt": {"where": "source", "placed": "no"}}
        self.assertFalse(D.teacher_agrees(occl))
        self.assertTrue(D.teacher_agrees(occl, "occluded"))
        self.assertFalse(D.teacher_agrees(dict(occl, teacher=dict(t, hand=0.2)), "occluded"))
        self.assertFalse(D.teacher_agrees(dict(occl, teacher=dict(t, where="bench")), "occluded"))
        self.assertFalse(D.teacher_agrees(dict(occl, status="malformed"), "occluded"))
        self.assertTrue(D.teacher_agrees(dict(occl, agree=True)))
        with self.assertRaises(ValueError):
            D.read_teacher(Path(self.tmp.name) / "none.jsonl", "loose")

    def test_teacher_examples_in_the_frames_split(self):
        p, kdec, kmon = self._labels()
        kept = D.read_teacher(p)
        self.assertEqual(len(kept), 3)               # the mon key's last row is an error; the disagreeing one is out
        out = D.build(Path(self.tmp.name) / "ds", self.fx["runs"], {}, self.fx["exam"], [F.LIN], embed=False,
                      ledger={}, labels=p, **self.kw)
        d = Path(out["dest"])
        man = json.loads((d / "manifest.json").read_text())
        self.assertEqual(man["labels"]["sha256"], D.TS.sha256_file(p))
        self.assertEqual(man["labels"]["examples"], 3)            # dec: monitor, hand, next
        self.assertEqual(man["skipped"]["teacher: frame-set not logged in its cell"], 1)
        self.assertEqual(man["skipped"]["teacher: cell not in this set"], 1)
        rows = {s: [json.loads(x) for x in (d / f"{s}.jsonl").read_text().splitlines()] for s in ("train", "holdback")}
        tex = [(s, e) for s in rows for e in rows[s] if e["source"] == "teacher"]
        self.assertEqual(sorted(e["q"] for _, e in tex), ["hand", "monitor", "next"])
        main_split = {s for s in rows for e in rows[s] if e["cell"] == F.MAIN and e["source"] != "teacher"}
        self.assertEqual({s for s, _ in tex}, main_split)
        nxt = next(e for _, e in tex if e["q"] == "next")
        self.assertEqual(nxt["target"]["WAIT_CLEAR"], 1.0)
        self.assertEqual(nxt["ctx"]["failure"], "slipped")
        self.assertEqual(next(e for _, e in tex if e["q"] == "hand")["target"], {"yes": 0.9, "no": 0.1})
        for _, e in tex:
            self.assertEqual(e["weight"], 1.0)
            self.assertTrue(set(e["target"]) <= set(K.QUESTIONS[e["q"]]["choices"]))
        D.M.verify(d, man, self.fx["exam"])
        # without the source in the config: no teacher example
        out2 = D.build(Path(self.tmp.name) / "ds2", self.fx["runs"], {"data": {"sources": {"jev": 1.0, "gt": 0.5}}},
                       self.fx["exam"], [F.LIN], embed=False, ledger={}, labels=p, **self.kw)
        self.assertNotIn("teacher", json.dumps(out2["counts"]))
