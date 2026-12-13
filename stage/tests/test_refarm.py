"""D83 reporting arm (stage/refarm.py): the frozen reference on a lineage's first-time dev cells (F_ref), measurement
only. Same cells, seeds and R as F; compiled as a dev-off arm with the reference's library and harness; D64's lowest
lane priority plus a lane cap; its own events and work dir; F_ref = scripts/lineages.py ft_f; spawned detached after
gen 0's round only for lineage >= 6 with JH_REFERENCE_ARM, never failing the round."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import firsttime as FT
from stage import lanes
from stage import refarm as RA
from stage.tests.test_lanes import FakeFleet, FakeOps, box, spec
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
EXAM5 = REPO / "pack" / "exams" / "lineage-5.json"


def make_ref(root: Path) -> Path:
    from tasks.tests.test_reference import make_ref as mk   # noqa: PLC0415
    return mk(root)


class Base(unittest.TestCase):
    def setUp(self):
        WH.require_withheld(EXAM5, "the lineage-5 exam")
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-refarm-"))
        self.env = mock.patch.dict(os.environ, {"JH_REFERENCE_RESULTS": str(self.tmp / "results"),
                                                "JH_REFERENCE_WORK": str(self.tmp / "work"),
                                                "FLEET_DIR": str(self.tmp / "fleet"), "JH_STAGE_DIR": str(self.tmp / "stage"),
                                                "JH_EXAM": str(EXAM5)})
        self.env.start()
        os.environ.pop(RA.ENV, None)
        self.ref = make_ref(self.tmp)
        from tasks import reference as TR   # noqa: PLC0415
        self.trroot = mock.patch.object(TR, "ROOT", self.tmp)
        self.trroot.start()
        self.exam = json.loads(EXAM5.read_text())

    def tearDown(self):
        self.trroot.stop()
        self.env.stop()
        from tasks.tests.test_reference import unlock   # noqa: PLC0415
        unlock(self.tmp)
        shutil.rmtree(self.tmp, ignore_errors=True)


class Cells(Base):
    def test_the_same_cells_seeds_and_r_as_f(self):
        cl = RA.cells(self.exam)
        self.assertEqual(cl, [{k: c[k] for k in ("scenario", "rep", "seed")} for c in FT.dev_off_cells(self.exam)])
        self.assertEqual(len(cl), 4 * 2 * 2 * 8)   # lineage 5: 4 dev tasks x 2 conditions x 2 profiles x R 8
        self.assertEqual({c["rep"] for c in cl}, set(range(8)))

    def test_no_drawn_block_refused(self):
        with self.assertRaises(ValueError):
            RA.cells({k: v for k, v in self.exam.items() if k != "first_time"})

    def test_compiled_as_a_dev_off_arm_with_the_reference(self):
        from tasks import reference as TR   # noqa: PLC0415
        lib, har = TR.staged(self.ref)
        specs = RA.compile_specs(self.exam, RA.cells(self.exam)[:8], lib, har)
        self.assertEqual(len(specs), 8)
        for s in specs:
            self.assertEqual(s["crystal"]["l2"], "off")
            self.assertFalse(s["floor"]["realtime"]["on"])
            self.assertEqual(s["crystal"]["library"], f"jhlib_{TR.files_sha_full(lib)[:8]}.library.r1")
            self.assertEqual((s["jh"]["candidate"], s["jh"]["phase"], s["jh"]["split"]), ("reference", "dev-off", "dev"))
            self.assertEqual(s["params"]["kit"].get("dressing"), "kit4-ea4ba871")   # the exam's hooks, as run_cells
            self.assertTrue(s["params"]["kit"].get("restore_branch"))
            self.assertIn("floor.liberrors:make_hook", s["hooks"])


class Job(Base):
    def test_lowest_priority_own_events_never_promoted(self):
        from tasks import reference as TR   # noqa: PLC0415
        lib, har = TR.staged(self.ref)
        work = RA.work_dir(5)
        j = RA.job_for(5, self.exam, [], lib, har, work)
        self.assertEqual(j["arm"], RA.ARM)
        self.assertEqual(j["speculative"], {"promote_file": None, "cancel_file": str(work / "STOP")})
        self.assertEqual(Path(j["events_path"]), work / "events.jsonl")
        self.assertNotIn("/runs/lineage-", j["events_path"].replace(str(self.tmp), ""))
        self.assertEqual((j["l2_on"], j["phase"], j["candidate"], j["lab_commit"]), (False, "dev-off", "reference", "cce64b7"))
        self.assertNotIn("routing", j)

    def test_the_lane_cap_and_one_cell_per_lane(self):
        t = [1_800_000_000.0]
        ops = FakeOps(lambda: t[0])
        cells = [spec("nominal", 960000 + i) for i in range(10)]
        job = {"id": "ref-lineage-6-x", "run_dir": str(self.tmp), "phase": "dev-off", "l2_on": False, "cells": cells,
               "out_dir": str(self.tmp / "out"), "events_path": str(self.tmp / "ev.jsonl"), "candidate": "reference",
               "split": "dev", "max_attempts": 2, "lab_commit": "cce64b7",
               "speculative": {"promote_file": None, "cancel_file": str(self.tmp / "STOP")}}
        jr = RA.capped_job_class(lanes.JobRun, 3)(job, fleet=FakeFleet([box(1, 6), box(2, 6)]), ops=ops,
                                                   sleep=lambda s: None, now=lambda: t[0])
        jr.resume()
        jr.dispatch({"i-1": box(1, 6), "i-2": box(2, 6)})
        self.assertEqual([len(k) for _, _, k, _ in ops.launched], [1, 1, 1])   # 3 lanes of 12 free, one cell each
        self.assertTrue(jr._speculative())                                        # never promoted
        with lanes.locked_json(lanes.lanes_waiting_path(), {"jobs": {}}) as w:  # a lineage's arm waits: it holds back
            w["jobs"]["lineage-6-g1-x-day"] = {"ts": t[0], "cells": 3, "backend": "isaac"}
        jr2 = RA.capped_job_class(lanes.JobRun, 3)({**job, "id": "ref-lineage-6-y"}, fleet=FakeFleet([box(3, 6)]), ops=ops,
                                                    sleep=lambda s: None, now=lambda: t[0])
        jr2.resume()
        jr2.dispatch({"i-3": box(3, 6)})
        self.assertEqual(len(ops.launched), 3)


class FRef(Base):
    def test_f_ref_is_ft_f(self):
        from scripts import lineages as LS   # noqa: PLC0415
        rows = [{"scenario": f"T9{i % 3}0/nominal/reg", "rep": i, "seed": i, "valid": i % 5 != 0, "success": i % 2 == 0}
                for i in range(30)] + [{"scenario": "T999/v:x/hard", "rep": 0, "seed": 1, "valid": False, "success": True}]
        runs = RA.runscores(rows)
        self.assertAlmostEqual(RA.f_of(runs), LS.ft_f(runs))
        ps = RA.per_scenario(runs)
        self.assertIsNone(ps["T999/v:x/hard"]["mean"])   # an all-invalid scenario does not enter F
        self.assertEqual(set(RA.per_task(ps)), {"T900", "T910", "T920"})

    def test_run_writes_results_only_under_reference(self):
        res = RA.run(5, str(EXAM5), str(self.ref), 8, fake=True)
        p = RA.results_path(5)
        self.assertTrue(p.is_file())
        doc = json.loads(p.read_text())
        self.assertEqual(doc, json.loads(json.dumps(res)))
        for k in ("lineage", "f_ref", "cells", "valid", "per_scenario", "library_sha", "harness_sha", "lab_commit", "at"):
            self.assertIn(k, doc)
        self.assertEqual((doc["cells"], doc["R"], doc["tasks"]), (128, 8, ["T458", "T459", "T006", "T026"]))
        self.assertTrue(doc["fake"])
        ev = [json.loads(x)["event"] for x in (RA.work_dir(5) / "events.jsonl").read_text().splitlines()]
        self.assertEqual(ev, ["reference-arm-started", "reference-arm-finished"])

    def test_stop_writes_nothing(self):
        def runner(job, cap):
            Path(job["speculative"]["cancel_file"]).write_text("stop\n")
            return []
        from tasks import reference as TR   # noqa: PLC0415
        real = TR.verify
        with mock.patch.object(TR, "verify", lambda ref, pinned=True: real(ref, pinned=False)):
            self.assertIsNone(RA.run(5, str(EXAM5), str(self.ref), 8, runner=runner))
        self.assertFalse(RA.results_path(5).exists())

    def test_the_real_reference_is_pinned(self):
        with self.assertRaises(RuntimeError):   # a stand-in is not the D83 reference: only --fake runs on it
            RA.run(5, str(EXAM5), str(self.ref), 8, runner=lambda job, cap: [])


class Spawn(Base):
    class P:
        def __init__(self, argv, **kw):
            self.argv, self.kw, self.pid = argv, kw, os.getpid()   # a live pid, but not a refarm's cmdline
            Spawn.calls.append(self)

    calls: list = []

    def setUp(self):
        super().setUp()
        Spawn.calls = []

    def test_maybe_spawn_only_lineage_6_gen_0_with_the_env(self):
        run6, run5 = self.tmp / "runs" / "lineage-6", self.tmp / "runs" / "lineage-5"
        self.assertIsNone(RA.maybe_spawn(run6, "0", popen=Spawn.P))          # no env: lineages 1-5 unchanged
        os.environ[RA.ENV] = str(self.ref)
        self.assertIsNone(RA.maybe_spawn(run5, "0", popen=Spawn.P))          # lineage 5: never in-lineage
        self.assertIsNone(RA.maybe_spawn(run6, "1", popen=Spawn.P))          # gen 1+: no
        self.assertIsNone(RA.maybe_spawn(run6, "0", fake=True, popen=Spawn.P))
        self.assertEqual(Spawn.calls, [])
        pid = RA.maybe_spawn(run6, "0", popen=Spawn.P)
        self.assertEqual(pid, os.getpid())
        p = Spawn.calls[0]
        self.assertEqual(p.argv[:2], ["timeout", str(48 * 3600)])
        self.assertIn("--lineage", p.argv)
        self.assertEqual(p.argv[p.argv.index("--lineage") + 1], "6")
        self.assertEqual(p.argv[p.argv.index("--max-lanes") + 1], str(RA.LANES_IN_LINEAGE))
        self.assertTrue(p.kw["start_new_session"])
        self.assertNotIn("JH_GEN", p.kw["env"])
        self.assertNotEqual(p.kw["stdout"], None)

    def test_lineage_10_runs_in_its_own_unit_and_is_readopted_after_a_restart(self):
        """brief era2-freeze-l10 A2: the arm lives in its own user unit (a pack restart cannot kill it); a round after
        gen 0 leaves a live unit alone and starts a dead arm without a result again, at most RESPAWN_MAX times."""
        os.environ[RA.ENV] = str(self.ref)
        run10, run9 = self.tmp / "runs" / "lineage-10", self.tmp / "runs" / "lineage-9"
        argv = RA._unit_argv(10, ["timeout", "9", "python3"], {"JH_EXAM": "/x.json", "BAD": "a\nb"}, Path("/l.log"))
        self.assertEqual(argv[:4], ["systemd-run", "--user", "--unit=jh-refarm-lineage-10", "--collect"])
        self.assertIn("--setenv=JH_EXAM=/x.json", argv)
        self.assertFalse(any(x.startswith("--setenv=BAD") for x in argv))
        self.assertEqual(argv[argv.index("--") + 1:], ["timeout", "9", "python3"])
        with mock.patch.object(RA, "_unit_active", lambda unit: False):
            self.assertIsNone(RA.maybe_spawn(run10, "1", popen=Spawn.P))      # never spawned: gen 1 does not start it
            self.assertIsNone(RA.maybe_spawn(run9, "1", popen=Spawn.P))       # lineage 9: unchanged
            RA.maybe_spawn(run10, "0", popen=Spawn.P)
            self.assertEqual(len(Spawn.calls), 1)
            with mock.patch.object(RA, "_alive", lambda pid: False):         # the pack restart killed it
                RA.maybe_spawn(run10, "1", popen=Spawn.P)
                RA.maybe_spawn(run10, "2", popen=Spawn.P)
                self.assertEqual(len(Spawn.calls), RA.RESPAWN_MAX)
                self.assertIsNone(RA.maybe_spawn(run10, "3", popen=Spawn.P))  # capped
        with mock.patch.object(RA, "_unit_active", lambda unit: True), mock.patch.object(RA, "_alive", lambda pid: False):
            (RA.work_dir(10) / "events.jsonl").write_text("")
            self.assertIsNone(RA.maybe_spawn(run10, "1", popen=Spawn.P))      # its unit is alive: re-adopted
        self.assertEqual(len(Spawn.calls), RA.RESPAWN_MAX)

    def test_lineage_10_takes_its_booked_lanes_from_the_operator_file(self):
        """Addendum 2: driver/refarm-boxes-lineage-<n>.json present at spawn -> JH_REFERENCE_ARM_BOXES=@file in the
        arm's environment (lineage 10+ only); absent -> the environment as before."""
        os.environ[RA.ENV] = str(self.ref)
        os.environ.pop(RA.ENV_BOXES, None)
        with mock.patch.object(RA, "ROOT", self.tmp), mock.patch.object(RA, "_unit_active", lambda unit: False):
            RA.maybe_spawn(self.tmp / "runs" / "lineage-10", "0", popen=Spawn.P)
            self.assertNotIn(RA.ENV_BOXES, Spawn.calls[-1].kw["env"])
            (self.tmp / "driver").mkdir(exist_ok=True)
            for n in (9, 11):
                (self.tmp / "driver" / f"refarm-boxes-lineage-{n}.json").write_text('{"i-a": 3}')
            RA.maybe_spawn(self.tmp / "runs" / "lineage-9", "0", popen=Spawn.P)
            self.assertNotIn(RA.ENV_BOXES, Spawn.calls[-1].kw["env"])              # lineage 9: unchanged
            RA.maybe_spawn(self.tmp / "runs" / "lineage-11", "0", popen=Spawn.P)
            self.assertEqual(Spawn.calls[-1].kw["env"][RA.ENV_BOXES],
                             f"@{self.tmp / 'driver' / 'refarm-boxes-lineage-11.json'}")

    def test_spawn_is_idempotent(self):
        os.environ[RA.ENV] = str(self.ref)
        run6 = self.tmp / "runs" / "lineage-6"
        RA.maybe_spawn(run6, "0", popen=Spawn.P)
        with mock.patch.object(RA, "_alive", lambda pid: True):     # a live run holds the pid file
            self.assertIsNone(RA.maybe_spawn(run6, "0", popen=Spawn.P))
        self.assertEqual(len(Spawn.calls), 1)
        RA.results_path(6).parent.mkdir(parents=True, exist_ok=True)
        RA.results_path(6).write_text("{}")                          # a result: never again
        self.assertIsNone(RA.maybe_spawn(run6, "0", popen=Spawn.P))
        self.assertEqual(len(Spawn.calls), 1)

    def test_never_raises(self):
        os.environ[RA.ENV] = str(self.ref)

        def boom(*a, **k):
            raise OSError("no fork")
        self.assertIsNone(RA.maybe_spawn(self.tmp / "runs" / "lineage-7", "0", popen=boom))

    def test_round_main_calls_it_after_the_round(self):
        from stage import round as R   # noqa: PLC0415
        seen = []
        with mock.patch.object(R, "do_round", lambda run, cid, cdir, fake: {"done": True}), \
                mock.patch.object(RA, "maybe_spawn", lambda run, gen, fake=False: seen.append((run.name, gen, fake))), \
                mock.patch.dict(os.environ, {"JH_GEN": "0"}):
            R.main(["round", "--run", str(self.tmp / "runs" / "lineage-6"), "--cand-id", "g0", "--cand-dir", str(self.tmp)])
        self.assertEqual(seen, [("lineage-6", "0", False)])
        with mock.patch.object(R, "do_round", lambda run, cid, cdir, fake: {"done": True}), \
                mock.patch.object(RA, "maybe_spawn", mock.Mock(side_effect=RuntimeError("x"))), \
                mock.patch.dict(os.environ, {"JH_GEN": "0"}):
            self.assertEqual(R.main(["round", "--run", str(self.tmp / "runs" / "lineage-6"), "--cand-id", "g0",
                                     "--cand-dir", str(self.tmp)]), 0)


class LineageSh(unittest.TestCase):
    def test_the_env_only_for_lineage_6_on(self):
        sh = (REPO / "scripts" / "lineage.sh").read_text()
        i = sh.index("--setenv=JH_REFERENCE_ARM=")
        block = sh[sh.rindex("if [", 0, i):i]
        self.assertIn('if [ "$N" -ge 6 ]; then', block)
        self.assertIn("/data/jane-hegemon/reference/ref-r1rs-2c7c6cb5", sh[i:i + 200])
        self.assertEqual(RA.FROM_LINEAGE, 6)


if __name__ == "__main__":
    unittest.main()
