"""scripts/rehearse.py (D106 whole-generation rehearsal): path refusals, the stage table's exit rule, and its static
stages on lineage 9's real exam and seed (read-only)."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("rehearse", REPO / "scripts" / "rehearse.py")
RH = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RH)
L9 = Path("/data/jane-hegemon/runs/lineage-9")


def args(out, **kw):
    if "exam" not in kw:     # the rehearsal reads lineage 9's exam at construction
        WH.require_withheld("pack/exams/lineage-9.json", "the lineage-9 exam")
    a = dict(exam="pack/exams/lineage-9.json", seed_harness=str(L9 / "seed-harness"), seed_library=str(L9 / "seed-library"),
             out=str(out), repo=str(REPO), lanes_campaign=None, boxes=None, book=0, worker="t", lab_commit=None, cap=16,
             night_min=25, candidates=1, refarm_lanes=1, refarm_cap=8, max_min=10, carry=None, champion_repeat=False,
             allow_start_library=False, stage=None, resume=False, min_lanes=3, wait_lanes=0, no_live_operator_files=True,
             nights=1)
    a.update(kw)
    return argparse.Namespace(**a)


class Refusals(unittest.TestCase):
    def test_out_under_runs_vault_sealed(self):
        for bad in ("/data/jane-hegemon/runs/rehearse-x", "/data/jane-hegemon/vault/x", "/data/jane-hegemon/sealed/x",
                    "/data/jane-hegemon/driver/x"):
            r = RH.Rehearsal(args(bad))
            with self.assertRaises(SystemExit):
                r.preflight()
            self.assertFalse(Path(bad).exists())

    def test_seed_under_vault(self):
        with tempfile.TemporaryDirectory() as td:
            r = RH.Rehearsal(args(Path(td) / "o", seed_library="/data/jane-hegemon/vault/lib"))
            with self.assertRaises(SystemExit):
                r.preflight()


class FarmIdempotent(unittest.TestCase):
    def test_farm_twice_with_the_core_absent(self):
        """farm() runs once per stage; with no hegemon core on the host (CI, a sandboxed HOME) its 'hegemon' link dangles,
        and the second call must keep it, not fail with FileExistsError (the scripts suite's known red until 03:3xZ Nov 29)."""
        with tempfile.TemporaryDirectory() as td:
            old = RH.CORE
            RH.CORE = Path(td) / "absent" / "hegemon" / "core" / "cli.ts"
            try:
                r = RH.Rehearsal(args(Path(td) / "o"))
                f1 = r.farm()
                f2 = r.farm()
                self.assertEqual(f1, f2)
                self.assertTrue((f2 / "hegemon").is_symlink())
                self.assertEqual(os.readlink(f2 / "hegemon"), str(RH.CORE.resolve().parent.parent))
                self.assertEqual((f2 / "jh").resolve(), REPO.resolve())
            finally:
                RH.CORE = old


class TableRule(unittest.TestCase):
    def test_exit_rule(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            r = RH.Rehearsal(args(out))
            r.table = RH.Table(out)
            r.table.put("preflight", "real", "ok", 1, True)
            r.table.put("refarm", "D83", "the exam has no first-time block", 0, None, {"reason": "no first_time"})
            self.assertEqual(r.report(), 0)                    # a skip with its reason is not a failure
            r.table.put("core", "x", "no lanes", 0, None)      # a skip without a reason is
            self.assertEqual(r.report(), 1)
            r.table.put("core", "x", "ran", 3, True)
            r.table.put("gen0-day", "x", "0 cells", 0, False)  # an empty result is a FAIL row
            self.assertEqual(r.report(), 1)
            self.assertIn("| gen0-day |", (out / "TABLE.md").read_text())

    def test_a_requested_stage_without_a_row_fails(self):
        with tempfile.TemporaryDirectory() as td:
            r = RH.Rehearsal(args(Path(td)))
            r.table = RH.Table(Path(td))
            r.table.put("conformance-g0", "real", "ok", 1, True)
            r.requested = ["conformance-g0", "core"]
            self.assertEqual(r.report(), 1)
            self.assertIn("| core | requested | FAIL: DID NOT RUN", (Path(td) / "TABLE.md").read_text())

    def test_night_gate_without_a_night_is_a_fail_row(self):
        with tempfile.TemporaryDirectory() as td:
            r = RH.Rehearsal(args(Path(td)))
            r.table = RH.Table(Path(td))
            r.night_gate()
            self.assertIs(r.table.get("night-gate")["ok"], False)

    def test_substitution_first_line(self):
        with tempfile.TemporaryDirectory() as td:
            r = RH.Rehearsal(args(Path(td), lab_commit="0c2757a"))
            r.table = RH.Table(Path(td))
            r.table.put("preflight", "real", "ok", 1, True)
            r.report()
            first = (Path(td) / "TABLE.md").read_text().splitlines()[0]
            self.assertTrue(first.startswith("lab substituted 0c2757a for b069f37"))


class CoverAndKindSub(unittest.TestCase):
    def test_knobs_reach_the_lanes_and_the_table_says_so(self):
        with tempfile.TemporaryDirectory() as td:
            r = RH.Rehearsal(args(Path(td), cover="condition", kind_sub="6000:4500"))
            r.table = RH.Table(Path(td))
            env = r.lane_env()
            self.assertEqual((env["JH_REHEARSE_COVER"], env["JH_REHEARSE_KIND_SUB"], env["JH_REHEARSE_CAP"]),
                             ("condition", "6000:4500", "16"))
            r.table.put("preflight", "real", "ok", 1, True)
            r.report()
            self.assertIn("kind routing NOT exercised for kind 6000: its cells ran on kind 4500 boxes",
                          (Path(td) / "TABLE.md").read_text().splitlines()[0])
            plain = RH.Rehearsal(args(Path(td)))
            self.assertNotIn("JH_REHEARSE_COVER", plain.lane_env())
            self.assertNotIn("JH_REHEARSE_KIND_SUB", plain.lane_env())


class Gen1NightAndRedoAllow(unittest.TestCase):
    def test_clock_evidence_masks_ids(self):
        with tempfile.TemporaryDirectory() as td:
            nd = Path(td) / "night"
            (nd / "workspace").mkdir(parents=True)
            (nd / "workspace" / "README.md").write_text("# Night\n\nsome text about T943\n\nThe night ends at 08:25 "
                                                        "(America/New_York time, 25 minutes from the start at 08:00).\n")
            (nd / "phi.jsonl").write_text(json.dumps({"text": "rehearsal 070717-48da7c sent (16 orders: T943 WO-1234); "
                                                      "waiting (now 08:07, 18 min left)"}) + "\n")
            ce = RH.clock_evidence(nd)
            self.assertTrue(ce["readme_end"].startswith("The night ends at 08:25"))
            self.assertEqual(ce["clock_lines_seen"], 1)
            self.assertIn("(now 08:07, 18 min left)", ce["status_line"])
            for bad in ("T943", "WO-1234", "070717-48da7c"):
                self.assertNotIn(bad, ce["status_line"])

    def test_the_stop_waits_for_the_tested_candidates_night_not_the_nulls(self):
        """jh-l12-rehearse-written: the null's night ended first (4 min, no rehearsal) and stopped the core while the
        tested candidate's night ran; the stop is keyed to the tested candidate (candidate-queue.json, else not null)."""
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            for c in ("g1-aaaa", "g1-bbbb", "g1-cccc"):
                (run / "rounds" / c / "night").mkdir(parents=True)
            (run / "rounds" / "g1-aaaa" / "null-candidate.json").write_text("{}")
            (run / "rounds" / "g1-aaaa" / "night" / "night.json").write_text("{}")   # the null's night is done
            self.assertEqual(RH.tested_g1_night(run), run / "rounds" / "g1-bbbb" / "night")
            (run / "candidate-queue.json").write_text(json.dumps({"gen": 1, "tested": ["g1-cccc"]}))
            self.assertEqual(RH.tested_g1_night(run), run / "rounds" / "g1-cccc" / "night")
            self.assertFalse((RH.tested_g1_night(run) / "night.json").exists())

    def test_redo_allow_lets_a_named_path_differ(self):
        self.assertEqual(RH.exam_diff({"night": {"tz": "x"}}, {"night": {"tz": "x", "clock_lines": True}}),
                         ["night.clock_lines (added)"])


class BoxLines(unittest.TestCase):
    def test_boxes_per_arm(self):
        with tempfile.TemporaryDirectory() as td:
            r = RH.Rehearsal(args(Path(td)))
            r.run.mkdir(parents=True, exist_ok=True)
            evs = [{"event": "shift-scored", "gen": 0, "candidate": "g0-s", "arm": "dev-off", "box_name": "set-7"},
                   {"event": "shift-scored", "gen": 0, "candidate": "g0-s", "arm": "dev-off", "box_name": "set-7"},
                   {"event": "shift-scored", "gen": 0, "candidate": "g0-s", "arm": "rehearse-9b744da0-old", "box": "i-x"}]
            (r.run / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in evs))
            txt = "\n".join(r.box_lines())
            self.assertIn("| gen 0 | g0-s | dev-off | set-7 x2 |", txt)
            self.assertIn("rehearse (night rehearsal leg old)", txt)


class CoverageLines(unittest.TestCase):
    def test_render(self):
        lines = RH.Rehearsal.render_coverage({"g0-s dev-off": {"full_cells": 136, "capped_cells": 27, "source": "arm rows",
                                                               "covered": {"task": "10/10", "task x condition": "27/27"},
                                                               "missing": {}},
                                              "g0-s guard": {"full_cells": 76, "capped_cells": 16, "source": "arm rows",
                                                             "covered": {"task": "6/7"}, "missing": {"task": ["T1"]}}})
        self.assertIn("| g0-s dev-off | 27 / 136 (arm rows) | task 10/10, task x condition 27/27 | none |", lines)
        self.assertIn("| g0-s guard | 16 / 76 (arm rows) | task 6/7 | task: 1 |", lines)
        self.assertEqual(RH.Rehearsal.render_coverage({}), [])


class CellIsolation(unittest.TestCase):
    """The operator file's lineage-N entry (bwrap, stripped text) reaches a rehearsal's exam at another path."""

    def test_live_entry_mirrored_under_the_rehearsal_exam(self):
        import json
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "repo" / "pack" / "exams").mkdir(parents=True)
            (td / "repo" / "pack" / "exams" / "lineage-12.json").write_text("{}")
            out = td / "out"
            out.mkdir()
            live = td / "cell-isolation.json"
            ent = {"episode_sandbox": "bwrap", "task_package_text": "stripped"}
            live.write_text(json.dumps({str(Path.home() / "src/jane-hegemon/pack/exams/lineage-12.json"): ent}))
            r = RH.Rehearsal(args(out, repo=str(td / "repo"), exam="pack/exams/lineage-12.json"))
            doc = r.cell_isolation(live)
            self.assertEqual(doc[os.path.realpath(td / "repo" / "pack" / "exams" / "lineage-12.json")], ent)
            self.assertEqual(json.loads((out / "cell-isolation.json").read_text()), doc)
            self.assertEqual(r.py_env()["JH_CELL_ISOLATION_FILE"], str(out / "cell-isolation.json"))
            from floor import epsandbox as EP   # the lane path's own reader: bwrap for this exam
            with mock.patch.dict(os.environ, {"JH_CELL_ISOLATION_FILE": str(out / "cell-isolation.json"),
                                              "JH_EPISODE_SANDBOX": ""}):
                self.assertEqual(EP.override(str(td / "repo" / "pack" / "exams" / "lineage-12.json")), "bwrap")

    def test_no_entry_writes_nothing(self):
        import json
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "repo" / "pack" / "exams").mkdir(parents=True)
            (td / "repo" / "pack" / "exams" / "lineage-12.json").write_text("{}")
            (td / "out").mkdir()
            live = td / "cell-isolation.json"
            live.write_text(json.dumps({"/elsewhere/lineage-11.json": {"episode_sandbox": "bwrap"}}))
            r = RH.Rehearsal(args(td / "out", repo=str(td / "repo"), exam="pack/exams/lineage-12.json"))
            self.assertIsNone(r.cell_isolation(live))
            self.assertFalse((td / "out" / "cell-isolation.json").exists())
            self.assertNotIn("JH_CELL_ISOLATION_FILE", r.py_env())


class RedoGen1(unittest.TestCase):
    """--resume --redo-gen1 (jh-l12-rehearse): gen 1 again on a finished gen 0 with the written exam, without gen 0."""

    def setup_out(self, td: Path, exam_edit=None):
        import json
        repo = td / "repo"
        (repo / "pack" / "exams").mkdir(parents=True)
        e0 = {"lab_commit": "cd693aa", "nights": 14, "first_time": {"tasks": {"T1": {}}, "dev": ["T1"]}, "_doc": "a"}
        e1 = json.loads(json.dumps(e0))
        (exam_edit or (lambda e: None))(e1)
        (repo / "pack" / "exams" / "lineage-12.json").write_text(json.dumps(e1))
        out = td / "out"
        run = out / "run"
        for d in ("gens/gen-1/cands", "rounds/g0-jane-harness-seed/arms", "rounds/g1-aaaa", "rounds/g1-aaaa.n1", "evals"):
            (run / d).mkdir(parents=True)
        (run / "evals" / "g0-dev.json").write_text("[]")
        (run / "evals" / "g1-champ.json").write_text("[]")
        (run / "state.json").write_text(json.dumps({"gen": 0, "examDigest": "1111111111111111", "champion": {"id": "g0"}}))
        (out / "exam-gen0.json").write_text(json.dumps(e0))
        r = RH.Rehearsal(args(out, repo=str(repo), exam="pack/exams/lineage-12.json", resume=True))
        r.table = RH.Table(out)
        for s in ("preflight", "conformance-g0", "gen0-day", "core", "gen1-draft", "gen1-day-start", "pack-side",
                  "conformance-g1", "required"):
            r.table.put(s, "x", "y", 1, True)
        return r, run, out

    def test_sets_gen1_aside_repins_and_drops_rows(self):
        import json
        with tempfile.TemporaryDirectory() as td:
            r, run, out = self.setup_out(Path(td), lambda e: e.update(required_candidate={"from_gen": 1},
                                                                       era2_step={"n": 4, "end_after_gen": 1}))
            rec = r.redo_gen1(digest="2222222222222222")
            self.assertFalse((run / "gens" / "gen-1").exists())
            self.assertEqual(sorted(p.name for p in (run / "rounds").iterdir()), ["g0-jane-harness-seed"])
            self.assertEqual(sorted(p.name for p in (run / "evals").iterdir()), ["g0-dev.json"])
            aside = Path(rec["moved_to"])
            self.assertTrue((aside / "gens" / "gen-1" / "cands").is_dir() and (aside / "rounds" / "g1-aaaa.n1").is_dir())
            self.assertEqual(json.loads((aside / "state.json").read_text())["examDigest"], "1111111111111111")
            st = json.loads((run / "state.json").read_text())
            self.assertEqual((st["examDigest"], st["gen"], st["champion"]), ("2222222222222222", 0, {"id": "g0"}))
            self.assertEqual(rec["exam_diff"], ["era2_step (added)", "required_candidate (added)"])
            have = {x["stage"]: x for x in r.table.rows}
            for s in RH.REDO_GEN1_ROWS:                       # re-run under --resume
                self.assertNotIn(s, have)
            for s in ("preflight", "conformance-g0", "gen0-day"):   # gen 0's rows stay
                self.assertIn(s, have)
            self.assertIs(have["redo-gen1"]["ok"], True)
            self.assertTrue(json.loads((out / "redo-gen1.json").read_text())["since"])
            old = {"ts": "2026-11-29T11:00:00.000Z", "event": "arm-started", "candidate": "g1-aaaa", "phase": "day"}
            new = {**old, "ts": "2099-01-01T00:00:00.000Z"}
            self.assertEqual(r.events_since([old, new]), [new])   # the first attempt's gen-1 events no longer count

    def test_a_path_gen0_may_read_fails_the_row_and_is_named(self):
        with tempfile.TemporaryDirectory() as td:
            r, run, _ = self.setup_out(Path(td), lambda e: e.update(nights=12))
            rec = r.redo_gen1(digest="2222222222222222")
            self.assertEqual(rec["gen0_may_read"], ["nights"])
            row = r.table.get("redo-gen1")
            self.assertIs(row["ok"], False)
            self.assertIn("GEN 0 MAY READ: ['nights']", row["result"])

    def test_refused_after_a_gen1_verdict_and_without_gen0(self):
        import json
        with tempfile.TemporaryDirectory() as td:
            r, run, _ = self.setup_out(Path(td))
            (run / "state.json").write_text(json.dumps({"gen": 1, "examDigest": "1111111111111111"}))
            with self.assertRaises(SystemExit):
                r.redo_gen1(digest="2222222222222222")
            self.assertTrue((run / "gens" / "gen-1").is_dir())   # nothing moved
            (run / "state.json").unlink()
            with self.assertRaises(SystemExit):
                r.redo_gen1(digest="2222222222222222")

    def test_exam_diff_paths(self):
        self.assertEqual(RH.exam_diff({"a": {"b": 1, "c": [1]}, "d": 1}, {"a": {"b": 2, "c": [1]}, "e": 1}),
                         ["a.b", "d (removed)", "e (added)"])

    def test_allow_with_why_masks_first_time_ids_and_sets_the_old_queue_aside(self):
        """jh-l12-rehearse-written: --redo-allow PATH=WHY names the limit; first-time ids never printed; an earlier
        gen 1's candidate-queue.json is set aside (its deferred draft was moved with rounds/g1-*)."""
        import json
        def edit(e):
            e["lab_commit"] = "83bd936"
            e["first_time"]["tasks"]["T1"] = {"conditions": ["nominal"]}
            e["graduated"] = {"tasks": {"T978": {}}}
        with tempfile.TemporaryDirectory() as td:
            r, run, out = self.setup_out(Path(td), edit)
            (run / "candidate-queue.json").write_text(json.dumps({"gen": 1, "queue": [{"round": "g1-aaaa"}]}))
            r.a.redo_allow = ["lab_commit=physics bit-identical", "first_time=gen 0 ran at R 2", "graduated"]
            rec = r.redo_gen1(digest="2222222222222222")
            self.assertEqual(rec["exam_diff"], ["first_time.tasks.<first-time task>.conditions (added)", "graduated (added)", "lab_commit"])
            self.assertEqual(rec["gen0_may_read"], [])
            self.assertEqual(rec["limits"], {"lab_commit": "physics bit-identical", "first_time": "gen 0 ran at R 2"})
            row = r.table.get("redo-gen1")
            self.assertIs(row["ok"], True)
            self.assertIn("LIMITS by instruction", row["result"])
            self.assertIn("first_time: gen 0 ran at R 2", row["result"])
            self.assertIn("graduated: gen 0 ran without it", row["result"])
            self.assertNotIn("tasks.T1", json.dumps(rec) + row["result"])
            self.assertFalse((run / "candidate-queue.json").exists())
            self.assertTrue((Path(rec["moved_to"]) / "candidate-queue.json").exists())
            self.assertIn("candidate-queue.json", rec["moved"])


@unittest.skipUnless(L9.joinpath("seed-library").is_dir() and shutil.which("node"), "needs lineage 9's seed and node")
class StaticStagesOnLineage9(unittest.TestCase):
    def test_required_and_usetime(self):
        with tempfile.TemporaryDirectory(dir="/data/jane-hegemon/scratch") as td:
            r = RH.Rehearsal(args(Path(td) / "o"))
            r.preflight()
            r.required()
            row = r.table.get("required")
            self.assertTrue(row["ok"], row)
            self.assertIn("required candidates: none", row["result"])
            self.assertTrue((Path(td) / "o" / "libs" / "rounds").is_dir())          # outs in scratch,
            self.assertTrue((Path(td) / "o" / "libs" / "base-r1").is_symlink() or
                            not Path("/data/jane-hegemon/libs/base-r1").exists())   # inputs read as the lineage reads them


if __name__ == "__main__":
    os.environ.setdefault("OMP_NUM_THREADS", "2")
    unittest.main()
