"""vlm/label.py: frame-sets from a built set, stratified deterministic selection, strict reply parsing, the agreement
filter, and the run loop with a fake gateway (retry once on malformed, resume, $ cap, ledger rows). No network."""
import json
import tempfile
import threading
import unittest
from pathlib import Path

from vlm import data as D
from vlm import label as L
from vlm.tests import fixture as F

GOOD = {"monitor": {"CONTINUE": 0.7, "PAUSE": 0.2, "ABORT_STAGE": 0.1}, "hand": 0.2, "where": "source", "placed": "no"}
NEXT = {"RETRY_STAGE": 0.5, "REGRASP": 0.2, "REPLAN_TO_OBSERVED": 0.1, "WAIT_CLEAR": 0.1, "GIVE_UP": 0.1}


class FakeGateway:
    model, effort = "fake-opus", "low"

    def __init__(self, replies=None, usd=0.01):
        self.replies = list(replies or [])
        self.usd = usd
        self.calls = []
        self.lock = threading.Lock()

    def ask(self, system, text, images, *, timeout_s=45.0, max_tokens=8000):
        with self.lock:
            self.calls.append({"system": system, "text": text, "images": images})
            r = self.replies.pop(0) if self.replies else None
        if r == "ERR":
            return {"ok": False, "error": "http_502: x", "usd": 0.0, "latency_ms": 5.0}
        if r is None:
            decision = "next:" in system
            r = json.dumps(dict(GOOD, next=NEXT) if decision else GOOD)
        return {"ok": True, "text": r, "usd": self.usd, "latency_ms": 5.0, "model": self.model,
                "usage": {"prompt_tokens": 900, "completion_tokens": 70}}


def _fs(i, cond="nominal", decision=False, cell=None, where="source"):
    return {"key": f"{i:064x}::", "images": {"top": f"images/{i:064x}.jpg"}, "cell": cell or f"c{i % 7}",
            "split": "train", "condition": cond, "profile": "reg", "lineage": "lineage-3", "decision": decision,
            "ctx": {"task": "t", "stage": "s", "failure": "f" if decision else "", "check": ""},
            "gt": {"where": where, "placed": "no"}}


class LabelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_framesets_from_a_built_set(self):
        fx = F.make(self.root / "fx")
        kw = dict(exams_dir=fx["exams"], sealed_roots=(str(fx["sealed"]),))
        out = D.build(self.root / "ds", fx["runs"], {}, fx["exam"], [F.LIN], embed=False, ledger={}, **kw)
        fs = L.framesets(out["dest"])
        self.assertTrue(fs)
        for f in fs:
            self.assertIn("where", f["gt"])
            self.assertEqual(f["key"], L.fs_key(f["images"]))
            self.assertEqual(len(f["key"].split(":")), 3)
        dec = [f for f in fs if f["decision"]]
        self.assertTrue(dec)
        self.assertTrue(all(f["ctx"]["failure"] or f["ctx"]["check"] for f in dec))

    def test_select_stratified_and_deterministic(self):
        fs = []
        for i in range(2000):
            cond = ["nominal", "v2:hand_block_path", "v1:pose_far"][i % 3]
            fs.append(_fs(i, cond, decision=(i % 10 == 0), cell=f"c{i % 50}",
                          where=["source", "gripper", "target", "bench"][(i // 3) % 4]))
        a = L.select(fs, 300)
        self.assertEqual(a, L.select(list(reversed(fs)), 300))
        self.assertEqual(len(a), 300)
        self.assertEqual(len({f["key"] for f in a}), 300)
        by = {c: [f for f in a if f["condition"] == c] for c in ("nominal", "v2:hand_block_path", "v1:pose_far")}
        self.assertEqual(len(by["v2:hand_block_path"]), 150)          # boost 2 of a total weight 4
        self.assertEqual(len(by["nominal"]), 75)
        nom_dec = sum(f["decision"] for f in by["nominal"])
        self.assertEqual(nom_dec, 30)                                   # 40 % decision points (10 % in the pool)
        rest = [f for f in by["nominal"] if not f["decision"]]
        counts = {w: sum(f["gt"]["where"] == w for f in rest) for w in ("source", "gripper", "target", "bench")}
        self.assertLessEqual(max(counts.values()) - min(counts.values()), 1)
        self.assertNotEqual([f["key"] for f in a], [f["key"] for f in L.select(fs, 300, seed=1)])

    def test_focus(self):
        fs = [_fs(i, decision=(i % 3 == 0)) for i in range(30)]
        fs[3]["ctx"] = {"check": "c"}
        self.assertEqual(len(L.focus(fs, "decision")), 10)
        self.assertEqual(len(L.focus(fs, "failure")), 9)
        self.assertEqual(L.focus(fs), fs)

    def test_parse(self):
        self.assertEqual(L.parse(json.dumps(GOOD), False)["where"], "source")
        t = L.parse("```json\n" + json.dumps(dict(GOOD, next=NEXT)) + "\n```", True)
        self.assertAlmostEqual(sum(t["next"].values()), 1.0)
        bad = [("not json", False), (json.dumps(dict(GOOD, where="floor")), False),
               (json.dumps(dict(GOOD, placed="maybe")), False), (json.dumps(dict(GOOD, hand=1.5)), False),
               (json.dumps(dict(GOOD, monitor={"CONTINUE": 1.0})), False),
               (json.dumps(dict(GOOD, monitor={"CONTINUE": 0.2, "PAUSE": 0.2, "ABORT_STAGE": 0.2})), False),
               (json.dumps(GOOD), True), (json.dumps(dict(GOOD, why="text")), False), ("[1]", False)]
        for text, dec in bad:
            with self.assertRaises(ValueError, msg=text):
                L.parse(text, dec)

    def test_agrees(self):
        self.assertTrue(L.agrees(GOOD, {"where": "source", "placed": "no"}))
        self.assertTrue(L.agrees(GOOD, {"where": "source"}))
        self.assertFalse(L.agrees(GOOD, {"where": "gripper", "placed": "no"}))
        self.assertFalse(L.agrees(GOOD, {"where": "source", "placed": "yes"}))

    def test_prompt_mentions_next_only_at_decisions(self):
        self.assertIn("next:", L.system_prompt(True))
        self.assertNotIn("next", L.system_prompt(False))
        self.assertIn("Why the program stopped", L.user_text(_fs(1, decision=True)))

    def _images(self, plan):
        (self.root / "ds" / "images").mkdir(parents=True, exist_ok=True)
        for f in plan:
            for rel in f["images"].values():
                (self.root / "ds" / rel).write_bytes(b"\xff\xd8\xff\xe0x\xff\xd9")
        return self.root / "ds"

    def test_run_retry_resume_cap_and_ledger(self):
        plan = [_fs(i, decision=(i == 0), where="source" if i % 2 else "bench") for i in range(10)]
        ds = self._images(plan)
        out, led = self.root / "labels.jsonl", self.root / "jobs.jsonl"
        # first frame-set: malformed then good (retried once); second: malformed twice (skipped); third: gateway error
        gw = FakeGateway(["nope", None, "nope", "nope", "ERR"])
        res = L.run(plan[:3], ds, out, gw, max_usd=100, workers=1, batch=2, ledger=led, log=lambda m: None)
        rows = L.read_labels(out)
        st = {r["key"]: r for r in rows}
        self.assertEqual(st[plan[0]["key"]]["status"], "ok")
        self.assertEqual(st[plan[0]["key"]]["attempts"], 2)
        self.assertIn("next", st[plan[0]["key"]]["teacher"])
        self.assertEqual(st[plan[1]["key"]]["status"], "malformed")
        self.assertEqual(st[plan[2]["key"]]["status"], "error")
        self.assertEqual(len(gw.calls[0]["images"]), 1)
        self.assertTrue(gw.calls[0]["images"][0][1].startswith("data:image/jpeg;base64,"))
        self.assertEqual(res["status"], {"ok": 1, "malformed": 1, "error": 1})
        ledger = [json.loads(x) for x in led.read_text().splitlines()]
        self.assertTrue(all(r["kind"] == "label" and r["campaign"] == "jh-vlm" and r["run"] == "smoke-vlm"
                            for r in ledger))
        self.assertAlmostEqual(sum(r["usd"] for r in ledger), 0.04)          # 4 answered calls x [cost]
        self.assertEqual(sum(r["calls"] for r in ledger), 5)
        self.assertEqual(len({r["job"] for r in ledger}), len(ledger))
        # resume: the error row is retried, settled rows are not; the cap stops new calls
        gw2 = FakeGateway(usd=0.5)
        res2 = L.run(plan, ds, out, gw2, max_usd=1.5, workers=1, ledger=led, log=lambda m: None)
        self.assertNotIn(plan[0]["key"], [c["text"] for c in gw2.calls])
        self.assertEqual(len(gw2.calls), 3)      # spent 0.04 + 3 x 0.5 >= 1.5: stop
        self.assertIn("max_usd", res2["stopped"])
        self.assertEqual(L.read_labels(out)[-3]["key"], plan[2]["key"])
        s = L.summary(L.read_labels(out))
        self.assertEqual(s["status"]["error"] if "error" in s["status"] else 0, 0)
        self.assertEqual(s["ok"], 4)
        self.assertIn("agree_by_condition", s)

    def test_run_without_a_dollar_stop(self):
        """D101: max_usd is optional (default None = no dollar stop); the plan's count still bounds the run."""
        plan = [_fs(i, where="source") for i in range(4)]
        ds = self._images(plan)
        gw = FakeGateway(usd=50.0)
        res = L.run(plan, ds, self.root / "nocap.jsonl", gw, workers=1, ledger=None, log=lambda m: None)
        self.assertIsNone(res["stopped"])
        self.assertEqual(len(gw.calls), 4)

    def test_run_stops_on_an_outage(self):
        plan = [_fs(i) for i in range(20)]
        ds = self._images(plan)
        gw = FakeGateway(["ERR"] * 20)
        res = L.run(plan, ds, self.root / "l.jsonl", gw, workers=2, ledger=None, log=lambda m: None)
        self.assertIn("gateway errors in a row", res["stopped"])
        self.assertLess(len(gw.calls), 12)


if __name__ == "__main__":
    unittest.main()
