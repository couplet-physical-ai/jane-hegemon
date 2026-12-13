"""Lineage-4 GPU training jobs from the night (exam `night.gpu_train`, D53): the key's schema, the train-only manifest
and its leak tests, the budget (fail closed), the box sandbox's binds, checkpoints by sha256, a whole fake night with
the key (a fake agent through the real `train` client, a local stand-in for the GPU box), and the byte-identity of
lineage 2 and 3 nights without the key. No network, no GPU, no sudo."""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock
from pathlib import Path

from night import gpu as GT
from night import trainset as TS
from night.run import LocalIsolation, night_rule, readme, run_night
from night.tests import l2_golden as G2
from night.tests import l3_golden as G3
from veil.core import lint
from veil.logs import OUTSIDE, VeilWriter, WorkOrderMap, build_shiftlogs
from veil.tests.fixtures import JPEG, make_library, make_shift
from ci import withheld as WH

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
EXAMS = {n: WH.exam(n) for n in (2, 3, 4)}
L4_KEY = WH.derive(lambda e: e["night"].pop("gpu_train", None), EXAMS[4])   # lineage 4 pre-registers the key (D53); EXAMS[4] = without it
if not isinstance(EXAMS[4], WH.Withheld):
    EXAMS[4]["night"].pop("vlm_refresh", None)          # D67 needs gpu_train, so the "without it" baseline drops it too
    EXAMS[4]["night"].pop("frames_extra", None)         # D68 rides on the GPU job's stations area too
    EXAMS[4]["night"].pop("library", None)   # D56: lineage 4 runs Rust nights (night.library, Nov 19); these tests use Python fixtures: the "without" baseline drops it
KEY = {"max_usd_per_night": 2.5, "max_min": 60, "max_job_min": 30, "box_class": "gpu", "min_gpu_gb": 8,
       "max_library_mb": 200}


def exam4(**key) -> dict:
    e = copy.deepcopy(EXAMS[4])
    e["night"] = {**e["night"], "gpu_train": {**KEY, **key}}
    return e


def train_seed(exam: dict, scen: str, off: int) -> int:
    from stage import round as R
    return R.cell_seed("train", scen, off, {**exam, "seed_scheme": {k: v for k, v in exam["seed_scheme"].items()
                                                                       if k != "owned"}})


def make_train_day(root: Path, exam: dict, scens=("P4a/nominal/reg", "P4a/nominal/hard"), offs=(0, 1)) -> list[Path]:
    return [make_shift(root, s, train_seed(exam, s, o), rep=o, success=(i % 2 == 0))
            for i, (s, o) in enumerate((s, o) for s in scens for o in offs)]


def build_ws(tmp: Path, exam: dict, shifts_root: Path | None = None) -> tuple[Path, dict, dict]:
    day = shifts_root or (tmp / "day")
    if shifts_root is None:
        make_train_day(day, exam)
    work = tmp / "work"
    w = VeilWriter(work)
    wos = WorkOrderMap(tmp / "veil" / "wo.json")
    sh = build_shiftlogs([day], w, wos)
    return work, sh, TS.snapshot(work / "shiftlogs", sh["orders"], exam)


def bundle_of(tmp: Path, work: Path, job="head", code="print('hi')\n") -> Path:
    b = tmp / "bundle"
    if b.exists():
        shutil.rmtree(b)
    shutil.copytree(work / "shiftlogs", b / "work" / "shiftlogs")
    make_library(b / "work" / "lib")
    (b / "work" / "jobs" / job).mkdir(parents=True)
    (b / "work" / "jobs" / job / "train.py").write_text(code)
    return b


# ------------------------------------------------------------------------------------------------ the key
class Key(unittest.TestCase):
    def test_schema(self):
        self.assertEqual(TS.check_key({"max_usd_per_night": 3, "max_min": 45}),
                         {"max_usd_per_night": 3, "max_min": 45, "max_job_min": 30, "box_class": "gpu", "min_gpu_gb": 8,
                          "max_library_mb": 200})
        self.assertEqual(TS.check_key({"max_usd_per_night": 1, "max_min": 10})["max_job_min"], 10)  # never above max_min
        for bad in ({}, {"max_min": 5}, {"max_usd_per_night": 1}, {"max_usd_per_night": -1, "max_min": 5},
                    {"max_usd_per_night": 1, "max_min": 5, "box_class": "cpu"},
                    {"max_usd_per_night": 1, "max_min": 5, "max_library_mb": 5000},
                    {"max_usd_per_night": 1, "max_min": 5, "surprise": 1}, {"max_usd_per_night": True, "max_min": 5}, []):
            with self.assertRaises(ValueError, msg=bad):
                TS.check_key(bad)

    def test_night_rule_gates_it(self):
        for n in (3, 4):
            r = night_rule(EXAMS[n]["night"])
            self.assertNotIn("gpu_train", r)
        r = night_rule(exam4()["night"])
        self.assertEqual(r["gpu_train"], TS.check_key(KEY))
        self.assertEqual({k: v for k, v in r.items() if k != "gpu_train"}, night_rule(EXAMS[4]["night"]))
        with self.assertRaises(ValueError):
            night_rule({**EXAMS[4]["night"], "gpu_train": {"max_min": 5}})

    def test_lineage_2_and_3_exams_have_no_key_and_lineage_4_pre_registers_it(self):
        for n in (2, 3):
            self.assertNotIn("gpu_train", EXAMS[n].get("night") or {})
        self.assertEqual(L4_KEY, KEY)
        self.assertEqual(TS.check_key(L4_KEY), TS.check_key(KEY))


# ------------------------------------------------------------------------------------------------ leak tests
class Leak(unittest.TestCase):
    """The leak test: every dev / guard / held-out / first-time cell, frame or log planted in a training input fails."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-leak-"))
        self.exam = exam4()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_every_train_cell_passes_and_every_other_split_fails(self):
        from stage import round as R
        for n in (3, 4):
            e = EXAMS[n]
            scen = [f"{e['task']}/{c}/{p}" for c in e["conditions"] for p in e["profiles"]]
            for s in scen:
                for rep in range(int(e["seeds"]["train_reps"])):
                    self.assertIsNone(TS.cell_problem({"scenario": s, "seed": R.cell_seed("train", s, rep, e)}, e))
                for off in (16, 19):   # D41 validation offsets of the train block: still train
                    self.assertIsNone(TS.cell_problem({"scenario": s, "seed": train_seed(e, s, off)}, e))
                for split in ("dev", "guard"):
                    lo = e["seeds"][f"{split}_base"]
                    sd = lo - lo % 20 + 20 * (e["conditions"].index(s.split("/")[1]) * 2 + e["profiles"].index(s.split("/")[2]))
                    for o in range(20):
                        self.assertIsNotNone(TS.cell_problem({"scenario": s, "seed": sd + o}, e), (s, split, o))
                for sd in (970000, 975123, 979999, 962000, 940050, 930500, 955000, 900001):   # Vault, parity, forbidden
                    self.assertIsNotNone(TS.cell_problem({"scenario": s, "seed": sd}, e), sd)
        # first-time tasks: refused even at a train-range seed; held-out tokens refused
        e3 = EXAMS[3]
        from stage import firsttime as FT
        for tid, spec in e3["first_time"]["tasks"].items():
            for s in FT.task_scenarios(tid, spec):
                self.assertIn("first-time", TS.cell_problem({"scenario": s, "seed": FT.seed_of("train", spec, s, 0)}, e3))
        self.assertIsNotNone(TS.cell_problem({"scenario": "FT301-0123abcd", "seed": 940100}, e3))
        # a seed of another scenario's train block, an unknown condition, another task
        self.assertIn("block", TS.cell_problem({"scenario": "P4a/nominal/hard", "seed": 940100}, e3))
        self.assertIsNotNone(TS.cell_problem({"scenario": "P4a/v9:nope/reg", "seed": 940100}, e3))
        self.assertIsNotNone(TS.cell_problem({"scenario": "P9z/nominal/reg", "seed": 940100}, e3))

    def test_graduated_tasks_are_train_in_their_own_blocks(self):
        from stage import firsttime as FT
        e = copy.deepcopy(EXAMS[3])
        spec = e["first_time"]["tasks"].pop("T302")
        e["first_time"]["dev"] = [t for t in e["first_time"].get("dev") or [] if t != "T302"]
        e["graduated"] = {"tasks": {"T302": spec}}
        s = FT.task_scenarios("T302", spec)[0]
        self.assertIsNone(TS.cell_problem({"scenario": s, "seed": FT.seed_of("train", spec, s, 3)}, e))
        self.assertIsNotNone(TS.cell_problem({"scenario": s, "seed": FT.seed_of("dev", spec, s, 3)}, e))
        s2 = FT.task_scenarios("T306", e["first_time"]["tasks"]["T306"])[0]   # still first-time
        self.assertIn("first-time", TS.cell_problem({"scenario": s2, "seed": 940100}, e))

    def test_snapshot_refuses_non_train_orders_and_dirs(self):
        work, sh, snap = build_ws(self.tmp, self.exam)
        self.assertEqual(len(snap["orders"]), 4)
        self.assertTrue(snap["frames"])
        orders = sh["orders"]
        for patch in ({"cell": {"scenario": "P4a/nominal/reg", "seed": 960016}},           # dev
                      {"cell": {"scenario": "P4a/nominal/reg", "seed": 961016}},           # guard
                      {"cell": {"scenario": "P4a/nominal/reg", "seed": 970016}},           # held-out (Vault)
                      {"cell": {"scenario": "T419/nominal/reg", "seed": 940100}},          # first-time (lineage 4's; T302 graduated at the 3->4 boundary)
                      {"cell": {"scenario": "FT302-0123abcd", "seed": 940100}},            # sealed token
                      {"dir": "/data/jane-hegemon/runs/lineage-4/rounds/x/shifts/dev-off/P4a-s940100"},
                      {"dir": "/home/ubuntu/jh/runs/x/heldout/P4a-s940100"},
                      {"dir": "/data/x/g1-guard/P4a"},
                      {"dir": "/home/ubuntu/jh/runs/x/final-heldout-1/P4a"},
                      {"dir": "/home/ubuntu/jh/runs/x/ft_dev/T302"},
                      {"name": "../etc"}):
            bad = [dict(orders[0], **patch)] + orders[1:]
            with self.assertRaises(TS.LeakError, msg=patch):
                TS.snapshot(work / "shiftlogs", bad, self.exam)

    def test_snapshot_refuses_planted_files(self):
        work, sh, _ = build_ws(self.tmp, self.exam)
        wo = sh["orders"][0]["name"]
        (work / "shiftlogs" / "WO-9999").mkdir()
        (work / "shiftlogs" / "WO-9999" / "f.jpg").write_bytes(JPEG)
        with self.assertRaises(TS.LeakError):
            TS.snapshot(work / "shiftlogs", sh["orders"], self.exam)
        shutil.rmtree(work / "shiftlogs" / "WO-9999")
        (work / "shiftlogs" / wo / "result.json").write_text("{}")
        with self.assertRaises(TS.LeakError):
            TS.snapshot(work / "shiftlogs", sh["orders"], self.exam)
        (work / "shiftlogs" / wo / "result.json").unlink()
        with open(work / "shiftlogs" / "calls.jsonl", "a") as f:     # a log row of an order that is not today's
            f.write(json.dumps({"kind": "monitor", "work_order": "WO-0001", "dir": "/work/shiftlogs/WO-0001"}) + "\n")
        with self.assertRaises(TS.LeakError):
            TS.snapshot(work / "shiftlogs", sh["orders"], self.exam)

    def test_dev_shift_dirs_never_reach_a_workspace(self):
        from veil.logs import SplitError
        day = self.tmp / "dev-off"
        make_shift(day, "P4a/nominal/reg", 960016, split="dev")
        with self.assertRaises(SplitError):
            build_ws(self.tmp, self.exam, shifts_root=day)

    def test_manifest_accepts_a_clean_bundle(self):
        work, sh, snap = build_ws(self.tmp, self.exam)
        b = bundle_of(self.tmp, work)
        frame = next((b / "work" / "shiftlogs").rglob("*.jpg"))
        shutil.copyfile(frame, b / "work" / "jobs" / "head" / "crop.jpg")   # a copy of a morning frame: fine
        (b / "work" / "lib" / "models" / "head.pt").write_bytes(b"\x80\x02weights")
        man = TS.build_manifest(b, snap, self.exam, "head")
        self.assertTrue(man["train_only"])
        self.assertEqual(len(man["cells"]), 4)
        self.assertTrue(all(c["split"] == "train" for c in man["cells"]))
        self.assertEqual(man["counts"]["frame-copy"], 1)
        kinds = {e["path"]: e["kind"] for e in man["files"]}
        self.assertEqual(kinds["jobs/head/train.py"], "code")
        self.assertEqual(kinds["lib/models/head.pt"], "lib")
        for e in man["files"]:
            if e["path"].startswith("shiftlogs/WO-"):
                self.assertEqual(e["split"], "train")
                self.assertIsNone(TS.cell_problem(e, self.exam))
        TS.verify(b, man)
        self.assertEqual(len(TS.sha256sums(man).splitlines()), len(man["files"]))

    def test_manifest_refuses_every_planted_leak(self):
        work, sh, snap = build_ws(self.tmp, self.exam)
        wo = sh["orders"][0]["name"]
        dev_frame = JPEG.replace(b"\x12\x34\x56\x78", b"\x9a\xbc\xde\xf0")   # a frame of a dev shift (not this morning's)

        def plant(fn):
            b = bundle_of(self.tmp, work)
            fn(b / "work")
            return b

        cases = {
            "dev frame in shiftlogs": lambda w: (w / "shiftlogs" / wo / "frames" / "99999_x_top.jpg").write_bytes(dev_frame),
            "dev frame in lib": lambda w: (w / "lib" / "models" / "tpl.jpg").write_bytes(dev_frame),
            "dev frame in the job": lambda w: (w / "jobs" / "head" / "x.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 40),
            "changed frame": lambda w: next((w / "shiftlogs").rglob("*.jpg")).write_bytes(dev_frame),
            "changed log": lambda w: (w / "shiftlogs" / "calls.jsonl").write_text(
                (w / "shiftlogs" / "calls.jsonl").read_text() + json.dumps({"work_order": "WO-0001"}) + "\n"),
            "dev log in the job": lambda w: (w / "jobs" / "head" / "calls.jsonl").write_text('{"work_order": "WO-0001"}\n'),
            "raw lane result": lambda w: (w / "jobs" / "head" / "result.json").write_text("{}"),
            "raw lane frames": lambda w: (w / "lib" / "crystal_frames").mkdir(),
            "a link out": lambda w: os.symlink("/etc/hostname", w / "jobs" / "head" / "ln"),
            "a linked dir": lambda w: os.symlink(str(self.tmp), w / "lib" / "lnd"),
            "an extra top dir": lambda w: (w / "reference").mkdir(),
            "a second job": lambda w: (w / "jobs" / "other").mkdir(),
            "a new order folder": lambda w: (w / "shiftlogs" / "WO-0002").mkdir(),
        }
        for what, fn in cases.items():
            b = plant(fn)
            with self.assertRaises(TS.LeakError, msg=what):
                TS.build_manifest(b, snap, self.exam, "head")
        # an extra file next to work/ in the bundle
        b = bundle_of(self.tmp, work)
        (b / "cells.json").write_text("[]")
        with self.assertRaises(TS.LeakError):
            TS.build_manifest(b, snap, self.exam, "head")
        # the snapshot itself naming a dev order (a tampered work-order map)
        bad = copy.deepcopy(snap)
        bad["orders"][wo]["seed"] = 960016
        with self.assertRaises(TS.LeakError):
            TS.build_manifest(bundle_of(self.tmp, work), bad, self.exam, "head")
        # changed after the manifest
        b = bundle_of(self.tmp, work)
        man = TS.build_manifest(b, snap, self.exam, "head")
        (b / "work" / "jobs" / "head" / "train.py").write_text("print('other')\n")
        with self.assertRaises(TS.LeakError):
            TS.verify(b, man)

    def test_cell_reasons_never_reach_jane(self):
        work, sh, snap = build_ws(self.tmp, self.exam)
        bad = copy.deepcopy(snap)
        wo = sh["orders"][0]["name"]
        bad["orders"][wo]["seed"] = 960016
        with self.assertRaises(TS.LeakError) as cm:
            TS.build_manifest(bundle_of(self.tmp, work), bad, self.exam, "head")
        self.assertIsNone(cm.exception.jane)
        b = bundle_of(self.tmp, work)
        (b / "work" / "lib" / "models" / "tpl.jpg").write_bytes(JPEG.replace(b"\x12", b"\x13"))
        with self.assertRaises(TS.LeakError) as cm:
            TS.build_manifest(b, snap, self.exam, "head")
        self.assertIn("lib/models/tpl.jpg", cm.exception.jane)
        self.assertEqual(lint(cm.exception.jane), [])

    def test_sources_never_a_run_dir(self):
        self.assertIsNotNone(TS.source_problem("/data/jane-hegemon/runs/lineage-4/rounds/c/shifts/day"))
        self.assertIsNotNone(TS.source_problem("/data/floor/n-1/train/x/heldout"))
        self.assertIsNone(TS.source_problem("/data/floor/n-1/train/164500-abc/bundle"))


# ------------------------------------------------------------------------------------------------ the budget
class Budget(unittest.TestCase):
    def test_grant_is_fail_closed(self):
        b = GT.Budget.of(TS.check_key(KEY), {})
        now = 1000.0
        s, why = b.grant(1.84, now, None)
        self.assertEqual(s, 1800)                                    # the per-job cap
        self.assertEqual(b.grant(0, now, None)[0], None)             # no price, no job
        self.assertEqual(b.grant(None, now, None)[0], None)
        self.assertLessEqual(b.grant(1.84, now, now + GT.RESERVE_S + 300)[0], 300 - 60)   # ends before the night
        self.assertIsNone(b.grant(1.84, now, now + GT.RESERVE_S + 100)[0])
        self.assertEqual(b.grant(1.84, now, None, want_min=5)[0], 300)
        # worst case: every job uses its whole grant plus the whole reserve; the cap is never passed
        for usd_h in (0.9, 1.84, 4.0, 12.0):
            b = GT.Budget.of(TS.check_key(KEY), {})
            while True:
                s, _ = b.grant(usd_h, now, None)
                if s is None:
                    break
                b.charge(s + GT.RESERVE_S, usd_h)
            self.assertLessEqual(b.spent_usd, KEY["max_usd_per_night"] + 1e-9, usd_h)
            self.assertLessEqual(b.spent_s, 60 * KEY["max_min"] + 1e-6, usd_h)
        b = GT.Budget.of(TS.check_key({"max_usd_per_night": 0.1, "max_min": 60}), {})
        self.assertIsNone(b.grant(1.84, now, None)[0])               # [cost] cannot pay for the reserve

    def test_recipe_knobs(self):
        b = GT.Budget.of(TS.check_key(KEY), {"gpu_train": {"max_jobs": 1, "job_max_min": 10}})
        self.assertEqual(b.grant(1.84, 0, None)[0], 600)
        b.charge(30, 1.84)
        self.assertIsNone(b.grant(1.84, 0, None)[0])
        self.assertEqual(GT.recipe_knobs({"gpu_train": {"max_jobs": 99, "job_max_min": 1}}), {"max_jobs": 8, "job_max_min": 5})
        b = GT.Budget.of(TS.check_key({**KEY, "max_job_min": 20}), {"gpu_train": {"job_max_min": 60}})
        self.assertEqual(b.job_s, 1200)                              # the exam's cap wins


# ------------------------------------------------------------------------------------------------ the box sandbox
class BoxSandbox(unittest.TestCase):
    RT = f"{GT.BOX_ROOT}/rt/abc-jrt-2"
    JD = f"{GT.BOX_ROOT}/jobs/n-1-164500-abcdef"

    def argv(self):
        return GT.sandbox_argv(self.RT, self.JD, "head", 600, ["/dev/nvidia0", "/dev/nvidiactl", "/dev/nvidia-uvm"],
                               GT.job_env())

    def test_only_the_bundle_runtime_and_gpu(self):
        a = self.argv()
        GT.check_sandbox_argv(a, self.JD, self.RT)
        binds = [(a[i], a[i + 1], a[i + 2]) for i in range(len(a)) if a[i] in ("--ro-bind", "--bind", "--dev-bind",
                                                                                  "--ro-bind-try")]
        rw = [b for b in binds if b[0] == "--bind"]
        self.assertEqual(rw, [("--bind", f"{self.JD}/work/jobs/head", "/work/jobs/head")])
        self.assertIn(("--ro-bind", f"{self.JD}/work/shiftlogs", "/work/shiftlogs"), binds)
        for _, src, _ in binds:
            for bad in ("/home/ubuntu/jh/runs", "/home/ubuntu/jane-lanes", "/home/ubuntu/jh/libs", "/home/ubuntu/jh/lab",
                        "/data", "/home/ubuntu/isaaclab3"):
                self.assertFalse(src.startswith(bad), src)
        self.assertIn("--unshare-net", a)
        self.assertEqual(a[:6], ["sudo", "-n", "--", "timeout", "--kill-after=20", "600"])
        self.assertEqual(a[-2:], ["/opt/py/bin/python3", "train.py"])
        for word in ("isaac", "sim", "seed"):
            self.assertFalse(any(word in x.lower() for x in GT.job_env().values()), word)

    def test_refuses_anything_else(self):
        a = self.argv()
        i = a.index("--clearenv")
        for extra in (["--ro-bind", "/home/ubuntu/jh/runs", "/runs"], ["--ro-bind", "/home/ubuntu", "/h"],
                      ["--ro-bind", "/data", "/d"], ["--bind", f"{self.JD}/work/shiftlogs", "/x"],
                      ["--ro-bind", f"{self.RT}/../../../runs", "/r"], ["--share-net"], ["--ro-bind", "/sys", "/sys"],
                      ["--ro-bind", "/sys/fs/cgroup", "/c"], ["--ro-bind", "/proc", "/hp"],
                      ["--dev-bind", "/dev/sda", "/dev/sda"]):
            with self.assertRaises(ValueError, msg=extra):
                GT.check_sandbox_argv(a[:i] + extra + a[i:], self.JD, self.RT)
        with self.assertRaises(ValueError):
            GT.check_sandbox_argv([x for x in a if x != "--unshare-net"], self.JD, self.RT)
        with self.assertRaises(ValueError):
            GT.check_sandbox_argv([x for x in a if x != "--reuid=jtrain"], self.JD, self.RT)
        with self.assertRaises(ValueError):
            GT.check_sandbox_argv(a, "/home/ubuntu/jh/runs/x", self.RT)

    def test_reserve_covers_every_step(self):
        self.assertLessEqual(sum(GT.STEP_S.values()) + 15 * (len(GT.STEP_S) + 1), GT.RESERVE_S)


# ------------------------------------------------------------------------------------------------ checkpoints
class Checkpoints(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-ckpt-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_store_refs_and_verify(self):
        lib = make_library(self.tmp / "lib")
        (lib / "models" / "head_r2.pt").write_bytes(b"\x80\x02w1")
        (lib / "models" / "feat.npz").write_bytes(b"PK\x03\x04zz")
        st = GT.CheckpointStore("lineage-4", "g1-abc", "n0", root=self.tmp / "models")
        recs = GT.ref_checkpoints(lib, st)
        self.assertEqual(sorted(recs), ["models/feat.npz", "models/head_r2.pt"])
        for rel, r in recs.items():
            p = Path(r["path"])
            self.assertEqual(p.parent, self.tmp / "models" / "lineage-4" / "g1-abc" / "n0")
            self.assertEqual(p.name, r["sha256"])
            self.assertEqual(p.read_bytes(), (lib / rel).read_bytes())
            self.assertFalse(os.access(p, os.W_OK) and os.getuid() != 0)
        refs = json.loads((lib / "models" / "checkpoints.json").read_text())["files"]
        self.assertEqual(set(refs), set(recs))
        self.assertNotIn("/data", (lib / "models" / "checkpoints.json").read_text())
        self.assertEqual(lint((lib / "models" / "checkpoints.json").read_text()), [])
        self.assertEqual(GT.check_checkpoints(lib, 200), refs)
        (lib / "models" / "head_r2.pt").write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            GT.check_checkpoints(lib)
        (lib / "models" / "head_r2.pt").write_bytes(b"\x80\x02w1")
        (lib / "models" / "extra.onnx").write_bytes(b"x")
        with self.assertRaises(ValueError):
            GT.check_checkpoints(lib)
        (lib / "models" / "extra.onnx").unlink()
        (lib / "models" / "big.bin").write_bytes(b"\0" * 2_000_000)
        with self.assertRaises(ValueError):
            GT.check_checkpoints(lib, 1)

    def test_rust_sources_are_never_checkpoints(self):
        """Nov 21: a Rust library's rust/ sources never reach a box, so a test fixture there (hand2-parity.bin) is not a
        checkpoint; the same file in a Python library, or outside rust/, still is."""
        lib = make_library(self.tmp / "lib")
        fx = lib / "rust" / "jl-skills" / "tests" / "fixtures"
        fx.mkdir(parents=True)
        (fx / "hand2-parity.bin").write_bytes(b"\0" * 64)
        with self.assertRaises(ValueError):          # a Python library: a checkpoint without the manifest
            GT.check_checkpoints(lib)
        (lib / "library" / "build.json").write_text("{}")
        self.assertEqual(GT.check_checkpoints(lib), {})
        self.assertEqual(GT.ref_checkpoints(lib, None), {})
        (lib / "models").mkdir(exist_ok=True)
        (lib / "models" / "head.bin").write_bytes(b"\0" * 64)
        with self.assertRaises(ValueError):          # outside rust/: still a checkpoint
            GT.check_checkpoints(lib)

    def test_no_checkpoints_no_file(self):
        lib = make_library(self.tmp / "lib")
        self.assertEqual(GT.ref_checkpoints(lib, None), {})
        self.assertFalse((lib / "models" / "checkpoints.json").exists())
        self.assertEqual(GT.check_checkpoints(lib), {})


# ------------------------------------------------------------------------------------------------ a whole night
class LocalBox:
    """Stands in for BoxRunner: the same bundle layout, sha256 check and `out/` contract, run here (CPU)."""

    def __init__(self, usd_h=3.6, free=True):
        self.usd_h, self.free, self.calls = usd_h, free, []

    def acquire(self, min_gpu_gb):
        if not self.free:
            return None
        return GT.Slot(box=types.SimpleNamespace(name="gpu-a", id="i-1"), usd_h=self.usd_h, gpu_free_gb=20.0,
                       devices=["/dev/nvidia0"], name="gpu-a")

    def run(self, slot, bundle, job, jid, sums, run_s, back):
        self.calls.append({"job": job, "jid": jid, "run_s": run_s})
        box = Path(tempfile.mkdtemp(prefix="jh-box-"))
        try:
            shutil.copytree(bundle / "work", box / "work")
            (box / "sums").write_text(sums)
            v = subprocess.run(["sha256sum", "-c", "--quiet", "--strict", "../sums"], cwd=box / "work",
                               capture_output=True, text=True, timeout=60)
            if v.returncode:
                return {"rc": None, "error": "sums", "log": v.stdout + v.stderr}
            jd = box / "work" / "jobs" / job
            r = subprocess.run([sys.executable, "train.py"], cwd=jd, capture_output=True, text=True, timeout=run_s,
                               env={"PATH": os.environ["PATH"], **({"TRY_WRITE": "1"} if os.environ.get("TRY_WRITE") else {})})
            if (jd / "out").is_dir():
                shutil.copytree(jd / "out", back)
            return {"rc": r.returncode, "timed_out": False, "log": r.stdout + r.stderr, "out_bytes": 1,
                    "pulled": (jd / "out").is_dir(), "error": None}
        finally:
            shutil.rmtree(box, ignore_errors=True)


class GpuNight(unittest.TestCase):
    def night(self, mode="train", key=None, runner=None, recipe_extra=None):
        tmp = Path(tempfile.mkdtemp(prefix="jh-gpun-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        exam = exam4(**(key or {}))
        ep = tmp / "exam.json"
        ep.write_text(json.dumps(exam))
        run = tmp / "runs" / "smoke-gpu"
        rd = run / "rounds" / "c3"
        day = rd / "shifts" / "day"
        make_train_day(day, exam)
        (run / "veil").mkdir(parents=True)
        (run / "veil" / "work-orders.json").write_text(json.dumps({"salt": "00" * 16, "orders": {}}))
        lib_in = make_library(tmp / "libs" / "base-r1")
        harness = tmp / "cand"
        for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"):
            (harness / rel).parent.mkdir(parents=True, exist_ok=True)
            (harness / rel).write_text((REPO / "jane" / rel).read_text())

        def fn(cells, library_pkg_dir, baseline_pkg_dir, **kw):
            new = [{**c, "valid": True, "success": True, "strict": True, "usd": 0.07} for c in cells]
            old = [{**c, "valid": True, "success": False, "strict": True, "usd": 0.07} for c in cells]
            return {"new": new, "old": old}

        recipe = {"night_max_min": 30, "max_rehearsals": 2, "max_cells": 84, "ship": {"wins_minus_losses_min": 0},
                  **(recipe_extra or {})}
        env = {"JH_EXAM": str(ep), "FAKE_GPU": mode, "JH_GEN": "1", "JH_EXAM_DIGEST": "abc"}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        self.runner = runner or LocalBox()
        drv = {"floor_root": str(tmp / "floor"), "agent_cmd": [sys.executable, str(HERE / "fake_gpu_agent.py")],
               "day": "2026-11-18", "keep_night_dir": False, "gpu_runner": self.runner,
               "models_root": str(tmp / "models")}
        iso = LocalIsolation(test_cmd=[sys.executable, "-m", "unittest", "discover", "-s", "library", "-p", "{test}",
                                       "-t", "."])
        rule = {k: v for k, v in exam["night"].items() if k != "defer_gate"} | {"rerun_discordant": 0, "ship_floor": 0}
        try:
            res = run_night(rd, lib_in, [day], harness, recipe, fn, library_out=tmp / "libs" / "out",
                            events_path=run / "events.jsonl", candidate="c3", driver=drv, isolation=iso, rule=rule)
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        evs = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
        return res, evs, tmp, rd

    def test_trains_ships_and_stores_the_checkpoint(self):
        res, evs, tmp, rd = self.night("train")
        self.assertTrue(res["shipped"], res["ship_reason"])
        g = res["gpu_train"]
        self.assertEqual(g["jobs_run"], 1)
        job = g["jobs"][0]
        self.assertEqual((job["status"], job["rc"], job["job"]), ("ok", 0, "head"), job)
        self.assertTrue(job["manifest"]["train_only"])
        self.assertEqual(job["manifest"]["cells"], 4)
        self.assertGreater(job["wall_s"], 0)
        self.assertAlmostEqual(g["usd"], round(job["wall_s"] * 3.6 / 3600, 4), places=3)   # metered at the box's $/h
        self.assertEqual(round(res["usd"], 4), round(res["llm_usd"] + res["rehearsal_usd"] + g["usd"], 4))
        self.assertEqual(res["gpu_usd"], g["usd"])
        self.assertLessEqual(self.runner.calls[0]["run_s"], 1800)
        # the checkpoint: back in the workspace, in the store (job + ship), referenced by sha256 from the library
        ws = rd / "night" / "workspace"
        self.assertTrue((ws / "jobs" / "head" / "out" / "head.pt").exists())
        m = json.loads((ws / "jobs" / "head" / "out" / "metrics.json").read_text())
        self.assertEqual(m["rows"] > 0 and m["frames"] > 0, True)
        self.assertIn("trained on", (ws / "jobs" / "head" / "train.log").read_text())
        out = tmp / "libs" / "out"
        refs = json.loads((out / "models" / "checkpoints.json").read_text())["files"]
        sha = TS.sha256_file(out / "models" / "head_r2.pt")
        dd = refs["models/head_r2.pt"].pop("data_diversity")   # D60: the job's training-data diversity, numbers only
        self.assertEqual(dd["by"], "frames")
        self.assertEqual(dd["effective"]["task"], 1.0)
        self.assertEqual(refs, {"models/head_r2.pt": {"sha256": sha, "bytes": (out / "models" / "head_r2.pt").stat().st_size}})
        store = tmp / "models" / "smoke-gpu" / "c3" / "n0"
        self.assertTrue((store / sha).exists())
        self.assertEqual(job["checkpoints"][0]["sha256"], sha)
        self.assertEqual({k: {"sha256": v["sha256"], "bytes": v["bytes"]} for k, v in GT.check_checkpoints(out, 200).items()},
                         refs)
        # what Jane saw and got back: Veil-clean
        for p in ws.rglob("*"):
            if p.is_file() and p.suffix not in (".jpg", ".pt"):
                t = p.read_text(errors="replace").replace("learning.novel.judges", "")
                self.assertEqual(lint(t), [], p)
                self.assertIsNone(OUTSIDE.search(t), p)
        rep = (rd / "night" / "report.md").read_text()
        self.assertIn("finished in", rep)
        self.assertIn("gpu_minutes_left", rep)
        names = [e["event"] for e in evs]
        self.assertIn("gpu-train-started", names)
        self.assertIn("gpu-train-finished", names)
        fin = evs[-1]
        self.assertEqual(fin["event"], "dream-finished")
        self.assertEqual(fin["gpu_jobs"], 1)
        self.assertEqual(fin["gpu_checkpoints"], 1)
        # the manifest and the snapshot are kept with the night (outside the workspace)
        mans = list((rd / "night" / "train").glob("*/manifest.json"))
        self.assertEqual(len(mans), 1)
        self.assertTrue((rd / "night" / "train" / "trainset.json").exists())
        self.assertFalse(any("manifest" in p.name or "trainset" in p.name for p in ws.rglob("*")))

    def test_a_planted_picture_is_refused_and_the_night_goes_on(self):
        res, evs, tmp, rd = self.night("leak")
        g = res["gpu_train"]
        self.assertEqual(g["jobs_run"], 0)
        self.assertEqual(g["jobs"][0]["status"], "refused")
        self.assertIn("lib/models/template.jpg", g["jobs"][0]["why"])
        self.assertEqual(self.runner.calls, [])                          # nothing was sent
        self.assertIn("not run", (rd / "night" / "report.md").read_text())
        self.assertEqual(g["usd"], 0.0)
        self.assertIn("gpu-train-refused", [e["event"] for e in evs])

    def test_no_box_or_no_budget_is_refused(self):
        res, *_ = self.night("train", runner=LocalBox(free=False))
        self.assertEqual(res["gpu_train"]["jobs"][0]["status"], "refused")
        self.assertIn("no GPU machine", res["gpu_train"]["jobs"][0]["why"])
        res, *_ = self.night("train", key={"max_usd_per_night": 0.05})
        self.assertEqual(res["gpu_train"]["jobs"][0]["status"], "refused")
        self.assertIn("used up", res["gpu_train"]["jobs"][0]["why"])
        self.assertEqual(res["gpu_train"]["usd"], 0.0)
        self.assertFalse(res["gpu_train"]["over_cap"])

    def test_library_over_the_cap_does_not_ship(self):
        res, *_ = self.night("big", key={"max_library_mb": 1})
        self.assertFalse(res["shipped"])
        self.assertIn("too large", json.dumps(res["rehearsals"]))   # the rehearsal refuses it first; ship checks again


# ------------------------------------------------------------------------------------------------ byte identity
class Lineage3Unchanged(unittest.TestCase):
    """Nights under lineage 3's rule (and lineage 4's without its gpu_train key) are byte-identical to the code before the
    GPU plumbing (golden captured at 08d4639); lineage 2's goldens are test_rule.Lineage2Unchanged."""

    @classmethod
    def setUpClass(cls):
        cls.golden = json.loads(G3.GOLDEN.read_text())

    def test_lineage3_and_4_nights(self):
        # the night reads the lineage's exam from JH_EXAM (night/run.py exam_file: touch_doc); a shell with an era-2 exam
        # exported (e.g. lineage 9's) would add D99's wrist paragraph to a lineage-3 README: the golden is pre-era-2
        env = {k: v for k, v in os.environ.items() if k != "JH_EXAM"}
        with mock.patch.dict(os.environ, env, clear=True):
            got3, got4 = G3.capture(3), G3.capture(4)
        for n, got in ((3, got3), (4, got4)):
            for name, want in self.golden.items():
                for k in want:
                    self.assertEqual(got[name][k], want[k], f"lineage {n} {name}: {k}")
                self.assertNotIn("gpu_train", got[name]["night_keys"])
                self.assertNotIn("bin/train", got[name]["readme"])
                self.assertNotIn("GPU machine", got[name]["readme"])

    def test_readme_without_key(self):
        r = night_rule(EXAMS[3]["night"])
        recipe = {"ship": {"wins_minus_losses_min": 0}}
        self.assertNotIn("GPU machine", readme(1, 84, recipe, "06:00", 120, r))
        self.assertNotIn("`train`", readme(1, 84, recipe, "06:00", 120, r))
        r4 = night_rule(exam4()["night"])
        self.assertEqual(readme(1, 84, recipe, "06:00", 120, r), readme(1, 84, recipe, "06:00", 120, r4))  # README
        # body is the same; the GPU paragraph is appended by the night only when the key is on
        self.assertIn("GPU machine", GT.readme(r4["gpu_train"], recipe, 1))
        self.assertEqual(lint(GT.readme(r4["gpu_train"], recipe, 1)), [])
        self.assertEqual(lint(GT.CLIENT), [])

    def test_specs_unchanged_by_the_key(self):
        from stage import round as R
        from stage.tests.test_dressing_key import DressingKey
        t = DressingKey("test_lineage2_and_lineage3_specs_byte_identical")
        t.setUp()
        try:
            for e in (EXAMS[3], EXAMS[4]):
                k = copy.deepcopy(e)
                k["night"] = {**k["night"], "gpu_train": KEY}
                self.assertEqual(json.dumps(R.exam_hooks(k, copy.deepcopy(t.specs)), sort_keys=True),
                                 json.dumps(R.exam_hooks(e, copy.deepcopy(t.specs)), sort_keys=True))
        finally:
            t.tearDown()


if __name__ == "__main__":
    unittest.main()
