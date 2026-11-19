"""night/lookrefresh.py (D67): the look model's night refresh, driver side, with a fake GPU box: the spool, one refresh a
night, the shared GPU budget, the ship rule's outcome (the pointer in Jane's workspace, the store record), Jane's
answer in floor words, the ship check on a library's pointer, and night_rule's key."""
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from night import gpu as GT
from night import lookrefresh as LR
from night import run as NR
from veil.logs import hits
from vlm import data as D
from vlm import key as K
from vlm import manifest as M
from vlm import night as VN
from vlm.tests import fixture as F

BASE = {"name": "x", "hf": "x/x", "revision": "0" * 40, "sha256": "b" * 64}
KEY = {"max_min": 10, "max_usd": 0.5}


class FakeTsvc:
    def __init__(self):
        self.budget = GT.Budget(max_usd=2.5, max_s=3600.0, job_s=1800.0)
        self.lock = threading.Lock()
        self.deadline = time.time() + 7200
        self.runner = None


class FakeIso:
    def __init__(self, work: Path):
        self.work = work

    def put_back(self, src, rel):
        dst = self.work / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)


class FakeBox:
    """acquire() a slot; run() answers like vlm/nightjob.py: before probabilities 50/50, after = the targets."""

    def __init__(self, free=True, rc=0):
        self.free, self.rc, self.calls = free, rc, []

    def acquire(self, min_gb):
        return GT.Slot(box=None, usd_h=2.0, gpu_free_gb=20.0, devices=[], name="box-1") if self.free else None

    def run(self, slot, bundle, jid, look, run_s, train_s, back):
        self.calls.append({"jid": jid, "run_s": run_s, "train_s": train_s, "look": look["adapter_sha256"]})
        back.mkdir(parents=True, exist_ok=True)
        ad = back / "adapter"
        ad.mkdir()
        for n, b in (("adapter_model.safetensors", b"w"), ("adapter_config.json", b"{}"), ("look.json", b"{}")):
            (ad / n).write_bytes(b)
        (back / "adapter.sha256").write_text("".join(f"{hashlib.sha256((ad / n).read_bytes()).hexdigest()}  adapter/{n}\n"
                                                     for n in sorted(os.listdir(ad))))
        preds = {}
        for part, f in (("day", bundle / "data" / "set" / "holdback.jsonl"),
                        ("fixed", bundle / "data" / "fixed" / "holdback.jsonl")):
            rows = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
            preds[part] = {"ids": [r["id"] for r in rows],
                           "before": [[1.0 / len(r["choices"])] * len(r["choices"]) for r in rows],
                           "after": [[r["target"][c] for c in r["choices"]] for r in rows]}
        preds.update(train={"steps": 12, "train_s": 30.0}, memory={"peak_allocated_gb": 9.1}, timing={"wall_s": 60})
        (back / "preds.json").write_text(json.dumps(preds))
        return {"rc": self.rc, "error": None, "gpu": {"used_max_gb": 20.0}, "log": "ok"}


class LookRefreshTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"JH_MODELS_ROOT": str(self.root / "models")})
        self.env.start()
        self.fx = F.make(self.root)
        self.run = self.fx["runs"] / F.LIN
        self.kw = dict(exams_dir=self.fx["exams"], sealed_roots=(str(self.fx["sealed"]),),
                       runs_root=self.fx["runs"])
        self.job = self.root / "job"
        D.build(self.job, self.fx["runs"], {}, self.fx["exam"], [F.LIN], embed=False, ledger={},
                exams_dir=self.fx["exams"], sealed_roots=(str(self.fx["sealed"]),))
        self.cfg = K.check_config({}, K.check_key({"base": BASE}))
        self.look = {"adapter_sha256": "a" * 64, "adapter_local": "/x/a", "base_sha256": "b" * 64,
                     "base_local": "/x/b", "config": self.cfg, "enabled": ["where"]}
        self.work = self.root / "work"
        self.tsvc = FakeTsvc()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def svc(self, box=None, job=True):
        self.n = getattr(self, "n", 0) + 1
        return LR.LookRefresh(spool=self.root / f"spool{self.n}" / "look", key=dict(KEY), ncfg=VN.check_config({"on": True}, KEY),
                              look=self.look, root_sha256="a" * 64, run=self.run, day_dirs=[self.run / F.DAY],
                              exam=self.fx["exam"], job_set=self.job if job else None, tsvc=self.tsvc,
                              isolation=FakeIso(self.work), stage_root=self.root / "stage",
                              out_dir=self.root / "out", candidate="g1-x", night="n0", runner=box or FakeBox(),
                              set_kw=self.kw)

    def ask(self, s, rid):
        (s.spool / "req" / f"{rid}.json").write_text(json.dumps({"id": rid}))
        with mock.patch.object(M, "RUNS_ROOT", self.fx["runs"]):
            s.poll()
            s.wait_until(time.time() + 60)
        return json.loads((s.spool / "resp" / f"{rid}.json").read_text())

    def test_ship_writes_the_pointer_and_the_store(self):
        s = self.svc()
        with mock.patch.object(VN, "decide", lambda *a: {"ship": True, "why": "better on the day slice (where), no worse "
                                                         "on the fixed held-back set", "wins": ["where"], "losses": [],
                                                         "regressions": [], "checked_day": ["where"],
                                                         "checked_fixed": ["where"]}):
            r = self.ask(s, "010101-aaaaaa")
        self.assertEqual(r["status"], "ok", r)
        self.assertEqual(hits(r["text"]), [])
        self.assertIn("kept the refreshed look model", r["text"])
        self.assertNotIn("held-back", r["text"])
        sha = VN.read_pointer(self.work / "lib")
        rec = VN.store_record(self.run, sha)
        self.assertTrue(rec["ship"])
        self.assertEqual((rec["root_sha256"], rec["parent_sha256"], rec["candidate"]), ("a" * 64, "a" * 64, "g1-x"))
        self.assertIsNone(LR.pointer_problem(self.run, self.work / "lib"))
        # the box time is charged to the night's GPU budget (and nothing is left reserved)
        self.assertEqual(self.tsvc.budget.jobs, 1)
        self.assertGreater(self.tsvc.budget.spent_usd, 0)
        self.assertLess(self.tsvc.budget.spent_s, 600)
        call = s.runner.calls[0]
        self.assertLessEqual(call["train_s"], 600)
        self.assertLessEqual((call["run_s"] + LR.SETUP_S) * 2.0 / 3600, KEY["max_usd"] + 1e-9)   # the key's $ cap
        rec = json.loads((s.out_dir / "refresh-010101-aaaaaa.json").read_text())
        self.assertIn("tables", rec)
        self.assertGreater(rec["set"]["rows"]["day_train"], 0)
        # once a night
        r2 = self.ask(s, "010102-bbbbbb")
        self.assertEqual(r2["status"], "refused")
        self.assertIn("already refreshed tonight", r2["text"])
        self.assertEqual(s.summary()["refreshes"][0]["status"], "ok")

    def test_kept_when_the_rule_says_no(self):
        s = self.svc()
        r = self.ask(s, "010101-cccccc")
        self.assertEqual(r["status"], "ok")
        self.assertIn("kept the current look model", r["text"])
        self.assertFalse((self.work / "lib" / VN.POINTER).exists())
        rec = json.loads((s.out_dir / "refresh-010101-cccccc.json").read_text())
        st = VN.store_record(self.run, rec["stored"]["sha256"])   # stored for the audit, never nameable
        self.assertFalse(st["ship"])
        (self.work / "lib" / "models").mkdir(parents=True, exist_ok=True)
        (self.work / "lib" / VN.POINTER).write_text(VN.pointer_text(rec["stored"]["sha256"]))
        self.assertIn("no refresh of this run kept", LR.pointer_problem(self.run, self.work / "lib"))
        self.assertEqual(hits(r["text"]), [])

    def test_refusals(self):
        r = self.ask(self.svc(job=False), "010101-dddddd")
        self.assertEqual(r["status"], "refused")
        self.assertIn("standing check set", r["text"])
        r = self.ask(self.svc(box=FakeBox(free=False)), "010101-eeeeee")
        self.assertEqual(r["status"], "refused")
        self.assertIn("no GPU machine", r["text"])
        self.tsvc.budget.spent_usd = 2.5
        s = self.svc()
        r = self.ask(s, "010101-ffffff")
        self.assertEqual(r["status"], "refused")
        self.assertEqual(hits(r["text"]), [])
        # a refused refresh does not use up the night's one: once the budget is back, it runs
        self.tsvc.budget.spent_usd = 0.0
        self.assertEqual(self.ask(s, "010101-ababab")["status"], "ok")

    def test_box_failure_keeps_the_current_model(self):
        r = self.ask(self.svc(box=FakeBox(rc=1)), "010101-999999")
        self.assertEqual(r["status"], "error")
        self.assertIn("keeps its current look model", r["text"])
        self.assertFalse((self.work / "lib" / VN.POINTER).exists())

    def test_pointer_problem(self):
        lib = self.root / "lib2"
        (lib / "models").mkdir(parents=True)
        self.assertIsNone(LR.pointer_problem(self.run, lib))
        (lib / VN.POINTER).write_text(VN.pointer_text("e" * 64))
        self.assertIn("no refresh of this run kept", LR.pointer_problem(self.run, lib))
        (lib / VN.POINTER).write_text("{")
        self.assertIn("malformed", LR.pointer_problem(self.run, lib))

    def test_readme_and_client_are_floor_words(self):
        n = VN.check_config({"on": True, "max_min": 6}, KEY)
        t = LR.readme(KEY, n)
        self.assertEqual(hits(t), [])
        self.assertIn("at most 6 min", t)
        self.assertEqual(hits(LR.CLIENT), [])
        self.assertEqual(hits(VN.pointer_text("a" * 64)), [])


class NightRuleTest(unittest.TestCase):
    def test_key(self):
        base = {"rerun_discordant": 2, "ship_floor": 2, "gpu_train": {"max_usd_per_night": 2.5, "max_min": 60}}
        r = NR.night_rule({**base, "vlm_refresh": {"max_min": 8}})
        self.assertEqual(r["vlm_refresh"], {"max_min": 8, "max_usd": 0.5})
        self.assertEqual(NR.vlm_refresh(r), {"max_min": 8, "max_usd": 0.5})
        self.assertIsNone(NR.vlm_refresh(NR.night_rule(base)))
        self.assertNotIn("vlm_refresh", NR.night_rule(base))
        with self.assertRaises(ValueError):
            NR.night_rule({**base, "vlm_refresh": {"max_min": 99}})
        with self.assertRaises(ValueError):
            NR.night_rule({"rerun_discordant": 2, "vlm_refresh": {}})


class GpuStatsTest(unittest.TestCase):
    def test_samples(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "gpu.csv"
            p.write_text("1, 1024, 32768, 10\n2, 20480, 32768, 90\nbad\n")
            self.assertEqual(LR.gpu_stats(p), {"samples": 2, "used_max_gb": 20.0, "used_min_gb": 1.0, "total_gb": 32.0,
                                               "util_mean": 50.0})
            self.assertEqual(LR.gpu_stats(Path(t) / "none"), {"samples": 0})


if __name__ == "__main__":
    unittest.main()
