"""R2-AS4-S1 v3: Astra's three defects (astra-g4-static-completeness-v2.md) and Fable's widened points (gate4-fable.md
"Static completeness v2"), each through the REAL stage path with the completion OFF (S1 stands alone):

  (ii)  each night's RAW lane rows are checked against the released cells before any dictionary: a duplicate, a
        conflicting (other-seed) copy, a row of no released cell or a gap on ANY night is named and the final is
        incomplete (v2: a duplicate on night 1 gave 64/64 complete);
  (iii) the class of an invalid row is the class of its ONE atomic reason, from the real producers (tasks/kit/
        wallbatch.mark, stage/blowupcheck.scan -> stage/lanes.build_row, an "infra: " error text with "; "), carried
        across the D27 merge (worst over the nights), never parsed again from the joined text;
  (d)   the stage's report line of an incomplete final prints counts and classes only, no n-cell value;
  (c)   the live `shift-scored` feed of a sealed static-only final held-out arm carries no success / strict until
        final.json exists; the lane job, its rows, its arm cache, its result files and the private raw audit are
        byte-identical; dev / guard / other exams emit byte-identical events; the audit is published after the final.
"""
from __future__ import annotations

import copy
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import lanes
from stage import round as R
from stage import staticcomplete as SC
from stage.tests import test_lanes as TLN
from stage.tests.test_static_complete import CH, NUMHEAD, REPO, SE, static_only_exam
from tasks.kit import wallbatch as WB

NIGHTS = 3


def lane_spec(c: dict) -> dict:
    """An episode spec of a released cell as stage/exam.py compiles it (what stage/lanes.py build_row reads)."""
    s = TLN.spec("nominal", int(c["seed"]), rep=int(c["rep"]))
    s["jh"] = {**s["jh"], "scenario": c["scenario"], "phase": "heldout", "split": "heldout"}
    return s


def real_timeout(tmp: Path, kind: str) -> dict:
    """The REAL tasks/kit/wallbatch.mark result of a cut episode: "slow" (wall cap, sim slower than its measured worst
    rate) or "stall" (the lane's stall watchdog, no policy call in flight). Both: cause apparatus, '; ' inside."""
    tmp.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix=f"wb-{kind}-", dir=tmp)) / "ep"
    d.mkdir()
    sp = d / "spec.json"
    sp.write_text(json.dumps({"task": "P4a", "policy": "scripted", "seed": 900000}))
    (d / "episode.log").write_text("".join(f"[t={t}.0] step\n" for t in range(5)))
    if kind == "stall":
        (d.parent / "STALLS").write_text(f"12:00 no output for 300 s; killing episode pid 77 ({sp})\n")
        return WB.mark(sp, 1800, 137, 400.0)
    return WB.mark(sp, 1800, 124, 1800.0)


def real_scan_apparatus(tmp: Path) -> dict:
    """The REAL stage/blowupcheck.scan of an episode dir whose check cannot run for TWO reasons (verdict apparatus)."""
    from stage import blowupcheck as BC
    tmp.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="scan-ep-", dir=tmp))
    (d / BC.DIGEST).write_text(json.dumps({"files": []}))   # -> "no server log in the episode dir"
    (d / "trace.json").write_text("{not json")               # -> "unreadable trace.json"
    s = BC.scan(d, {"valid": True}, "isaac", "v2")
    assert s["verdict"] == "apparatus" and len(s["why"]) == 2, s
    return s


def real_row(tmp: Path, c: dict, kind: str) -> dict:
    """The REAL stage/lanes.build_row lane row of cell `c` for one producer case."""
    ok = TLN.result()
    if kind in ("slow", "stall"):
        return lanes.build_row(lane_spec(c), real_timeout(tmp / f"{c['scenario']}-{c['rep']}-{kind}", kind), {})
    if kind == "scan":
        return lanes.build_row(lane_spec(c), ok, {"blowup_scan": real_scan_apparatus(tmp / f"{c['scenario']}-{c['rep']}")})
    if kind == "infra":   # the lab's own format (learning/eval/episode.py:1071 f"infra: {err}") of an error text with "; "
        err = "RemoteError('[internal] camera read returned an empty frame; CUDA out of memory')"
        return lanes.build_row(lane_spec(c), {**TLN.result(valid=False, why=f"infra: {err}")}, {})
    if kind == "blowup":  # exam blowup "invalid": stage/lanes.py BLOWUP_INVALID (ambiguous, never re-run)
        return lanes.build_row(lane_spec(c), {**ok, "sim_blowup": {"t": 3.1}}, {}, blowup="invalid")
    raise ValueError(kind)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-sc3-"))
        self.run_dir = self.tmp / "lineage-14"
        (self.run_dir / "evals").mkdir(parents=True)
        st = {"lineage": "13", "reps": 4, "tokens": [f"H13-{i:08x}" for i in range(12)]}
        ft = {"lineage": "13", "reps": 4, "tokens": [f"F13-{0xa0 + i:08x}" for i in range(4)]}
        (self.tmp / "s.tokens.json").write_text(json.dumps(st))
        (self.tmp / "f.ft-tokens.json").write_text(json.dumps(ft))
        e = static_only_exam(heldout_tokens_file=str(self.tmp / "s.tokens.json"))
        e["first_time"] = {**e["first_time"], "heldout_tokens_file": str(self.tmp / "f.ft-tokens.json"), "heldout_reps": 4}
        self.exam = e
        self.cells = [{"scenario": t, "rep": r, "seed": 900000 + 10 * i + r, "real_scenario": "P4a/nominal/reg"}
                      for i, t in enumerate(st["tokens"] + ft["tokens"]) for r in range(4)]
        for cand in ("champ", "seed"):
            rd = self.run_dir / "rounds" / cand
            (rd / "arms").mkdir(parents=True)
            libs = [str(self.tmp / f"lib-{cand}-{k}") for k in range(NIGHTS)]
            (rd / "round.json").write_text(json.dumps({"done": True, "library_out": libs[0], "library_outs": libs}))
        (self.tmp / "scen.json").write_text(json.dumps({"scenarios": st["tokens"] + ft["tokens"], "reps": 4}))
        self.edit = {}   # (cand, night) -> function(rows) -> rows: the fault, made in that night's LANE rows

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fake_arm(self, run, cand_id, phase, split, cells, lib, l2_on, cand_dir, fake, cache_name=None, night=None,
                 job_extra=None, **kw):
        rows = [{"scenario": c["scenario"], "rep": c["rep"], "seed": c["seed"], "valid": True, "success": True,
                 "strict": True, "usd": 0.0, "invalid_reason": None, "attempts": 1} for c in cells]
        f = self.edit.get((cand_id, int(night or 0)))
        return f(rows) if f else rows

    def run_final(self):
        """Both final held-out arms through the real _do_eval / do_eval, the completion step NOT installed (S1 alone)."""
        out = {}
        env = {"JH_HELDOUT_TOKENS": "", "JH_FT_HELDOUT_TOKENS": ""}
        patches = [mock.patch.object(R, "EXAM", self.exam), mock.patch.dict("os.environ", env),
                   mock.patch.object(R, "arm", self.fake_arm),
                   mock.patch.object(R, "heldout_cells", lambda run, tokens, fake: copy.deepcopy(self.cells))]
        if hasattr(R, "sealed_completion"):   # R2-AS4-S2 installed: S1 alone (= switch off, v2 test of byte-equality)
            patches.append(mock.patch.object(R, "sealed_completion", lambda run, c, t, cells, libs, per, *a: per))
        for p in patches:
            p.start()
        try:
            for tag, cand in ((CH, "champ"), (SE, "seed")):
                rows = R.do_eval(self.run_dir, cand, self.tmp, "heldout", tag, self.tmp / "scen.json", False)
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

    def put(self, cand, night, i, kind):
        """Night `night` of `cand`: cell i's lane row is the real producer's row of `kind`."""
        c = self.cells[i]
        row = real_row(self.tmp, c, kind)
        prev = self.edit.get((cand, night))
        self.edit[(cand, night)] = lambda rows, _p=prev: [row if (r["scenario"], r["rep"]) == (c["scenario"], c["rep"])
                                                          else r for r in (_p(rows) if _p else rows)]
        return row


class V3Duplicates(Base):
    """Astra point 2 / Fable fault 2: a non-leading night's extra or missing lane row is never erased by the merge."""

    def test_identical_duplicate_on_night_1_is_not_64_of_64(self):
        self.edit[("champ", 1)] = lambda rows: rows + [dict(rows[1])]    # 65 lane rows on night 1, the copy valid
        rows = self.run_final()
        line = self.seed_line()
        self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells; 1 duplicate row), ambiguous 1", line)
        self.assertIn("known: incomplete (47 of 48 paired static cells; 1 duplicate row)", line)
        self.assertIsNone(NUMHEAD.search(line))
        bad = [r for r in rows[CH] if not r["valid"]]
        self.assertEqual([(r["scenarioId"], r["rep"], r["metrics"]["quarantined"], r["metrics"]["invalid_class"])
                          for r in bad], [(self.cells[1]["scenario"], 1, "duplicate", "ambiguous")])
        self.assertIn("night(s) 1", bad[0]["metrics"]["invalid_reason"])

    def test_conflicting_copy_and_other_seed(self):
        self.edit[("seed", 2)] = lambda rows: rows + [{**rows[50], "seed": 1, "valid": False}]   # another seed, night 2
        self.run_final()
        self.assertIn("(63 of 64 paired cells; 1 conflicting row), ambiguous 1", self.seed_line())
        shutil.rmtree(self.run_dir); self.setUp()
        self.edit[("champ", 1)] = lambda rows: [{**r, "seed": 5} if i == 7 else r for i, r in enumerate(rows)]
        self.run_final()
        self.assertIn("(63 of 64 paired cells; 1 conflicting row), ambiguous 1", self.seed_line())

    def test_unknown_token_row_on_night_1_is_named(self):
        self.edit[("champ", 1)] = lambda rows: rows + [{**rows[0], "scenario": "H13-deadbeef"}]
        self.run_final()
        line = self.seed_line()
        self.assertIn("NOT ADOPTED: final incomplete (64 of 64 paired cells; 1 unexpected row)", line)
        self.assertIsNone(NUMHEAD.search(line))

    def test_missing_on_a_later_night_is_missing_apparatus(self):
        tok = self.cells[9]["scenario"]
        self.edit[("seed", 2)] = lambda rows: [r for r in rows if (r["scenario"], r["rep"]) != (tok, 1)]
        rows = self.run_final()
        self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells), apparatus |", self.seed_line())
        r = next(x for x in rows[SE] if (x["scenarioId"], x["rep"]) == (tok, 1))
        self.assertEqual((r["metrics"]["invalid_class"], r["metrics"]["lane_missing_nights"]), ("apparatus", [2]))

    def test_duplicate_on_night_0_still_one_duplicate(self):
        self.edit[("champ", 0)] = lambda rows: rows + [dict(rows[3])]
        self.run_final()
        self.assertIn("(63 of 64 paired cells; 1 duplicate row), ambiguous 1", self.seed_line())

    def test_clean_nights_unchanged(self):
        rows = self.run_final()
        self.assertNotIn("incomplete", self.seed_line())
        self.assertIsNotNone(NUMHEAD.search(self.seed_line()))
        self.assertTrue(all(r["valid"] and "quarantined" not in r["metrics"] for r in rows[CH] + rows[SE]))


class V3AtomicClass(Base):
    """Astra point 3 / Fable fault 1: one atomic reason, from the real producer, carried across the merge."""

    def test_real_producers_are_apparatus_on_the_row(self):
        for kind in ("slow", "stall", "scan", "infra"):
            row = real_row(self.tmp, self.cells[0], kind)
            self.assertFalse(row["valid"], kind)
            self.assertIn("; ", row["invalid_reason"], kind)              # the producer's own payload has "; "
            self.assertEqual(SC.row_class(row), "apparatus", (kind, row["invalid_reason"]))
            self.assertEqual(SC.atom_class(row["invalid_reason"]), "apparatus", kind)
        self.assertEqual(real_row(self.tmp, self.cells[0], "slow")["timed_out_cause"], "apparatus")
        self.assertTrue(real_row(self.tmp, self.cells[0], "scan")["invalid_reason"].startswith(
            "apparatus: blow-up check could not run: no server log in the episode dir; unreadable trace.json"))

    def test_each_producer_through_the_real_merge_is_apparatus(self):
        for kind in ("slow", "stall", "scan", "infra"):
            self.put("champ", 1, 0, kind)
            self.run_final()
            self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells), apparatus |", self.seed_line(), kind)
            shutil.rmtree(self.run_dir); self.setUp()

    def test_two_apparatus_nights_stay_apparatus(self):
        self.put("champ", 0, 0, "slow")
        self.put("champ", 2, 0, "scan")
        self.run_final()
        self.assertIn("final incomplete (63 of 64 paired cells), apparatus |", self.seed_line())

    def test_mixed_apparatus_and_ambiguous_nights_take_the_worst(self):
        self.put("champ", 0, 0, "stall")
        self.put("champ", 1, 0, "blowup")
        rows = self.run_final()
        self.assertIn("final incomplete (63 of 64 paired cells), ambiguous 1 |", self.seed_line())
        self.assertEqual(rows[CH][0]["metrics"]["invalid_class"], "ambiguous")

    def test_structural_cause_must_agree(self):
        row = real_row(self.tmp, self.cells[0], "slow")
        self.assertEqual(SC.row_class({**row, "timed_out_cause": "unattributed"}), "ambiguous")
        self.assertEqual(SC.row_class({**row, "timed_out_cause": None}), "ambiguous")

    def test_unknown_and_learner_possible_codes_stay_ambiguous(self):
        for why in ("infra: sim_blowup at 3.1 s (nan; policy precursor None): re-run once",
                    "infra: MalformedActions('nan'); retry", "brand-new code: x; y", "", None):
            self.assertEqual(SC.atom_class(why), "ambiguous", why)
        self.assertEqual(SC.row_class(real_row(self.tmp, self.cells[0], "blowup")), "ambiguous")


class V3ReportLine(Base):
    """Council question 4 (Astra disposition 4, Fable fault 3b): counts and classes only on an incomplete final."""

    def test_no_n_cell_value_on_the_stage_line(self):
        self.put("champ", 1, 0, "slow")
        rows = self.run_final()
        line = self.seed_line()
        self.assertNotIn("cell values cand", line)
        self.assertIsNone(re.search(r"\d\.\d", line.split("Era 2 O", 1)[1]), line)
        self.assertIn("known: incomplete (47 of 48 paired static cells), apparatus 1 (n-cell values withheld; NOT the "
                      "K (static known) level)", line)
        st = SC.pair(SC.manifest(self.exam, env={}), R.FT.tag_parts(self.exam, rows[CH]), R.FT.tag_parts(self.exam, rows[SE]))
        self.assertEqual((st["known"]["cand_partial_mean"], st["known"]["seed_partial_mean"]), (None, None))


class V3SealedFeed(unittest.TestCase):
    """Council question 1 (Neon's deciding vote; overseer: publish after the final commits). Fable's five checks."""

    def lane_run(self, sealed: bool, root: Path) -> dict:
        """One real stage/lanes.run_job (fake fleet + box ops): a cell invalid then retried, a valid cell."""
        t = TLN.LanesTest("test_invalid_retried_once_on_another_box")
        t.setUp()
        try:
            shutil.rmtree(t.tmp)
            t.tmp = root
            fleet = TLN.FakeFleet([TLN.box(1, 1), TLN.box(2, 1)])
            a, b = TLN.spec("nominal", 960000), TLN.spec("nominal", 960001, rep=1)
            ops = TLN.FakeOps(t.clock, {a["cell_key"]: [TLN.result(valid=False, why="infra: server did not start"),
                                                         TLN.result()], b["cell_key"]: [TLN.result(success=False)]})
            run = root / "run"
            job = t.job([a, b], split="heldout", phase="heldout")
            if sealed:
                job["sealed_feed"] = SC.sealed_feed(run)
            with mock.patch.object(lanes, "iso", lambda ts=None: "2026-12-07T00:00:00Z"):
                rows = lanes.run_job(job, fleet=fleet, ops=ops, sleep=t.tick, now=t.clock)
        finally:
            t.tmp = Path(tempfile.mkdtemp())
            t.tearDown()
        files = {str(p.relative_to(root / "out")): p.read_bytes() for p in sorted((root / "out").rglob("*")) if p.is_file()}
        ev = (run / "events.jsonl").read_text().splitlines()
        audit = (run / SC.AUDIT).read_bytes() if (run / SC.AUDIT).exists() else b""
        return {"rows": json.dumps(rows, sort_keys=True), "files": files, "events": ev, "audit": audit, "run": run}

    def test_lane_job_outputs_and_private_audit_are_byte_identical(self):
        base = Path(tempfile.mkdtemp(prefix="jh-feed-"))
        try:
            off = self.lane_run(False, base / "off")
            on = self.lane_run(True, base / "on")
            self.assertEqual(on["rows"], off["rows"])                        # check 3: the lane rows
            self.assertEqual(on["files"], off["files"])                      # check 3: result files, attempts, cache
            scored_off = [x for x in off["events"] if '"event": "shift-scored"' in x]
            self.assertEqual(len(scored_off), 3)                             # 2 attempts + 1: retries unchanged
            self.assertEqual(on["audit"], ("\n".join(scored_off) + "\n").encode())   # the raw audit = the old feed lines
            live = [json.loads(x) for x in on["events"]]
            for e in live:
                if e["event"] == "shift-scored":
                    self.assertNotIn("success", e); self.assertNotIn("strict", e)       # omitted, never null / false
                    self.assertTrue(e["outcome_withheld"].startswith("R2-AS4-S1 v3"))
            others_on = [x for x in on["events"] if '"event": "shift-scored"' not in x]
            others_off = [x for x in off["events"] if '"event": "shift-scored"' not in x]
            self.assertEqual(others_on, others_off)                          # every other event byte-identical
            redacted = [{k: v for k, v in json.loads(x).items() if k not in ("success", "strict")} for x in scored_off]
            self.assertEqual([{k: v for k, v in e.items() if k != "outcome_withheld"} for e in live
                              if e["event"] == "shift-scored"], redacted)   # only the two fields differ
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_published_only_after_final_json(self):
        base = Path(tempfile.mkdtemp(prefix="jh-feed-"))
        try:
            on = self.lane_run(True, base / "on")
            run = on["run"]
            with self.assertRaises(ValueError):
                SC.release_feed(run)                                         # before the final commits: refused
            self.assertFalse(any('"success"' in x for x in (run / "events.jsonl").read_text().splitlines()))
            (run / "final.json").write_text(json.dumps({"adopt": False}))
            rec = SC.release_feed(run)
            ev = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
            rel = [e for e in ev if e.get("released_after_final")]
            self.assertEqual(len(rel), 3)
            raw = [json.loads(x) for x in on["audit"].decode().splitlines()]
            self.assertEqual([{k: v for k, v in e.items() if k not in ("id", "released_after_final")} for e in rel],
                             [{k: v for k, v in e.items() if k != "id"} for e in raw])   # unchanged values, same ts
            self.assertEqual([e["id"] for e in rel], [e["id"] + ":released" for e in raw])
            self.assertEqual(rec["released"], 3)
            self.assertEqual(len(rec["audit_sha256"]), 64)
            self.assertTrue((run / SC.RELEASED).is_file())
            SC.release_feed(run)                                             # idempotent
            self.assertEqual(sum(1 for x in (run / "events.jsonl").read_text().splitlines()
                                 if "released_after_final" in x), 3)
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def job_of(self, exam: dict, split: str, tmp: Path) -> dict:
        """The lane job stage/round.py run_cells builds (real code; the compile and the lane job are stubbed)."""
        got = {}
        cells = [{"scenario": "H13-00000000", "rep": 0, "seed": 900000, "real_scenario": "P4a/nominal/reg"}]
        with mock.patch.object(R, "EXAM", exam), \
                mock.patch("stage.exam.compile_cells", lambda **kw: [lane_spec(cells[0])]), \
                mock.patch.object(R, "exam_hooks", lambda e, specs, **kw: specs), \
                mock.patch.object(lanes, "run_job", lambda job: got.setdefault("job", job) and []), \
                mock.patch.object(R, "boot_check", lambda job, rows: rows):
            R.run_cells(tmp, "c", split, split, cells, tmp / "lib", False, None, False, tmp / "out")
        return got["job"]

    def test_only_the_sealed_static_only_final_heldout_arm(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-feedjob-"))
        try:
            l13 = json.loads((REPO / "pack" / "exams" / "lineage-13.json").read_text())
            so = static_only_exam()
            self.assertEqual(self.job_of(so, "heldout", tmp)["sealed_feed"]["audit_path"], str(tmp / SC.AUDIT))
            for exam, split in ((so, "dev"), (so, "guard"), (l13, "heldout"), (l13, "dev")):   # check 1
                self.assertNotIn("sealed_feed", self.job_of(exam, split, tmp), (split, exam.get("dynamics_dropped")))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_no_code_reads_the_withheld_fields_back_from_the_feed(self):
        """Check 2: the in-repo readers of `shift-scored` (REVIEW.v3 lists them) read identity, validity, timing,
        boxes and error counts; none reads `success` or `strict` from an event."""
        readers = {"stage/round.py": ("wall_s",), "pack/diagnostics.py": ("jane_err", "jev_err", "jane_ok", "valid"),
                   "scripts/timing.py": (), "scripts/night_timing.py": ("invalid_reason",), "scripts/rehearse.py": (),
                   "scripts/night_reserve_report.py": ()}
        for f in readers:
            text = (REPO / f).read_text()
            for m in re.finditer(r"shift-scored", text):
                window = text[m.start(): m.start() + 600]
                self.assertIsNone(re.search(r"""\be(v)?\.get\(["'](success|strict)["']\)|\be(v)?\[["'](success|strict)["']\]""",
                                            window), f)

    def test_the_driver_releases_after_the_final(self):
        import importlib.util
        import sys
        sys.path.insert(0, str(REPO / "scripts"))
        try:
            spec = importlib.util.spec_from_file_location("lineages_sc3", REPO / "scripts" / "lineages.py")
            L = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(L)
        finally:
            sys.path.remove(str(REPO / "scripts"))
        tmp = Path(tempfile.mkdtemp(prefix="jh-feeddrv-"))
        try:
            self.assertIsNone(L.sealed_feed_release(tmp))                    # no audit: nothing
            (tmp / SC.AUDIT).parent.mkdir(parents=True)
            (tmp / SC.AUDIT).write_text(json.dumps({"id": "a:shift-scored", "event": "shift-scored", "success": True,
                                                    "strict": False, "ts": "t"}) + "\n")
            self.assertIn("error", L.sealed_feed_release(tmp))                # no final.json: reported, never raised
            (tmp / "final.json").write_text("{}")
            self.assertEqual(L.sealed_feed_release(tmp)["released"], 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
