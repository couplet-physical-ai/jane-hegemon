"""floor/escalation.py (D32): the repeat-failure-family trigger asks Jane even when Jev is confident; off by default;
max_calls_per_shift holds; with the setting off the subclass behaves exactly like floor.hook."""
from __future__ import annotations

import json
import tempfile
import unittest

from floor.tests import fakes  # first: installs the crystal stub when physical-ai-lab is not importable
from floor.tests.fakes import FakeGateway, FakeJev, FakeLib, build, failed_attempt
from floor import escalation as E
from veil.core import lint

SURE = ("RETRY_STAGE", {"RETRY_STAGE": 0.87, "REGRASP": 0.1})
GEOM = "no collision-free grasp found for the ball (clearance 4.2 mm)"


class Repeat(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._tmp.cleanup()

    def run_shift(self, after=None, reasons=(GEOM, GEOM.replace("4.2", "3.9")), make=E.make_hook, **kw):
        settings = dict(fakes.SETTINGS, **({} if after is None else {"repeat_family_after": after}), **kw)
        h, ctx, ex, bench = build(self._tmp.name, jev=FakeJev(decide=SURE), settings=settings, make=make)
        acts = []
        for r in reasons:
            att = failed_attempt(h, reason=r)
            acts.append(h._decide(ex, {"success": False, "reason": r}, att))
        return h, acts

    def test_repeat_family_at_attempt_2_escalates_with_jev_confident(self):
        h, acts = self.run_shift(after=2)
        self.assertEqual([(a["action"], a["src"]) for a in acts], [("RETRY_STAGE", "l2"), ("REGRASP", "l2j")])
        self.assertEqual(acts[1]["jev"], {"action": "RETRY_STAGE", "p": 0.87})
        rec = h.calls[-1]
        self.assertEqual((rec["src"], rec["trigger"], rec["choice"], rec["asked_after"]), ("l2j", "repeat", "REGRASP", "l2"))
        req = h.rt.gw.requests
        self.assertEqual(len(req), 1)
        self.assertIn("the same failure came back on attempt 2", req[0]["text"])
        self.assertEqual(lint(req[0]["text"]), [])

    def test_off_by_default(self):
        for after in (None, 0):
            h, acts = self.run_shift(after=after)
            self.assertEqual([a["src"] for a in acts], ["l2", "l2"])
            self.assertEqual(h.rt.gw.requests, [])

    def test_different_family_or_too_early(self):
        h, acts = self.run_shift(after=2, reasons=(GEOM, "the ball slipped out of the grip during the lift"))
        self.assertEqual([a["src"] for a in acts], ["l2", "l2"])
        h, acts = self.run_shift(after=3)
        self.assertEqual([a["src"] for a in acts], ["l2", "l2"])
        h, acts = self.run_shift(after=3, reasons=(GEOM, GEOM, GEOM))
        self.assertEqual([a["src"] for a in acts], ["l2", "l2", "l2j"])

    def test_max_calls_cap_holds(self):
        h, acts = self.run_shift(after=2, reasons=(GEOM,) * 4, max_calls_per_shift=1)
        self.assertEqual([a["src"] for a in acts], ["l2", "l2j", "l2", "l2"])
        self.assertEqual(len(h.rt.gw.requests), 1)
        self.assertEqual(h.rt.skips["budget"], 2)

    def test_jev_trigger_first_no_double_ask(self):
        h, ctx, ex, bench = build(self._tmp.name, jev=FakeJev(decide=("GIVE_UP", {"GIVE_UP": 0.9, "RETRY_STAGE": 0.1})),
                                  settings=dict(fakes.SETTINGS, repeat_family_after=2), make=E.make_hook)
        for _ in range(2):
            att = failed_attempt(h, reason=GEOM)
            h._decide(ex, {"success": False}, att)
        self.assertEqual([r["trigger"] for r in h.jane_records], ["give_up", "give_up"])
        # trigger on: Jev's own triggers also say which answer Jane was asked after (the night aligns on it)
        self.assertEqual([r["asked_after"] for r in h.jane_records], ["l2", "l2"])

    def test_l2_off_never_asks(self):
        h, ctx, ex, bench = build(self._tmp.name, l2="off", settings=dict(fakes.SETTINGS, repeat_family_after=2),
                                  make=E.make_hook)
        for _ in range(2):
            att = failed_attempt(h, reason=GEOM)
            self.assertEqual(h._decide(ex, {"success": False}, att)["src"], "l1")
        self.assertIsNone(h.rt)

    def test_off_is_floor_hook_exactly(self):
        """Lineage-2 settings (no key, or 0): the subclass's shift record equals floor.hook's (calls, attempts, Jane),
        whether Jev or the fast layer answers."""
        from floor import hook as H
        for after in (None, 0):
            outs = []
            for make in (H.make_hook, E.make_hook):
                for jev, lib in ((SURE, None), (("GIVE_UP", {"GIVE_UP": 0.9, "RETRY_STAGE": 0.1}), None),
                                 (SURE, "l1")):
                    settings = dict(fakes.SETTINGS, **({} if after is None else {"repeat_family_after": after}))
                    with tempfile.TemporaryDirectory() as d:
                        lb = FakeLib() if lib else None
                        h, ctx, ex, bench = build(d, jev=FakeJev(decide=jev), make=make, lib=lb, settings=settings)
                        acts = []
                        for r in (GEOM, GEOM, GEOM):
                            att = failed_attempt(h, reason=r)
                            acts.append(h._decide(ex, {"success": False, "reason": r}, att))
                            h._back_off(ex)
                        out = h.after_policy(ctx, ex, None)
                        for c in h.calls:   # the real L1 timings are wall-clock (perf_counter): not part of the record
                            if c.get("src") == "l1":
                                c["latency_ms"] = 0
                        # D43's would-defer tally is additive accounting of the subclass (tested in WouldDefer)
                        for k in ("l1_ms_p50", "l1_ms_p95", "l1_answers", "l1_unsure", "l1_none", "l1_kinds"):
                            out.pop(k, None)
                        outs.append(json.dumps([acts, h.calls, h.rt.gw.requests, out, ex.t, h.attempts,
                                                lb.ran if lb else None], default=str, sort_keys=True)
                                    .replace(d, "<out>"))
            self.assertEqual(outs[:3], outs[3:])

    def test_trigger_unit(self):
        a = lambda n, r, ok=False: {"n": n, "reason": r, "success": ok}  # noqa: E731
        s = {"repeat_family_after": 2}
        self.assertEqual(E.repeat_trigger(s, [a(1, "gap 4 mm"), a(2, "gap 7 mm")]), "repeat")
        self.assertIsNone(E.repeat_trigger(s, [a(1, "gap 4 mm")]))
        self.assertIsNone(E.repeat_trigger({}, [a(1, "x"), a(2, "x")]))
        self.assertIsNone(E.repeat_trigger({"repeat_family_after": "bad"}, [a(1, "x"), a(2, "x")]))


class RepeatL1(unittest.TestCase):
    """D36: the repeat trigger also covers decisions the fast layer (L1, the library) settles while L2 is on."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._tmp.cleanup()

    def run_shift(self, after=2, reasons=(GEOM, GEOM.replace("4.2", "3.9")), lib=None, gateway=None, back_off=False,
                  **kw):
        settings = dict(fakes.SETTINGS, **({} if after is None else {"repeat_family_after": after}),
                        **{k: v for k, v in kw.items() if k in fakes.SETTINGS})
        rest = {k: v for k, v in kw.items() if k not in fakes.SETTINGS}
        self.lib = lib or FakeLib()
        self.jev = FakeJev(decide=SURE)
        h, ctx, ex, bench = build(self._tmp.name, jev=self.jev, settings=settings, make=E.make_hook, lib=self.lib,
                                  gateway=gateway, **rest)
        acts = []
        for r in reasons:
            att = failed_attempt(h, reason=r)
            acts.append(h._decide(ex, {"success": False, "reason": r}, att))
            att["jev_next"] = acts[-1]   # as JevSupervisor's attempt loop does
            if back_off:
                h._back_off(ex)
        self.ctx, self.ex = ctx, ex
        return h, acts

    def test_l1_confident_repeat_at_attempt_2_asks_jane(self):
        h, acts = self.run_shift()
        self.assertEqual([(a["action"], a["src"]) for a in acts], [("RETRY_STAGE", "l1"), ("REGRASP", "l2j")])
        self.assertEqual(acts[1]["l1"], {"action": "RETRY_STAGE", "reflex": "r9:approach:sweep"})
        self.assertIsNone(acts[1]["reflex"])                        # L1's recovery is not the step taken
        self.assertEqual(self.jev.n["decide"], 0)                    # Jev was never asked
        rec = h.calls[-1]
        self.assertEqual((rec["kind"], rec["src"], rec["trigger"], rec["asked_after"], rec["choice"]),
                         ("decide", "l2j", "repeat", "l1", "REGRASP"))
        self.assertEqual(rec["l1"], {"action": "RETRY_STAGE", "reflex": "r9:approach:sweep"})
        self.assertNotIn("jev", rec)
        self.assertEqual([c["src"] for c in h.calls if c["kind"] == "decide"], ["l1", "l1", "l2j"])
        req = h.rt.gw.requests
        self.assertEqual(len(req), 1)
        text = req[0]["text"]
        self.assertIn("needs the next step: the same failure came back on attempt 2, though the robot's own routine "
                      "still suggests a step.", text)
        state = json.loads(text.split("\n\n")[1])
        self.assertNotIn("jev", state)
        self.assertEqual(state["fast_layer"], {"answer": "RETRY_STAGE", "recovery": "r9:approach:sweep", "confident": True})
        self.assertEqual([x.get("chosen_by") for x in state["history"]], ["the fast layer"])
        self.assertEqual(lint(text), [])
        ev = [e for e in h.events if e.get("src") == "l2j"]
        self.assertEqual([(e["trigger"], e["asked_after"], e["l1"]) for e in ev], [("repeat", "l1", "RETRY_STAGE")])

    def test_pending_reflex_cleared_when_jane_overrides(self):
        lib = FakeLib(run=True, pre=True, skip_back_off=True)
        h, acts = self.run_shift(lib=lib, back_off=True)
        self.assertEqual([a["src"] for a in acts], ["l1", "l2j"])
        # attempt 1 (no Jane): pre before, recovery after the back-off. Attempt 2: pre already ran before Jane was asked
        # (it cannot be undone, its record stays), the recovery and skip_back_off were dropped: a plain back-off.
        self.assertEqual(lib.ran, [("pre", 1), ("run", 1), ("pre", 2)])
        self.assertEqual(h.attempts[1]["reflex_pre"], {"plan": "lift"})
        self.assertNotIn("reflex_run", h.attempts[1])
        self.assertIsNone(h._pending_reflex)
        self.assertFalse(h._skip_back_off)
        if not fakes.REAL:
            self.assertEqual(h.back_offs, 1)                         # attempt 1 skipped it, attempt 2 backed off
        else:
            self.assertEqual(["back_off" in a for a in h.attempts], [False, True])

    def test_pending_reflex_kept_when_jane_agrees(self):
        lib = FakeLib(run=True, skip_back_off=True)
        h, acts = self.run_shift(lib=lib, gateway=FakeGateway(reply='{"action": "RETRY_STAGE", "why": "the ball is '
                                                                     'in the dish and nothing is in the way"}'))
        self.assertEqual((acts[1]["action"], acts[1]["src"], acts[1]["reflex"]), ("RETRY_STAGE", "l2j", "r9:approach:sweep"))
        self.assertIsNotNone(h._pending_reflex)
        self.assertTrue(h._skip_back_off)
        h._back_off(self.ex)
        self.assertEqual(lib.ran, [("run", 2)])

    def test_l1_answer_stands_when_jane_fails(self):
        for gw in (FakeGateway(error="timeout"), FakeGateway(reply="no idea")):
            with self.subTest(gw=gw.error or gw.reply):
                self.tearDown()
                self.setUp()
                h, acts = self.run_shift(lib=FakeLib(run=True, skip_back_off=True), gateway=gw)
                self.assertEqual((acts[1]["action"], acts[1]["src"], acts[1]["reflex"]),
                                 ("RETRY_STAGE", "l1", "r9:approach:sweep"))
                self.assertIsNotNone(h._pending_reflex)
                self.assertTrue(h._skip_back_off)
                rec = h.jane_records[-1]   # a sent call is a call: recorded, counted, not answered
                self.assertEqual((rec["sent"], rec["ok"], rec["asked_after"]), (True, False, "l1"))
                out = h.after_policy(self.ctx, self.ex, None)
                self.assertEqual((out["floor"]["realtime_calls"], out["floor"]["realtime_ok"]), (1, 0))
                self.assertEqual([e for e in h.events if e.get("src") == "l2j"], [])

    def test_cap_respected(self):
        h, acts = self.run_shift(reasons=(GEOM,) * 4, max_calls_per_shift=1)
        self.assertEqual([a["src"] for a in acts], ["l1", "l2j", "l1", "l1"])
        self.assertEqual(len(h.rt.gw.requests), 1)
        self.assertEqual(h.rt.skips["budget"], 2)
        self.assertEqual(len(h.jane_records), 1)                     # a skipped ask leaves L1's record alone
        self.assertEqual([a["reflex"] for a in acts], ["r9:approach:sweep", None, "r9:approach:sweep", "r9:approach:sweep"])
        fl = h.after_policy(self.ctx, self.ex, None)["floor"]
        self.assertEqual((fl["realtime_calls"], fl["realtime_skipped"]["budget"]), (1, 2))

    def test_attempt_1_or_another_family_never_asks(self):
        h, acts = self.run_shift(reasons=(GEOM, "the ball slipped out of the grip during the lift"))
        self.assertEqual([a["src"] for a in acts], ["l1", "l1"])
        self.assertEqual(h.rt.gw.requests, [])
        h, acts = self.run_shift(reasons=(GEOM,))
        self.assertEqual([a["src"] for a in acts], ["l1"])
        h, acts = self.run_shift(after=3)
        self.assertEqual([a["src"] for a in acts], ["l1", "l1"])
        h, acts = self.run_shift(after=3, reasons=(GEOM, GEOM, GEOM))
        self.assertEqual([a["src"] for a in acts], ["l1", "l1", "l2j"])

    def test_off_never_asks(self):
        for after in (None, 0):
            h, acts = self.run_shift(after=after, reasons=(GEOM,) * 3)
            self.assertEqual([a["src"] for a in acts], ["l1"] * 3)
            self.assertEqual(h.rt.gw.requests, [])

    def test_l2_off_never_asks(self):
        h, acts = self.run_shift(reasons=(GEOM,) * 3, l2="off")
        self.assertEqual([a["src"] for a in acts], ["l1"] * 3)
        self.assertIsNone(h.rt)
        self.assertEqual([c["src"] for c in h.calls], ["l1"] * 3)

    def test_realtime_off_never_asks(self):
        h, acts = self.run_shift(reasons=(GEOM,) * 3, rt_on=False)
        self.assertEqual([a["src"] for a in acts], ["l1"] * 3)
        self.assertIsNone(h.rt)

    def test_row_counts_the_calls(self):
        """Floor's accounting -> stage.lanes.build_row: realtime_calls and llm_calls count the L1-path Jane calls."""
        from stage import lanes as L
        h, acts = self.run_shift(reasons=(GEOM,) * 3)
        self.assertEqual([a["src"] for a in acts], ["l1", "l2j", "l2j"])
        crystal = h.after_policy(self.ctx, self.ex, None)
        fl = h.reporter.after_policy(self.ctx, self.ex, None)
        jev = crystal["llm_calls_jev"]   # Jev's own questions (the real crystal also asks Jev to watch the work area)
        self.assertEqual(self.jev.n["decide"], 0)
        self.assertEqual((crystal["llm_calls_jane"], crystal["llm_calls"]), (2, jev + 2))
        self.assertEqual((fl["realtime_calls"], fl["realtime_ok"], fl["realtime_by_kind"]), (2, 2, {"decide": 2, "accept": 0}))
        self.assertEqual(crystal["questions"].get("decide:l2j"), 2)
        spec = {"seed": fakes.SEED, "cell_key": "k", "jh": {"scenario": fakes.SCENARIO, "rep": 0, "phase": "dev-on"}}
        row = L.build_row(spec, {"valid": True, "success": False,
                                 "hook_results": {"crystal": crystal, "floor": fl}}, {})
        self.assertEqual((row["llm_calls"], row["jev_calls"], row["realtime_calls"], row["jane_ok"], row["jane_err"]),
                         (jev + 2, jev, 2, 2, 0))
        self.assertTrue(row["valid"])
        self.assertAlmostEqual(row["usd_realtime"], 2 * 0.042, places=4)

    def test_veil_violation_fails_closed_to_l1(self):
        h, acts = self.run_shift(caption="carry: ball to the boat in the simulator")
        self.assertEqual([a["src"] for a in acts], ["l1", "l1"])
        self.assertEqual(h.rt.gw.requests, [])
        self.assertEqual(h.rt.skips["filtered"], 1)
        self.assertEqual(h.jane_records, [])

    def test_night_renders_the_reask(self):
        """The hook's own records through veil.logs (what Jane reads at night): Jane's row is `you` with L1's answer
        beside it, shares the decision's next attempt, L1's replaced answer is marked; zero Veil hits."""
        import datetime as dt
        from pathlib import Path
        from veil.logs import VeilWriter, WorkOrderMap, build_shiftlogs
        h, acts = self.run_shift(reasons=(GEOM, GEOM.replace("4.2", "3.9")), seed=940150)
        h.attempts.append({"n": 3, "t0": 40.0, "t1": 60.0, "success": True, "reason": "", "withheld_fired": []})
        crystal = h.after_policy(self.ctx, self.ex, None)
        root = Path(self._tmp.name)
        d = root / "day" / "P4a_nominal_reg_940150"
        d.mkdir(parents=True)
        (d / "result.json").write_text(json.dumps({
            "valid": True, "success": True, "success_referee": True, "success_referee_strict": True,
            "hook_results": {"crystal": {**crystal, "attempts": h.attempts}, "floor": crystal["floor"]}}, default=str))
        (d / "spec.json").write_text(json.dumps({"task": "P4a", "seed": 940150, "floor": {
            "scenario": "P4a/nominal/reg", "profile": "reg", "cell_seed": 940150, "split": "train", "phase": "day"}}))
        (d / "jev_calls.jsonl").write_text("".join(json.dumps(c, default=str) + "\n" for c in h.calls))
        w = VeilWriter(root / "ws")
        build_shiftlogs([root / "day"], w, WorkOrderMap(root / "wo.json"), day=dt.date(2026, 11, 17))
        self.assertEqual([(v.where, v.words) for v in w.violations], [])
        sl = root / "ws" / "shiftlogs"
        for p in sl.rglob("*"):
            if p.is_file() and p.suffix != ".jpg":
                self.assertEqual(lint(p.read_text()), [], p.name)
        dec = [json.loads(x) for x in (sl / "calls.jsonl").read_text().splitlines()]
        dec = [r for r in dec if r["kind"] == "decide"]
        self.assertEqual([(r["who"], r["choice"], r["next_attempt"]["done"], r.get("replaced_by")) for r in dec],
                         [("fast layer", "RETRY_STAGE", False, None), ("fast layer", "RETRY_STAGE", True, "you"),
                          ("you", "REGRASP", True, None)])
        self.assertEqual(dec[2]["l1"], {"action": "RETRY_STAGE", "reflex": "r9:approach:sweep"})
        order = json.loads(next(sl.glob("*/order.json")).read_text())
        self.assertEqual([a.get("next_step") for a in order["attempts"]],
                         [{"action": "RETRY_STAGE", "by": "fast layer", "reflex": "r9:approach:sweep"},
                          {"action": "REGRASP", "by": "you", "reflex": None}, None])
        self.assertEqual((order["calls_to_you"], order["questions"]["decide"]), (1, {"fast layer": 2, "you": 1}))

    def test_message_layout_guard(self):
        with self.assertRaises(ValueError):
            E.l1_message("no blank lines here", 2, {"action": "RETRY_STAGE"})
        with self.assertRaises(ValueError):
            E.l1_message('x: the robot asked for help.\n\n{"a": 1}\n\ntail', 2, {"action": "RETRY_STAGE"})
        t = E.l1_message('x: the robot asked for help.\n\n{"a": 1, "jev": {}, "b": 2}\n\ntail', 2,
                         {"action": "REGRASP", "reflex": "r1:slip:search"})
        self.assertEqual(list(json.loads(t.split("\n\n")[1])), ["a", "fast_layer", "b"])


class ScriptLib(FakeLib):
    """FakeLib whose monitor / decide answers come from scripts: "sure", "unsure" (confident False), "none" (no answer),
    "bare" (an answer without a `confident` key), "raise" (the library errors)."""

    def __init__(self, monitor=(), decide=(), **kw):
        super().__init__(**kw)
        self.mon, self.dec = list(monitor), list(decide)

    @staticmethod
    def _ans(kind, base):
        if kind == "none":
            return None
        if kind == "raise":
            raise RuntimeError("library bug")
        return base if kind == "bare" else {**base, "confident": kind == "sure"}

    def monitor(self, frames, sensors, stage):
        return self._ans(self.mon.pop(0), {"probs": {"CONTINUE": 0.9, "PAUSE": 0.1}, "hand": 0.1})

    def decide(self, task, verdict, att, history, sensors, frames, stage):
        kind = self.dec.pop(0)
        r = super().decide(task, verdict, att, history, sensors, frames, stage)
        r = self._ans(kind, {k: v for k, v in r.items() if k != "confident"})
        return r


class WouldDefer(unittest.TestCase):
    """D43: the library's unsure monitor / decide answers are counted per shift, with L2 off too, without changing a
    decision; Jane asks fired by the repeat trigger are not counted."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._tmp.cleanup()

    def shift(self, make, l2, mon, dec, **kw):
        lib = ScriptLib(monitor=mon, decide=dec)
        h, ctx, ex, bench = build(self._tmp.name, l2=l2, make=make, lib=lib, jev=FakeJev(decide=SURE),
                                  settings=dict(fakes.SETTINGS, **kw))
        mons = [h._monitor(ex, ex.t) for _ in mon]
        acts = []
        for _ in dec:
            att = failed_attempt(h, reason=GEOM)
            acts.append(h._decide(ex, {"success": False, "reason": GEOM}, att))
        return h, mons, acts

    def test_counts_with_l2_off_and_decisions_unchanged(self):
        mon = ["sure", "unsure", "none", "bare", "sure", "raise"]
        dec = ["unsure", "sure", "bare", "none"]
        h, mons, acts = self.shift(E.make_hook, "off", mon, dec)
        self.assertEqual(h.l1_counts(), {"l1_answers": 10, "l1_unsure": 6, "l1_none": 3,
                                         "l1_kinds": {"monitor": [6, 4], "decide": [4, 2], "accept": [0, 0],
                                                      "hold": [0, 0]}})
        # monitor: unsure, none, bare (no `confident` = unsure), raise; decide: unsure, none ("bare" = confident)
        from floor import hook as H
        h0, mons0, acts0 = self.shift(H.make_hook, "off", mon, dec)
        self.assertEqual((mons, acts), (mons0, acts0))
        self.assertEqual([a["src"] for a in acts], ["l1"] * 4)
        self.assertEqual(h.calls, h0.calls)
        self.assertFalse(hasattr(h0, "l1_counts"))

    def test_after_policy_carries_counts(self):
        h, _, _ = self.shift(E.make_hook, "off", ["unsure", "sure"], ["sure"])
        out = h.after_policy(h.ctx, h.ex, h.stask)
        self.assertEqual((out["l1_answers"], out["l1_unsure"], out["l1_none"]), (3, 1, 0))
        from stage.lanes import build_row
        spec = {"seed": 940101, "cell_key": "k", "jh": {"scenario": "P4a/nominal/reg", "rep": 0, "phase": "rehearse"}}
        row = build_row(spec, {"valid": True, "success": True, "hook_results": {"crystal": out}}, {})
        self.assertEqual((row["l1_answers"], row["l1_unsure"]), (3, 1))
        bad = build_row(spec, {"valid": False, "hook_results": {"crystal": out}}, {})
        self.assertNotIn("l1_unsure", bad)   # an invalid shift does not vote
        mj = build_row(spec, {"valid": True, "backend": "mujoco", "hook_results": {"crystal": out}}, {})
        self.assertNotIn("l1_unsure", mj)    # MuJoCo: no camera images, the camera checks abstain on every question
        old = build_row(spec, {"valid": True, "hook_results": {"crystal": {"llm_calls": 0}}}, {})
        self.assertFalse({"l1_answers", "l1_unsure"} & set(old))   # lineages 1-2: the row as before

    def test_l2_on_unsure_goes_to_jev_and_counts_the_same(self):
        h, mons, acts = self.shift(E.make_hook, "on", ["unsure", "sure"], ["unsure"])
        self.assertEqual((mons, [a["src"] for a in acts]), (["l2", "l1"], ["l2"]))
        self.assertEqual((h.l1_counts()["l1_answers"], h.l1_counts()["l1_unsure"]), (3, 2))

    def test_repeat_trigger_asks_are_not_counted(self):
        h, _, acts = self.shift(E.make_hook, "on", [], ["sure", "sure"], repeat_family_after=2)
        self.assertEqual([a["src"] for a in acts], ["l1", "l2j"])   # Jane asked after L1's confident answer
        self.assertEqual(len(h.jane_records), 1)
        self.assertEqual((h.l1_counts()["l1_answers"], h.l1_counts()["l1_unsure"]), (2, 0))


@unittest.skipUnless(fakes.HAVE_NUMPY and fakes.HAVE_PIL, "numpy + PIL")
class CameraV2(unittest.TestCase):
    """D45: floor.camera.model "usb-v2" (stage/round.py exam_hooks, exam veil.camera_model) runs veil/camera2.py in
    `_camera`; without it the escalation hook's frames are floor.hook's (v1) byte for byte."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._tmp.cleanup()

    def frames(self, model=None, make=E.make_hook, faults=None):
        from floor import hook as H

        h, ctx, ex, bench = build(self._tmp.name, l2="off", make=make, faults=faults)
        self.ctx, self.ex = ctx, ex
        if model is not None:
            h.camera_model = model   # what FloorSupervisor reads from spec floor.camera.model
        ex.settle(1.0)
        raw = {c: bench.cameras[c].read().rgb for c in ("top", "wrist_l", "wrist_r")}
        return h, h._frames(), raw, H

    def test_v2_on_key(self):
        import numpy as np

        from veil import camera, camera2

        h, fr, raw, _ = self.frames("usb-v2")
        idx = int(round(h._t_rel() * 30))
        for c in raw:
            self.assertTrue(np.array_equal(fr[c], camera2.apply(raw[c], c, h._cam_key, idx)), c)
            self.assertFalse(np.array_equal(fr[c], camera.apply(raw[c], c, h._cam_key, idx)), c)
        self.assertEqual(h.after_policy(self.ctx, self.ex, None)["camera"], {"model": "usb-v2", "v2_errors": 0})
        h1, _, _, _ = self.frames(None)
        self.assertNotIn("camera", h1.after_policy(self.ctx, self.ex, None))

    def test_default_is_v1_byte_for_byte(self):
        import numpy as np

        from floor import hook as H

        _, a, raw, _ = self.frames(None)
        _, b, _, _ = self.frames(None, make=H.make_hook)
        for c in raw:
            self.assertTrue(np.array_equal(a[c], b[c]), c)

    def test_spec_key_reaches_the_hook(self):
        from floor.tests.fakes import spec

        sp = spec(self._tmp.name, l2="off")
        sp["floor"]["camera"] = {"model": "usb-v2"}
        self.assertEqual(E.make_hook(sp).camera_model, "usb-v2")
        self.assertEqual(E.make_hook(spec(self._tmp.name, l2="off")).camera_model, "usb-v1")

    def test_v2_failure_falls_back_to_v1_and_is_counted(self):
        import numpy as np

        from unittest import mock

        from veil import camera

        with mock.patch("veil.camera2.apply", side_effect=RuntimeError("boom")):
            h, fr, raw, _ = self.frames("usb-v2")
        idx = int(round(h._t_rel() * 30))
        self.assertEqual(h.cam2_errors, 3)
        self.assertTrue(np.array_equal(fr["top"], camera.apply(raw["top"], "top", h._cam_key, idx)))


if __name__ == "__main__":
    unittest.main()
