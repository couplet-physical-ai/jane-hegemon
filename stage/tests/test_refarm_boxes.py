"""JH_REFERENCE_ARM_BOXES (stage/refarm.py ENV_BOXES, stage/lanes.py): the reference arm on its own booked Era-2 lanes,
only for a work dir under ROOT/reference/runs, an ordinary job with the same id, its own lanes counted, the box's
additional lab tree used without re-preparing the box."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import lanes as L
from stage import refarm as RA
from stage.tests.test_refarm import Base


class Scope(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-refbox-"))
        self.env = mock.patch.dict(os.environ, {"JH_ROOT": str(self.tmp)})
        self.env.start()
        os.environ.pop("JH_REHEARSE_BOXES", None)
        os.environ.pop(L.REF_ARM_BOXES, None)
        L._REF_ARM_WORK = None

    def tearDown(self):
        L._REF_ARM_WORK = None
        self.env.stop()

    def test_refused_outside_the_reference_runs(self):
        for bad in (self.tmp / "runs" / "lineage-9", self.tmp / "reference" / "results", self.tmp / "other"):
            with self.assertRaises(L.ReferenceBoxesRefused):
                L.allow_reference_boxes(bad)
        self.assertIsNone(L._REF_ARM_WORK)
        L.allow_reference_boxes(self.tmp / "reference" / "runs" / "lineage-9")
        self.assertTrue(L._REF_ARM_WORK.endswith("reference/runs/lineage-9"))

    def test_the_key_raises_anywhere_else(self):
        self.assertIsNone(L.reference_tag())
        self.assertIsNone(L.booked_boxes())
        with mock.patch.dict(os.environ, {L.REF_ARM_BOXES: "i-a:3"}):
            with self.assertRaises(L.ReferenceBoxesRefused):
                L.reference_tag()
            with self.assertRaises(L.ReferenceBoxesRefused):
                L.booked_boxes()
            L.allow_reference_boxes(self.tmp / "reference" / "runs" / "lineage-9")
            self.assertEqual(L.booked_boxes(), {"i-a": 3})
            self.assertTrue(L.reference_tag().startswith("refarm:"))

    def test_never_with_a_rehearsal(self):
        with mock.patch.dict(os.environ, {"JH_REHEARSE_BOXES": "i-a:1"}):
            with self.assertRaises(L.ReferenceBoxesRefused):
                L.allow_reference_boxes(self.tmp / "reference" / "runs" / "lineage-9")

    def test_counts_only_its_own_lanes_and_tags_them(self):
        led = L.Ledger(self.tmp / "lanes.json", self.tmp / "l2.json", cap=44)
        for i in range(6):   # another tenant's ledger lanes fill the box
            self.assertIsNotNone(led.reserve("other", f"o{i}", "box-a", False, 6, ["c"]))
        self.assertIsNone(led.reserve("other", "o6", "box-a", False, 6, ["c"]))
        with mock.patch.dict(os.environ, {L.REF_ARM_BOXES: "box-a:2"}):
            L.allow_reference_boxes(self.tmp / "reference" / "runs" / "lineage-9")
            ports = [led.reserve("ref", f"r{i}", "box-a", False, 2, ["c"]) for i in range(3)]
        self.assertIsNotNone(ports[0])
        self.assertIsNotNone(ports[1])
        self.assertIsNone(ports[2])                       # its booking (2) is the cap
        self.assertEqual(len(set(ports[:2]) | {e["port"] for k, e in json.loads((self.tmp / "lanes.json").read_text())["lanes"].items()
                                                if k.startswith("o")}), 8)   # ports never collide with the others'
        ents = json.loads((self.tmp / "lanes.json").read_text())["lanes"]
        self.assertTrue(ents["r0"]["refarm"].startswith("refarm:"))
        self.assertNotIn("rehearsal", ents["r0"])
        self.assertNotIn("refarm", ents["o0"])

    def test_fleet_view_only_the_booked_boxes(self):
        st = {"ts": 1e12, "boxes": [{"id": i, "state": "running", "ready": True, "type": "g7.8xlarge", "campaign": "jh-era2-x",
                                     "capacity": {"lanes_fit": 6, "lanes_ours": 4}} for i in ("i-a", "i-b")]}
        fs = {"boxes": {i: {"state": "running", "ip": "1.2.3.4", "campaign": "jh-era2-x"} for i in ("i-a", "i-b")}}
        with mock.patch.dict(os.environ, {L.REF_ARM_BOXES: "i-a:3"}), \
                mock.patch.object(L.FleetView, "status", return_value=st), mock.patch.object(L.fstate, "load", return_value=fs), \
                mock.patch.object(L.time, "time", return_value=1e12):
            L.allow_reference_boxes(self.tmp / "reference" / "runs" / "lineage-9")
            out = L.FleetView(refresh=False).boxes()
        self.assertEqual([(b["id"], b["lanes_fit"], b["lanes_ours"]) for b in out], [("i-a", 3, 0)])


class ExtraTree(Scope):
    def _ops(self):
        ops = L.BoxOps()
        ops._lab_repo_commit = {"b069f37": "b069f37full"}
        return ops

    def test_uses_the_additional_tree_and_never_prepares(self):
        b = {"id": "i-a", "ip": "1.2.3.4", "name": "a", "region": "us-west-2", "type": "g7.8xlarge"}
        job = {"id": "j", "lab_commit": "b069f37", "cells": [], "src_content": "cX"}
        probe = {"hydrated": True, "ready": {"ready": True, "lab_commit": "0c2757a", "gpu": "NVIDIA RTX PRO 4500 Blackwell"},
                 "labs": {"0c2757a": {"repo_commit": "0c27full"}, "b069f37": {"repo_commit": "b069f37full"}},
                 "srcs": {"cX": {"version": "cX:abc", "lab_commit": "b069f37", "imports": {}}}, "lanes": {}}
        with mock.patch.dict(os.environ, {L.REF_ARM_BOXES: "i-a:3"}):
            L.allow_reference_boxes(self.tmp / "reference" / "runs" / "lineage-9")
            ops = self._ops()
            with mock.patch.object(L.BoxOps, "_prepare_bg") as prep, mock.patch.object(L.BoxOps, "_sync_bg") as sync, \
                    mock.patch.object(L.B, "install_library"), mock.patch.object(L.B, "install_harness"):
                self.assertTrue(ops.ensure_ready(b, job, probe))
                prep.assert_not_called()
                sync.assert_not_called()
                self.assertEqual(ops.gpu("i-a"), "NVIDIA RTX PRO 4500 Blackwell")
                # the bundle imported in the host's lab, not the job's: re-synced IN the job's tree
                p2 = {**probe, "srcs": {"cX": {"version": "cX:abc", "lab_commit": "0c2757a", "imports": {}}}}
                self.assertFalse(ops.ensure_ready(b, job, p2))
                sync.assert_called_once()
                self.assertEqual(sync.call_args.kwargs.get("lab_commit"), "b069f37")
                # no tree, or a tree that is not the devbox's build of the commit: the box sits out, never prepared
                for labs in ({}, {"b069f37": {"repo_commit": "other"}}):
                    self.assertFalse(ops.ensure_ready(b, job, {**probe, "labs": labs}))
                prep.assert_not_called()

    def test_without_the_key_the_host_lab_is_prepared_as_before(self):
        b = {"id": "i-a", "ip": "1.2.3.4", "name": "a", "region": "us-west-2", "type": "g7.8xlarge"}
        job = {"id": "j", "lab_commit": "b069f37", "cells": [], "src_content": "cX"}
        probe = {"hydrated": True, "ready": {"ready": True, "lab_commit": "0c2757a"}, "labs": {}, "srcs": {}, "lanes": {}}
        ops = self._ops()
        with mock.patch.object(L.BoxOps, "_prepare_bg") as prep:
            self.assertFalse(ops.ensure_ready(b, job, probe))
            prep.assert_called_once()


class JobKey(Base):
    def tearDown(self):
        L._REF_ARM_WORK = None
        super().tearDown()

    def test_ordinary_job_same_id_cancel_file_kept(self):
        from tasks import reference as TR   # noqa: PLC0415
        lib, har = TR.staged(self.ref)
        work = RA.work_dir(5)
        spec_job = RA.job_for(5, self.exam, [], lib, har, work)
        with mock.patch.dict(os.environ, {RA.ENV_BOXES: "i-a:3"}):
            j = RA.job_for(5, self.exam, [], lib, har, work)
        self.assertEqual(j["id"], spec_job["id"])              # the state resumes
        self.assertNotIn("speculative", j)
        self.assertEqual(j["cancel_file"], str(work / "STOP"))
        self.assertEqual({k: v for k, v in j.items() if k not in ("cancel_file",)},
                         {k: v for k, v in spec_job.items() if k != "speculative"})
        jr = L.JobRun(dict(j, cells=[], out_dir=str(self.tmp / "o")), fleet=object(), ops=object(),
                      ledger=L.Ledger(self.tmp / "l.json", self.tmp / "l2.json"))
        self.assertFalse(jr._speculative())
        self.assertFalse(jr._cancelled())
        (work).mkdir(parents=True, exist_ok=True)
        (work / "STOP").write_text("")
        self.assertTrue(jr._cancelled())

    def test_run_refuses_the_key_for_a_lineage_runs_dir(self):
        with mock.patch.dict(os.environ, {RA.ENV_BOXES: "i-a:3", "JH_ROOT": str(self.tmp)}):
            with self.assertRaises(L.ReferenceBoxesRefused):
                L.allow_reference_boxes(self.tmp / "runs" / "lineage-5")


if __name__ == "__main__":
    unittest.main()
