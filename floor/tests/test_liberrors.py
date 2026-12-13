"""floor.liberrors (D56): the compiled library's error counter on the shift's record, the row, Jane's shift logs, the
rehearsal table and the dossier's inputs; a library without take_errors changes nothing anywhere."""
from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from floor.tests import fakes  # first: installs the crystal stub when physical-ai-lab is not importable
from floor.tests.fakes import FakeJev, FakeLib, build, failed_attempt
from floor import escalation as E
from floor import liberrors as LE

GEOM = "no straight-line path (descend to hover)"
SURE = {"action": "RETRY_STAGE", "p": 0.9}
SPEC = {"seed": 940101, "cell_key": "k", "jh": {"scenario": "P4a/nominal/reg", "rep": 0, "phase": "rehearse"}}


class CountingLib(FakeLib):
    """FakeLib plus jl-py's take_errors(): counts since the last call, then reset."""

    def __init__(self, errs=None, raise_=False, **kw):
        super().__init__(**kw)
        self.pending = dict(errs or {})
        self.raise_ = raise_
        self.taken = 0

    def take_errors(self):
        self.taken += 1
        if self.raise_:
            raise RuntimeError("counter gone")
        out, self.pending = self.pending, {}
        return out


class LibErrors(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._tmp.cleanup()

    def shift(self, make, lib):
        h, ctx, ex, _ = build(self._tmp.name, l2="off", make=make, lib=lib, jev=FakeJev(decide=SURE))
        acts = [h._decide(ex, {"success": False, "reason": GEOM}, failed_attempt(h, reason=GEOM)) for _ in range(2)]
        return h, acts, h.after_policy(ctx, ex, None)

    def test_take_errors_shapes(self):
        self.assertIsNone(LE.take_errors(FakeLib()))
        self.assertIsNone(LE.take_errors(None))
        self.assertEqual(LE.take_errors(CountingLib({"panic": 1, "checker_error": 3, "decode_error": 0})),
                         {"checker_error": 3, "panic": 1})
        self.assertEqual(LE.take_errors(CountingLib(raise_=True)), {"take_errors_failed": 1})
        self.assertEqual(LE.take_errors(CountingLib({"Bad Kind": 2, "panic": True, "x": -1, "ok_kind": 2})),
                         {"ok_kind": 2, "take_errors_failed": 1})

        class Odd:
            def take_errors(self):
                return [("panic", 1)]
        self.assertEqual(LE.take_errors(Odd()), {"take_errors_failed": 1})

    def test_without_take_errors_the_record_and_row_are_unchanged(self):
        h0, acts0, out0 = self.shift(E.make_hook, FakeLib())
        h1, acts1, out1 = self.shift(LE.make_hook, FakeLib())
        self.assertEqual(acts0, acts1)
        self.assertEqual(h0.calls, h1.calls)
        self.assertEqual(json.dumps(out0, sort_keys=True, default=str), json.dumps(out1, sort_keys=True, default=str))
        from stage.lanes import build_row
        r0 = build_row(SPEC, {"valid": True, "success": True, "hook_results": {"crystal": out0}}, {})
        r1 = build_row(SPEC, {"valid": True, "success": True, "hook_results": {"crystal": out1}}, {})
        self.assertEqual(r0, r1)
        self.assertFalse({"l1_errors", "l1_errors_total"} & set(r1))

    def test_with_take_errors_the_record_and_row_carry_it(self):
        lib = CountingLib({"checker_nonfinite": 2, "panic": 1})
        h, acts, out = self.shift(LE.make_hook, lib)
        _, acts0, out0 = self.shift(E.make_hook, CountingLib({"checker_nonfinite": 2, "panic": 1}))
        self.assertEqual(acts, acts0)   # counting never changes a decision
        self.assertEqual(out["l1_errors"], {"checker_nonfinite": 2, "panic": 1})
        self.assertEqual(out["l1_errors_total"], 3)
        self.assertEqual({k: v for k, v in out.items() if not k.startswith("l1_errors")},
                         {k: v for k, v in out0.items()})
        from stage.lanes import build_row
        row = build_row(SPEC, {"valid": True, "success": True, "hook_results": {"crystal": out}}, {})
        self.assertEqual((row["l1_errors"], row["l1_errors_total"]), ({"checker_nonfinite": 2, "panic": 1}, 3))
        bad = build_row(SPEC, {"valid": False, "hook_results": {"crystal": out}}, {})
        self.assertEqual(bad["l1_errors_total"], 3)   # counted on an invalid shift too: errors are never hidden
        clean = self.shift(LE.make_hook, CountingLib({}))[2]
        self.assertEqual((clean["l1_errors"], clean["l1_errors_total"]), ({}, 0))

    def test_exam_hooks_swap_only_with_the_key(self):
        from stage import round as RD
        from stage.exam import HOOK
        specs = [{"task": "P4a", "hooks": [HOOK]}]
        self.assertEqual(RD.exam_hooks({}, specs), specs)
        self.assertEqual(RD.exam_hooks({"escalation_triggers": ["repeat_family"]}, specs)[0]["hooks"], [RD.REPEAT_HOOK])
        for ex in ({"night": {"library": {"lang": "rust"}}},
                   {"escalation_triggers": ["repeat_family"], "night": {"library": {"lang": "rust"}}}):
            self.assertEqual(RD.exam_hooks(ex, specs)[0]["hooks"], [RD.LIBERR_HOOK])
        from stage import box as B
        self.assertEqual(B.job_mods({"cells": [{"hooks": [RD.LIBERR_HOOK]}]}), ["floor.liberrors"])


class Reports(unittest.TestCase):
    """Jane's shift logs (order.json, index.md, digest.md) and the rehearsal table show the totals per shift; without a
    count they are byte-identical."""

    def _shift(self, root: Path, name: str, seed: int, crystal: dict) -> None:
        d = root / name
        d.mkdir(parents=True)
        res = {"valid": True, "success": True, "success_robot": True, "seed": seed, "task": "P4a",
               "hook_results": {"crystal": {"llm_calls": 0, "attempts": [], "library": "r2", **crystal}}}
        (d / "result.json").write_text(json.dumps(res))
        (d / "spec.json").write_text(json.dumps({"floor": {"cell_seed": seed, "scenario": "P4a/nominal/reg"}}))

    def _logs(self, crystals: list[dict]) -> Path:
        from veil.logs import VeilWriter, WorkOrderMap, build_shiftlogs
        tmp = Path(tempfile.mkdtemp(prefix="jh-liberr-"))
        for i, c in enumerate(crystals):
            self._shift(tmp / "shifts", f"s{i}", 940101 + i, c)
        w = VeilWriter(tmp / "work")
        build_shiftlogs([tmp / "shifts"], w, WorkOrderMap(tmp / "wo.json"), day=dt.date(2026, 11, 18))
        return tmp

    def test_shift_logs(self):
        import shutil
        plain = self._logs([{}, {}])
        counted = self._logs([{"l1_errors": {"panic": 2, "checker_error": 1}, "l1_errors_total": 3},
                              {"l1_errors": {}, "l1_errors_total": 0}])
        try:
            p_idx = (plain / "work" / "shiftlogs" / "index.md").read_text()
            c_idx = (counted / "work" / "shiftlogs" / "index.md").read_text()
            self.assertNotIn("library errors", p_idx)
            self.assertNotIn("library errors", (plain / "work" / "shiftlogs" / "digest.md").read_text())
            orders = sorted((plain / "work" / "shiftlogs").glob("*/order.json"))
            self.assertTrue(orders)
            self.assertTrue(all("library_errors" not in json.loads(p.read_text()) for p in orders))
            self.assertIn("library errors (calls the library absorbed and counted instead of answering): 3 over 2 orders: "
                          "checker_error 1, panic 2", c_idx)
            self.assertIn("| library errors |", c_idx)
            self.assertIn("library errors", (counted / "work" / "shiftlogs" / "digest.md").read_text())
            got = sorted(json.loads(p.read_text())["library_errors"]["total"]
                         for p in (counted / "work" / "shiftlogs").glob("*/order.json"))
            self.assertEqual(got, [0, 3])
        finally:
            shutil.rmtree(plain)
            shutil.rmtree(counted)

    def test_rehearsal_table(self):
        from night import spool as SP
        rows = {"new": [{"seed": 1, "l1_errors": {"panic": 1}, "l1_errors_total": 1},
                        {"seed": 2, "l1_errors": {}, "l1_errors_total": 0}],
                "old": [{"seed": 1}, {"seed": 2}]}
        e = SP.errors_score(rows)
        self.assertEqual(e, {"new": {"shifts": 2, "total": 1, "per_shift": 0.5, "by_kind": {"panic": 1}}})
        line = SP.error_lines(e)[0]
        self.assertIn("new 0.50 (1 over 2 orders: panic 1); current not counted", line)
        self.assertIsNone(SP.errors_score({"new": [{"seed": 1}], "old": [{"seed": 1}]}))
        self.assertEqual(SP.error_lines(None), [])


if __name__ == "__main__":
    unittest.main()
