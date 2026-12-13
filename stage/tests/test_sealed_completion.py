"""R2-AS4-S2 (overseer ruling Dec 7, Fable gate4-fable 44f62817 point 2, option ii): the one blind re-run of each invalid
sealed cell-night of the static-only final, before any row is scored or printed. Switch: pack/freeze-manifest.lineage-14
.json `sealed_completion`.

The fault is made in the per-night LANE rows (stage.round.arm, i.e. what a night's lane job returns, after its own
max_attempts-2 retry), so the whole path runs for real: _do_eval's heldout branch -> the completion -> the D27 merge
(to_runscores_nights) -> do_eval's part tags -> the report line / event -> the rows the core reads.
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import round as R
from stage import sealedcomplete as SCOMP
from stage.tests.test_static_complete import CH, NUMHEAD, SE, static_only_exam
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
NIGHTS = 3   # L14 keeps 14 nights per side; 3 are enough to show "which night" (the rule is per cell-night)
ACCESS: list[str] = []   # the order of every decision-field / score-field read and every re-run launch


class Row(dict):
    """A lane row that logs every read of a field that measures the outcome (score, success, strict, subgoals...)."""
    OUTCOME = ("success", "success_referee", "success_referee_strict", "strict", "score", "subgoals", "dyn", "l1_ms_p95",
               "llm_calls", "usd")

    def __getitem__(self, k):
        if k in self.OUTCOME:
            ACCESS.append(f"read:{k}")
        return super().__getitem__(k)

    def get(self, k, d=None):
        if k in self.OUTCOME:
            ACCESS.append(f"read:{k}")
        return super().get(k, d)


NO_REASON = object()   # v2 tests: an invalid row with no invalid_reason at all


def lane_row(c: dict, valid: bool, why=None) -> Row:
    return Row({"scenario": c["scenario"], "rep": c["rep"], "seed": c["seed"], "valid": valid, "success": True,
                "strict": True, "usd": 0.0, "invalid_reason": None if valid or why is NO_REASON
                else (why or "infra: lane server did not start"),
                "attempts": 2})


class Base(unittest.TestCase):
    def setUp(self):
        ACCESS.clear()
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-scomp-"))
        self.run_dir = self.tmp / "lineage-14"
        (self.run_dir / "evals").mkdir(parents=True)
        # the rehearsal sandbox shape (48 + 16); the production counts are the pack test's and test_static_complete's
        st = {"lineage": "13", "reps": 4, "tokens": [f"H13-{i:08x}" for i in range(12)]}
        ft = {"lineage": "13", "reps": 4, "tokens": [f"F13-{0xa0 + i:08x}" for i in range(4)]}
        (self.tmp / "s.tokens.json").write_text(json.dumps(st))
        (self.tmp / "f.ft-tokens.json").write_text(json.dumps(ft))
        e = static_only_exam(heldout_tokens_file=str(self.tmp / "s.tokens.json"))
        e["first_time"] = {**e["first_time"], "heldout_tokens_file": str(self.tmp / "f.ft-tokens.json"), "heldout_reps": 4}
        self.exam = e
        self.cells = [{"scenario": t, "rep": r, "seed": 900000 + 10 * i + r, "real_scenario": "P4a/nominal/reg"}
                      for i, t in enumerate(st["tokens"] + ft["tokens"]) for r in range(4)]
        self.calls: list[dict] = []
        self.faults: dict[tuple, list[bool]] = {}   # (cand, night, token, rep) -> validity of each launch, in order
        self.heldout_calls = 0
        for cand in ("champ", "seed"):
            rd = self.run_dir / "rounds" / cand
            (rd / "arms").mkdir(parents=True)
            libs = [str(self.tmp / f"lib-{cand}-{k}") for k in range(NIGHTS)]
            (rd / "round.json").write_text(json.dumps({"done": True, "library_out": libs[0], "library_outs": libs}))
        (self.tmp / "scen.json").write_text(json.dumps({"scenarios": st["tokens"] + ft["tokens"], "reps": 4}))
        self.manifest("on")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def manifest(self, value):
        p = self.tmp / "repo" / "pack"
        p.mkdir(parents=True, exist_ok=True)
        m = {"lineage": 14, "rule": "R2-AS4-S2"}
        if value is not None:
            m["sealed_completion"] = value
        (p / "freeze-manifest.lineage-14.json").write_text(json.dumps(m))

    def fake_arm(self, run, cand_id, phase, split, cells, lib, l2_on, cand_dir, fake, cache_name=None, night=None,
                 job_extra=None, **kw):
        """stage.round.arm's contract: the lane rows of `cells` on `lib`, cached under rounds/<cand>/arms/<name>.json."""
        cache = run / "rounds" / cand_id / "arms" / f"{cache_name}.json"
        if cache.exists():
            return [Row(r) for r in json.loads(cache.read_text())]
        k = int(night or 0)
        rerun = str(cache_name).endswith("-complete")
        if rerun:
            ACCESS.append(f"rerun:{cache_name}")
            self.assertFalse((run / "evals" / f"{phase}.json").exists(), "a re-run after the arm's rows were written")
            log = run / "lineage.log"
            self.assertFalse(log.exists() and f" {phase} (heldout" in log.read_text(), "a re-run after the arm's line")
        self.calls.append({"cand": cand_id, "arm": cache_name, "night": k, "lib": str(lib), "job_extra": job_extra,
                           "cells": [(c["scenario"], c["rep"], c["seed"]) for c in cells]})
        rows = []
        for c in cells:
            seq = self.faults.get((cand_id, k, c["scenario"], c["rep"]))
            v = seq.pop(0) if seq else True
            if seq is not None and not seq:
                self.faults.pop((cand_id, k, c["scenario"], c["rep"]))
            valid, why = (False, v[1]) if isinstance(v, tuple) else (v, None)   # (False, reason): an invalid row's code
            rows.append(lane_row(c, valid, why))
        cache.write_text(json.dumps(rows))
        return rows

    def fake_heldout_cells(self, run, tokens, fake):
        self.heldout_calls += 1
        return copy.deepcopy(self.cells)

    def run_final(self, off_completion: bool = False, fake: bool = False):
        """The two final held-out arms in the core's order, through the real _do_eval / do_eval."""
        out = {}
        env = {"JH_HELDOUT_TOKENS": "", "JH_FT_HELDOUT_TOKENS": ""}
        patches = [mock.patch.object(R, "EXAM", self.exam), mock.patch.dict("os.environ", env),
                   mock.patch.object(R, "arm", self.fake_arm), mock.patch.object(R, "heldout_cells", self.fake_heldout_cells),
                   mock.patch.object(SCOMP, "REPO", self.tmp / "repo")]
        if off_completion:   # R2-AS4-S1 alone (the completion patch not installed)
            patches.append(mock.patch.object(R, "sealed_completion", lambda run, c, t, cells, libs, per, *a: per))
        for p in patches:
            p.start()
        try:
            for tag, cand in ((CH, "champ"), (SE, "seed")):
                rows = R.do_eval(self.run_dir, cand, self.tmp, "heldout", tag, self.tmp / "scen.json", fake)
                (self.run_dir / "evals" / f"{tag}.json").write_text(json.dumps(rows))
                out[tag] = rows
        finally:
            for p in reversed(patches):
                p.stop()
        return out

    def seed_line(self) -> str:
        ls = [x for x in (self.run_dir / "lineage.log").read_text().splitlines() if f" {SE} (heldout" in x]
        self.assertEqual(len(ls), 1)
        return ls[0]

    def events(self, kind):
        return [json.loads(x) for x in (self.run_dir / "events.jsonl").read_text().splitlines()
                if json.loads(x).get("event") == kind]

    def reruns(self):
        return [c for c in self.calls if str(c["arm"]).endswith("-complete")]


class Completion(Base):
    def test_retried_then_valid_cell_gives_a_complete_final(self):
        tok = self.cells[0]["scenario"]
        self.faults[("champ", 1, tok, 0)] = [False, True]   # night 1: invalid after the lane's 2 attempts; re-run valid
        rows = self.run_final()
        rr = self.reruns()
        self.assertEqual(len(rr), 1)
        self.assertEqual(rr[0]["night"], 1)
        self.assertEqual(rr[0]["cells"], [(tok, 0, self.cells[0]["seed"])])                 # same cell, same seed
        self.assertEqual(rr[0]["lib"], str(self.tmp / "lib-champ-1"))                         # same night's library
        self.assertEqual(rr[0]["job_extra"], {"max_attempts": 1})                             # exactly once
        self.assertTrue(all(r["valid"] for r in rows[CH]))
        line = self.seed_line()
        self.assertNotIn("incomplete", line)
        self.assertIsNotNone(NUMHEAD.search(line))
        ev = self.events("sealed-completion")
        self.assertEqual([(e["token"], e["rep"], e["night"], e["outcome"]) for e in ev], [(tok, 0, 1, "valid")])
        self.assertEqual(ev[0]["reason"], "infra: lane server did not start")
        rec = json.loads((self.run_dir / "heldout" / f"completion-{CH}.json").read_text())
        self.assertEqual((rec["retries"], rec["recovered"], rec["still_invalid"], rec["expected_cell_nights"]), (1, 1, 0, 64 * NIGHTS))
        self.assertEqual(SCOMP.report(self.run_dir)["retries"], 1)

    def test_retried_then_still_invalid_cell_gives_the_apparatus_label(self):
        tok = self.cells[50]["scenario"]   # a first-time cell (F13-), seed arm, night 2
        self.faults[("seed", 2, tok, 2)] = [False, False]
        self.run_final()
        self.assertEqual(len(self.reruns()), 1)
        line = self.seed_line()
        self.assertIn("Era 2 O NOT ADOPTED: final incomplete (63 of 64 paired cells), apparatus", line)
        self.assertIn("first_time: incomplete (15 of 16 paired first-time cells)", line)
        self.assertIsNone(NUMHEAD.search(line))
        ev = self.events("sealed-completion")
        self.assertEqual([(e["night"], e["outcome"]) for e in ev], [(2, "invalid")])
        rec = SCOMP.report(self.run_dir)
        self.assertEqual((rec["retries"], rec["recovered"], rec["still_invalid"]), (1, 0, 1))

    def test_a_cell_night_is_never_rerun_twice(self):
        tok = self.cells[3]["scenario"]
        self.faults[("champ", 0, tok, 3)] = [False, False, True]   # a third launch would be valid: it must never happen
        self.run_final()
        self.assertEqual(len(self.reruns()), 1)
        # the final process dies after the arm and is resumed (the core re-asks the arm; its evals cache is gone)
        (self.run_dir / "evals" / f"{CH}.json").unlink()
        (self.run_dir / "evals" / f"{SE}.json").unlink()
        self.run_final()
        self.assertEqual(len(self.reruns()), 1, "the resumed final launched a second re-run")
        self.assertEqual(SCOMP.report(self.run_dir)["retries"], 1)
        # a record without its re-run rows refuses (a re-run would be the second)
        (self.run_dir / "rounds" / "champ" / "arms" / "final-champ-heldout-complete.json").unlink()
        (self.run_dir / "evals" / f"{CH}.json").unlink()
        with self.assertRaises(SCOMP.CompletionError):
            self.run_final()
        self.assertEqual(len(self.reruns()), 1)

    def test_no_score_is_read_before_the_rerun_decision(self):
        self.faults[("champ", 1, self.cells[5]["scenario"], 1)] = [False, True]
        self.run_final()
        first_rerun = ACCESS.index("rerun:final-champ-heldout-n1-complete")
        reads = [i for i, a in enumerate(ACCESS) if a.startswith("read:")]
        self.assertTrue(reads, "the merge reads the outcome after the completion")
        self.assertGreater(min(reads), first_rerun, f"an outcome field was read before the re-run: {ACCESS[:first_rerun]}")
        # and the decision function alone never touches one
        ACCESS.clear()
        per = [[lane_row(c, c is not self.cells[0]) for c in self.cells] for _ in range(NIGHTS)]
        plan = SCOMP.decide(self.cells, per)
        self.assertEqual(ACCESS, [])
        self.assertEqual([[(c["scenario"], c["rep"]) for c in p] for p in plan], [[(self.cells[0]["scenario"], 0)]] * NIGHTS)

    def test_missing_cell_night_is_rerun_once(self):
        tok = self.cells[9]["scenario"]
        orig = self.fake_arm

        def drop(run, cand_id, phase, split, cells, lib, *a, **kw):
            rows = orig(run, cand_id, phase, split, cells, lib, *a, **kw)
            if cand_id == "seed" and a[3] == "final-seed-heldout":
                rows = [r for r in rows if (r["scenario"], r["rep"]) != (tok, 1)]
            return rows
        self.fake_arm = drop
        self.run_final()
        self.assertEqual([(c["cand"], c["night"], c["cells"]) for c in self.reruns()],
                         [("seed", 0, [(tok, 1, self.cells[9]["seed"])])])
        ev = self.events("sealed-completion")
        self.assertEqual((ev[0]["reason"], ev[0]["outcome"]), ("missing row", "valid"))
        self.assertNotIn("incomplete", self.seed_line())

    def test_switch_off_is_the_strict_check_exactly(self):
        tok = self.cells[0]["scenario"]
        self.faults[("champ", 1, tok, 0)] = [False, True]
        self.manifest("off")
        off = self.run_final()
        log_off = self.seed_line()
        self.assertEqual(self.reruns(), [])
        self.assertFalse((self.run_dir / "heldout" / f"completion-{CH}.json").exists())
        self.assertIn("final incomplete (63 of 64 paired cells), apparatus", log_off)
        # the same final with the completion patch not installed at all (R2-AS4-S1 alone): byte-equal rows and line
        shutil.rmtree(self.run_dir)
        self.setUp_again()
        self.faults[("champ", 1, tok, 0)] = [False, True]
        strict = self.run_final(off_completion=True)
        strip = lambda rows: [{**r, "runId": r["runId"]} for r in rows]  # noqa: E731
        self.assertEqual(json.dumps(strip(off[CH]), sort_keys=True), json.dumps(strip(strict[CH]), sort_keys=True))
        self.assertEqual(json.dumps(off[SE], sort_keys=True), json.dumps(strict[SE], sort_keys=True))
        self.assertEqual(log_off.split(": ", 1)[1], self.seed_line().split(": ", 1)[1])

    def setUp_again(self):
        keep = self.tmp
        self.setUp()
        shutil.rmtree(keep, ignore_errors=True)
        self.manifest("on")

    def test_fail_closed_without_the_switch(self):
        self.faults[("champ", 1, self.cells[0]["scenario"], 0)] = [False, True]
        for v in (None, "yes", "ON"):
            self.manifest(v)
            with self.assertRaises(SCOMP.CompletionError):
                self.run_final()
        (self.tmp / "repo" / "pack" / "freeze-manifest.lineage-14.json").unlink()
        with self.assertRaises(SCOMP.CompletionError):
            self.run_final()
        self.assertEqual(self.reruns(), [])

    def test_not_a_second_final_one_release_per_arm(self):
        self.faults[("champ", 0, self.cells[0]["scenario"], 0)] = [False, True]
        self.faults[("seed", 1, self.cells[1]["scenario"], 1)] = [False, False]
        self.run_final()
        self.assertEqual(self.heldout_calls, 2)   # the release is read once per arm, as without the completion
        self.assertEqual(len(self.reruns()), 2)
        self.assertFalse((self.run_dir / "final.json").exists())   # the core writes final.json once; nothing here does

    def test_other_exams_untouched(self):
        e = WH.exam(13)
        self.assertIsNone(SCOMP.switch(e, 13))
        self.assertIsNone(SCOMP.switch({k: v for k, v in e.items() if k != "dynamics"}, 14))


class FreezeCheck(unittest.TestCase):
    def run_check(self, n, exam_path, repo=None):
        env = {"PYTHONPATH": str(REPO), "PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin"}
        code = ("import sys; from pathlib import Path; from stage import sealedcomplete as S; "
                + (f"S.REPO = Path({str(repo)!r}); " if repo else "") + "raise SystemExit(S.main(sys.argv[1:]))")
        return subprocess.run([sys.executable, "-c", code, "freeze-check", str(n), str(exam_path)], capture_output=True,
                              text=True, env=env, timeout=60, cwd=REPO)

    def test_repo_manifest_is_on(self):
        WH.require_withheld("pack/freeze-manifest.lineage-14.json", "lineage 14's freeze manifest")
        m = json.loads((REPO / "pack" / "freeze-manifest.lineage-14.json").read_text())
        self.assertEqual((m["lineage"], m["sealed_completion"], m["rule"]), (14, "on", "R2-AS4-S2"))
        d = Path(tempfile.mkdtemp(prefix="jh-fc-"))
        try:
            (d / "x.json").write_text(json.dumps(static_only_exam()))
            p = self.run_check(14, d / "x.json")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("switch ON", p.stdout)
            p = self.run_check(13, d / "x.json")   # no lineage-13 manifest: refused
            self.assertEqual(p.returncode, 2)
            (d / "repo" / "pack").mkdir(parents=True)
            (d / "repo" / "pack" / "freeze-manifest.lineage-14.json").write_text(json.dumps({"lineage": 14}))
            p = self.run_check(14, d / "x.json", d / "repo")   # the field absent: refused
            self.assertEqual(p.returncode, 2)
            self.assertIn("sealed_completion", p.stderr)
            p = self.run_check(13, REPO / "pack" / "exams" / "lineage-13.json")   # not static-only: nothing to check
            self.assertEqual((p.returncode, p.stdout), (0, ""))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_freeze_sh_runs_the_check_before_any_vault_call(self):
        s = (REPO / "scripts" / "freeze.sh").read_text()
        i = s.index("python3 -m stage.sealedcomplete freeze-check")
        self.assertLess(i, s.index("python3 -m vault"))


if __name__ == "__main__":
    unittest.main()


class DriverReport(Base):
    def test_retry_count_goes_into_the_final_report(self):
        import importlib.util
        self.faults[("champ", 1, self.cells[0]["scenario"], 0)] = [False, True]
        self.faults[("seed", 0, self.cells[2]["scenario"], 2)] = [False, False]
        self.run_final()
        sys.path.insert(0, str(REPO / "scripts"))
        try:
            spec = importlib.util.spec_from_file_location("lineages_scomp", REPO / "scripts" / "lineages.py")
            L = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(L)
        finally:
            sys.path.remove(str(REPO / "scripts"))
        rep = L.sealed_completion_report(self.run_dir)
        self.assertEqual((rep["retries"], rep["recovered"], rep["still_invalid"]), (2, 1, 1))
        self.assertEqual(rep, {**SCOMP.report(self.run_dir), "arms": rep["arms"]})
        line = L.sealed_completion_line(rep)
        self.assertRegex(line, r"2 re-run\(s\), total re-run wall time \d+\.\d s, 1 recovered, 1 still invalid")
        # v2 (overseer ruling a): the receipt (ended.json sealed_completion = this dict) carries count AND wall time
        self.assertEqual(rep["launches"], 2)
        self.assertIsInstance(rep["rerun_wall_s"], float)
        self.assertEqual(rep["rerun_wall_s"], SCOMP.report(self.run_dir)["rerun_wall_s"])
        self.assertEqual(L.sealed_completion_line(None), "")


class Killed(BaseException):
    """A process interruption: nothing below the point runs (no except/finally in the completion catches it)."""


class V2Interruption(Base):
    """v2 (Astra S2-1 / S2-2): a durable reservation before the launch; a kill at each point; a resume never launches
    twice, never merges unverified rows, and reconstructs the event and the receipt, or refuses when ambiguous."""
    TOK = 0

    def setUp(self):
        super().setUp()
        self.tok = self.cells[self.TOK]["scenario"]
        self.faults[("champ", 1, self.tok, 0)] = [False, True]   # night 1: invalid; its one re-run valid

    def tearDown(self):
        SCOMP._POINT = None
        super().tearDown()

    def kill_at(self, name):
        def hit(point):
            if point == name:
                SCOMP._POINT = None
                raise Killed(point)
        SCOMP._POINT = hit

    def kill_in_arm(self, after_cache: bool):
        orig = self.fake_arm

        def arm(run, cand_id, phase, split, cells, lib, *a, **kw):
            name = a[3] if len(a) > 3 else kw.get("cache_name")
            if not str(name).endswith("-complete") or getattr(self, "_killed", False):
                return orig(run, cand_id, phase, split, cells, lib, *a, **kw)
            self._killed = True
            if after_cache:
                orig(run, cand_id, phase, split, cells, lib, *a, **kw)   # the launch ran and its arm cache is written
            else:
                self.calls.append({"cand": cand_id, "arm": name, "night": kw.get("night"), "lib": str(lib),
                                   "job_extra": kw.get("job_extra"), "cells": [(c["scenario"], c["rep"], c["seed"]) for c in cells]})
            raise Killed("in the arm")
        self.fake_arm = arm

    def resume(self):
        for t in (CH, SE):
            (self.run_dir / "evals" / f"{t}.json").unlink(missing_ok=True)
        return self.run_final()

    def rec(self):
        return json.loads((self.run_dir / "heldout" / f"completion-{CH}.json").read_text())

    def check_one_rerun_recovered(self, wall_source):
        self.assertEqual(len(self.reruns()), 1, "a second physical launch")
        r = self.rec()
        self.assertEqual((r["retries"], r["recovered"], r["still_invalid"], r["launches"]), (1, 1, 0, 1))
        self.assertTrue(r["batches"][0]["wall_source"].startswith(wall_source))
        self.assertEqual(r["batches"][0]["status"], "logged")
        ev = self.events("sealed-completion")
        self.assertEqual([(e["token"], e["night"], e["outcome"]) for e in ev], [(self.tok, 1, "valid")])
        self.assertNotIn("incomplete", self.seed_line())
        rep = SCOMP.report(self.run_dir)
        self.assertEqual((rep["retries"], rep["launches"]), (1, 1))
        self.assertGreaterEqual(rep["rerun_wall_s"], 0.0)

    def test_kill_after_reservation(self):
        self.kill_at("after-reservation")
        with self.assertRaises(Killed):
            self.run_final()
        self.assertEqual(self.reruns(), [])
        b = self.rec()["batches"][0]
        self.assertEqual((b["status"], b["night"], len(b["cells"])), ("reserved", 1, 1))
        self.assertEqual(len(b["lib_sha256"]), len("absent:") + 64)
        self.assertEqual(b["cells"][0]["seed_sha256"], hashlib.sha256(str(self.cells[0]["seed"]).encode()).hexdigest())
        self.resume()
        self.check_one_rerun_recovered("measured")

    def test_kill_inside_the_reruns_lane_job_resumes_that_job(self):
        """Fable point 2: the process dies inside the re-run's own lane job. The resume re-enters the SAME lane job (same
        arm cache name / out dir, max_attempts 1): one scored completion attempt in all, listed in the record."""
        self.kill_in_arm(after_cache=False)
        with self.assertRaises(Killed):
            self.run_final()
        self.assertEqual(self.rec()["batches"][0]["status"], "launching")
        self.resume()
        rr = self.reruns()
        self.assertEqual([c["arm"] for c in rr], ["final-champ-heldout-n1-complete"] * 2)   # the same lane job, resumed
        self.assertEqual({str(c["job_extra"]) for c in rr}, {str({"max_attempts": 1})})
        r = self.rec()
        self.assertEqual((r["retries"], r["recovered"], r["launches"], r["lane_job_resumes"]), (1, 1, 1, 1))
        self.assertEqual(r["batches"][0]["status"], "logged")
        self.assertIn("includes the gap", r["batches"][0]["wall_source"])
        self.assertEqual(len(self.events("sealed-completion")), 1)
        self.assertNotIn("incomplete", self.seed_line())

    def test_crash_between_nights_counts_both_reruns(self):
        """Fable point 1: night 0's re-run done, the process dies in night 1's re-run, the final resumes: 2 re-runs,
        2 events, and the record says 2 (v1 wrote it once at the end: 1)."""
        self.faults[("champ", 0, self.cells[1]["scenario"], 1)] = [False, True]
        self.kill_in_arm(after_cache=False)
        orig = self.fake_arm

        def arm(run, cand_id, phase, split, cells, lib, *a, **kw):   # night 0's re-run is never killed
            if kw.get("night") == 0:
                return Base.fake_arm(self, run, cand_id, phase, split, cells, lib, *a, **kw)
            return orig(run, cand_id, phase, split, cells, lib, *a, **kw)
        self.fake_arm = arm
        with self.assertRaises(Killed):
            self.run_final()
        mid = self.rec()
        self.assertEqual([b["status"] for b in mid["batches"]], ["logged", "launching"])   # durable after each night
        self.resume()
        r = self.rec()
        self.assertEqual((r["retries"], r["recovered"], r["still_invalid"]), (2, 2, 0))
        self.assertEqual(len(self.events("sealed-completion")), 2)
        self.assertEqual(SCOMP.report(self.run_dir)["retries"], 2)

    def test_a_row_without_a_seed_is_refused(self):
        """Fable point 6."""
        self.run_final()
        p = self.run_dir / "rounds" / "champ" / "arms" / "final-champ-heldout-n1-complete.json"
        rows = json.loads(p.read_text())
        rows[0].pop("seed")
        p.write_text(json.dumps(rows))
        with self.assertRaises(SCOMP.CompletionError) as cm:
            self.resume()
        self.assertIn("has no seed", str(cm.exception))

    def test_kill_after_cache_write_recovers_event_and_receipt(self):
        """S2-1: v1 merged this cache as valid with 0 retries / 0 events."""
        self.kill_in_arm(after_cache=True)
        with self.assertRaises(Killed):
            self.run_final()
        self.assertEqual(self.rec()["batches"][0]["status"], "launching")
        self.resume()
        self.check_one_rerun_recovered("arm-cache mtime")

    def test_kill_after_launch_returned(self):
        self.kill_at("after-launch-returned")
        with self.assertRaises(Killed):
            self.run_final()
        self.resume()
        self.check_one_rerun_recovered("arm-cache mtime")

    def test_kill_after_event_emits_no_second_event(self):
        self.kill_at("after-event")
        with self.assertRaises(Killed):
            self.run_final()
        self.assertEqual(self.rec()["batches"][0]["status"], "ran")
        self.assertEqual(len(self.events("sealed-completion")), 1)
        self.resume()
        self.check_one_rerun_recovered("measured")

    def test_v1_crash_window_cache_without_record_refuses(self):
        """S2-1 as Astra reproduced it: a -complete arm cache and no record. Never merged."""
        self.run_final()
        (self.run_dir / "heldout" / f"completion-{CH}.json").unlink()
        with self.assertRaises(SCOMP.CompletionError) as cm:
            self.resume()
        self.assertIn("no reservation", str(cm.exception))
        self.assertEqual(len(self.reruns()), 1)

    def wrong_seed(self):
        p = self.run_dir / "rounds" / "champ" / "arms" / "final-champ-heldout-n1-complete.json"
        rows = json.loads(p.read_text())
        rows[0]["seed"] = int(rows[0]["seed"]) + 1
        p.write_text(json.dumps(rows))

    def test_wrong_seed_cache_after_a_complete_run_refuses(self):
        """S2-2: the right token / rep on another seed is never merged."""
        self.run_final()
        self.wrong_seed()
        with self.assertRaises(SCOMP.CompletionError) as cm:
            self.resume()
        self.assertIn("another seed", str(cm.exception))

    def test_wrong_seed_cache_in_the_crash_window_refuses(self):
        self.kill_in_arm(after_cache=True)
        with self.assertRaises(Killed):
            self.run_final()
        self.wrong_seed()
        with self.assertRaises(SCOMP.CompletionError) as cm:
            self.resume()
        self.assertIn("another seed", str(cm.exception))
        self.assertEqual(len(self.reruns()), 1)

    def test_rows_changed_after_record_refuse(self):
        self.run_final()
        p = self.run_dir / "rounds" / "champ" / "arms" / "final-champ-heldout-n1-complete.json"
        rows = json.loads(p.read_text())
        rows[0]["usd"] = 1.0
        p.write_text(json.dumps(rows))
        with self.assertRaises(SCOMP.CompletionError) as cm:
            self.resume()
        self.assertIn("sha256", str(cm.exception))

    def test_library_changed_since_reservation_refuses(self):
        self.kill_at("after-reservation")
        with self.assertRaises(Killed):
            self.run_final()
        lib = self.tmp / "lib-champ-1"
        lib.mkdir()
        (lib / "r1.py").write_text("x = 1\n")
        with self.assertRaises(SCOMP.CompletionError) as cm:
            self.resume()
        self.assertIn("library digest", str(cm.exception))
        self.assertEqual(self.reruns(), [])


class V2RealArmOrder(Base):
    """The REAL stage.round.arm (fake lanes) through do_eval: what is emitted and printed before the merge. Every
    arm-complete of a sealed held-out arm carries no success count, the completion runs after the night arms and
    before any Era-2 line or first-time event, and nothing outcome-derived is decided."""

    def test_order_of_every_emit_before_the_merge(self):
        orig = R.run_cells
        flipped = []

        def lanes(run, cand_id, phase, split, cells, lib_pkg, l2_on, cand_dir, fake, out_dir, *a, **kw):
            rows = orig(run, cand_id, phase, split, cells, lib_pkg, l2_on, cand_dir, fake, out_dir, *a, **kw)
            if Path(out_dir).name == "final-champ-heldout-n1" and not flipped:
                flipped.append(1)
                rows[0] = {**rows[0], "valid": False, "invalid_reason": "infra: lane server did not start"}
            return rows
        real_arm = R.arm
        snap = []
        real_complete = SCOMP.complete

        def complete(run, *a, **kw):   # what exists at the moment the completion step starts
            lp, ep = Path(run) / "lineage.log", Path(run) / "events.jsonl"
            snap.append((lp.read_text() if lp.exists() else "", ep.read_text() if ep.exists() else ""))
            return real_complete(run, *a, **kw)
        err = io.StringIO()
        with mock.patch.object(R, "run_cells", lanes), mock.patch.object(SCOMP, "complete", complete), \
                contextlib.redirect_stderr(err):
            self.fake_arm = real_arm      # run_final patches R.arm with self.fake_arm: here, the real one
            self.run_final(fake=True)
        self.assertEqual(len(snap), 2)    # once per final held-out arm
        self.assertNotIn("Era 2 O", snap[0][0])
        self.assertEqual({json.loads(x)["event"] for x in snap[0][1].splitlines()}, {"arm-started", "arm-complete"})
        ev = [json.loads(x) for x in (self.run_dir / "events.jsonl").read_text().splitlines()]
        kinds = [(e["event"], e.get("arm") or e.get("phase")) for e in ev]
        i_sc = kinds.index(("sealed-completion", CH))
        champ_ac = [e for e in ev[:i_sc] if e["event"] == "arm-complete"]
        self.assertEqual(sorted(e["arm"] for e in champ_ac[:-1]), [f"{CH}", f"{CH}-n1", f"{CH}-n2"])   # threads: any order
        self.assertEqual(champ_ac[-1]["arm"], f"{CH}-n1-complete")                                     # then the re-run
        self.assertTrue(all(e["success"] is None and e["success_withheld"] for e in champ_ac))
        self.assertEqual({e["event"] for e in ev[:i_sc]}, {"arm-started", "arm-complete"})   # the whole list
        self.assertFalse(any(e["event"] == "arm-complete" and e["success"] is not None for e in ev))
        first_ft = next(i for i, e in enumerate(ev) if e["event"] == "first-time")
        self.assertGreater(first_ft, i_sc)
        log = err.getvalue().splitlines()
        i_log = next(i for i, x in enumerate(log) if f"{CH}: sealed completion:" in x)
        self.assertFalse(any("Era 2 O" in x for x in log[:i_log]), log[:i_log])
        self.assertRegex(log[i_log], r"1 cell-night re-run\(s\) in 1 lane job\(s\), \d+\.\d s wall, 1 recovered")


class V2AllowList(Base):
    """Overseer ruling (Dec 7): only a missing row or an APPARATUS-class invalid_reason gets the one more scored
    attempt; learner, ambiguous, unknown or missing codes keep their existing treatment (no second try)."""

    def one(self, reason, rerun_valid=True):
        tok = self.cells[0]["scenario"]
        self.faults[("champ", 1, tok, 0)] = [(False, reason), rerun_valid]
        self.run_final()
        return tok

    def setUp_again(self):
        keep = self.tmp
        self.setUp()
        shutil.rmtree(keep, ignore_errors=True)

    def test_an_apparatus_code_is_rerun(self):
        tok = self.one("lost 3 times (spot reclaim)")
        self.assertEqual([c["cells"][0][0] for c in self.reruns()], [tok])
        self.assertNotIn("incomplete", self.seed_line())

    def test_ambiguous_codes_are_not_rerun(self):
        for why in ("apparatus: physics blow-up", "apparatus: integrity: cap_intact false",
                    "timed out (unattributed; treated as apparatus): no clock"):
            self.one(why)
            self.assertEqual(self.reruns(), [], why)
            self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells), ambiguous 1", self.seed_line())
            self.assertFalse(self.events("sealed-completion") if (self.run_dir / "events.jsonl").exists() and
                             '"sealed-completion"' in (self.run_dir / "events.jsonl").read_text() else [])
            self.setUp_again()

    def test_unknown_code_is_not_rerun(self):
        self.one("a code nobody wrote yet")
        self.assertEqual(self.reruns(), [])
        self.assertIn("ambiguous 1", self.seed_line())

    def test_missing_reason_is_not_rerun(self):
        self.one(NO_REASON)
        self.assertEqual(self.reruns(), [])
        self.assertIn("ambiguous 1", self.seed_line())

    def test_a_learner_code_is_not_rerun_and_is_named(self):
        """The frozen code has no learner-class invalid code (a learner-caused outcome is a SCORED failure: a valid row,
        never re-run, a complete cell). Should one be added, it is never re-run and the label names it."""
        with mock.patch.object(SCOMP.SC, "LEARNER", ("policy: sandbox escape",)):
            self.one("policy: sandbox escape attempt")
            self.assertEqual(self.reruns(), [])
            self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells), learner-caused 1", self.seed_line())

    def test_a_scored_learner_failure_is_a_complete_cell(self):
        orig = self.fake_arm

        def arm(*a, **kw):
            rows = orig(*a, **kw)
            return [Row({**r, "success": False, "strict": False}) if r["scenario"] == self.cells[0]["scenario"] else r
                    for r in rows]   # e.g. a policy exception or "timed out (policy)": valid, scored as a failure
        self.fake_arm = arm
        self.run_final()
        self.assertEqual(self.reruns(), [])
        self.assertNotIn("incomplete", self.seed_line())
