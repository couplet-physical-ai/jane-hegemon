"""stage/repeatfinish.py + JH_CHAMP_REPEAT_BOXES (stage/lanes.py): a cut champion repeat (D105) finished outside its
lineage on booked lanes: the key only for a work dir under ROOT/reference/runs, a tag ending champ-repeat and an
explicit {box: lanes} file; its L2-on lanes on the work dir's own cap file; the lineage's run dir only read."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import lanes as L
from stage import repeatfinish as RF

TAG = "g1-champ-repeat"
CH = "g0-jane-harness-seed"


def tree_sha(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(root)).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-rf-"))
        self.env = mock.patch.dict(os.environ, {"JH_ROOT": str(self.tmp)})
        self.env.start()
        for k in ("JH_REHEARSE_BOXES", L.REF_ARM_BOXES, L.REPEAT_BOXES):
            os.environ.pop(k, None)
        L._REF_ARM_WORK = L._REPEAT_WORK = None
        self.root = mock.patch.object(RF, "ROOT", self.tmp)
        self.root.start()
        self.work = self.tmp / "reference" / "runs" / "lineage-9-champ-repeat"
        self.boxes = self.tmp / "boxes.json"
        self.boxes.write_text(json.dumps({"i-a": 3, "i-b": 2}))

    def tearDown(self):
        L._REF_ARM_WORK = L._REPEAT_WORK = None
        self.root.stop()
        self.env.stop()

    def lineage(self) -> Path:
        """A lineage-9 run dir with a partial repeat: off arm 3 cells (2 pulled), on arm cached (finished)."""
        rd = self.tmp / "runs" / "lineage-9" / "rounds" / CH
        (rd / "arms").mkdir(parents=True)
        (rd / "round.json").write_text(json.dumps({"cand_dir": "/x/seed", "library_out": "/libs/a"}))
        (rd / f"{TAG}.scenarios.json").write_text(json.dumps({"scenarios": ["T1/nominal/reg", "T2/v:x/hard"], "reps": 2}))
        (rd / "arms" / f"{TAG}-on.json").write_text(json.dumps([{"cell_key": "T1-nominal-reg-s1", "valid": True}]))
        sd = rd / "shifts" / f"{TAG}-off"
        rows = {}
        for k, ok in (("T1-nominal-reg-s1", True), ("T2-v_x-hard-s5", False)):
            (sd / k).mkdir(parents=True)
            (sd / k / "result.json").write_text(json.dumps({"valid": True, "success": ok, "repo_commit": "b069f37abc"}))
            (sd / k / "spec.json").write_text(json.dumps({"seed": 1, "out": "/box/x", "task": k}))
            rows[k] = {"cell_key": k, "scenario": k, "valid": True, "success": ok, "box": "jh-jh-l1-3",
                       "box_id": "i-l1", "gpu": "NVIDIA RTX PRO 4500 Blackwell Server Edition"}
        (sd / "_lanes").mkdir()
        (sd / "_lanes" / "state.json").write_text(json.dumps(
            {"id": "x", "rows": rows, "cells": {k: {"status": "done", "attempts": 1} for k in rows} |
                                              {"T2-v_x-hard-s6": {"status": "todo", "attempts": 0, "started": True}}}))
        return self.tmp / "runs" / "lineage-9"


class Key(Base):
    def test_refused_outside_reference_runs_wrong_tag_or_no_file(self):
        with mock.patch.dict(os.environ, {L.REPEAT_BOXES: f"@{self.boxes}"}):
            for bad in (self.tmp / "runs" / "lineage-9", self.tmp / "reference" / "results", self.tmp / "other"):
                with self.assertRaises(L.ReferenceBoxesRefused):
                    L.allow_repeat_boxes(bad, TAG)
            with self.assertRaises(L.ReferenceBoxesRefused):
                L.allow_repeat_boxes(self.work, "g1-dev")
        for v in ("i-a:3", f"@{self.tmp / 'missing.json'}"):
            with mock.patch.dict(os.environ, {L.REPEAT_BOXES: v}), self.assertRaises(L.ReferenceBoxesRefused):
                L.allow_repeat_boxes(self.work, TAG)
        with mock.patch.dict(os.environ, {L.REPEAT_BOXES: f"@{self.boxes}", "JH_REHEARSE_BOXES": "i-a:1"}):
            with self.assertRaises(L.ReferenceBoxesRefused):
                L.allow_repeat_boxes(self.work, TAG)
        self.assertIsNone(L._REPEAT_WORK)

    def test_the_key_raises_anywhere_else(self):
        with mock.patch.dict(os.environ, {L.REPEAT_BOXES: f"@{self.boxes}"}):
            with self.assertRaises(L.ReferenceBoxesRefused):
                L.reference_tag()
            with self.assertRaises(L.ReferenceBoxesRefused):
                L.booked_boxes()

    def test_booked_lanes_tag_and_own_l2_cap(self):
        fleet = L.l2on_path()
        with mock.patch.dict(os.environ, {L.REPEAT_BOXES: f"@{self.boxes}"}):
            L.allow_repeat_boxes(self.work, TAG)
            self.assertEqual(L.booked_boxes(), {"i-a": 3, "i-b": 2})
            self.assertTrue(L.reference_tag().startswith("champrepeat:"))
            self.assertEqual(L.l2on_path(), self.work.resolve() / "l2on.json")
            self.assertNotEqual(L.l2on_path(), fleet)
            (self.work).mkdir(parents=True)
            (self.work / "l2on-cap.json").write_text(json.dumps({"cap": 1}))
            led = L.Ledger(self.tmp / "lanes.json")
            self.assertEqual(led.l2_path, self.work.resolve() / "l2on.json")
            self.assertIsNotNone(led.reserve("j", "a1", "i-a", True, 6, ["c"]))
            self.assertIsNone(led.reserve("j", "a2", "i-a", True, 6, ["c"]))   # its own cap of 1, not the fleet's
            self.assertIsNotNone(led.reserve("j", "a3", "i-a", False, 6, ["c"]))
            e = json.loads((self.tmp / "lanes.json").read_text())["lanes"]["a1"]
            self.assertTrue(e["refarm"].startswith("champrepeat:"))
        self.assertNotIn("a1", (json.loads(fleet.read_text()).get("lanes") or {}) if fleet.exists() else {})


class Prepare(Base):
    def test_copy_is_checksummed_and_the_lineage_untouched(self):
        src = self.lineage()
        before = tree_sha(src)
        c = RF.prepare(9, TAG, self.work)
        self.assertEqual(tree_sha(src), before)
        run = Path(c["run"])
        self.assertEqual(run.name, "lineage-9")
        self.assertEqual(c["arm_caches_copied"], [f"{TAG}-on"])
        man = json.loads((self.work / "copy-manifest.json").read_text())["files"]
        for rel, sha in man.items():
            self.assertEqual(RF.sha256(self.work / rel), sha)
        self.assertTrue((run / "rounds" / CH / "shifts" / f"{TAG}-off" / "T1-nominal-reg-s1" / "result.json").is_file())
        again = RF.prepare(9, TAG, self.work)   # idempotent: nothing re-copied
        self.assertEqual(again["prepared_at"], c["prepared_at"])

    def test_refusals(self):
        self.lineage()
        for bad in (self.tmp / "runs" / "lineage-9" / "x", self.tmp / "elsewhere"):
            with self.assertRaises(SystemExit):
                RF.prepare(9, TAG, bad)
        with self.assertRaises(SystemExit):
            RF.prepare(9, "g1-dev", self.work)

    def test_proof_removes_only_the_named_cells(self):
        src = self.lineage()
        before = tree_sha(src)
        proof = {f"{TAG}-off": ["T2-v_x-hard-s5"]}
        c = RF.prepare(9, TAG, self.work, proof)
        self.assertEqual(tree_sha(src), before)
        sd = Path(c["run"]) / "rounds" / CH / "shifts" / f"{TAG}-off"
        self.assertFalse((sd / "T2-v_x-hard-s5").exists())
        st = json.loads((sd / "_lanes" / "state.json").read_text())
        self.assertNotIn("T2-v_x-hard-s5", st["rows"])
        self.assertIn("T1-nominal-reg-s1", st["rows"])
        self.assertEqual(c["arm_caches_copied"], [])   # a proof never takes a finished arm's cache
        self.assertEqual(json.loads(Path(c["scenarios"]).read_text())["scenarios"], ["T2/v:x/hard"])

    def test_provenance_marks_where_each_cell_ran(self):
        self.lineage()
        c = RF.prepare(9, TAG, self.work)
        sd = Path(c["run"]) / "rounds" / CH / "shifts" / f"{TAG}-off"
        (sd / "T2-v_x-hard-s6").mkdir()
        (sd / "T2-v_x-hard-s6" / "result.json").write_text(json.dumps({"valid": True, "success": True, "repo_commit": "b069f37abc"}))
        st = json.loads((sd / "_lanes" / "state.json").read_text())
        st["rows"]["T2-v_x-hard-s6"] = {"cell_key": "T2-v_x-hard-s6", "valid": True, "success": True,
                                        "box": "jh-jh-era2-f6-s2-1", "gpu": "NVIDIA RTX PRO 4500 Blackwell Server Edition"}
        (sd / "_lanes" / "state.json").write_text(json.dumps(st))
        (self.work / "run.json").write_text(json.dumps({"bundle": "cecb91a8b", "src_ref": "1ba3aae8"}))
        p = RF.provenance(self.work)
        by = {(x["arm"], x["cell_key"]): x for x in p["cells"]}
        self.assertEqual(by[(f"{TAG}-off", "T1-nominal-reg-s1")]["where"], "lineage")
        self.assertTrue(by[(f"{TAG}-off", "T1-nominal-reg-s1")]["in_generation"])
        new = by[(f"{TAG}-off", "T2-v_x-hard-s6")]
        self.assertEqual((new["where"], new["in_generation"], new["bundle"]), ("era2-booked", False, "cecb91a8b"))
        self.assertEqual(new["lab_commit"], "b069f37abc")
        self.assertEqual(by[(f"{TAG}-on", "T1-nominal-reg-s1")]["where"], "lineage")   # from the finished arm's cache
        self.assertEqual((p["outside"], p["in_generation"]), (1, 3))

    def test_spec_sha_ignores_box_side_keys(self):
        a = {"seed": 1, "task": "x", "out": "/a", "target": "ws://1", "stage": "/s1", "server_env": "{}", "server_script": "s"}
        b = {"seed": 1, "task": "x", "out": "/b", "target": "ws://2"}
        self.assertEqual(RF.spec_sha(a), RF.spec_sha(b))
        self.assertNotEqual(RF.spec_sha(a), RF.spec_sha({**b, "seed": 2}))


if __name__ == "__main__":
    unittest.main()
