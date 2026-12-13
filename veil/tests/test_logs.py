import re
"""The shift-log Veil: no forbidden word reaches the workspace, the WO mapping is stable, outcomes map right."""
import datetime as dt
import json
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from veil.core import lint
from veil.logs import (OUTSIDE, SplitError, VeilWriter, WorkOrderMap, build_shiftlogs, cell_key, outcome, shift_log,
                       ShiftClock, strip_jpeg_metadata)
from veil.tests.fixtures import JPEG, make_day, make_shift


def all_bytes(root: Path):
    for p in sorted(root.rglob("*")):
        if p.is_file():
            yield p, p.read_bytes()


class WorkspaceIsClean(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.day = self.tmp / "runs" / "lineage-1" / "rounds" / "c1" / "shifts" / "day"
        make_day(self.day, n=6)
        self.ws = self.tmp / "ws"
        self.w = VeilWriter(self.ws)
        self.wos = WorkOrderMap(self.tmp / "veil" / "wo.json")
        self.res = build_shiftlogs([self.day], self.w, self.wos, day=dt.date(2026, 11, 17))

    def test_no_forbidden_word_or_outside_path_anywhere(self):
        n = 0
        for p, data in all_bytes(self.ws):
            rel = str(p.relative_to(self.ws))
            self.assertFalse(lint(rel), rel)
            if p.suffix == ".jpg":
                self.assertNotIn(b"seed", data)
                self.assertNotIn(b"isaac", data)
                continue
            text = data.decode()
            self.assertEqual(lint(text), [], (rel, lint(text)[:3]))
            self.assertIsNone(OUTSIDE.search(text), (rel, OUTSIDE.search(text)))
            for leak in ("940100", "940101", "stall_long", "hand_block", "nudge_ball", "/hard", "/reg", "dropped",
                         "T1.retry_after_pick_fail", "train:", ".usda"):
                self.assertNotIn(leak, text, (rel, leak))
            n += 1
        self.assertGreater(n, 10)

    def test_layout_and_rows(self):
        orders = self.res["orders"]
        self.assertEqual(len(orders), 6)
        for o in orders:
            d = self.ws / "shiftlogs" / o["name"]
            self.assertTrue((d / "order.json").exists() and (d / "shift.log").exists())
            self.assertEqual(len(list((d / "frames").glob("*.jpg"))), 3)
            order = json.loads((d / "order.json").read_text())
            self.assertRegex(order["work_order"], r"^WO-\d{4}$")
            self.assertEqual(order["start"], o["start"])
            self.assertIn("bench", order["station"])
            self.assertEqual(order["attempts"][0]["reason"], "no straight-line path (descend to hover)")
            self.assertNotIn("variant", json.dumps(order))
        rows = [json.loads(x) for x in (self.ws / "shiftlogs" / "calls.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), 24)
        dec = [r for r in rows if r["kind"] == "decide"]
        self.assertTrue(all(r["failure"] == "no straight-line path (descend to hover)" for r in dec))
        self.assertTrue(all(r["dir"].startswith("/work/shiftlogs/WO-") for r in rows))  # judges.load_rows layout
        self.assertTrue(all(set(r) .isdisjoint({"seed", "sim_t", "withheld", "usage", "hand_box"}) for r in rows))
        self.assertEqual({r["who"] for r in rows}, {"fast layer", "Jev"})
        self.assertTrue(all("next_attempt" in r for r in dec))
        self.assertEqual(rows[0]["log"], ["frames/00001_m1_top.jpg"])
        digest = (self.ws / "shiftlogs" / "digest.md").read_text()
        self.assertIn("no straight-line path (descend to hover)", digest)
        self.assertIn("fast layer:RETRY_STAGE", digest)

    def test_shift_clock_and_log(self):
        log = (self.ws / "shiftlogs" / self.res["orders"][0]["name"] / "shift.log").read_text().splitlines()
        self.assertTrue(re.match(r"(0[7-9]|1[0-5]):", log[0]) and " routine grip_check" in log[0], log)
        self.assertFalse(any("colliders" in x or "EPISODE" in x or "would fire" in x for x in log))
        self.assertTrue(any(" library r1 search failed" in x for x in log))
        self.assertTrue(any(x.endswith("note {'caption': 'heating'}") for x in log), log)
        self.assertTrue(any("[redacted]" in x for x in log))  # the sim_t line: redacted, never raw
        self.assertTrue(any(v.where.endswith("shift.log") for v in self.w.violations))

    def test_mapping_is_stable_and_kept_outside(self):
        again = VeilWriter(self.tmp / "ws2")
        res2 = build_shiftlogs([self.day], again, WorkOrderMap(self.tmp / "veil" / "wo.json"), day=dt.date(2026, 11, 17))
        self.assertEqual({o["key"]: o["wo"] for o in self.res["orders"]}, {o["key"]: o["wo"] for o in res2["orders"]})
        m = WorkOrderMap(self.tmp / "veil" / "wo.json")
        o = self.res["orders"][0]
        self.assertEqual(m.key(o["wo"]), o["key"])
        self.assertEqual(o["key"], cell_key(o["cell"]["scenario"], o["cell"]["seed"]))
        self.assertFalse(any("wo.json" in str(p) for p in self.ws.rglob("*")))
        self.assertEqual(len(set(m.all().values())), len(m.all()))

    def test_cells_come_back_for_rehearsal(self):
        cells = [o["cell"] for o in self.res["orders"]]
        self.assertTrue(all(c["scenario"].startswith("P4a/") and c["seed"] in (940100, 940101) for c in cells))
        self.assertTrue(all(isinstance(c["rep"], int) for c in cells))


class FloorWorkOrders(unittest.TestCase):
    def test_the_work_order_jane_saw_during_the_day_is_kept(self):
        tmp = Path(tempfile.mkdtemp())
        make_shift(tmp / "in", "P4a/nominal/reg", 940100, floor_wo="WO-4471")
        make_shift(tmp / "in", "P4a/nominal/hard", 940100, floor_wo="WO-4471")  # a hash collision on the floor
        res = build_shiftlogs([tmp / "in"], VeilWriter(tmp / "ws"), WorkOrderMap(tmp / "wo.json"))
        self.assertEqual(sorted(o["name"] for o in res["orders"]), ["WO-4471", "WO-4471-2"])
        rows = [json.loads(x) for x in (tmp / "ws" / "shiftlogs" / "calls.jsonl").read_text().splitlines()]
        mine = [r for r in rows if r["who"] == "you"]
        self.assertEqual(len(mine), 2)
        self.assertEqual(mine[0]["why"], "the ball sits in the dish")
        self.assertNotIn("prompt", mine[0])
        order = json.loads((tmp / "ws" / "shiftlogs" / "WO-4471" / "order.json").read_text())
        self.assertEqual(order["attempts"][0]["next_step"]["by"], "you")
        from veil.core import shift_slot
        self.assertEqual(order["station"], f"Miami lab, bench {shift_slot('WO-4471')[0]}, P4a station")
        self.assertEqual(order["calls_to_you"], 1)


class Outcomes(unittest.TestCase):
    def test_outcome_mapping(self):
        self.assertEqual(outcome({"success_referee": True, "success_referee_strict": True}), "done")
        self.assertEqual(outcome({"success_referee": True, "success_referee_strict": False}), "disturbed station")
        self.assertEqual(outcome({"success_referee": False, "success_referee_strict": False}), "not done")
        self.assertEqual(outcome({"success": True, "success_strict": None}), "done")
        self.assertEqual(outcome({}), "not done")


class FailClosed(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def _build(self, **kw):
        return build_shiftlogs([self.tmp / "in"], VeilWriter(self.tmp / "ws"), WorkOrderMap(self.tmp / "wo.json"), **kw)

    def test_dev_guard_heldout_and_sealed_seeds_refused(self):
        for seed, split in ((960000, "dev"), (961000, "guard"), (975000, "train"), (930001, "train"), (950001, "train"),
                            (940100, "dev")):
            with self.subTest(seed=seed, split=split):
                import shutil
                shutil.rmtree(self.tmp / "in", ignore_errors=True)
                make_shift(self.tmp / "in", "P4a/nominal/reg", seed, split=split)
                with self.assertRaises(SplitError):
                    self._build()
                self.assertFalse((self.tmp / "ws" / "shiftlogs").exists())

    def test_train_min(self):
        make_shift(self.tmp / "in", "P4a/nominal/reg", 940000, floor_block=False)
        with self.assertRaises(SplitError):
            self._build()
        self.assertEqual(len(self._build(train_min=940000)["orders"]), 1)

    def test_heldout_path_refused(self):
        make_shift(self.tmp / "in" / "heldout", "P4a/nominal/reg", 940100)
        with self.assertRaises(SplitError):
            self._build()

    def test_dirty_text_is_redacted_line_by_line(self):
        w = VeilWriter(self.tmp / "w")
        w.text("notes.md", "line one\nthe episode ended\nline three\n")
        self.assertEqual((self.tmp / "w" / "notes.md").read_text(), "line one\n[redacted]\nline three\n")
        self.assertEqual(w.violations[0].words, ["episod"])

    def test_dirty_path_refused(self):
        w = VeilWriter(self.tmp / "w")
        self.assertIsNone(w.text("sim/notes.md", "ok"))
        self.assertIsNone(w.text("../escape.md", "ok"))
        self.assertFalse((self.tmp / "escape.md").exists())

    def test_json_values_and_keys(self):
        w = VeilWriter(self.tmp / "w")
        w.json("a.json", {"episodes": 3, "seed": 4, "note": "isaac frame", "ok": "fine", "source": ["/data/x"],
                          "nested": [{"chaos": 1, "t": "withheld:T1.x: slipped"}]})
        d = json.loads((self.tmp / "w" / "a.json").read_text())
        self.assertEqual(d, {"shifts": 3, "note": "[redacted]", "ok": "fine", "nested": [{"t": "slipped"}]})

    def test_jpeg_metadata_stripped(self):
        out = strip_jpeg_metadata(JPEG)
        self.assertTrue(out.startswith(b"\xff\xd8\xff\xe0") and out.endswith(b"\xff\xd9"))
        self.assertNotIn(b"seed", out)
        self.assertNotIn(b"isaac", out)
        self.assertIsNone(strip_jpeg_metadata(b"not a jpeg"))

    def test_clock(self):
        c = ShiftClock(dt.datetime(2026, 11, 17, 7, 20))
        self.assertEqual(c.at(65.4), "07:21:05")
        self.assertIsNone(c.at(None))
        self.assertEqual(shift_log("garbage\n", c), "")


if __name__ == "__main__":
    unittest.main()


class OurBuildersMakeNoVeilHits(unittest.TestCase):
    """The night workspace our builders generate from realistic shifts has ZERO Veil hits: every hit means our own code
    copied a forbidden word and the Veil's redaction had to catch it (Nov 17: `reflex_run.variant` in order.json, 8 per
    night). The fixture's deliberately dirty routine log line (`sim_t ... simulator`, to test redaction) is the only
    input left out here."""

    def test_zero_hits(self):
        from veil.tests import fixtures as F
        tmp = Path(tempfile.mkdtemp())
        day = tmp / "runs" / "lineage-2" / "rounds" / "c1" / "shifts" / "day"
        clean_log = "".join(x + "\n" for x in F.LOG.splitlines() if "sim_t" not in x)
        with mock.patch.object(F, "LOG", clean_log):
            F.make_day(day, n=8)
            F.make_shift(day, "P4a/v1:camera_dropout/hard", 940102, floor_wo="WO-1234")  # the L2-on day shape
        w = VeilWriter(tmp / "ws")
        res = build_shiftlogs([day], w, WorkOrderMap(tmp / "veil" / "wo.json"), day=dt.date(2026, 11, 17))
        self.assertGreaterEqual(len(res["orders"]), 9)
        self.assertEqual([(v.where, v.words) for v in w.violations], [])
        order = json.loads(next((tmp / "ws" / "shiftlogs").glob("*/order.json")).read_text())
        rec = [a["recovery"] for a in order["attempts"] if "recovery" in a]
        self.assertTrue(rec and all("variant" not in r and r.get("allowed_deg") == [15.0] for r in rec), order["attempts"])


class ReflexKey(unittest.TestCase):
    """D31: exam `veil.reflex_key` renames the reflex record's `variant` key (lineage 3: `plan`, the name Jane's reading
    copy of r1 uses) instead of dropping it. Absent (lineage 2): dropped, byte-identical workspace. Zero Veil hits both."""

    def _build(self, tmp: Path, ws: str, **kw):
        from veil.tests import fixtures as F
        day = tmp / "runs" / "lineage-3" / "rounds" / "c1" / "shifts" / "day"
        if not day.exists():
            clean_log = "".join(x + "\n" for x in F.LOG.splitlines() if "sim_t" not in x)
            with mock.patch.object(F, "LOG", clean_log):
                F.make_day(day, n=8)
                F.make_shift(day, "P4a/v1:camera_dropout/hard", 940102, floor_wo="WO-1234")
        w = VeilWriter(tmp / ws)
        build_shiftlogs([day], w, WorkOrderMap(tmp / "veil" / "wo.json"), day=dt.date(2026, 11, 17), **kw)
        self.assertEqual([(v.where, v.words) for v in w.violations], [])
        return {str(p.relative_to(tmp / ws)): p.read_bytes() for p in sorted((tmp / ws).rglob("*")) if p.is_file()}

    def test_rename_and_drop(self):
        tmp = Path(tempfile.mkdtemp())
        default, none, plan = self._build(tmp, "a"), self._build(tmp, "b", reflex_key=None), self._build(tmp, "c", reflex_key="plan")
        self.assertEqual(default, none)                          # lineage 2: byte-identical
        orders = [json.loads(v) for k, v in plan.items() if k.endswith("order.json")]
        rec = [a["recovery"] for o in orders for a in o["attempts"] if "recovery" in a]
        self.assertTrue(rec)
        for r in rec:
            self.assertEqual(list(r), ["plan", "allowed_deg"])     # renamed in place, order kept
            self.assertEqual(r["plan"], "precheck")
        self.assertNotEqual(default, plan)

    def test_exam_key(self):
        from veil.core import VeilError
        from veil.logs import exam_reflex_key
        repo = Path(__file__).resolve().parents[2]
        self.assertIsNone(exam_reflex_key(repo / "pack" / "exams" / "lineage-2.json"))
        self.assertIsNone(exam_reflex_key(repo / "pack" / "exam.json"))
        tmp = Path(tempfile.mkdtemp())
        (tmp / "l3.json").write_text(json.dumps({"veil": {"reflex_key": "plan"}}))
        self.assertEqual(exam_reflex_key(tmp / "l3.json"), "plan")
        (tmp / "bad.json").write_text(json.dumps({"veil": {"reflex_key": "variant"}}))
        with self.assertRaises(VeilError):
            exam_reflex_key(tmp / "bad.json")
        with mock.patch.dict(os.environ, {"JH_EXAM": str(tmp / "l3.json")}):
            self.assertEqual(exam_reflex_key(), "plan")


class ReAskedDecision(unittest.TestCase):
    """D36: Jane asked again on a decision the fast layer (or Jev) already answered (floor.escalation's records carry
    `asked_after`) shares that decision's next attempt, and the answer she changed is marked `replaced_by` and left out
    of the digest's decision clusters. Records without the key (lineages 1-2) render exactly as before."""

    GEOM = "no collision-free grasp found for the ball (clearance 4.2 mm)"

    def _shift(self, root: Path, marked: bool, jane_choice="REGRASP"):
        d = make_shift(root, "P4a/nominal/reg", 940100, floor_wo="WO-7311")
        res = json.loads((d / "result.json").read_text())
        res["hook_results"]["crystal"]["attempts"] = [
            {"n": 1, "t0": 1.0, "t1": 4.0, "success": False, "reason": self.GEOM,
             "jev_next": {"action": "RETRY_STAGE", "reflex": "r1:approach:sweep", "src": "l1"}},
            {"n": 2, "t0": 6.0, "t1": 9.0, "success": False, "reason": self.GEOM.replace("4.2", "3.9"),
             "jev_next": {"action": jane_choice, "reflex": None, "src": "l2j"}},
            {"n": 3, "t0": 18.0, "t1": 30.0, "success": True, "reason": ""}]
        (d / "result.json").write_text(json.dumps(res))
        jane = {"kind": "decide", "src": "l2j", "t_apply": 16.0, "ok": True, "sent": True, "choice": jane_choice,
                "why": "the ball sits in the dish", "trigger": "repeat", "failure": self.GEOM.replace("4.2", "3.9"),
                "l1": {"action": "RETRY_STAGE", "reflex": "r1:approach:sweep"}}
        if marked:
            jane["asked_after"] = "l1"
        rows = [{"kind": "decide", "src": "l1", "t_apply": 4.0, "ok": True, "failure": self.GEOM, "choice": "RETRY_STAGE",
                 "reflex": "r1:approach:sweep"},
                {"kind": "decide", "src": "l1", "t_apply": 9.0, "ok": True, "failure": self.GEOM.replace("4.2", "3.9"),
                 "choice": "RETRY_STAGE", "reflex": "r1:approach:sweep"},
                {"kind": "monitor", "src": "l1", "t_obs": 12.0, "ok": True, "choice": "CONTINUE"},   # during Jane's call
                jane]
        (d / "jev_calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        return d

    def _build(self, marked: bool, **kw):
        from veil.tests import fixtures as F
        tmp = Path(tempfile.mkdtemp())
        clean_log = "".join(x + "\n" for x in F.LOG.splitlines() if "sim_t" not in x)   # the deliberately dirty line
        with mock.patch.object(F, "LOG", clean_log):
            self._shift(tmp / "in", marked, **kw)
        w = VeilWriter(tmp / "ws")
        build_shiftlogs([tmp / "in"], w, WorkOrderMap(tmp / "wo.json"), day=dt.date(2026, 11, 17))
        self.assertEqual([(v.where, v.words) for v in w.violations], [])
        sl = tmp / "ws" / "shiftlogs"
        rows = [json.loads(x) for x in (sl / "calls.jsonl").read_text().splitlines()]
        return [r for r in rows if r["kind"] == "decide"], (sl / "digest.md").read_text()

    def test_marked_reask_shares_the_next_attempt(self):
        dec, digest = self._build(True)
        self.assertEqual([(r["who"], r.get("choice"), (r["next_attempt"] or {}).get("done")) for r in dec],
                         [("fast layer", "RETRY_STAGE", False), ("fast layer", "RETRY_STAGE", True), ("you", "REGRASP", True)])
        self.assertEqual([r.get("replaced_by") for r in dec], [None, "you", None])
        self.assertEqual(dec[2]["l1"], {"action": "RETRY_STAGE", "reflex": "r1:approach:sweep"})
        self.assertNotIn("asked_after", dec[2])
        self.assertNotIn("trigger", dec[2])
        line = next(x for x in digest.splitlines() if x.startswith("| no collision-free grasp"))
        self.assertEqual(line, "| no collision-free grasp found for the ball (clearance # mm) | 2 | "
                               "fast layer:RETRY_STAGE 1 (0/1), you:REGRASP 1 (1/1) |")
        self.assertIn("- decide: fast layer 2", digest)    # L1 still answered both: the questions table counts it

    def test_jane_agreeing_replaces_nothing(self):
        dec, digest = self._build(True, jane_choice="RETRY_STAGE")
        self.assertEqual([r.get("replaced_by") for r in dec], [None, None, None])
        self.assertEqual([(r["next_attempt"] or {}).get("done") for r in dec], [False, True, True])

    def test_unmarked_rows_render_as_before(self):
        """Lineage 2's records (no `asked_after`): every decide row is its own decision point, nothing replaced."""
        dec, digest = self._build(False)
        self.assertEqual([(r["next_attempt"] or {}).get("done") for r in dec], [False, True, None])
        self.assertEqual([r.get("replaced_by") for r in dec], [None, None, None])
        self.assertIn("fast layer:RETRY_STAGE 2 (1/2)", digest)
