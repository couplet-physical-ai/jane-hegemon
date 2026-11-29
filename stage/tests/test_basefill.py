"""jh-l12-basefill (Hegemon 17:50Z Nov 29; overseer 18:00Z: lanes + basefill, no cap): stage.round.basefill runs the
rehearsal's old leg for the night's orders into the shared baseline cache before the round's nights start their clocks.

On a stand-in round (veil fixtures' day shifts, the real night.run + spool + fake agent `rehearse --all`, the real
round.night rehearse_fn / arm / run_cells / shared cache; only stage.exam.compile_cells and stage.lanes.run_job are
stand-ins that record what they were handed):
- sameness: the fill's lane job and compile call equal the night's own first-pass old-leg job field by field (cells,
  scenario ids, seeds, reps, profiles, conditions, library + files_sha, harness, lab commit, gpu kind, L2 off, phase,
  split, out dir, every exam job key, tail cut-off), except the arm's name and its timeout; any other difference fails;
- the fill runs exactly the night's order cells once (an invalid day shift is not an order: not filled);
- a no-op on a full cache (no lane job, no event); a finished night is never filled;
- the night then reads every old-leg cell from the cache (no old-leg lane job at all);
- what Jane sees (workspace, README, shift logs, the rig's answers, her report) is the same with or without the fill,
  and no fill output lands under the night dir;
- a fill failure (lane error) is logged (event basefill-failed), never fails the round, and the night starts its own
  clock after it and runs the missing old-leg cells itself;
- lineages 2-11: basefill_on is False (no call, no event, no file); do_round calls basefill after the day arm and
  before any night, never on a fake round.
No fleet, no ssh, no network, no model."""
from __future__ import annotations

import contextlib
import copy
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import night.run as NR
from stage import round as R
from stage.tests.test_hard_cap import fake_specs
from veil.tests.fixtures import make_day, make_library, make_shift

REPO = Path(__file__).resolve().parents[2]
L3 = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())
L11 = json.loads((REPO / "pack" / "exams" / "lineage-11.json").read_text())
# lineage 12's gpu_kinds block as the exam has it (scratch/jh-l12-write/dry2-l12.json): rehearsal {} -> every night on 4500
GPU_KINDS = {"kinds": {"4500": {"types": ["g7.8xlarge"], "model": "NVIDIA RTX PRO 4500 Blackwell Server Edition"},
                       "6000": {"types": ["g7e.4xlarge"], "model": "NVIDIA RTX PRO 6000 Blackwell Server Edition"}},
             "default": "4500", "share": {"6000": 0.12}, "salt": "lineage-12", "rehearsal": {}, "max_wait_min": 120,
             "void_after_min": 720}
# a lineage-12 stand-in exam: lineage 3's cells and hooks (no routing), era 2 step 4, shared claims, L12's gpu kinds
L12 = {**{k: v for k, v in L3.items() if k not in ("routing", "escalation_triggers", "blowup")}, "nights": 1,
       "era": 2, "era2_step": {"n": 4, "end_after_gen": 1}, "shared_claims": {"stale_s": 600}, "gpu_kinds": GPU_KINDS,
       "night": {"rerun_discordant": 0, "ship_floor": 0, "hard_cap": True, "tz": "America/New_York", "local_end": True,
                 "clock_lines": True}}
CAND = "g0-champ"
# what a lane job may differ in between the fill and the night's old leg: the arm's name (events only) and its timeout
# (a night's old leg: the night's deadline - now; the fill: one night cap)
MAY_DIFFER = {"arm", "timeout_s"}


class Stand(unittest.TestCase):
    """A stand-in lineage-12 round: 6 valid day shifts + 1 invalid one, the champion's harness, the base library."""

    exam = L12

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-bf-"))
        self.run = self.tmp / "runs" / "lineage-t"
        self.rd = self.run / "rounds" / CAND
        self.day = self.rd / "shifts" / "day"
        make_day(self.day, n=6)
        make_shift(self.day, "P4a/v2:stall_long/hard", 940100, valid=False, rep=0)   # invalid in the day: no order
        (self.run / "veil").mkdir(parents=True, exist_ok=True)
        (self.run / "veil" / "work-orders.json").write_text(json.dumps({"salt": "00" * 16, "orders": {}}))
        self.cand = self.tmp / "cand"
        for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"):
            (self.cand / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.cand / rel).write_text((REPO / "jane" / rel).read_text())
        (self.cand / "skills/crystallizer/recipe.json").write_text(json.dumps(
            {"night_max_min": 10, "max_rehearsals": 3, "max_cells": 84, "ship": {"wins_minus_losses_min": 0}}))
        self.lib_in = make_library(self.tmp / "libs" / "base-r1")
        self.jobs: list[dict] = []
        self.compiles: list[dict] = []
        self.fail_fill = False

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- the stand-ins at the lane boundary
    def compile_cells(self, cells, split, phase, l2_on, library_pkg=None, **kw):
        self.compiles.append({"cells": copy.deepcopy(cells), "split": split, "phase": phase, "l2_on": l2_on,
                              "library_pkg": str(library_pkg), **{k: str(v) for k, v in kw.items()}})
        return fake_specs(cells, split, phase, l2_on, library_pkg=library_pkg)

    def run_job(self, job):
        self.jobs.append(copy.deepcopy(job))
        old = "/shared/rehearse-base-" in job["out_dir"]
        if old and self.fail_fill and job.get("arm", "").startswith("basefill"):
            raise RuntimeError("lane error: no box answered (stand-in)")
        # the base library does the even seeds only; the new library every cell (deterministic, so two nights compare)
        return [{"scenario": s["jh"]["scenario"], "seed": s["jh"]["seed"], "rep": s["jh"]["rep"], "valid": True,
                 "success": (s["seed"] % 2 == 0) if old else True, "strict": True, "usd": 0.01, "wall_s": 600.0,
                 "cell_key": s["cell_key"]} for s in job["cells"]]

    @contextlib.contextmanager
    def lanes(self, exam=None):
        env = {"FLEET_DIR": str(self.tmp / "fleet"), "JH_STAGE_DIR": str(self.tmp / "stage"), "JH_GEN": "0",
               "JH_EXAM_DIGEST": "abc123", "FAKE_MODE": "ship", "JH_LAB_COMMIT": "cb81121"}
        with mock.patch.dict(os.environ, env), mock.patch.object(R, "EXAM", exam or self.exam), \
                mock.patch.object(R, "LIBS", self.tmp / "libs"), mock.patch.object(R, "night_preflight", lambda: None), \
                mock.patch("stage.exam.compile_cells", self.compile_cells), mock.patch("stage.lanes.run_job", self.run_job):
            yield

    def fill(self, nn: int = 1) -> list[dict]:
        with self.lanes():
            return R.basefill(self.run, CAND, self.cand, self.lib_in, self.day, nn)

    def night(self) -> dict:
        drv = {"floor_root": str(self.tmp / "floor"), "agent_cmd": [sys.executable, str(REPO / "night/tests/fake_agent.py")],
               "day": "2026-11-29", "keep_night_dir": True}
        real = NR.run_night

        def run_night(**kw):
            iso = NR.LocalIsolation(test_cmd=[sys.executable, "-m", "unittest", "discover", "-s", "library", "-p",
                                              "{test}", "-t", "."])
            return real(**kw, driver=drv, isolation=iso)
        with self.lanes(), mock.patch("night.run.run_night", run_night):
            return R.night(self.run, CAND, self.cand, self.lib_in, self.day, False, 0)

    def reset(self) -> None:
        """Back to the round right after its day arm: no shared cache, no night, no fill, no events."""
        shutil.rmtree(self.run / "shared", ignore_errors=True)
        shutil.rmtree(self.rd / "night", ignore_errors=True)
        shutil.rmtree(self.rd / "arms", ignore_errors=True)
        shutil.rmtree(self.tmp / "floor", ignore_errors=True)
        shutil.rmtree(self.tmp / "libs" / "rounds", ignore_errors=True)
        for p in (self.rd / "shifts").iterdir():
            if p.name != "day":
                p.unlink() if p.is_symlink() else shutil.rmtree(p)
        (self.run / "events.jsonl").unlink(missing_ok=True)
        self.jobs.clear()
        self.compiles.clear()

    def events(self) -> list[dict]:
        p = self.run / "events.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def cache(self) -> dict:
        p = next((self.run / "shared").glob("rehearse-base-*.json"), None)
        return json.loads(p.read_text()) if p else {}

    @staticmethod
    def old_jobs(jobs: list[dict]) -> list[dict]:
        return [j for j in jobs if "/shared/rehearse-base-" in j["out_dir"]]

    def orders(self) -> set:
        """The orders the night really built (night.run: build_shiftlogs + _cell), from its rehearsal record."""
        recs = sorted((self.rd / "night" / "rehearsals").glob("rehearsal-*.json"))
        return {R.cell_key(c) for c in json.loads(recs[0].read_text())["cells"]}


def mask(text: str) -> str:
    """What differs between any two nights of the same orders, prefill or not: the clock and random names."""
    text = re.sub(r"\b\d{6}-[0-9a-f]{6}\b", "RID", text)          # the client's request ids (its clock)
    text = re.sub(r"/n-[0-9a-f]{10}/", "/n-NID/", text)             # the night dir's own random name
    text = re.sub(r"\b1[0-9]{9}(\.[0-9]+)?\b", "EPOCH", text)      # the client's deadline (clock_lines)
    text = re.sub(r"\b\d+ min left\b", "N min left", text)            # the client's countdown
    return re.sub(r"\b\d\d:\d\d\b", "HH:MM", text)                 # the README's / client's clock lines


def by_key(specs: list[dict]) -> dict:
    return {f"{s['jh']['scenario']}#{s['jh']['rep']}#{s['jh']['seed']}": s for s in specs}


def job_diff(a: dict, b: dict) -> dict:
    """Every lane-job field where two jobs differ (cells compared as a set keyed by cell, each spec in full)."""
    out = {}
    for k in sorted(set(a) | set(b)):
        if k == "cells":
            if by_key(a["cells"]) != by_key(b["cells"]):
                out[k] = "cells differ"
        elif k == "id":   # names the cells (in job order), the library and the out dir: compared with the order fixed
            pass
        elif a.get(k) != b.get(k):
            out[k] = (a.get(k), b.get(k))
    return out


class Sameness(Stand):
    """Requirement (A): the prefilled old-leg cells are exactly the cells the night's first pass would have run."""

    def test_fill_job_equals_the_nights_old_leg_job(self):
        # the night alone (no fill): what its first pass's old leg asks the lanes for
        self.night()
        night_old = self.old_jobs(self.jobs)
        self.assertEqual(len(night_old), 1)
        night_compile = [c for c in self.compiles if c["library_pkg"] == str(self.lib_in)]
        orders = self.orders()
        self.reset()
        # the fill alone, on the same round
        rec = self.fill()
        fill_old = self.old_jobs(self.jobs)
        self.assertEqual(len(self.jobs), 1)
        self.assertEqual(len(fill_old), 1)
        a, b = fill_old[0], night_old[0]
        # cell by cell: the same keys, and every cell's spec (scenario, seed, rep, profile, condition, library, L2) equal
        self.assertEqual(sorted(by_key(a["cells"])), sorted(by_key(b["cells"])))
        self.assertEqual(set(by_key(a["cells"])), orders)
        for k in by_key(a["cells"]):
            self.assertEqual(by_key(a["cells"])[k], by_key(b["cells"])[k], k)
        # every other job field equal, except the two that may differ
        self.assertEqual({k: v for k, v in job_diff(a, b).items() if k not in MAY_DIFFER}, {})
        self.assertEqual(set(job_diff(a, b)) - MAY_DIFFER, set())
        for k in ("phase", "split", "l2_on", "library_pkg", "harness_dir", "candidate", "lab_commit", "gpu_kind", "out_dir",
                  "gpu_kinds", "tail_cutoff", "lanes_dir", "max_attempts", "backend"):
            self.assertIn(k, a, k)
            self.assertEqual(a[k], b[k], k)
        self.assertEqual((a["phase"], a["split"], a["l2_on"], a["gpu_kind"]), ("rehearse", "train", False, "4500"))
        self.assertTrue(a["out_dir"].endswith(f"/shared/rehearse-base-{R.files_sha(self.lib_in)}-gpu4500"))
        # with the cells in the same order the lane-job id is the same id too (cells + library + out dir)
        order = [s["jh"]["seed"] for s in b["cells"]], [s["jh"]["scenario"] for s in b["cells"]]
        same_order = sorted(a["cells"], key=lambda s: list(zip(*order)).index((s["jh"]["seed"], s["jh"]["scenario"])))
        cells_of = [{"scenario": s["jh"]["scenario"], "seed": s["jh"]["seed"]} for s in same_order]
        self.assertEqual(R.job_id(self.run, CAND, "rehearse", cells_of, self.lib_in, Path(a["out_dir"])), b["id"])
        # the compile call: the same cells (as a set), split, phase, L2, library, harness, candidate, release
        fc = [c for c in self.compiles if c["library_pkg"] == str(self.lib_in)]
        self.assertEqual(len(fc), 1)
        self.assertEqual(len(night_compile), 1)
        strip = lambda c: {k: v for k, v in c.items() if k != "cells"}  # noqa: E731
        self.assertEqual(strip(fc[0]), strip(night_compile[0]))
        self.assertEqual(sorted(R.cell_key(c) for c in fc[0]["cells"]), sorted(R.cell_key(c) for c in night_compile[0]["cells"]))
        self.assertEqual(rec, [{"candidate": CAND, "night": 0, "cache": f"rehearse-base-{R.files_sha(self.lib_in)}-gpu4500",
                                "cells": 6, "missing": 6, "filled": 6, "left": 0, "wall_s": rec[0]["wall_s"]}])

    def test_a_differing_field_fails(self):
        """The comparison is not vacuous: any field changed in the fill's job (or a cell's spec) is reported."""
        self.fill()
        a = self.old_jobs(self.jobs)[0]
        self.assertEqual(set(job_diff(a, copy.deepcopy(a))), set())
        for k, v in (("l2_on", True), ("gpu_kind", "6000"), ("lab_commit", "deadbee"), ("library_pkg", "/x"),
                     ("harness_dir", "/y"), ("phase", "dev-off"), ("out_dir", "/z")):
            self.assertIn(k, job_diff(a, {**a, k: v}), k)
        for f, v in (("seed", 940999), ("scenario", "P4a/v1:nudge_ball/reg"), ("rep", 7)):
            b = copy.deepcopy(a)
            b["cells"][0]["jh"][f] = v
            self.assertIn("cells", job_diff(a, b), f)
        b = copy.deepcopy(a)
        b["cells"][0]["floor"]["profile"] = "zzz"
        self.assertIn("cells", job_diff(a, b))


class Fill(Stand):
    def test_exactly_the_order_cells_once(self):
        rec = self.fill()
        self.assertEqual(len(self.jobs), 1)
        keys = [R.cell_key({"scenario": s["jh"]["scenario"], "rep": s["jh"]["rep"], "seed": s["jh"]["seed"]})
                for s in self.jobs[0]["cells"]]
        self.assertEqual(len(keys), len(set(keys)))          # each cell once
        self.assertEqual(len(keys), 6)                        # 6 valid day shifts; the invalid one is no order
        self.assertNotIn("P4a/v2:stall_long/hard#0#940100", keys)
        self.assertEqual(set(self.cache()), set(keys))
        self.assertEqual(rec[0]["filled"], 6)
        ev = [e["event"] for e in self.events() if e["event"].startswith("basefill")]
        self.assertEqual(ev, ["basefill-started", "basefill-finished"])
        arms = [e for e in self.events() if e["event"] == "arm-started"]
        self.assertEqual([(e["phase"], e["arm"], e["split"]) for e in arms], [("rehearse", "basefill-gpu4500", "train")])

    def test_noop_on_a_full_cache(self):
        self.fill()
        n_ev = len(self.events())
        self.jobs.clear()
        rec = self.fill()
        self.assertEqual(self.jobs, [])
        self.assertEqual(rec[0]["filled"], 0)
        self.assertEqual((rec[0]["cells"], rec[0]["missing"]), (6, 0))
        self.assertEqual(len(self.events()), n_ev)            # no event either

    def test_only_the_missing_cells_run(self):
        self.fill()
        p = next((self.run / "shared").glob("rehearse-base-*.json"))
        have = json.loads(p.read_text())
        drop = sorted(have)[:2]
        p.write_text(json.dumps({k: v for k, v in have.items() if k not in drop}))
        (self.rd / "arms" / "basefill-gpu4500.json").unlink()
        self.jobs.clear()
        rec = self.fill()
        self.assertEqual(len(self.jobs), 1)
        self.assertEqual(sorted(f"{s['jh']['scenario']}#{s['jh']['rep']}#{s['jh']['seed']}" for s in self.jobs[0]["cells"]),
                         drop)
        self.assertEqual((rec[0]["missing"], rec[0]["filled"], rec[0]["left"]), (2, 2, 0))

    def test_a_finished_night_is_not_filled(self):
        (self.rd / "night").mkdir(parents=True)
        (self.rd / "night" / "night.json").write_text("{}")
        self.assertEqual(self.fill(), [])
        self.assertEqual(self.jobs, [])

    def test_the_night_then_reads_the_cache(self):
        self.fill()
        filled = self.cache()
        self.jobs.clear()
        res = self.night()
        self.assertEqual(self.old_jobs(self.jobs), [])         # no old-leg cell ran in the night
        self.assertEqual(len(self.jobs), 1)                   # only the new library's leg
        self.assertEqual(self.cache(), filled)
        rows = json.loads(next((self.rd / "night" / "rehearsals").glob("rehearsal-1.json")).read_text())["rows"]
        self.assertEqual(sorted(json.dumps(r, sort_keys=True) for r in rows["old"]),
                         sorted(json.dumps(r, sort_keys=True) for r in filled.values()))
        self.assertEqual(res["rehearsals"][0]["status"], "ok")
        self.assertEqual(self.orders(), set(filled))
        tm = res["timing"]   # night.json `timing` (item C): the first pass came back complete; nothing cut
        self.assertEqual(tm["rehearsals"][0]["first_pass"], {"orders": 6, "done": 6, "cut": 0})
        self.assertEqual((tm["first_pass_cut"], tm["repeat_cells_cut"], tm["deciding_rehearsal"]), (0, 0, 1))
        self.assertLessEqual(tm["rehearsals"][0]["first_pass_done_min"], tm["finish_min"])


class JaneSeesTheSame(Stand):
    """Requirement (B): nothing of the fill lands where Jane's night reads, and her night reads the same either way."""

    def jane_view(self, res: dict) -> dict:
        nd = Path(res["night_dir"])
        out = {}
        for sub in ("work", "home", "spool"):
            for p in sorted((nd / sub).rglob("*")):
                if p.is_file():
                    rel = str(p.relative_to(nd))
                    text = p.read_text(errors="replace")
                    if rel.startswith("spool/resp/") or rel.startswith("spool/req/"):
                        body = json.loads(text)
                        body.pop("id", None)
                        body.pop("ts", None)   # Jane's own request: when her client wrote it
                        rel = re.sub(r"/[\w\-]+\.json$", f"/#{body.get('rehearsal', body.get('rehearsals_used', ''))}.json",
                                     rel)
                        text = json.dumps(body, sort_keys=True)
                    out[rel] = mask(text)
        out["report.md"] = mask((self.rd / "night" / "report.md").read_text())
        return out

    def test_same_with_and_without_the_fill(self):
        self.fill()
        res_a = self.night()
        view_a = self.jane_view(res_a)
        nd = Path(res_a["night_dir"])
        shared = (self.run / "shared").resolve()
        for p in nd.rglob("*"):   # nothing under the night dir is, names or links into the shared cache / the fill
            self.assertNotIn("basefill", str(p))
            self.assertNotIn("rehearse-base", str(p))
            if p.is_symlink():
                self.assertFalse(str(p.resolve()).startswith(str(shared)), p)
            if p.is_file() and p.stat().st_size < 1_000_000:
                t = p.read_text(errors="replace")
                self.assertNotIn("basefill", t, p)
                self.assertNotIn("rehearse-base", t, p)
        self.assertFalse(str(nd.resolve()).startswith(str(self.run.resolve())))
        self.assertTrue(any(k.startswith("work/shiftlogs/") for k in view_a))
        self.reset()
        res_b = self.night()                                   # the same night, its old leg run in the night
        self.assertEqual(len(self.old_jobs(self.jobs)), 1)
        view_b = self.jane_view(res_b)
        self.assertEqual(sorted(view_a), sorted(view_b))
        for k in view_a:
            self.assertEqual(view_a[k], view_b[k], k)
        for k in ("shipped", "ship_reason", "rehearsal", "orders", "version_out"):
            self.assertEqual(res_a[k], res_b[k], k)
        if self.exam["night"]["rerun_discordant"]:   # the repeats ran (3 discordant orders, fresh, in the night) both times
            self.assertEqual((res_a["rehearsal"]["reran"], res_a["rehearsal"]["repeats_run"]), (3, 2))
            for res in (res_a, res_b):   # night.json `timing`: 3 orders x 2 repeats x 2 libraries, all back, none cut
                self.assertEqual(res["timing"]["rehearsals"][0]["repeats"],
                                 {"orders": 3, "cells": 12, "done": 12, "cut": 0, "skipped_orders": 0})


class JaneSeesTheSameWithRepeats(JaneSeesTheSame):
    """The same with lineage 12's rule (2 repeats of each discordant order, ship floor 2): the repeats never read the
    cache, so they run in the night either way."""

    exam = {**L12, "night": {**L12["night"], "rerun_discordant": 2, "ship_floor": 2}}


class Failure(Stand):
    def test_lane_error_is_logged_and_the_night_runs_it(self):
        self.fail_fill = True
        t0 = time.time()
        rec = self.fill()
        self.assertIn("lane error", rec[0]["failed"])
        ev = self.events()
        self.assertEqual([e["event"] for e in ev if e["event"].startswith("basefill")],
                         ["basefill-started", "basefill-failed"])
        self.assertIn("lane error", [e for e in ev if e["event"] == "basefill-failed"][0]["reason"])
        self.assertEqual(self.cache(), {})
        t_fail = time.time()
        self.jobs.clear()
        self.fail_fill = False
        res = self.night()
        # the night's clock: its own start (after the fill ended) + its cap, never the fill's start
        started = [e for e in self.events() if e["event"] == "dream-started"]
        self.assertEqual(len(started), 1)
        import datetime as dt
        deadline = dt.datetime.fromisoformat(res["hard_cap"]["deadline"]).timestamp()
        self.assertGreaterEqual(deadline, t_fail + 10 * 60 - 1)
        self.assertGreater(deadline, t0 + 10 * 60)
        self.assertEqual(len(self.old_jobs(self.jobs)), 1)    # the night ran the missing old-leg cells itself
        self.assertEqual(len(self.old_jobs(self.jobs)[0]["cells"]), 6)
        self.assertEqual(res["rehearsals"][0]["status"], "ok")

    def test_unreadable_day_is_logged_not_raised(self):
        with self.lanes(), mock.patch.object(R, "night_order_cells", side_effect=ValueError("no day")):
            rec = R.basefill(self.run, CAND, self.cand, self.lib_in, self.day, 1)
        self.assertIn("ValueError: no day", rec[0]["failed"])
        self.assertEqual(self.jobs, [])


class Keyed(Stand):
    """Lineages 1-11 untouched: no call, no event, no file."""

    def test_only_lineage_12_and_later(self):
        for n in range(2, 12):
            exam = json.loads((REPO / "pack" / "exams" / f"lineage-{n}.json").read_text())
            self.assertFalse(R.basefill_on(exam), n)
        self.assertTrue(R.basefill_on(L12))
        self.assertTrue(R.basefill_on({**L12, "era2_step": {"n": 5, "end_after_gen": 1}}))
        self.assertFalse(R.basefill_on({**L12, "era2_step": {"n": 3, "end_after_gen": 1}}))
        self.assertFalse(R.basefill_on({**L12, "era": 1}))
        self.assertFalse(R.basefill_on({k: v for k, v in L12.items() if k != "era2_step"}))

    def test_lineage_11_exam_does_nothing(self):
        exam = {**L12, "era2_step": L11["era2_step"]}
        with self.lanes(exam):
            self.assertEqual(R.basefill(self.run, CAND, self.cand, self.lib_in, self.day, 2), [])
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.events(), [])
        self.assertFalse((self.run / "shared").exists())

    def test_do_round_fills_after_the_day_and_before_any_night(self):
        calls = []

        def fake_arm(run, cand_id, phase, *a, **kw):
            calls.append(("arm", phase))
            return [{"scenario": "P4a/nominal/reg", "seed": 940100, "rep": 0, "valid": True, "success": True, "usd": 0}]

        def fake_night(run, cand_id, cand_dir, lib_in, day_dir, fake, k=0):
            calls.append(("night", k))
            return {"library_out": str(lib_in), "shipped": False, "usd": 0, "wall_s": 1, "rehearsal": {}}

        for fake in (False, True):
            calls.clear()
            shutil.rmtree(self.rd / "round.json", ignore_errors=True)
            (self.rd / "round.json").unlink(missing_ok=True)
            with self.lanes(), mock.patch("stage.conformance.gate", lambda *a, **k: None), \
                    mock.patch.object(R, "base_library", lambda: self.lib_in), mock.patch.object(R, "_fake_base", lambda: self.lib_in), \
                    mock.patch.object(R, "skill_phase", lambda *a: {}), mock.patch.object(R, "arm", fake_arm), \
                    mock.patch.object(R, "night", fake_night), \
                    mock.patch.object(R, "basefill", lambda *a: calls.append(("basefill", a[5])) or []), \
                    mock.patch.object(R, "no_change_marker", lambda *a: {"why": "stand-in"}), \
                    mock.patch.object(R, "guard_prefetch", lambda *a: None), \
                    mock.patch.dict(os.environ, {"JH_DEV_PER_NIGHT": "", "JH_DEV_SPECULATE": ""}):
                R.do_round(self.run, CAND, self.cand, fake)
            want = [("arm", "day"), ("basefill", 1), ("night", 0)] if not fake else [("arm", "day"), ("night", 0)]
            self.assertEqual(calls, want, fake)


if __name__ == "__main__":
    unittest.main()
