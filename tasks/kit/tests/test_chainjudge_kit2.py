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
    """Two goals: lift the part (any time), then seat it in the fixture for >= dwell s."""
    seat = {"kind": "in_region", "object": "part", "region": SEAT}
    g2 = {"name": "seated", "stage": "S2", "weight": 0.5, "at": dict(seat),
          "checks": [{"name": "in", "kind": "in_region", "object": "part", "region": SEAT}]}
    if on_goal:
        g2["dwell_s"] = dwell
    else:
        g2["at"]["dwell_s"] = dwell
    return {"id": "T996", "conditions": ["nominal"], "layout": {"items": {"part": {"at": [0.3, 0.0, 0.8]}}},
            "gt_cfg": {"goals": [{"name": "lifted", "stage": "S1", "weight": 0.5,
                                  "at": {"kind": "in_region", "object": "part", "region":
                                         {"center": [0.3, 0.0, 0.9], "half": [0.05, 0.05, 0.05]}}}, g2],
                       "chain": {"stages": {"S1": {"style": "P"}, "S2": {"style": "I"}}}}}


def part_trace(seat_spans, t_end=8.0):
    """The part lifted at 1.0 s, then seated during each [a, b) span, else hovering 5 cm above the seat."""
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
        tr.append({"t": t, "obj": {"part": [*p, 0, 0, 0, 1]}, "joint": {}})
    return tr


def jdg(meta, tr, end=None):
    return C.judge(meta, {"tid": meta["id"], "seed": 960000, "condition": "nominal"}, tr, None,
                   end if end is not None else {"seated": [["in", True]]})


class Dwell(unittest.TestCase):
    def test_held_long_enough_latches_at_the_dwell_end(self):
        r = jdg(dwell_task(1.0), part_trace([(3.0, 6.0)]))
        self.assertTrue(r["success"])
        self.assertAlmostEqual(r["subgoals"]["times"]["seated"], 4.0)   # seated from 3.0, 1 s later

    def test_a_short_seat_never_latches(self):
        r = jdg(dwell_task(1.0), part_trace([(3.0, 3.8), (5.0, 5.6)]))   # 0.8 s and 0.6 s: never 1 s
        self.assertFalse(r["success"])
        self.assertIsNone(r["subgoals"]["times"]["seated"])
        self.assertEqual(r["subgoals"]["stages"]["passed"], [1, 0])

    def test_a_lift_restarts_the_dwell(self):
        r = jdg(dwell_task(1.0), part_trace([(3.0, 3.6), (3.8, 5.2)]))   # one sample off at 3.6: restart at 3.8
        self.assertAlmostEqual(r["subgoals"]["times"]["seated"], 4.8)

    def test_goal_level_dwell_and_no_dwell_as_before(self):
        r = jdg(dwell_task(1.0, on_goal=True), part_trace([(3.0, 3.8)]))
        self.assertIsNone(r["subgoals"]["times"]["seated"])
        m = dwell_task(1.0)
        del m["gt_cfg"]["goals"][1]["at"]["dwell_s"]
        r = jdg(m, part_trace([(3.0, 3.2)]))
        self.assertAlmostEqual(r["subgoals"]["times"]["seated"], 3.0)   # without dwell: the first sample, as L0

    def test_a_seat_before_the_previous_stage_does_not_count(self):
        m = dwell_task(1.0)
        tr = part_trace([(3.0, 6.0)])
        for s in tr:   # the part never lifted: S1 never latches and blocks S2
            if s["t"] < 2.0:
                s["obj"]["part"] = [0.3, 0.0, 0.8, 0, 0, 0, 1]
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


# ------------------------------------------------------------------------------------------------ machine state
def lab_task() -> dict:
    """A device chain on lot L3's devices: tare the balance (reading 0), weigh the block (reading near 300 g, stable,
    held 1 s), record the reading (a tag), run the furnace program to its End (controller state), door shut through
    the run (machine state in a `during`), and a start:K3 after the weighing."""
    W = {"kind": "labdev_state", "machine": "bench_scale_ne", "attr": "reading_g", "min": 299.0, "max": 301.0,
         "dwell_s": 1.0}
    goals = [
        {"name": "tared", "stage": "S1", "weight": 0.2,
         "at": {"kind": "labdev_state", "machine": "bench_scale_ne", "attr": "reading_g", "min": -0.002, "max": 0.002}},
        {"name": "weighed", "stage": "S2", "weight": 0.2, "at": W},
        {"name": "recorded", "stage": "S3", "weight": 0.2, "record": {
            "fields": {"m_g": {"count": 0.001, "res": 0.05}},
            "slots": {"m_g": {"center": [0.3, 0.3, 0.8], "half": [0.01, 0.01, 0.01]}},
            "tags": {"tag_300_000": 300.0, "tag_299_500": 299.5},
            "truth": {"m_g": {"kit": "mass_g"}},
            "reading": {"m_g": {"state": "bench_scale_ne/reading_g", "at_goal": "weighed"}}}},
        {"name": "furnace_end", "stage": "S4", "weight": 0.2,
         "at": {"kind": "labdev_state", "machine": "furnace_carbolite", "attr": "program_state", "eq": "end"}},
        {"name": "door_shut_run", "stage": "S5", "weight": 0.2,
         "during": {"from": "recorded", "to": "furnace_end",
                    "all": [{"kind": "labdev_state", "machine": "furnace_carbolite", "attr": "door_open", "eq": False}]},
         "checks": [{"name": "x", "kind": "in_region", "object": "tag_300_000",
                     "region": {"center": [0.3, 0.3, 0.8], "half": [0.01, 0.01, 0.01]}}]},
    ]
    return {"id": "T997", "conditions": ["nominal", "start:K3"],
            "layout": {"items": {"tag_300_000": {"at": [0.2, 0.3, 0.8]}, "tag_299_500": {"at": [0.2, 0.35, 0.8]}},
                       "conditions": {"start:K3": {"items": {}}}},
            "gt_cfg": {"goals": goals, "chain": {
                "stages": {"S1": {"style": "P"}, "S2": {"style": "P"}, "S3": {"style": "R"}, "S4": {"style": "X"},
                           "S5": {"style": "X", "on_fail": "degrades"}},
                "starts": {"start:K3": {"stage": "S3", "harvested_from": ["fixture/run-1"],
                                        "extra": [{"kind": "labdev_state", "machine": "furnace_carbolite",
                                                   "attr": "power", "eq": True}]}}}}}


def lab_trace(reading_at=3.0, door_open_at=None, end_at=12.0, tag="tag_300_000", t_end=16.0, noisy=False):
    tr = []
    for i in range(int(round(t_end / 0.2)) + 1):
        t = round(i * 0.2, 2)
        r = 0.0 if t < reading_at else 300.0 + (0.004 if noisy else 0.0)
        if noisy and abs(t - (reading_at + 0.6)) < 1e-6:
            r = 290.0   # the block bumped: one sample off
        st = {"bench_scale_ne/reading_g": r, "furnace_carbolite/program_state": "end" if t >= end_at else "control",
              "furnace_carbolite/door_open": door_open_at is not None and door_open_at <= t < door_open_at + 1.0,
              "furnace_carbolite/power": True}
        tag_p = [0.3, 0.3, 0.8] if t >= 6.0 else [0.2, 0.3, 0.8]
        tr.append({"t": t, "obj": {tag: [*tag_p, 0, 0, 0, 1]}, "joint": {}, "state": st})
    return tr


def lab_run(meta, tr, cond="nominal", end=None):
    kit = {"tid": "T997", "seed": 960000, "condition": cond, "mass_g": 300.0}
    return C.judge(meta, kit, tr, None, end if end is not None else {"door_shut_run": [["x", True]]})


class MachineState(unittest.TestCase):
    def test_check_and_names(self):
        self.assertEqual(C.check(lab_task()), [])
        self.assertEqual(C.state_names(lab_task()), [("bench_scale_ne", "reading_g"), ("furnace_carbolite", "door_open"),
                                                     ("furnace_carbolite", "power"), ("furnace_carbolite", "program_state")])
        self.assertEqual(C.state_names(task()), [])   # a chain without devices: no state block
        bad = lab_task()
        bad["gt_cfg"]["goals"][0]["at"] = {"kind": "labdev_state", "machine": "bench_scale_ne", "attr": "reading_g"}
        self.assertTrue(any("labdev_state needs" in e for e in C.check(bad)))
        bad = lab_task()
        bad["gt_cfg"]["goals"][3]["name"] = "program_end"
        self.assertTrue(any("reserved" in e for e in C.check(bad)))

    def test_full_device_chain(self):
        r = lab_run(lab_task(), lab_trace())
        tm = r["subgoals"]["times"]
        self.assertEqual(tm["tared"], 0.0)
        self.assertAlmostEqual(tm["weighed"], 4.0)          # 300 g from 3.0 s, held 1 s
        self.assertAlmostEqual(tm["recorded"], 6.0)         # the right tag in the slot at 6 s
        self.assertAlmostEqual(tm["furnace_end"], 12.0)     # the controller's End
        self.assertAlmostEqual(tm["door_shut_run"], 12.0)
        self.assertTrue(r["success"])
        rec = r["subgoals"]["goals"]["recorded"]["record"]
        self.assertEqual(rec["reading"]["m_g"], 300.0)

    def test_the_dwell_needs_a_steady_reading(self):
        r = lab_run(lab_task(), lab_trace(noisy=True))
        self.assertAlmostEqual(r["subgoals"]["times"]["weighed"], 4.8)   # one bumped sample at 3.6: restart at 3.8

    def test_door_opened_during_the_run_fails_the_held_condition(self):
        r = lab_run(lab_task(), lab_trace(door_open_at=8.0))
        self.assertIsNone(r["subgoals"]["times"]["door_shut_run"])
        self.assertFalse(r["success"])
        self.assertEqual(r["subgoals"]["stages"]["passed"], [1, 1, 1, 1, 0])

    def test_a_wrong_record_fails(self):
        r = lab_run(lab_task(), lab_trace(tag="tag_299_500"), end={"door_shut_run": [["x", False]]})
        self.assertIsNone(r["subgoals"]["times"]["recorded"])

    def test_unread_state_is_not_reached(self):
        tr = lab_trace()
        for s in tr:
            s.pop("state")
        r = lab_run(lab_task(), tr)
        self.assertIsNone(r["subgoals"]["times"]["tared"])
        self.assertFalse(r["success"])

    def test_start_extra_on_state(self):
        r = lab_run(lab_task(), lab_trace(reading_at=0.0), cond="start:K3")
        self.assertTrue(r["start_check"]["valid"], r["start_check"])
        tr = lab_trace(reading_at=0.0)
        for s in tr:
            s["state"]["furnace_carbolite/power"] = False
        r = lab_run(lab_task(), tr, cond="start:K3")
        self.assertFalse(r["start_check"]["valid"])
        self.assertIn("extra.0", r["start_check"]["failed"])

    def test_layout_check_leaves_state_to_the_box(self):
        from unittest import mock
        with mock.patch("tasks.kit.layout", lambda t, c, s: {"items": {}}, create=True):
            out = C.layout_check(lab_task(), "start:K3")
        self.assertIn("extra.0", out["boot_only"])
        self.assertTrue(out["ok"])

    def test_furnace_closed_on_state(self):
        m = cool_task()
        m["gt_cfg"]["chain"]["state"]["furnace"]["closed"] = [
            {"kind": "labdev_state", "machine": "furnace_carbolite", "attr": "door_open", "eq": False}]
        tr = cool_job(t_open=40.0)
        for s in tr:
            s["state"] = {"furnace_carbolite/door_open": s["joint"]["furnace/hinge"] > 0.03}
        S = C.State(m, {"tid": "T999", "seed": 960000}, tr, None)
        S.set_start(6.0)
        self.assertGreater(S.T("block", 15.8), 800.0)   # heated: the closed test read the controller's door switch

    def test_monitor_one_read_fills_joints_and_state(self):
        import sys
        import types
        from unittest import mock

        class FakeBase:
            def __init__(self, spec, bench, stask, policy):
                self.bench, self.errs = bench, []

            def sample(self, t, station_objects=()):
                return {}

            def info(self):
                return {}

            def _err(self, what, e):
                self.errs.append((what, repr(e)))

        calls = []

        class Bench:
            world = {}

            class _l:   # noqa: N801
                @staticmethod
                def run(x):
                    calls.append(x)
                    return [{"id": "bench_scale_ne", "joints": {}, "state": {"reading_g": 300.0001234567, "stable": True}},
                            {"id": "furnace_carbolite", "joints": {"door_lift": 0.0},
                             "state": {"program_state": "end", "door_open": False, "power": True}}]

            class aio:   # noqa: N801
                class _t:   # noqa: N801
                    @staticmethod
                    def request(op):
                        return op

        m = lab_task()
        m["gt_cfg"]["goals"][3]["at"] = {"kind": "joint", "machine": "furnace_carbolite", "joint": "door_lift", "max": 0.005}
        try:   # bind tasks.kit.gt to the real numpy first: imported under the fake one, it would keep it (a later test's gt)
            from tasks.kit import gt  # noqa: F401, PLC0415
        except ImportError:
            pass
        fake = {"numpy": types.ModuleType("numpy"), "openyam_bench": types.ModuleType("openyam_bench"),
                "openyam_bench.geometry": types.ModuleType("openyam_bench.geometry")}
        fake["openyam_bench.geometry"].Pose = object
        with mock.patch.dict(sys.modules, fake):
            Mon = C.monitor_class(types.SimpleNamespace(RoutineGT=FakeBase))
            mon = Mon({}, Bench(), types.SimpleNamespace(), None, m)
            mon._objs = []   # the poses need the lab's numpy / Pose: not this test
            s = mon._snap(0.4)
        self.assertEqual(calls, ["machine.list"])   # ONE read per sample
        self.assertEqual(s["joint"], {"furnace_carbolite/door_lift": 0.0})
        self.assertEqual(s["state"]["bench_scale_ne/reading_g"], 300.000123)
        self.assertEqual(sorted(s["state"]), ["bench_scale_ne/reading_g", "furnace_carbolite/door_open",
                                              "furnace_carbolite/power"])
        self.assertNotIn("bench_scale_ne/stable", s["state"])
        self.assertEqual(mon.errs, [])
