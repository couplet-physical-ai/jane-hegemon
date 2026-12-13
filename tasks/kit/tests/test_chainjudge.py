"""tasks.kit.chainjudge (L13 lot L0): stages, weights, required flags, `during`, the state model, hot_contact, the start
check, the report, harvest, the authoring check and the judged record, on synthetic traces (pure: no lab tree); and
that family 9 / lineage 12 is untouched (no package carries gt_cfg.chain; multistep is not imported differently)."""
import copy
import json
import math
import unittest
from pathlib import Path

from tasks import kit as K
from tasks.kit import chainjudge as C
from tasks.kit import multistep as M

ROOT = Path(__file__).resolve().parents[3]
FUR = {"center": [0.65, 0.0, 0.85], "half": [0.06, 0.06, 0.08]}
RACK = {"center": [0.5, 0.2, 0.8], "half": [0.05, 0.05, 0.06]}
PAD = {"center": [0.4, 0.0, 0.8], "half": [0.05, 0.05, 0.06]}
HOME = {"center": [0.3, -0.3, 0.8], "half": [0.05, 0.05, 0.06]}
DOOR_SHUT = {"kind": "joint", "machine": "furnace", "joint": "hinge", "max": 0.03}
DOOR_OPEN = {"kind": "joint", "machine": "furnace", "joint": "hinge", "min": 1.4}


def task() -> dict:
    """A small furnace chain: open the drawer, block into the furnace, shut the door (the program starts), the run
    (held: door shut, block inside, for the whole program), open after it, rake the block out to the rack, cool-down,
    tools home (credit only)."""
    goals = [
        {"name": "drawer_open", "stage": "S1", "weight": 0.1, "at": {"kind": "joint", "machine": "d", "joint": "slide", "min": 0.07}},
        {"name": "block_in", "stage": "S2", "weight": 0.15, "at": {"kind": "in_region", "object": "block", "region": FUR}},
        {"name": "door_shut", "stage": "S3", "weight": 0.1, "at": DOOR_SHUT},
        {"name": "run_valid", "stage": "S4", "weight": 0.15,
         "during": {"from": "door_shut", "to": "program_end",
                    "all": [DOOR_SHUT, {"kind": "in_region", "object": "block", "region": FUR}]}},
        {"name": "door_reopened", "stage": "S5", "weight": 0.1, "at": DOOR_OPEN},
        {"name": "on_rack", "stage": "S6", "weight": 0.2, "at": {"kind": "in_region", "object": "block", "region": RACK},
         "checks": [{"name": "on_rack", "kind": "in_region", "object": "block", "region": RACK}]},
        {"name": "cooled", "stage": "S7", "weight": 0.1, "at": {"kind": "temp", "body": "block", "below_c": 60}},
        {"name": "rake_home", "stage": "S8", "weight": 0.1, "at": {"kind": "in_region", "object": "rake", "region": HOME},
         "checks": [{"name": "home", "kind": "in_region", "object": "rake", "region": HOME}]},
    ]
    return {"id": "T999", "conditions": ["nominal", "v:x", "start:K5"], "profiles": ["reg", "hard"],
            "layout": {"items": {"block": {"at": [0.4, 0.0, 0.8]}, "rake": {"at": [0.3, -0.3, 0.8]}},
                       "conditions": {"start:K5": {"items": {"block": {"at": [0.65, 0.0, 0.85]}}}}},
            "routine_cfg": {"chain": {"stages": [{"name": f"r{i}"} for i in range(1, 9)]}},
            "gt_cfg": {"goals": goals, "trace_dt_s": 0.2, "chain": {
                "stages": {"S1": {"style": "X"}, "S2": {"style": "X"}, "S3": {"style": "X"},
                           "S4": {"style": "X", "on_fail": "degrades"}, "S5": {"style": "X"}, "S6": {"style": "H"},
                           "S7": {"style": "H"}, "S8": {"style": "R", "required": False}},
                "state": {"program": {"start": "door_shut", "length_s": [10, 10], "setpoint_c": 900, "heat_tau_s": 1.0},
                          "furnace": {"region": FUR, "closed": [DOOR_SHUT]}, "cool_s": 6,
                          "bodies": {"block": {"half": [0.025, 0.025, 0.075]}}},
                "hot": {"pad_m": 0.01, "margin_m": 0.003},
                "starts": {"start:K5": {"stage": "S5", "state": {"program": "done", "T": {"block": 800}},
                                        "extra": [{"kind": "program", "is": "done"}],
                                        "joints_at": {"furnace/hinge": 0.0}, "harvested_from": ["fixture/run-1"]}}}}}


def job(door_early: float | None = None, rake_away: bool = False, t_end: float = 40.0, start_k5: bool = False,
        door_at_start: float = 0.0) -> list[dict]:
    """The chain's world trace at 0.2 s (stage frame)."""
    tr = []
    n = int(round(t_end / 0.2)) + 1
    for i in range(n):
        t = round(i * 0.2, 2)
        if start_k5:   # the start: program done, door shut, block hot inside; then open, rake out, cool, home
            door = door_at_start if t < 2 else 1.5
            blk = [0.65, 0.0, 0.85] if t < 6 else [0.5, 0.2, 0.8]
            slide = 0.1
        else:
            slide = 0.0 if t < 2 else 0.1
            blk = [0.4, 0.0, 0.8] if t < 4 else ([0.65, 0.0, 0.85] if t < 22 else [0.5, 0.2, 0.8])
            door = 1.5 if t < 6 else (0.0 if t < 18 else 1.5)
            if door_early is not None and door_early <= t < door_early + 1.0:
                door = 1.5
        rake = [0.3, -0.3, 0.8] if not rake_away else [0.1, 0.4, 0.8]
        tr.append({"t": t, "obj": {"block": [*blk, 0, 0, 0, 1], "rake": [*rake, 0, 0, 0, 1]},
                   "joint": {"d/slide": slide, "furnace/hinge": door}})
    return tr


def hands(touch_at: float | None = None, t_end: float = 40.0) -> list[dict]:
    out = []
    for i in range(int(round(t_end / 0.1)) + 1):
        t = round(i * 0.1, 2)
        left = [0.2, 0.4, 1.0, 0, 0, 0, 1, 0.04]
        if touch_at is not None and touch_at <= t < touch_at + 0.5:
            left = [0.5, 0.2 + 0.025 + 0.005, 0.8, 0, 0, 0, 1, 0.0]   # a finger 5 mm off the block's side
        out.append({"t": t, "left": left, "right": [0.2, -0.4, 1.0, 0, 0, 0, 1, 0.04]})
    return out


def run(meta, trace, hs=None, kit=None, end=None):
    kit = kit or {"tid": "T999", "seed": 960000, "condition": "nominal"}
    if end is None:
        end = {"on_rack": [["on_rack", True]], "rake_home": [["home", True]]}
    return C.judge(meta, kit, trace, hs, end)


class Stages(unittest.TestCase):
    def test_stage_list(self):
        sl = C.stage_list(task())
        self.assertEqual([s["id"] for s in sl], [f"S{i}" for i in range(1, 9)])
        self.assertAlmostEqual(sum(s["weight"] for s in sl), 1.0)
        self.assertFalse(sl[-1]["required"])
        self.assertEqual(sl[3]["on_fail"], "degrades")

    def test_grouped_goals_share_a_stage(self):
        t = task()
        t["gt_cfg"]["goals"][0]["stage"] = "S2"   # drawer + block in one stage: weight .25, two goals
        sl = C.stage_list(t)
        self.assertEqual(sl[0]["goals"], ["drawer_open", "block_in"])
        self.assertAlmostEqual(sl[0]["weight"], 0.25)

    def test_check_good_and_bad(self):
        self.assertEqual(C.check(task()), [])
        t = task()
        t["gt_cfg"]["goals"][0]["weight"] = 0.3
        self.assertTrue(any("sum to" in e for e in C.check(t)))
        t = task()
        t["gt_cfg"]["goals"][3]["during"]["to"] = "nope"
        self.assertTrue(any("during.to" in e for e in C.check(t)))
        t = task()
        t["conditions"].remove("start:K5")
        self.assertTrue(any("not in task.json conditions" in e for e in C.check(t)))
        self.assertTrue(C.check({"gt_cfg": {"goals": [{"name": "a"}]}}))   # no chain block: not chain-judged


class Judge(unittest.TestCase):
    def test_full_chain_success(self):
        out = run(task(), job(), hands())
        st = out["subgoals"]["stages"]
        self.assertTrue(out["success"], out["subgoals"]["times"])
        self.assertEqual(st["credit"], 1.0)
        self.assertEqual(st["run_score"], 1.0)
        self.assertTrue(st["chain_success"])
        self.assertIsNone(st["first_failed"])
        self.assertEqual(out["state"]["program"]["start"], 6.0)
        self.assertEqual(out["state"]["program"]["end"], 16.0)
        self.assertEqual(out["subgoals"]["times"]["run_valid"], 16.0)
        self.assertGreater(out["state"]["peak_c"]["block"], 850)
        self.assertEqual(out["hot_contact"]["n"], 0)
        self.assertEqual(len(st["dt"]), 8)
        self.assertTrue(all(d is not None and d >= 0 for d in st["dt"]))
        self.assertEqual(st["goal_stage"], list(range(8)))
        self.assertEqual(st["goal_reached"], [1] * 8)
        self.assertIn("S6", out["end_states"])

    def test_door_opened_mid_program_voids_the_run_but_later_stages_count(self):
        out = run(task(), job(door_early=12.0), hands())
        st = out["subgoals"]["stages"]
        self.assertFalse(out["success"])
        self.assertEqual(st["passed"], [1, 1, 1, 0, 1, 1, 1, 1])   # S4 degrades: the rest still latch
        self.assertAlmostEqual(st["credit"], 0.85)
        self.assertAlmostEqual(st["run_score"], 0.425)
        self.assertEqual(st["first_failed"], 4)

    def test_a_blocking_stage_stops_the_rest(self):
        t = task()
        t["gt_cfg"]["chain"]["stages"]["S4"]["on_fail"] = "blocks"
        st = run(t, job(door_early=12.0), hands())["subgoals"]["stages"]
        self.assertEqual(st["passed"], [1, 1, 1, 0, 0, 0, 0, 0])
        self.assertAlmostEqual(st["credit"], 0.35)

    def test_hot_contact_fails_the_stage_in_progress(self):
        out = run(task(), job(), hands(touch_at=23.0))
        st = out["subgoals"]["stages"]
        self.assertEqual(out["hot_contact"]["n"], 1)
        self.assertEqual(out["hot_contact"]["events"][0]["body"], "block")
        self.assertFalse(out["success"])
        self.assertEqual(st["hot_stages"], [7])          # S6 latched at 22: S7 (cool-down) was in progress
        self.assertEqual(st["credit_k"][6], 0.0)
        self.assertAlmostEqual(st["credit"], 0.9)

    def test_a_cold_touch_is_no_hot_contact(self):
        out = run(task(), job(), hands(touch_at=39.0))   # the block is long cold by 39 s
        self.assertEqual(out["hot_contact"]["n"], 0)
        self.assertTrue(out["success"])

    def test_credit_only_stage(self):
        out = run(task(), job(rake_away=True), hands(), end={"on_rack": [["on_rack", True]], "rake_home": [["home", False]]})
        st = out["subgoals"]["stages"]
        self.assertTrue(out["success"])                  # S8 is credit-only
        self.assertAlmostEqual(st["credit"], 0.9)
        self.assertAlmostEqual(st["run_score"], 0.95)

    def test_program_length_is_a_seed_band(self):
        t = task()
        t["gt_cfg"]["chain"]["state"]["program"]["length_s"] = [8, 12]
        lens = {C.State(t, {"tid": "T999", "seed": s}, [], None).length for s in range(960000, 960010)}
        self.assertGreater(len(lens), 5)
        self.assertTrue(all(8 <= v <= 12 for v in lens))

    def test_no_trace_never_assumes(self):
        out = run(task(), None, None)
        self.assertFalse(out["success"])
        self.assertEqual(out["subgoals"]["stages"]["credit"], 0.0)


class StageStart(unittest.TestCase):
    KIT = {"tid": "T999", "seed": 960000, "condition": "start:K5"}

    def test_valid_start_scores_its_window(self):
        out = run(task(), job(start_k5=True, t_end=20.0), hands(t_end=20.0), kit=self.KIT)
        sc = out["start_check"]
        self.assertTrue(sc["valid"], sc)
        self.assertEqual(sc["t_start"], 0.6)            # the first sample at or after the 0.5 s settle (0.2 s grid)
        st = out["subgoals"]["stages"]
        self.assertEqual(st["ids"], ["S5", "S6", "S7", "S8"])
        self.assertTrue(out["success"])
        self.assertIsNone(st["chain_success"])         # a segment says nothing about the whole chain
        self.assertEqual(st["start"], 5)
        self.assertEqual(st["credit"], 1.0)
        self.assertEqual([r[0] for r in out["checks"]], ["door_reopened", "on_rack", "cooled", "rake_home"])

    def test_start_not_satisfied_is_invalid(self):
        out = run(task(), job(start_k5=True, door_at_start=1.5, t_end=20.0), hands(t_end=20.0), kit=self.KIT)
        self.assertFalse(out["start_check"]["valid"])
        self.assertTrue(out["start_check"]["why"].startswith(C.START_INVALID))
        self.assertFalse(out["success"])
        from stage import lanes as L
        self.assertTrue(L.stage_start_invalid({"gt": out}).startswith(L.STAGE_START_INVALID))
        self.assertIsNone(L.stage_start_invalid({"gt": run(task(), job(), hands())}))

    def test_layout_check_and_routine_window(self):
        t = task()
        r = C.layout_check(t, "start:K5")
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["harvested"])
        st = C.starts(t)["start:K5"]
        self.assertEqual(C.routine_window(t, st, [f"r{i}" for i in range(1, 9)]), (4, 8))
        self.assertEqual(C.routine_window(t, None, ["a", "b"]), (0, 2))
        t["layout"]["conditions"]["start:K5"]["items"]["block"]["at"] = [0.4, 0.0, 0.8]   # not in the furnace
        self.assertFalse(C.layout_check(t, "start:K5")["ok"])

    def test_harvest_from_a_full_run(self):
        out = run(task(), job(), hands())
        h = C.harvest(task(), out, "S4", "lane-x/cell-3")
        self.assertEqual(h["items"]["block"]["at"], [0.65, 0.0, 0.85])
        self.assertEqual(h["harvested_from"], ["lane-x/cell-3"])
        self.assertIn("furnace/hinge", h["joints_at"])
        with self.assertRaises(ValueError):
            C.harvest(task(), run(task(), job(door_early=12.0), hands()), "S4", "x")


class Record(unittest.TestCase):
    SPEC = {"mass_g": {"count": 0.01, "res": 0.02}, "verdict": {"equals": True}}

    def test_pass(self):
        r = C.record_check({"mass_g": 352.41, "verdict": "PASS"}, {"mass_g": 352.41, "verdict": "PASS"},
                           {"mass_g": 352.40, "verdict": "PASS"}, self.SPEC)
        self.assertTrue(r["ok"], r)

    def test_faithful_copy_of_a_bad_reading_fails(self):
        r = C.record_check({"mass_g": 340.0, "verdict": "PASS"}, {"mass_g": 340.0, "verdict": "PASS"},
                           {"mass_g": 352.4, "verdict": "PASS"}, self.SPEC)
        self.assertFalse(r["ok"])
        self.assertIn("reading off the truth", r["fields"]["mass_g"][1])

    def test_never_measured_and_not_recorded(self):
        r = C.record_check({"verdict": "PASS"}, {"verdict": "PASS"}, {"mass_g": 352.4, "verdict": "PASS"}, self.SPEC)
        self.assertEqual(r["fields"]["mass_g"], [False, "not recorded"])
        r = C.record_check({"mass_g": 352.4, "verdict": "PASS"}, {"verdict": "PASS"}, {"mass_g": 352.4, "verdict": "PASS"}, self.SPEC)
        self.assertFalse(r["fields"]["mass_g"][0])


SLOT = {"center": [0.2, 0.3, 0.8], "half": [0.02, 0.02, 0.03]}


def record_task() -> dict:
    """measure (the gauge plunger reads the block's height at the `measured` latch) -> record (place the tag of the
    value in the slot) -> done; truth from the seed (params.kit.dims.h)."""
    goals = [
        {"name": "measured", "stage": "M", "at": {"kind": "joint", "machine": "gauge", "joint": "seat", "min": 0.5}},
        {"name": "recorded", "stage": "R", "record": {
            "fields": {"h": {"count": 0.0005, "res": 0.0005}}, "slots": {"h": SLOT},
            "tags": {"tag_50": 0.050, "tag_52": 0.052}, "truth": {"h": {"kit": "dims.h"}},
            "reading": {"h": {"joint": "gauge/plunger", "at_goal": "measured"}}}},
        {"name": "home", "stage": "H", "at": {"kind": "in_region", "object": "rake", "region": HOME},
         "checks": [{"name": "home", "kind": "in_region", "object": "rake", "region": HOME}]}]
    return {"id": "T999", "conditions": ["nominal"], "layout": {"items": {"rake": {"at": [0.3, -0.3, 0.8]}}},
            "gt_cfg": {"goals": goals, "chain": {"stages": {"M": {"style": "P"}, "R": {"style": "R"}, "H": {"style": "R"}}}}}


def record_job(tag: str = "tag_50", plunger: float = 0.050, seated: bool = True) -> list[dict]:
    tr = []
    for i in range(51):
        t = round(i * 0.2, 2)
        tg = {"tag_50": [0.0, 0.5, 0.8, 0, 0, 0, 1], "tag_52": [0.05, 0.5, 0.8, 0, 0, 0, 1]}
        if t >= 6 and tag:
            tg[tag] = [0.2, 0.3, 0.8, 0, 0, 0, 1]
        tr.append({"t": t, "obj": {**tg, "rake": [0.3, -0.3, 0.8, 0, 0, 0, 1]},
                   "joint": {"gauge/seat": 1.0 if (t >= 2 and seated) else (0.0 if t < 2 else 0.6),
                             "gauge/plunger": plunger if seated else plunger + 0.004}})
    return tr


class RecordGoal(unittest.TestCase):
    KIT = {"tid": "T999", "seed": 960000, "condition": "nominal", "dims": {"h": 0.0501}}

    def go(self, **kw):
        return C.judge(record_task(), self.KIT, record_job(**kw), None, {"home": [["home", True]]})

    def test_check_and_names(self):
        self.assertEqual(C.check(record_task()), [])
        objs, joints = C.trace_names(record_task())
        self.assertTrue({"tag_50", "tag_52"} <= set(objs))
        self.assertIn(("gauge", "plunger"), joints)
        bad = record_task()
        bad["gt_cfg"]["goals"][1]["record"].pop("truth")
        self.assertTrue(any("no truth" in e for e in C.check(bad)))

    def test_right_tag_passes(self):
        out = self.go()
        self.assertTrue(out["success"], out["subgoals"]["goals"]["recorded"])
        self.assertEqual(out["subgoals"]["times"]["recorded"], 6.0)
        self.assertEqual(out["subgoals"]["goals"]["recorded"]["record"]["record"], {"h": 0.05})

    def test_wrong_tag_fails(self):
        out = self.go(tag="tag_52")
        self.assertFalse(out["success"])
        self.assertEqual(out["subgoals"]["stages"]["passed"], [1, 0, 0])   # R blocks the rest

    def test_no_tag_is_not_recorded(self):
        out = self.go(tag="")
        self.assertEqual(out["subgoals"]["goals"]["recorded"]["record"]["fields"]["h"], [False, "not recorded"])

    def test_reading_off_the_truth_fails_even_if_copied(self):
        out = self.go(plunger=0.052, tag="tag_52")   # a bad reading, faithfully recorded
        self.assertFalse(out["success"])
        self.assertIn("reading off the truth", out["subgoals"]["goals"]["recorded"]["record"]["fields"]["h"][1])


class Lineage12Untouched(unittest.TestCase):
    """No package of today's kit is chain-judged; family 9's referee and teacher are imported, never changed."""

    def test_no_existing_package_is_chain_judged(self):
        """No package authored for lineage <= 12 is chain-judged; the L13 chain packages (T13xx, or authored_for >= 13)
        are, once the lots merge (kit2: this test used to refuse every chain package, so lot L1's T1301 failed it)."""
        from tasks import tid as TIDS
        n = 0
        for td in K.task_dirs(ROOT / "tasks"):
            t = json.loads((td / "task.json").read_text())
            af = t.get("authored_for") if isinstance(t.get("authored_for"), int) else TIDS.lineage_of(td.name)
            if af is not None and af >= 13:
                continue
            self.assertFalse(C.judged(t), td.name)
            n += 1
        self.assertGreater(n, 100)

    def test_family9_referee_is_the_same_object(self):
        self.assertIs(C.goals, M.goals)
        self.assertEqual(C.TRACE, M.TRACE)
        t = task()
        t2 = copy.deepcopy(t)
        run(t, job(), hands())
        self.assertEqual(t, t2)   # the judge never writes into the task


if __name__ == "__main__":
    unittest.main()
