"""The L12 lane rule "deep-contact FLAG vs INVALID" (exam key `deep_contact_audit: "v2"`, stage/deepflag.py;
overseer 07:23Z Nov 29, jh-l12-flagrule).

FLAGGED (scored as usual): a pair below -5 mm or a one-step drop > 3 mm of a pair in contact. INVALID (retried): only a
flagged OUTCOME-DECIDING pair whose part's pose jumps (thrown / passed through) within +-0.1 s. Per-arm / per-night
reports. Without the key (or with "v1") nothing changes: no row field, no INVALID, no file.
"""
from __future__ import annotations

import json
import math
import shutil
import tempfile
import unittest
from pathlib import Path

from stage import deepcontact as DCA
from stage import deepflag as DF
from stage import lanes
from stage.tests import test_lanes as TL

LID, TUB, DECK = "/World/Props/lid", "/World/Props/tub", "/World/Setting/stock_rack/collision_1"
LF = "/World/Bench/left_arm/Geometry/l0/hand/follower_l_left_finger"
TASK = {"id": "TX", "gt_cfg": {"checks": [
    {"name": "lid_on_tray", "kind": "in_region", "object": "lid", "region": {"center": [0, 0, 0], "half": [1, 1, 1],
                                                                           "frame": "tray"}},
    {"name": "tub_upright", "kind": "upright", "object": "tub"},
    {"name": "lid_released", "kind": "released", "object": "lid"},
    {"name": "flap_custom", "kind": "flap_folded", "object": "flap"}]}}
LAYOUT = {"items": {"lid": {"at": [0, 0, 0.8]}, "tub": {"at": [0, 0, 0.8]}, "tray": {"at": [0, 0, 0.8]},
                    "flap": {"at": [0, 0, 0.8]}, "mug": {"at": [0.3, 0, 0.8]}}}
BOX = {"center": [0.0, 0.0, 0.783], "axes": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "half": [0.32, 0.46, 0.003]}


def audit(evs=(), **kw) -> dict:
    a = {"on": True, "v": 3, "deep_mm": -0.5, "steps": 48000, "first_contacts": 90, "deep": 0, "deepest_mm": 0.0,
         "deepest_pair": None, "later_deep": 0, "later_deepest_mm": -0.4, "later_deepest_pair": None, "by_kind": {},
         "flags": len(evs), "depth_steps": 0, "drop_steps": 0, "max_drop_mm": 0.3, "min_sep_mm": -0.4,
         "flag_events": list(evs), "events": [], "later_events": [], "by_pair": {}, "pair_min": {}}
    a.update(kw)
    return a


def flag(a=LID, b=DECK, t=10.0, sep=-38.7, prev=-0.1, kind="prop-setting", normal=(0.0, 0.0, 1.0), win_end=-0.1,
         box=BOX, **kw) -> dict:
    e = {"t": t, "step": int(t * 480), "a": a, "b": b, "kind": kind, "sep_mm": sep, "prev_sep_mm": prev,
         "drop_mm": None if prev is None else round(prev - sep, 4), "why": "depth+drop", "first": prev is None,
         "normal": list(normal), "point": [0.3, 0.0, 0.786], "held_by": {}, "touch": {}, "robot_side": None,
         "win": {"steps": 48, "min_sep_mm": sep, "end_sep_mm": win_end, "contact_steps": 48, "max_drop_mm": 0, "done": True}}
    if box is not None and kind == "prop-setting":
        e["static_box"] = {b: box}
        e["local_half"] = {a: [0.06, 0.03, 0.01]}
    e.update(kw)
    return e


def watch(track: dict[str, list]) -> dict:
    """trace.json with the kit watch: track = {prop: [(t, [x, y, z], wv)]}."""
    ts = sorted({t for pts in track.values() for t, _, _ in pts})
    out = []
    for t in ts:
        w = {n: p for n, pts in track.items() for tt, p, _ in pts if tt == t}
        wv = {n: v for n, pts in track.items() for tt, _, v in pts if tt == t}
        out.append({"t": t, "w": w, "wv": wv})
    return {"trace": out, "exec": []}


def still(name="lid", z=0.8, t0=9.0, t1=11.0, x=0.3):
    return {name: [(round(t0 + 0.1 * i, 3), [x, 0.0, z], 0.0) for i in range(int(round((t1 - t0) / 0.1)) + 1)]}


def ep(d: Path, res: dict, tr: dict | None = None, spec: dict | None = None) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / "result.json").write_text(json.dumps(res))
    if tr is not None:
        (d / "trace.json").write_text(json.dumps(tr))
    if spec is not None:
        (d / "spec.json").write_text(json.dumps(spec))
    return d


class Key(unittest.TestCase):
    def test_v2_only(self):
        self.assertFalse(DF.on({}))
        self.assertFalse(DF.on(None))
        self.assertFalse(DF.on({"deep_contact_audit": "v1"}))
        self.assertTrue(DF.on({"deep_contact_audit": "v2"}))
        for bad in ("v3", 2, "V2"):
            with self.assertRaises(ValueError):
                DF.on({"deep_contact_audit": bad})

    def test_v2_turns_the_audit_on_as_v1(self):
        self.assertEqual(DCA.lane_line({"deep_contact_audit": "v2"}), DCA.lane_line({"deep_contact_audit": "v1"}))
        self.assertEqual(DCA.job_keys({"deep_contact_audit": "v2"}), {"deep_contact_audit": "v2"})


class OutcomePairs(unittest.TestCase):
    def setUp(self):
        self.s = DF.outcome_spec(TASK, LAYOUT)

    def test_table(self):
        op = lambda a, b, k=None: DF.outcome_pair(a, b, self.s, k)[0]  # noqa: E731
        self.assertTrue(op(LID, DECK, "prop-setting"))                    # the part and its support / goal
        self.assertTrue(op(DECK, LID, "prop-setting"))                    # either order
        self.assertTrue(op(LID, "/World/Props/tray", "prop-prop"))        # the region's carrier
        self.assertTrue(op(LID, TUB, "prop-prop"))                        # two judged parts
        self.assertFalse(op(LID, "/World/Props/mug", "prop-prop"))        # a distractor
        self.assertFalse(op("/World/Props/mug", DECK, "prop-setting"))    # a part no check reads
        self.assertTrue(op(LF, LID, "robot-prop"))                        # `released` reads the hand
        self.assertFalse(op(LF, TUB, "robot-prop"))                       # upright does not
        self.assertTrue(op("/World/Props/flap", DECK, "prop-setting"))    # unknown kind: prop-setting of its part
        self.assertFalse(op("/World/Props/flap", "/World/Props/mug", "prop-prop"))
        self.assertTrue(any("flap_folded" in n for n in self.s["notes"]))

    def test_no_task_json_every_prop_setting_pair(self):
        s = DF.outcome_spec(None, LAYOUT)
        self.assertTrue(DF.outcome_pair("/World/Props/mug", DECK, s, "prop-setting")[0])
        self.assertFalse(DF.outcome_pair("/World/Props/mug", LID, s, "prop-prop")[0])
        self.assertIn("no task.json", s["src"])

    def test_every_public_kit_task_reads(self):
        """Every public task.json's checks parse; the kinds outside the table are the known fallback set (a new kind
        shows up here and gets a row in OUTCOME or stays on the stated fallback)."""
        unknown = set()
        n = 0
        for p in sorted((DF.REPO / "tasks").glob("*/task.json")):
            try:
                t = json.loads(p.read_text())
            except ValueError:
                continue
            s = DF.outcome_spec(t, None)
            n += 1
            unknown |= {k for k, _, _, partners in s["checks"] if k not in DF.OUTCOME}
        self.assertGreater(n, 100)
        self.assertLessEqual(unknown, {"cloth_in_region", "draped_off", "mass_in_vessel", "wiped", "spill_below",
                                       "cable_seated"})


class Judge(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-deepflag-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def j(self, name, res, tr=None, task=TASK):
        d = ep(self.tmp / name, res, tr, {"params": {"kit": {"tid": "TX", "layout": LAYOUT}}})
        return DF.judge(d, None, None, task=task)

    def test_clean_episode(self):
        r = self.j("clean", {DCA.KEY: audit()}, watch(still()))
        self.assertEqual((r["flagged"], r["invalid"], r["n_flags"], r["flags"]), (False, None, 0, []))

    def test_yz559c_like_reading_without_a_pose_effect_is_flagged_not_invalid(self):
        r = self.j("c", {DCA.KEY: audit([flag()], min_sep_mm=-38.7, max_drop_mm=38.6)}, watch(still()))
        self.assertTrue(r["flagged"])
        self.assertIsNone(r["invalid"])
        f = r["flags"][0]
        self.assertTrue(f["outcome"])
        self.assertIsNone(f["jump"])
        self.assertEqual(r["sides"], {"none": 1})

    def test_thrown_outcome_part_is_invalid(self):
        tr = still(t1=10.0)
        tr["lid"] += [(10.1, [0.62, 0.0, 0.85], 3.4), (10.2, [0.9, 0.0, 0.82], 3.1)]   # 3.2 m/s sideways: thrown
        r = self.j("thrown", {DCA.KEY: audit([flag(t=10.02)])}, watch(tr))
        self.assertEqual(r["invalid"], "deep_contact_jump: Props/lid|stock_rack/collision_1")
        ev = r["invalid_evidence"]["thrown"]
        self.assertGreater(ev["mps"], DF.IN_RANGE_MPS)

    def test_passed_through_is_invalid(self):
        r = self.j("inside", {DCA.KEY: audit([flag(win_end=-7.2)])}, watch(still()))
        self.assertTrue(r["invalid"].startswith(DF.INVALID_PREFIX))
        self.assertIn("inside", r["invalid_evidence"]["passed_through"]["what"])
        tr = still(t1=10.0, z=0.80)
        tr["lid"] += [(10.1, [0.3, 0.0, 0.76], 0.2), (10.2, [0.3, 0.0, 0.75], 0.2)]   # from above the board to below it
        r = self.j("through", {DCA.KEY: audit([flag(t=10.0)])}, watch(tr))
        self.assertIn("crossed the box", r["invalid_evidence"]["passed_through"]["what"])

    def test_jump_on_a_pair_no_check_reads_is_only_flagged(self):
        tr = still(name="mug", t1=10.0)
        tr["mug"] += [(10.1, [0.7, 0.0, 0.85], 4.0)]
        r = self.j("mug", {DCA.KEY: audit([flag(a="/World/Props/mug", t=10.0)])}, watch(tr))
        self.assertTrue(r["flagged"])
        self.assertIsNone(r["invalid"])
        self.assertFalse(r["flags"][0]["outcome"])

    def test_a_falling_part_is_not_thrown(self):
        tr = {"lid": [(9.8, [0.3, 0.0, 0.80], 0.0), (9.9, [0.31, 0.0, 0.78], 0.9), (10.0, [0.32, 0.0, 0.70], 1.9),
                      (10.1, [0.33, 0.0, 0.52], 2.9)]}
        r = self.j("fall", {DCA.KEY: audit([flag(t=10.0, box=None, kind="prop-prop", b=TUB)])}, watch(tr))
        self.assertIsNone(r["invalid"])

    def test_no_pose_track_flags_and_says_so(self):
        r = self.j("notrack", {DCA.KEY: audit([flag()])}, None)
        self.assertTrue(r["flagged"])
        self.assertIsNone(r["invalid"])
        self.assertIn("not judged", r["flags"][0]["pose_test"])
        self.assertIn("none", r["pose_source"])

    def test_edge_straddle(self):
        """thinbox.md: a hull straddling a box edge, the normal along the top face's axis -> EDGE-STRADDLE."""
        beyond = still(x=0.332)                     # the part's centre 12 mm beyond the 0.32 m half-width edge
        r = self.j("edge", {DCA.KEY: audit([flag(normal=(0.0, 0.0, -1.0))])}, watch(beyond))
        self.assertTrue(r["flags"][0]["edge_straddle"])
        self.assertEqual((r["edge_straddle"], r["edge_straddle_outcome"]), (1, 1))
        mid = still(x=0.0)
        r = self.j("mid", {DCA.KEY: audit([flag()])}, watch(mid))
        self.assertFalse(r["flags"][0]["edge_straddle"])
        r = self.j("side", {DCA.KEY: audit([flag(normal=(1.0, 0.0, 0.0))])}, watch(beyond))
        self.assertFalse(r["flags"][0]["edge_straddle"])

    def test_contact_trace_positions_are_bench_frame_box_tests_do_not_run(self):
        """exec `props` (the lab's contact trace) are bench-world positions: speeds are judged, the box tests are not."""
        tr = {"trace": [], "exec": [{"t": round(9.0 + 0.1 * i, 3), "props": {"lid": [0.3, 0.0, 0.80 if i <= 10 else 0.76]}}
                                    for i in range(21)]}
        r = self.j("bench", {DCA.KEY: audit([flag(t=10.0, normal=(0.0, 0.0, -1.0))])}, tr)
        self.assertIn("contact trace", r["pose_source"])
        self.assertIsNone(r["invalid"])                    # the 'crossing' is not judged against a stage-frame box
        self.assertIsNone(r["flags"][0]["edge_straddle"])
        tr2 = {"trace": [], "exec": [{"t": 9.9, "props": {"lid": [0.3, 0.0, 0.8]}}, {"t": 10.0, "props": {"lid": [0.3, 0.0, 0.8]}},
                                     {"t": 10.1, "props": {"lid": [0.62, 0.0, 0.85]}}]}
        self.assertTrue(self.j("bench2", {DCA.KEY: audit([flag(t=10.0)])}, tr2)["invalid"])   # thrown: frame-free

    def test_robot_side_attribution(self):
        r = self.j("hand", {DCA.KEY: audit([flag(a=LF, b=LID, kind="robot-prop", robot_side="left", box=None)])},
                   watch(still()))
        self.assertEqual(r["sides"], {"left": 1})
        held = flag(held_by={LID: ["right"]})
        r = self.j("held", {DCA.KEY: audit([held])}, watch(still()))
        self.assertEqual(r["sides"], {"right": 1})

    def test_v2_lab_audit_depth_half_and_capped_drop_list(self):
        """A lab audit v2 (no flag evidence): the depth half from its deepest readings, the drop half from its later
        onsets (prev - sep), e.g. yz559c's -0.0001 -> -38.73 mm."""
        a = {"on": True, "v": 2, "deep": 0, "deepest_mm": -0.2, "later_deep": 2, "later_deepest_mm": -38.8262,
             "later_deepest_pair": ["Props/lid", "stock_rack/collision_1"],
             "later_events": [[123.9542, 59500, "Props/lid", "stock_rack/collision_1", -38.7332, -0.0001],
                              [50.0, 24000, "hand/follower_l_left_finger", "Props/lid", -0.6, -0.4]]}
        r = self.j("v2", {DCA.KEY: a}, None)
        self.assertTrue(r["flagged"])
        self.assertIn("v2", r["source"])
        self.assertEqual([f["pair"] for f in r["flags"]], ["Props/lid|stock_rack/collision_1"])
        a2 = dict(a, later_deepest_mm=-2.29, later_events=[[1.0, 480, "Props/lid", "x/y", -2.29, -0.37]])
        self.assertFalse(self.j("v2c", {DCA.KEY: a2}, None)["flagged"])   # the clean maxima: -2.29 mm, 1.92 mm drop

    def test_counts_past_the_kept_evidence_still_flag(self):
        r = self.j("many", {DCA.KEY: audit([], flags=3, min_sep_mm=-6.0)}, None)
        self.assertTrue(r["flagged"])
        self.assertEqual(r["n_flags"], 3)

    def test_deep_first_contacts_on_outcome_pairs_with_speed(self):
        a = audit(events=[[0.002, 1, "Props/lid", "stock_rack/collision_1", -1.7],    # an overlap at load: apart
                          [10.0, 4800, "Props/lid", "stock_rack/collision_1", -1.1],
                          [11.0, 5280, "Props/mug", "stock_rack/collision_1", -1.4],
                          [12.0, 5760, "Props/lid", "stock_rack/collision_1", -0.3]])
        tr = still(t1=12.0)
        r = self.j("first", {DCA.KEY: a, "physx_scene": {"physxScene:timeStepsPerSecond": "480"}}, watch(tr))
        fd = r["first_deep_outcome"]
        self.assertEqual(len(fd), 1)
        self.assertEqual((fd[0][0], fd[0][2], fd[0][3], fd[0][4]), (10.0, -1.1, round(1.1e-3 * 480, 3), 0.0))
        self.assertEqual((r["first_deep_outcome_n"], r["first_deep_outcome_at_load"]), (1, 1))

    def test_gripper_torque_readout(self):
        a = audit(gripper_cmd={"left": {"max_nm": 3.2}, "right": {"max_nm": 0.8}})
        r = self.j("grip", {DCA.KEY: a}, None)
        self.assertEqual((r["gripper_cmd"]["max_nm"], r["gripper_cmd"]["over_3"], r["gripper_cmd"]["over_7"]),
                         (3.2, True, False))
        d = ep(self.tmp / "griplog", {DCA.KEY: audit()})
        (d / "episode.log").write_text("x lab_autonomy.transfer [t=14.50] grip {'side': 'right', 'label': 'pinch', "
                                       "'finger': 0.03, 'target': 0.025, 'torque': 0.8, 'effort': -0.83}\n")
        g = DF.judge(d, None, None, task=TASK)["gripper_cmd"]
        self.assertEqual((g["max_nm"], g["by_side"]), (0.8, {"right": 0.8}))
        self.assertIn("episode.log", g["source"])


class Reports(unittest.TestCase):
    def test_summaries_per_experimental_arm_and_night(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-deepflag-r-"))
        try:
            def row(k, flagged, invalid, side, valid=True, grip=0.8, first=()):
                df = {"flagged": flagged, "invalid": invalid, "n_flags": int(flagged), "sides": {side: 1} if flagged else {},
                      "edge_straddle": 0, "edge_straddle_outcome": 0, "first_deep_outcome": list(first),
                      "gripper_cmd": {"max_nm": grip, "by_side": {"left": grip}}}
                return {"cell_key": k, "valid": valid, "attempts": 1, DF.ROW: df,
                        "deep_flag_attempts": [DF.compact(df, 1)],
                        "invalid_reason": None if valid else invalid,
                        "blowup_check": {"m": {"catch_up_events": {"right": {"events": 2, "max_rad_s": 3.1}},
                                               "still_freezes": {"left": {"events": 1, "max_s": 1.2}}}}}
            cand = [row("a", True, None, "left", grip=3.4, first=[[1.0, "Props/lid|x", -1.0, 0.48, 0.1, "none"]]),
                    row("b", False, None, "none")]
            null = [row("a", True, "deep_contact_jump: Props/lid|x", "right", valid=False, grip=7.2), row("b", False, None, "none")]
            DF.write_arm(tmp, "g1-cand", "dev-off", {"arm": "dev-off"}, cand)
            p_arm, p_night = DF.write_arm(tmp, "g1-null", "dev-off", {"arm": "dev-off"}, null)
            n = json.loads(p_night.read_text())
            self.assertEqual(p_night.name, "deep-flags-night0.json")
            c, z = n["by_experimental_arm"]["g1-cand"], n["by_experimental_arm"]["g1-null"]
            self.assertEqual((c["total"]["flagged"], c["total"]["invalid"], z["total"]["invalid"], z["total"]["invalid_final"]),
                             (1, 0, 1, 1))
            self.assertEqual((c["total"]["first_deep_outcome"], c["total"]["first_deep_outcome_mps_max"]), (1, 0.48))
            self.assertEqual((c["by_robot_side"]["left"]["flagged"], z["by_robot_side"]["right"]["invalid"]), (1, 1))
            self.assertEqual((c["total"]["gripper_cmd_over_3"], c["total"]["gripper_cmd_over_7"],
                              z["total"]["gripper_cmd_over_7"], n["total"]["gripper_cmd_max_nm"]), (1, 0, 1, 7.2))
            self.assertEqual((c["total"]["blowup_catch_up"], c["total"]["blowup_catch_up_episodes"]), (4, 2))   # per arm
            self.assertEqual((z["total"]["blowup_still_freezes"], z["by_robot_side"]["left"]["blowup_still_freezes"]), (2, 2))
            self.assertEqual(z["invalid_by_reason"], {"deep_contact_jump": 1})
            self.assertEqual(c["invalid_by_reason"], {})
            self.assertEqual(n["total"]["flagged"], 2)
            self.assertTrue((tmp / "rounds" / "g1-cand" / "arms" / "dev-off.deep-flags.json").exists())
            DF.write_arm(tmp, "g1-cand", "dev-off-n1", {"arm": "dev-off-n1", "night": 1}, cand)
            n1 = json.loads((tmp / "deep-flags-night1.json").read_text())
            self.assertEqual(list(n1["by_experimental_arm"]), ["g1-cand"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_round_writes_the_reports_only_with_the_key(self):
        from stage import round as R
        rows = [{"cell_key": "a", "valid": True, DF.ROW: {"flagged": True, "invalid": None, "sides": {"none": 1}}}]
        old = R.EXAM
        try:
            for exam, want in (({"deep_contact_audit": "v2"}, True), ({"deep_contact_audit": "v1"}, False), ({}, False)):
                with tempfile.TemporaryDirectory() as td:
                    R.EXAM = exam
                    R.deep_flag_reports(Path(td), "c1", "dev-off", {"arm": "dev-off"}, rows)
                    self.assertEqual((Path(td) / "deep-flags-night0.json").exists(), want)
                    self.assertEqual((Path(td) / "rounds" / "c1" / "arms" / "dev-off.deep-flags.json").exists(), want)
        finally:
            R.EXAM = old

    def test_catch_up_absent_is_zero(self):
        self.assertEqual(DF._catch_up({}), {})
        self.assertEqual(DF._catch_up({"blowup_check": {"m": {}}}), {})
        self.assertEqual(DF._catch_up({"blowup_check": {"m": {"catch_up_events": [{"side": "left"}, {"side": "left"}]}}}),
                         {"left": 2})
        self.assertEqual(DF._pointer({"blowup_check": {"m": {"still_freezes": {"right": {"events": 3, "max_s": 2.0}}}}},
                                     "still_freezes"), {"right": 3})
        self.assertEqual(DF._reason_key("apparatus: physics blow-up"), "apparatus: physics blow-up")
        self.assertEqual(DF._reason_key("apparatus: lane boot: no boot_steps"), "apparatus: lane boot")
        self.assertEqual(DF._reason_key("deep_contact_jump: Props/lid|x"), "deep_contact_jump")


class _Ops(TL.FakeOps):
    """FakeOps whose pull also writes the episode's trace.json (the kit watch)."""

    def __init__(self, clock, results, traces):
        super().__init__(clock, results)
        self.traces = traces

    def pull(self, b, run, rel, dest):
        n = self.attempt.get(dest.name, 0)
        res = super().pull(b, run, rel, dest)
        seq = self.traces.get(dest.name) or [None]
        tr = seq[min(n, len(seq) - 1)]
        if tr is not None:
            (dest / "trace.json").write_text(json.dumps(tr))
        return res


class Lanes(unittest.TestCase):
    """The rule in the lanes: an INVALID attempt is retried like any INVALID; FLAGGED rows score as usual; without
    the key nothing changes. (test_lanes' fake fleet / ops harness, borrowed method by method.)"""
    setUp, tearDown, clock, tick = TL.LanesTest.setUp, TL.LanesTest.tearDown, TL.LanesTest.clock, TL.LanesTest.tick
    job, run_job, events = TL.LanesTest.job, TL.LanesTest.run_job, TL.LanesTest.events

    def _run(self, key):
        lanes.CELLS_PER_LANE = 1
        fleet = TL.FakeFleet([TL.box(1, 4)])
        a, b = TL.spec("nominal", 960000), TL.spec("nominal", 960001)
        tr = still(t1=10.0)
        tr["lid"] += [(10.1, [0.62, 0.0, 0.85], 3.4)]
        bad = {**TL.result(), DCA.KEY: audit([flag(t=10.02)])}            # thrown lid on its deck: INVALID
        ok = {**TL.result(), DCA.KEY: audit()}
        fl = {**TL.result(), DCA.KEY: audit([flag()])}                      # flagged, no pose jump: scored
        ops = _Ops(self.clock, {a["cell_key"]: [bad, ok], b["cell_key"]: [fl]},
                   {a["cell_key"]: [watch(tr), watch(still())], b["cell_key"]: [watch(still())]})
        job = self.job([a, b], **({"deep_contact_audit": key} if key else {}))
        rows = self.run_job(job, fleet, ops)
        return {r["cell_key"]: r for r in rows}, job

    def test_invalid_is_retried_and_flagged_is_scored(self):
        rows, job = self._run("v2")
        ra, rb = rows["P4a-nominal-reg-s960000"], rows["P4a-nominal-reg-s960001"]
        self.assertTrue(ra["valid"] and ra["attempts"] == 2)
        self.assertEqual([x["invalid"] for x in ra["deep_flag_attempts"]],
                         ["deep_contact_jump: Props/lid|stock_rack/collision_1", None])
        self.assertTrue(rb["valid"] and rb["success"] and rb[DF.ROW]["flagged"] and rb["attempts"] == 1)
        out = Path(job["out_dir"])
        self.assertTrue((out / "_attempts" / "P4a-nominal-reg-s960000.a1" / "result.json").exists())
        sm = json.loads(next(out.rglob(DF.SHIFT_FILE)).read_text())
        self.assertEqual((sm["total"]["flagged"], sm["total"]["invalid"], sm["total"]["invalid_final"]), (2, 1, 0))
        scored = [e for e in self.events() if e["event"] == "shift-scored"]
        self.assertIn("deep_contact_jump: Props/lid|stock_rack/collision_1", [e.get("invalid_reason") for e in scored])

    def test_no_op_without_the_key_and_with_v1(self):
        for key in (None, "v1"):
            rows, job = self._run(key)
            ra = rows["P4a-nominal-reg-s960000"]
            self.assertTrue(ra["valid"] and ra["attempts"] == 1)   # the thrown lid scores, as before the rule
            for r in rows.values():
                self.assertNotIn(DF.ROW, r)
                self.assertNotIn("deep_flag_attempts", r)
            self.assertEqual(list(Path(job["out_dir"]).rglob(DF.SHIFT_FILE)), [])
            shutil.rmtree(self.tmp / "out", ignore_errors=True)
            shutil.rmtree(self.tmp / "run", ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
