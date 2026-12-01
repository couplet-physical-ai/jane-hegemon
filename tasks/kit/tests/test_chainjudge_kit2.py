"""tasks.kit.chainjudge follow-ups (lot L0b, jh-l13-suite-kit2), on synthetic traces: the minimum dwell on a goal's
predicate, the furnace-cool phase of the program state (chain 2 unloads by hand after the cool, chain 1A rakes hot),
and the report-only finger-axis self-check. Pure: no lab tree."""
import copy
import math
import unittest

from tasks.kit import chainjudge as C
from tasks.kit.tests.test_chainjudge import DOOR_SHUT, FUR, RACK, hands, job, run, task

SEAT = {"center": [0.4, 0.0, 0.8], "half": [0.01, 0.01, 0.01]}


def dwell_task(dwell=1.0, on_goal=False) -> dict:
    """Two goals: lift the plug (any time), then seat it in the gauge for >= dwell s."""
    seat = {"kind": "in_region", "object": "plug", "region": SEAT}
    g2 = {"name": "seated", "stage": "S2", "weight": 0.5, "at": dict(seat),
          "checks": [{"name": "in", "kind": "in_region", "object": "plug", "region": SEAT}]}
    if on_goal:
        g2["dwell_s"] = dwell
    else:
        g2["at"]["dwell_s"] = dwell
    return {"id": "T998", "conditions": ["nominal"], "layout": {"items": {"plug": {"at": [0.3, 0.0, 0.8]}}},
            "gt_cfg": {"goals": [{"name": "lifted", "stage": "S1", "weight": 0.5,
                                  "at": {"kind": "in_region", "object": "plug", "region":
                                         {"center": [0.3, 0.0, 0.9], "half": [0.05, 0.05, 0.05]}}}, g2],
                       "chain": {"stages": {"S1": {"style": "P"}, "S2": {"style": "I"}}}}}


def plug_trace(seat_spans, t_end=8.0):
    """The plug lifted at 1.0 s, then seated during each [a, b) span, else hovering 5 cm above the seat."""
    tr = []
    for i in range(int(round(t_end / 0.2)) + 1):
        t = round(i * 0.2, 2)
        if t < 1.0:
            p = [0.3, 0.0, 0.8]
        elif t < 2.0:
            p = [0.3, 0.0, 0.9]
        elif any(a <= t < b for a, b in seat_spans):
            p = [0.4, 0.0, 0.8]
        else:
            p = [0.4, 0.0, 0.85]
        tr.append({"t": t, "obj": {"plug": [*p, 0, 0, 0, 1]}, "joint": {}})
    return tr


def jdg(meta, tr, end=None):
    return C.judge(meta, {"tid": meta["id"], "seed": 960000, "condition": "nominal"}, tr, None,
                   end if end is not None else {"seated": [["in", True]]})


class Dwell(unittest.TestCase):
    def test_held_long_enough_latches_at_the_dwell_end(self):
        r = jdg(dwell_task(1.0), plug_trace([(3.0, 6.0)]))
        self.assertTrue(r["success"])
        self.assertAlmostEqual(r["subgoals"]["times"]["seated"], 4.0)   # seated from 3.0, 1 s later

    def test_a_short_seat_never_latches(self):
        r = jdg(dwell_task(1.0), plug_trace([(3.0, 3.8), (5.0, 5.6)]))   # 0.8 s and 0.6 s: never 1 s
        self.assertFalse(r["success"])
        self.assertIsNone(r["subgoals"]["times"]["seated"])
        self.assertEqual(r["subgoals"]["stages"]["passed"], [1, 0])

    def test_a_lift_restarts_the_dwell(self):
        r = jdg(dwell_task(1.0), plug_trace([(3.0, 3.6), (3.8, 5.2)]))   # one sample off at 3.6: restart at 3.8
        self.assertAlmostEqual(r["subgoals"]["times"]["seated"], 4.8)

    def test_goal_level_dwell_and_no_dwell_as_before(self):
        r = jdg(dwell_task(1.0, on_goal=True), plug_trace([(3.0, 3.8)]))
        self.assertIsNone(r["subgoals"]["times"]["seated"])
        m = dwell_task(1.0)
        del m["gt_cfg"]["goals"][1]["at"]["dwell_s"]
        r = jdg(m, plug_trace([(3.0, 3.2)]))
        self.assertAlmostEqual(r["subgoals"]["times"]["seated"], 3.0)   # without dwell: the first sample, as L0

    def test_a_seat_before_the_previous_stage_does_not_count(self):
        m = dwell_task(1.0)
        tr = plug_trace([(3.0, 6.0)])
        for s in tr:   # the plug never lifted: S1 never latches and blocks S2
            if s["t"] < 2.0:
                s["obj"]["plug"] = [0.3, 0.0, 0.8, 0, 0, 0, 1]
        r = jdg(m, tr)
        self.assertIsNone(r["subgoals"]["times"]["seated"])

    def test_check(self):
        self.assertEqual(C.check(dwell_task(1.0)), [])
        bad = dwell_task(1.0)
        bad["gt_cfg"]["goals"][1]["at"]["dwell_s"] = -1
        self.assertTrue(any("dwell_s" in e for e in C.check(bad)))
        bad = task()
        bad["gt_cfg"]["goals"][3]["dwell_s"] = 1.0   # a during goal
        self.assertTrue(any("plain `at` goal" in e for e in C.check(bad)))

    def test_first_held_pure(self):
        tr = [{"t": round(0.2 * i, 2)} for i in range(20)]
        self.assertEqual(C.first_held(tr, lambda s: s["t"] >= 1.0, 0.0, 0.4), 1.4)
        self.assertIsNone(C.first_held(tr, lambda s: 1.0 <= s["t"] < 1.3, 0.0, 0.4))
        self.assertEqual(C.first_held(tr, lambda s: True, 2.0, 0.0001), 2.2)


def cool_task(furnace_cool=True, cool_s=10.0) -> dict:
    """The L0 test chain with chain 2's ending: after the program the block cools INSIDE the shut furnace (the door
    stays shut through the cool, a `during` from program_end to `cooled_in`), then the door opens and the block goes
    to the rack by hand."""
    m = task()
    gs = m["gt_cfg"]["goals"]
    cooled = {"name": "cooled_in", "stage": "C1", "weight": 0.1, "at": {"kind": "temp", "body": "block", "below_c": 60}}
    shut_cool = {"name": "shut_through_cool", "stage": "C2", "weight": 0.05,
                 "during": {"from": "door_shut", "to": "cooled_in", "all": [DOOR_SHUT]}}
    gs[4]["weight"] = 0.05   # door_reopened
    gs[6]["weight"] = 0.05   # cooled (on the rack: already cold)
    gs[7]["weight"] = 0.05
    m["gt_cfg"]["goals"] = gs[:4] + [cooled, shut_cool] + gs[4:]
    m["gt_cfg"]["chain"]["stages"]["C1"] = {"style": "X"}
    m["gt_cfg"]["chain"]["stages"]["C2"] = {"style": "X", "on_fail": "degrades"}
    m["gt_cfg"]["chain"]["state"]["program"]["furnace_cool"] = furnace_cool
    if cool_s is not None:
        m["gt_cfg"]["chain"]["state"]["program"]["furnace_cool_s"] = cool_s
    m["gt_cfg"]["chain"].pop("starts")
    m["gt_cfg"]["chain"]["state"]["bodies"]["block"]["half"] = [0.04, 0.025, 0.075]   # not square: one grasp axis
    m["conditions"] = ["nominal"]
    m["layout"].pop("conditions")
    return m


def cool_job(t_open=40.0, t_out=None, t_end=70.0):
    """door shut at 6 s (program 6-16 s), door open at t_open, block onto the rack at t_out (default t_open + 2)."""
    t_out = t_open + 2.0 if t_out is None else t_out
    tr = []
    for i in range(int(round(t_end / 0.2)) + 1):
        t = round(i * 0.2, 2)
        blk = [0.4, 0.0, 0.8] if t < 4 else ([0.65, 0.0, 0.85] if t < t_out else [0.5, 0.2, 0.8])
        door = 1.5 if t < 6 else (0.0 if t < t_open else 1.5)
        tr.append({"t": t, "obj": {"block": [*blk, 0, 0, 0, 1], "rake": [0.3, -0.3, 0.8, 0, 0, 0, 1]},
                   "joint": {"d/slide": 0.0 if t < 2 else 0.1, "furnace/hinge": door}})
    return tr


def hand_unload(t_touch, t_end=70.0):
    """the left hand grasps the block on the rack side at t_touch for 1 s (the fingers on its faces)."""
    out = []
    for i in range(int(round(t_end / 0.1)) + 1):
        t = round(i * 0.1, 2)
        left = [0.2, 0.4, 1.0, 0, 0, 0, 1, 0.04]
        if t_touch <= t < t_touch + 1.0:
            left = [0.65, 0.0, 0.85, 0, 0, 0, 1, 0.052]   # TCP at the block's centre, fingers +-26 mm along y
        out.append({"t": t, "left": left, "right": [0.2, -0.4, 1.0, 0, 0, 0, 1, 0.04]})
    return out


class FurnaceCool(unittest.TestCase):
    def test_check(self):
        self.assertEqual(C.check(cool_task()), [])
        self.assertTrue(any("furnace_cool_s" in e for e in C.check(cool_task(cool_s=None))))
        bad = cool_task(cool_s=[5, 2])
        self.assertTrue(any("furnace_cool_s" in e for e in C.check(bad)))

    def test_cools_inside_the_shut_furnace(self):
        m = cool_task(cool_s=10.0)
        r = run(m, cool_job(t_open=40.0), hands(None, 70.0), end={"on_rack": [["on_rack", True]], "rake_home": [["home", True]]})
        st = r["state"]
        self.assertEqual(st["furnace_cool"]["cool_s"], 10.0)
        self.assertIn("compressed", st["furnace_cool"]["label"])
        t_c = r["subgoals"]["times"]["cooled_in"]
        self.assertIsNotNone(t_c)
        self.assertTrue(16.0 + 9.0 <= t_c <= 16.0 + 11.0, t_c)   # program end 16 s + ~10 s (from ~900 degC)
        self.assertAlmostEqual(st["cooled_at"]["block"], t_c)
        self.assertTrue(r["success"])
        self.assertEqual(r["hot_contact"]["n"], 0)

    def test_hand_unload_after_the_cool_is_no_hot_contact(self):
        m = cool_task(cool_s=10.0)
        r = run(m, cool_job(t_open=40.0), hand_unload(40.5))
        self.assertEqual(r["hot_contact"]["n"], 0)
        self.assertTrue(r["success"])

    def test_opening_early_keeps_the_load_hot(self):
        m = cool_task(cool_s=10.0)
        r = run(m, cool_job(t_open=18.0, t_out=60.0), hand_unload(30.0))   # open 2 s after the end, touch at 30 s
        self.assertEqual(r["hot_contact"]["n"], 1)
        self.assertFalse(r["success"])
        T = C.State(m, {"tid": "T999", "seed": 960000}, cool_job(t_open=18.0, t_out=60.0), None)
        T.set_start(6.0)
        self.assertGreater(T.T("block", 50.0), 60.0)   # open chamber: no cool while it stays in
        self.assertLess(T.T("block", 69.0), T.T("block", 59.8))   # out on the rack: air cool

    def test_without_furnace_cool_the_shut_furnace_keeps_its_heat(self):
        m = cool_task(furnace_cool=False, cool_s=None)
        r = run(m, cool_job(t_open=40.0), hands(None, 70.0))
        self.assertGreater(r["subgoals"]["times"]["cooled_in"], 40.0)   # only once the door opened (L0's air cool)
        self.assertNotIn("furnace_cool", r["state"])   # the L0 summary, byte for byte

    def test_chain_1a_hot_rake_unload_still_expressible(self):
        # the L0 chain (no furnace_cool): opened after the program, raked out hot, cools on the rack
        r = run(task(), job())
        self.assertTrue(r["success"])
        self.assertGreater(r["state"]["peak_c"]["block"], 800)
        self.assertNotIn("furnace_cool", r["state"])

    def test_start_after_the_program_cools_from_boot(self):
        m = cool_task(cool_s=10.0)
        st = {"state": {"program": "done", "T": {"block": 900}}}
        tr = cool_job(t_open=100.0, t_end=30.0)
        for s in tr:
            s["obj"]["block"] = [0.65, 0.0, 0.85, 0, 0, 0, 1]
            s["joint"]["furnace/hinge"] = 0.0
        S = C.State(m, {"tid": "T999", "seed": 1}, tr, st)
        self.assertLess(S.T("block", 10.5), 60.0)
        self.assertGreater(S.T("block", 9.0), 60.0)

    def test_seed_band(self):
        m = cool_task(cool_s=[8.0, 14.0])
        vals = {round(C.State(m, {"tid": "T999", "seed": s}, [], None).fcool_s, 3) for s in range(960000, 960010)}
        self.assertGreater(len(vals), 5)
        self.assertTrue(all(8.0 <= v <= 14.0 for v in vals))


class AxisCheck(unittest.TestCase):
    def test_the_right_axis_straddles(self):
        r = run(cool_task(), cool_job(t_open=40.0), hand_unload(40.5))
        ac = r["hot_contact"]["axis_check"]
        self.assertGreater(ac["samples"], 0)
        self.assertEqual(ac["best"], 1)
        self.assertTrue(ac["agrees"])

    def test_a_wrong_configured_axis_is_reported(self):
        m = cool_task()
        m["gt_cfg"]["chain"]["hot"]["finger_axis"] = 0
        r = run(m, cool_job(t_open=40.0), hand_unload(40.5))
        self.assertEqual(r["hot_contact"]["axis_check"]["best"], 1)
        self.assertFalse(r["hot_contact"]["axis_check"]["agrees"])

    def test_turned_hand_straddles_on_axis_0(self):
        tr = cool_job(t_open=40.0)
        hs = hand_unload(40.5)
        q = [0.0, 0.0, math.sin(math.pi / 4), math.cos(math.pi / 4)]   # TCP yawed 90 deg: its x axis along world -y
        for h in hs:
            if h["left"][0] == 0.65:
                h["left"] = [0.65, 0.0, 0.85, *q, 0.052]
        ac = C.axis_check(cool_task(), hs, tr)
        self.assertEqual(ac["best"], 0)

    def test_a_square_body_is_ambiguous(self):
        ac = C.axis_check(task(), hand_unload(40.5), cool_job(t_open=40.0))   # L0's block: 50 x 50 mm section
        self.assertEqual(ac["straddle"][0], ac["straddle"][1])
        self.assertIsNone(ac["best"])

    def test_no_grasp_no_verdict(self):
        ac = C.axis_check(cool_task(), hands(None, 70.0), cool_job())
        self.assertEqual((ac["samples"], ac["best"], ac["agrees"]), (0, None, None))

    def test_absent_without_hands(self):
        r = run(task(), job())
        self.assertNotIn("axis_check", r["hot_contact"])


class L0Unchanged(unittest.TestCase):
    def test_l0_results_byte_identical_without_the_new_keys(self):
        m = task()
        a = run(m, job(door_early=10.0), hands(touch_at=30.0))
        b = run(copy.deepcopy(m), job(door_early=10.0), hands(touch_at=30.0))
        a["hot_contact"].pop("axis_check", None)
        b["hot_contact"].pop("axis_check", None)
        self.assertEqual(a, b)
        self.assertEqual(a["subgoals"]["stages"]["credit"], 0.85)


if __name__ == "__main__":
    unittest.main()
