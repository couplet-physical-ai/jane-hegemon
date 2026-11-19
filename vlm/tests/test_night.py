"""vlm/night.py (D67): the exam key and the candidate's `night` block, the day's distillation set (train cells only, the
labels and the answers that agree with them, the day slice by whole scene, replay and the fixed set from the job's
set, the frozen manifest checks), the ship rule, the adapter store and the library's pointer."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from vlm import data as D
from vlm import key as K
from vlm import manifest as M
from vlm import night as VN
from vlm.tests import fixture as F

REPO = Path(__file__).resolve().parents[2]
KEY = {"max_min": 10, "max_usd": 0.5}
BASE = {"name": "x", "hf": "x/x", "revision": "0" * 40, "sha256": "b" * 64}


def exam_with(refresh=True, vlm=True, gpu=True) -> dict:
    e = {"task": "P4a", "night": {}}
    if vlm:
        e["vlm"] = {"base": BASE}
    if gpu:
        e["night"]["gpu_train"] = {"max_usd_per_night": 2.5, "max_min": 60}
    if refresh:
        e["night"]["vlm_refresh"] = dict(KEY)
    return e


class KeyConfigTest(unittest.TestCase):
    def test_key(self):
        self.assertEqual(VN.check_key({}), KEY)
        self.assertEqual(VN.check_key({"max_min": 5, "max_usd": 1.0}), {"max_min": 5, "max_usd": 1.0})
        for bad in ({"max_min": 0}, {"max_min": 31}, {"max_min": 2.5}, {"max_usd": 0}, {"max_usd": 9}, {"x": 1}, [],
                    {"max_min": True}):
            with self.assertRaises(ValueError, msg=bad):
                VN.check_key(bad)

    def test_exam_key_needs_vlm_and_gpu_train(self):
        self.assertIsNone(VN.exam_key({"night": {"gpu_train": {}}}))
        self.assertIsNone(VN.exam_key({}))
        self.assertEqual(VN.exam_key(exam_with()), KEY)
        with self.assertRaises(ValueError):
            VN.exam_key(exam_with(vlm=False))
        with self.assertRaises(ValueError):
            VN.exam_key(exam_with(gpu=False))

    def test_block_default_off_and_refused_without_key(self):
        rest, blk = VN.split_config({"settle": {"min_p": 0.9}})
        self.assertIsNone(blk)
        self.assertEqual(rest, {"settle": {"min_p": 0.9}})
        off = VN.check_config(None, None)
        self.assertFalse(off["on"])
        rest, blk = VN.split_config({"settle": {"min_p": 0.9}, "night": {"on": True}})
        self.assertEqual(rest, {"settle": {"min_p": 0.9}})
        with self.assertRaisesRegex(ValueError, "cannot refresh the look model"):
            VN.check_config(blk, None)
        n = VN.check_config(blk, KEY)
        self.assertTrue(n["on"])
        self.assertEqual((n["epochs"], n["lr"]), (1, 1e-5))
        self.assertEqual(n["sources"], {"jev": 1.0, "jane": 1.0, "gt": 0.5})
        n2 = VN.check_config({"on": True, "epochs": 2, "lr": 5e-5, "replay": 0, "sources": {"gt": 1.0}}, KEY)
        self.assertEqual((n2["epochs"], n2["lr"], n2["replay"], n2["sources"]), (2, 5e-5, 0.0, {"gt": 1.0}))
        for bad in ({"on": 1}, {"epochs": 4}, {"lr": 0.1}, {"batch": 0}, {"replay": 5}, {"max_rows": 10},
                    {"max_min": 40}, {"sources": {"teacher": 1.0}}, {"sources": {"gt": 0}}, {"foo": 1}, []):
            with self.assertRaises(ValueError, msg=bad):
                VN.check_config(bad, KEY)

    def test_check_text_and_cli(self):
        vkey = K.check_key({"base": BASE})
        vcfg, n = VN.check_text('{"night": {"on": true}, "settle": {"min_p": 0.9}}', vkey, KEY)
        self.assertEqual(vcfg["settle"]["min_p"], 0.9)
        self.assertTrue(n["on"])
        # the trained config (and its cache key) never sees the night block
        self.assertEqual(K.config_sha(vcfg), K.config_sha(K.check_config({"settle": {"min_p": 0.9}}, vkey)))

        def cli(req):
            r = subprocess.run([sys.executable, "-m", "vlm.night", "check-config"], input=json.dumps(req), cwd=REPO,
                               capture_output=True, text=True, timeout=60)
            return r.returncode, r.stdout.strip()
        self.assertEqual(cli({"config": "{}", "key": {"base": BASE}, "refresh": None}), (0, "ok"))
        rc, out = cli({"config": '{"night": {"on": true}}', "key": {"base": BASE}, "refresh": None})
        self.assertEqual(rc, 1)
        self.assertIn("night", out)
        self.assertEqual(cli({"config": '{"night": {"on": true}}', "key": {"base": BASE}, "refresh": KEY}), (0, "ok"))
        rc, out = cli({"config": '{"bogus": 1}', "key": {"base": BASE}, "refresh": KEY})
        self.assertEqual(rc, 1)
        self.assertIn("unknown keys", out)
        rc, out = cli({"config": "{}", "key": None, "refresh": None})
        self.assertEqual(rc, 1)
        self.assertIn("no look skill", out)

    def test_night_config(self):
        with tempfile.TemporaryDirectory() as t:
            vkey = K.check_key({"base": BASE})
            self.assertIsNone(VN.night_config(t, KEY, vkey))                 # no vlm/config.json
            (Path(t) / "vlm").mkdir()
            (Path(t) / "vlm" / "config.json").write_text("{}")
            self.assertIsNone(VN.night_config(t, KEY, vkey))                 # default off
            (Path(t) / "vlm" / "config.json").write_text('{"night": {"on": true}}')
            self.assertIsNone(VN.night_config(t, None, vkey))                # no exam key: nothing
            self.assertTrue(VN.night_config(t, KEY, vkey)["on"])


def ex(cell, q, src, target, top="f1"):
    return {"id": VN._sha(f"{cell}{q}{src}{top}")[:16], "q": q, "source": src, "target": target, "cell": cell,
            "_frames": {"top": top}}


class DistillTest(unittest.TestCase):
    def test_labels_kept_answers_must_agree(self):
        yes, no = {"yes": 1.0, "no": 0.0}, {"yes": 0.0, "no": 1.0}
        exs = [ex("c", "hand", "gt", no), ex("c", "hand", "jev", {"yes": 0.2, "no": 0.8}),       # agrees
               ex("c", "hand", "gt", yes, "f2"), ex("c", "hand", "jev", {"yes": 0.1, "no": 0.9}, "f2"),   # disagrees
               ex("c", "hand", "jev", {"yes": 0.7, "no": 0.3}, "f3"),                             # no label: kept
               ex("c", "monitor", "jev", {"CONTINUE": 0.9, "PAUSE": 0.1, "ABORT_STAGE": 0.0}),    # never labelled
               ex("c", "next", "jane", {"RETRY_STAGE": 1.0}), ex("c", "monitor", "teacher", {"CONTINUE": 1.0})]
        c = Counter()
        out = VN.distill(exs, c)
        agreed = [e for e in out if e.get("agreed")]
        self.assertEqual(len(agreed), 1)
        self.assertEqual(agreed[0]["target"], no)                   # carries the label, not Jev's soft answer
        self.assertFalse(any(e["source"] == "teacher" for e in out))
        self.assertEqual(c["jev: disagreed with the label (dropped)"], 1)
        self.assertEqual(c["jev: answer kept"], 2)
        self.assertEqual(c["jane: answer kept"], 1)
        self.assertEqual(len(out), 6)


class SetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.fx = F.make(self.root)
        run = self.fx["runs"] / F.LIN
        held, kept = [], []   # more day cells (several scenes), so both splits have some (mod 7, the job's)
        for seed in range(940101, 940120):   # the scene's train seeds (stride 20)
            (held if M.holdback_of("x", 7, "P4a/nominal/reg", seed) else kept).append(seed)
        for seed in held[:3] + kept[:5]:
            F.cell(run, f"{F.DAY}/P4a-nominal-reg-s{seed}", "P4a/nominal/reg", seed, F.MAIN_ROWS, frame_tag=f"d{seed}")
        self.run = run
        self.kw = dict(exams_dir=self.fx["exams"], sealed_roots=(str(self.fx["sealed"]),))
        self.vcfg = D._check_config_nokey({})
        self.vkey = None
        # the candidate's job set: the fixture's rehearsal cells (train) + whatever is held back
        self.job = self.root / "job"
        D.build(self.job, self.fx["runs"], {}, self.fx["exam"], [F.LIN], embed=False, ledger={}, **self.kw)

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, dest, n=None, job=True):
        n = n or VN.check_config({"on": True}, KEY)
        with mock.patch.object(M, "RUNS_ROOT", self.fx["runs"]):
            return VN.build_set(self.root / dest, self.run, [self.run / F.DAY], self.fx["exam"], self.vcfg, n,
                                self.job if job else None, vkey=self.vkey, runs_root=self.fx["runs"], **self.kw)

    def test_day_train_cells_only_and_split_by_scene(self):
        s = self.build("a")
        self.assertEqual(s["cells"]["day"], 8)                       # MAIN + 7; T401, P1 and the sealed link refused
        self.assertEqual(s["refused"].get("cell_problem (exam)"), 2)
        self.assertEqual(s["refused"].get("sealed"), 1)
        sd = Path(s["set"])
        train = [json.loads(x) for x in (sd / "train.jsonl").read_text().splitlines()]
        hold = [json.loads(x) for x in (sd / "holdback.jsonl").read_text().splitlines()]
        self.assertTrue(train and hold)
        day_train = [r for r in train if not r.get("replay")]
        for r in day_train:
            self.assertIn(f"{F.LIN}/{F.DAY}/", r["cell"])
            self.assertFalse(M.holdback_of(r["cell"], 7, "P4a/nominal/reg", int(r["cell"].rsplit("-s", 1)[1])))
        for r in hold:
            self.assertTrue(M.holdback_of(r["cell"], 7, "P4a/nominal/reg", int(r["cell"].rsplit("-s", 1)[1])))
            self.assertNotIn("replay", r)
        self.assertFalse({r["cell"] for r in day_train} & {r["cell"] for r in hold})
        # every day row is a label or an answer (no teacher); answers to labelled questions carry the label
        self.assertTrue({r["source"] for r in day_train} <= {"gt", "jev", "jane"})
        for r in day_train:
            if r.get("agreed"):
                self.assertEqual(r["q"], "hand")
        # replay rows come from the job's training set, never its held-back part
        job_train = {json.loads(x)["id"] for x in (self.job / "train.jsonl").read_text().splitlines()}
        job_hold = {json.loads(x)["id"] for x in (self.job / "holdback.jsonl").read_text().splitlines()}
        rep = [r for r in train if r.get("replay")]
        self.assertTrue(rep)
        self.assertTrue({r["id"] for r in rep} <= job_train)
        fixed = [json.loads(x) for x in (Path(s["fixed"]) / "holdback.jsonl").read_text().splitlines()]
        self.assertEqual({r["id"] for r in fixed}, {i for i in job_hold})
        # the frozen manifest checks passed on both dirs; re-verify
        for d in (sd, Path(s["fixed"])):
            M.verify(d, json.loads((d / "manifest.json").read_text()), self.fx["exam"])
        self.assertEqual(s["rows"]["day_slice"], len(hold))

    def test_deterministic_and_caps(self):
        a, b = self.build("a"), self.build("b")
        self.assertEqual(a["manifest_sha256"], b["manifest_sha256"])
        n = VN.check_config({"on": True, "replay": 0, "max_rows": 100}, KEY)
        c = self.build("c", n)
        self.assertEqual(c["rows"]["replay"], 0)
        self.assertLessEqual(c["rows"]["train"], 100)
        d = self.build("d", job=False)
        self.assertEqual(d["rows"]["replay"], 0)
        self.assertEqual(d["rows"]["fixed"], 0)

    def test_a_dev_cell_in_the_day_dir_is_refused(self):
        F.cell(self.run, f"{F.DAY}/P4a-nominal-hard-s960011", "P4a/nominal/hard", 960011, F.MAIN_ROWS)   # dev seed
        s = self.build("a")
        self.assertEqual(s["refused"].get("cell_problem (exam)"), 3)
        rows = (Path(s["set"]) / "train.jsonl").read_text() + (Path(s["set"]) / "holdback.jsonl").read_text()
        self.assertNotIn("s960011", rows)


def table(n, bal, cov=0.5, classes=(10, 10), right=None):
    tc = {f"c{i}": k for i, k in enumerate(classes)}
    return {"n": n, "balanced_accuracy": bal, "coverage_at_95": cov, "truth_counts": tc,
            "right_by_class": {c: (right or {}).get(c, k) for c, k in tc.items()}}


class DecideTest(unittest.TestCase):
    def test_rule(self):
        before_d = {"where": table(100, 0.6), "placed": table(100, 0.8), "hand": table(4, 0.5, classes=(4,))}
        after_d = {"where": table(100, 0.7, 0.6), "placed": table(100, 0.8), "hand": table(4, 0.9, classes=(4,))}
        mon = (280, 12, 8)   # monitor's tolerance: one answer of its 8-row class = 1 / (3 x 8) = 0.042
        W = (150, 150)
        fb = {"where": table(300, 0.70, classes=W), "placed": table(300, 0.90), "monitor": table(300, 0.6, 1.0, classes=mon)}
        self.assertAlmostEqual(VN.tolerance(fb["monitor"]), 1 / 24)
        self.assertAlmostEqual(VN.tolerance(table(300, 0.9, classes=(150, 150))), 0.01)
        # within the tolerances: where -1 point, monitor -1 answer of the 8, coverage -1 point
        fa = {"where": table(300, 0.69, classes=W), "placed": table(300, 0.90),
              "monitor": table(300, 0.56, 0.99, classes=mon)}
        d = VN.decide(before_d, after_d, fb, fa)
        self.assertTrue(d["ship"], d)
        self.assertEqual(d["wins"], ["where"])
        self.assertEqual(d["checked_day"], ["placed", "where"])      # hand: too few rows
        # beyond: two answers of monitor's smallest class, or where -1.5 points, or coverage -5 points
        d = VN.decide(before_d, after_d, fb, {**fa, "monitor": table(300, 0.51, 1.0, classes=mon)})
        self.assertFalse(d["ship"])
        self.assertEqual(d["regressions"], ["monitor"])
        self.assertEqual(VN.decide(before_d, after_d, fb, {**fa, "where": table(300, 0.685, classes=W)})["regressions"],
                         ["where"])
        self.assertEqual(VN.decide(before_d, after_d, fb, {**fa, "placed": table(300, 0.9, 0.45)})["regressions"],
                         ["placed"])
        # a loss on the day slice blocks it even with a win
        d = VN.decide(before_d, {**after_d, "placed": table(100, 0.7)}, fb, fb)
        self.assertFalse(d["ship"])
        self.assertEqual(d["losses"], ["placed"])
        # no win: kept
        d = VN.decide(before_d, before_d, fb, fb)
        self.assertFalse(d["ship"])
        self.assertIn("not better", d["why"])
        # nothing checkable on the fixed set: kept
        d = VN.decide(before_d, after_d, {"hand": table(5, 0.5)}, {"hand": table(5, 0.9)})
        self.assertFalse(d["ship"])

    def test_tables(self):
        rows = [{"q": "placed", "target": {"yes": 1.0, "no": 0.0}}, {"q": "placed", "target": {"yes": 0.0, "no": 1.0}}]
        t = VN.tables(rows, [[0.9, 0.1], [0.6, 0.4]])
        self.assertEqual(t["placed"]["agreement"], 0.5)
        self.assertEqual(t["placed"]["right_by_class"], {"no": 0, "yes": 1})
        self.assertEqual(t["placed"]["n"], 2)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"JH_MODELS_ROOT": str(self.root / "models")})
        self.env.start()
        self.run = self.root / "lineage-4"
        self.look = {"adapter_sha256": "a" * 64, "adapter_local": "/x/a", "base_sha256": "b" * 64, "base_local": "/x/b",
                     "config": K.check_config({}, K.check_key({"base": BASE})), "enabled": ["where"]}
        self.lib = self.root / "lib"
        (self.lib / "models").mkdir(parents=True)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def put(self, data=b"adapter", **kw):
        tar = self.root / "t.tar"
        tar.write_bytes(data)
        rec = {"ship": True, "parent_sha256": "a" * 64, "root_sha256": "a" * 64, "base_sha256": "b" * 64,
               "config_sha256": K.config_sha(self.look["config"]), **kw}
        return VN.put_adapter(self.run, tar, rec)

    def test_store_and_resolve(self):
        e = exam_with()
        self.assertEqual(VN.resolve(self.run, self.lib, self.look, e), (self.look, "unchanged"))   # no pointer
        s = self.put()
        self.assertEqual(oct(os.stat(s["path"]).st_mode & 0o777), "0o444")
        self.assertEqual(VN.store_record(self.run, s["sha256"])["ship"], True)
        (self.lib / VN.POINTER).write_text(VN.pointer_text(s["sha256"]))
        look, how = VN.resolve(self.run, self.lib, self.look, e)
        self.assertEqual(how, "refreshed")
        self.assertEqual((look["adapter_sha256"], look["adapter_local"]), (s["sha256"], s["path"]))
        self.assertEqual(look["enabled"], ["where"])                  # the trained skill's switches
        # no key, or no look skill: the pointer means nothing
        self.assertIs(VN.library_look(self.run, self.lib, self.look, exam_with(refresh=False)), self.look)
        self.assertIsNone(VN.library_look(self.run, self.lib, None, e))
        # another look skill's refresh is ignored
        other = {**self.look, "adapter_sha256": "c" * 64}
        self.assertEqual(VN.resolve(self.run, self.lib, other, e)[1], "ignored: refreshed from another look skill")
        # a tampered store file fails the sha check: refused (fail closed)
        p = Path(s["path"])
        os.chmod(p, 0o644)
        p.write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            VN.resolve(self.run, self.lib, self.look, e)

    def test_forged_and_kept_off(self):
        e = exam_with()
        (self.lib / VN.POINTER).write_text(VN.pointer_text("d" * 64))
        with self.assertRaisesRegex(ValueError, "never shipped"):
            VN.library_look(self.run, self.lib, self.look, e)
        s = self.put(b"other", ship=False)
        (self.lib / VN.POINTER).write_text(VN.pointer_text(s["sha256"]))
        with self.assertRaises(ValueError):
            VN.library_look(self.run, self.lib, self.look, e)
        (self.lib / VN.POINTER).write_text('{"look_model": "x"}')
        with self.assertRaises(ValueError):
            VN.read_pointer(self.lib)

    def test_job_dataset(self):
        st = self.root / "stage" / self.run.name
        for cand, sha in (("g1-a", K.config_sha(self.look["config"])), ("g1-b", "0" * 64)):
            d = st / cand / "dataset-1"
            d.mkdir(parents=True)
            (d / "holdback.jsonl").write_text("")
            (d / "manifest.json").write_text(json.dumps({"config_sha256": sha}) + "\n")
        got = VN.job_dataset(self.run, "g1-a", self.look, stage_root=self.root / "stage")
        self.assertEqual(got, st / "g1-a" / "dataset-1")
        # a cached adapter: its set sits under the candidate that trained it, found by the manifest's sha256
        man = VN._sha((st / "g1-b" / "dataset-1" / "manifest.json").read_text())
        self.assertEqual(VN.job_dataset(self.run, "g2-z", self.look, man, stage_root=self.root / "stage"),
                         st / "g1-b" / "dataset-1")
        self.assertIsNone(VN.job_dataset(self.run, "g2-z", self.look, "f" * 64, stage_root=self.root / "stage"))


class SpecTest(unittest.TestCase):
    def test_vlmspec_strips_the_night_block(self):
        from stage import vlmspec as VS
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            key = K.check_key({"base": BASE})
            cfg = K.check_config({"settle": {"min_p": 0.9}}, key)
            (t / "base.tar").write_bytes(b"b")
            (t / "ad.tar").write_bytes(b"a")
            rd = t / "run" / "rounds" / "g1"
            rd.mkdir(parents=True)
            (rd / "vlm.json").write_text(json.dumps({"ok": True, "ckpt_sha256": "a" * 64, "ckpt_local": str(t / "ad.tar"),
                                                     "base_sha256": "b" * 64, "base_local": str(t / "base.tar"),
                                                     "config": cfg, "enabled": ["where"]}))
            cand = t / "cand"
            (cand / "vlm").mkdir(parents=True)
            (cand / "vlm" / "config.json").write_text('{"settle": {"min_p": 0.9}, "night": {"on": true}}')
            look = VS.skill_spec(t / "run", "g1", cand, {"vlm": {"base": BASE}})
            self.assertEqual(look["adapter_sha256"], "a" * 64)


if __name__ == "__main__":
    unittest.main()
