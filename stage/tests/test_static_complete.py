"""R2-AS4-S1 (fallback B): one sealed static / first-time cell invalid or missing in the final of the static-only exam.

The defect (Part B `b4s`, c3f5fd36 and 24cd57ff): with the dynamics block dropped, an invalid sealed STATIC row was
dropped silently and the final was ADOPTED with no "incomplete". These tests inject the fault EARLY - into the rows
stage.round._do_eval returns, before do_eval tags parts (FT.tag_parts; tag_suite_parts on a dynamics exam), writes the
lineage.log report line or the `first-time` event, and before the JSON line the core reads - and check the stage's
report line and event. pack/test/static-complete.test.ts checks the core's final.json on the same rule.

Shapes: production (the repo's pinned public manifests: 12 x 4 = 48 static known, 38 x 6 = 228 first-time) and the
rehearsal sandbox (48 + 16, synthetic token files). Nothing here reads a sealed payload or the Vault.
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

from stage import round as R
from stage import staticcomplete as SC

REPO = Path(__file__).resolve().parents[2]
MARKER = "R2-FA3-7-A2 fallback B"
NUMHEAD = re.compile(r"Era 2 O [0-9]")
CH, SE = "final-champ-heldout", "final-seed-heldout"
APP = {"invalid_reason": "infra: lane server did not start"}   # an apparatus-class reason (v2 table)


def static_only_exam(**over) -> dict:
    """lineage 13's exam (era 2, frozen first-time block, static_heldout_ref-style token files) without the dynamics
    block and with fallback B's marker: the static-only shape of lineage 14 (exam/B/lineage-14.json keeps these keys)."""
    e = json.loads((REPO / "pack" / "exams" / "lineage-13.json").read_text())
    e.pop("dynamics", None)
    e["dynamics_dropped"] = MARKER
    e.update(over)
    return e


def tokens_of(path: str) -> tuple[list[str], int]:
    d = json.loads((REPO / path).read_text() if not Path(path).is_absolute() else Path(path).read_text())
    return d["tokens"], d["reps"]


def rows_for(exam: dict, score: float = 0.7) -> list[dict]:
    """A complete held-out arm as _do_eval returns it (no `part` yet): every (token, rep) once, valid."""
    out = []
    for f in (exam["heldout_tokens_file"], exam["first_time"]["heldout_tokens_file"]):
        toks, reps = tokens_of(f)
        for t in toks:
            for r in range(reps):
                out.append({"scenarioId": t, "rep": r, "runId": f"x:{t}#{r}", "score": score, "valid": True,
                            "metrics": {"attempts": 1}})
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-sc-"))
        self.run_dir = self.tmp / "lineage-14"
        (self.run_dir / "evals").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rehearsal_exam(self, ft_tokens: int = 4, ft_reps: int = 4) -> dict:
        """The Part B sandbox shape: 12 x 4 static known + 4 x 4 first-time (T9901), synthetic token files."""
        st = {"lineage": "13", "reps": 4, "tokens": [f"H13-{i:08x}" for i in range(12)]}
        ft = {"lineage": "13", "reps": ft_reps, "tokens": [f"F13-{0xa0 + i:08x}" for i in range(ft_tokens)]}
        (self.tmp / "s.tokens.json").write_text(json.dumps(st))
        (self.tmp / "f.ft-tokens.json").write_text(json.dumps(ft))
        e = static_only_exam(heldout_tokens_file=str(self.tmp / "s.tokens.json"))
        e["first_time"] = {**e["first_time"], "heldout_tokens_file": str(self.tmp / "f.ft-tokens.json"),
                           "heldout_reps": ft_reps}
        return e

    def final_arms(self, exam: dict, champ: list[dict], seed: list[dict]) -> tuple[list[str], list[dict]]:
        """Run the two final held-out arms through do_eval in the core's order (champion, then seed; the core writes
        RUN/evals/<tag>.json when an arm returns). The rows are injected where _do_eval returns them."""
        out = []
        env = {"JH_HELDOUT_TOKENS": "", "JH_FT_HELDOUT_TOKENS": ""}
        with mock.patch.object(R, "EXAM", exam), mock.patch.dict("os.environ", env):
            for tag, rows in ((CH, champ), (SE, seed)):
                with mock.patch.object(R, "_do_eval", lambda *a, _r=rows, **k: copy.deepcopy(_r)):
                    got = R.do_eval(self.run_dir, "c", self.tmp, "heldout", tag, self.tmp / "s.json", True)
                (self.run_dir / "evals" / f"{tag}.json").write_text(json.dumps(got))
                out.append(got)
        log = (self.run_dir / "lineage.log").read_text().splitlines()
        return log, out

    def events(self) -> list[dict]:
        p = self.run_dir / "events.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def arm_lines(self, log: list[str], tag: str) -> list[str]:
        return [x for x in log if f" {tag} (heldout" in x and "Era 2 O" in x]


class StaticIncompleteReportLine(Base):
    """One invalid / missing sealed cell, either arm, either part: the report line says incomplete, never a level."""

    def check_incomplete(self, log, part_label: str):
        seed_lines = self.arm_lines(log, SE)
        champ_lines = self.arm_lines(log, CH)
        self.assertEqual(len(seed_lines), 1, log)
        self.assertEqual(len(champ_lines), 1, log)
        for x in champ_lines + seed_lines:
            self.assertIsNone(NUMHEAD.search(x), x)            # no O level on fewer cells, on either arm's line
            self.assertIn("incomplete" if x in seed_lines else "Era 2 O", x)
        self.assertIn(part_label, seed_lines[0])
        self.assertRegex(seed_lines[0], r"Era 2 O NOT ADOPTED: final incomplete \(\d+ of \d+ paired cells\), apparatus \| ")
        self.assertIn("NOT the", seed_lines[0])                # the n-cell values are never called the level
        for ev in (e for e in self.events() if e.get("event") == "first-time" and e.get("split") == "heldout"):
            self.assertIsNone(ev["O"]); self.assertIsNone(ev["K"]); self.assertIsNone(ev["F"])
            self.assertIsNone(ev.get("era2"))

    def test_one_invalid_static_cell_champion_production_shape(self):
        e = static_only_exam()
        champ, seed = rows_for(e), rows_for(e, 0.6)
        champ[0] = {**champ[0], "valid": False, "score": 0.0, "metrics": APP}  # the first sealed static known cell (H13-, rep 0)
        log, _ = self.final_arms(e, champ, seed)
        self.check_incomplete(log, "known: incomplete (47 of 48 paired static cells)")
        self.assertIn("first_time: complete (228 of 228 paired first-time cells)", self.arm_lines(log, SE)[0])
        self.assertIn("final incomplete (275 of 276 paired cells), apparatus", self.arm_lines(log, SE)[0])

    def test_one_missing_static_cell_seed_rehearsal_shape(self):
        e = self.rehearsal_exam()
        champ, seed = rows_for(e), rows_for(e, 0.6)
        seed = seed[1:]                                         # the same first static cell absent on the seed arm
        log, _ = self.final_arms(e, champ, seed)
        self.check_incomplete(log, "known: incomplete (47 of 48 paired static cells)")
        self.assertIn("first_time: complete (16 of 16 paired first-time cells)", self.arm_lines(log, SE)[0])

    def test_invalid_champion_and_missing_seed_same_cell(self):
        e = self.rehearsal_exam()
        champ, seed = rows_for(e), rows_for(e, 0.6)
        champ[0] = {**champ[0], "valid": False, "metrics": APP}
        log, _ = self.final_arms(e, champ, seed[1:])
        self.check_incomplete(log, "known: incomplete (47 of 48 paired static cells)")

    def test_one_invalid_first_time_cell_seed_production_shape(self):
        e = static_only_exam()
        champ, seed = rows_for(e), rows_for(e, 0.6)
        i = next(k for k, r in enumerate(seed) if r["scenarioId"].startswith("F13-"))
        seed[i] = {**seed[i], "valid": False, "metrics": APP}
        log, _ = self.final_arms(e, champ, seed)
        self.check_incomplete(log, "first_time: incomplete (227 of 228 paired first-time cells)")
        self.assertIn("known: complete (48 of 48 paired static cells)", self.arm_lines(log, SE)[0])

    def test_one_missing_first_time_cell_champion_rehearsal_shape(self):
        e = self.rehearsal_exam()
        champ, seed = rows_for(e), rows_for(e, 0.6)
        champ = [r for r in champ if not (r["scenarioId"].startswith("F13-") and r["rep"] == 3)]   # 4 cells gone
        log, _ = self.final_arms(e, champ, seed)
        self.check_incomplete(log, "first_time: incomplete (12 of 16 paired first-time cells)")

    def test_whole_first_time_part_missing_is_not_48_of_48(self):
        """Astra: missing first-time cells are reported honestly, never as a misleading complete static line."""
        e = self.rehearsal_exam()
        champ = [r for r in rows_for(e) if r["scenarioId"].startswith("H13-")]
        log, _ = self.final_arms(e, champ, rows_for(e, 0.6))
        self.check_incomplete(log, "first_time: incomplete (0 of 16 paired first-time cells)")

    def test_champion_line_before_pairing_carries_no_level(self):
        e = self.rehearsal_exam()
        log, _ = self.final_arms(e, rows_for(e), rows_for(e, 0.6))
        ch = self.arm_lines(log, CH)
        self.assertEqual(len(ch), 2, log)                       # pending (no number), then the paired-complete line
        self.assertIn("pairing pending", ch[0])
        self.assertIsNone(NUMHEAD.search(ch[0]))
        self.assertIn("(heldout, paired complete with c): Era 2 O 0.700", ch[1])


class V2Duplicates(Base):
    """R2-AS4-S1 v2 (Astra): a duplicated (token, rep) is ambiguous on either arm, so it is never a valid pair."""

    def test_duplicate_static_cell_at_48_is_47_of_48(self):
        e = static_only_exam()
        champ, seed = rows_for(e), rows_for(e, 0.6)
        champ.append({**champ[0], "runId": "dup"})              # the first sealed static cell twice, both valid
        log, _ = self.final_arms(e, champ, seed)
        line = self.arm_lines(log, SE)[0]
        self.assertIn("NOT ADOPTED: final incomplete (275 of 276 paired cells; 1 duplicate row), ambiguous 1", line)
        self.assertIn("known: incomplete (47 of 48 paired static cells; 1 duplicate row)", line)
        self.assertIsNone(NUMHEAD.search(line))

    def test_duplicate_on_the_seed_arm_too(self):
        e = self.rehearsal_exam()
        champ, seed = rows_for(e), rows_for(e, 0.6)
        i = next(k for k, r in enumerate(seed) if r["scenarioId"].startswith("F13-"))
        seed.append({**seed[i], "score": 0.1})                  # the copy disagrees: which one counts is ambiguous
        log, _ = self.final_arms(e, champ, seed)
        self.assertIn("first_time: incomplete (15 of 16 paired first-time cells; 1 duplicate row)", self.arm_lines(log, SE)[0])

    def test_tiny_fixture_is_not_n_of_n(self):
        man = {"known": {"t": 2}, "first_time": {"f": 1}}
        rows = [{"scenarioId": "t", "rep": 0, "part": "known", "valid": True, "score": 0.5},
                {"scenarioId": "t", "rep": 1, "part": "known", "valid": True, "score": 0.5},
                {"scenarioId": "f", "rep": 0, "part": "first_time", "valid": True, "score": 0.5}]
        st = SC.pair(man, rows + [dict(rows[0])], rows)
        self.assertEqual((st["known"]["valid_paired_cells"], st["known"]["complete"]), (1, False))
        self.assertEqual(st["known"]["label"], "incomplete (1 of 2 paired static cells; 1 duplicate row)")
        self.assertEqual(SC.apparatus_label(st), "NOT ADOPTED: final incomplete (2 of 3 paired cells; 1 duplicate row), ambiguous 1")
        self.assertEqual(st["known"]["reasons"], ["candidate: duplicate row t#0"])
        three = SC.pair(man, rows + [dict(rows[0]), dict(rows[0])], rows)   # a third copy: still one reason, 1 of 2
        self.assertEqual((three["known"]["valid_paired_cells"], len(three["known"]["reasons"])), (1, 1))


class V2Classes(Base):
    """v2 (overseer ruling, Dec 7): each lost cell is counted under the class the frozen code gives its invalid_reason;
    "apparatus" alone only when every lost cell is apparatus-class. Unknown / missing reasons are ambiguous."""

    def one_invalid(self, reason):
        e = self.rehearsal_exam()
        champ, seed = rows_for(e), rows_for(e, 0.6)
        champ[0] = {**champ[0], "valid": False, "metrics": {} if reason is None else {"invalid_reason": reason}}
        log, _ = self.final_arms(e, champ, seed)
        return self.arm_lines(log, SE)[0]

    def test_apparatus_reason_keeps_the_v1_label(self):
        self.assertIn("final incomplete (63 of 64 paired cells), apparatus |", self.one_invalid("lost 3 times (box gone)"))

    def test_ambiguous_reasons_are_not_called_apparatus(self):
        for why in ("apparatus: physics blow-up", "apparatus: integrity: cap_intact false",
                    "timed out (unattributed; treated as apparatus): no clock", "no result (timeout or crash)",
                    "infra: sim_blowup at 3.1 s (nan; policy precursor None): re-run once", "brand-new future code", None):
            line = self.one_invalid(why)
            self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells), ambiguous 1 |", line, why)
            shutil.rmtree(self.run_dir); (self.run_dir / "evals").mkdir(parents=True)

    def test_reason_class_table(self):
        A, M = "apparatus", "ambiguous"
        for why, want in (("infra: crash on a lost connection (bridge/server)", A), ("apparatus: lane boot: paused", A),
                          ("apparatus: blow-up check could not run: no digest", A), ("jane unreachable: 2 realtime call(s)", A),
                          ("gpu kind: ran on 'L4'", A), ("gpu kind unavailable: no box", A), ("lost 3 times (spot)", A),
                          ("timed out (apparatus): server stall", A), ("stage start not satisfied", A),
                          ("deep_contact_jump: part/goal", A), ("setup: failed 3 times (x)", A),
                          ("server not on the authored GPU scene: cpu", A), ("bridge has c1 / bank [], spec says c2", A),
                          ("server /health has checkpoints [], spec says c2", A),
                          ("apparatus: physics blow-up", M), ("apparatus: cap over-turn: 61 deg", M),
                          ("timed out (unattributed; treated as apparatus): x", M), ("infra: MalformedActions", M),
                          ("no result (timeout or crash)", M), ("batch error: KeyError()", M), ("harness: hook raised", M),
                          ("tail cutoff: unfinished 1300 s after the rest of the job was done", M),
                          ("excluded by the scoring plan", M), ("instrument: x", M), ("apparatus: runner exited rc 1", M),
                          ("", M), (None, M), ("lost: spot reclaim", M),
                          ("infra: server did not start; apparatus: physics blow-up", M),
                          ("infra: server did not start; lost 2 times (x)", A)):
            self.assertEqual(SC.reason_class(why), want, why)


class V2ArmCompleteWithheld(Base):
    """R2-AS4-S1 v2: the REAL stage.round.arm emits `arm-complete` (with a success count) as soon as a lane job returns,
    i.e. before the completion step and the D27 merge. For a held-out arm of the static-only exam it carries no success
    count; every other arm and exam is unchanged."""

    def real_arm(self, exam, split):
        cells = [{"scenario": "P4a/nominal/reg", "rep": r, "seed": 900000 + r} for r in range(3)]
        with mock.patch.object(R, "EXAM", exam), mock.patch.dict("os.environ", {"JH_HELDOUT_TOKENS": "",
                                                                                 "JH_FT_HELDOUT_TOKENS": ""}):
            R.arm(self.run_dir, "c", CH if split == "heldout" else "dev-off", split, cells, self.tmp / "lib", False,
                  None, True, night=0)
        return [e for e in self.events() if e.get("event") == "arm-complete"]

    def test_sealed_static_only_heldout_arm_has_no_success_count(self):
        ev = self.real_arm(self.rehearsal_exam(), "heldout")
        self.assertEqual(len(ev), 1)
        self.assertIsNone(ev[0]["success"])
        self.assertEqual(ev[0]["success_withheld"], "R2-AS4-S1 sealed final")
        self.assertEqual((ev[0]["n"], ev[0]["valid"]), (3, 3))   # apparatus counts stay

    def test_other_exams_and_splits_unchanged(self):
        l13 = json.loads((REPO / "pack" / "exams" / "lineage-13.json").read_text())
        for exam, split in ((l13, "heldout"), (self.rehearsal_exam(), "dev")):
            shutil.rmtree(self.run_dir / "rounds", ignore_errors=True)
            (self.run_dir / "events.jsonl").unlink(missing_ok=True)
            ev = self.real_arm(exam, split)
            self.assertIsInstance(ev[0]["success"], int)
            self.assertNotIn("success_withheld", ev[0])


class StaticCompleteFinal(Base):
    def test_retried_then_valid_row_gives_a_complete_final(self):
        """A cell whose first attempt was apparatus-invalid and whose frozen lane retry (stage/lanes.py, max_attempts 2)
        came back valid is ONE valid row: the pairing is complete and the line is the plain Era-2 line."""
        from stage import lanes
        from stage.tests import test_lanes as TLN
        t = TLN.LanesTest("test_invalid_retried_once_on_another_box")
        t.setUp()
        try:
            fleet = TLN.FakeFleet([TLN.box(1, 1), TLN.box(2, 1)])
            c = TLN.spec("nominal", 960000)
            ops = TLN.FakeOps(t.clock, {c["cell_key"]: [TLN.result(valid=False, why="infra: server did not start"),
                                                         TLN.result()]})
            lane_rows = lanes.run_job(t.job([c]), fleet=fleet, ops=ops, sleep=t.tick, now=t.clock)
        finally:
            t.tearDown()
        self.assertEqual((lane_rows[0]["valid"], lane_rows[0]["attempts"], len(ops.launched)), (True, 2, 2))
        e = self.rehearsal_exam()
        champ, seed = rows_for(e), rows_for(e, 0.6)
        champ[0] = {**champ[0], "valid": lane_rows[0]["valid"], "metrics": {"attempts": lane_rows[0]["attempts"]}}
        log, _ = self.final_arms(e, champ, seed)
        se = self.arm_lines(log, SE)
        self.assertEqual(len(se), 1)
        self.assertNotIn("incomplete", "\n".join(log))
        self.assertIsNotNone(NUMHEAD.search(se[0]))             # complete: the level is printed, as before
        ev = [x for x in self.events() if x.get("event") == "first-time" and x.get("arm") == SE][-1]
        self.assertEqual(ev["sealed_static"], {"pending": False, "complete": True})
        self.assertIsNotNone(ev["O"])

    def test_retried_twice_invalid_stays_incomplete(self):
        e = self.rehearsal_exam()
        champ, seed = rows_for(e), rows_for(e, 0.6)
        champ[0] = {**champ[0], "valid": False, "metrics": {"attempts": 2, **APP}}
        log, _ = self.final_arms(e, champ, seed)
        self.assertIn("known: incomplete (47 of 48 paired static cells)", self.arm_lines(log, SE)[0])


class Manifest(unittest.TestCase):
    """The expected cells: derived from the pinned public manifests, never a constant; fail closed."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-scm-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_production_shape_48_and_228(self):
        from stage import staticcomplete as SC
        m = SC.manifest(static_only_exam(), env={})
        self.assertEqual({k: (len(v), sum(v.values())) for k, v in m.items()},
                         {"known": (12, 48), "first_time": (38, 228)})

    def test_other_exams_untouched(self):
        from stage import staticcomplete as SC
        for n in (10, 11, 12, 13):
            self.assertIsNone(SC.manifest(json.loads((REPO / "pack" / "exams" / f"lineage-{n}.json").read_text()), env={}))

    def test_fail_closed(self):
        from stage import staticcomplete as SC
        bad = []
        e = static_only_exam()
        bad.append({**e, "dynamics_dropped": "fallback B"})
        bad.append({**e, "dynamics": {"tasks": {}}})
        bad.append({**e, "heldout_tokens_file": str(self.tmp / "absent.json")})
        bad.append({**e, "reps": 3})
        bad.append({**e, "first_time": {**e["first_time"], "heldout_reps": 4}})
        (self.tmp / "empty.tokens.json").write_text(json.dumps({"tokens": [], "reps": 4}))
        bad.append({**e, "heldout_tokens_file": str(self.tmp / "empty.tokens.json")})
        (self.tmp / "dup.tokens.json").write_text(json.dumps({"tokens": ["H13-00000001"] * 2, "reps": 4}))
        bad.append({**e, "heldout_tokens_file": str(self.tmp / "dup.tokens.json")})
        (self.tmp / "x.tokens.json").write_text(json.dumps({"tokens": ["H13-00000001"], "reps": 4}))
        (self.tmp / "x.json").write_text(json.dumps({"n_cells": 48}))   # the sibling digest disagrees
        bad.append({**e, "heldout_tokens_file": str(self.tmp / "x.tokens.json")})
        ex = dict(e); ex.pop("first_time")
        bad.append(ex)
        for b in bad:
            with self.assertRaises(SC.SealedManifestError, msg=str({k: b.get(k) for k in ("dynamics_dropped", "reps")})):
                SC.manifest(b, env={})

    def test_uncountable_manifest_is_an_incomplete_line(self):
        e = static_only_exam(heldout_tokens_file=str(self.tmp / "absent.json"))
        run = self.tmp / "lineage-14"
        (run / "evals").mkdir(parents=True)
        with mock.patch.object(R, "EXAM", e), mock.patch.dict("os.environ", {"JH_HELDOUT_TOKENS": ""}), \
                mock.patch.object(R, "_do_eval", lambda *a, **k: rows_for(static_only_exam())):
            R.do_eval(run, "c", self.tmp, "heldout", SE, self.tmp / "s.json", True)
        line = (run / "lineage.log").read_text()
        self.assertIn("incomplete (sealed static manifest cannot be counted", line)
        self.assertIsNone(NUMHEAD.search(line))

    def test_python_and_pack_name_the_same_marker(self):
        from stage import staticcomplete as SC
        self.assertEqual(SC.MARKER, MARKER)
        self.assertIn(f'STATIC_ONLY_MARKER = "{MARKER}"', (REPO / "pack" / "pack.ts").read_text())
        l14 = REPO / "stage" / "l14static.py"   # fallback B piece B2, when installed
        if l14.exists():
            from stage import l14static
            self.assertEqual((l14static.MARKER_KEY, l14static.MARKER_VALUE), ("dynamics_dropped", SC.MARKER))


class DriverLines(unittest.TestCase):
    """scripts/lineages.py and scripts/era2.py read final.json's heldoutIncomplete: labels, never a level."""

    def test_driver_helpers(self):
        import importlib.util
        import sys
        sys.path.insert(0, str(REPO / "scripts"))
        try:
            spec = importlib.util.spec_from_file_location("lineages_sc", REPO / "scripts" / "lineages.py")
            L = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(L)
        finally:
            sys.path.remove(str(REPO / "scripts"))
        fin = {"adopt": False, "heldoutIncomplete": {"known": {"label": "incomplete (47 of 48 paired static cells)"}}}
        self.assertEqual(L.final_incomplete_labels(fin), {"known": "incomplete (47 of 48 paired static cells)"})
        self.assertEqual(L.final_incomplete_labels({"adopt": True}), {})
        cell = L.ft_heldout_cell({"f_heldout": None, "heldout_incomplete": {"first_time": "incomplete (227 of 228 "
                                                                            "paired first-time cells)"}}, "")
        self.assertEqual(cell, "incomplete (227 of 228 paired first-time cells)")
        fin2 = {**fin, "finalIncomplete": {"label": "NOT ADOPTED: final incomplete (275 of 276 paired cells), apparatus"},
                "criteria": {"heldout_score": {"pass": False, "detail": "OVERALL incomplete"}}}
        self.assertTrue(L.final_summary(fin2).startswith(
            "not adopted by the final: final_incomplete FAIL (NOT ADOPTED: final incomplete (275 of 276 paired cells), "
            "apparatus); heldout_score FAIL"))
        self.assertEqual(L.final_summary({"adopt": True, "criteria": {}}), "ADOPTED by the final: ")

    def test_era2_final_family_line_is_incomplete(self):
        import sys
        sys.path.insert(0, str(REPO / "scripts"))
        try:
            import era2 as E2
        finally:
            sys.path.remove(str(REPO / "scripts"))
        tmp = Path(tempfile.mkdtemp(prefix="jh-sce2-"))
        try:
            (tmp / "evals").mkdir()
            e = static_only_exam()
            rows = R.FT.tag_parts(e, rows_for(e))
            (tmp / "evals" / f"{CH}.json").write_text(json.dumps(rows))
            (tmp / "evals" / f"{SE}.json").write_text(json.dumps(rows[1:]))
            (tmp / "final.json").write_text(json.dumps({"adopt": False, "heldoutIncomplete": {
                "known": {"label": "incomplete (47 of 48 paired static cells)"}}}))
            ff = E2.final_families(tmp, e)
            line = E2.final_line(ff)
            self.assertIn("known: incomplete (47 of 48 paired static cells)", line)
            self.assertIsNone(re.search(r"O [0-9]", line), line)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
