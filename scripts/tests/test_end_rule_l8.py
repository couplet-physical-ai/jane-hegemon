"""D99 step 1: lineage 8 (an Era-1 exam, no `era2_step` key) ends by a FILE rule driver/end-rule-lineage-8.json with
`"mode": "era2-step"` at the first generation verdict after the step-1 exam is ready, promoted or not, and lineage 9
seeds from lineage 8's champion and its first shipped night library, adopted or not (scripts/lineages.py
Driver.end_rule -> end_rule_retained -> end). Both cases end to end on the driver's own code:

- gen 1 retains: the rule fires at the verdict (override for lineage 9 = the champion's round's input library, no night
  shipped; END-REQUEST; the unit stopped); end() then records "not adopted", no final (the held-out stays sealed);
- gen 1 promotes: the rule waits until state.json names the winner, then fires (override = the winner's first night
  that shipped a new library); end() starts the FINAL (lineage.sh final 8) after the unit stop and before any boundary;
  ended.json is written only once final.json exists, adopted exactly as the final's normal test says (adopt true or
  false); the override seeds lineage 9 either way;
- `"mode": "retained"` instead would NOT end lineage 8 on a promotion (D84 semantics), so it is not D99's rule;
- the rule fires once, and only from gen `gen`'s record.json on: a file whose gen already has a verdict fires at the
  next tick (write `gen` = the first generation whose verdict has not landed yet).

    JH_ROOT=/tmp/jh-ci-sim timeout 600 python3 -m unittest scripts.tests.test_end_rule_l8
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from scripts.tests import test_lineages as TL
from scripts.tests.test_lineages import L

REPO = Path(__file__).resolve().parents[2]
EXAM8 = json.loads((REPO / "pack/exams/lineage-8.json").read_text())
RULE8 = {"gen": 1, "mode": "era2-step",
         "note": "D99 step 1: lineage 8 ends at gen 1's verdict, promoted (final runs) or not; lineage 9 seeds from its "
                 "champion and its first shipped night library, adopted or not"}
FILES = {"skills/realtime/SKILL.md": "rt\n", "skills/crystallizer/SKILL.md": "---\nlibrary: rust\n---\nc\n",
         "skills/crystallizer/recipe.json": "{}", "settings.json": "{}"}


class Lineage8EndRule(TL.World_):
    def setUp(self):
        super().setUp()
        self.stops = []
        orig = self.w.sh

        def sh(cmd, timeout, cwd=None, env=None, mutating=True):
            if cmd[:3] == ["systemctl", "--user", "stop"]:
                self.stops.append(cmd[3])
                self.w.active.discard(cmd[3] + ".service")
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return orig(cmd, timeout, cwd, env, mutating)
        self.w.sh = sh
        self.run8 = self.runs / "lineage-8"
        (self.run8 / "gens" / "gen-1").mkdir(parents=True)
        libs = self.tmp / "libs8"
        self.lib_in, self.n0, self.n1 = libs / "seed", libs / "g1.n0", libs / "g1.n1"
        for i, lb in enumerate((self.lib_in, self.n1)):
            (lb / "library").mkdir(parents=True)
            (lb / "library" / "build.json").write_text(json.dumps({"v": i}))
        self.n0.mkdir(parents=True)   # night 0 of the winner: a copy of its input (did not ship)
        (self.n0 / "library").mkdir()
        (self.n0 / "library" / "build.json").write_text(json.dumps({"v": 0}))
        # the seed round: its nights shipped nothing (as lineage 8's gen 0: every output = 21ad94f6 = the input)
        for cid, outs in (("g0-jane-harness-seed", [str(self.lib_in), str(self.lib_in)]),
                          ("g1-win", [str(self.n0), str(self.n1)])):
            rd = self.run8 / "rounds" / cid
            rd.mkdir(parents=True)
            (rd / "round.json").write_text(json.dumps({"library_in": str(self.lib_in), "library_outs": outs}))
        (self.live / "pack/exams").mkdir(parents=True, exist_ok=True)
        (self.live / "pack/exams/lineage-8.json").write_text(json.dumps(EXAM8))   # Era 1: no era2_step key
        L.DRIVER_DIR.mkdir(parents=True, exist_ok=True)
        (L.DRIVER_DIR / "end-rule-lineage-8.json").write_text(json.dumps(RULE8))

    def state(self, champ: str, promotions=()):
        st = {"gen": 1, "examDigest": "d87bbb958f745d2d", "promotions": list(promotions), "streak": 0,
              "seed": {"id": "g0-jane-harness-seed", "files": FILES},
              "champion": {"id": champ, "label": "c", "files": FILES}}
        (self.run8 / "state.json").write_text(json.dumps(st))

    def verdict(self, winner=None):
        (self.run8 / "gens" / "gen-1" / "record.json").write_text(json.dumps({"gen": 1, "winner": winner}))

    def test_era1_exam_has_no_step_key_so_the_file_decides(self):
        self.assertNotIn("era2_step", EXAM8)
        self.assertIsNone(E2.step_rule(EXAM8))
        self.state("g0-jane-harness-seed")
        self.assertIsNone(self.d.end_rule(8, {}, "jane-lineage-8"))   # no verdict yet: nothing
        self.assertEqual(self.stops, [])

    def test_gen1_retained_ends_without_final_not_adopted(self):
        self.state("g0-jane-harness-seed")
        self.verdict(None)
        d = {}
        self.w.active.add("jane-lineage-8.service")
        out = self.d.end_rule(8, d, "jane-lineage-8")
        self.assertIn("D99 era-2 step end rule fired at gen 1", out)
        self.assertEqual(self.stops, ["jane-lineage-8"])
        ov = json.loads(L.override_path(9).read_text())
        self.assertEqual(ov["library"], str(self.lib_in))   # no night shipped: the round's input library (= the seed)
        self.assertIn("retained", ov["desc"])
        self.assertNotIn("the final runs", ov["desc"])
        self.assertTrue((self.run8 / "END-REQUEST").exists())
        self.assertIsNone(self.d.end_rule(8, d, "jane-lineage-8"))   # fires once
        # the next tick: the unit is gone, END-REQUEST -> end(): no promotion, no final, not adopted
        res = self.d.end(8, "operator: " + (self.run8 / "END-REQUEST").read_text().strip())
        self.assertEqual(res, "lineage 8: ended")
        self.assertNotIn(("lineage.sh", "final", "8"), self.w.calls)
        ended = json.loads((self.run8 / "ended.json").read_text())
        self.assertFalse(ended["adopted"])
        self.assertIn("no final, the held-out stays sealed", ended["final"])
        self.assertFalse((self.run8 / "END-REQUEST").exists())

    def test_gen1_promoted_ends_runs_the_final_then_adopts_by_the_final(self):
        for adopt in (True, False):
            with self.subTest(adopt=adopt):
                for p in ("ended.json", "final.json", "END-REQUEST", "driver.json"):
                    (self.run8 / p).unlink(missing_ok=True)
                L.override_path(9).unlink(missing_ok=True)
                self.w.calls.clear()
                self.stops.clear()
                self.state("g0-jane-harness-seed", promotions=["g1-win"])
                self.verdict("g1-win")
                d = {}
                self.assertIsNone(self.d.end_rule(8, d, "jane-lineage-8"))   # state lags the verdict: wait
                self.assertEqual(self.stops, [])
                self.state("g1-win", promotions=["g1-win"])
                out = self.d.end_rule(8, d, "jane-lineage-8")
                self.assertIn("fired", out)
                self.assertEqual(self.stops, ["jane-lineage-8"])   # the unit stops first (gen 2's draft voided)
                ov = json.loads(L.override_path(9).read_text())
                self.assertEqual(ov["library"], str(self.n1))   # the winner's first night that shipped a new library
                self.assertIn("promoted", ov["desc"])
                self.assertIn("the final runs", ov["desc"])
                self.assertEqual(set(ov), L.OVERRIDE_FIELDS)
                self.assertEqual(ov["requires_exam_key"], L.RUST_KEY if L.is_rust_library(self.n1) else "era")
                # next tick: a promotion and no final.json -> the FINAL starts; no ended.json, no boundary yet
                res = self.d.end(8, "operator: D99 era-2 step end rule")
                self.assertEqual(res, "lineage 8: final started")
                self.assertIn(("lineage.sh", "final", "8"), self.w.calls)
                self.assertFalse((self.run8 / "ended.json").exists())
                # the final finished: adopted exactly as its normal test says
                (self.run8 / "final.json").write_text(json.dumps({"adopt": adopt, "criteria": {
                    "held-out": {"pass": adopt, "detail": "x"}}}))
                self.w.active.discard("jane-lineage-8-final.service")
                res = self.d.end(8, "operator: D99 era-2 step end rule")
                self.assertEqual(res, "lineage 8: ended")
                ended = json.loads((self.run8 / "ended.json").read_text())
                self.assertEqual(ended["adopted"], adopt)
                self.assertEqual(ended["promotions"], ["g1-win"])
                self.assertEqual(ended["champion"], "g1-win")
                self.assertTrue(L.override_path(9).exists())   # lineage 9 seeds from it, adopted or not

    def test_mode_retained_would_not_end_on_a_promotion(self):
        (L.DRIVER_DIR / "end-rule-lineage-8.json").write_text(json.dumps({**RULE8, "mode": "retained"}))
        self.state("g1-win", promotions=["g1-win"])
        self.verdict("g1-win")
        d = {}
        self.assertIsNone(self.d.end_rule(8, d, "jane-lineage-8"))
        self.assertIn("continues", d["end_rule"]["result"])
        self.assertEqual(self.stops, [])
        self.assertFalse(L.override_path(9).exists())

    def test_the_override_is_valid_for_the_era2_step_exam(self):
        self.state("g0-jane-harness-seed")
        self.verdict(None)
        self.d.end_rule(8, {}, "jane-lineage-8")
        exam9 = {**json.loads(json.dumps(EXAM8)), "era": 2, "families": [0, 1, 7],
                 "era2_step": {"n": 1, "end_after_gen": 1}}
        ov = self.d.read_override(9, exam9)
        self.assertEqual([r for r in ov["reasons"] if "requires" in r or "does not carry" in r], [])


class EraMarker(TL.World_):
    """D99: lineage 9 (the first era-2 exam) places the lifetime chart's `era-2` marker at its gen 0, once; an Era-1
    lineage or a second era-2 lineage writes none."""

    def setUp(self):
        super().setUp()
        (self.live / "pack/exams").mkdir(parents=True, exist_ok=True)
        (self.live / "pack/exams/lineage-8.json").write_text(json.dumps(EXAM8))
        (self.live / "pack/exams/lineage-9.json").write_text(json.dumps(
            {**EXAM8, "era": 2, "families": [0, 1, 3, 7], "era2_step": {"n": 1, "end_after_gen": 1}}))
        (self.live / "pack/exams/lineage-10.json").write_text(json.dumps(
            {**EXAM8, "era": 2, "families": [0, 1, 3, 7, 8], "era2_step": {"n": 2, "end_after_gen": 1}}))

    def marks(self, n):
        p = self.runs / f"lineage-{n}" / "events.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def test_first_era2_lineage_places_the_marker_once(self):
        (self.runs / "lineage-9").mkdir(parents=True, exist_ok=True)
        self.d.era_marker(9, "0123456789abcdef")
        self.d.era_marker(9, "0123456789abcdef")
        ev = [e for e in self.marks(9) if e["event"] == "lifetime-marker"]
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["marker"], ev[0]["lineage"], ev[0]["gen"]), ("era-2", "lineage-9", 0))
        self.assertIn("not Jane inventing the motion", ev[0]["detail"])
        self.assertEqual(ev[0]["refs"], ["D99"])

    def test_no_marker_for_era1_or_a_later_era2_lineage(self):
        for n in (8, 10):
            (self.runs / f"lineage-{n}").mkdir(parents=True, exist_ok=True)
            self.d.era_marker(n, "0123456789abcdef")
            self.assertEqual([e for e in self.marks(n) if e["event"] == "lifetime-marker"], [])

    def test_a_broken_exam_never_blocks(self):
        (self.live / "pack/exams/lineage-9.json").write_text("{not json")
        (self.runs / "lineage-9").mkdir(parents=True, exist_ok=True)
        self.d.era_marker(9, "x")   # no exception
        self.assertEqual(self.marks(9), [])


E2 = L._e2mod()
