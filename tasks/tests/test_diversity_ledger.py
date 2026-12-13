"""tasks.diversity (D60): the ledger is complete and valid, in sync with the packages and exams, the aggregates are
right on known values, and nothing of the sealed supplement but numbers reaches the report, the section or the event."""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from tasks import diversity as TD
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]


def entry(t, verbs, objs, scene, light, rec, status="ready", batch="L4 batch 1"):
    return {"task": t, "title": f"title of {t}", "batch": batch, "lineage": 4, "status": status, "verbs": verbs,
            "objects": [{"class": c, "colour": "grey", "material": "plastic", "state": "rigid"} for c in objs],
            "scene_type": scene, "lighting_label": light, "challenge_recovery": rec, "source": "test"}


class Ledger(unittest.TestCase):
    def setUp(self):
        self.led = TD.load()

    def test_valid_and_complete(self):
        self.assertEqual(TD.check(self.led, REPO / "tasks"), [])

    def test_every_package_has_an_entry(self):
        pk = {p.parent.name for p in (REPO / "tasks").glob("T*/task.json")}
        self.assertTrue(pk <= {e["task"] for e in self.led["tasks"]})
        self.assertIn("P4a", {e["task"] for e in self.led["tasks"]})

    def test_in_sync_with_packages_and_exams(self):
        WH.all_exams()                     # the sync reads every frozen exam's tasks
        led = copy.deepcopy(self.led)
        self.assertEqual(TD.sync(led), [], "run python3 -m tasks.diversity sync")

    def test_no_heldout_task_in_the_public_ledger(self):
        # the exams' sealed first-time tasks are not packages any more; none of the public entries is one of them
        WH.all_exams()
        exams = TD.load_exams()
        for e in self.led["tasks"]:
            if TD.TID.match(e["task"]) and e["status"] in TD.IN_EXAM:
                self.assertIsNotNone(TD.exam_status(e["task"], exams), f"{e['task']}: in an exam per the ledger only")

    def test_missing_entry_is_reported(self):
        led = copy.deepcopy(self.led)
        led["tasks"] = [e for e in led["tasks"] if e["task"] != "T418"]
        self.assertTrue(any("T418" in p for p in TD.check(led, REPO / "tasks")))

    def test_value_outside_vocabulary(self):
        led = copy.deepcopy(self.led)
        led["tasks"][1]["verbs"] = ["juggle"]
        self.assertTrue(any("juggle" in p for p in TD.check(led, REPO / "tasks")))


class Aggregates(unittest.TestCase):
    def ledger(self, tasks):
        voc = TD.load()["vocabulary"]
        return {"schema": TD.SCHEMA, "batch_order": ["L4 batch 1", "L4 batch 2"], "vocabulary": voc, "tasks": tasks}

    def test_known_values(self):
        ts = [entry("T901", ["place"], ["cup"], "kitchen", "dim", "look_again"),
              entry("T902", ["stack"], ["case"], "warehouse", "bright", "regrasp"),
              entry("T903", ["hang"], ["bag"], "workshop", "normal", "reorient"),
              entry("T904", ["insert"], ["tray"], "lab bench", "variable", "unstack")]
        rep = TD.report(self.ledger(ts), [])
        ax = rep["sets"]["ready"]["axes"]
        for a in TD.AXES:
            self.assertAlmostEqual(ax[a]["effective"], 4.0, places=2)   # uniform 4 -> 4
        same = [entry(f"T90{i}", ["place"], ["cup"], "kitchen", "dim", "look_again") for i in range(5)]
        rep = TD.report(self.ledger(same), [])
        for a in TD.STEER:
            self.assertEqual(rep["sets"]["all"]["axes"][a]["effective"], 1.0)   # one class -> 1
        self.assertEqual(rep["sets"]["all"]["axes"]["task"]["effective"], 5.0)

    def test_two_verbs_count_under_both(self):
        ts = [entry("T901", ["place", "stack"], ["cup"], "kitchen", "dim", "look_again"),
              entry("T902", ["place"], ["cup"], "kitchen", "dim", "look_again")]
        ax = TD.axes_of(ts)
        p = [2 / 3, 1 / 3]
        import math
        self.assertAlmostEqual(ax["verb"]["effective"], round(math.exp(-sum(x * math.log(x) for x in p)), 2))

    def test_sets_and_weakest(self):
        ts = [entry("T901", ["place"], ["cup"], "kitchen", "dim", "look_again", status="in-exam"),
              entry("T902", ["stack"], ["case"], "warehouse", "dim", "look_again", status="graduated"),
              entry("T903", ["hang"], ["bag"], "workshop", "normal", "regrasp", status="dropped")]
        rep = TD.report(self.ledger(ts), [entry("T909", ["sort"], ["vial"], "greenhouse", "bright", "look_again",
                                                 status="in-exam", batch="L4 batch 2")])
        self.assertEqual(rep["sets"]["all"]["n"], 4)
        self.assertEqual(rep["sets"]["in_exam"]["n"], 3)
        self.assertEqual(rep["sets"]["ready"]["n"], 0)
        self.assertEqual(rep["weakest"]["in_exam"], "recovery")        # look_again x3
        self.assertEqual(rep["batches"]["L4 batch 2"]["n"], 1)

    def test_sealed_only_as_numbers(self):
        ts = [entry("T901", ["place"], ["cup"], "kitchen", "dim", "look_again", status="in-exam")]
        sealed = [entry("T960", ["pour"], ["zzsecretthing"], "greenhouse", "bright", "unstack", status="in-exam")]
        sealed[0]["title"] = "Qqq unique sealed title"
        led = self.ledger(ts)
        rep = TD.report(led, sealed)
        out = json.dumps(rep) + TD.section(rep, led) + json.dumps(TD.event(rep))
        for s in ("T960", "zzsecretthing", "Qqq unique", "pour", "greenhouse", "unstack"):
            self.assertNotIn(s, out)
        self.assertNotIn("zzsecretthing", json.dumps(TD.labels({"tasks": ts})))
        self.assertEqual(rep["sets"]["in_exam"]["axes"]["verb"]["effective"], 2.0)   # merged: counted, never named

    def test_missing_sealed_is_said(self):
        led = self.ledger([entry("T901", ["place"], ["cup"], "kitchen", "dim", "look_again")])
        self.assertIn("not readable", TD.section(TD.report(led, None), led))
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(TD.load_sealed(Path(d) / "absent.json"))

    def test_event_shape(self):
        led = self.ledger([entry("T901", ["place"], ["cup"], "kitchen", "dim", "look_again", status="in-exam")])
        ev = TD.event(TD.report(led, []))
        self.assertEqual(ev["event"], "task-diversity")
        self.assertEqual(set(ev["sets"]), {"all", "in_exam", "ready"})
        self.assertEqual(set(ev["sets"]["all"]["axes"]), set(TD.AXES))
        self.assertEqual(len(ev["ledgerSha"]), 16)


class Status(unittest.TestCase):
    def test_exam_status(self):
        exams = {3: {"first_time": {"dev": ["T302"], "tasks": {"T302": {}}}, "task": "P4a"},
                 4: {"task": "P4a", "conditions": ["nominal"]}}
        self.assertEqual(TD.exam_status("T302", exams), ("in-exam", 3))
        exams[4]["known_tasks"] = ["P4a", "T302"]
        self.assertEqual(TD.exam_status("T302", exams), ("graduated", 3))
        self.assertIsNone(TD.exam_status("T401", exams))

    def test_pool_beats_ledger_exam_beats_pool(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "T950").mkdir()
            (Path(d) / "T950" / "task.json").write_text(json.dumps({"id": "T950", "pool": "dropped"}))
            e = entry("T950", ["place"], ["cup"], "kitchen", "dim", "look_again", status="pending")
            self.assertEqual(TD.derive_status(e, Path(d), {}), "dropped")
            self.assertEqual(TD.derive_status(e, Path(d), {3: {"first_time": {"dev": ["T950"]}}}), "in-exam")
            e2 = entry("T951", ["place"], ["cup"], "kitchen", "dim", "look_again", status="dropped")
            self.assertEqual(TD.derive_status(e2, Path(d), {}), "dropped")


class Section(unittest.TestCase):
    def test_write_section_idempotent(self):
        led = TD.load()
        rep = TD.report(led, [])
        sec = TD.section(rep, led)
        base = "# First-time score\n\nsome table\n"
        once = TD.write_section(base, sec)
        self.assertEqual(TD.write_section(once, sec), once)
        self.assertTrue(once.startswith(base.rstrip("\n")))
        self.assertIn("## Task diversity (effective number per axis)", once)

    def test_cli_report(self):
        with tempfile.TemporaryDirectory() as d:
            ft = Path(d) / "FIRST-TIME.md"
            ft.write_text("# x\n")
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(TD.main(["report", "--write", "--first-time", str(ft),
                                          "--sealed", str(Path(d) / "none.json")]), 0)
            self.assertIn(TD.MARK_O, ft.read_text())


if __name__ == "__main__":
    unittest.main()


class DriverEvent(unittest.TestCase):
    """scripts/lineages.py Driver.task_diversity: one event per change of the aggregates, and the FIRST-TIME section."""

    def driver(self, ledger_text: str | None, sealed: Path):
        import importlib.util
        import types
        spec = importlib.util.spec_from_file_location("lineages_td", REPO / "scripts" / "lineages.py")
        L = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(L)
        d = L.Driver.__new__(L.Driver)
        d.w = types.SimpleNamespace(dry=False)
        d.events, d.saved, d.pushed, d.said = [], [], [], []
        d.show_main = lambda path: ledger_text
        d.event = lambda n, ev: d.events.append((n, ev))
        d.save_dj = lambda n, dj: d.saved.append(dict(dj))
        d.say = d.said.append
        repo = Path(tempfile.mkdtemp(prefix="jh-td-"))
        self.addCleanup(__import__("shutil").rmtree, repo, True)
        (repo / "lineages").mkdir()
        (repo / "lineages" / "FIRST-TIME.md").write_text("# First-time\n")

        def commit_push(msg, mutate):
            d.pushed.append((msg, mutate(repo)))
        d.commit_push = commit_push
        self._old = TD.SEALED
        TD.SEALED = sealed
        self.addCleanup(setattr, TD, "SEALED", self._old)
        return d, repo

    def test_once_per_change(self):
        with tempfile.TemporaryDirectory() as t:
            sealed = Path(t) / "heldout.json"
            sealed.write_text(json.dumps({"tasks": [entry("T960", ["pour"], ["zzsecret"], "greenhouse", "bright",
                                                          "unstack", status="in-exam", batch="L3 batch")]}))
            led = TD.load()
            drv, repo = self.driver(json.dumps(led), sealed)
            dj: dict = {}
            drv.task_diversity(3, dj)
            drv.task_diversity(3, dj)                      # unchanged: nothing new
            self.assertEqual(len(drv.events), 1)
            n, ev = drv.events[0]
            self.assertEqual((n, ev["event"]), (3, "task-diversity"))
            self.assertTrue(ev["sealedMerged"])
            self.assertNotIn("T960", json.dumps(ev))
            self.assertNotIn("zzsecret", json.dumps(ev))
            self.assertEqual(len(drv.pushed), 1)
            md = (repo / "lineages" / "FIRST-TIME.md").read_text()
            self.assertIn("## Task diversity (effective number per axis)", md)
            self.assertNotIn("T960", md)
            led["tasks"][0]["verbs"] = ["place", "stack"]   # the aggregates change: one more event
            drv.show_main = lambda path: json.dumps(led)
            drv.task_diversity(3, dj)
            self.assertEqual(len(drv.events), 2)

    def test_no_ledger_or_bad_ledger_is_quiet(self):
        drv, _ = self.driver(None, Path("/nonexistent"))
        drv.task_diversity(3, {})
        self.assertEqual(drv.events, [])
        drv.show_main = lambda path: "{not json"
        drv.task_diversity(3, {})
        self.assertEqual(drv.events, [])
        self.assertTrue(drv.said)
