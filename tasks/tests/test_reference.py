"""D83: tasks.reference (the frozen reference's admission check) with the fake backend, its record rule, and the
repo-level rule: a `pool: ready` task authored for lineage >= 6 carries a passing reference record."""
import json
import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tasks import reference as R
from tasks import validate as V
from tasks import tid as TIDS  # noqa: E402
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
SRC_TASK = "T459"   # a real level-4 package (kit + ftexam compile it offline)


def make_ref(root: Path) -> Path:
    """A tiny stand-in reference dir with a manifest (the real one is 52 MB)."""
    ref = root / "reference" / R.REF_ID
    (ref / "library" / "library").mkdir(parents=True)
    (ref / "library" / "library" / "__init__.py").write_text("")
    (ref / "library" / "library" / "r1.py").write_text("def make(cfg):\n    return None\n")
    (ref / "library" / "models").mkdir()
    (ref / "library" / "models" / "m.json").write_text("{}")
    (ref / "harness" / "skills" / "realtime").mkdir(parents=True)
    (ref / "harness" / "settings.json").write_text('{"escalation": {}}')
    (ref / "harness" / "skills" / "realtime" / "SKILL.md").write_text("realtime\n")
    files = {p.relative_to(ref).as_posix(): {"sha256": R._sha256(p), "bytes": p.stat().st_size}
             for p in sorted(ref.rglob("*")) if p.is_file()}
    (ref / "manifest.json").write_text(json.dumps({
        "id": R.REF_ID, "library_sha": R.files_sha_full(ref / "library")[:16],
        "harness_sha": R.files_sha_full(ref / "harness")[:16], "files": files}))
    for p in sorted(ref.rglob("*"), reverse=True):
        p.chmod(p.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    ref.chmod(ref.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    return ref


def unlock(d: Path) -> None:
    for p in [d, *d.rglob("*")]:
        with_w = p.stat().st_mode | stat.S_IWUSR
        p.chmod(with_w)


def good_record(**kw):
    rec = {"library_sha": R.LIBRARY_SHA, "harness_sha": R.HARNESS_SHA, "cells": 16, "success": 6, "mean": 0.375,
           "bar": 0.60, "pass": True}
    rec.update(kw)
    return rec


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ref-test-"))
        self.ref = make_ref(self.tmp)
        (self.tmp / "repo" / "tasks").mkdir(parents=True)
        shutil.copytree(REPO / "tasks" / SRC_TASK, self.tmp / "repo" / "tasks" / SRC_TASK)
        # a stand-in champion library: V.CHAMP_LIB (/data/jane-hegemon/libs/base-r1) only exists on the lab hosts,
        # not in CI; check 2's specs only take its module name (crystal.library, which the tests let differ)
        champ_lib = self.tmp / "libs" / "base-r1"
        (champ_lib / "library").mkdir(parents=True)
        (champ_lib / "library" / "__init__.py").write_text("")
        (champ_lib / "library" / "r1.py").write_text("def make(cfg):\n    return None\n")
        self.patches = [mock.patch.object(V, "CHAMP_LIB", champ_lib),mock.patch.object(R, "REPO", self.tmp / "repo"), mock.patch.object(V, "REPO", self.tmp / "repo"),
                        mock.patch.object(V, "SEALED", self.tmp / "sealed"), mock.patch.object(R, "ROOT", self.tmp),
                        mock.patch.dict(os.environ, {"JH_REFERENCE": str(self.ref)})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        unlock(self.tmp)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def task_json(self) -> Path:
        return self.tmp / "repo" / "tasks" / SRC_TASK / "task.json"

    def set_task(self, **kw):
        t = json.loads(self.task_json().read_text())
        t.update(kw)
        self.task_json().write_text(json.dumps(t, indent=1))
        return t


class TheReference(Base):
    def test_verify_ok_and_tamper(self):
        v = R.verify(self.ref, pinned=False)
        self.assertEqual(v["id"], R.REF_ID)
        self.assertEqual(len(v["manifest_sha256"]), 64)
        with self.assertRaises(RuntimeError):   # the stand-in is not the pinned D83 reference
            R.verify(self.ref, pinned=True)
        unlock(self.ref)
        (self.ref / "harness" / "settings.json").write_text('{"escalation": {"x": 1}}')
        with self.assertRaisesRegex(RuntimeError, "differ from the manifest"):
            R.verify(self.ref, pinned=False)

    def test_extra_file_refused(self):
        unlock(self.ref)
        (self.ref / "library" / "library" / "r2.py").write_text("x = 1\n")
        with self.assertRaisesRegex(RuntimeError, "differ from the manifest"):
            R.verify(self.ref, pinned=False)

    def test_staged_copy_is_identical_and_writable(self):
        lib, har = R.staged(self.ref, self.tmp / "stage")
        self.assertEqual(R.files_sha_full(lib), R.files_sha_full(self.ref / "library"))
        self.assertEqual(R.files_sha_full(har), R.files_sha_full(self.ref / "harness"))
        self.assertTrue(os.access(lib, os.W_OK) and os.access(lib / "library" / "r1.py", os.W_OK))
        self.assertEqual(R.staged(self.ref, self.tmp / "stage"), (lib, har))   # idempotent

    @unittest.skipUnless((R.ROOT / "reference" / R.REF_ID / "manifest.json").is_file(), "no real reference here")
    def test_the_real_reference_verifies(self):
        real = Path("/data/jane-hegemon/reference") / R.REF_ID
        v = R.verify(real, pinned=True)
        self.assertEqual((v["library_sha"], v["harness_sha"]), (R.LIBRARY_SHA, R.HARNESS_SHA))


class WhoNeedsIt(unittest.TestCase):
    def test_authored_for_order(self):
        led = {"tasks": [{"task": "T601", "lineage": 5}, {"task": "T470", "lineage": 6}]}
        self.assertEqual(R.authored_for({"id": "T601", "authored_for": 7}, led), 7)   # task.json first
        self.assertEqual(R.authored_for({"id": "T601"}, led), 5)                      # then the ledger
        self.assertEqual(R.authored_for({"id": "T470"}, led), 6)
        self.assertEqual(R.authored_for({"id": "T612"}, led), 6)                      # then the id
        self.assertEqual(R.authored_for({"id": "T459"}, {}), 4)
        self.assertFalse(R.needs_reference({"id": "T459"}, {"tasks": [{"task": "T459", "lineage": 5}]}))
        self.assertTrue(R.needs_reference({"id": "T470"}, led))

    def test_record_rule(self):
        self.assertEqual(R.record_ok(good_record()), (True, ""))
        self.assertTrue(R.record_ok(good_record(mean=0.6))[0])   # the bar itself admits
        for bad in (None, good_record(mean=0.625), good_record(cells=15), good_record(library_sha="x"),
                    good_record(harness_sha="y"), good_record(fake=True), good_record(bar=0.7), good_record(**{"pass": False}),
                    {"library_sha": R.LIBRARY_SHA}):
            self.assertFalse(R.record_ok(bad)[0], bad)

    def test_admits(self):
        led = {"tasks": [{"task": "T470", "lineage": 6}, {"task": "T714", "lineage": 5}]}
        self.assertEqual(R.admits({"id": "T714", "pool": "ready"}, led), (True, ""))      # batch 5: unchanged
        ok, why = R.admits({"id": "T470", "pool": "ready"}, led)
        self.assertFalse(ok)
        self.assertIn("no validation.reference", why)
        self.assertTrue(R.admits({"id": "T470", "validation": {"reference": good_record()}}, led)[0])
        self.assertFalse(R.admits({"id": "T470", "validation": {"reference": good_record(mean=0.8)}}, led)[0])


NEEDS_ISAAC = WH.skip_if_withheld(f"tasks/{SRC_TASK}/isaac", f"generated Isaac USD of {SRC_TASK} (the check compiles its cells)")


class TheCheck(Base):
    @NEEDS_ISAAC
    def test_fake_check_writes_the_record(self):
        self.set_task(authored_for=6)
        with mock.patch.dict(os.environ, {"JH_REFERENCE_FAKE_RATE": "0.9"}):
            rec = R.check(SRC_TASK, fake=True, lanes=3)
        t = json.loads(self.task_json().read_text())
        self.assertEqual(t["validation"]["reference"], rec)
        self.assertEqual((rec["n"], rec["cells"], rec["bar"], rec["lanes"]), (16, 16, 0.60, 3))
        self.assertEqual(rec["mean"], round(rec["success"] / 16, 4))
        self.assertTrue(rec["fake"])
        self.assertTrue(Path(rec["sealed_run"]).is_relative_to(self.tmp / "sealed" / SRC_TASK / "reference"))
        self.assertEqual(oct(Path(rec["sealed_run"]).stat().st_mode & 0o777), "0o700")
        # a fake record decides nothing: the pool and `passed` stay as they were
        self.assertEqual((t.get("pool"), t["validation"].get("passed")), ("ready", True))
        self.assertFalse(R.admits(t)[0])
        # the specs: validation offsets only, L2 off, the reference's library and harness
        plan = json.loads((Path(rec["sealed_run"]) / "reference" / "plan.json").read_text())["episodes"]
        self.assertEqual(len(plan), 16)
        self.assertEqual({s["seed"] % 20 for s in plan}, {16, 17, 18, 19})
        self.assertEqual({s["crystal"]["l2"] for s in plan}, {"off"})
        self.assertEqual({s["floor"]["realtime"]["on"] for s in plan}, {False})
        self.assertEqual({s["crystal"]["library"] for s in plan},
                         {f"jhlib_{R.files_sha_full(self.ref / 'library')[:8]}.library.r1"})
        self.assertEqual({s["jh"]["candidate"] for s in plan}, {"reference"})

    @NEEDS_ISAAC
    def test_specs_equal_the_champion_checks_but_for_library_and_harness(self):
        td = self.tmp / "repo" / "tasks" / SRC_TASK
        t = json.loads((td / "task.json").read_text())
        lib, har = R.staged(self.ref, self.tmp / "stage")
        mine = R.specs_for(td, t, lib, har)
        # check 2's champion, a stand-in under tmp (the real CHAMP_LIB / CHAMP_HARNESS are host paths, absent in CI)
        champ_lib, champ_har = self.tmp / "champ-lib", self.tmp / "champ-harness"
        shutil.copytree(self.ref / "library", champ_lib)
        shutil.copytree(self.ref / "harness", champ_har)
        unlock(champ_lib)
        unlock(champ_har)
        (champ_lib / "library" / "r1.py").write_text("def make(cfg):\n    return 'champion'\n")
        with mock.patch.object(V, "CHAMP_LIB", champ_lib), mock.patch.object(V, "CHAMP_HARNESS", champ_har):
            champ = V.champion_specs(td, t)
        self.assertEqual(len(mine), len(champ))
        for a, b in zip(mine, champ):
            diff = {k for k in set(a) | set(b) if json.dumps(a.get(k), sort_keys=True) != json.dumps(b.get(k), sort_keys=True)}
            self.assertLessEqual(diff, {"crystal", "floor", "jh"})
            fa = {k: v for k, v in a["floor"].items() if k not in ("shift_id", "realtime")}
            fb = {k: v for k, v in b["floor"].items() if k not in ("shift_id", "realtime")}
            self.assertEqual(fa, fb)
            self.assertEqual({k: v for k, v in a["crystal"].items() if k != "library"},
                             {k: v for k, v in b["crystal"].items() if k != "library"})

    def test_a_real_record_replaces_check_2_for_lineage_6(self):
        t = self.set_task(authored_for=6)
        td = self.tmp / "repo" / "tasks" / SRC_TASK
        rows = [{"seed": c["seed"], "success": i % 4 == 0, "valid": True} for i, c in enumerate(V.cells(t))]
        rec = {**good_record(), **R.score(t, rows)}
        self.assertEqual((rec["cells"], rec["success"], rec["mean"], rec["pass"]), (16, 4, 0.25, True))
        v = V.write_validation(td, {"reference": rec}, self.tmp / "sealed" / "x", sealed=False)
        t2 = json.loads(self.task_json().read_text())
        self.assertTrue(v["passed"])
        self.assertEqual(t2["pool"], "ready")
        self.assertNotEqual(v["sealed_run"], str(self.tmp / "sealed" / "x"))   # the main validation run is kept
        self.assertTrue(R.admits(t2)[0])
        rows = [{"seed": c["seed"], "success": i % 4 != 0, "valid": True} for i, c in enumerate(V.cells(t))]
        rec = {**good_record(), **R.score(t, rows)}   # 12/16 = 0.75 > 0.60: too easy for the reference
        v = V.write_validation(td, {"reference": rec}, self.tmp / "sealed" / "x", sealed=False)
        t3 = json.loads(self.task_json().read_text())
        self.assertFalse(v["passed"])
        self.assertEqual((v["dropped"], t3["pool"]), ("reference failed", "dropped"))
        self.assertTrue(v["champion"]["pass"])   # the champion check no longer decides for this task

    def test_a_batch_5_task_is_unchanged(self):
        t = json.loads(self.task_json().read_text())   # T459: lineage 4/5, check 2 still decides
        td = self.tmp / "repo" / "tasks" / SRC_TASK
        rows = [{"seed": c["seed"], "success": True, "valid": True} for c in V.cells(t)]
        v = V.write_validation(td, {"reference": {**good_record(), **R.score(t, rows)}}, self.tmp / "x", sealed=False)
        self.assertTrue(v["passed"])   # reference 1.0 > 0.60 does not matter here

    def test_too_few_valid_cells_fail(self):
        t = json.loads(self.task_json().read_text())
        rows = [{"seed": c["seed"], "success": False, "valid": i > 0} for i, c in enumerate(V.cells(t))]
        r = R.score(t, rows)
        self.assertEqual((r["cells"], r["n"], r["pass"]), (15, 16, False))

    @NEEDS_ISAAC
    def test_cli_fake_and_show(self):
        self.set_task(authored_for=6)
        self.assertEqual(R.main(["check", SRC_TASK, "--fake", "--lanes", "2"]), 0)
        self.assertEqual(R.main(["show", SRC_TASK]), 0)
        with self.assertRaises(SystemExit):
            R.main(["check", SRC_TASK, "--fake", "--lanes", "9"])
        with self.assertRaises(SystemExit):   # no box, not fake
            R.main(["check", SRC_TASK])

    @NEEDS_ISAAC
    def test_runner_hook(self):
        seen = {}

        def runner(specs, rd, lib, har):
            seen["n"], seen["lib"] = len(specs), lib
            return R.fake_rows(specs, rd / "reference")
        self.set_task(authored_for=6)
        real = R.verify
        with mock.patch.object(R, "verify", lambda ref, pinned=True: real(ref, pinned=False)):
            rec = R.check(SRC_TASK, runner=runner)
        self.assertEqual(seen["n"], 16)
        self.assertNotIn("fake", rec)


class DirectBar(Base):
    """D99 note 5 ruling 1: a direct-known Era-2 task (origin "era2-direct", authored for lineage >= 9) is admitted at
    reference mean <= 0.90; every other task keeps D83's 0.60."""

    def setUp(self):
        super().setUp()
        shutil.copytree(REPO / "tasks" / "T911", self.tmp / "repo" / "tasks" / "T911")

    def t911(self, **kw) -> dict:
        p = self.tmp / "repo" / "tasks" / "T911" / "task.json"
        t = json.loads(p.read_text())
        t.update(kw)
        p.write_text(json.dumps(t, indent=1))
        return t

    def test_bar_for(self):
        self.assertEqual(R.bar_for({"id": "T911", "origin": "era2-direct"}, {}), R.DIRECT_BAR)
        self.assertEqual(R.bar_for({"id": "T911", "origin": "era2-direct", "authored_for": 9}, {}), 0.90)
        self.assertEqual(R.bar_for({"id": "T911"}, {}), 0.60)                                   # no origin
        self.assertEqual(R.bar_for({"id": "T911", "origin": "first-time"}, {}), 0.60)
        self.assertEqual(R.bar_for({"id": "T812", "origin": "era2-direct"}, {}), 0.60)          # lineage <= 8
        self.assertEqual(R.bar_for({"id": "T911", "origin": "era2-direct", "authored_for": 8}, {}), 0.60)
        from stage import families as FAM
        self.assertEqual(R.DIRECT_ORIGIN, FAM.ORIGIN_DIRECT)

    def test_record_rule_at_the_direct_bar(self):
        self.assertTrue(R.record_ok(good_record(mean=0.875, bar=0.9), 0.9)[0])
        self.assertTrue(R.record_ok(good_record(mean=0.9, bar=0.9), 0.9)[0])
        self.assertFalse(R.record_ok(good_record(mean=0.9375, bar=0.9), 0.9)[0])
        self.assertFalse(R.record_ok(good_record(mean=0.875, bar=0.9))[0])        # a 0.90 record on a D83 task
        ok, why = R.record_ok(good_record(mean=0.5, bar=0.6), 0.9)                # a D83 record on a direct task
        self.assertFalse(ok)
        self.assertIn("rejudge", why)

    def test_the_t911_fixture_with_origin_direct_is_admitted(self):
        """T911's newest real run: 18/24 = 0.75 (over 0.60). With origin era2-direct the check admits it."""
        WH.require_withheld("tasks/T911/isaac", "generated Isaac USD of T911 (the check compiles its cells)")
        t = self.t911(origin="era2-direct")

        def runner(specs, rd, lib, har):   # 18 of 24 cells succeed, as on the real run
            out = rd / "reference"
            for i, s in enumerate(specs):
                tid, cond, prof = s["jh"]["scenario"].split("/")
                d = out / "out" / tid / cond.replace(":", "-") / prof / f"s{s['seed']}"
                d.mkdir(parents=True, exist_ok=True)
                (d / "result.json").write_text(json.dumps({"seed": s["seed"], "success": i % 4 != 0, "valid": True}))
            return out
        real = R.verify
        with mock.patch.object(R, "verify", lambda ref, pinned=True: real(ref, pinned=False)):
            rec = R.check("T911", runner=runner)
        self.assertEqual((rec["cells"], rec["success"], rec["mean"]), (24, 18, 0.75))
        self.assertEqual((rec["bar"], rec["pass"]), (0.90, True))
        self.assertIn("direct-known", rec["bar_rule"])
        t = json.loads((self.tmp / "repo" / "tasks" / "T911" / "task.json").read_text())
        rec2 = {**rec, "library_sha": R.LIBRARY_SHA, "harness_sha": R.HARNESS_SHA}   # the stand-in ref's shas differ
        self.assertTrue(R.admits({**t, "validation": {"reference": rec2}}, R.load_ledger(self.tmp / "repo"))[0])
        # without the origin the same record is refused (D83 unchanged), and so is a 0.60 record at 0.75
        t0 = {k: v for k, v in t.items() if k != "origin"}
        self.assertFalse(R.admits({**t0, "validation": {"reference": rec2}}, {})[0])
        ok, why = R.admits({**t0, "validation": {"reference": {**rec2, "bar": 0.6, "pass": False}}}, {})
        self.assertIn("bar 0.9 != 0.6", R.admits({**t0, "validation": {"reference": rec2}}, {})[1])
        self.assertIn("0.750 > 0.6", why)

    def test_validate_decides_passed_at_the_task_bar(self):
        td = self.tmp / "repo" / "tasks" / "T911"
        self.t911(origin="era2-direct", status="era2-step1")
        checks = {n: {"pass": True} for n in ("learnability", "veil_canary", "seed_check", "parity")}
        checks["veil_canary"]["canary"] = {"vs_dressed": True, "outcome": "pass"}
        rec = good_record(cells=24, success=18, mean=0.75, bar=0.9, **{"pass": True})
        v = V.write_validation(td, {**checks, "reference": rec}, self.tmp / "x", sealed=False)
        self.assertTrue(v["passed"])
        self.assertEqual(json.loads((td / "task.json").read_text())["pool"], "ready")
        self.t911(origin=None)   # the same record on a task that is not direct-known: 0.75 > 0.60
        v = V.write_validation(td, {"reference": rec}, self.tmp / "x", sealed=False)
        self.assertFalse(v["passed"])
        self.assertEqual(v["dropped"], "reference failed")

    def test_rejudge_moves_a_d83_record_to_the_direct_bar(self):
        td = self.tmp / "repo" / "tasks" / "T911"
        t0 = json.loads((td / "task.json").read_text())
        old = t0["validation"]["reference"]
        if "rejudged" in old:   # the real T911 record, already rejudged on main: put it back at its D83 bar first
            old = {**{k: v for k, v in old.items() if k != "rejudged"}, "bar": old["rejudged"]["from_bar"], "pass": False}
            t0["validation"]["reference"] = old
            (td / "task.json").write_text(json.dumps(t0, indent=1) + "\n")
        self.assertEqual((old["bar"], old["pass"], old["mean"]), (0.6, False, 0.75))   # the real T911 record
        self.t911(origin="era2-direct")
        rec = R.rejudge("T911")
        self.assertEqual((rec["bar"], rec["pass"], rec["mean"], rec["cells"]), (0.9, True, 0.75, 24))
        self.assertEqual(rec["rejudged"]["from_bar"], 0.6)
        t = json.loads((td / "task.json").read_text())
        self.assertEqual(t["validation"]["reference"], rec)
        self.assertTrue(R.admits(t, {})[0])
        self.assertEqual(R.rejudge("T911")["rejudged"], rec["rejudged"])   # already at its bar: unchanged


class RepoPool(unittest.TestCase):
    """D83 on the repo: every `pool: ready` task authored for lineage >= 6 carries a passing reference record."""

    def test_ready_tasks_authored_for_6_carry_a_passing_record(self):
        led = R.load_ledger(REPO)
        bad = {}
        for tj in (d / "task.json" for d in TIDS.task_dirs(REPO / "tasks")):
            t = json.loads(tj.read_text())
            if t.get("pool") == "ready":
                ok, why = R.admits(t, led)
                if not ok:
                    bad[t["id"]] = why
        self.assertEqual(bad, {}, "D83: a ready task authored for lineage >= 6 needs `python3 -m tasks.reference check`")


if __name__ == "__main__":
    unittest.main()
